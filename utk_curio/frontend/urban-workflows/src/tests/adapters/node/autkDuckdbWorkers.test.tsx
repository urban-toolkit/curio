/**
 * An Autark map ends the DuckDB worker of its draw as the draw ends, and the
 * page keeps at most four alive at once (adapters/node/autkDbClose).
 *
 * autk-grammar makes a database for every run, and DuckDB-Wasm runs each in a
 * worker that compiles its own WebAssembly. Nothing ended them, so every map
 * draw kept one more. The Crown Heights dashboard draws three maps a day: in
 * Firefox, which caps the WebAssembly code a page may compile, the second day
 * picked ran out of it ("failed to allocate executable memory for module",
 * then "out of memory") and its three maps stayed gray. Chromium kept them:
 * 5 workers on open, then 4 more with each day, none ended (dev, 0.17.8).
 * Once each draw ended the worker of the draw before, every map still kept
 * its own: the Lower Manhattan park shade dataflow's 10 maps kept 10 workers,
 * and in Firefox a map ran out of memory loading DuckDB's spatial extension.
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
// What the next databases' `init()` does: waits for *until*, when a test sets
// it, and fails for the next *failing* of them, as one whose worker cannot
// start does.
const mockInits: { until: Promise<void> | null; failing: number } = { until: null, failing: 0 };
// A data step's database (loadSpecLayers) and a map node's own (autkDbClose
// runDatabase), which ends its DuckDB worker with its `destroy()`, as autk-db
// 5's AutkDb does.
const mockDatabases: Array<{ db: any; destroy: jest.Mock; layersRead: () => number }> = [];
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
        mockDatabases.push({ db: this, destroy: this.destroy, layersRead: () => this.read });
      }
      async init() {
        if (mockInits.until) await mockInits.until;
        if (mockInits.failing > 0) {
          mockInits.failing -= 1;
          throw new Error('the DuckDB worker could not start');
        }
      }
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

import { act, waitFor } from '@testing-library/react';
import {
  AutkGrammar,
  drawnExports,
  failedDraws,
  grammarLoads,
  grammarRuns,
  inputsByPath,
  resetAutkNodeMocks,
  showToast,
} from '../../_support/autkNodeMocks';
import { lastSelection, mountAutkNode, stubWebGpu, unstubWebGpu } from '../../_support/autkNode';
import * as pageDatabases from '../../../adapters/node/autkDbClose';
import { closeAutkDb, newAutkDb } from '../../../adapters/node/autkDbClose';
import { loadSpecLayers } from '../../../adapters/node/autkLayerMaterialize';

const MAP = { layerRefs: [{ dataRef: 'input_0', getFnv: 'pop' }] };
const ended = () => grammarRuns.map((run) => run.dbDestroy.mock.calls.length);
/** Let every promise settle that can. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  resetAutkNodeMocks();
  grammarLoads.on = true;
  mockDatabases.length = 0;
  mockInits.until = null;
  mockInits.failing = 0;
  // Every place free, as on a page just opened.
  (pageDatabases as unknown as { __resetAutkDbPlaces?: () => void }).__resetAutkDbPlaces?.();
  stubWebGpu();
});

afterEach(async () => {
  unstubWebGpu();
  // Each database a test left alive ends, and its place with it.
  mockDatabases.forEach(({ db }) => closeAutkDb(db));
  await settle();
});

describe("a map's draws", () => {
  test('a draw ends its DuckDB worker as it ends, and so does the next', async () => {
    const node = mountAutkNode('map-1');

    await node.run({ map: MAP });
    expect(ended()).toEqual([1]);
    await node.run({ map: MAP });

    expect(ended()).toEqual([1, 1]);
  });

  test('four days drawn keep no worker', async () => {
    const node = mountAutkNode('map-1');

    for (let day = 0; day < 4; day += 1) await node.run({ map: MAP });

    expect(ended()).toEqual([1, 1, 1, 1]);
  });

  test('a map that leaves the page has no worker left, and ends none twice', async () => {
    const node = mountAutkNode('map-1');
    await node.run({ map: MAP });
    expect(ended()).toEqual([1]);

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

  // A pick reads the features the map was handed, which the node keeps as
  // the draw ends, not the database the draw ended: a table of another
  // workspace than the default too, which autk-grammar's `data` does not list.
  test('a pick once the draw ended its worker names its row, on a layer of another workspace', async () => {
    const line = (x: number) => ({
      type: 'Feature',
      geometry: { type: 'LineString', coordinates: [[x, 41.88], [x + 0.001, 41.881]] },
      properties: { x },
    });
    const lines = (...xs: number[]) => ({ type: 'FeatureCollection', features: xs.map(line) });
    // What an upstream Autark data node hands on: `lines` in the default workspace and in `east`.
    inputsByPath.current = {
      'art-ws': {
        dataType: 'list',
        data: [
          { name: 'lines', type: 'polylines', geojson: lines(-87.6) },
          { name: 'lines', type: 'polylines', geojson: lines(-87.5, -87.49, -87.48), workspace: 'east' },
        ],
      },
    };
    // autk-db exports east's rows in an order of its own.
    drawnExports.of = (_table, rows) => [...rows].reverse();
    const node = mountAutkNode('ws-map', undefined, { input: { path: 'art-ws', dataType: 'list' } });

    await node.run({ map: { workspace: 'east', layerRefs: [{ dataRef: 'lines', isPick: true }] } });
    expect(ended()).toEqual([1]);
    await act(async () => {
      grammarRuns[0].pick([0]);
      await settle();
    });

    // The first feature drawn is east's third row.
    expect(lastSelection(node)?.data).toEqual([2]);
  });
});

describe("a map's draw that waits for a database", () => {
  /** The page's four places, each taken by a database. */
  const takeEveryPlace = () => Promise.all([0, 1, 2, 3].map(() => newAutkDb()));
  /** Once the node's draw has asked the page for its database. */
  const asked = async () => {
    await waitFor(() => expect(AutkGrammar.mock.results.some((made: any) => made.value?.run?.mock.calls.length > 0)).toBe(true));
    await act(async () => { await settle(); });
  };

  test('waits, running, while four are alive, and draws once one of them ends', async () => {
    const four = await takeEveryPlace();
    const node = mountAutkNode('map-1');

    const { ended: drawn } = await node.start({ map: MAP });
    await asked();
    expect(mockDatabases).toHaveLength(4);
    expect(node.lastOutput()?.code).toBe('exec');

    closeAutkDb(four[0]);
    await act(async () => { await drawn; });
    expect(mockDatabases).toHaveLength(5);
    expect(node.lastOutput()?.code).toBe('success');
    expect(ended()).toEqual([1]);
  });

  // A deleted node leaves the page, and so does every node of a dataflow
  // switched or closed.
  test('of a map that leaves the page makes no database, and says nothing', async () => {
    const four = await takeEveryPlace();
    const node = mountAutkNode('map-1');
    await node.start({ map: MAP });
    await asked();
    expect(mockDatabases).toHaveLength(4);

    node.unmount();
    closeAutkDb(four[0]);
    await act(async () => { await settle(); });

    expect(mockDatabases).toHaveLength(4);
    expect(grammarRuns).toHaveLength(0);
    expect(showToast).not.toHaveBeenCalled();
    // The place it waited for went to no one: the next ask has it at once.
    await newAutkDb();
    expect(mockDatabases).toHaveLength(5);
  });

  test('of a map run again draws once, the document asked for last', async () => {
    const four = await takeEveryPlace();
    const node = mountAutkNode('map-1');
    const first = await node.start({ map: MAP });
    await asked();
    expect(mockDatabases).toHaveLength(4);

    await node.start({ map: { layerRefs: [{ dataRef: 'input_0', getFnv: 'pop', isPick: true }] } });
    closeAutkDb(four[0]);
    await act(async () => { await first.ended; });

    expect(mockDatabases).toHaveLength(5);
    expect(grammarRuns).toHaveLength(1);
    expect(grammarRuns[0].spec.map.layerRefs[0].isPick).toBe(true);
    expect(node.lastOutput()?.code).toBe('success');
    expect(showToast).not.toHaveBeenCalled();
    expect(ended()).toEqual([1]);
  });

  test('a database made for a map that left the page meanwhile ends at once, and draws nothing', async () => {
    let release = () => {};
    mockInits.until = new Promise<void>((resolve) => { release = resolve; });
    const node = mountAutkNode('map-1');
    await node.start({ map: MAP });
    await waitFor(() => expect(mockDatabases).toHaveLength(1));

    node.unmount();
    await act(async () => {
      release();
      await settle();
    });

    expect(mockDatabases[0].destroy).toHaveBeenCalledTimes(1);
    expect(grammarRuns).toHaveLength(0);
    expect(showToast).not.toHaveBeenCalled();
  });
});

describe("the page's databases", () => {
  test('at most four are alive at once: a fifth waits until one of them ends', async () => {
    const four = await Promise.all([0, 1, 2, 3].map(() => newAutkDb()));
    let fifth: unknown = null;
    const asked = newAutkDb().then((db) => { fifth = db; });
    await settle();
    expect(mockDatabases).toHaveLength(4);
    expect(fifth).toBeNull();

    closeAutkDb(four[0]);
    await asked;

    expect(four[0].destroy).toHaveBeenCalledTimes(1);
    expect(mockDatabases).toHaveLength(5);
    expect(fifth).toBe(mockDatabases[4].db);
  });

  test('one whose init() fails ends, and gives its place back', async () => {
    mockInits.failing = 4;
    const failed = await Promise.allSettled([0, 1, 2, 3].map(() => newAutkDb()));
    expect(failed.map((outcome) => outcome.status)).toEqual(['rejected', 'rejected', 'rejected', 'rejected']);
    expect(mockDatabases.map(({ destroy }) => destroy.mock.calls.length)).toEqual([1, 1, 1, 1]);

    // Their four places are free: four more are made at once, and a fifth waits.
    const four = await Promise.all([0, 1, 2, 3].map(() => newAutkDb()));
    let fifth: unknown = null;
    const asked = newAutkDb().then((db) => { fifth = db; });
    await settle();
    expect(mockDatabases).toHaveLength(8);
    expect(fifth).toBeNull();

    closeAutkDb(four[0]);
    await asked;
    expect(fifth).toBe(mockDatabases[8].db);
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
