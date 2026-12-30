/**
 * A `shade` pass in a compute step and in a node that computes and draws
 * (adapters/node/autkGrammarBehavior, autkComputeBlocks, autkHandOn,
 * autkPlaces), over a block whose shade is worked out by hand
 * (fixtures/shade-by-hand.json).
 *
 * - It gives the same minutes for tables in a zone of UTM, in degrees, in
 *   either Mercator and in feet, and for each in one of its own, since it
 *   measures in metres itself. A table in a system neither the page nor the
 *   server knows is refused, in words.
 * - Each row holds what was measured at its top, and a second measure takes
 *   the place of the first. Rows measured by a column have no shape, and go on.
 * - Cells go on as a raster of the zone they were measured in, its bands named
 *   by their measures.
 * - A pass and a drop read an input by its circle's name, also where it brings
 *   one named layer: Measure Shade hands on its one table then.
 * - It gives no blank answer in silence: areas under the buildings, or the
 *   buildings themselves in place of areas, fail it, and it says which table it
 *   took where a layer drawn in a Map Editor came beside it.
 * - A node that draws gives its run every table whole, the tower outside the
 *   yards among them, with the sun before what bounds the others, in the zone
 *   the shade is measured in.
 * - What autk-grammar refuses of a pass is told in its words, those the agents'
 *   document check says too (contracts/autkGrammar.cases.json `shadePasses`).
 *
 * jsdom has no WebGPU: rays through the same triangles answer what the pass
 * asks of the graphics card (_support/shadeByRays), and the pass runs through
 * the autk-grammar build the app bundles.
 */
import { act, renderHook } from '@testing-library/react';

jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock('../../../JavaScriptInterpreter', () => ({ JavaScriptInterpreter: class { } }));
jest.mock(
  '@urban-toolkit/autk-grammar',
  () => ({
    ...require('../../_support/autkComputeStandIns').grammarBuild(),
    ...require('../../_support/autkNodeMocks').autkGrammarModule,
  }),
  { virtual: true },
);
jest.mock('@urban-toolkit/autk-compute', () => require('../../_support/autkComputeStandIns').autkComputeModule, { virtual: true });
jest.mock('@urban-toolkit/autk-core', () => require('../../_support/autkComputeStandIns').autkCoreBuild(), { virtual: true });
jest.mock('@urban-toolkit/autk-map', () => require('../../_support/autkComputeStandIns').autkMapModule, { virtual: true });
jest.mock('@urban-toolkit/autk-plot', () => require('../../_support/autkComputeStandIns').autkPlotModule, { virtual: true });
jest.mock('@urban-toolkit/autk-db', () => ({
  AutkDb: class {
    async init() { }
    getCurrentWorkspace() { return 'autk'; }
    async setWorkspace() { }
    async destroy() { }
  },
  DEFAULT_WORKSPACE_CRS: 'EPSG:3395',
  DEFAULT_WORKSPACE_NAME: 'autk',
}), { virtual: true });

import fs from 'fs';
import path from 'path';
import { applyComputeBlocks } from '../../../adapters/node/autkComputeBlocks';
import { useAutkGrammarBehavior } from '../../../adapters/node/autkGrammarBehavior';
import { coordinateSystemsApi, type CoordinateSystem } from '../../../api/coordinateSystemsApi';
import recorded from '../../../utils/editFeatures/layerCoordinates.cases.json';
import { decodeRasterEnvelope } from '../../../utils/raster/rasterWire';
import { autkCoreBuild, grammarBuild, computeRuns, gpuErrors, resetComputeStandIns } from '../../_support/autkComputeStandIns';
import {
  drawnExports, grammarComputes, grammarRuns as mockRuns, inputsByPath, resetAutkNodeMocks,
} from '../../_support/autkNodeMocks';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';
import { BY_HAND, CORNER, ZONE, sceneLayers, sceneTable, shadePass, typeOf, type SceneTable } from '../../_support/shadeScene';

/** The passes autk-grammar refuses, with its words. */
const REFUSED: Array<{ name: string; spec: any; says: string }> =
  JSON.parse(fs.readFileSync(path.join(__dirname, '../../../contracts/autkGrammar.cases.json'), 'utf8')).shadePasses;

/** The properties of the rows of a table handed on. */
const rowsOf = (table: any): any[] => (table.geojson ?? table.data).features.map((feature: any) => feature.properties);
/** *rows*, each with the columns alone that the same row of *wanted* names. */
const columnsOf = (wanted: any[], rows: any[]) => rows.map((row, i) => Object.fromEntries(Object.keys(wanted[i] ?? row).map((column) => [column, row[column]])));
/** Has *rows* hold what *wanted* says, each number to a millionth. */
function holds(rows: any[], wanted: any[]): void {
  const round = (all: any[]) => all.map((row) => Object.fromEntries(Object.entries(row).map(([key, value]) => [key, typeof value === 'number' ? Math.round(value * 1e6) / 1e6 : value])));
  expect(round(columnsOf(wanted, rows))).toEqual(round(wanted));
}

/** Has *raster*, cells over the block, hold what its places say by hand, wherever its corner falls, rows from the south. */
function cellsHold({ grid, features: [{ properties }] }: any): void {
  expect([grid.crs, ...[grid.resX, grid.resY].map((metres) => Math.round(metres * 1e6) / 1e6)]).toEqual([ZONE, 2, -2]);
  expect(properties.bands.map(({ label }: any) => label)).toEqual(['shade_minutes', 'longest_shade_minutes']);
  const south = grid.originY + grid.height * grid.resY;
  const valueAt = (band: string, [x, y]: number[]) =>
    properties[band][Math.floor((CORNER[1] + y - south) / 2) * grid.width + Math.floor((CORNER[0] + x - grid.originX) / 2)];
  for (const cell of BY_HAND.cells.at) {
    expect([cell.at, valueAt('band_1', cell.at), valueAt('band_2', cell.at)]).toEqual([cell.at, cell.shade_minutes ?? NaN, cell.longest_shade_minutes ?? NaN]);
  }
  expect([...properties.band_1].filter((value: number) => !Number.isNaN(value))).toHaveLength(BY_HAND.cells.open);
}

/** What a compute step with *compute* hands on of *layers*, by name, with what it failed with. */
async function stepOver(layers: any[], ...compute: any[]) {
  const failures: string[] = [];
  const warn = jest.spyOn(console, 'warn').mockImplementation(() => undefined);
  const out = await applyComputeBlocks(layers, compute, failures);
  warn.mockRestore();
  return { failures, tables: Object.fromEntries(out.map((layer: any) => [layer.name, layer])) as Record<string, any> };
}
/** The one pass *pass* over the block in *crs*. */
async function measure(pass: any, crs = ZONE, over: any[] = sceneLayers(crs)) {
  const { failures, tables } = await stepOver(over, pass);
  expect(failures).toEqual([]);
  return tables;
}
/** The block's layers with the rows of *name* replaced. */
const withTable = (name: string, collection: object) => sceneLayers().map((layer) => (layer.name === name ? { ...layer, geojson: collection } : layer));

/** What each circle of a node brings: a table of a Python node, or the one layer *named* of an Autark node. */
type Brought = Array<[table: SceneTable, named?: string]>;
function feed(brought: Brought, crs = ZONE): object {
  inputsByPath.current = Object.fromEntries(brought.map(([table, layerName], i) => [`art-${i}`, {
    dataType: 'geodataframe', data: sceneTable(table, crs), ...(layerName ? { layerName, layerType: typeOf(table) } : {}),
  }]));
  return { dataType: 'outputs', data: brought.map((_, i) => ({ path: `art-${i}`, dataType: 'geodataframe' })) };
}
/** A compute step: a node whose run hands on what it made. */
function mountStep(nodeId: string, input: unknown) {
  const outputCallback = jest.fn();
  const setOutput = jest.fn();
  const { result } = renderHook(() => useAutkGrammarBehavior(
    { nodeId, input, defaultCode: '{}', outputCallback, interactionsCallback: jest.fn() } as any,
    { output: { code: '', content: '' }, setOutput, setCode: jest.fn(), templateData: {} } as any,
  ));
  return {
    run: async (spec: object) => { await act(async () => { await result.current.applyGrammar!(JSON.stringify(spec)); }); },
    handed: (): Record<string, any> => tablesOf(outputCallback.mock.calls.map((call) => call[1]).pop()),
    said: () => setOutput.mock.calls[setOutput.mock.calls.length - 1]?.[0],
  };
}
/** The tables of an output, by name, in the order handed on. */
const tablesOf = (output: any): Record<string, any> =>
  Object.fromEntries((output == null ? [] : output.dataType === 'outputs' ? output.data : [output]).map((layer: any) => [layer.layerName, layer]));

/** The pass of Measure Shade, which reads its circles by their names, and what it drops once it ran. */
const BY_CIRCLE = {
  ...shadePass(), layers: [{ id: 'buildings', dataRef: 'input_0', type: 'buildings', objectIdProperty: 'building_id' }],
  sun: { dataRef: 'input_1' }, receivers: { dataRef: 'input_2', strategy: { type: 'inside', spacing: 2 } },
};
const DROPS = ['input_0', 'input_1', 'input_2'].map((dataRef) => ({ type: 'drop', dataRef, after: 'compute' }));

beforeEach(() => {
  resetAutkNodeMocks();
  resetComputeStandIns();
  stubWebGpu();
});

afterEach(unstubWebGpu);

describe('a shade pass in a compute step', () => {
  test('measures each row, at its top and under compute, and leaves the tables it read as they came', async () => {
    const tables = await measure(shadePass());
    expect(Object.keys(tables)).toEqual(['city', 'yards', 'street', 'eyes', 'sun', 'shade']);
    expect(tables.shade.type).toBe('polygons');
    holds(rowsOf(tables.shade), BY_HAND.inside);
    holds(rowsOf(tables.shade).map(({ compute }, i) => ({ name: BY_HAND.inside[i].name, ...compute })), BY_HAND.inside);
    for (const layer of sceneLayers()) expect(tables[layer.name].geojson).toEqual(layer.geojson);
  });

  test('measures a street, faces, and the walls and roofs of buildings, and says who casts the shade', async () => {
    const street = await measure(shadePass('along'));
    expect(street.shade.type).toBe('polylines');
    holds(rowsOf(street.shade), BY_HAND.along);
    holds(rowsOf((await measure(shadePass('points'))).shade), BY_HAND.points);
    const surfaces = await measure(shadePass('surfaces'));
    expect(surfaces.shade.type).toBe('buildings');
    holds(rowsOf(surfaces.shade), BY_HAND.surfaces);
    const casters = await measure(shadePass('inside', { aggregation: { type: 'casters' } }));
    expect(casters.shade.type).toBe('buildings');
    holds(rowsOf(casters.shade), BY_HAND.casters);
  });

  test.each(['EPSG:4326', 'EPSG:3395', 'EPSG:3857'])('gives the same minutes for the block in %s, and hands its rows on there', async (crs) => {
    for (const [on, wanted] of [['inside', BY_HAND.inside], ['along', BY_HAND.along], ['points', BY_HAND.points]] as const) {
      const { shade } = await measure(shadePass(on), crs);
      holds(rowsOf(shade), wanted);
      expect(shade.geojson.crs).toEqual(sceneTable('yards', crs).crs);
    }
    const { shade } = await measure(shadePass(), crs);
    expect(shade.geojson.features.map((row: any) => row.geometry)).toEqual(sceneTable('yards', crs).features.map((row) => row.geometry));
  });

  test('hands cells on as a raster of the zone they were measured in, whatever its tables came in, its bands by their measures', async () => {
    for (const crs of [ZONE, 'EPSG:4326']) {
      const { shade } = await measure(shadePass('cells'), crs);
      expect(shade.type).toBe('raster');
      cellsHold(shade.geojson);
      if (crs !== ZONE) continue;
      const [west, south, east, north] = BY_HAND.cells.box;
      expect(shade.geojson.grid).toEqual({
        crs: ZONE, width: (east - west) / 2, height: (north - south) / 2, originX: CORNER[0] + west, originY: CORNER[1] + north, resX: 2, resY: -2,
      });
    }
  });

  test('gives a row with no shape for each value of a column, which goes on to a chart', async () => {
    const { shade } = await measure(shadePass('inside', { by: 'hour' }));
    holds(rowsOf(shade), BY_HAND.by_hour);
    expect(shade.geojson.features.map((row: any) => row.geometry)).toEqual(Array(6).fill(null));
  });

  test('takes a sun whose rows have a place, and gives the numbers of the last measure at the top of a row', async () => {
    const placed = [...withTable('sun', sceneTable('sun', ZONE, true)), { name: 'first_hour', type: 'points', geojson: { type: 'FeatureCollection', features: sceneTable('sun').features.slice(0, 1) } }];
    const { failures, tables } = await stepOver(
      placed, shadePass(), { ...shadePass(), outputTableName: 'morning', sun: { dataRef: 'first_hour' }, receivers: { dataRef: 'shade', strategy: { type: 'inside', spacing: 2 } } },
    );
    expect(failures).toEqual([]);
    holds(rowsOf(tables.shade), BY_HAND.inside);
    holds(rowsOf(tables.morning), [{ name: 'yard', shade_minutes: 15, sun_minutes: 45 }, { name: 'court', shade_minutes: 18, sun_minutes: 42 }]);
  });

  test('takes each table in a system of its own, gives its rows where their own table lies, and leaves every table as it came', async () => {
    // As a city of OpenStreetMap Buildings comes in degrees, and the parks of an Autark node in World Mercator.
    const own: Record<SceneTable, string> = { city: 'EPSG:4326', yards: 'EPSG:3395', street: 'EPSG:3857', eyes: 'EPSG:4326', sun: ZONE };
    const mixed = sceneLayers().map((layer) => ({ ...layer, geojson: sceneTable(layer.name as SceneTable, own[layer.name as SceneTable]) }));
    const passes: Array<[pass: any, wanted: any[], of: SceneTable]> = [
      [shadePass('inside'), BY_HAND.inside, 'yards'], [shadePass('along'), BY_HAND.along, 'street'], [shadePass('points'), BY_HAND.points, 'eyes'],
      [shadePass('surfaces'), BY_HAND.surfaces, 'city'], [shadePass('inside', { aggregation: { type: 'casters' } }), BY_HAND.casters, 'city'],
    ];
    const came = JSON.stringify(mixed);
    for (const [pass, wanted, of] of passes) {
      const tables = await measure(pass, ZONE, mixed);
      holds(rowsOf(tables.shade), wanted);
      expect(tables.shade.geojson.crs).toEqual(sceneTable(of, own[of]).crs);
      const cornerOf = (row: any) => [(row.geometry.geometries ?? [row.geometry])[0].coordinates].flat(3).slice(0, 2);
      expect(cornerOf(tables.shade.geojson.features[0])).toEqual(cornerOf(sceneTable(of, own[of]).features[0]));
      for (const layer of mixed) expect(tables[layer.name].geojson).toBe(layer.geojson);
    }
    cellsHold((await measure(shadePass('cells'), ZONE, mixed)).shade.geojson);
    expect(JSON.stringify(mixed)).toBe(came);
    // A pass after it reads the tables as they came too, and one that fails leaves them so.
    const twice = await stepOver(mixed, { ...shadePass(), outputTableName: 'first' }, { ...shadePass(), by: 'hue', outputTableName: 'none' }, shadePass());
    expect(twice.failures).toEqual(['none: Shade pass "none": by "hue": "sun" has no such column.']);
    holds(rowsOf(twice.tables.shade), BY_HAND.inside);
    expect(twice.tables.city.geojson).toBe(mixed[0].geojson);
  });

  describe('over tables in a system only the server knows, such as one in feet', () => {
    /** Illinois East in feet, in PROJ's words. */
    const FEET = '+proj=tmerc +lat_0=36.6666666666667 +lon_0=-88.3333333333333 +k=0.999975 +x_0=300000 +y_0=0 +ellps=GRS80 +units=us-ft +no_defs';
    /**
     * What the server answers for it, as it is recorded. The page and autk-core
     * have one list of systems, where the answer goes; jest's build of
     * autk-core has one of its own, and is told here.
     */
    const answer = async (code: string): Promise<CoordinateSystem> => {
      autkCoreBuild().registerCrs(code, FEET);
      return recorded['EPSG:3435'] as unknown as CoordinateSystem;
    };
    /** The table *name* of the block in those feet, its system named by *code*. */
    const inFeet = (name: SceneTable, code = 'EPSG:3435') =>
      ({ ...sceneTable(name, FEET), crs: { type: 'name', properties: { name: `urn:ogc:def:crs:${code.replace(':', '::')}` } } });
    const allInFeet = (code?: string) => sceneLayers().map((layer) => ({ ...layer, geojson: inFeet(layer.name as SceneTable, code) }));
    let read: jest.SpyInstance;
    beforeEach(() => { read = jest.spyOn(coordinateSystemsApi, 'read').mockImplementation(answer); });
    afterEach(() => read.mockRestore());

    test('gives the same minutes, alone or beside others, and its rows where their own table lies, and asks once', async () => {
      for (const over of [allInFeet(), withTable('yards', inFeet('yards')), withTable('city', inFeet('city'))]) {
        const { shade } = await measure(shadePass(), ZONE, over);
        holds(rowsOf(shade), BY_HAND.inside);
        const yards = over.find(({ name }) => name === 'yards')!.geojson as any;
        expect(shade.geojson.crs).toEqual(yards.crs);
        expect(shade.geojson.features.map((row: any) => row.geometry)).toEqual(yards.features.map((row: any) => row.geometry));
      }
      cellsHold((await measure(shadePass('cells'), ZONE, allInFeet())).shade.geojson);
      expect(read.mock.calls).toEqual([['EPSG:3435']]);
    });

    test('says what to do where the server does not know it, or gives no answer, and runs nothing', async () => {
      const why = 'shade: this pass reads tables in a system Curio cannot move to metres here, and shade is measured in metres: ';
      const bring = 'Bring them into one, in metres, with to_crs in the Python node that makes a table, or with workspaces in the Autark node that loads it.';
      read.mockResolvedValue(null);
      expect((await stepOver(allInFeet('EPSG:2263'), shadePass())).failures).toEqual([`${why}yards in EPSG:2263, city in EPSG:2263. ${bring}`]);
      expect((await stepOver(withTable('yards', inFeet('yards', 'EPSG:2263')), shadePass())).failures).toEqual([`${why}yards in EPSG:2263, city in ${ZONE}. ${bring}`]);
      read.mockRejectedValue(new Error('the server gave no answer'));
      expect((await stepOver(allInFeet('EPSG:2236'), shadePass())).failures).toEqual([`${why}yards in EPSG:2236, city in EPSG:2236. ${bring}`]);
      expect(computeRuns.sun).not.toHaveBeenCalled();
      // The next run asks again.
      read.mockImplementation(answer);
      holds(rowsOf((await measure(shadePass(), ZONE, allInFeet('EPSG:2236'))).shade), BY_HAND.inside);
    });
  });

  test('fails with what the graphics card said when it refuses the pictures', async () => {
    gpuErrors.next = { validation: 'Too many bytes in a buffer' };
    expect((await stepOver(sceneLayers(), shadePass())).failures).toEqual(['shade: the GPU could not run this compute pass: Too many bytes in a buffer']);
  });

  test.each(REFUSED.map(({ name, spec, says }) => [name, spec, says] as const))('is refused in the words of autk-grammar: %s', async (_name, spec, says) => {
    expect((await stepOver([], ...spec.compute)).failures).toEqual([`shade: ${says}`]);
  });
});

describe('a shade pass that reads its circles by their names', () => {
  test.each([
    ['tables of Python nodes', [['city'], ['sun'], ['yards']]],
    ['Autark nodes of one table each', [['city', 'table_osm_buildings'], ['sun', 'steps'], ['yards', 'area']]],
    // The third circle's layer has the name of the first's, and is read by its circle's.
    ['two layers of one name', [['city', 'layer'], ['sun', 'steps'], ['yards', 'layer']]],
  ] as Array<[string, Brought]>)('hands on its one table, after %s', async (_which, brought) => {
    const step = mountStep('measure-shade', feed(brought));
    await step.run({ compute: [BY_CIRCLE], data: DROPS });
    expect(step.said().code).toBe('success');
    expect(Object.keys(step.handed())).toEqual(['shade']);
    holds(rowsOf(step.handed().shade), BY_HAND.inside);
  });

  test('takes buildings without ids, each row one, where its column of ids is left empty, and says so of a column they do not have', async () => {
    const input = feed([['city'], ['sun'], ['yards']]);
    for (const row of (inputsByPath.current['art-0'] as any).data.features) delete row.properties.building_id;
    const named = (objectIdProperty: string) => ({ ...BY_CIRCLE, layers: [{ ...BY_CIRCLE.layers[0], objectIdProperty }], receivers: { ...BY_CIRCLE.receivers, objectIdProperty } });
    const step = mountStep('no-ids', input);
    await step.run({ compute: [named('')], data: DROPS });
    expect(step.said().code).toBe('success');
    holds(rowsOf(step.handed().shade), BY_HAND.inside);
    const asked = mountStep('ids-they-lack', input);
    await asked.run({ compute: [named('building_id')], data: DROPS });
    expect(asked.said().content).toContain('2 of the 2 rows of "input_0" have no "building_id"');
  });

  test('hands each layer on once, under its own name, where it drops none', async () => {
    const step = mountStep('measure-and-keep', feed([['city', 'table_osm_buildings'], ['sun', 'steps'], ['yards', 'area']]));
    await step.run({ compute: [BY_CIRCLE] });
    expect(Object.keys(step.handed())).toEqual(['table_osm_buildings', 'steps', 'area', 'shade']);
  });

  test('takes a DataFrame of suns, which has no shapes', async () => {
    const input = feed([['city'], ['sun'], ['yards']]);
    const columns = Object.fromEntries(Object.keys(sceneTable('sun').features[0].properties)
      .map((column) => [column, sceneTable('sun').features.map((row) => row.properties[column])]));
    inputsByPath.current['art-1'] = { dataType: 'dataframe', data: columns };
    (input as any).data[1].dataType = 'dataframe';
    const step = mountStep('suns-of-a-dataframe', input);
    await step.run({ compute: [BY_CIRCLE], data: DROPS });
    expect(step.said().code).toBe('success');
    holds(rowsOf(step.handed().shade), BY_HAND.inside);
  });

  test('fails, in words, for a circle with no rows or none at all, and for a drop of no table', async () => {
    const empty = { type: 'FeatureCollection', features: [] };
    for (const [circle, says] of [[0, 'none of its layers has a building to cast shade.'], [1, 'input_1 has no rows.'], [2, 'input_2 has no rows.']] as const) {
      const input = feed([['city'], ['sun'], ['yards']]);
      inputsByPath.current[`art-${circle}`] = { dataType: 'geodataframe', data: empty };
      const step = mountStep(`empty-${circle}`, input);
      await step.run({ compute: [BY_CIRCLE], data: DROPS });
      expect(step.said()).toEqual({ code: 'error', content: `Compute failed: shade: ${says}` });
      expect(step.handed()).toEqual({});
    }
    const alone = mountStep('no-third-circle', feed([['city'], ['sun']]));
    await alone.run({ compute: [BY_CIRCLE] });
    expect(alone.said()).toEqual({ code: 'error', content: 'Compute failed: shade: Shade pass "shade": Table input_2 not found.' });
    const dropping = mountStep('drop-of-nothing', feed([['city'], ['sun'], ['yards']]));
    await dropping.run({ compute: [BY_CIRCLE], data: [{ type: 'drop', dataRef: 'input_3', after: 'compute' }] });
    expect(dropping.said().content).toContain('Drop of "input_3": the default workspace holds no table of that name.');
  });
});

describe('a shade pass on ground that buildings stand on', () => {
  const GIVE = "Give it areas with open ground. One drawn in a Map Editor is named by its layer's tag.";
  /** The tower's own ground, as the area to measure. */
  const underTower = () => ({ ...sceneTable('city'), features: sceneTable('city').features.slice(0, 1) });
  const ONTO: Array<[string, any]> = [
    ['cells', shadePass('cells')], ['inside', shadePass()], ['casters', shadePass('inside', { aggregation: { type: 'casters' } })],
  ];

  test.each(ONTO)('fails, and says what to do, where they stand on all of it: %s', async (_on, pass) => {
    const { failures, tables } = await stepOver(withTable('yards', underTower()), pass);
    expect(failures).toEqual([`shade: Shade pass "shade": buildings stand on all the ground of "yards". ${GIVE}`]);
    expect(Object.keys(tables)).toEqual(['city', 'yards', 'street', 'eyes', 'sun']);
  });

  test.each(ONTO)('fails, and says so, where the areas are the buildings themselves, which can leave open a corner: %s', async (on, pass) => {
    // An archway of the tower's: a row of the layer whose ground is open.
    const city = sceneTable('city');
    city.features.push({ ...sceneTable('yards').features[0], properties: { building_id: 'arch', height: 6, min_height: 5 } });
    const layers = [...withTable('city', city), { name: 'input_2', type: 'polygons', geojson: JSON.parse(JSON.stringify(city)) }];
    for (const dataRef of ['city', 'input_2']) {
      const { failures } = await stepOver(layers, { ...pass, receivers: { ...pass.receivers, dataRef } });
      expect(failures).toEqual([`shade: Shade pass "shade": "${dataRef}" holds the buildings themselves${on === 'casters' ? '' : ', whose walls and roofs "surfaces" measures'}. ${GIVE}`]);
    }
  });

  test('gives an area with no open ground nulls beside one that has some', async () => {
    const both = { ...sceneTable('yards'), features: [...sceneTable('yards').features, ...underTower().features] };
    const [yard, court, plot] = rowsOf((await measure(shadePass(), ZONE, withTable('yards', both))).shade);
    holds([yard, court], BY_HAND.inside);
    expect([plot.shade_minutes, plot.open_ground]).toEqual([null, 0]);
  });
});

describe('a shade pass on an input that brings a layer drawn in a Map Editor', () => {
  const court = () => ({ ...sceneTable('yards'), features: sceneTable('yards').features.slice(1) });
  /**
   * The node's run over the block, its third circle a Map Editor's, which hands
   * on the table *own* it was given, when it was given one, and both yards drawn
   * in a new layer, `area`, as the sandbox keeps them. Its document names *third*.
   */
  async function runOn(own: object | null, third = 'input_2') {
    const input: any = feed([['city'], ['sun'], ['yards']]);
    const drawn = { dataType: 'geodataframe', data: { ...sceneTable('yards'), metadata: { curioMapEditor: { made: true } } }, layerName: 'area', layerType: 'polygons' };
    (inputsByPath.current as any)['art-2'] = { dataType: 'dict', data: { dataType: 'outputs', data: [...(own ? [own] : []), drawn] } };
    input.data[2].dataType = 'dict';
    const step = mountStep(`drawn-${third}`, input);
    await step.run({ compute: [{ ...BY_CIRCLE, receivers: { ...BY_CIRCLE.receivers, dataRef: third } }], data: DROPS });
    return step;
  }
  const said = (took: string) =>
    `On input_2 it took ${took}, and not area, drawn in a Map Editor. To take that, put its tag in place of [!! input_2 !!]: [!! input_2:area !!].`;

  test.each([
    ['a table with no name', {}, 'the table that came in'],
    ['a layer with a name', { layerName: 'court', layerType: 'polygons' }, 'court'],
  ])('says which one it took where the document names no drawn one: %s', async (_which, named, took) => {
    const step = await runOn({ dataType: 'geodataframe', data: court(), ...named });
    expect(step.said()).toEqual({ code: 'success', content: `Computed 1 layer: shade (1 rows). ${said(took)}` });
    holds(rowsOf(step.handed().shade), BY_HAND.inside.slice(1));
  });

  test('says nothing of it where the document names the drawn one by its tag, or it is all that came', async () => {
    for (const [own, third] of [[{ dataType: 'geodataframe', data: court() }, 'area'], [null, 'input_2']] as const) {
      const step = await runOn(own, third);
      expect(step.said()).toEqual({ code: 'success', content: 'Computed 1 layer: shade (2 rows)' });
      holds(rowsOf(step.handed().shade), BY_HAND.inside);
    }
  });

  test('says it with what failed where the table that came in is the buildings', async () => {
    const step = await runOn({ dataType: 'geodataframe', data: sceneTable('city') });
    expect(step.said().code).toBe('error');
    expect(step.said().content).toBe('Compute failed: shade: Shade pass "shade": "input_2" holds the buildings themselves, whose walls and roofs "surfaces" measures. '
      + `Give it areas with open ground. One drawn in a Map Editor is named by its layer's tag. ${said('the table that came in')}`);
    expect(step.handed()).toEqual({});
  });
});

describe('a node that measures shade and draws it', () => {
  const ONTO = { layerRefs: [{ dataRef: 'shade', getFnv: 'compute.shade_minutes' }] };
  /** The block in *crs*, all its tables on one circle, the yards first: a database that cut the tables to one another would lose the tower. */
  function block(crs = ZONE): object {
    const tables: SceneTable[] = ['yards', 'city', 'eyes', 'sun'];
    inputsByPath.current = {
      'art-block': { dataType: 'outputs', data: tables.map((name) => ({ dataType: 'geodataframe', data: sceneTable(name, crs), layerName: name, layerType: typeOf(name) })) },
    };
    return { path: 'art-block', dataType: 'outputs' };
  }
  /** Autark's own system, in which the stand-in database keeps a run's tables. */
  const KEPT_IN = 'EPSG:3395';
  /** Has the stand-in grammar run each pass by the grammar's own code, over the tables its run was handed. */
  function runsPasses() {
    drawnExports.of = (_table, handed) => handed;
    grammarComputes.on = true;
    grammarComputes.adapter = (sources, cache, types) => grammarBuild().createComputeAdapter(cache, types, sources);
  }

  test.each([ZONE, 'EPSG:4326', 'EPSG:3395'])('gives its run every table of the block in %s, whole, in the zone it measures in', async (crs) => {
    const node = mountAutkNode('shade-map', undefined, { input: block(crs) });
    await node.run({ compute: [shadePass()], map: { layerRefs: [...ONTO.layerRefs, { dataRef: 'city' }] } });

    expect(node.lastOutput()).toEqual({ code: 'success', content: '' });
    const { spec } = mockRuns[0];
    expect(spec.workspaces).toEqual([{ coordinateFormat: ZONE, precisionGrid: 0.01 }]);
    // The sun has no shape, so it goes before the line that bounds the others, and a table only the input names stays out.
    expect(spec.data.map((source: any) => source.outputTableName)).toEqual(['sun', '__curio_area', 'yards', 'city']);
    expect(spec.data[0].geojsonObject.features.map((row: any) => [row.geometry, row.properties.hour])).toEqual([[null, 11], [null, 12], [null, 13]]);
    expect(spec.data[3].geojsonObject.features.map((row: any) => row.properties.building_id)).toEqual(['tower', 'shed']);
    expect(spec.compute).toEqual([shadePass()]);
  });

  test("hands on the minutes a compute step gives, and drops the layers by their circle's name", async () => {
    runsPasses();
    const outputCallback = jest.fn();
    const input = feed([['city', 'table_osm_buildings'], ['sun', 'steps'], ['yards', 'area']], KEPT_IN);
    const node = mountAutkNode('shade-map-hands-on', undefined, { input, data: { outputCallback } });
    await node.run({ compute: [BY_CIRCLE], data: DROPS.slice(0, 2), map: ONTO });

    expect(node.lastOutput()).toEqual({ code: 'success', content: '' });
    const handed = tablesOf(outputCallback.mock.calls[0][1]);
    expect(Object.keys(handed)).toEqual(['area', 'shade']);
    expect(handed.shade.layerType).toBe('polygons');
    holds(rowsOf(handed.shade), BY_HAND.inside);
  });

  test('hands a raster on with the grid it was measured on, as the next node and a Python node read it', async () => {
    runsPasses();
    const outputCallback = jest.fn();
    const node = mountAutkNode('shade-cells', undefined, { input: block(KEPT_IN), data: { outputCallback } });
    await node.run({ compute: [shadePass('cells')], map: { layerRefs: [{ dataRef: 'shade', getFnv: 'shade_minutes' }] } });

    const { shade } = tablesOf(outputCallback.mock.calls[0][1]);
    const read: any = decodeRasterEnvelope(shade);
    expect(read.problem).toBeUndefined();
    cellsHold(read.collection);
    expect(read.collection.features[0].properties.sun_tolerance).toBe(0);
  });

  test('says so when its map lists rows with no shape', async () => {
    runsPasses();
    const node = mountAutkNode('shade-by-hour', undefined, { input: block(KEPT_IN) });
    await node.run({ compute: [shadePass('inside', { by: 'hour' })], map: { layerRefs: [{ dataRef: 'shade' }, { dataRef: 'city' }] } });
    expect(node.lastOutput()).toEqual({
      code: 'success',
      content: 'shade has a row for each value of hour, and those rows have no shape, so the map draws none of them. '
        + "Draw them in this node's plot or in a chart, or measure without by.",
    });
    // One value of the column keeps the shapes.
    const day = mountAutkNode('shade-by-day', undefined, { input: block(KEPT_IN) });
    await day.run({ compute: [shadePass('inside', { by: 'day' })], map: ONTO });
    expect(day.lastOutput()).toEqual({ code: 'success', content: '' });
  });

  test('fails when it holds no table to measure: the pass is never left out', async () => {
    runsPasses();
    const node = mountAutkNode('shade-of-nothing', undefined, { input: block(KEPT_IN) });
    await node.run({ compute: [{ ...shadePass(), receivers: { dataRef: 'parks', strategy: { type: 'inside', spacing: 2 } } }], map: { layerRefs: [{ dataRef: 'city' }] } });
    expect(node.lastOutput()).toEqual({ code: 'error', content: 'shade: Shade pass "shade": Table parks not found.' });
  });
});
