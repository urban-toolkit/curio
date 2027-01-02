/**
 * The seven maps of the Street Marks package (packages/curio.street-marks@1),
 * as they ship: each document with its widgets' values and its inputs' names
 * written in, as the page writes them before a run, over three blocks of street
 * and three corners whose marks are counted by hand.
 *
 * - As it comes, a map draws a mark for each row, or says that it draws none:
 *   a grid, a chart and a ring wait for their columns.
 * - With a column in its fields, it draws a mark where the column has a value.
 * - A city on the second circle lies under the marks, whatever it is called,
 *   and its buildings stand or lie flat. Without one, the map shows tiles.
 * - The tilt is the camera's, and a click on a mark lights its street in the
 *   map linked to it.
 * - What a map cannot draw, it says in words that the package's skill explains.
 *
 * The grammar and its maps are the builds the app bundles
 * (_support/autkMapWithoutGpu), so each layer read here is one autk-map made.
 * The documents are held to the grammar's schema, and the three nodes that make
 * tables run, in pytest (test_packages/test_street_marks_package.py and
 * test_street_marks_tables.py).
 */
jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock('../../../JavaScriptInterpreter', () => ({ JavaScriptInterpreter: class { } }));
jest.mock('@urban-toolkit/autk-grammar', () => require('../../_support/autkComputeStandIns').grammarBuild(), { virtual: true });
jest.mock('@urban-toolkit/autk-compute', () => require('../../_support/autkComputeStandIns').autkComputeModule, { virtual: true });
jest.mock('@urban-toolkit/autk-core', () => require('../../_support/autkComputeStandIns').autkCoreBuild(), { virtual: true });
jest.mock('@urban-toolkit/autk-map', () => require('../../_support/autkMapWithoutGpu').autkMapWithoutGpu(), { virtual: true });
jest.mock('@urban-toolkit/autk-plot', () => require('../../_support/autkComputeStandIns').autkPlotModule, { virtual: true });
jest.mock('@urban-toolkit/autk-db', () => require('../../_support/autkDbOfMaps').autkDbOfMaps, { virtual: true });

import fs from 'fs';
import path from 'path';
import { act } from '@testing-library/react';
import { MapEvent } from '@urban-toolkit/autk-map';
import { deliveriesOver, routesOfEdge } from '../../../providers/flow/interactionRoutes';
import { circlesThatMayStayEmpty } from '../../../utils/inputSlots';
import { describeReferenceProblems, resolveReferences } from '../../../utils/references/codeReferences';
import { columnsOfPreview, readInputPreview } from '../../../utils/references/inputScope';
import { layersOf, layOutCanvases, mapsMade } from '../../_support/autkMapWithoutGpu';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';
import { apiModule, inputsByPath, resetAutkNodeMocks } from '../../_support/autkNodeMocks';
import { REPO_ROOT } from '../../_support/workflowPaths';

const PACKAGE = path.join(REPO_ROOT, 'packages', 'curio.street-marks@1');
const { templates } = JSON.parse(fs.readFileSync(path.join(PACKAGE, 'manifest.json'), 'utf8'));
const templateOf = (id: string) => templates.find((template: any) => template.id === id);
const MAPS: string[] = templates.filter(({ category }: any) => category === 'vis_grammar').map(({ id }: any) => id);
/** What the skill says of each thing a node can stop with. */
const STOPS = fs.readFileSync(path.join(PACKAGE, 'skills', 'street-marks', 'SKILL.md'), 'utf8').split('\n### When one stops\n')[1].replace(/\\\*/g, '*');

type Values = Record<string, unknown>;
/** What the rows hold, of three blocks and of three corners alike. Nobody looked at the third, and no noise was measured at the second. */
const ROWS: Values[] = [
  { name: 'Ash', kind: 'broken', crimes: 4, noise: 60, lanes: 2, looked: 1, '2020_jan': 1, '2020_feb': 2, '2021_jan': 3, '2021_feb': 4 },
  { name: 'Ash', kind: 'blocked', crimes: 2, noise: null, lanes: 4, looked: 1, '2020_jan': 2, '2020_feb': 0, '2021_jan': 1, '2021_feb': 5 },
  { name: 'Birch', kind: 'broken', crimes: 0, noise: 75, lanes: 0, looked: null, '2020_jan': 0, '2020_feb': 0, '2021_jan': 0, '2021_feb': 2 },
];
/** A place in the map's units, east and north of the town's corner. */
const at = (east: number, north: number) => [-9757000 + east, 5113000 + north];
const collection = (features: object[]) =>
  ({ type: 'FeatureCollection', features, crs: { type: 'name', properties: { name: 'urn:ogc:def:crs:EPSG::3395' } } });
/** A table as an Autark node that runs on the server hands it on: its one layer, by its name. */
const handed = (...layers: Array<[name: string, type: string, features: object[]]>) =>
  ({ dataType: 'list', data: layers.map(([name, type, features]) => ({ name, type, geojson: collection(features) })) });
/** The pieces under the name Add Nearby gives back, and the corners under that of Street Corners. */
const PIECES = handed(['input_0', 'polylines', ROWS.map((row, i) => ({
  type: 'Feature', geometry: { type: 'LineString', coordinates: [at(300 * i, 0), at(300 * i, 250)] },
  properties: { piece_id: `piece ${i}`, street_id: `street ${i >> 1}`, bearing: 0, length: 186, ...row },
}))]);
const CORNERS = handed(['corners', 'points', ROWS.map((row, i) => ({
  type: 'Feature', geometry: { type: 'Point', coordinates: at(300 * i, 0) }, properties: { corner_id: `${i}`, pieces: i + 1, ...row },
}))]);

const square = (side: number) => ({ type: 'Polygon', coordinates: [[at(0, 0), at(side, 0), at(side, side), at(0, side), at(0, 0)]] });
const feature = (geometry: object, properties: Values = {}) => [{ type: 'Feature', geometry, properties }];
const LAYERS: Record<string, [type: string, features: object[]]> = {
  surface: ['surface', feature(square(250))], parks: ['parks', feature(square(80))], water: ['water', feature(square(60))],
  roads: ['roads', feature({ type: 'LineString', coordinates: [at(0, 0), at(0, 250)] })], buildings: ['buildings', feature(square(40), { building_id: 1, height: 12 })],
};
/** A city of the layers *kinds*, as an Autark node that loads OpenStreetMap hands them on. */
const city = (prefix: string, ...kinds: string[]) => handed(...kinds.map((kind): [string, string, object[]] => [`${prefix}${kind}`, ...LAYERS[kind]]));

/** What the node says once it drew all that its document asks for, and when its map has no mark to draw. */
const DREW = { code: 'success', content: '' };
const NO_MARK = { code: 'success', content: 'The map draws no mark: a column or a size is missing, or every value of the column is 0.' };

/** The input of a node of *circles*: each one's output as the sandbox keeps it, by its path. */
function bring(...circles: Array<{ dataType: string }>): any {
  inputsByPath.current = { ...inputsByPath.current, ...Object.fromEntries(circles.map((output, i) => [`art-${i}`, output])) };
  const paths = circles.map(({ dataType }, i) => ({ path: `art-${i}`, dataType }));
  return paths.length === 1 ? paths[0] : { dataType: 'outputs', data: paths };
}

/** The document of the node *id* as a run gets it over *input*, its widgets at *values*, and why it does not run, when it does not. */
async function filled(id: string, input: any, values: Values) {
  const { source, widgets, inputPorts } = templateOf(id);
  const circles = input.dataType === 'outputs' ? input.data : [input];
  const inputs = await Promise.all(circles.map(async (value: any, slot: number) =>
    ({ slot, dataType: value.dataType, ...columnsOfPreview(await readInputPreview(value, true)) })));
  const set = widgets.map((widget: any) => (widget.name in values ? { ...widget, value: values[widget.name] } : widget));
  const { code, problems } = resolveReferences(
    fs.readFileSync(path.join(PACKAGE, source), 'utf8'),
    { widgets: set, inputs, selections: [], mayStayEmpty: circlesThatMayStayEmpty(inputPorts) } as any, 'json', 'autk-grammar',
  );
  return { code, problem: problems.length > 0 ? describeReferenceProblems(problems) : null };
}

/** What the page reads of the map of the node *name*: each layer it drew, by its title, else its table. */
const stateOf = (name: string): Promise<Record<string, any>> => (window as any).__curio_mapState(name);

/** Plays the node *id*, called *name*, over *circles*, its widgets at *values*. */
async function play(id: string, circles: Array<{ dataType: string }>, values: Values = {}, name = 'map') {
  const input = bring(...circles);
  const { code, problem } = await filled(id, input, values);
  expect(problem).toBeNull();
  const node = mountAutkNode(name, undefined, { input, code });
  await node.run(code);
  return node;
}
/** What such a node says, and the marks that each of its layers draws, by its title. */
async function drew(id: string, circles: Array<{ dataType: string }>, values: Values = {}) {
  const node = await play(id, circles, values);
  const drawn = Object.entries((await stateOf('map')) ?? {}).map(([title, layer]) => [title, layer.drawn]);
  return { said: node.lastOutput(), drawn: Object.fromEntries(drawn) };
}
/** What the map *id* draws on. */
const rowsOf = (id: string) => (id === 'corner-rings' ? CORNERS : PIECES);
/** What makes a map draw a mark that draws none as it comes. */
const DRAWS: Record<string, Values> = { 'street-grid': { cells: ['crimes'] }, 'street-charts': { lines: ['2020_*'] } };
const PAIR = ['#0072b2', '#d55e00'];

beforeEach(() => {
  resetAutkNodeMocks();
  // The preview of a table this small is the table.
  apiModule.fetchPreviewData.mockImplementation(async (name: string) => inputsByPath.current[name]);
  mapsMade.length = 0;
  layOutCanvases();
  stubWebGpu();
});
afterEach(unstubWebGpu);

describe('each map', () => {
  test.each([
    ['street-lines', { 'Middle: width 4, color #0072b2': 3 }],
    ['street-bristles', { 'Bristles: length 10, color #882255': 3 }],
    ['street-bars', { 'Bars: height 10, color #d55e00': 3 }],
    ['street-patterns', { 'Lines: dash by length, color #882255': 3 }],
    ['corner-rings', { 'Circles: width 10, color #882255': 3 }],
  ] as Array<[string, object]>)('%s draws a mark for each row as it comes', async (id, drawn) => {
    expect(await drew(id, [rowsOf(id)])).toEqual({ said: DREW, drawn });
  });

  test.each(['street-grid', 'street-charts'])('%s says that it draws nothing as it comes', async (id) => {
    expect(await drew(id, [PIECES])).toEqual({ said: NO_MARK, drawn: {} });
  });

  // A line, a bristle and a bar have no size where the column is 0 or has no value. A pattern, a cell and a chart show a 0.
  test.each([
    ['street-lines', { under: 'looked', middle: 'crimes', left: 'noise', right: 'lanes' }, {
      'Under: width looked': 2, 'Middle: width crimes, color #0072b2': 2, 'Left: width noise, color #d55e00': 2, 'Right: width lanes, color #882255': 2,
    }],
    ['street-lines', { middle: 'crimes', middle_color: 'noise' }, { 'Middle: width crimes, color noise': 2 }],
    ['street-bristles', { length: 'crimes', color: 'kind', kinds: ['broken', 'blocked'], colors: PAIR, side: 'center', stand: 'upright' }, { 'Bristles: length crimes, color kind': 2 }],
    ['street-bars', { height: 'crimes', color: 'noise', bristles: 'looked' }, { 'Bristles: length looked, color #0072b2': 2, 'Bars: height crimes, color noise': 2 }],
    ['street-patterns', { pattern: 'squiggle', column: 'crimes' }, { 'Lines: squiggle by crimes, color #882255': 3 }],
    ['street-patterns', { column: 'noise' }, { 'Lines: dash by noise, color #882255': 2 }],
    ['street-grid', { cells: ['crimes', 'noise', 'lanes'], rows: 2 }, { "Cells: share of each column's highest": 8 }],
    ['street-charts', { lines: ['2020_*', '2021_*'], colors: PAIR }, { 'Charts: lines': 6 }],
    ['street-charts', { lines: ['2020_*', '2021_*'], draw: 'dots' }, { 'Charts: dots': 12 }],
    ['corner-rings', { parts: ['crimes', 'noise'], colors: PAIR, circle: '' }, { 'Rings: a part for each column': 4 }],
    ['corner-rings', { parts: ['2020_*'], circle: 'pieces' }, { 'Circles: width pieces, color #882255': 3, 'Rings: a part for each column': 3 }],
  ] as Array<[string, Values, object]>)('%s draws the columns of %j', async (id, values, drawn) => {
    expect(await drew(id, [rowsOf(id)], values)).toEqual({ said: DREW, drawn });
  });

  test.each([
    ['street-lines', { middle: '' }], ['street-bristles', { length: '' }], ['street-bars', { height: '' }], ['street-patterns', { column: '' }], ['corner-rings', { circle: '' }],
  ])('%s with its one field empty says that it draws nothing', async (id, values) => {
    expect(await drew(id, [rowsOf(id)], values)).toEqual({ said: NO_MARK, drawn: {} });
  });

  test.each(MAPS)('%s opens at the tilt it is set to', async (id) => {
    for (const tilt of [0, 45]) {
      const node = await play(id, [rowsOf(id)], { ...DRAWS[id], tilt });
      const { camera } = mapsMade[mapsMade.length - 1];
      const [eye, lookAt] = [camera.getEye(), camera.getLookAt()];
      const [east, north, up] = eye.map((value: number, axis: number) => value - lookAt[axis]);
      expect(Math.atan2(Math.hypot(east, north), up) * 180 / Math.PI).toBeCloseTo(tilt, 3);
      node.unmount();
    }
  });
});

describe('a city on the second circle', () => {
  const KINDS = ['surface', 'parks', 'water', 'roads', 'buildings'];
  /** The layers of the last map but for its marks. The marks are on top of each, but of buildings, which stand where the map puts them. */
  const under = () => {
    const layers = layersOf(mapsMade[mapsMade.length - 1]);
    const isMark = (name: string) => name.includes(': ');
    const flat = layers.filter((name) => !name.endsWith('buildings'));
    expect(flat.some(isMark)).toBe(true);
    expect(flat.slice(flat.findIndex(isMark)).every(isMark)).toBe(true);
    return layers.filter((name) => !isMark(name)).sort();
  };

  test.each(MAPS)('lies under the marks of %s, whatever it is called, and each layer that it lacks is left out', async (id) => {
    for (const [prefix, kinds] of [['town_', KINDS], ['table_osm_', ['surface', 'roads', 'buildings']]] as Array<[string, string[]]>) {
      const node = await play(id, [rowsOf(id), city(prefix, ...kinds)], DRAWS[id]);
      expect(node.lastOutput()).toEqual(DREW);
      expect(under()).toEqual(['Basemap', ...kinds.map((kind) => `${prefix}${kind}`)].sort());
      node.unmount();
    }
    const alone = await play(id, [rowsOf(id)], DRAWS[id]);
    expect(alone.lastOutput()).toEqual(DREW);
    expect(under()).toEqual(['Basemap']);
  });

  test('can be the dict of tables that a Python node returns', async () => {
    const tables = Object.fromEntries(['roads', 'buildings'].map((kind) => [kind, { dataType: 'geodataframe', data: collection(LAYERS[kind][1]) }]));
    const node = await play('street-bars', [PIECES, { dataType: 'dict', data: tables } as any]);
    expect(node.lastOutput()).toEqual(DREW);
    expect(under()).toEqual(['Basemap', 'buildings', 'roads']);
  });

  test('stands in 3D, or lies flat', async () => {
    for (const buildings_as of ['buildings', 'polygons']) {
      const node = await play('street-bars', [PIECES, city('town_', 'buildings')], { buildings_as });
      const { layers } = mapsMade[mapsMade.length - 1].layerManager;
      expect(layers.find(({ layerInfo }: any) => layerInfo.id === 'town_buildings').layerInfo.typeLayer).toBe(buildings_as);
      node.unmount();
    }
  });
});

describe('a click', () => {
  /** Say, as autk-map does after a click, that the marks at *selection* of the layer *layerId* are now picked on *map*. */
  const click = async (map: any, layerId: string, selection: number[]) => {
    act(() => { map.events.emit(MapEvent.CLICK, { layerId, selection }); });
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
  };
  /** What the last click in *node* gives a node linked to it. */
  const given = (node: Awaited<ReturnType<typeof play>>) => {
    const [out] = routesOfEdge({ type: 'Interaction', source: 'bars', target: 'lines', sourceHandle: 'in/out', targetHandle: 'in/out' } as any);
    return deliveriesOver('bars', node.interactions.mock.calls[node.interactions.mock.calls.length - 1][0], [out]);
  };
  const BARS = 'Bars: height crimes, color #d55e00';
  const pieces = (...rows: number[]) => rows.map((row) => ({ piece_id: `piece ${row}` }));

  test.each([
    ['the street itself', ['piece_id'], [1], pieces(1)],
    ['all blocks of the street', ['street_id'], [1], pieces(0, 1)],
    ['the same row, with no column to link by', [], [0], pieces(0)],
  ] as Array<[string, string[], number[], object[]]>)('on a bar lights %s in the other map', async (_what, link_by, selection, lit) => {
    const bars = await play('street-bars', [PIECES], { height: 'crimes', bristles: 'lanes', link_by }, 'bars');
    const [map] = mapsMade;
    const lines = await play('street-lines', [PIECES], { middle: '4', left: 'crimes', link_by }, 'lines');
    await click(map, BARS, selection);
    await lines.receive(given(bars));
    const state = await stateOf('lines');
    for (const title of ['Middle: width 4, color #0072b2', 'Left: width crimes, color #d55e00']) expect(state[title].lit).toMatchObject(lit);
    // The layer drawn last takes the clicks.
    expect(Object.values(state).map(({ pick }) => pick)).toEqual([false, true]);
  });
});

describe('what a map cannot draw', () => {
  const MIDDLE = { 'street-lines': { middle: 'thefts' } };
  test.each([
    ['street-lines', MIDDLE['street-lines'], PIECES, 'No row has a number in'],
    ['street-grid', { cells: ['1999_*'] }, PIECES, 'fits no column with numbers of'],
    ['corner-rings', { parts: ['crimes'] }, PIECES, 'A ring is a mark for corners'],
    ['street-bars', {}, CORNERS, 'A corner takes a circle'],
    ['street-bars', { color: 'kind', colors: ['#0072b2'] }, PIECES, 'needs colorMapDomain'],
    ['street-bars', { color: 'kind', kinds: ['broken', 'blocked'], colors: ['#0072b2'] }, PIECES, 'they pair one to one'],
    ['street-bristles', { color: 'weather' }, PIECES, 'color must be a color written #rrggbb, or a column of the marks'],
    ['street-charts', { lines: ['2020'] }, PIECES, 'such as "2020_*"'],
    ['street-charts', { lines: ['crimes*'] }, PIECES, 'two or more'],
    ['street-charts', { lines: ['2020_*', '2021_j*'] }, PIECES, 'have as many points'],
    ['street-grid', { cells: ['crimes'], rows: 1.5 }, PIECES, 'a whole number above 0'],
  ] as Array<[string, Values, { dataType: string }, string]>)('%s set to %j says so in the words the skill explains', async (id, values, rows, said) => {
    const node = await play(id, [rows], values);
    expect(node.lastOutput()).toEqual({ code: 'error', content: expect.stringContaining(said) });
    expect(STOPS).toContain(`*${said}`);
  });

  test('a city on the circle of the streets is asked for one of its layers', async () => {
    const { problem } = await filled('cut-streets', bring(city('town_', 'surface', 'roads')), {});
    expect(problem).toContain('carries several layers');
    expect(STOPS).toContain('*carries several layers*');
    expect(STOPS).toContain('*draws no mark*');
    expect(NO_MARK.content).toContain('draws no mark');
  });
});
