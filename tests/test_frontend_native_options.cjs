const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../maic/static/frontend.js'), 'utf8');
function declaration(name) {
  const start = source.indexOf(`function ${name}(`);
  assert.ok(start >= 0, name);
  const end = source.indexOf('\n}', start);
  // _isNativeFormat is a single-line declaration.
  return name === '_isNativeFormat'
    ? source.slice(start, source.indexOf('\n', start))
    : source.slice(start, end + 2);
}
const context = vm.createContext({});
vm.runInContext(['_isNativeFormat', '_convEffectivePayload', '_convDisableControl'].map(declaration).join('\n'), context);
const normalize = context._convEffectivePayload;

for (const format of ['KFX maic', 'KFX + MOBI maic', 'MOBI maic', 'EPUB maic']) {
  test(`${format}: stale KCC presets cannot force fallback or enable ignored processing`, () => {
    const saved = {format, webtoon:true, batch_split:2, chunk_size:195,
      delete_input:true, file_fusion:true, pdf_legacy:true, rotate_first:true,
      gamma:1.8, cropping:2, inter_panel_crop:2, hq:true, autoscale:true,
      metadata_title:2, auto_balance_margins:true, auto_balance_margin_px:24};
    const actual = normalize(saved);
    for (const key of ['webtoon', 'delete_input', 'file_fusion', 'pdf_legacy',
      'rotate_first', 'autoscale', 'auto_balance_margins']) assert.equal(actual[key], false, key);
    assert.equal(actual.hq, !format.startsWith('KFX'), 'native MOBI/EPUB consume HQ canvas sizing');
    for (const key of ['batch_split', 'chunk_size', 'gamma', 'cropping',
      'inter_panel_crop', 'metadata_title', 'auto_balance_margin_px']) assert.equal(actual[key], 0, key);
    assert.equal(saved.webtoon, true);
    assert.equal(saved.chunk_size, 195, 'switching back must restore the saved KCC value');
  });
  test(`${format}: effective native processing survives normalization`, () => {
    const supported = {manga_mode:true, force_color:true, force_png:true,
      jpeg_quality:91, borders_color:'black', maic_crop:true, maic_margin_pct:0.8,
      maic_watermarks:true, maic_page_numbers:true, manga_upscale:2, scan_cleanup:true,
      facing_pages:true, kfx_no_padding:true, no_rotate:true, no_processing:true,
      title:'Book', author:'Author', output_dir:'result', sources:['volume'],
      excluded_files:['skip.jpg'], per_source_crop:{volume:{'no-crop':['cover.jpg']}}};
    const actual = normalize({format, ...supported});
    for (const [key, value] of Object.entries(supported)) assert.equal(actual[key], value, key);
    assert.equal(normalize({format, mozjpeg:true}).mozjpeg, !format.startsWith('KFX'));
  });
}
test('KCC requests retain all of their settings', () => {
  for (const format of ['EPUB', 'MOBI', 'KFX', 'CBZ', 'PDF']) {
    const body = {format, webtoon:true, chunk_size:195, gamma:1.8, hq:true, mozjpeg:true};
    assert.equal(normalize(body), body);
  }
});
test('disabled labels contain actual disabled form controls and keep their tooltip reachable', () => {
  const inputs = [{disabled:false}, {disabled:false}];
  const attrs = {};
  const label = {style:{}, querySelectorAll:()=>inputs, setAttribute:(k,v)=>{attrs[k]=v;}};
  context._convDisableControl(label, 'Only KCC');
  assert.ok(inputs.every(input=>input.disabled));
  assert.equal(attrs['aria-disabled'], 'true');
  assert.equal(attrs['data-tip'], 'Only KCC');
  assert.notEqual(label.style.pointerEvents, 'none');
});
test('preview ignores stale KCC settings for native formats and restores them for KCC', () => {
  Object.assign(context, {
    S:{convFormat:'EPUB maic', convEditOps:{}, convExclusions:{}, convCustomCrop:{},
      convSources:[], convCropping:2, convCroppingPower:2.5, convPreserveMarginH:15,
      convPreserveMarginV:12, convInterPanelCrop:2, convWebtoon:true, convRotateFirst:true,
      convNoRotate:true, convMaicCrop:true, convMaicMarginPct:0.8},
    _getActiveConvProfileInfo:()=>({width:1272, height:1696}),
    _convIsWatermarkReviewed:()=>false, _convPageNumberScope:()=>'',
  });
  vm.runInContext(declaration('_convEffectiveSplitter')+'\n'+declaration('_convBuildPreviewRequest'), context);
  const file={path:'page.jpg', relPath:'page.jpg'};
  const native=context._convBuildPreviewRequest(file);
  assert.equal(native.mode, 0);
  assert.equal(native.power, 1);
  assert.equal(native.preserve_margin_h, 0);
  assert.equal(native.preserve_margin_v, 0);
  assert.equal(native.inter_panel_crop, 0);
  assert.equal(native.webtoon, false);
  assert.equal(native.rotate_first, false);
  assert.equal(native.no_rotate, true);
  assert.equal(native.maic_crop, true);
  context.S.convFormat='EPUB';
  const kcc=context._convBuildPreviewRequest(file);
  assert.equal(kcc.mode, 2);
  assert.equal(kcc.power, 2.5);
  assert.equal(kcc.webtoon, true);
  assert.equal(kcc.rotate_first, true);
  context.S.convMaicPageNumbers=true;
  context.S.convExcluded={'page.jpg':true};
  context._convPageNumberMinimum=()=>{throw new Error('Excluded page must not consult numbering');};
  const excluded=context._convBuildPreviewRequest(file);
  assert.equal(excluded.maic_page_numbers,false);
  assert.equal(excluded.minimum_page_number,1);
  assert.equal(excluded.mode,1,'KCC preview must also skip page-number cropping');
});
