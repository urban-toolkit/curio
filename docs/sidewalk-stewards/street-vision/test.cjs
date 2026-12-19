// Offline checks only. No credentials or provider requests.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const {createRequire} = require('node:module');
const {build} = require('./build.cjs');

async function verify(frontend, out) {
  const load = createRequire(path.join(frontend,'package.json'));
  const {JSDOM} = load('jsdom');
  const React = load('react');
  const {act} = React;
  const {window} = new JSDOM('<div id="map"><canvas></canvas></div><div id="ui"></div>', {
    runScripts:'outside-only', pretendToBeVisual:true,
  });
  global.window = window;
  global.document = window.document;
  global.IS_REACT_ACT_ENVIRONMENT = true;
  window.React = React;
  window.ReactFlow = {useStore: fn => fn({edges:[]})};
  const {createRoot} = load('react-dom/client');
  const root = createRoot(document.querySelector('#ui'));
  await build(frontend,out,true);
  window.eval(fs.readFileSync(path.join(out,'test.js'),'utf8'));
  const {mapPointAt, mapPickerConfig, useStreetViewMapPicker, pointFromInput,
    latestPanoramaRequest, selectedMapPoint, resolveInput, useStreetViewPanoramaBehavior} = window.panoramaTest;

  const point = {type:'Point', coordinates:[12,45]};
  const layer = {type:'FeatureCollection', features:[{type:'Feature', geometry:point}]};
  assert.equal(pointFromInput(layer).join(','), '12,45');
  assert.equal(pointFromInput([100,95]),null);
  assert.equal(pointFromInput({...layer, features:[...layer.features, ...layer.features]}),null);
  assert.equal(latestPanoramaRequest([]),null);
  window.curio = {fetchData: async (ref) => {
    assert.equal(ref,'saved');
    return {dataType:'geodataframe',data:layer};
  }};
  const lookup = await resolveInput({dataType:'outputs',data:[
    {layerName:'street_view_locations',path:'saved'},
  ]}, new AbortController().signal);
  assert.equal(lookup.fromEditor,true);
  assert.equal(lookup.point.join(','),'12,45');
  const interactions = data => [{nodeId:'map',priority:1,details:{'autk_selection@points':{data}}}];
  const xy = {longitude:12, latitude:45};
  assert.equal(selectedMapPoint(interactions([xy]),'map').join(','),'12,45');
  assert.equal(selectedMapPoint(interactions([xy]),'other'),null);
  assert.equal(selectedMapPoint(interactions([xy,xy])),null);
  assert.equal(selectedMapPoint(interactions([0])),null);
  assert.equal(selectedMapPoint(interactions([{latitude:45,longitude:200}])),null);

  function Host(){
    return useStreetViewPanoramaBehavior({nodeId:'panorama', defaultCode:'{"mapNodeId":"map"}',
      interactions:interactions([xy]),input:null},{}).contentComponent;
  }
  await act(()=>root.render(React.createElement(Host)));
  assert(!document.body.textContent.includes('Pick on map'));
  const selected = [...document.querySelectorAll('button')].find(b=>b.textContent.startsWith('View selected point'));
  assert(selected);
  await act(()=>selected.click());
  assert.equal(document.querySelector('[aria-label="Longitude"]').value,'12.000000');
  assert(!document.querySelector('script[src]'));

  const canvas = document.querySelector('canvas');
  Object.defineProperties(canvas, {offsetWidth:{value:400},offsetHeight:{value:400}});
  canvas.getBoundingClientRect = () => ({width:200,height:200,left:0,top:0});
  const map = {canvas,layerManager:{hasOrigin:true,origin:[0,0]},camera:{
    getEye: () => [0,0,1],
    getWorldRayDirection: () => [0,0,-1],
    getViewProjectionMatrix: () => [0.001,0,0,0, 0,0.001,0,0, 0,0,1,0, 0,0,0,1],
  }};
  assert(mapPointAt(map,100,100).every(v=>Math.abs(v)<1e-7));
  assert.equal(mapPointAt(map,201,100),null);
  window.curioRecifeLiveMap = {editMap: id => id==='map'?map:undefined, onMapSession:()=>()=>{}};
  assert.equal(mapPickerConfig('{"mapNodeId":"map","mapMarkerStyle":"stewards"}').markerStyle,'stewards');
  function Marker({marker}) {
    useStreetViewMapPicker('map',marker,()=>{},'stewards');
    return null;
  }
  async function draw(marker) {
    await act(()=>root.render(React.createElement(Marker,{marker})));
    await new Promise(resolve=>window.requestAnimationFrame(resolve));
    return document.querySelector('[data-street-view-marker]');
  }
  let pin = await draw({location:[0,0]});
  assert.equal(pin.dataset.streetViewMarker,'requested');
  assert.equal(pin.style.left,'200px');
  pin = await draw({location:[0,0],headingDegrees:350});
  assert.equal(pin.dataset.streetViewMarker,'camera');
  assert.equal(pin.querySelector('svg:nth-child(2) path').getAttribute('stroke'),'#ef4444');
  assert(Math.abs(parseFloat(pin.querySelector('svg:nth-child(2) g').style.transform.slice(7))+10)<.2);
  pin = await draw({location:[.0001,0],headingDegrees:10});
  assert.equal(pin.style.left,'202.23px');
  assert(Math.abs(parseFloat(pin.querySelector('svg:nth-child(2) g').style.transform.slice(7))-10)<.2);
  await act(()=>root.unmount());
  assert.equal(document.querySelector('[data-street-view-marker]'),null);
  window.close();
  console.log('Verified point input, map selection, offline state, camera movement, heading and cleanup.');
}

if(!process.argv[2]) throw Error('Usage: node test.cjs CURIO_FRONTEND');
const output=fs.mkdtempSync(path.join(os.tmpdir(),'panorama-test-'));
verify(path.resolve(process.argv[2]),output).catch(error=>{console.error(error);process.exitCode=1;})
  .finally(()=>fs.rmSync(output,{recursive:true,force:true}));
