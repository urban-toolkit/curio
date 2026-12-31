/**
 * A map's lens across the runs of its node (adapters/node/autkMapLens): the
 * node reads the table the lens starts at, and puts the lens where a person
 * left it as each run ends, unless the document now starts it elsewhere. A
 * lens with nowhere to start is left out, which the node says, and one that
 * maps share outlives the map that gave it its place.
 *
 * The grammar is the stand-in of _support/autkNodeMocks, whose maps stand the
 * lens where each test says the run starts it, and share one as autk-grammar's
 * do: a lens moved on one map moves on the others.
 */
jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock('../../../JavaScriptInterpreter', () => ({ JavaScriptInterpreter: class { } }));
jest.mock('@urban-toolkit/autk-grammar', () => ({
  ...require('../../_support/autkNodeMocks').autkGrammarModule,
  applyCamera: jest.fn(),
}), { virtual: true });
jest.mock('@urban-toolkit/autk-core', () => require('../../_support/autkComputeStandIns').autkCoreBuild(), { virtual: true });
jest.mock('@urban-toolkit/autk-compute', () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });
jest.mock('@urban-toolkit/autk-db', () => ({}), { virtual: true });

import { lensesAtHand } from '../../../adapters/node/autkMapLens';
import { drawnMaps, grammarRuns, inputsByPath, resetAutkNodeMocks } from '../../_support/autkNodeMocks';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';

type Box = [west: number, south: number, east: number, north: number];

/** Where the next run starts each map's lens, by the map's place: null for a map without one. */
let starts: Array<Box | null> = [];

/** The maps of one run, which share a lens. */
let sharing: any[] = [];

/** Map *index* of a run, laid out nowhere, so no view of it is kept. */
function lensMap(index: number) {
  if (index === 0) sharing = [];
  const map: any = {
    lens: starts[index] ? [...starts[index]!] : null,
    setLens: jest.fn((bounds: Box) => { for (const each of map.run) if (each.lens) each.lens = [...bounds]; }),
    run: sharing,
    layerManager: { layers: [] },
    canvas: { offsetWidth: 0, offsetHeight: 0 },
    requestRender: jest.fn(),
    updateRenderInfo: jest.fn(),
    destroy: jest.fn(),
  };
  sharing.push(map);
  return map;
}

const REGION: Box = [0, 0, 10, 10], MOVED: Box = [40, 30, 55, 42], ELSEWHERE: Box = [100, 0, 110, 10];

const square = (x: number) => ({
  type: 'Feature', properties: {},
  geometry: { type: 'Polygon', coordinates: [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 1], [x, 0]]] },
});
/** What the node above hands on: a table by each name, of areas, with the rows given it. */
const feed = (tables: Record<string, object[] | null>) => {
  inputsByPath.current = {
    'art-lens': {
      dataType: 'outputs',
      data: Object.entries(tables).map(([layerName, features]) => (features === null
        ? { dataType: 'dataframe', data: { name: ['a'] }, layerName }
        : { dataType: 'geodataframe', data: { type: 'FeatureCollection', features }, layerName, layerType: 'polygons' })),
    },
  };
};
const mount = (id: string) => mountAutkNode(id, undefined, { input: { path: 'art-lens', dataType: 'outputs' } });

const LAYERS = [{ dataRef: 'rain' }, { dataRef: 'humidity', isLens: true }];
const withLens = (lens: object = { dataRef: 'region' }) => ({ map: { lens, layerRefs: LAYERS } });

beforeEach(() => {
  resetAutkNodeMocks();
  stubWebGpu();
  starts = [REGION];
  drawnMaps.makeEach = lensMap;
  feed({ rain: [square(0)], humidity: [square(0)], region: [square(0)] });
});

afterEach(unstubWebGpu);

/** The lens of each map of the node's last run. */
const lensesNow = () => grammarRuns[grammarRuns.length - 1].maps.map(({ lens }) => lens);

test('hands the grammar the table a lens starts at, which no layer draws', async () => {
  const node = mount('lens-table');
  await node.run(withLens());

  expect(node.lastOutput()).toEqual({ code: 'success', content: '' });
  expect(grammarRuns[0].spec.data.map((source: any) => source.outputTableName).sort()).toEqual(['humidity', 'rain', 'region']);
  expect(lensesNow()).toEqual([REGION]);
});

test('a lens stays where a person left it, until the place it starts at moves', async () => {
  const node = mount('lens-left');
  await node.run(withLens());
  grammarRuns[0].maps[0].setLens(MOVED);

  // A run of the same place, such as a widget's, and one more that nobody touched the lens after.
  await node.run(withLens());
  expect(lensesNow()).toEqual([MOVED]);
  await node.run(withLens());
  expect(lensesNow()).toEqual([MOVED]);

  // Left out, then back: its place is kept meanwhile.
  starts = [null];
  await node.run(withLens({ dataRef: 'region', isSkip: true }));
  expect(lensesNow()).toEqual([null]);
  starts = [REGION];
  await node.run(withLens());
  expect(lensesNow()).toEqual([MOVED]);

  // The region it starts at moved: the lens goes with it, and stays there.
  starts = [ELSEWHERE];
  await node.run(withLens());
  expect(lensesNow()).toEqual([ELSEWHERE]);
  await node.run(withLens());
  expect(lensesNow()).toEqual([ELSEWHERE]);
});

test('a lens that maps share stays on all of them, run after run', async () => {
  starts = [REGION, REGION];
  const node = mount('lens-shared');
  const shared = { map: [{ id: 'before', lens: { dataRef: 'region' }, layerRefs: LAYERS }, { lens: 'before', layerRefs: LAYERS }] };
  await node.run(shared);
  grammarRuns[0].maps[1].setLens(MOVED);
  for (let run = 0; run < 2; run += 1) {
    await node.run(shared);
    expect(lensesNow()).toEqual([MOVED, MOVED]);
  }
});

test('says when the place a lens starts at has no rows, or cannot be read, and leaves the lens out', async () => {
  feed({ rain: [square(0)], humidity: [square(0)], region: [] });
  starts = [null];
  const node = mount('lens-of-no-rows');
  await node.run(withLens());
  expect(node.lastOutput()).toEqual({ code: 'success', content: 'The map has no lens: region, where it starts, has no rows.' });
  expect(grammarRuns[0].spec.map.lens).toEqual({ dataRef: 'region', isSkip: true });

  feed({ rain: [square(0)], humidity: [square(0)], region: null });
  const unread = mount('lens-of-no-shapes');
  await unread.run(withLens());
  expect(unread.lastOutput()).toMatchObject({ code: 'success' });
  expect(unread.lastOutput().content).toMatch(/^The map has no lens: region, where it starts, cannot be read\. .*region has no geometry column/);
});

test('a map keeps the lens of one that has nothing to draw', async () => {
  feed({ rain: [square(0)], humidity: [square(0)], region: [square(0)], snow: [] });
  const node = mount('lens-of-a-map-left-out');
  await node.run({ map: [
    { id: 'before', lens: { dataRef: 'region' }, layerRefs: [{ dataRef: 'snow' }] }, { lens: 'before', layerRefs: LAYERS },
  ] });
  expect(node.lastOutput()).toMatchObject({ code: 'success' });
  expect(grammarRuns[0].spec.map).toEqual({ lens: { dataRef: 'region' }, layerRefs: LAYERS });
});

describe('the maps drawn when the one whose lens they share is left out', () => {
  const LENS = { bbox: [0, 0, 1, 1] };
  const owner = { id: 'before', lens: LENS };
  const lensesOf = (...drawn: object[]) =>
    lensesAtHand(drawn.map((entry) => ({ entry })), [owner, ...drawn]).map(({ entry }: { entry: any }) => entry.lens);

  test('share the lens of the first with an id, or else each start one there', () => {
    expect(lensesOf({ lens: 'before' }, { id: 'after', lens: 'before' }, { id: 'last', lens: 'before' })).toEqual(['after', LENS, 'after']);
    expect(lensesOf({ lens: 'before' }, { lens: 'before' })).toEqual([LENS, LENS]);
  });

  test('are as they are written when it is drawn, and so is a map with a lens of its own', () => {
    expect(lensesOf(owner, { lens: 'before' }, { lens: { dataRef: 'region' } }, {})).toEqual([LENS, 'before', { dataRef: 'region' }, undefined]);
  });
});
