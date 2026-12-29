/**
 * What is seen from places, in a compute step and in a node that computes and
 * draws (adapters/node/autkGrammarBehavior, autkComputeBlocks, autkHandOn,
 * autkPlaces): an `impact` pass, two cities seen from the same places, and a
 * render pass whose viewpoints look their own way or that counts by class.
 *
 * - Counting classes, `impact` gives its viewers' rows, and counting objects a
 *   row for each building of either city. What it compares is handed on at the
 *   top of each row, under the names it gives: `before_`, `after_`, `change_`
 *   and `result_`, with `stands` and `layer` for a building.
 * - A table with no rows is a city without that layer. A pass with nowhere to
 *   look from, over a table that cannot be read, that the node does not have,
 *   in degrees or of a type autk-grammar does not know fails the node, in
 *   words: none is left out under Done.
 * - Any other pass a node leaves out is named in the node's line.
 * - A node that draws gives its run the tables whole, a line around them first,
 *   in the system in metres they came in.
 * - The tables a node's own data section loads from files come whole too, each
 *   loaded in a workspace of its own.
 *
 * jsdom has no WebGPU: autk-compute is a stand-in that sees what each test says
 * (_support/autkComputeStandIns `rendersSee`), and the passes run through the
 * autk-grammar build the app bundles.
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
/** How many rows of each table a run's database keeps, by its name: all of them unless a test says. */
const mockKept: { rows: Record<string, number> } = { rows: {} };
jest.mock('@urban-toolkit/autk-db', () => ({
  AutkDb: class {
    async init() { }
    getCurrentWorkspace() { return 'autk'; }
    async setWorkspace() { }
    async destroy() { }
    async rawQuery({ query }: { query: string }) {
      return [{ kept: mockKept.rows[/FROM "([^"]+)"/.exec(query)![1]] ?? 1_000 }];
    }
  },
  DEFAULT_WORKSPACE_CRS: 'EPSG:3395',
  DEFAULT_WORKSPACE_NAME: 'autk',
}), { virtual: true });

import { useAutkGrammarBehavior } from '../../../adapters/node/autkGrammarBehavior';
import { withLiftedComparison } from '../../../adapters/node/autkHandOn';
import { grammarLoads, grammarRuns as mockRuns, inputsByPath, resetAutkNodeMocks } from '../../_support/autkNodeMocks';
import { rendersOfPasses, rendersSee, resetComputeStandIns } from '../../_support/autkComputeStandIns';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';

/** Zone 18 of UTM, as a table's GeoJSON names it, and a corner of Lower Manhattan there. */
const UTM = { type: 'name', properties: { name: 'urn:ogc:def:crs:EPSG::32618' } };
const [X, Y] = [583330, 4507340];

/** A building *side* m wide, *east* m from the corner. */
const building = (building_id: string, east: number, height: number | null, more: object = {}, side = 20) => ({
  type: 'Feature',
  geometry: { type: 'Polygon', coordinates: [[[X + east, Y], [X + east + side, Y], [X + east + side, Y + side], [X + east, Y + side], [X + east, Y]]] },
  properties: { building_id, height, ...more },
});
const eye = (view_id: string, east: number, bearing: number | null = 0) => ({
  type: 'Feature', geometry: { type: 'Point', coordinates: [X + east, Y - 50, 1.6] }, properties: { view_id, bearing },
});
const collection = (features: object[], crs: object | null = UTM) => ({ type: 'FeatureCollection', features, ...(crs ? { crs } : {}) });

/** The city as it is: a building in two rows, one on the other, and one with no height. */
const CITY = [building('tall', 0, 30), building('tall', 5, 90, { min_height: 30 }, 10), building('low', 60, null)];
/** With a new tower, and the low building gone. */
const AFTER = [building('tower', 120, 50, { layer: 'design A' }), ...CITY.slice(0, 2)];

/** What the node above hands on: each table by its name, its type and its rows. */
type Tables = Array<[name: string, type: string, data: object]>;
const TABLES: Tables = [
  ['city', 'buildings', collection(CITY)],
  ['city_with_tower', 'buildings', collection(AFTER)],
  ['eyes', 'points', collection([eye('v1', 0), eye('v2', 100, 90)])],
];
const INPUT = { path: 'art-city', dataType: 'outputs' };
const feed = (tables: Tables) => {
  inputsByPath.current = {
    'art-city': {
      dataType: 'outputs',
      data: tables.map(([layerName, layerType, data]) => ({ dataType: 'geodataframe', data, layerName, layerType })),
    },
  };
};
/** The tables with the rows of *name* replaced. */
const withRows = (name: string, data: object): Tables => TABLES.map((table) => (table[0] === name ? [name, table[1], data] : table));

const LAYER = { id: 'buildings', dataRef: 'city', afterRef: 'city_with_tower', type: 'buildings' };
const byClass = (more: object = {}): any => ({
  type: 'impact', outputTableName: 'change', layers: [LAYER], viewpoints: { dataRef: 'eyes', direction: { bearing: 'bearing' } },
  aggregation: { type: 'classes', includeBackground: true, backgroundLayerType: 'sky' }, ...more,
});
const byBuilding = (more: object = {}): any => byClass({
  layers: [{ ...LAYER, objectIdProperty: 'building_id' }], aggregation: { type: 'objects' }, ...more,
});

/** Whether the city a render run draws has the new tower. */
const hasTower = (params: any) => params.layers.some(({ collection: { features } }: any) =>
  features.some((row: any) => row.properties?.building_id === 'tower' && row.geometry.type !== 'GeometryCollection'
    || row.properties?.building_id === 'tower' && row.geometry.geometries?.length > 0));

/** A compute step: a node whose run hands on what it made. */
function mountStep(nodeId: string) {
  const outputCallback = jest.fn();
  const setOutput = jest.fn();
  const { result } = renderHook(() => useAutkGrammarBehavior(
    { nodeId, input: INPUT, defaultCode: '{}', outputCallback, interactionsCallback: jest.fn() } as any,
    { output: { code: '', content: '' }, setOutput, setCode: jest.fn(), templateData: {} } as any,
  ));
  return {
    run: async (spec: object) => { await act(async () => { await result.current.applyGrammar!(JSON.stringify(spec)); }); },
    /** The tables it handed on, by name; none when it handed nothing on. */
    handed: (): Record<string, any> => {
      const output = outputCallback.mock.calls.map((call) => call[1]).pop();
      const layers = output == null ? [] : output.dataType === 'outputs' ? output.data : [output];
      return Object.fromEntries(layers.map((layer: any) => [layer.layerName, layer]));
    },
    said: () => setOutput.mock.calls[setOutput.mock.calls.length - 1]?.[0],
  };
}

beforeEach(() => {
  resetAutkNodeMocks();
  resetComputeStandIns();
  mockKept.rows = {};
  feed(TABLES);
  // The new tower hides half the sky of the first viewer, and a tenth of a point of the second's.
  rendersSee((params, row) => {
    const sky = !hasTower(params) ? 0.75 : row === 0 ? 0.25 : 0.749;
    return {
      classes: { buildings: 1 - sky, sky },
      objects: {
        'buildings:tall': { looks: hasTower(params) ? 0.5 : 1, pixels: hasTower(params) ? 0.125 : 0.25 },
        ...(hasTower(params) ? { 'buildings:tower': { looks: 0.5, pixels: 0.25 } } : {}),
      },
    };
  });
  stubWebGpu();
});

afterEach(unstubWebGpu);

describe('an impact pass in a compute step', () => {
  test("counting classes, hands on each viewer's row with what it saw of each before and after, at its top", async () => {
    const step = mountStep('impact-classes');
    await step.run({ compute: [byClass()] });

    expect(step.said()).toEqual({
      code: 'success', content: 'Computed 4 layers: city (3 rows), city_with_tower (3 rows), eyes (2 rows), change (2 rows)',
    });
    const { change, city, eyes } = step.handed();
    expect(change.layerType).toBe('points');
    expect(change.data.crs).toEqual(UTM);
    const [first, second] = change.data.features.map((f: any) => f.properties);
    const saw = {
      before_buildings: 0.25, after_buildings: 0.75, change_buildings: 50, result_buildings: 'gain',
      before_sky: 0.75, after_sky: 0.25, change_sky: -50, result_sky: 'loss',
    };
    expect(first).toEqual({ view_id: 'v1', bearing: 0, ...saw, compute: saw });
    // A tenth of a point is within the limit of one.
    expect([second.view_id, second.result_sky, second.result_buildings]).toEqual(['v2', 'same', 'same']);
    // The tables it read are as they were.
    expect(eyes.data.features.map((f: any) => f.properties)).toEqual([{ view_id: 'v1', bearing: 0 }, { view_id: 'v2', bearing: 90 }]);
    expect(city.data.features.map((f: any) => f.properties.height)).toEqual([30, 90, null]);
  });

  test('counting objects, hands on a row for each building of either city, with where it stands and what is seen of it', async () => {
    const step = mountStep('impact-objects');
    await step.run({ compute: [byBuilding()] });

    const { change } = step.handed();
    expect(change.layerType).toBe('buildings');
    expect(change.data.crs).toEqual(UTM);
    const rows = change.data.features.map((f: any) => f.properties);
    expect(rows.map((row: any) => [row.building_id, row.stands, row.before_looks, row.after_looks, row.change_pixels, row.result_looks])).toEqual([
      ['tall', 'both', 1, 0.5, -12.5, 'loss'],
      ['low', 'before', 0, 0, 0, 'same'],
      ['tower', 'after', 0, 0.5, 25, 'gain'],
    ]);
    // The pass's layer goes on beside a building's own column of that name.
    expect(rows.map((row: any) => [row.layer, row.compute.layer])).toEqual([
      ['buildings', 'buildings'], ['buildings', 'buildings'], ['design A', 'buildings'],
    ]);
    // Each part keeps its height, and the one with none stands 6 m tall, as any pass reads it.
    expect(rows.map((row: any) => row.parts.map((part: any) => [part.min_height ?? 0, part.height]))).toEqual([[[0, 30], [30, 90]], [[0, 6]], [[0, 50]]]);
    expect(change.data.features.map((f: any) => f.geometry.type)).toEqual(Array(3).fill('GeometryCollection'));
  });

  test('draws a building with no height at the default in a table of polygons it draws as buildings, and hands that table on as it came', async () => {
    feed(TABLES.map(([name, type, data]) => [name, name === 'city' ? 'polygons' : type, data]));
    const step = mountStep('impact-default-height');
    await step.run({ compute: [byBuilding()] });

    const { change, city } = step.handed();
    expect(change.data.features.find((f: any) => f.properties.building_id === 'low').properties.parts).toEqual([{ geometryIndex: 0, height: 6 }]);
    expect(city.data.features[2].properties.height).toBeNull();
  });

  test('reads an empty table as a city without the layer, on either side', async () => {
    for (const [name, stands] of [['city', 'after'], ['city_with_tower', 'before']] as const) {
      feed(withRows(name, collection([])));
      const step = mountStep(`impact-empty-${name}`);
      await step.run({ compute: [byBuilding()] });
      expect(new Set(step.handed().change.data.features.map((f: any) => f.properties.stands))).toEqual(new Set([stands]));
      expect(step.said().code).toBe('success');
    }
  });

  test('keeps what it compared for a later pass, by its bare name, and a second comparison takes the place of the first', async () => {
    const step = mountStep('impact-twice');
    await step.run({ compute: [
      byClass(),
      byClass({ outputTableName: 'again', viewpoints: { dataRef: 'change', direction: { bearing: 'bearing' } }, layers: [{ ...LAYER, dataRef: 'city_with_tower', afterRef: 'city' }] }),
    ] });

    const { change, again } = step.handed();
    expect(change.data.features[0].properties.change_sky).toBe(-50);
    expect(again.data.features[0].properties).toMatchObject({ before_sky: 0.25, after_sky: 0.75, change_sky: 50, result_sky: 'gain' });
  });
});

describe('a pass that sees from places never ends under Done without a word', () => {
  /** What a step says when it runs *compute* and hands nothing on. */
  async function fails(nodeId: string, ...compute: object[]): Promise<string> {
    const step = mountStep(nodeId);
    await step.run({ compute });
    expect(step.said().code).toBe('error');
    expect(step.handed()).toEqual({});
    expect(rendersOfPasses()).toEqual([]);
    return step.said().content;
  }
  const looks = (more: object = {}) => ({
    type: 'render', outputTableName: 'views', layers: [{ id: 'city', dataRef: 'city', type: 'buildings' }],
    viewpoints: { dataRef: 'eyes', direction: { bearing: 'bearing' } }, aggregation: { type: 'classes' }, ...more,
  });

  test('a type autk-grammar does not know', async () => {
    expect(await fails('unknown-type', { type: 'impcat', outputTableName: 'change' })).toBe('Compute failed: change: Unknown compute pass type "impcat".');
    expect(await fails('unknown-type-with-a-table', { type: 'impcat', dataRef: 'nowhere', outputTableName: 'change' }))
      .toBe('Compute failed: change: Unknown compute pass type "impcat".');
  });

  test('a table the node does not have, as its viewpoints or in either city', async () => {
    expect(await fails('no-viewpoints', byClass({ viewpoints: { dataRef: 'eys' } }))).toBe('Compute failed: change: Impact pass "change": Table eys not found.');
    expect(await fails('no-second-city', byClass({ layers: [{ ...LAYER, afterRef: 'tower' }] })))
      .toBe('Compute failed: change: Impact pass "change": Table tower not found.');
    expect(await fails('no-viewpoints-to-look-from', looks({ viewpoints: { dataRef: 'eys', direction: { bearing: 'bearing' } } })))
      .toBe('Compute failed: views: Table eys not found.');
    expect(await fails('no-viewpoints-by-class', looks({ viewpoints: { dataRef: 'eys' }, aggregation: { type: 'classes', by: 'class' } })))
      .toBe('Compute failed: views: Table eys not found.');
  });

  test('viewpoints with no rows, and a table that arrived and cannot be read, which is no empty city', async () => {
    feed(withRows('eyes', collection([])));
    expect(await fails('empty-viewpoints', byClass())).toBe('Compute failed: change: eyes has no rows.');
    expect(await fails('empty-directions', looks())).toBe('Compute failed: views: eyes has no rows.');
    inputsByPath.current['art-city'] = {
      dataType: 'outputs',
      data: [
        ...['city', 'eyes'].map((name) => ({ dataType: 'geodataframe', data: TABLES.find(([held]) => held === name)![2], layerName: name })),
        { dataType: 'dataframe', data: { building_id: ['tower'] }, layerName: 'city_with_tower' },
      ],
    };
    expect(await fails('unreadable-city', byClass()))
      .toMatch(/^Compute failed: change: city_with_tower cannot be read\. .*city_with_tower has no geometry column/);
  });

  test('tables in degrees, or in two systems, the second city among them', async () => {
    const degrees = (features: any[]) => collection(features.map((f) => ({ ...f, geometry: { type: 'Point', coordinates: [-74.01, 40.71, 2] } })), null);
    feed([['city', 'buildings', degrees(CITY)], ['city_with_tower', 'buildings', degrees(AFTER)], ['eyes', 'points', degrees([eye('v1', 0)])]]);
    const inDegrees = ['eyes', 'city', 'city_with_tower'].map((name) => `${name} in EPSG:4326 (read from its numbers, as it names no system)`).join(', ');
    const bring = 'Bring them into one, in metres, with to_crs in the Python node that makes a table, or with workspaces in the Autark node that loads it.';
    expect(await fails('in-degrees', byClass()))
      .toBe(`Compute failed: change: this pass reads tables in degrees, and what is seen from a place is in metres: ${inDegrees}. ${bring}`);
    feed(withRows('city_with_tower', degrees(AFTER)));
    expect(await fails('in-two-systems', byClass())).toBe(
      'Compute failed: change: this pass reads tables in different coordinate systems: eyes in EPSG:32618, city in EPSG:32618, '
      + `city_with_tower in EPSG:4326 (read from its numbers, as it names no system). ${bring}`,
    );
  });

  test('a raster, of which nothing would be seen', async () => {
    const step = mountStep('raster-city');
    await step.run({ data: [{ type: 'geotiff', geotiffFileUrl: 'a.tif', outputTableName: 'city_with_tower' }], compute: [byClass()] });
    expect(step.said()).toEqual({
      code: 'error', content: 'This spec uses a compute pass over the raster "city_with_tower" at compute[0], which Curio does not run yet.',
    });
  });
});

describe('any other pass a node leaves out is named in its line', () => {
  const sky = { type: 'render', outputTableName: 'sky', layers: [{ id: 'city', dataRef: 'city', type: 'buildings' }], viewpoints: { dataRef: 'spots' }, aggregation: { type: 'classes' } };

  test('in a compute step, which hands on the rest as before', async () => {
    const step = mountStep('left-out-step');
    await step.run({ compute: [sky, { type: 'clusters', dataRef: 'eyes', outputColumnName: 'group' }] });
    expect(step.said()).toEqual({
      code: 'success',
      content: 'Computed 3 layers: city (3 rows), city_with_tower (3 rows), eyes (2 rows). '
        + 'sky: this pass did not run, since this node holds no table spots.',
    });
    expect(Object.keys(step.handed())).toEqual(['city', 'city_with_tower', 'eyes']);
  });

  test('in a node that draws, whose map draws the rest', async () => {
    feed([...TABLES, ['spots', 'points', collection([])]]);
    const node = mountAutkNode('left-out-map', undefined, { input: INPUT });
    await node.run({ compute: [sky], map: { layerRefs: [{ dataRef: 'city' }] } });
    expect(node.lastOutput()).toEqual({ code: 'success', content: 'sky: this pass did not run, since spots has no rows.' });
  });

  test('in a map of a basemap alone with nothing wired in, where one that sees from places fails', async () => {
    const map = { basemap: { source: 'osmLight' }, camera: { center: [-74.01, 40.71], zoom: 15 }, layerRefs: [] };
    const older = mountAutkNode('left-out-of-a-basemap', undefined, { input: '' });
    await older.run({ compute: [sky], map });
    expect(older.lastOutput()).toEqual({ code: 'success', content: 'sky: this pass did not run, since this node holds no table spots.' });

    const node = mountAutkNode('impact-over-a-basemap', undefined, { input: '' });
    await node.run({ compute: [byClass()], map });
    expect(node.lastOutput()).toEqual({ code: 'error', content: 'change: this pass cannot run, since this node holds no table eyes.' });
    expect(mockRuns).toHaveLength(1);
  });
});

describe('a node that computes and draws', () => {
  const MAP = { layerRefs: [{ dataRef: 'change', getFnv: 'compute.change_sky' }] };

  test('gives the run a line around its tables first, in the system they came in, and hands on in it', async () => {
    const node = mountAutkNode('impact-map', undefined, { input: INPUT });
    await node.run({ compute: [byClass()], map: MAP });

    expect(node.lastOutput()).toEqual({ code: 'success', content: '' });
    const { spec } = mockRuns[0];
    expect(spec.workspaces).toEqual([{ coordinateFormat: 'EPSG:32618', precisionGrid: 0.01 }]);
    expect(spec.data.map((source: any) => source.outputTableName)).toEqual(['__curio_area', 'city', 'city_with_tower', 'eyes']);
    expect(spec.compute).toEqual([byClass()]);
  });

  test('reads the document as it was for one that sees nothing from places', async () => {
    const node = mountAutkNode('older-map', undefined, { input: INPUT });
    await node.run({
      compute: [{ type: 'render', outputTableName: 'change', layers: [{ id: 'city', dataRef: 'city', type: 'buildings' }], viewpoints: { dataRef: 'eyes' }, aggregation: { type: 'classes' } }],
      map: { layerRefs: [{ dataRef: 'change' }] },
    });

    const { spec } = mockRuns[0];
    expect('workspaces' in spec).toBe(false);
    expect(spec.data.map((source: any) => source.outputTableName)).toEqual(['city', 'eyes']);
  });

  test('fails when its database kept fewer rows of a city than it was given, and says how many it lost', async () => {
    grammarLoads.on = true;
    mockKept.rows = { city_with_tower: 2 };
    const node = mountAutkNode('lost-tower', undefined, { input: INPUT });
    await node.run({ compute: [byClass()], map: MAP });

    expect(node.lastOutput()).toMatchObject({ code: 'error' });
    expect(node.lastOutput().content).toContain("city_with_tower: Autark's database dropped 1 of its 3 rows as it loaded them");
  });

  test('reads an empty city as one without the layer, and draws the buildings of the other', async () => {
    feed(withRows('city', collection([])));
    const node = mountAutkNode('impact-from-nothing', undefined, { input: INPUT });
    await node.run({ compute: [byBuilding()], map: { layerRefs: [{ dataRef: 'change' }] } });

    expect(node.lastOutput()).toEqual({ code: 'success', content: '' });
    expect(mockRuns[0].spec.compute[0].layers).toEqual([{ ...LAYER, objectIdProperty: 'building_id', dataRef: null }]);
  });

  test('says when what its map stands at has no rows, or cannot be read', async () => {
    const standing = { map: { camera: { standAt: { dataRef: 'eyes', direction: { bearing: 'bearing' } } }, layerRefs: [{ dataRef: 'city' }] } };
    feed(withRows('eyes', collection([])));
    const node = mountAutkNode('nowhere-to-stand', undefined, { input: INPUT });
    await node.run(standing);
    expect(node.lastOutput()).toEqual({ code: 'error', content: "The map's camera stands at a row of eyes, which has no rows." });

    inputsByPath.current['art-city'].data[2] = { dataType: 'dataframe', data: { view_id: ['v1'] }, layerName: 'eyes' };
    const unread = mountAutkNode('unread-place-to-stand', undefined, { input: { ...INPUT } });
    await unread.run(standing);
    expect(unread.lastOutput().content).toMatch(/^The map's camera stands at a row of eyes, which cannot be read\. .*eyes has no geometry column/);
    expect(mockRuns).toHaveLength(0);
  });
});

describe('a node whose own data section loads the cities it compares', () => {
  const OWN = TABLES.map(([outputTableName, layerType, geojsonObject]) => ({ type: 'geojson', outputTableName, layerType, coordinateFormat: 'EPSG:32618', geojsonObject }));

  /**
   * The sandbox: what each load it was sent set up and loaded, which it gives back in the workspaces it was loaded in, and
   * the tables of each output it was given to keep.
   */
  function sandbox() {
    const loads: Array<{ sources: any[]; workspaces: any[] | null }> = [];
    const kept: string[][] = [];
    const held = (code: string, name: string) => JSON.parse(new RegExp(`^const ${name} = (.*);$`, 'm').exec(code)![1]);
    const interpretCode = jest.fn((_unresolved: unknown, code: string, _input: unknown, _types: unknown, callback: (answer: object) => void) => {
      const loading = code.includes('const __sources = ');
      if (loading) {
        const load = { sources: held(code, '__sources'), workspaces: held(code, '__workspaceSetup') };
        loads.push(load);
        inputsByPath.current['art-loaded'] = {
          dataType: 'list',
          data: load.sources.map(({ outputTableName: name, layerType: type, geojsonObject: geojson, workspace }: any) => ({
            dataType: 'dict', data: { name, type, geojson, workspace },
          })),
        };
      } else {
        kept.push(JSON.parse(code.slice('const __wrapper = '.length, code.lastIndexOf(';\nreturn'))).data.map((table: any) => table.layerName));
      }
      callback({ stdout: [], stderr: '', output: loading ? { path: 'art-loaded', dataType: 'list' } : { path: 'art-kept', dataType: 'outputs' } });
    });
    return { loads, kept, jsInterpreter: { interpretCode } };
  }

  /** The load in which autk-db cuts no table to another: each in a workspace of its own, in the system of its file. */
  const ALONE = {
    sources: OWN.map((source, at) => ({ ...source, workspace: `__curio_alone_${at}` })),
    workspaces: OWN.map((_source, at) => ({ name: `__curio_alone_${at}`, coordinateFormat: 'EPSG:32618', precisionGrid: 0.01 })),
  };

  test('a compute step has each loaded whole, and hands them on under their own names', async () => {
    const { loads, kept, jsInterpreter } = sandbox();
    const step = mountAutkNode('own-cities-step', undefined, { input: '', data: { jsInterpreter, outputCallback: jest.fn() } });
    await step.run({ data: OWN, compute: [byClass()] });

    expect(step.lastOutput()).toEqual({
      code: 'success', content: 'Computed 4 layers: city (3 rows), city_with_tower (3 rows), eyes (2 rows), change (2 rows)',
    });
    expect(loads).toEqual([ALONE]);
    expect(kept).toEqual([['city', 'city_with_tower', 'eyes', 'change']]);
  });

  test('so does a node that draws, which gives its run a line around them', async () => {
    const { loads, jsInterpreter } = sandbox();
    const node = mountAutkNode('own-cities-map', undefined, { input: '', data: { jsInterpreter } });
    await node.run({ data: OWN, compute: [byClass()], map: { layerRefs: [{ dataRef: 'city_with_tower' }] } });

    expect(node.lastOutput()).toEqual({ code: 'success', content: '' });
    expect(loads).toEqual([ALONE]);
    const { spec } = mockRuns[0];
    expect(spec.data.map((source: any) => [source.workspace, source.outputTableName]))
      .toEqual(['__curio_area', 'city', 'city_with_tower', 'eyes'].map((name) => [undefined, name]));
    expect(spec.workspaces).toEqual([{ coordinateFormat: 'EPSG:32618', precisionGrid: 0.01 }]);
  });

  test('fails, in words, over a city a join of the section changes where autk-db may cut it', async () => {
    const { loads, jsInterpreter } = sandbox();
    const node = mountAutkNode('own-joined-city', undefined, { input: '', data: { jsInterpreter } });
    await node.run({ data: [...OWN, { type: 'join', dataRef: 'city_with_tower', joinDataRef: 'city' }], compute: [byClass()] });

    expect(node.lastOutput().code).toBe('error');
    expect(node.lastOutput().content).toContain(
      "city_with_tower: another source of this node's data section reads it, in a database where city is loaded before it, and Autark cuts it to that table there.",
    );
    expect(loads).toHaveLength(0);
  });
});

describe('withLiftedComparison', () => {
  test('is the same object for a table whose rows hold their comparison already, or none', () => {
    const lifted = withLiftedComparison(collection([{ type: 'Feature', geometry: null, properties: { compute: { after_sky: 1, stands: 'both', layer: 'a', other: 2 } } }]));
    expect(lifted.features[0].properties).toEqual({ after_sky: 1, stands: 'both', layer: 'a', compute: { after_sky: 1, stands: 'both', layer: 'a', other: 2 } });
    expect(withLiftedComparison(lifted)).toBe(lifted);
    const none = collection([{ type: 'Feature', geometry: null, properties: null }, building('a', 0, 3)]);
    expect(withLiftedComparison(none)).toBe(none);
  });
});
