const assert = require('node:assert/strict');
const {test} = require('node:test');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../maic/static/frontend.js'), 'utf8');
const helpers = source.slice(source.indexOf('function _convPreviewPixel('), source.indexOf('function _getExtraMarginFillColor('));
function image(fit='fill', position='50% 50%') {
  return {naturalWidth:800,naturalHeight:400,style:{objectFit:fit,objectPosition:position},
    getBoundingClientRect:()=>({left:100,top:50,right:500,bottom:450,width:400,height:400})};
}
function harness(extra={}) {
  const context=vm.createContext({getComputedStyle:el=>el.style,...extra});
  vm.runInContext(helpers,context);
  return context;
}
test('sampling follows zoomed coordinates, rejects outside clicks and contain letterboxing',()=>{
  const ctx=harness();
  assert.equal(JSON.stringify(ctx._convPreviewPixel(image(),300,250)),JSON.stringify({x:400,y:200}));
  assert.equal(ctx._convPreviewPixel(image(),500,250),null);
  assert.equal(ctx._convPreviewPixel(image('contain'),300,100),null);
  assert.equal(JSON.stringify(ctx._convPreviewPixel(image('contain'),300,250)),JSON.stringify({x:400,y:200}));
});
test('split preview sampling follows cover positioning',()=>{
  const ctx=harness();
  assert.equal(ctx._convPreviewPixel(image('cover','0% 50%'),300,250).x,200);
  assert.equal(ctx._convPreviewPixel(image('cover','100% 50%'),300,250).x,600);
});
test('picker samples exactly one source pixel and preserves RGB channels',()=>{
  const calls=[];
  const ctx=harness({document:{createElement:()=>({getContext:()=>({fillRect(){},
    drawImage:(...args)=>calls.push(args),getImageData:()=>({data:new Uint8ClampedArray([12,138,231,255])})})})}});
  const img=image();
  assert.equal(ctx._convSamplePreviewColor(img,{x:23,y:45}),'#0c8ae7');
  assert.deepEqual(calls[0],[img,23,45,1,1,0,0,1,1]);
});
test('picking on an existing margin preserves dimension drafts and applies the sampled color',()=>{
  class Element {
    constructor(tag,attrs={},children=[]) {
      this.tag=tag;this.style={...attrs.style};this.attrs={...attrs};this.value=attrs.value;
      this.textContent=children.filter(c=>typeof c==='string').join('');this.children=[];this.events={};
      this.classList={add(){},remove(){}};this.append(...children.filter(c=>typeof c!=='string'));
      for(const [key,value] of Object.entries(attrs))if(key.startsWith('on'))this.addEventListener(key.slice(2).toLowerCase(),value);
    }
    append(...children){this.children.push(...children);}
    addEventListener(name,fn){(this.events[name]??=[]).push(fn);}
    setAttribute(key,value){this.attrs[key]=value;}
    focus(){} select(){}
    querySelectorAll(){return [preview];}
  }
  const preview=image();let renders=0,invalidations=0;
  const state={_convExtraMarginEdit:true,_convExtraMarginColor:'#ffffff',
    convExtraMargin:{'page.png':{top:10,bottom:20,left:30,right:40,color:'#123456'}}};
  const main=new Element('main'),canvas=new Element('div'),storage=new Map();
  const ctx=harness({S:state,_cvFile:{path:'page.png',relPath:'page.png'},main,
    h:(tag,attrs,...children)=>new Element(tag,attrs,children),t:(_key,fallback)=>fallback,
    localStorage:{setItem:(key,value)=>storage.set(key,value)},setTimeout(){},
    render:()=>renders++,_invalidateCropCaches:()=>invalidations++});
  vm.runInContext(source.slice(source.indexOf('  let setupMarginPicker=null;'),source.indexOf('  if(_cvFile&&(S._convFolioMode')),ctx);
  ctx.canvas=canvas;vm.runInContext('setupMarginPicker(canvas)',ctx);
  vm.runInContext("_convSamplePreviewColor=()=> '#0c8ae7'",ctx);
  const bar=main.children[0];
  const fields=bar.children.filter(el=>el.tag==='div').map(el=>el.children.find(child=>child.tag==='input'));
  fields[0].value='77';
  const picker=bar.children.find(el=>el.attrs.title==='Pick fill color from preview');
  const event={clientX:300,clientY:250,preventDefault(){},stopImmediatePropagation(){},stopPropagation(){}};
  picker.events.click[0]();
  canvas.events.click[0](event);
  assert.equal(picker.attrs['aria-pressed'],'false');
  assert.equal(state._convExtraMarginColor,'#0c8ae7');
  assert.equal(fields[0].value,'77');assert.equal(renders,0);
  assert.equal(state.convExtraMargin['page.png'].color,'#123456');
  picker.events.click[0]();canvas.events.keydown[0]({...event,key:'Escape'});
  assert.equal(picker.attrs['aria-pressed'],'false');
  bar.children.find(el=>el.tag==='button'&&el.textContent==='✓').events.click[0]();
  assert.deepEqual({...state.convExtraMargin['page.png']},{top:77,bottom:20,left:30,right:40,color:'#0c8ae7'});
  assert.equal(invalidations,1);assert.equal(renders,1);
});
