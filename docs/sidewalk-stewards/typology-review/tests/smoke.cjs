// Run the compiled package in a local DOM with a stub Curio host and no network.
const {strict: assert} = require('node:assert');
const {createRequire} = require('node:module');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {randomUUID} = require('node:crypto');
const [packet,folder,frontend] = process.argv.slice(2);
const app = createRequire(path.resolve(frontend || path.join(__dirname,'../../../../utk_curio/frontend/urban-workflows'), 'package.json'));
const json = file => JSON.parse(readFileSync(path.join(packet,file),'utf8'));
const {JSDOM} = app('jsdom');
const win = new JSDOM('<main></main><div id="west-loop-typology-pcpresizable"><svg id="plot"><g class="autkAxisLabels"><text class="axis-label">Driveway gap</text></g></svg></div>',
  {url:'http://127.0.0.1:8080/dataflow/test', runScripts:'outside-only', pretendToBeVisual:true}).window;
global.window = win;
global.document = win.document;
win.CSS = {escape: s => s};
win.crypto.randomUUID ||= randomUUID;
win.React = app('react');
const root = app('react-dom/client').createRoot(document.querySelector('main'));
let hook, output, selection, saved;
win.curio = {registerBehavior:(name, fn) => {assert.equal(name,'curio.tile2net-typology-review/review'); hook=fn;},
  backendUrl:win.location.origin, getAuthToken:()=>'test'};
const config = json('review-config.json');
const pcp = config.pcpNodeId;
const nodeId = 'typology-review';
win.HTMLCanvasElement.prototype.getContext = () => null;
win.fetch = async (url, opts = {}) => {
  const target = new URL(url,win.location.href);
  assert.equal(target.origin, win.location.origin);
  if (target.pathname === '/api/projects/test') {
    const nodes = [{id:pcp, type:'curio.builtin/autk-grammar', content:JSON.stringify(json('pcp.json'))}];
    const edges = [{source:nodeId,sourceHandle:'out',target:pcp}];
    return {ok:true,json:async () => ({spec:{dataflow:{nodes,edges}}})};
  }
  if (opts.method === 'POST') {
    assert.equal(target.pathname,'/api/projects/test/history/nodes/' + pcp + '/code');
    saved = JSON.parse(JSON.parse(opts.body).code);
    return {ok:true};
  }
  return {ok:false,status:404};
};
const data = {nodeId,input:json('baseline.json'), outputCallback:(_,v)=>{output=v;}, interactionsCallback:v=>{selection=v;}};
const state = {code:JSON.stringify(config),setOutput:()=>{}};
function App() {return hook(data,state).contentComponent;}
const wait = () => new Promise(resolve=>setTimeout(resolve,100));
const main = document.querySelector('main');
async function test() {
  win.eval(readFileSync(path.join(folder,'scripts/behaviors.js'),'utf8'));
  root.render(win.React.createElement(App));
  for (let n=0; n<30 && !output; n++) await wait();
  assert.ok(output,main.textContent.slice(-500));
  const rows = output.data.features.map(feature=>feature.properties);
  assert.deepEqual(Array.from(rows,row=>row['Driveway gap']),[1,1,0,0]);
  assert.ok(saved.plot.axis.includes('Driveway gap'));
  const axis = document.querySelector('.axis-label');
  const plot = document.querySelector('svg#plot');
  const canvas = plot.parentNode.appendChild(document.createElement('canvas'));
  axis.dispatchEvent(new win.MouseEvent('click',{bubbles:true}));
  assert.deepEqual(Array.from(selection.autk_selection.data,row=>row.case_id),['W01','W02']);
  await wait();
  axis.dispatchEvent(new win.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  assert.equal(selection.autk_selection.type,'UNDETERMINED');
  const button = [...main.querySelectorAll('button')].find(b=>b.textContent==='Start audit');
  assert.ok(button,main.textContent.slice(-500));
  assert.equal(win.getComputedStyle(button).lineHeight, '20px');
  button.click();
  await wait();
  const match = main.querySelector('.decision-actions button[aria-keyshortcuts="ArrowRight"]');
  assert.equal(match?.textContent, 'Looks right →');
  assert.ok(match.classList.contains('match'));
  const text = main.innerHTML.replace(/<style[\s\S]*?<\/style>/gi,'');
  assert.match(text,/W02/);
  assert.match(text,/W03/);
  assert.doesNotMatch(text,/W01|W04|Driveway gap/);
  for (const element of [plot, axis, canvas]) {
    const style = win.getComputedStyle(element);
    assert.equal(style.visibility, 'hidden');
    assert.equal(style.pointerEvents, 'none');
  }
  data.input = {provenance:{run_id:'b'.repeat(64)}};
  root.render(win.React.createElement(App,{key:'mismatch'}));
  await wait();
  assert.match(main.textContent,/different Tile2Net run/);
  for (const element of [plot, axis, canvas]) {
    assert.notEqual(win.getComputedStyle(element).visibility, 'hidden');
  }
  // City templates must only resolve against their own local area and run.
  const {packet: ignored, expectedRunId: ignoredRun, ...reference} = config;
  data.input = json('baseline.json');
  for (const bad of [
    {...reference, localTileBounds: [158633, 194017, 158663, 194037]},
    {...config, localTileBounds: [262142, 262141, 262149, 262148]},
  ]) {
    state.code = JSON.stringify(bad);
    root.render(win.React.createElement(App, {key:state.code}));
    await wait();
    assert.match(main.textContent, /matching this workflow and area/);
  }
  state.code = JSON.stringify({...reference, localTileBounds: [262142, 262141, 262149, 262148]});
  data.input = {provenance:{run_id:'b'.repeat(64)}};
  root.render(win.React.createElement(App,{key:'local-wrong-run'}));
  await wait();
  assert.match(main.textContent, /different Tile2Net run/);
  output = undefined;
  data.input = json('baseline.json');
  root.render(win.React.createElement(App,{key:'local'}));
  for (let n=0; n<30 && !output; n++) await wait();
  assert.equal(output?.data.features.length, 4);
  assert.ok(saved.plot.axis.includes('Driveway gap'));
  assert.ok(saved.plot.axis.includes('Plaza'));
  assert.ok(!saved.plot.axis.includes('Sidewalk pixels'));
  console.log('Typology Studio smoke passed. Four measured cases, linked PCP click and keyboard, two-case audit.');
}
test().catch(e=>{console.error(e); process.exitCode=1;}).finally(()=>{root.unmount(); win.close();});
