const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../maic/static/frontend.js'), 'utf8');
function declaration(name) {
  const match = new RegExp(`^(?:async )?function ${name}\\(`, 'm').exec(source);
  assert.ok(match, name);
  return source.slice(match.index, source.indexOf('\n}', match.index) + 2);
}

function harness() {
  const nodes = new Map();
  let renders = 0;
  let scheduled = 0;
  const S = {
    convSources: ['/volume'],
    convScanned: {'/volume': [
      {name: '001.jpg', relPath: 'volume/001.jpg', path: '/volume/001.jpg'},
      {name: '002.jpg', relPath: 'volume/002.jpg', path: '/volume/002.jpg'},
    ]},
    convExclusions: {}, convCustomCrop: {}, convExcluded: {},
    convExpandedSource: null, convViewIdx: null,
    convStatus: {converting: true, progress: 5, phase: 'Preparing page 1/2',
      current_file: 'volume', total: 1, done: 0, log: []},
  };
  const context = vm.createContext({
    S, console,
    t: (key, fallback) => fallback || key,
    render: () => renders++,
    _scheduleConvertPoll: () => scheduled++,
    localStorage: {setItem: () => {}},
    clearTimeout: () => {},
    document: {getElementById: id => nodes.get(id) || null},
    h: (tag, props, ...children) => {
      const node = {tag, style: {}, ...props, children, textContent: children.join('')};
      if (props?.id) nodes.set(props.id, node);
      return node;
    },
  });
  vm.runInContext([
    '_convStatusDetail', '_convStatusPresentation', '_convFooterState', '_convRenderStatusBar',
    '_convPatchStatusBar', '_patchConvertUI', 'pollConvertStatus',
  ].map(declaration).join('\n'), context);
  return {context, S, nodes, renders: () => renders, scheduled: () => scheduled};
}

test('conversion footer counts only pages and rules belonging to current sources', () => {
  const h = harness();
  h.S.convSources.push('/loading-volume');
  h.S.convScanned['/removed-volume'] = [{relPath: 'removed/page.jpg'}];
  h.S.convExclusions = {'volume/001.jpg': {'no-crop': true}, 'removed/page.jpg': {'no-crop': true}};
  h.S.convCustomCrop = {'/volume/002.jpg': {left: 4}, '/removed/page.jpg': {left: 8}};
  h.S.convExcluded = {'volume/002.jpg': true, 'removed/page.jpg': true};
  const state = h.context._convFooterState();
  assert.equal(state.left, '1 / 2 files included · 2 sources · Loading: 1');
  assert.equal(state.right, 'Settings: No crop: 1 · Custom crop: 1 · Excluded: 1');
  assert.equal(state.middle, 'Preparing page 1/2 · volume');
  assert.ok(!state.left.includes('0/1'), 'backend done/total counts sources, not pages');
});

test('footer selection displays the viewed page and ignores a removed source selection', () => {
  const h = harness();
  h.S.convExpandedSource = '/volume';
  h.S.convViewIdx = 1;
  assert.equal(h.context._convFooterState().left, 'Preview 2/2 · 002.jpg');
  h.S.convSources = [];
  assert.equal(h.context._convFooterState().left, 'conv.no_sources');
});

test('custom crop counts only the volume containing the affected page', () => {
  const h = harness();
  h.S.convSources = ['/vol1', '/vol2'];
  h.S.convScanned = {
    '/vol1': [{relPath: '001.jpg', name: '001.jpg', path: '/vol1/001.jpg'}],
    '/vol2': [{relPath: '001.jpg', name: '001.jpg', path: '/vol2/001.jpg'}],
  };
  h.S.convExclusions = {'001.jpg': {'no-crop': true}};
  h.S.convCustomCrop = {'/vol1/001.jpg': {left: 7}};
  h.S.convExcluded = {'001.jpg': true};
  assert.equal(h.context._convFooterState().right, 'Settings: No crop: 2 · Custom crop: 1 · Excluded: 2');
  assert.equal(h.context._convFooterState().left, '0 / 2 files included · 2 sources');
});

test('an excluded cover is distinguished from the backend conversion page counter', () => {
  const h = harness();
  h.S.convScanned['/volume'] = Array.from({length: 191}, (_, index) => ({
    name: `${index}.jpg`, relPath: `volume/${index}.jpg`,
  }));
  h.S.convExcluded = {'volume/0.jpg': true};
  h.S.convStatus.phase = 'KFX + MOBI maic: preparing page 1/190';
  const state = h.context._convFooterState();
  assert.equal(state.left, '190 / 191 files included · 1 sources');
  assert.equal(state.middle, 'KFX + MOBI maic: preparing page 1/190 · volume');
  assert.equal(state.right, 'Settings: Excluded: 1');
});

test('polling updates footer phase and counters together with the main progress display', async () => {
  const h = harness();
  h.context._convRenderStatusBar();
  for (const id of ['tbProgressFill', 'tbProgressPct', 'tbProgressPhase', 'convBar', 'tbProgressPct2', 'convInfo']) {
    h.nodes.set(id, {style: {}, textContent: ''});
  }
  h.S.convExclusions['volume/001.jpg'] = {'no-crop': true};
  h.context.apiGet = async () => ({converting: true, progress: 88,
    phase: 'KFX + MOBI maic: preparing page 2/2', current_file: 'volume', total: 1, done: 0, log: []});
  await h.context.pollConvertStatus();
  const expected = 'KFX + MOBI maic: preparing page 2/2 · volume';
  assert.equal(h.nodes.get('convInfo').textContent, expected);
  assert.equal(h.nodes.get('convFooterStatus').textContent, expected);
  assert.equal(h.nodes.get('convFooterRules').textContent, 'Settings: No crop: 1');
  assert.equal(h.nodes.get('tbProgressPhase').textContent, 'KFX + MOBI maic: preparing page 2/2');
  assert.equal(h.nodes.get('convFooterFiles').textContent, '2 files in 1 sources');
  assert.equal(h.nodes.get('tbProgressPct').textContent, '88%');
  assert.equal(h.nodes.get('convBar').style.width, '88%');
  assert.equal(h.renders(), 0, 'active conversion updates must not rebuild the page');
  assert.equal(h.scheduled(), 1);
});

test('initial footer and patched status use the same phase when no current filename is available', () => {
  const h = harness();
  h.S.convStatus = {converting: true, phase: 'Building MOBI', current_file: '', progress: 95};
  h.context._convRenderStatusBar();
  assert.equal(h.nodes.get('convFooterStatus').textContent, 'Building MOBI');
  h.context._convPatchStatusBar();
  assert.equal(h.nodes.get('convFooterStatus').textContent, 'Building MOBI');
  h.S.convStatus = {converting: false, output_files: ['volume.mobi']};
  h.context._convPatchStatusBar();
  assert.equal(h.nodes.get('convFooterStatus').textContent, 'Done');
  assert.equal(h.nodes.get('convFooterStatus').style.color, 'var(--green)');
});

test('stopped and failed conversions are not reported as Done when some files exist', () => {
  const h = harness();
  for (const [phase, label] of [['Stopped', 'Stopped'], ['Error', 'Failed']]) {
    h.S.convStatus = {converting: false, phase, output_files: ['partial.kfx']};
    assert.equal(h.context._convFooterState().middle, label);
    assert.equal(h.context._convStatusPresentation(h.S.convStatus).done, false);
  }
});
