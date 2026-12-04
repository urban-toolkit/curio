/**
 * Each Autark draw ends the DuckDB worker of the draw before it
 * (adapters/node/autkDbClose).
 *
 * autk-grammar makes a database for every run, and DuckDB-Wasm runs each in a
 * worker that compiles its own WebAssembly. Nothing ended them, so every map
 * draw kept one more. The Crown Heights dashboard draws three maps a day: in
 * Firefox, which caps the WebAssembly code a page may compile, the second day
 * picked ran out of it ("failed to allocate executable memory for module",
 * then "out of memory") and its three maps stayed gray. Chromium kept them:
 * 5 workers on open, then 4 more with each day, none ended (dev, 0.17.8).
 *
 * The grammar is a stand-in (_support/autkNodeMocks) that loads each run's
 * sources through its data adapter, the node's around its own (`grammarLoads`),
 * so each run goes on the database the node hands it (autkDbClose
 * `runDatabase`), made by the AutkDb below, which ends with the `destroy()`
 * each run records (`dbDestroy`), as autk-db 5's AutkDb ends its DuckDB
 * worker.
 */

jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock('../../../JavaScriptInterpreter', () => ({ JavaScriptInterpreter: class { } }));
jest.mock('@urban-toolkit/autk-grammar', () => require('../../_support/autkNodeMocks').autkGrammarModule, { virtual: true });
jest.mock('@urban-toolkit/autk-compute', () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });
// A data step's database (loadSpecLayers) and a map node's own (autkDbClose
// runDatabase), which ends its DuckDB worker with its `destroy()`, as autk-db
// 5's AutkDb does.
const mockDatabases: Array<{ destroy: jest.Mock; layersRead: () => number }> = [];
jest.mock(
  '@urban-toolkit/autk-db',
  () => ({
    DEFAULT_WORKSPACE_CRS: 'EPSG:3395',
    DEFAULT_WORKSPACE_NAME: 'autk',
    AutkDb: class {
      private tables: Array<{ name: string; type: string; features: any[] }> = [];
      private read = 0;
      destroy = jest.fn(async () => undefined);
      constructor() {
        mockDatabases.push({ destroy: this.destroy, layersRead: () => this.read });
      }
      async init() { }
      // The default workspace, which autk-grammar's data adapter enters.
      getCurrentWorkspace() { return 'autk'; }
      async setWorkspace() { }
      async loadGeojson(source: any) {
        this.tables.push({ name: source.outputTableName, type: 'parks', features: source.geojsonObject.features });
      }
      getLayersMetadata() { return this.tables.map(({ name, type }) => ({ name, type })); }
      async getLayer(name: string) {
        // A read after the database ended fails, as one of a destroyed AutkDb does.
        if (this.destroy.mock.calls.length > 0) throw new Error('the database was destroyed');
        this.read += 1;
        const table = this.tables.find((t) => t.name === name)!;
        return { type: 'FeatureCollection', features: table.features.map((f) => ({ ...f })) };
      }
    },
  }),
  { virtual: true },
);

import { failedDraws, grammarLoads, grammarRuns, resetAutkNodeMocks } from '../../_support/autkNodeMocks';
import { mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';
import { loadSpecLayers } from '../../../adapters/node/autkLayerMaterialize';

const MAP = { layerRefs: [{ dataRef: 'input_0', getFnv: 'pop' }] };
const ended = () => grammarRuns.map((run) => run.dbDestroy.mock.calls.length);

beforeEach(() => {
  resetAutkNodeMocks();
  grammarLoads.on = true;
  mockDatabases.length = 0;
  stubWebGpu();
});

afterEach(unstubWebGpu);

describe("a map's draws", () => {
  test("the next draw ends the DuckDB worker of the draw before, and keeps its own", async () => {
    const node = mountAutkNode('map-1');

    await node.run({ map: MAP });
    expect(ended()).toEqual([0]);
    await node.run({ map: MAP });

    expect(ended()).toEqual([1, 0]);
  });

  test("four days drawn keep one worker, the last day's", async () => {
    const node = mountAutkNode('map-1');

    for (let day = 0; day < 4; day += 1) await node.run({ map: MAP });

    expect(ended()).toEqual([1, 1, 1, 0]);
  });

  test('a map that leaves the page ends its last draw\'s worker', async () => {
    const node = mountAutkNode('map-1');
    await node.run({ map: MAP });

    node.unmount();

    expect(ended()).toEqual([1]);
  });

  test('a draw that fails ends the worker it started', async () => {
    failedDraws.error = new Error('Binder Error: no table named parks');
    const node = mountAutkNode('map-1');

    await node.run({ map: MAP });

    expect(node.lastOutput()?.code).toBe('error');
    expect(ended()).toEqual([1]);
  });

  // No node keeps the maps of a draw that failed: the grammar's own destroy()
  // ends them, once the node has ended the worker.
  test('a draw that fails destroys the maps it made, after it ends its worker', async () => {
    failedDraws.error = new Error('Binder Error: no table named parks');
    const node = mountAutkNode('map-1');

    await node.run({ map: MAP });

    const [run] = grammarRuns;
    expect(run.destroy).toHaveBeenCalledTimes(1);
    expect(run.dbDestroy).toHaveBeenCalledTimes(1);
    expect(run.dbDestroy.mock.invocationCallOrder[0]).toBeLessThan(run.destroy.mock.invocationCallOrder[0]);
  });

  test('guard: a draw that succeeds is not destroyed by its run', async () => {
    const node = mountAutkNode('map-1');

    await node.run({ map: MAP });

    expect(grammarRuns.map((run) => run.destroy.mock.calls.length)).toEqual([0]);
  });
});

describe("a data step's layers", () => {
  test('are all read before the worker that loaded them ends', async () => {
    const features = [{ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: { pop: 1 } }];

    const layers = await loadSpecLayers({
      data: [{ type: 'geojson', outputTableName: 'parks', geojsonObject: { type: 'FeatureCollection', features } }],
    });

    expect(layers.map((layer) => [layer.name, layer.geojson.features.length])).toEqual([['parks', 1]]);
    expect(mockDatabases.map((database) => [database.layersRead(), database.destroy.mock.calls.length])).toEqual([[1, 1]]);
  });
});
