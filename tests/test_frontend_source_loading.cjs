const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../maic/static/frontend.js'), 'utf8');

// Execute the production functions in isolation, as in test_frontend_native_options.cjs.
function declaration(name) {
  const match = new RegExp(`^(?:async )?function ${name}\\(`, 'm').exec(source);
  assert.ok(match, `missing function ${name}`);
  const lineEnd = source.indexOf('\n', match.index);
  const firstLine = source.slice(match.index, lineEnd).trimEnd();
  if (firstLine.endsWith('}')) return firstLine;
  const end = source.indexOf('\n}', match.index);
  assert.ok(end >= 0, `missing end of function ${name}`);
  return source.slice(match.index, end + 2);
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return {promise, resolve, reject};
}

const drain = () => new Promise(resolve => setImmediate(resolve));
const plain = value => JSON.parse(JSON.stringify(value));
const page = (volume, name = '001.jpg', extra = {}) => ({
  path: `${volume}/${name}`, relPath: `${volume.slice(1)}/${name}`,
  name, folder: '', ...extra,
});

function harness({sources = ['/volume'], respond} = {}) {
  const calls = [];
  const errors = [];
  const nodes = [];
  const storage = new Map();
  const S = {
    convSources: [...sources], convScanned: {}, convCollapsed: {},
    convExpandedSource: null, convViewIdx: null, convStatus: {converting: false},
    convMaicWatermarks: true, convFormat: 'EPUB maic', convProfile: 'test',
    convExclusions: {}, convCustomCrop: {}, convCustomSplit: {}, convExtraMargin: {},
    convEditOps: {}, convExcluded: {}, convBookmarks: {}, convBookmarkOrigin: {},
    convAutoBmSuppressed: {}, convWatermarkMatches: {}, convWatermarkReviewed: {},
  };
  const context = vm.createContext({
    S, Map, Set, Promise, console: {error: error => errors.push(error)},
    setTimeout, clearTimeout,
    alert: message => errors.push(new Error(message)),
    render: () => {}, convResetView: () => {}, _invalidateCropCaches: () => {},
    _scheduleConvertPoll: () => {},
    _convBuildAutoFolderBookmarks: () => [],
    _convBookmarkOriginOf: rel => S.convBookmarkOrigin[rel],
    _convBookmarkOriginExists: rel => rel in S.convBookmarkOrigin,
    _convSetBookmarkWithOrigin: (rel, name, owner, origin) => {
      S.convBookmarks[rel] = name;
      S.convBookmarkOrigin[rel] = origin;
    },
    convGuessChapterName: () => '',
    t: (key, fallback) => fallback || key,
    API: '', loadConvertProfiles: () => {}, showSourceModal: () => {},
    selectConvertOutput: () => {}, document: {querySelector: () => null},
    sessionStorage: {setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key)},
    h: (tag, properties = {}, ...children) => {
      const node = {tag, style: {}, ...properties, children,
        append(...items) { this.children.push(...items); }};
      nodes.push(node);
      return node;
    },
    apiPost: async (url, body) => {
      calls.push({url, body: plain(body)});
      const result = respond ? await respond(url, body, calls) : undefined;
      const data = result === undefined
        ? (url.endsWith('/scan-source') ? {ok: true, files: [page(body.path)]} : {ok: true})
        : result;
      return {ok: data.ok !== false, json: async () => data};
    },
  });
  const globals = source.match(/^(?:const|let) _conv(?:Source(?:Loads|Preparations|LoadQueue|PrepareQueue)|Watermark(?:Scans|ScanQueue))\b[^\r\n]*/gm);
  assert.ok(globals && globals.length, 'source loading state declarations');
  vm.runInContext(globals.join('\n'), context);
  const names = [
    '_convSourceIsOpen', '_convForgetSource', '_convAddSources',
    'scanConvertSource', '_convLoadSource', '_convPrepareSource',
    '_convNormPath', '_convFirstRelByFolder', '_convIsWatermarkReviewed',
    '_convWatermarkMatchList', '_convDetectSpreads', '_convAutoScanWatermarks', '_convRunWatermarkScan',
    '_convToggleNoCrop', '_convSaveSidecarForSource', '_convPageGeometry',
    '_isNativeFormat', '_seamFormat', '_convEffectiveSplitter',
    '_convEffectivePayload', 'startConversion', '_convStartPreparedConversion',
  ];
  vm.runInContext(names.map(declaration).join('\n'), context);
  // Only the production sidebar is needed: the canvas/editor is unrelated to
  // requesting thumbnails and would require mocking the image-processing UI.
  const sidebar = declaration('renderConvert').split('  // Sidebar footer: convert button')[0];
  assert.ok(sidebar.includes('sb.append(tree)'), 'complete sidebar section');
  vm.runInContext(sidebar + '\n}', context);
  return {
    context, S, calls, errors, nodes,
    callsTo: suffix => calls.filter(call => call.url.endsWith(suffix)),
    renderSidebar() { nodes.length = 0; context.renderConvert({}); },
    useSidebar() { context.render = () => this.renderSidebar(); },
    thumbnails: () => nodes.filter(node => node.tag === 'img' && node.src?.includes('/serve-thumb')),
  };
}

test('repeated source scans share one request and do not start image analysis', async () => {
  const response = deferred();
  const h = harness({respond: url => url.endsWith('/scan-source') ? response.promise : undefined});
  const first = h.context.scanConvertSource('/volume');
  const second = h.context.scanConvertSource('/volume');
  assert.equal(first, second, 'expanding or rerendering an in-flight source must join its promise');
  await drain();
  assert.equal(h.callsTo('/scan-source').length, 1);
  response.resolve({ok: true, files: [page('/volume')]});
  assert.equal(await first, true);
  assert.equal(await h.context.scanConvertSource('/volume'), true);
  assert.equal(h.callsTo('/scan-source').length, 1);
  assert.equal(h.callsTo('/detect-spreads').length, 0);
  assert.equal(h.callsTo('/rescan').length, 0);
  assert.deepEqual(h.errors, []);
});

test('conversion preserves each volume’s crop and margins for identical relative paths', async () => {
  const h = harness({
    sources: ['/a', '/b'],
    respond: (url, body) => {
      if (!url.endsWith('/scan-source')) return undefined;
      const left = body.path === '/a' ? 8 : 25;
      return {ok: true, files: [page(body.path, '001.jpg', {relPath: '001.jpg'})],
        'custom-crop': {'001.jpg': {left}},
        'extra-margin': {'001.jpg': {left: left * 2, color: '#ffffff'}}};
    },
  });
  h.S.convMaicWatermarks = false;
  await h.context.startConversion();
  assert.deepEqual(h.errors, []);
  const [start] = h.callsTo('/start');
  assert.equal(start.body.kindle_doc_type, 'pdoc');
  for (const [volume, left] of [['/a', 8], ['/b', 25]]) {
    const rules = start.body.per_source_crop[volume];
    assert.equal(rules['custom-crop']['001.jpg'].left, left);
    assert.equal(rules['extra-margin']['001.jpg'].left, left * 2);
    const saved = h.callsTo('/save').find(call => call.body.source === volume).body;
    assert.deepEqual(saved['custom-crop'], rules['custom-crop']);
    assert.deepEqual(saved['extra-margin'], rules['extra-margin']);
  }
});

test('opening the same source twice coalesces metadata and image analysis', async () => {
  const response = deferred();
  const h = harness({respond: url => url.endsWith('/scan-source') ? response.promise : undefined});
  const first = h.context._convPrepareSource('/volume');
  const second = h.context._convPrepareSource('/volume');
  await drain();
  assert.equal(h.callsTo('/scan-source').length, 1);
  assert.equal(h.callsTo('/detect-spreads').length, 0, 'analysis waits for sidecar metadata');
  response.resolve({ok: true, files: [page('/volume')]});
  await Promise.all([first, second]);
  await h.context._convPrepareSource('/volume');
  assert.equal(h.callsTo('/detect-spreads').length, 1);
  assert.equal(h.callsTo('/rescan').length, 1);
  assert.deepEqual(h.errors, []);
});

test('saved empty watermark results are reviewed and skip automatic detection', async () => {
  const h = harness({respond: url => url.endsWith('/scan-source')
    ? {ok: true, files: [page('/volume')], 'watermark-matches-saved': true, 'watermark-matches': []}
    : undefined});
  assert.equal(await h.context._convPrepareSource('/volume'), true);
  assert.equal(h.S.convWatermarkReviewed['/volume'], true);
  await h.context._convAutoScanWatermarks(['/volume']);
  assert.equal(h.callsTo('/rescan').length, 0);
  assert.deepEqual(h.errors, []);
});

test('repeated automatic watermark requests share one in-flight scan including an empty result', async () => {
  const response = deferred();
  const h = harness({respond: url => url.endsWith('/rescan') ? response.promise : undefined});
  h.S.convScanned['/volume'] = [page('/volume')];
  const first = h.context._convAutoScanWatermarks(['/volume']);
  const second = h.context._convAutoScanWatermarks(['/volume', '/volume']);
  await drain();
  assert.equal(h.callsTo('/rescan').length, 1);
  response.resolve({ok: true, matches: []});
  assert.deepEqual(await Promise.all([first, second]), [true, true]);
  await h.context._convAutoScanWatermarks(['/volume']);
  assert.equal(h.callsTo('/rescan').length, 1);
  assert.equal(h.S.convWatermarkReviewed['/volume'], true);
  assert.deepEqual(h.errors, []);
});

test('a removed source ignores its late scan response and saved per-page state', async () => {
  const response = deferred();
  const h = harness({respond: url => url.endsWith('/scan-source') ? response.promise : undefined});
  const pending = h.context.scanConvertSource('/volume');
  await drain();
  h.S.convSources.length = 0;
  h.context._convForgetSource('/volume');
  response.resolve({ok: true, files: [page('/volume', '001.jpg', {'no-crop': true})],
    excluded: ['volume/001.jpg'], 'watermark-matches': ['volume/001.jpg']});
  assert.equal(await pending, false);
  assert.equal(h.S.convScanned['/volume'], undefined);
  assert.deepEqual(plain(h.S.convExclusions), {});
  assert.deepEqual(plain(h.S.convExcluded), {});
  assert.deepEqual(plain(h.S.convWatermarkMatches), {});
  assert.deepEqual(h.errors, []);
});

test('removing and re-adding a source cannot apply an older in-flight scan', async () => {
  const oldResponse = deferred();
  const newResponse = deferred();
  let requests = 0;
  const h = harness({respond: url => url.endsWith('/scan-source')
    ? (++requests === 1 ? oldResponse.promise : newResponse.promise) : undefined});
  const oldScan = h.context.scanConvertSource('/volume');
  await drain();
  h.S.convSources.length = 0;
  h.context._convForgetSource('/volume');
  h.S.convSources.push('/volume');
  const newScan = h.context.scanConvertSource('/volume');
  assert.notEqual(oldScan, newScan);
  oldResponse.resolve({ok: true, files: [page('/volume', 'stale.jpg')]});
  assert.equal(await oldScan, false);
  await drain();
  newResponse.resolve({ok: true, files: [page('/volume', 'current.jpg')]});
  assert.equal(await newScan, true);
  assert.equal(h.S.convScanned['/volume'][0].name, 'current.jpg');
  assert.deepEqual(h.errors, []);
});

test('adding four volumes loads metadata once each without thumbnails until one is opened', async () => {
  const h = harness({sources: []});
  h.useSidebar();
  await h.context._convAddSources(['/vol1', '/vol2', '/vol3', '/vol4', '/vol2']);
  h.renderSidebar();
  assert.deepEqual(plain(h.S.convSources), ['/vol1', '/vol2', '/vol3', '/vol4']);
  assert.equal(h.callsTo('/scan-source').length, 4);
  assert.equal(h.callsTo('/detect-spreads').length, 0);
  assert.equal(h.callsTo('/rescan').length, 0);
  assert.equal(h.thumbnails().length, 0, 'collapsed volumes must not even create image elements');
  const secondHeader = h.nodes.find(node => node['data-key'] === 'src:1');
  assert.ok(secondHeader);
  secondHeader.onClick();
  await h.context._convPrepareSource('/vol2');
  h.renderSidebar();
  assert.equal(h.thumbnails().length, 1);
  assert.ok(h.thumbnails()[0].src.includes(encodeURIComponent('/vol2/001.jpg')));
  assert.equal(h.callsTo('/scan-source').length, 4, 'opening uses already loaded metadata');
  assert.equal(h.callsTo('/detect-spreads').length, 1);
  assert.equal(h.callsTo('/rescan').length, 1);
  assert.deepEqual(h.errors, []);
});

test('batch metadata requests stay serial while every volume remains registered', async () => {
  const first = deferred();
  const second = deferred();
  const h = harness({sources: [], respond: (url, body) => {
    if (!url.endsWith('/scan-source')) return;
    return body.path === '/vol1' ? first.promise : second.promise;
  }});
  const added = h.context._convAddSources(['/vol1', '/vol2']);
  await drain();
  assert.deepEqual(plain(h.S.convSources), ['/vol1', '/vol2']);
  assert.deepEqual(h.callsTo('/scan-source').map(call => call.body.path), ['/vol1']);
  first.resolve({ok: true, files: [page('/vol1')]});
  await drain();
  assert.deepEqual(h.callsTo('/scan-source').map(call => call.body.path), ['/vol1', '/vol2']);
  second.resolve({ok: true, files: [page('/vol2')]});
  await added;
  assert.deepEqual(h.errors, []);
});

test('adding one volume still opens its thumbnails and prepares it exactly once', async () => {
  const h = harness({sources: []});
  h.useSidebar();
  await h.context._convAddSources(['/volume']);
  await h.context._convPrepareSource('/volume');
  h.renderSidebar();
  assert.equal(h.S.convExpandedSource, '/volume');
  assert.equal(h.thumbnails().length, 1);
  assert.equal(h.callsTo('/scan-source').length, 1);
  assert.equal(h.callsTo('/detect-spreads').length, 1);
  assert.equal(h.callsTo('/rescan').length, 1);
  assert.deepEqual(h.errors, []);
});

test('failed metadata loading prevents sidecar overwrite and conversion submission', async () => {
  const h = harness({respond: url => url.endsWith('/scan-source')
    ? {ok: false, error: 'Source temporarily unavailable'} : undefined});
  await h.context.startConversion();
  assert.equal(h.callsTo('/scan-source').length, 1);
  assert.equal(h.callsTo('/save').length, 0);
  assert.equal(h.callsTo('/start').length, 0);
  assert.equal(h.S.convStatus.converting, false);
  assert.ok(h.errors.length, 'the source error must be reported');
});

test('a failed source displays a retry action that recovers metadata and preparation', async () => {
  let attempts = 0;
  const h = harness({sources: [], respond: url => url.endsWith('/scan-source') && ++attempts === 1
    ? {ok: false, error: 'Source temporarily unavailable'} : undefined});
  h.useSidebar();
  await h.context._convAddSources(['/volume']);
  assert.equal(await h.context._convPrepareSource('/volume'), false);
  h.renderSidebar();
  const retry = h.nodes.find(node => node.tag === 'button' && node.children.includes('Retry loading source'));
  assert.ok(retry, 'failed loading needs an explicit retry without removing the source');
  assert.equal(h.callsTo('/scan-source').length, 1, 'rendering a failure must not retry in a loop');
  retry.onClick();
  assert.equal(await h.context._convPrepareSource('/volume'), true);
  h.renderSidebar();
  assert.equal(h.callsTo('/scan-source').length, 2);
  assert.equal(h.callsTo('/detect-spreads').length, 1);
  assert.equal(h.callsTo('/rescan').length, 1);
  assert.equal(h.S._convSourceErrors['/volume'], undefined);
  assert.equal(h.thumbnails().length, 1);
  assert.equal(h.errors.length, 1, 'only the original source error was reported');
});

test('conversion waits for loaded sidecars and pending analysis before saving or submitting', async () => {
  const metadata = deferred();
  const spread = deferred();
  const h = harness({respond: url => {
    if (url.endsWith('/scan-source')) return metadata.promise;
    if (url.endsWith('/detect-spreads')) return spread.promise;
  }});
  const loading = h.context.scanConvertSource('/volume');
  const conversion = h.context.startConversion();
  await h.context.startConversion(); // A second click must not submit another job.
  await drain();
  assert.equal(h.callsTo('/scan-source').length, 1);
  assert.equal(h.callsTo('/save').length, 0);
  assert.equal(h.callsTo('/start').length, 0);
  metadata.resolve({ok: true, files: [page('/volume', '001.jpg', {'no-crop': true})],
    'watermark-matches-saved': true, 'watermark-matches': ['volume/001.jpg'],
    'custom-crop': {'volume/001.jpg': {left: 12}},
    'custom-split': {'volume/001.jpg': {ratio: 0.45}},
    'extra-margin': {'volume/001.jpg': {top: 7}},
    'edit-ops': {'volume/001.jpg': [{type: 'rotate', degrees: 90}]},
    bookmarkAnchors: [{relPath: 'volume/001.jpg', name: 'Saved chapter'}]});
  await loading;
  await drain();
  assert.equal(h.callsTo('/detect-spreads').length, 1);
  assert.equal(h.callsTo('/save').length, 0, 'conversion must also await first-time spread preparation');
  assert.equal(h.callsTo('/start').length, 0);
  spread.resolve({ok: true, spreads: []});
  await conversion;
  assert.equal(h.callsTo('/rescan').length, 0, 'reviewed watermarks do not need detection again');
  assert.equal(h.callsTo('/save').length, 1);
  const saved = h.callsTo('/save')[0].body;
  assert.deepEqual(saved['no-crop'], ['volume/001.jpg']);
  assert.deepEqual(saved['custom-crop'], {'volume/001.jpg': {left: 12}});
  assert.deepEqual(saved['custom-split'], {'volume/001.jpg': {ratio: 0.45}});
  assert.deepEqual(saved['watermark-matches'], ['volume/001.jpg']);
  assert.deepEqual(saved.bookmarks, [{relPath: 'volume/001.jpg', name: 'Saved chapter'}]);
  assert.equal(saved['extra-margin']['volume/001.jpg'].top, 7);
  assert.equal(saved['edit-ops']['volume/001.jpg'][0].degrees, 90);
  assert.equal(h.callsTo('/start').length, 1);
  assert.deepEqual(h.callsTo('/start')[0].body.per_source_crop['/volume']['no-crop'], ['volume/001.jpg']);
  assert.equal(h.S.convStatus.converting, true);
  assert.deepEqual(h.errors, []);
});
