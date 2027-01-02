/**
 * What an Autark node that only loads data asks the server for, by whose
 * canvas it is on (adapters/node/autkGrammarBehavior, `runDataInBackend`).
 *
 * The page compiles the node's document with its own bundle, so the code it
 * posts is never the text the server's compiler gives, by which a dataflow's
 * results are kept. On a canvas someone only watches, the request also names
 * the dataflow, the node's own type and the document, which the server
 * compiles itself: an unchanged loader is then answered with its stored
 * result, and a node of the owner's package below one that ran again is told
 * that nothing changed (backend link_package_nodes.py). A hosted guest's
 * request on one of Curio's dataflows says the same (`namesItsLoad`). On every
 * other canvas the request is what it was.
 *
 * The real node behavior and interpreter; the server is a fake behind `fetch`.
 */
jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock(
  '@urban-toolkit/autk-grammar',
  () => require('../../_support/autkNodeMocks').autkGrammarModule,
  { virtual: true },
);
jest.mock('@urban-toolkit/autk-compute', () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });

import { JavaScriptInterpreter } from '../../../JavaScriptInterpreter';
import type { AutkBehaviorOptions } from '../../../adapters/node/autkGrammarBehavior';
import cases from '../../../hook/dataPoolHandOn.cases.json';
import { clearCurrentProject, setCurrentProject } from '../../../registry/projectPackagesStore';
import { nodeInputFromSlots } from '../../../utils/inputSlots';
import { runsAbove } from '../../../utils/nodeRunRequest';
import { resetAutkNodeMocks } from '../../_support/autkNodeMocks';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';

/** A loader alice saved into a package of her own. */
const LOADER = 'ai.test.flood-tools/wells@1';
const FLOW = 'alices-flood';
const WELLS = { data: [{ type: 'csv', csvFileUrl: 'data/wells.csv', outputTableName: 'wells' }] };
/** The document as the editor hands it to a run, laid out as it was written. */
const WRITTEN = JSON.stringify(WELLS, null, 2);
const WATCHED: AutkBehaviorOptions = { dataflowId: FLOW, watched: true, namesItsLoad: true };

let sent: any[] = [];
const realFetch = global.fetch;

beforeEach(() => {
  resetAutkNodeMocks();
  stubWebGpu();
  setCurrentProject(FLOW, []);
  sent = [];
  global.fetch = jest.fn(async (_url: string, init: { body: string }) => {
    sent.push(JSON.parse(init.body));
    const output = { path: `art-${sent.length}`, dataType: 'list' };
    return { ok: true, status: 200, json: async () => ({ stdout: [], stderr: '', output }) };
  }) as any;
});
afterEach(() => {
  unstubWebGpu();
  clearCurrentProject();
  global.fetch = realFetch;
});

function mount(options: AutkBehaviorOptions, input: unknown = '') {
  return mountAutkNode('wells', undefined, {
    input, options, data: { nodeType: LOADER, jsInterpreter: new JavaScriptInterpreter() },
  });
}

/** What a canvas nobody only watches asks for: the code alone, as Curio's own Autark node. */
const AS_EVER = {
  code: expect.stringContaining('@urban-toolkit/autk-db'), input: '', inputTypes: [],
  nodeType: 'curio.builtin/autk-grammar', nodeId: 'wells', saveOutputDataset: false,
};

test('on a watched canvas it names the dataflow, its own type and its document, which its run is told by', async () => {
  const node = mount(WATCHED);

  await node.run(WRITTEN);

  expect(node.lastOutput()).toMatchObject({ code: 'success' });
  expect(sent).toEqual([{ ...AS_EVER, dataflowId: FLOW, nodeType: LOADER, loads: WRITTEN }]);
  expect(runsAbove({ path: 'art-1' })).toEqual([{
    output: 'art-1', language: 'javascript', code: '', nodeType: LOADER, nodeId: 'wells', input: '', loads: WRITTEN,
  }]);
});

test("so does a hosted guest's on one of Curio's dataflows", async () => {
  await mount({ dataflowId: FLOW, namesItsLoad: true }).run(WRITTEN);

  expect(sent).toEqual([{ ...AS_EVER, dataflowId: FLOW, nodeType: LOADER, loads: WRITTEN }]);
});

test('so does one wired to rows that no stored output holds, none of which it reads', async () => {
  const node = mount(WATCHED, { dataType: 'dataframe', data: { rain: [3] } });

  await node.run(WRITTEN);

  expect(sent).toEqual([{ ...AS_EVER, dataflowId: FLOW, nodeType: LOADER, loads: WRITTEN }]);
});

test('one of two circles says how many there are, by which its code finds the table of each and the server compiles it too', async () => {
  const circles = ['art-blocks', 'art-calls'].map((path) => ({ path, dataType: 'geodataframe' }));
  const near = JSON.stringify({ data: [{ type: 'nearby', dataRef: 'input_0', joinDataRef: 'input_1', distance: 20, sum: ['value'] }] });
  const asked = { ...AS_EVER, input: { dataType: 'outputs', data: circles } };
  for (const options of [WATCHED, { dataflowId: FLOW }]) await mount(options, nodeInputFromSlots(circles, [0, 1])).run(near);

  expect(sent).toEqual([{ ...asked, dataflowId: FLOW, nodeType: LOADER, loads: near, circles: 2 }, asked]);
  for (const { code } of sent) expect(code).toContain('__inputs, __inputTables, true)');
});

test.each<[string, AutkBehaviorOptions]>([
  ["the owner's canvas or an invited editor's", { dataflowId: FLOW }],
  ['a canvas never saved', {}],
])('guard: on %s it asks as ever', async (_whose, options) => {
  await mount(options).run(WRITTEN);

  expect(sent).toEqual([AS_EVER]);
});

test('guard: a map that also loads data asks for its load as ever on a watched canvas, where its rows go by its step', async () => {
  await mount(WATCHED).run({ ...WELLS, map: { layerRefs: [{ dataRef: 'wells' }] } });

  expect(sent[0]).toEqual(AS_EVER);
});

test.each<[string, object]>([
  ['only loads data', {}],
  ['draws what it loads', { map: { layerRefs: [{ dataRef: 'density' }] } }],
])('below a Data Pool of several inputs, one that %s posts them for their tabs, by whose places it names the tables it reads', async (_kind, drawn) => {
  const [, { sent: { tabs, pool }, calls }] = cases.byTabs;
  const layers = Object.values(calls).map((names: string[] = []) => ({
    dataType: 'geodataframe',
    data: { type: 'FeatureCollection', features: names.map((name) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [-87.62, 41.88] }, properties: { name } })) },
  }));
  const heatmap = { type: 'heatmap', joinDataRef: 'input_1', outputTableName: 'density', near: { distance: 200 }, grid: { rows: 2, columns: 2 } };

  // As the pool hands them on, its inputs named beside them.
  await mount({ dataflowId: FLOW }, { dataType: 'outputs', data: layers, gathered: pool!.data }).run({ data: [heatmap], ...drawn });

  expect(sent[0].code).toContain('"name":"input_1"');
  expect(sent[0].input).toEqual(tabs);
});

test('what it loaded before the room named the tab a watcher is asked for again, then kept', async () => {
  const options: AutkBehaviorOptions = { dataflowId: FLOW };
  const node = mount(options);
  await node.run(WRITTEN);

  Object.assign(options, WATCHED);
  node.rerender();
  for (let time = 0; time < 2; time += 1) await node.run(WRITTEN);

  expect(sent.map(({ loads }) => loads)).toEqual([undefined, WRITTEN]);
});
