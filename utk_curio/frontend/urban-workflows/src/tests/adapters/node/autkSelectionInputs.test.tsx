/**
 * Which of an Autark node's inputs a person's selection is of, as the line
 * their message to an agent carries says it (`viewSelections.liveSelections`).
 * A pick or a brush is on one table, which one input brought: `input_1`, or a
 * layer of its own name. The line names that input by its place, whichever
 * layer of the map names key columns, so the server reads the rows there and
 * not in the input an agent's selection would go into. A Data Pool is one
 * input, however many it takes and whatever tabs it hands on. A node of one
 * input names none, whatever tables it brings, and neither does a table no
 * input brought.
 *
 * The grammar is the stand-in of _support/autkNodeMocks.
 */
import { act } from '@testing-library/react';

jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock('../../../JavaScriptInterpreter', () => ({
  JavaScriptInterpreter: class { },
}));
jest.mock(
  '@urban-toolkit/autk-grammar',
  () => require('../../_support/autkNodeMocks').autkGrammarModule,
  { virtual: true },
);
jest.mock('@urban-toolkit/autk-compute', () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });

import cases from '../../../hook/dataPoolHandOn.cases.json';
import { circleOfTable } from '../../../utils/autkInput';
import { liveSelections, recordViewSelection, resetViewSelections } from '../../../utils/references/viewSelections';
import { flowEdges, grammarRuns as mockRuns, inputsByPath, resetAutkNodeMocks } from '../../_support/autkNodeMocks';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';

const NODE = 'map-1';
const points = (rows: object[]) => ({
  type: 'FeatureCollection',
  features: rows.map((properties, n) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [n, 0] }, properties })),
});
/** Two tables whose rows go by the same ids, 0 and 1. */
const BUILDINGS = points([{ id: 0, height: 150 }, { id: 1, height: 40 }]);
const TREES = points([{ id: 0, kind: 'oak' }, { id: 1, kind: 'elm' }]);
const frame = (data: object) => ({ dataType: 'geodataframe', data });

const several = (...paths: string[]) => ({ dataType: 'outputs', data: paths.map((path) => ({ path, dataType: 'geodataframe' })) });
const TWO = several('buildings', 'trees');
/** A map of both, whose picks are on the second and whose first alone names its key column. */
const PICKS_THE_SECOND = {
  map: { layerRefs: [{ dataRef: 'input_0', selectFields: ['id'] }, { dataRef: 'input_1', isPick: true }] },
};

type Run = (typeof mockRuns)[number];

/** The node's first *count* circles, each connected. */
const wired = (count: number) => Array.from({ length: count }, (_, circle) => (
  { id: `e${circle}`, source: `n${circle}`, target: NODE, targetHandle: circle ? `in_${circle}` : 'in' }));

/** What a message says is selected once *select* selected in the node, fed *input* and drawing *spec*. */
async function selected(input: unknown, spec: object, select: (run: Run) => void) {
  const node = mountAutkNode(NODE, undefined, { input });
  await node.run(spec);
  expect(node.lastOutput()).toEqual({ code: 'success', content: '' });
  act(() => select(mockRuns[0]));
  const sent = node.interactions.mock.calls;
  recordViewSelection(NODE, sent[sent.length - 1][0]);
  return liveSelections();
}

beforeEach(() => {
  resetAutkNodeMocks();
  resetViewSelections();
  flowEdges.current = wired(2);
  inputsByPath.current = {
    buildings: frame(BUILDINGS),
    trees: frame(TREES),
    layer: { dataType: 'list', data: [{ name: 'street_trees', type: 'points', geojson: TREES }] },
    pair: { dataType: 'outputs', data: [frame(BUILDINGS), frame(TREES)] },
  };
  stubWebGpu();
});

afterEach(unstubWebGpu);

test("a pick in a map's second layer names the second input, though the first layer alone names selectFields", async () => {
  expect(await selected(TWO, PICKS_THE_SECOND, (run) => run.pickOn(0, 'input_1', [1]))).toEqual([
    { node: NODE, field: 'id', inputs: [1], rows: 1, keys: [1] },
  ]);
});

test.each([
  ['no selectFields', {}, { field: 'id', keys: [1] }],
  ["the picked layer's selectFields", { selectFields: ['kind'] }, { field: 'kind', keys: ['elm'] }],
])('so does one on a map that names %s', async (_name, more, named) => {
  const spec = { map: { layerRefs: [{ dataRef: 'input_0' }, { dataRef: 'input_1', isPick: true, ...more }] } };
  expect(await selected(TWO, spec, (run) => run.pickOn(0, 'input_1', [1]))).toEqual([
    { node: NODE, ...named, inputs: [1], rows: 1 },
  ]);
});

test('a brush in one of several views names the input its plot draws', async () => {
  const views = {
    map: { id: 'city', layerRefs: [{ dataRef: 'input_0', isPick: true }] },
    plot: { id: 'kinds', dataRef: 'input_1', mark: 'bar', axis: ['kind'], events: ['click'] },
  };
  expect(await selected(TWO, views, (run) => {
    run.pickOn('city', 'input_0', [1]);
    run.brushOn('kinds', [0]);
  })).toEqual([
    { node: NODE, view: 'city', field: 'id', inputs: [0], rows: 1, keys: [1] },
    { node: NODE, view: 'kinds', field: 'id', inputs: [1], rows: 1, keys: [0] },
  ]);
});

test.each(['street_trees', 'input_1'])('a layer an input brings under a name of its own is that input\'s, read as %s', async (dataRef) => {
  const input = { dataType: 'outputs', data: [{ path: 'buildings', dataType: 'geodataframe' }, { path: 'layer', dataType: 'list' }] };
  const spec = { map: { layerRefs: [{ dataRef: 'input_0' }, { dataRef, isPick: true }] } };
  expect(await selected(input, spec, (run) => run.pickOn(0, dataRef, [0]))).toEqual([
    { node: NODE, field: 'id', inputs: [1], rows: 1, keys: [0] },
  ]);
});

const table = (path: string) => ({ path, dataType: 'geodataframe' });
/** What a Data Pool of three inputs, one with no features, hands on: its two tabs, and beside them its inputs (dataPoolByTabs.test.tsx holds a pool to both). */
const [{ sent: ofThree }] = cases.byTabs;
const TWO_TABS = { ...ofThree.tabs, gathered: ofThree.pool!.data };
/** The same of two inputs, the first with no features. */
const ONE_TAB = { ...frame(BUILDINGS), filename: 'buildings', gathered: [table('empty'), table('buildings')] };

test.each<[string, object[], string, number]>([
  // A map draws no layer of a pool of several tabs beside another input: that input's are picked.
  ['after a Data Pool of two tabs', [TWO_TABS, table('trees')], 'input_1', 1],
  ['before one', [table('trees'), TWO_TABS], 'input_0', 0],
  ['after the one tab of a Data Pool of two inputs', [ONE_TAB, table('trees')], 'input_1', 1],
  ['the one tab of a Data Pool of two inputs', [ONE_TAB, table('trees')], 'input_0', 0],
])('of two inputs a pick names the one it is in: %s', async (_name, data, dataRef, place) => {
  const spec = { map: { layerRefs: [{ dataRef, isPick: true }] } };
  expect(await selected({ dataType: 'outputs', data }, spec, (run) => run.pickOn(0, dataRef, [1]))).toEqual([
    { node: NODE, field: 'id', inputs: [place], rows: 1, keys: [1] },
  ]);
});

test.each([
  ['one table', { path: 'trees', dataType: 'geodataframe' }, 'input_0'],
  // One output that holds two tables, as a tuple a node returned does.
  ['a tuple', { path: 'pair', dataType: 'outputs' }, 'input_1'],
  // Its tabs, which need not be one to an input the pool takes.
  ['the tabs of a Data Pool', { dataType: 'outputs', data: [frame(BUILDINGS), frame(TREES)] }, 'input_1'],
])('a node with one connection names no input: %s', async (_name, input, dataRef) => {
  flowEdges.current = wired(1);
  const spec = { map: { layerRefs: [{ dataRef, isPick: true }] } };
  expect(await selected(input, spec, (run) => run.pickOn(0, dataRef, [1]))).toEqual([
    { node: NODE, field: 'id', rows: 1, keys: [1] },
  ]);
});

test('a table no input brought, as one the document loads, is of none', () => {
  const of = (name: string | null, circle: number, workspace?: string) => ({
    name, circle, index: circle, fromBundle: true, ...(workspace ? { workspace } : {}),
  }) as any;
  const frames = [of(null, 0), of('roads', 1), of('roads', 2), of('parks', 3, 'east')];
  expect(circleOfTable(frames, 'input_0')).toBe(0);
  // Two inputs bring a layer of one name: it is the first's, and the second is known by its input's name.
  expect([circleOfTable(frames, 'roads'), circleOfTable(frames, 'input_2')]).toEqual([1, 2]);
  expect([circleOfTable(frames, 'east/parks'), circleOfTable(frames, 'parks')]).toEqual([3, undefined]);
  expect(circleOfTable(frames, 'table_osm_buildings')).toBeUndefined();
});
