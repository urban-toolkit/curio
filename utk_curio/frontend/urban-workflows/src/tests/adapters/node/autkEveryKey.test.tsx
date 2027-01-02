/**
 * Every key of autk-grammar 5.7.5's maps, plots, compute passes and
 * workspaces, as a node runs it, from the documents of
 * fixtures/autk-every-key.json, on the tables an upstream Autark node hands
 * on: `lines`, in the default workspace and in `east`, and `towers`,
 * buildings, and `corners`, points, in `east`.
 *
 * - A map of every layer key, a map of OpenStreetMap elements in a workspace
 *   `workspaces` sets, a plot of every mark with every plot key and with every
 *   key of its colors, ticks, titles and selection, plots of every mark over
 *   one `colorMapRange`, a map and a plot laid out and linked by every
 *   layout and link key, a map over a `basemap` with a layer's own
 *   `colorMapCategoryColors`, plots of every mark of width `'auto'`, maps
 *   that hide their legend or their layer menu alone (a `showUi` object),
 *   maps of every map, layer and camera key 5.7.4 adds that a node runs, a
 *   plot linked to a map by a link that highlights it, plots of every mark
 *   with every plot key 5.7.4 adds, the marks it adds among them, a map
 *   whose basemap's tiles people select, by every basemap key 5.7.5 adds, maps
 *   whose camera stands at a row of a table, one of them of windows, maps with
 *   a lens, which two of them share, a map of marks of every kind along
 *   streets and at their corners, and plots
 *   whose axis opens a group of columns: the
 *   node hands the grammar each key as the document writes it, whatever it
 *   adds (a plot's size, the tables it reads), but for the table a map's trips
 *   are read from, which it makes of the trips in the one the document names.
 * - A compute step's GPGPU and render passes with every pass key: they run
 *   through autk-grammar's own compute code, the build the app bundles, and
 *   reach a stand-in autk-compute that records each dispatch
 *   (_support/autkComputeStandIns), with each key's value there, and the
 *   tables they write are handed on with the type and the workspace the
 *   passes give them.
 * - A compute step's windows and clusters passes: they run on autk-core's
 *   CPU code, the build the app bundles, and their tables are handed on as
 *   those passes write them, in a table of their own or in place.
 * - A compute step's passes that measure what is seen from places, over tables
 *   in metres: render passes that look each row's own way and count by class,
 *   `impact` passes, each city drawn as the pass says, with what changes
 *   between them judged by the pass's limit, and `shade` passes over a block
 *   whose shade is worked out by hand (_support/shadeScene), by rays in place of
 *   the graphics card.
 *
 * utk_curio/backend/tests/autk_grammar_key_tests.json names these tests for
 * each key, and backend/tests/test_agents/test_autk_every_key_documents.py runs
 * the same documents through the agents' document check.
 */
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
  DEFAULT_WORKSPACE_CRS: 'EPSG:3395',
  DEFAULT_WORKSPACE_NAME: 'autk',
}), { virtual: true });

import fs from 'fs';
import path from 'path';
import { applyComputeBlocks } from '../../../adapters/node/autkComputeBlocks';
import { grammarRuns as mockRuns, inputsByPath, resetAutkNodeMocks } from '../../_support/autkNodeMocks';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';
import { computeRuns, rendersOfPasses, rendersSee, resetComputeStandIns } from '../../_support/autkComputeStandIns';
import { BY_HAND, sceneTable, typeOf, type SceneTable } from '../../_support/shadeScene';

type Case = { name: string; document: any };

const FIXTURE: { views: Case[]; passes: Case[] } = JSON.parse(
  fs.readFileSync(path.join(__dirname, '../../fixtures/autk-every-key.json'), 'utf8'),
);

/** The document of the fixture's case *name* in *section*. */
const documentOf = (section: Case[], name: string): any => {
  const found = section.find((c) => c.name === name);
  if (!found) throw new Error(`fixtures/autk-every-key.json has no case "${name}"`);
  return found.document;
};

/** A street of the Loop at longitude *x*, its `rank` and `kind`, and arrays and matrices of its x. */
const line = (x: number, rank: number, kind: string) => ({
  type: 'Feature',
  geometry: { type: 'LineString', coordinates: [[x, 41.88], [x + 0.001, 41.881]] },
  properties: { x, rank, kind, xs: [x, x + 0.001], box: [[x, 41.88], [x + 0.001, 41.881]] },
});

/**
 * A building of the Loop: a footprint from longitude *west* to *east* and
 * latitude 41.88 to 41.8804, *height* metres tall.
 */
const tower = (west: number, east: number, height: number) => ({
  type: 'Feature',
  geometry: { type: 'Polygon', coordinates: [[[west, 41.88], [east, 41.88], [east, 41.8804], [west, 41.8804], [west, 41.88]]] },
  properties: { height },
});

/** A corner of the Loop's streets at longitude *x*, and what was counted there. */
const corner = (x: number, calls: number, labels: number) => ({
  type: 'Feature', geometry: { type: 'Point', coordinates: [x, 41.88] }, properties: { corner_id: `c${calls}`, calls, labels },
});

/**
 * What an upstream Autark data node hands on: `lines` in the default workspace
 * and in `east`, and in `east` three `towers`, the first two sharing a wall,
 * and two `corners`.
 */
const RECORDS = [
  { name: 'lines', type: 'polylines', geojson: { type: 'FeatureCollection', features: [line(-87.6, 0, 'a')] } },
  {
    name: 'lines', type: 'polylines', workspace: 'east',
    geojson: { type: 'FeatureCollection', features: [line(-87.5, 0, 'a'), line(-87.49, 1, 'b'), line(-87.48, 2, 'a')] },
  },
  {
    name: 'towers', type: 'buildings', workspace: 'east',
    geojson: {
      type: 'FeatureCollection',
      features: [tower(-87.495, -87.4946, 30), tower(-87.4946, -87.4942, 45), tower(-87.49, -87.4896, 20)],
    },
  },
  {
    name: 'corners', type: 'points', workspace: 'east',
    geojson: { type: 'FeatureCollection', features: [corner(-87.5, 3, 1), corner(-87.49, 0, 4)] },
  },
];
const INPUT = { path: 'art-every-key', dataType: 'list' };
/** East's `x`, row by row. */
const EAST_XS = [-87.5, -87.49, -87.48];
/**
 * The trips of a map whose `flowData` reads `x` and `rank` of east's `lines`,
 * as the node hands them to the grammar: a table of their own, with those
 * columns alone. The grammar reads a table's columns, and one handed as
 * GeoJSON keeps them all in one (utils/autkInput's tripsForMaps).
 */
const EAST_TRIPS = {
  type: 'json',
  outputTableName: 'lines_trips',
  workspace: 'east',
  jsonObject: [{ x: -87.5, rank: 0 }, { x: -87.49, rank: 1 }, { x: -87.48, rank: 2 }],
};

/**
 * Where *handed* does not hold what *written* holds, however deep, by path:
 * each object's keys, each list item by item, each value as it is.
 */
function notHanded(written: unknown, handed: unknown, at: string): string[] {
  if (Array.isArray(written)) {
    if (!Array.isArray(handed) || handed.length !== written.length) return [`${at}: ${JSON.stringify(handed)}`];
    return written.flatMap((item, i) => notHanded(item, handed[i], `${at}[${i}]`));
  }
  if (written !== null && typeof written === 'object') {
    if (handed === null || typeof handed !== 'object' || Array.isArray(handed)) return [`${at}: ${JSON.stringify(handed)}`];
    return Object.entries(written as Record<string, unknown>)
      .flatMap(([key, value]) => notHanded(value, (handed as Record<string, unknown>)[key], `${at}.${key}`));
  }
  return Object.is(written, handed) ? [] : [`${at}: ${JSON.stringify(handed)}, written ${JSON.stringify(written)}`];
}

beforeEach(() => {
  resetAutkNodeMocks();
  resetComputeStandIns();
  inputsByPath.current = { 'art-every-key': { dataType: 'list', data: RECORDS } };
  stubWebGpu();
});

afterEach(() => {
  unstubWebGpu();
});

describe('a node hands the grammar every key of its map or its plot as its document writes it', () => {
  test.each(FIXTURE.views.map((c) => [c.name, c.document] as const))('%s', async (_name, document) => {
    const node = mountAutkNode('every-key', undefined, { input: INPUT });
    await node.run(document);
    // A run that failed says why.
    expect(node.lastOutput()?.code === 'error' ? node.lastOutput()?.content : null).toBeNull();
    expect(mockRuns).toHaveLength(1);
    const handed = mockRuns[0].spec;
    const problems = ['$schema', 'workspaces', 'map', 'plot', 'layout', 'links']
      .filter((section) => section in document)
      .flatMap((section) => notHanded(document[section], handed[section], section));
    // A map's trips are the one table the node makes and names itself.
    const readsTrips = [document.map].flat().some((map: any) => map?.flowData);
    expect(problems).toEqual(readsTrips ? ['map[0].flowData.dataRef: "lines_trips", written "lines"'] : []);
    expect((handed.data ?? []).filter((source: any) => source.type === 'json')).toEqual(readsTrips ? [EAST_TRIPS] : []);
  });
});

describe('a compute step hands autk-compute every key of its passes', () => {
  const LAYERS = RECORDS.map(({ name, type, geojson, workspace }: any) => ({
    name, type, geojson, ...(workspace ? { workspace } : {}),
  }));

  test('GPGPU passes: attributes and their arrays and matrices, uniforms of every form, and the columns and table they write', async () => {
    const { compute } = documentOf(FIXTURE.passes, 'GPGPU passes of every pass key');
    const failures: string[] = [];
    const out = await applyComputeBlocks(LAYERS as any, compute, failures);
    expect(failures).toEqual([]);
    expect(computeRuns.gpgpu).toHaveBeenCalledTimes(2);
    const [first, second] = computeRuns.gpgpu.mock.calls.map((call) => call[0]);

    // The first reads east's table, row for row.
    expect(first.collection.features.map((f: any) => f.properties.x)).toEqual(EAST_XS);
    expect(first).toEqual(expect.objectContaining({
      variableMapping: { x: 'x', xs: 'xs', box: 'box' },
      wgslBody: 'let y = x * scale;\nreturn y;',
      attributeArrays: { xs: 2 },
      attributeMatrices: { box: { rows: 'auto', cols: 2 } },
      uniformArrays: { weights: [0.5, 0.25] },
      resultField: 'y',
    }));
    // A number as written; a feature's value, by its index and path; a
    // value a feature does not hold, as its default.
    expect(first.uniforms).toEqual({ scale: 2, second: -87.49, missing: 7 });
    expect(first.uniformMatrices).toEqual({
      turn: { data: [[0, 1], [1, 0]], cols: 2 },
      fallback: { data: [[0, 0]], cols: 2 },
    });
    expect(second.collection.features.map((f: any) => f.properties.x)).toEqual(EAST_XS);
    expect(second).toEqual(expect.objectContaining({ outputColumns: ['a', 'b'], wgslBody: 'return array<f32, 2>(x, x);' }));

    // The table the first writes is handed on as the type it gives it, in its workspace.
    expect(out.map((layer: any) => [layer.name, layer.type, layer.workspace])).toContainEqual(['lines_y', 'points', 'east']);
  });

  test('a render pass: its layer with its object ids, its viewpoints sampled from their centroids, objects counted, its camera and tiles, and the table it writes', async () => {
    const { compute } = documentOf(FIXTURE.passes, 'a render pass of every pass key');
    const failures: string[] = [];
    const out = await applyComputeBlocks(LAYERS as any, compute, failures);
    expect(failures).toEqual([]);
    expect(computeRuns.render).toHaveBeenCalledTimes(1);
    const params = computeRuns.render.mock.calls[0][0];

    expect(params.layers.map((l: any) => [l.id, l.type, l.objectIdProperty, l.collection.features.map((f: any) => f.properties.x)]))
      .toEqual([['streets', 'polylines', 'rank', EAST_XS]]);
    expect(params.viewpoints.collection.features.map((f: any) => f.properties.x)).toEqual(EAST_XS);
    expect(params.viewpoints.strategy).toEqual({ type: 'centroid' });
    expect(params.viewpoints.sampling).toEqual({ directions: 4, pitchDeg: 10, azimuthOffsetDeg: 45 });
    expect(params.aggregation).toEqual({ type: 'objects' });
    expect(params.camera).toEqual({ fov: 60, clip: { near: 0.5, far: 2000 } });
    expect(params.tileSize).toBe(32);

    // The table it writes is handed on as the type it gives it, in its workspace.
    expect(out.map((layer: any) => [layer.name, layer.type, layer.workspace])).toContainEqual(['seen', 'points', 'east']);
  });

  test('windows and clusters passes: the windows of the towers as a table of points, and the clusters of the towers and of the lines, in a table of their own and in place', async () => {
    const { compute } = documentOf(FIXTURE.passes, 'windows and clusters passes of every pass key');
    const failures: string[] = [];
    const out = await applyComputeBlocks(LAYERS as any, compute, failures);
    expect(failures).toEqual([]);
    // Both run on the CPU, through autk-core: nothing reaches autk-compute.
    expect(computeRuns.gpgpu).not.toHaveBeenCalled();
    expect(computeRuns.render).not.toHaveBeenCalled();
    const table = (name: string) => out.find((layer: any) => layer.name === name && layer.workspace === 'east') as any;

    // One point a window on each tower, two rows up each facade, drawn as the pass's layerType.
    const windows = table('towers_windows');
    expect(windows?.type).toBe('points');
    expect(new Set(windows.geojson.features.map((f: any) => f.properties.sourceFeatureIndex))).toEqual(new Set([0, 1, 2]));
    expect(new Set(windows.geojson.features.map((f: any) => f.properties.floorIndex))).toEqual(new Set([0, 1]));
    expect(windows.geojson.features.every((f: any) => f.geometry?.type === 'Point')).toBe(true);

    // The two towers that share a wall are one cluster, the third another, in a table of the pass's layerType,
    // its ids also under their own name.
    const blocks = table('towers_blocks');
    expect(blocks?.type).toBe('polygons');
    expect(blocks.geojson.features.map((f: any) => f.properties.compute.block)).toEqual([0, 0, 1]);
    expect(blocks.geojson.features.map((f: any) => f.properties.block)).toEqual([0, 0, 1]);

    // In place: the three lines touch none of the others.
    const lines = table('lines');
    expect(lines?.type).toBe('polylines');
    expect(lines.geojson.features.map((f: any) => f.properties.compute.network)).toEqual([0, 1, 2]);
  });

  describe('seen from places', () => {
    /** Zone 16 of UTM, in the workspace `city`: two eyes, a block of two rows, and the city with a second block. */
    const metres = (name: string, type: string, features: object[]) => ({
      name, type, workspace: 'city',
      geojson: { type: 'FeatureCollection', crs: { type: 'name', properties: { name: 'urn:ogc:def:crs:EPSG::32616' } }, features },
    });
    const block = (building_id: string, x: number, height: number) => ({
      type: 'Feature',
      geometry: { type: 'Polygon', coordinates: [[[x, 100], [x + 30, 100], [x + 30, 112], [x, 112], [x, 100]]] },
      properties: { building_id, class: 'building', height },
    });
    const CITY = [
      metres('blocks', 'buildings', [block('a', 500_000, 10), block('a', 500_030, 20)]),
      metres('blocks_after', 'buildings', [block('b', 500_090, 40), block('a', 500_000, 10), block('a', 500_030, 20)]),
      metres('eyes', 'points', [[0, 0], [90, 30]].map(([bearing, pitch], i) => ({
        type: 'Feature', geometry: { type: 'Point', coordinates: [500_010 + i, 50, 2] },
        properties: { bearing, pitch, normal: [0, i === 0 ? -1 : 1, 0] },
      }))),
    ];
    /** The rows of the table *name* a step over *tables* hands on, and its type. */
    async function handsOn(compute: any[], name: string, tables: any[] = CITY) {
      const failures: string[] = [];
      const out = await applyComputeBlocks(tables, compute, failures);
      expect(failures).toEqual([]);
      const table: any = out.find((layer: any) => layer.name === name && layer.workspace === 'city');
      return { type: table?.type, rows: table?.geojson.features.map((f: any) => f.properties) as any[] };
    }
    const direction = ({ eye, lookAt }: any) => lookAt.map((value: number, axis: number) => Math.round((value - eye[axis]) * 1e4) / 1e4);
    const hasB = (params: any) => params.layers.some((layer: any) => layer.collection.features.some((f: any) => f.properties.building_id === 'b' && f.geometry.geometries?.length !== 0));
    /** Each row's three looks: its own way, and 30 degrees to either side. */
    const LOOKS = [[-0.5, 0.866, 0], [0, 1, 0], [0.5, 0.866, 0], [0.75, 0.433, 0.5], [0.866, 0, 0.5], [0.75, -0.433, 0.5]];

    // A bearing, a tilt and turns, a vector, and the class of each row.
    test('render passes by direction and class', async () => {
      rendersSee(() => ({ classes: { building: 0.25, sky: 0.75 } }));
      const { compute } = documentOf(FIXTURE.passes, "render passes that look each row's own way and count by class");
      const { type, rows } = await handsOn(compute, 'views');
      expect([type, rows.map((row) => row.compute.render.classes)]).toEqual(['points', [{ building: 0.25, sky: 0.75 }, { building: 0.25, sky: 0.75 }]]);

      const [views, normals] = rendersOfPasses();
      expect(views.viewpoints.samples.map(direction)).toEqual(LOOKS);
      expect(views.viewpoints.samples.map((look: any) => look.collectionIndex)).toEqual([0, 0, 0, 1, 1, 1]);
      expect(views.layers.map((layer: any) => [layer.type, layer.countAs])).toEqual([['buildings', 'building']]);
      expect(views.aggregation).toMatchObject({ type: 'classes', includeBackground: true, backgroundLayerType: 'sky' });
      expect(normals.viewpoints.samples.map(direction)).toEqual([[0, -1, 0], [0, 1, 0]]);
    });

    // Both cities, how each is seen and counted, the limit of a change, and the table each pass writes.
    test('impact passes', async () => {
      // The new block takes half the frame, and a hundredth of a point of the pixels of the other.
      rendersSee((params) => ({
        classes: { building: hasB(params) ? 0.75 : 0.25, buildings: hasB(params) ? 0.75 : 0.25, sky: hasB(params) ? 0.25 : 0.75 },
        objects: { 'blocks:a': { looks: 1, pixels: hasB(params) ? 0.2499 : 0.25 }, ...(hasB(params) ? { 'blocks:b': { looks: 0.5, pixels: 0.5 } } : {}) },
      }));
      const { compute } = documentOf(FIXTURE.passes, 'impact passes of every pass key');
      const pass = (name: string) => compute.filter(({ outputTableName }: any) => outputTableName === name);

      // By class, each row its own way: half a view is within a limit of 60 points.
      const sky = await handsOn(pass('sky_change'), 'sky_change');
      expect([sky.type, sky.rows.map((row) => [row.before_sky, row.after_sky, row.change_sky, row.result_sky])])
        .toEqual(['polylines', [[0.75, 0.25, -50, 'same'], [0.75, 0.25, -50, 'same']]]);
      const [before, after] = rendersOfPasses();
      expect([before, after].map((city) => city.layers.map((layer: any) => [layer.countAs, layer.collection.features.length]))).toEqual([[['building', 2]], [['building', 3]]]);
      for (const city of [before, after]) {
        expect(city.viewpoints.samples.map(direction)).toEqual(LOOKS);
        expect([city.camera, city.tileSize]).toEqual([{ fov: 60, clip: { near: 0.5, far: 2000 } }, 32]);
      }

      // By building, four looks around each eye: a loss of a hundredth of a point is past a limit of 0.
      computeRuns.render.mockClear();
      const blocks = await handsOn(pass('block_change'), 'block_change');
      expect([blocks.type, blocks.rows.map((row) => [row.building_id, row.stands, row.result_looks, row.result_pixels])])
        .toEqual(['buildings', [['a', 'both', 'same', 'loss'], ['b', 'after', 'same', 'gain']]]);
      const { samples } = rendersOfPasses()[0].viewpoints;
      expect(samples).toHaveLength(8);
      const [east, north, up] = direction(samples[0]);
      expect([Math.abs(east), Math.abs(north), up].map((value) => Math.round(value * 1e3) / 1e3)).toEqual([0.696, 0.696, 0.174]);

      // From windows, which autk-compute places, and by a vector, in a city that was empty.
      computeRuns.render.mockClear();
      expect((await handsOn(pass('window_change'), 'window_change')).type).toBe('points');
      expect(rendersOfPasses().map((city) => city.viewpoints.strategy)).toEqual(Array(2).fill({ type: 'building-windows', floors: 2 }));
      computeRuns.render.mockClear();
      const normals = await handsOn(pass('normal_change'), 'normal_change');
      expect(normals.rows.map((row) => [row.before_buildings, row.after_buildings])).toEqual([[0, 0.25], [0, 0.25]]);
      expect(rendersOfPasses().map((city) => city.viewpoints.samples.map(direction))).toEqual([[[0, -1, 0], [0, 1, 0]]]);
    });

    // How tall the city is, how the sun's table is read, where and how finely each pass measures, and what it gives.
    test('shade passes', async () => {
      const inCity = (name: SceneTable, as: string = name) => ({ name: as, type: typeOf(name), workspace: 'city', geojson: sceneTable(name) });
      const steps = [[179.8, 45, 'noon'], [180.2, 45, 'noon'], [300, 30, 'evening'], [180, 53.13010235415598, 'noon']].map(([bearing, up, part]) => ({
        type: 'Feature', geometry: null, properties: { bearing, up, length: 30, date: '2026-12-21', part },
      }));
      const block = [
        inCity('city', 'blocks'), inCity('yards'), inCity('street'), inCity('eyes'), inCity('sun'),
        { name: 'steps', type: 'points', workspace: 'sky', geojson: { type: 'FeatureCollection', features: steps } },
      ];
      const { compute } = documentOf(FIXTURE.passes, 'shade passes of every pass key');
      const makes = (name: string) => handsOn(compute.filter(({ outputTableName }: any) => outputTableName === name), name, block);
      const round = (value: number) => Math.round(value * 1e4) / 1e4;

      // A city a quarter taller shades 150 of the yard's 400 squares for an hour and 90 for half of one, and of the court's 100
      // squares 40 and 30. The two suns of the hour, 0.4 degrees apart, count as one, and the evening's shades neither.
      const ground = await makes('ground');
      expect(ground.rows.map(({ name, part, compute: held }) => [name, part, round(held.shade_minutes), round(held.shade_share)]))
        .toEqual([['yard', 'noon', 29.25, 0.325], ['yard', 'evening', 0, 0], ['court', 'noon', 33, 0.3667], ['court', 'evening', 0, 0]]);
      // The measures asked, and what every row says beside them.
      expect(Object.keys(ground.rows[0].compute).sort()).toEqual(['open_ground', 'shade_minutes', 'shade_share', 'sun_tolerance']);
      expect(ground.rows[0].compute.sun_tolerance).toBe(1);
      expect(computeRuns.sun.mock.calls).toEqual([[{ points: 500, directions: 3, resolution: 512 }]]);

      // Cells of one measure, and lines as roads: each as the pass types its table.
      const cells = await makes('cells');
      expect([cells.type, cells.rows[0].bands]).toEqual(['raster', [{ id: 'band_1', label: 'sun_minutes' }]]);
      expect(new Set([...cells.rows[0].band_1].filter((value: number) => !Number.isNaN(value)))).toEqual(new Set([30, 60, 120]));
      const roads = await makes('roads');
      expect([roads.type, roads.rows.map((row) => round(row.shade_minutes))]).toEqual(['roads', BY_HAND.along.map((row: any) => row.shade_minutes)]);

      // Each face by the way it looks, and each building by its walls and roof.
      expect((await makes('faces')).rows.map((row) => round(row.shade_minutes))).toEqual(BY_HAND.points.map((row: any) => row.shade_minutes));
      const walls = await makes('walls');
      expect([walls.type, walls.rows.map((row) => [row.building_id, round(row.faces)])])
        .toEqual(['buildings', BY_HAND.surfaces.map((row: any) => [row.building_id, row.faces])]);

      // Who casts it: the nearest building alone, asked from every fourth square.
      const casters = await makes('casters');
      expect([casters.type, casters.rows.map((row) => [row.building_id, row.rank])]).toEqual(['buildings', [['tower', 1], ['shed', 2]]]);
      expect(round(casters.rows[0].share + casters.rows[1].share)).toBe(1);
      expect(computeRuns.rays.mock.calls).toEqual([[{ points: 125, directions: 3, query: { type: 'closest' } }]]);
    });

    // Rows as high as the wall has room for, a number for each window, and its building's own column.
    test('windows of a row height', async () => {
      const { compute } = documentOf(FIXTURE.passes, 'a windows pass of rows by their height, with a number and columns of its building for each window');
      const { type, rows } = await handsOn(compute, 'facades');
      expect(type).toBe('points');
      expect(rows.map((row) => row.window)).toEqual(rows.map((_, at) => at));
      expect(new Set(rows.map((row) => row.building_id))).toEqual(new Set(['a']));
      // Ten metres hold three rows of 3.33 m, and twenty hold six.
      const heights = new Set(rows.map((row) => `${row.sourceFeatureIndex}: ${row.height.toFixed(2)} m, row ${row.floorIndex}`));
      expect(heights.size).toBe(9);
      expect([...heights].every((said) => said.includes('3.33 m'))).toBe(true);
    });
  });
});
