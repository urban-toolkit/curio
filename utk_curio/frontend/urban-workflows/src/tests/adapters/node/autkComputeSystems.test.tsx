/**
 * The coordinate systems of the tables one pass of a compute step reads
 * (adapters/node/autkComputeBlocks). With no database, a pass computes over
 * the coordinates of its tables as they come. So a pass whose tables are in
 * more than one system does not run: it is a failure, in words that name each
 * table with its system and say what to do, and the node hands nothing on.
 *
 * What a pass can compute over runs as it did: tables in one system, however
 * each spells its name; a step that also holds a table in another system, or
 * another workspace's table of the same name, which no pass reads; the
 * windows a pass wrote, a new table that names no system and is in that of
 * its buildings; a table a pass reads only numbers of; and a table with no
 * shapes, which is in none.
 *
 * The passes run through autk-grammar's own compute code, the build the app
 * bundles, on a stand-in autk-compute that records each dispatch
 * (_support/autkComputeStandIns).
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

import { applyComputeBlocks } from '../../../adapters/node/autkComputeBlocks';
import { inputsByPath, resetAutkNodeMocks, showToast as mockShowToast } from '../../_support/autkNodeMocks';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';
import { computeRuns, resetComputeStandIns } from '../../_support/autkComputeStandIns';

/** A system as a table's GeoJSON `crs` names it: UTM zone 16, World Mercator, and a projected one with no code. */
const UTM = { name: 'urn:ogc:def:crs:EPSG::32616' };
const MERCATOR = { name: 'urn:ogc:def:crs:EPSG::3395' };
const CITY_GRID = { name: 'City grid', projected: true };

/** The Loop in each: in UTM's metres, in World Mercator's, and in degrees. */
const IN_UTM = [447800, 4636600];
const IN_MERCATOR = [-9755000, 5142500];
const IN_DEGREES = [-87.63, 41.88];

/** A table of one feature, *geometry*, in the system its `crs` names; one with no *crs* names none. */
function table(name: string, type: string, geometry: object | null, crs?: object, properties: object = { height: 30 }): any {
  return {
    name,
    type,
    geojson: {
      type: 'FeatureCollection',
      ...(crs ? { crs: { type: 'name', properties: crs } } : {}),
      features: [{ type: 'Feature', geometry, properties }],
    },
  };
}

/** A building 40 by 40 on the ground at *place*, and a camera there. */
const walls = (crs: object | undefined, [x, y]: number[]) => table('walls', 'buildings', {
  type: 'Polygon', coordinates: [[[x, y], [x + 40, y], [x + 40, y + 40], [x, y + 40], [x, y]]],
}, crs);
const cameras = (crs: object | undefined, place: number[]) => table('cameras', 'points', { type: 'Point', coordinates: place }, crs);

/** A render pass that writes `sky`: the walls seen from each feature of *viewpoints*. */
const sky = (viewpoints = 'cameras') => ({
  type: 'render', outputTableName: 'sky', layers: [{ id: 'walls', dataRef: 'walls', type: 'buildings' }],
  viewpoints: { dataRef: viewpoints }, aggregation: { type: 'classes' },
});
/** A GPGPU pass over the cameras that reads *more* of another table. */
const over = (more: object) => ({
  dataRef: 'cameras', attributes: { at: 'geometry' }, wgslFunction: 'return 0.0;', outputColumnName: 'near', ...more,
});

/** What a pass that writes *written* says of its tables, each with its system in *told*. */
const said = (written: string, told: string) =>
  `${written}: this pass reads tables in different coordinate systems: ${told}. Bring them into one, in metres, with `
  + 'to_crs in the Python node that makes a table, or with workspaces in the Autark node that loads it.';

/** How many dispatches reached autk-compute. */
const dispatched = () => computeRuns.gpgpu.mock.calls.length + computeRuns.render.mock.calls.length;

beforeEach(() => {
  resetAutkNodeMocks();
  resetComputeStandIns();
  stubWebGpu();
});

afterEach(unstubWebGpu);

describe('a pass over tables in more than one coordinate system does not run, and says so', () => {
  const REFUSED: Array<[string, any[], any, string]> = [
    [
      "a render pass's viewpoints and its layer",
      [walls(UTM, IN_UTM), cameras(MERCATOR, IN_MERCATOR)], sky(),
      said('sky', 'cameras in EPSG:3395, walls in EPSG:32616'),
    ],
    [
      "a GPGPU pass's table and the one a uniform reads a corner of",
      [walls(MERCATOR, IN_MERCATOR), cameras(UTM, IN_UTM)],
      over({ uniforms: { west: { fromFeature: { layer: 'walls', path: 'geometry.coordinates.0.0.0' } } } }),
      said('cameras', 'cameras in EPSG:32616, walls in EPSG:3395'),
    ],
    [
      "a GPGPU pass's table, which names no system, and the one a matrix reads",
      [walls(UTM, IN_UTM), cameras(undefined, IN_DEGREES)],
      over({ uniformMatrices: { ring: { fromFeature: { layer: 'walls', path: 'geometry.coordinates.0' }, cols: 2 } } }),
      said('cameras', 'cameras in EPSG:4326 (read from its numbers, as it names no system), walls in EPSG:32616'),
    ],
    [
      'a system with no code, whose numbers read as those of the other',
      [walls(MERCATOR, IN_MERCATOR), cameras(CITY_GRID, IN_UTM)], sky(),
      said('sky', 'cameras in City grid (a system with no code), walls in EPSG:3395'),
    ],
  ];

  test.each(REFUSED)('%s', async (_which, tables, pass, message) => {
    const failures: string[] = [];
    const out = await applyComputeBlocks(tables, [pass], failures);
    expect(failures).toEqual([message]);
    expect(dispatched()).toBe(0);
    expect(out).toEqual(tables);
  });

  test('the node shows it as an error, and hands nothing on', async () => {
    inputsByPath.current = {
      'art-scene': {
        dataType: 'outputs',
        data: [walls(UTM, IN_UTM), cameras(MERCATOR, IN_MERCATOR)].map(({ name, type, geojson }) => ({
          dataType: 'geodataframe', data: geojson, layerName: name, layerType: type,
        })),
      },
    };
    const outputCallback = jest.fn();
    const node = mountAutkNode('two-systems', undefined, {
      input: { path: 'art-scene', dataType: 'outputs' }, data: { outputCallback },
    });

    await node.run({ compute: [sky()] });

    const content = `Compute failed: ${said('sky', 'cameras in EPSG:3395, walls in EPSG:32616')}`;
    expect(node.lastOutput()).toEqual({ code: 'error', content });
    expect(mockShowToast).toHaveBeenCalledWith(content, 'error');
    expect(outputCallback).not.toHaveBeenCalled();
  });
});

describe('guard: a pass whose tables share a coordinate system runs', () => {
  const RUNS: Array<[string, any[], any[]]> = [
    ['however each spells its name', [walls(UTM, IN_UTM), cameras({ name: 'EPSG:32616' }, IN_UTM)], [sky()]],
    ['a system with no code', [walls(CITY_GRID, IN_UTM), cameras(CITY_GRID, IN_UTM)], [sky()]],
    [
      'beside a table in another system, and one of the same name in another workspace, that no pass reads',
      [
        walls(UTM, IN_UTM), cameras(UTM, IN_UTM),
        table('trees', 'points', { type: 'Point', coordinates: IN_MERCATOR }, MERCATOR),
        { ...walls(MERCATOR, IN_MERCATOR), workspace: 'east' },
      ],
      [sky()],
    ],
    [
      'the windows a pass wrote and the buildings they are on',
      [walls(UTM, IN_UTM)],
      [{ type: 'windows', dataRef: 'walls', floors: 2, outputTableName: 'windows' }, sky('windows')],
    ],
    [
      'beside a table in another system it reads only a number of',
      [cameras(UTM, IN_UTM), walls(MERCATOR, IN_MERCATOR)],
      [over({ uniforms: { height: { fromFeature: { layer: 'walls', path: 'properties.height' } } } })],
    ],
    [
      'over numbers alone, beside the shapes of a table in another system',
      [cameras(UTM, IN_UTM), walls(MERCATOR, IN_MERCATOR)],
      [over({
        attributes: { tall: 'height' },
        uniformMatrices: { ring: { fromFeature: { layer: 'walls', path: 'geometry.coordinates.0' }, cols: 2 } },
      })],
    ],
    [
      'a table with no shapes is in none',
      [cameras(UTM, IN_UTM), table('sun', 'points', null, undefined, { altitude: 40 })],
      [over({ uniforms: { altitude: { fromFeature: { layer: 'sun', path: 'properties.altitude' } } } })],
    ],
  ];

  test.each(RUNS)('%s', async (_which, tables, passes) => {
    const failures: string[] = [];
    const out = await applyComputeBlocks(tables, passes, failures);
    expect(failures).toEqual([]);
    expect(dispatched()).toBe(1);
    // Every table the step held is handed on, each where it was.
    expect(out.slice(0, tables.length).map((layer) => [layer.name, layer.workspace]))
      .toEqual(tables.map((layer) => [layer.name, layer.workspace]));
  });
});
