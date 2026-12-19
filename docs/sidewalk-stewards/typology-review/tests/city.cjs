// Supply synthetic.py's packet, never study imagery. All network calls use a stub.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {createRequire} = require('node:module');
const {execFileSync} = require('node:child_process');
const {classification} = require('../classification.cjs');

const frontend = path.resolve(process.argv[3] || path.join(__dirname, '../../../../utk_curio/frontend/urban-workflows'));
const app = createRequire(path.join(frontend, 'package.json'));
const {JSDOM} = app('jsdom');
const read = file => JSON.parse(fs.readFileSync(path.join(process.argv[2], file)));
const source = read('candidate-provenance.json');
assert.equal(source.packet, 'synthetic-sidewalk-v1');
const bounds = [262140, 262140, 262240, 262232];
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'typology-city-test-'));

function build(empty) {
  const packet = path.join(dir, empty ? 'empty' : 'full');
  const output = packet + '-studio';
  fs.mkdirSync(packet);
  const write = (name, value) => fs.writeFileSync(path.join(packet, name), JSON.stringify(value));
  const report = read('agent-report.json');
  const cases = Object.fromEntries(report.auditIds.map(id => [id, source.cases[id]]));
  const manifest = {...source, cases};
  write('candidate-provenance.json', manifest);
  for (const [id, record] of Object.entries(cases)) {
    for (const layer of Object.keys(record.sha256)) {
      const file = id + '-' + layer + '.jpg';
      fs.copyFileSync(path.join(process.argv[2], file), path.join(packet, file));
    }
  }
  const audit = new Map(Object.entries(cases).map(([id, row]) => [row.tileId, id]));
  const tiles = Array.from({length: 9200}, (_, i) => {
    const tileId = (bounds[0] + i % 100) + '_' + (bounds[1] + Math.floor(i / 100));
    const caseId = audit.get(tileId) || 'T' + i;
    const match = !empty && (caseId === 'W02' || (!audit.has(tileId) && i > 0 && i % 3 === 0));
    return {caseId, tileId, uncertainPixels:i === 0 ? -1 : i, sidewalkPixels:i, assessable:i > 0,
      candidateIds: match ? ['demo-gap'] : [], flaggedCandidateIds:match && i % 2 ? ['demo-gap'] : []};
  });
  const table = {runId:report.runId, packet:manifest.packet, tiles};
  const metrics = {packet:manifest.packet, baselineRunId:report.runId,
    method:{confidenceMaximumByteExclusive:200, baselineOnly:true},
    cases:tiles.filter(t => audit.has(t.tileId)).map(({caseId,tileId,uncertainPixels,sidewalkPixels}) =>
      ({caseId,tileId,uncertainPixels,sidewalkPixels,confidenceValidPixels:65536}))};
  if (empty) report.candidates = [];
  else report.candidates[0].caseIds = tiles.filter(t => t.candidateIds.length).map(t => t.caseId);
  // Build-time cross-checks prevent silent mixing of runs and support sets.
  const check = (data, measures = metrics) => classification(data, manifest, measures, report, Boolean);
  const replaceFirst = changes => ({...table,tiles:[{...tiles[0],...changes},...tiles.slice(1)]});
  assert.throws(() => check({...table,runId:'other'}), /baseline/);
  assert.throws(() => check({...table,packet:'other'}), /packet/);
  assert.throws(() => check({...table,snapshot:'different'}), /baseline/);
  assert.throws(() => check(replaceFirst({tileId:tiles[1].tileId})), /duplicate/);
  assert.throws(() => check(replaceFirst({candidateIds:['demo-gap']})), /Invalid/);
  assert.throws(() => check(replaceFirst({flaggedCandidateIds:['demo-gap']})), /Invalid/);
  assert.throws(() => check(table, {cases:[{...metrics.cases[0],uncertainPixels:0}]}), /audit evidence/);
  if (!empty) assert.throws(() => check({...table,tiles:tiles.slice(0,-2)}), /agent report/);

  write('baseline-metrics.json', metrics);
  write('tile-classification.json', table);
  write('agent-report.json', report);
  execFileSync(process.execPath, [path.join(__dirname,'../build.cjs'),output,packet,frontend,'test-area']);
  return {output, report, tiles};
}

async function run(empty) {
  const {output,report,tiles} = build(empty);
  const win = new JSDOM('<main></main><div id="pcpresizable"><svg id="plot"><g class="autkAxisLabels"><text class="axis-label">Driveway gap</text></g></svg></div><div id="map"><canvas></canvas></div>',
    {url:'http://127.0.0.1:8091/dataflow/test', runScripts:'outside-only', pretendToBeVisual:true}).window;
  global.window = win;
  global.document = win.document;
  win.CSS = {escape:s => s};
  win.React = app('react');
  const root = app('react-dom/client').createRoot(document.querySelector('main'));
  const canvas = document.querySelector('canvas');
  Object.defineProperties(canvas, {offsetWidth:{value:800},offsetHeight:{value:600}});
  canvas.getBoundingClientRect = () => ({width:800,height:600});
  const matrix = [0.001,0,0,0, 0,0.001,0,0, 0,0,1,0, 0,0,0,1];
  let reset = 0, selection, hook, result, axis;
  const map = {canvas, layerManager:{origin:[0,0], layers:[]},renderer:{pixelWidth:800,pixelHeight:600},
    requestRender:()=>{},camera:{getViewProjectionMatrix:()=>matrix, getNear:()=>1,getFar:()=>300000,
      getFovyRadians:()=>1, resetCamera:()=>reset++, resize:()=>{}}};
  win.curioRecifeLiveMap = {editMap:() => map};
  win.curio = {registerBehavior:(name,fn) => {
    assert.equal(name,'curio.tile2net-typology-review.test-area/review'); hook=fn;
  },backendUrl:win.location.origin,getAuthToken:()=>'test'};
  const config = {mapNodeId:'map',pcpNodeId:'pcp',localTileBounds:bounds,requireTileClassification:true,expectedTileCount:tiles.length};
  const data = {nodeId:'studio',input:read('baseline.json'),outputCallback:(_,v)=>{result=v;},interactionsCallback:v=>{selection=v.autk_selection;}};
  let code = JSON.stringify({...config,expectedTileCount:600});
  const App = () => hook(data,{code,setOutput:()=>{}}).contentComponent;
  const wait = () => new Promise(resolve=>setTimeout(resolve,100));
  const button = label => [...document.querySelectorAll('main button')].find(b=>b.textContent===label);
  const outlines = () => document.querySelector('[data-typology-pcp-matches]');
  let reads = 0;
  win.HTMLCanvasElement.prototype.getContext = () => null;
  win.fetch = async (url, opts={}) => {
    const target = new URL(url,win.location.href);
    assert.equal(target.origin, win.location.origin);
    if (target.pathname === '/api/projects/test') {
      const nodes = [{id:'pcp',type:'curio.builtin/autk-grammar',content:JSON.stringify(read('pcp.json'))}];
      return {ok:true,json:async()=>({spec:{dataflow:{nodes,edges:[{source:'studio',sourceHandle:'out',target:'pcp'}]}}})};
    }
    if (opts.method==='POST') {
      axis = JSON.parse(JSON.parse(opts.body).code).plot.axis;
      return {ok:true};
    }
    reads++;
    return {ok:false};
  };
  try {
    win.eval(fs.readFileSync(path.join(output,'scripts/behaviors.js'),'utf8'));
    root.render(win.React.createElement(App));
    await wait();
    assert.match(document.querySelector('main').textContent,/matching this workflow and area/);
    code = JSON.stringify(config);
    root.render(win.React.createElement(App));
    for (let n=0; n<40 && !result; n++) await wait();
    assert.equal(result?.data.features.length, tiles.length);
    assert.deepEqual(axis,['Sidewalk pixels','Uncertain pixels','Unresolved',...(empty?[]:['Driveway gap'])]);
    assert.match(document.querySelector('main').textContent,/0 \/ 2 audited/);
    if (!empty) {
      const props = result.data.features.map(f=>f.properties);
      assert.equal(props[0].Unresolved,1);
      assert.deepEqual(Array.from(props.slice(0,4),p=>p['Driveway gap']),[-1,0,0,1]);
      const members = report.candidates[0].caseIds;
      button('Show matches on map').click();
      await wait();
      assert.deepEqual(Array.from(selection.data,p=>p.case_id), members);
      const outline = outlines().querySelector('path');
      assert.equal(outline.getAttribute('d').split('M').length-1,members.length);
      const before = outline.getAttribute('transform');
      matrix[12] = 0.1;
      await wait();
      assert.notEqual(outline.getAttribute('transform'),before);
      button('T3').click();
      await wait();
      assert.equal(reset,1);
      assert.equal(reads,0);
      button('Flags only').click();
      await wait();
      assert.deepEqual(Array.from(selection.data,p=>p.case_id),
        tiles.filter(t=>t.flaggedCandidateIds.length).map(t=>t.caseId));
      document.querySelector('.axis-label').dispatchEvent(new win.MouseEvent('click',{bubbles:true}));
      await wait();
      assert.deepEqual(Array.from(selection.data,p=>p.case_id), members);
      document.querySelector('.axis-label').dispatchEvent(new win.MouseEvent('click',{bubbles:true}));
      await wait();
      assert.equal(outlines(),null);
      assert.equal(selection.type,'UNDETERMINED');
    } else assert.match(document.querySelector('main').textContent,/No recurring pattern/);
    data.interactions = [{nodeId:'pcp',details:{autk_selection:{type:'POINT',layerRef:'west_loop_typology_metrics',data:[{case_id:'T1'}]}}}];
    root.render(win.React.createElement(App));
    await wait();
    assert.equal(outlines().dataset.typologyPcpMatches,'19/262141/262140');
    button('Start audit').click();
    await wait();
    assert.equal(outlines(),null);
    assert.equal(reads,1);
    assert.doesNotMatch(document.querySelector('main').textContent,/Driveway gap|T3\b/);
    console.log('Passed 9,200 tile projection, two-case audit, map and PCP with ' + report.candidates.length + ' candidate(s).');
  } finally {root.unmount(); win.close();}
}

run(false).then(()=>run(true)).catch(e=>{console.error(e); process.exitCode=1;})
  .finally(()=>fs.rmSync(dir,{recursive:true,force:true}));
