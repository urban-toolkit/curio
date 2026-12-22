/**
 * A table in a projected coordinate system with no code, which Autark cannot
 * place, on an Autark node (utils/geoCrs `systemOfLayer`): a map that draws it,
 * a pass of a map or a heatmap that reads it, and a compute step that loads it
 * into a database of its own each fail in the same words, which name the table,
 * what its system calls itself, and what to do. A map with other layers draws
 * those and says the same of the one it left out.
 *
 * What places nothing runs as it did: a plot, and a compute step with no
 * database, which hands the system on, so a map after it says so. A table
 * whose system has a code, any authority's, is drawn by that code.
 *
 * The grammar is the stand-in of _support/autkNodeMocks, with the compute code
 * of the build the app bundles on the stand-ins of _support/autkComputeStandIns.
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
/** The tables a compute step loaded into its database, in order. */
const mockLoads: string[] = [];
jest.mock(
  '@urban-toolkit/autk-db',
  () => ({
    AutkDb: class {
      async init() { }
      async loadGeojson({ outputTableName }: any) { mockLoads.push(outputTableName); }
      getWorkspaceConfiguration() { return { crs: 'EPSG:3395' }; }
    },
    DEFAULT_WORKSPACE_CRS: 'EPSG:3395',
    DEFAULT_WORKSPACE_NAME: 'autk',
  }),
  { virtual: true },
);

import {
  grammarRuns as mockRuns,
  inputsByPath,
  resetAutkNodeMocks,
  showToast as mockShowToast,
} from '../../_support/autkNodeMocks';
import { resetComputeStandIns } from '../../_support/autkComputeStandIns';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';

/** Three points in metres, each with a `value`, in the system whose GeoJSON `crs` says *properties*. */
const metres = (properties: object) => ({
  type: 'FeatureCollection',
  crs: { type: 'name', properties },
  features: [1, 2, 3].map((value, i) => ({
    type: 'Feature',
    geometry: { type: 'Point', coordinates: [447000 + 10 * i, 4636000] },
    properties: { value },
  })),
});

/** What the sandbox says of a projected system with no code: what it calls itself, `unknown` when nothing. */
const NAMELESS = { name: 'unknown', projected: true };
const OF_ITS_OWN = { name: 'City grid', projected: true };

/** Why Autark cannot place *table*, whose system is *system*. */
const said = (table: string, system = 'a CRS with no name or code') =>
  `${table} is in ${system}, so Autark cannot place it. Reproject it with to_crs(4326) in the node that makes it.`;
const nothingDrawn = (why: string) =>
  `rendered nothing: ${why} The upstream node that feeds it is what must change; this document is not at fault.`;

const MAP = { layerRefs: [{ dataRef: 'input_0' }] };
const PASS = {
  dataRef: 'input_0', attributes: { v: 'properties.value' }, wgslFunction: 'return v * 2.0;', outputColumnName: 'twice',
};
const HEATMAP = {
  type: 'heatmap', joinDataRef: 'input_0', outputTableName: 'density',
  near: { distance: 400 }, grid: { rows: 2, columns: 3 },
};
const TWO_INPUTS = {
  dataType: 'outputs',
  data: [{ path: 'art-parks', dataType: 'geodataframe' }, { path: 'art-roads', dataType: 'geodataframe' }],
};

beforeEach(() => {
  resetAutkNodeMocks();
  resetComputeStandIns();
  mockLoads.length = 0;
  stubWebGpu();
});

afterEach(unstubWebGpu);

describe('a table in a projected system with no code', () => {
  test.each([
    ['a map that draws it', { map: MAP }],
    ['a pass of a map that reads it', {
      compute: [{ ...PASS, outputTableName: 'doubled' }], map: { layerRefs: [{ dataRef: 'doubled' }] },
    }],
    ['a heatmap that bins it', { data: [HEATMAP] }],
  ])('%s fails, saying which table, in what system, and what to do', async (_reads, spec) => {
    const node = mountAutkNode('unplaced', metres(NAMELESS));

    await node.run(spec);

    const says = nothingDrawn(said('input_0'));
    expect(node.lastOutput()).toEqual(expect.objectContaining({ code: 'error', content: says }));
    expect(mockShowToast).toHaveBeenCalledWith(says, 'error');
    expect(mockRuns).toHaveLength(0);
  });

  test('a system with a name of its own is named by it', async () => {
    const node = mountAutkNode('unplaced', metres(OF_ITS_OWN));

    await node.run({ map: MAP });

    expect(node.lastOutput()).toEqual(expect.objectContaining({
      code: 'error', content: nothingDrawn(said('input_0', 'City grid, which has no code')),
    }));
  });

  test('a map of other layers too draws those, and says why it left it out', async () => {
    inputsByPath.current = {
      'art-parks': { dataType: 'geodataframe', data: metres({ name: 'urn:ogc:def:crs:EPSG::26916' }) },
      'art-roads': { dataType: 'geodataframe', data: metres(NAMELESS) },
    };
    const node = mountAutkNode('unplaced', undefined, { input: TWO_INPUTS });

    await node.run({ map: { layerRefs: [{ dataRef: 'input_0' }, { dataRef: 'input_1' }] } });

    expect(mockRuns).toHaveLength(1);
    expect(mockRuns[0].spec.map.layerRefs).toEqual([{ dataRef: 'input_0' }]);
    const { code, content } = node.lastOutput();
    expect(code).toBe('success');
    expect(content).toContain('drew 1 of 2 layers: ');
    expect(content).toContain(said('input_1'));
  });

  test('a compute step that loads it into a database of its own fails in the same words', async () => {
    const node = mountAutkNode('unplaced', metres(NAMELESS));

    await node.run({ compute: [{ ...PASS, writeBack: true }] });

    expect(node.lastOutput()).toEqual({ code: 'error', content: `Compute failed: input_0: ${said('input_0')}` });
    expect(mockLoads).toEqual([]);
  });

  test('guard: a plot of it is drawn, as a plot places nothing', async () => {
    const node = mountAutkNode('unplaced', metres(NAMELESS));

    await node.run({ plot: { dataRef: 'input_0', mark: 'bar', axis: ['value', '@transform'], transform: { preset: 'binning-1d' } } });

    expect(node.lastOutput()).toEqual({ code: 'success', content: '' });
    expect(mockRuns[0].spec.data.map((source: any) => source.outputTableName)).toEqual(['input_0']);
  });

  test('guard: a compute step with no database runs, and hands the system on with its result', async () => {
    const outputCallback = jest.fn();
    const node = mountAutkNode('unplaced', metres(NAMELESS), { data: { outputCallback } });

    await node.run({ compute: [{ ...PASS, outputTableName: 'doubled' }] });

    expect(node.lastOutput()).toEqual({ code: 'success', content: 'Computed 2 layers: input_0 (3 rows), doubled (3 rows)' });
    const handed = outputCallback.mock.calls[outputCallback.mock.calls.length - 1][1];
    expect(handed.data.map((layer: any) => [layer.layerName, layer.data.crs.properties])).toEqual([
      ['input_0', NAMELESS], ['doubled', NAMELESS],
    ]);
  });
});

test.each([
  ["EPSG's", 'urn:ogc:def:crs:EPSG::26916', 'EPSG:26916'],
  ["ESRI's", 'urn:ogc:def:crs:ESRI::102003', 'ESRI:102003'],
])('a table whose system has a code of %s is drawn by it', async (_whose, name, code) => {
  const node = mountAutkNode('placed', metres({ name }));

  await node.run({ map: MAP });

  expect(node.lastOutput()).toEqual({ code: 'success', content: '' });
  expect(mockRuns[0].spec.data.map((source: any) => source.coordinateFormat)).toEqual([code]);
});
