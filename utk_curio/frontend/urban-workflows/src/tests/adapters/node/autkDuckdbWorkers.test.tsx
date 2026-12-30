/**
 * An Autark map ends the DuckDB worker of its draw as the draw ends, and the
 * page keeps at most four in use at once, five once one has been held for
 * five minutes (adapters/node/autkDbClose).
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
 * worker. Its maps draw a row in a system only autk-db knows
 * (`ONE_ROW_FOR_A_DATABASE`): a map of one in degrees makes no database
 * (autkDrawnWithoutDatabase.test.tsx).
 */

jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock('../../../JavaScriptInterpreter', () => ({ JavaScriptInterpreter: class { } }));
// autk-grammar's steps of a run, which a compute step runs on a database of
// its own (adapters/node/autkComputeDatabase): none unless a test sets them.
const mockComputeSteps: { make: null | (() => any) } = { make: null };
jest.mock(
  '@urban-toolkit/autk-grammar',
  () => ({
    ...require('../../_support/autkNodeMocks').autkGrammarModule,
    createComputeSteps: () => mockComputeSteps.make?.(),
  }),
  { virtual: true },
);
jest.mock('@urban-toolkit/autk-compute', () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });
// What the next databases' `init()` does: waits for *until*, when a test sets
// it, fails for the next *failing* of them, as one whose worker cannot start
// does, starts the next *onAsyncDuckDb* of them on DuckDB-Wasm's own
// database, whose worker never answers (`mockStartOnAsyncDuckDb`), starts the
// next *connectedOnAsyncDuckDb* of them so too, connected first
// (`mockConnectedStartOnAsyncDuckDb`), and has the next *runOnAsyncDuckDb* of
// them, once started, run on DuckDB-Wasm's own database (`runsOn`).
const mockInits: {
  until: Promise<void> | null;
  failing: number;
  onAsyncDuckDb: number;
  connectedOnAsyncDuckDb: number;
  runOnAsyncDuckDb: number;
} = {
  until: null, failing: 0, onAsyncDuckDb: 0, connectedOnAsyncDuckDb: 0, runOnAsyncDuckDb: 0,
};
/**
 * A stand-in for the DuckDB-Wasm database autk-db 5's AutkDb runs on (its
 * `db`), which it holds once its `init()` has ended and lets go of as its
 * `destroy()` starts, and the worker it runs in, as AsyncDuckDB keeps it
 * (`_worker`). Once that worker fires `error`, it drops each request it was
 * asked with no answer, as DuckDB-Wasm's own onError, which listens first,
 * does where the page could not change it (autkDbClose
 * `failOwedRequestsOnError`); one asked once the worker was ended is answered
 * at once, with nothing. The page's database class is not this one, so the
 * tests on this stand-in take the way the page takes only where DuckDB-Wasm
 * could not be changed; those on DuckDB-Wasm's own database (`runsOn`,
 * `mockAsyncDuckDb`) take the page's own.
 */
type MockDuckDb = { _worker: EventTarget | null; terminate: jest.Mock; requests: Set<() => void> };
function mockDuckDb(): MockDuckDb {
  const worker = new EventTarget();
  const duckDb: MockDuckDb = {
    _worker: worker,
    terminate: jest.fn(async () => { duckDb._worker = null; }),
    requests: new Set(),
  };
  worker.addEventListener('error', () => duckDb.requests.clear());
  return duckDb;
}
// What each request a database's worker is asked waits for, when a test sets it.
const mockRequests: { until: Promise<void> | null } = { until: null };
/** A request to *duckDb*'s worker, answered once the test lets it (`mockRequests`), and never once that worker failed. */
function mockRequest(duckDb: MockDuckDb | undefined, until: Promise<void>): Promise<void> {
  if (!duckDb?._worker) return Promise.resolve();
  return new Promise<void>((resolve) => {
    const answer = () => resolve();
    duckDb.requests.add(answer);
    void until.then(() => {
      if (duckDb.requests.delete(answer)) answer();
    });
  });
}
// DuckDB-Wasm's browser build reads the page's `Worker` as it loads, and
// jsdom has none: a stand-in, which nothing here starts, as each DuckDB-Wasm
// database here runs on a fake worker (`mockWorker`).
(globalThis as { Worker?: unknown }).Worker ??= class { };
/**
 * A stand-in for the worker DuckDB-Wasm's own database runs in, which it
 * posts each request to and listens to: it answers none. What a listener of
 * it throws as it hears an event is kept (`thrown`), which jsdom's
 * EventTarget would swallow. It lists the listeners of each event it has
 * now, each as it calls it, in the order they were added (`listening`).
 */
type MockWorker = EventTarget & {
  postMessage: jest.Mock;
  terminate: jest.Mock;
  thrown: unknown[];
  listening: (type: string) => EventListener[];
};
function mockWorker(): MockWorker {
  // The listeners of each event, in the order they were added.
  const added: Array<{ type: string; heard: EventListener }> = [];
  const worker: MockWorker = Object.assign(new EventTarget(), {
    postMessage: jest.fn(),
    terminate: jest.fn(),
    thrown: [] as unknown[],
    listening: (type: string) => added.filter((entry) => entry.type === type).map((entry) => entry.heard),
  });
  // Each listener as the worker calls it, which keeps what it throws.
  const heard = new Map<EventListenerOrEventListenerObject, EventListener>();
  const listen = EventTarget.prototype.addEventListener.bind(worker);
  const unlisten = EventTarget.prototype.removeEventListener.bind(worker);
  worker.addEventListener = (type, listener, options) => {
    if (!listener) return;
    if (!heard.has(listener)) {
      heard.set(listener, (event) => {
        try {
          if (typeof listener === 'function') listener.call(worker, event);
          else listener.handleEvent(event);
        } catch (err) {
          worker.thrown.push(err);
        }
      });
    }
    const called = heard.get(listener)!;
    if (!added.some((entry) => entry.type === type && entry.heard === called)) added.push({ type, heard: called });
    listen(type, called, options);
  };
  worker.removeEventListener = (type, listener, options) => {
    const called = listener ? heard.get(listener) : undefined;
    const at = added.findIndex((entry) => entry.type === type && entry.heard === called);
    if (at >= 0) added.splice(at, 1);
    unlisten(type, called ?? listener, options);
  };
  return worker;
}
/**
 * Fire *event* at *worker* as a browser fires an event of a worker's: each
 * listener in the order it was added, and every promise callback that is due
 * run once each listener returns, as the browser's microtask checkpoint after
 * each listener runs them. jsdom's `dispatchEvent`, which a script's dispatch
 * is, runs them only once every listener has run. A listener removed by one
 * before it is not called.
 */
async function fireAsTheBrowserDoes(worker: MockWorker, event: Event): Promise<void> {
  for (const listener of worker.listening(event.type)) {
    if (!worker.listening(event.type).includes(listener)) continue;
    listener(event);
    await settle();
  }
}
/** DuckDB-Wasm's own database (`AsyncDuckDB`), as autk-db 5 makes one, on *worker*. */
function mockAsyncDuckDb(worker: MockWorker): any {
  const { AsyncDuckDB, VoidLogger } = require('@duckdb/duckdb-wasm');
  return new AsyncDuckDB(new VoidLogger(), worker);
}
// A data step's database (loadSpecLayers) and a map node's own (autkDbClose
// runDatabase), which ends its DuckDB worker with its `destroy()`, as autk-db
// 5's AutkDb does, with the DuckDB-Wasm database it runs on once its `init()`
// has ended (`mockDuckDb`), or the one of DuckDB-Wasm's own it runs on
// instead, with that one's worker (`runsOn`), and the one of DuckDB-Wasm's
// own its start ran on, with that one's worker, if it started on one
// (`mockStartOnAsyncDuckDb`, `mockConnectedStartOnAsyncDuckDb`).
type MockDatabase = {
  db: any;
  destroy: jest.Mock;
  layersRead: () => number;
  duckDb: MockDuckDb | null;
  runsOn: { duckDb: any; worker: MockWorker } | null;
  started: { duckDb: any; worker: MockWorker } | null;
};
const mockDatabases: MockDatabase[] = [];
/**
 * A start on DuckDB-Wasm's own database (`mockAsyncDuckDb`), as autk-db 5's
 * `init()` makes one in a worker of its own and holds it only once it has
 * started: the start asks the worker for something, as autk-db's asks it to
 * load DuckDB's spatial extension, and waits for the answer, which the
 * stand-in worker never gives. A start that fails ends its DuckDB-Wasm
 * database and fails with what failed it, as autk-db's does.
 */
async function mockStartOnAsyncDuckDb(entry: MockDatabase): Promise<void> {
  const worker = mockWorker();
  const duckDb = mockAsyncDuckDb(worker);
  entry.started = { duckDb, worker };
  try {
    await duckDb.getVersion();
  } catch (err) {
    await duckDb.terminate();
    throw err;
  }
}
/**
 * A start on DuckDB-Wasm's own database (`mockAsyncDuckDb`) once it has
 * connected, as autk-db 5's `init()` asks for a connection first, then asks
 * the worker to load DuckDB's spatial extension and waits for the answer,
 * which the stand-in worker never gives. A start that fails closes its
 * connection and waits for that, then ends its DuckDB-Wasm database and fails
 * with what failed it, as autk-db 5.0.0 from npm does (its `closeResources`).
 * The autk-db Curio installs sends the close and ends the database at once.
 */
async function mockConnectedStartOnAsyncDuckDb(entry: MockDatabase): Promise<void> {
  const worker = mockWorker();
  const duckDb = mockAsyncDuckDb(worker);
  entry.started = { duckDb, worker };
  // DuckDB-Wasm's own connection, on the one its worker would have answered.
  const { AsyncDuckDBConnection } = require('@duckdb/duckdb-wasm');
  const connection = new AsyncDuckDBConnection(duckDb, 0);
  try {
    await connection.query('INSTALL spatial; LOAD spatial;');
  } catch (err) {
    try {
      await connection.close();
    } catch {
      // As autk-db's: a connection that cannot close fails nothing more.
    }
    try {
      await duckDb.terminate();
    } catch {
      // As autk-db's: a database that cannot end fails nothing more.
    }
    throw err;
  }
}
jest.mock(
  '@urban-toolkit/autk-db',
  () => ({
    DEFAULT_WORKSPACE_CRS: 'EPSG:3395',
    DEFAULT_WORKSPACE_NAME: 'autk',
    AutkDb: class {
      private tables: Array<{ name: string; type: string; features: any[] }> = [];
      private read = 0;
      // Its `init()` under way, which its `destroy()` waits for, as autk-db 5's does.
      private starting: Promise<void> | null = null;
      db: any = undefined;
      // One that runs on DuckDB-Wasm's own database closes its connection,
      // and waits for that, then ends that database, as autk-db 5.0.0 from
      // npm does (its `closeResources`): a worker that answers nothing holds
      // it there. That is the destroy() that does not settle, which
      // `AUTK_DB_END_LIMIT_MS` stands in for; the autk-db Curio installs ends
      // the database at once.
      destroy = jest.fn(async () => {
        const duckDb = this.db;
        this.db = undefined;
        await this.starting?.catch(() => undefined);
        const runsOn = mockDatabases.find((database) => database.db === this)?.runsOn;
        if (!runsOn || runsOn.duckDb !== duckDb) return;
        try {
          await duckDb.disconnect(0);
        } catch {
          // As autk-db's: a connection that cannot close fails nothing more.
        }
        try {
          await duckDb.terminate();
        } catch {
          // As autk-db's: a database that cannot end fails nothing more.
        }
      });
      constructor() {
        mockDatabases.push({
          db: this, destroy: this.destroy, layersRead: () => this.read, duckDb: null, runsOn: null, started: null,
        });
      }
      init() {
        this.starting = this.start();
        return this.starting;
      }
      private async start() {
        if (mockInits.until) await mockInits.until;
        if (mockInits.failing > 0) {
          mockInits.failing -= 1;
          throw new Error('the DuckDB worker could not start');
        }
        const entry = mockDatabases.find((database) => database.db === this)!;
        if (mockInits.onAsyncDuckDb > 0) {
          mockInits.onAsyncDuckDb -= 1;
          await mockStartOnAsyncDuckDb(entry);
        }
        if (mockInits.connectedOnAsyncDuckDb > 0) {
          mockInits.connectedOnAsyncDuckDb -= 1;
          await mockConnectedStartOnAsyncDuckDb(entry);
        }
        if (mockInits.runOnAsyncDuckDb > 0) {
          mockInits.runOnAsyncDuckDb -= 1;
          const worker = mockWorker();
          this.db = mockAsyncDuckDb(worker);
          entry.runsOn = { duckDb: this.db, worker };
          return;
        }
        this.db = mockDuckDb();
        entry.duckDb = this.db;
      }
      // The default workspace, which autk-grammar's data adapter enters.
      getCurrentWorkspace() { return 'autk'; }
      async setWorkspace() { }
      async loadGeojson(source: any) {
        if (mockRequests.until) await mockRequest(this.db, mockRequests.until);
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
// The page's WebGPU device, which autk-map's maps share: each asks for it
// with `Renderer.initWebGPU`, and every ask waits for *until*, when a test
// sets it.
const mockDevice: { asked: number; until: Promise<void> | null } = { asked: 0, until: null };
jest.mock(
  '@urban-toolkit/autk-map',
  () => ({
    MapStyle: class { },
    Renderer: class {
      async initWebGPU() {
        mockDevice.asked += 1;
        if (mockDevice.until) await mockDevice.until;
        return true;
      }
    },
  }),
  { virtual: true },
);

import { act, waitFor } from '@testing-library/react';
import {
  AutkGrammar,
  drawAsks,
  drawnExports,
  failedDraws,
  grammarLoads,
  grammarRuns,
  heldDraws,
  inputsByPath,
  mapDevices,
  nodeInput,
  ONE_ROW_FOR_A_DATABASE,
  resetAutkNodeMocks,
  showToast,
} from '../../_support/autkNodeMocks';
import { lastSelection, mountAutkNode, stubWebGpu, unstubWebGpu, type MountedAutkNode } from '../../_support/autkNode';
import * as pageDatabases from '../../../adapters/node/autkDbClose';
import {
  AUTK_DB_END_LIMIT_MS, __autkDbAsksWaiting, closeAutkDb, isRunCancelled, newAutkDb,
} from '../../../adapters/node/autkDbClose';
import { computeOnADatabase } from '../../../adapters/node/autkComputeDatabase';
import { loadSpecLayers } from '../../../adapters/node/autkLayerMaterialize';
import { viewElementId } from '../../../adapters/node/autkViews';
import { autkViewProblem } from '../../../contracts/autkGrammar';

const MAP = { layerRefs: [{ dataRef: 'input_0', getFnv: 'pop' }] };
const ended = () => grammarRuns.map((run) => run.dbDestroy.mock.calls.length);
/** Let every promise settle that can. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
/** Let every promise callback that is due run, under fake timers too. */
const flushed = async () => {
  for (let i = 0; i < 20; i += 1) await Promise.resolve();
};
/** Let every promise settle that can, again and again, until *done* holds, 50 rounds at most. */
const settledUntil = async (done: () => boolean) => {
  for (let round = 0; round < 50 && !done(); round += 1) await act(async () => { await settle(); });
};
/** Under fake timers: let promise callbacks, and the timers due now, run until *done* holds, 20 rounds at most. */
const fakeSettledUntil = async (done: () => boolean) => {
  for (let round = 0; round < 20 && !done(); round += 1) await jest.advanceTimersByTimeAsync(0);
};
/** One feature, for a data step's table. */
const ONE_POINT = [{ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: { pop: 1 } }];

beforeEach(() => {
  resetAutkNodeMocks();
  nodeInput.current = ONE_ROW_FOR_A_DATABASE;
  grammarLoads.on = true;
  mockDatabases.length = 0;
  mockInits.until = null;
  mockInits.failing = 0;
  mockInits.onAsyncDuckDb = 0;
  mockInits.connectedOnAsyncDuckDb = 0;
  mockInits.runOnAsyncDuckDb = 0;
  mockRequests.until = null;
  mockComputeSteps.make = null;
  mockDevice.asked = 0;
  mockDevice.until = null;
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
  /**
   * Once *node*'s draw has asked the page for its database: it shows it
   * runs, and its ask waits in the page's line, the only ask there.
   */
  const asked = async (node: MountedAutkNode) => {
    await waitFor(() => expect(node.lastOutput()?.code).toBe('exec'));
    await waitFor(() => expect(__autkDbAsksWaiting()).toBe(1));
    await act(async () => { await settle(); });
  };

  test('waits, running, while four are alive, and draws once one of them ends', async () => {
    const four = await takeEveryPlace();
    const node = mountAutkNode('map-1');

    const { ended: drawn } = await node.start({ map: MAP });
    await asked(node);
    expect(mockDatabases).toHaveLength(4);
    expect(grammarRuns).toHaveLength(0);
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
    await asked(node);
    expect(mockDatabases).toHaveLength(4);

    node.unmount();
    // Its ask left the line as it left the page.
    expect(__autkDbAsksWaiting()).toBe(0);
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
    await asked(node);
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

  // A run lets its node's last drawing go as it starts, as every run does:
  // while the new draw waits for its place, the map drawn last is gone, its
  // grammar let go, and the new draw draws once it has its place.
  test('of a map drawn before lets that drawing go as it starts, and draws once it has its place', async () => {
    const node = mountAutkNode('map-1');
    await node.run({ map: MAP });
    const drawnFirst = document.getElementById(viewElementId('map-1', 'map', 0));
    expect(drawnFirst).not.toBeNull();
    const four = await takeEveryPlace();

    const { ended: drawn } = await node.start({ map: MAP });
    try {
      await asked(node);
      expect(mockDatabases).toHaveLength(5);
      expect(grammarRuns).toHaveLength(1);
      expect(drawnFirst!.isConnected).toBe(false);
      expect(grammarRuns[0].destroy).toHaveBeenCalledTimes(1);
    } finally {
      closeAutkDb(four[0]);
      await act(async () => { await drawn; });
    }
    expect(grammarRuns).toHaveLength(2);
    expect(grammarRuns[0].destroy).toHaveBeenCalledTimes(1);
    // Let go before the new draw's grammar was made.
    expect(grammarRuns[0].destroy.mock.invocationCallOrder[0]).toBeLessThan(AutkGrammar.mock.invocationCallOrder[1]);
    expect(drawnFirst!.isConnected).toBe(false);
    expect(document.getElementById(viewElementId('map-1', 'map', 0))).not.toBeNull();
    expect(node.lastOutput()?.code).toBe('success');
    expect(ended()).toEqual([1, 1]);
  });

  // In the notebook view the node's cell is a map's height for each row of
  // panes its views are arranged in (utils/notebookLayout
  // `notebookOutputBox`, from the behavior's `viewRows`). A run gives the
  // cell its new rows as it starts, so the cell can take its new height
  // while the run waits, before the run's plots are fitted to their panes.
  test('of a map drawn before gives its notebook cell the rows of its new document as it starts, while it waits', async () => {
    const node = mountAutkNode('map-1');
    await node.run({ map: MAP });
    expect(node.viewRows()).toBe(1);
    const drawnFirst = document.getElementById(viewElementId('map-1', 'map', 0));
    expect(drawnFirst).not.toBeNull();
    const four = await takeEveryPlace();

    // Two maps, stacked: two rows of panes.
    const { ended: drawn } = await node.start({ map: [MAP, MAP] });
    try {
      await asked(node);
      expect(grammarRuns).toHaveLength(1);
      // The map it drew last went as the run started.
      expect(drawnFirst!.isConnected).toBe(false);
      expect(node.viewRows()).toBe(2);
    } finally {
      closeAutkDb(four[0]);
      await act(async () => { await drawn; });
    }
    expect(grammarRuns).toHaveLength(2);
    expect(node.lastOutput()?.code).toBe('success');
    expect(node.viewRows()).toBe(2);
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

  // A start whose DuckDB-Wasm worker hangs never ends, and the stand-in's
  // destroy() waits for the start under way, as autk-db 5.0.0 from npm does
  // (the autk-db Curio installs ends that start at once): the database of a
  // map run again meanwhile ends at once all the same, and its place comes
  // back at the end's limit, for the run asked for last.
  test('of a map run again while its database starts and hangs gives its place back within the end limit, draws nothing, and the next run draws', async () => {
    // Three places taken: the run asked for last waits for the place of the
    // database that starts.
    await Promise.all([0, 1, 2].map(() => newAutkDb()));
    mockInits.onAsyncDuckDb = 1;
    const node = mountAutkNode('map-1');
    const first = await node.start({ map: MAP });
    // The map's database starts: its worker was asked, and never answers.
    await waitFor(() => expect(mockDatabases[3]?.started?.worker.postMessage).toHaveBeenCalledTimes(1));

    jest.useFakeTimers({ doNotFake: ['queueMicrotask', 'nextTick'] });
    try {
      await node.start({ map: { layerRefs: [{ dataRef: 'input_0', getFnv: 'pop', isPick: true }] } });
      await fakeSettledUntil(() => __autkDbAsksWaiting() === 1);
      // The run it replaced has ended its database, and the run asked for
      // last waits for a place.
      expect(__autkDbAsksWaiting()).toBe(1);
      expect(mockDatabases[3].destroy).toHaveBeenCalledTimes(1);

      await jest.advanceTimersByTimeAsync(AUTK_DB_END_LIMIT_MS - 1);
      expect(mockDatabases).toHaveLength(4);
      expect(__autkDbAsksWaiting()).toBe(1);

      await jest.advanceTimersByTimeAsync(1);
      await fakeSettledUntil(() => mockDatabases.length === 5);
      expect(mockDatabases).toHaveLength(5);
    } finally {
      jest.useRealTimers();
    }
    await act(async () => { await first.ended; });

    // The one drawing is the run asked for last's.
    expect(grammarRuns).toHaveLength(1);
    expect(grammarRuns[0].spec.map.layerRefs[0].isPick).toBe(true);
    expect(node.lastOutput()?.code).toBe('success');
    expect(showToast).not.toHaveBeenCalled();
    expect(ended()).toEqual([1]);
  });
});

// A run its node runs again, or that leaves the page with its node, ends its
// database at once, whatever it waits for: the database's place comes back
// for the next ask. The run itself ends only once what it was doing has
// settled, and its node runs the next run after that, one run at a time.
// Nothing went wrong, so it says nothing.
describe('a run its node no longer wants once it has its database', () => {
  /** The document the node is run with again: a pick on its one layer. */
  const PICK = { layerRefs: [{ dataRef: 'input_0', getFnv: 'pop', isPick: true }] };

  test("of a map run again gives its database's place back at once, and the run asked for last draws once that run has ended", async () => {
    let release = () => {};
    heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
    // Three places taken: the map's database takes the fourth.
    const three = await Promise.all([0, 1, 2].map(() => newAutkDb()));
    const node = mountAutkNode('map-1');
    const first = await node.start({ map: MAP });
    let fifth: unknown = null;
    try {
      // The map's database has started, and its drawing holds it.
      await waitFor(() => expect(grammarRuns).toHaveLength(1));
      void newAutkDb().then((db) => { fifth = db; });
      await act(async () => { await settle(); });
      expect(fifth).toBeNull();

      await node.start({ map: PICK });
      await settledUntil(() => fifth !== null);

      // Its database has ended, and the ask that waited has its place, while
      // its drawing has not ended: the run asked for last has not started.
      expect(mockDatabases[3].destroy).toHaveBeenCalledTimes(1);
      expect(fifth).toBe(mockDatabases[4]?.db);
      expect(AutkGrammar).toHaveBeenCalledTimes(1);
    } finally {
      three.forEach((db) => closeAutkDb(db));
      release();
      await act(async () => { await first.ended; });
    }
    expect(grammarRuns).toHaveLength(2);
    expect(grammarRuns[1].spec.map.layerRefs[0].isPick).toBe(true);
    expect(node.lastOutput()?.code).toBe('success');
    expect(showToast).not.toHaveBeenCalled();
    // The maps the drawing it replaced made went with its grammar.
    expect(grammarRuns[0].destroy).toHaveBeenCalledTimes(1);
  });

  // A deleted node leaves the page, and so does every node of a dataflow
  // switched or closed.
  test("of a map that leaves the page gives its database's place back at once, and says nothing", async () => {
    let release = () => {};
    heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
    const three = await Promise.all([0, 1, 2].map(() => newAutkDb()));
    const node = mountAutkNode('map-1');
    const { ended: drawn } = await node.start({ map: MAP });
    let fifth: unknown = null;
    try {
      await waitFor(() => expect(grammarRuns).toHaveLength(1));
      void newAutkDb().then((db) => { fifth = db; });
      await act(async () => { await settle(); });
      expect(fifth).toBeNull();

      node.unmount();
      await settledUntil(() => fifth !== null);

      expect(mockDatabases[3].destroy).toHaveBeenCalledTimes(1);
      expect(fifth).toBe(mockDatabases[4]?.db);
    } finally {
      three.forEach((db) => closeAutkDb(db));
      release();
      await act(async () => { await drawn; });
    }
    expect(grammarRuns[0].destroy).toHaveBeenCalledTimes(1);
    expect(node.lastOutput()?.code).toBe('exec');
    expect(showToast).not.toHaveBeenCalled();
  });

  test('of a data step gives its place back at once, and the step fails as a run given up, not for the layers it could not read', async () => {
    let release = () => {};
    mockRequests.until = new Promise<void>((resolve) => { release = resolve; });
    const three = await Promise.all([0, 1, 2].map(() => newAutkDb()));
    const cancel = new AbortController();
    let loaded: unknown = null;
    let failure: unknown = null;
    let fifth: unknown = null;
    let step: Promise<void> = Promise.resolve();
    try {
      step = loadSpecLayers(
        { data: [{ type: 'geojson', outputTableName: 'parks', geojsonObject: { type: 'FeatureCollection', features: ONE_POINT } }] },
        [],
        { signal: cancel.signal },
      ).then((layers) => { loaded = layers; }, (err) => { failure = err; });
      // The step's load of its source waits for the worker's answer.
      await waitFor(() => expect(mockDatabases[3]?.duckDb?.requests.size).toBe(1));
      void newAutkDb().then((db) => { fifth = db; });
      await settle();
      expect(fifth).toBeNull();

      cancel.abort();
      await settledUntil(() => fifth !== null);

      expect(mockDatabases[3].destroy).toHaveBeenCalledTimes(1);
      expect(fifth).toBe(mockDatabases[4]?.db);
    } finally {
      three.forEach((db) => closeAutkDb(db));
      release();
      await step;
    }
    expect(loaded).toBeNull();
    expect(isRunCancelled(failure)).toBe(true);
  });

  test('of a compute step gives its place back at once, and the step fails as a run given up, recording no failure', async () => {
    // autk-grammar's steps of a run, which load each table the step holds
    // into its database, as the grammar's data adapter does.
    mockComputeSteps.make = () => ({
      resolveWorkspaces: async (db: any) => db,
      resolveSource: async (db: any, source: any) => {
        await db.loadGeojson(source);
        return db;
      },
      resolveCompute: async (db: any) => db,
      computed: () => undefined,
    });
    let release = () => {};
    mockRequests.until = new Promise<void>((resolve) => { release = resolve; });
    const three = await Promise.all([0, 1, 2].map(() => newAutkDb()));
    const parks = { name: 'parks', type: 'parks', geojson: { type: 'FeatureCollection', features: ONE_POINT } };
    const pass = { dataRef: 'parks', outputTableName: 'twice', wgslFunction: 'fn compute() {}', writeBack: true };
    const cancel = new AbortController();
    const failures: string[] = [];
    let handed: unknown = null;
    let failure: unknown = null;
    let fifth: unknown = null;
    let step: Promise<void> = Promise.resolve();
    try {
      step = computeOnADatabase([parks], [pass], [], { compute: [pass] }, failures, cancel.signal)
        .then((layers) => { handed = layers; }, (err) => { failure = err; });
      // The step's load of the table it holds waits for the worker's answer.
      await waitFor(() => expect(mockDatabases[3]?.duckDb?.requests.size).toBe(1));
      void newAutkDb().then((db) => { fifth = db; });
      await settle();
      expect(fifth).toBeNull();

      cancel.abort();
      await settledUntil(() => fifth !== null);

      expect(mockDatabases[3].destroy).toHaveBeenCalledTimes(1);
      expect(fifth).toBe(mockDatabases[4]?.db);
    } finally {
      three.forEach((db) => closeAutkDb(db));
      release();
      await step;
    }
    expect(handed).toBeNull();
    expect(isRunCancelled(failure)).toBe(true);
    expect(failures).toEqual([]);
  });

  // The stand-in's destroy() closes the database's connection first, and
  // waits for that, as autk-db 5.0.0 from npm does: a worker that answers
  // nothing holds the end there, and the run's drawing waits on what it
  // asked, which that worker never answers either.
  test("of a map whose drawing waits on its database gives its place back within the end limit, says nothing, and the run asked for last draws", async () => {
    const three = await Promise.all([0, 1, 2].map(() => newAutkDb()));
    mockInits.runOnAsyncDuckDb = 1;
    let releaseAsk = () => {};
    const askReleased = new Promise<void>((resolve) => { releaseAsk = resolve; });
    // The drawing asks its database something its worker never answers.
    drawAsks.of = (database) => Promise.race([database.db.getVersion(), askReleased]);
    const node = mountAutkNode('map-1');
    const first = await node.start({ map: MAP });
    let fifth: unknown = null;
    try {
      await waitFor(() => expect(mockDatabases[3]?.runsOn?.worker.postMessage).toHaveBeenCalledTimes(1));
      const { worker } = mockDatabases[3].runsOn!;
      jest.useFakeTimers({ doNotFake: ['queueMicrotask', 'nextTick'] });
      void newAutkDb().then((db) => { fifth = db; });
      await node.start({ map: PICK });
      await fakeSettledUntil(() => mockDatabases[3].destroy.mock.calls.length > 0);
      // Its database's end has started at once, and waits for its worker.
      expect(mockDatabases[3].destroy).toHaveBeenCalledTimes(1);

      await jest.advanceTimersByTimeAsync(AUTK_DB_END_LIMIT_MS - 1);
      expect(fifth).toBeNull();
      expect(worker.terminate).not.toHaveBeenCalled();

      await jest.advanceTimersByTimeAsync(1);
      await fakeSettledUntil(() => fifth !== null);
      expect(fifth).toBe(mockDatabases[4]?.db);
      expect(worker.terminate).toHaveBeenCalledTimes(1);
      // The end failed what the worker owed the drawing, so the drawing has
      // ended, before its ask is let go below: the run asked for last has
      // started, and waits in line for a place.
      await fakeSettledUntil(() => __autkDbAsksWaiting() === 1);
      expect(__autkDbAsksWaiting()).toBe(1);
    } finally {
      jest.useRealTimers();
      three.forEach((db) => closeAutkDb(db));
      releaseAsk();
      await act(async () => { await first.ended; });
    }
    expect(grammarRuns).toHaveLength(2);
    expect(grammarRuns[1].spec.map.layerRefs[0].isPick).toBe(true);
    expect(node.lastOutput()?.code).toBe('success');
    expect(node.outputs().map((output) => output?.code)).not.toContain('error');
    expect(showToast).not.toHaveBeenCalled();
  });

  test('of a map run again leaves no map, outcome or word of its own, and the run asked for last starts once it has ended', async () => {
    let release = () => {};
    heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
    const node = mountAutkNode('map-1');
    const first = await node.start({ map: MAP });
    let drawnFirst: HTMLElement | null = null;
    try {
      await waitFor(() => expect(grammarRuns).toHaveLength(1));
      drawnFirst = document.getElementById(viewElementId('map-1', 'map', 0));
      expect(drawnFirst).not.toBeNull();

      await node.start({ map: PICK });
      await settledUntil(() => mockDatabases[0].destroy.mock.calls.length > 0);

      // Its database has ended, and its drawing still holds the node: the run
      // asked for last waits for it.
      expect(mockDatabases[0].destroy).toHaveBeenCalledTimes(1);
      expect(AutkGrammar).toHaveBeenCalledTimes(1);
    } finally {
      release();
      await act(async () => { await first.ended; });
    }
    expect(AutkGrammar).toHaveBeenCalledTimes(2);
    // Its maps went with its grammar before the run asked for last made its own.
    expect(grammarRuns[0].destroy.mock.invocationCallOrder[0]).toBeLessThan(AutkGrammar.mock.invocationCallOrder[1]);
    expect(grammarRuns[1].destroy).not.toHaveBeenCalled();
    expect(drawnFirst!.isConnected).toBe(false);
    expect(document.getElementById(viewElementId('map-1', 'map', 0))).not.toBeNull();
    // One outcome, the run asked for last's.
    const codes = node.outputs().map((output) => output?.code);
    expect(codes.filter((code) => code === 'success')).toHaveLength(1);
    expect(codes).not.toContain('error');
    expect(node.lastOutput()?.code).toBe('success');
    expect(showToast).not.toHaveBeenCalled();
  });
});

// A document queued behind a drawing under way ends that drawing only when it
// will draw in its place: it passes the checks a run makes before it lets the
// node's last maps go, and it is still the one waiting once they have. One
// they refuse ends nothing: it waits its turn, and its refusal shows once the
// drawing under way has ended, beside that drawing's maps as before a run
// could end it, unless a document that passed the checks waited before it
// and ended that drawing.
describe('a document queued behind a drawing under way', () => {
  /** A document no JSON parser reads. */
  const NOT_JSON = '{"map": ';
  /** Two maps one id names, which autk-grammar refuses. */
  const TWINS = { map: [{ id: 'twin', layerRefs: [{ dataRef: 'input_0' }] }, { id: 'twin', layerRefs: [{ dataRef: 'input_0' }] }] };

  test('repro: one that is no JSON lets the drawing under way draw to its end, and its maps stay beside the refusal', async () => {
    let release = () => {};
    heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
    const node = mountAutkNode('map-1');
    const first = await node.start({ map: MAP });
    try {
      await waitFor(() => expect(grammarRuns).toHaveLength(1));
      await node.start(NOT_JSON);
      await act(async () => { await settle(); });
      // The drawing under way still has its database.
      expect(ended()).toEqual([0]);
    } finally {
      release();
      await act(async () => { await first.ended; });
    }
    expect(AutkGrammar).toHaveBeenCalledTimes(1);
    expect(ended()).toEqual([1]);
    // It drew to its end: its grammar, and with it its maps, stayed, and so did their pane.
    expect(grammarRuns[0].destroy).not.toHaveBeenCalled();
    expect(document.getElementById(viewElementId('map-1', 'map', 0))).not.toBeNull();
    const codes = node.outputs().map((output) => output?.code);
    expect(codes.filter((code) => code === 'success')).toHaveLength(1);
    expect(node.lastOutput()).toEqual({ code: 'error', content: 'Invalid JSON grammar spec.' });
    expect(showToast).not.toHaveBeenCalled();
  });

  // One the checks pass ends the drawing under way only if it is still the
  // one waiting once they have: here one they refuse took its place first.
  test('guard: one the checks pass, then one they refuse in the same tick, let the drawing under way draw to its end, and its maps stay beside the refusal', async () => {
    let release = () => {};
    heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
    const node = mountAutkNode('map-1');
    const first = await node.start({ map: MAP });
    try {
      await waitFor(() => expect(grammarRuns).toHaveLength(1));
      // Both reach the node in one tick, so the check of the first, which
      // awaits the page's answer on WebGPU, has not ended when the second
      // takes its place.
      await node.queueInOneTick({ map: MAP }, NOT_JSON);
      await act(async () => { await settle(); });
      // The drawing under way still has its database.
      expect(ended()).toEqual([0]);
    } finally {
      release();
      await act(async () => { await first.ended; });
    }
    // The one the checks pass never drew, and the drawing under way drew to
    // its end: its grammar, and with it its maps, stayed, and so did their pane.
    expect(AutkGrammar).toHaveBeenCalledTimes(1);
    expect(ended()).toEqual([1]);
    expect(grammarRuns[0].destroy).not.toHaveBeenCalled();
    expect(document.getElementById(viewElementId('map-1', 'map', 0))).not.toBeNull();
    const codes = node.outputs().map((output) => output?.code);
    expect(codes.filter((code) => code === 'success')).toHaveLength(1);
    expect(node.lastOutput()).toEqual({ code: 'error', content: 'Invalid JSON grammar spec.' });
    expect(showToast).not.toHaveBeenCalled();
  });

  test("repro: one whose views autk-grammar refuses lets the drawing under way draw to its end, and its maps stay beside the refusal", async () => {
    const problem = autkViewProblem(TWINS);
    expect(problem).not.toBeNull();
    let release = () => {};
    heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
    const node = mountAutkNode('map-1');
    const first = await node.start({ map: MAP });
    try {
      await waitFor(() => expect(grammarRuns).toHaveLength(1));
      await node.start(TWINS);
      await act(async () => { await settle(); });
      // The drawing under way still has its database.
      expect(ended()).toEqual([0]);
    } finally {
      release();
      await act(async () => { await first.ended; });
    }
    expect(AutkGrammar).toHaveBeenCalledTimes(1);
    expect(ended()).toEqual([1]);
    expect(grammarRuns[0].destroy).not.toHaveBeenCalled();
    expect(document.getElementById(viewElementId('map-1', 'map', 0))).not.toBeNull();
    const codes = node.outputs().map((output) => output?.code);
    expect(codes.filter((code) => code === 'success')).toHaveLength(1);
    expect(node.lastOutput()).toEqual({ code: 'error', content: problem });
    expect(showToast).toHaveBeenCalledTimes(1);
    expect(showToast).toHaveBeenCalledWith(problem, 'error');
  });

  // A drawing replaced once it drew its maps lets them go as it ends, as the
  // next run lets them go as it starts. Here the document that replaced it is
  // itself replaced, by one the checks refuse, before it ends: three documents
  // within one drawing, the one case where the node shows a refusal on no map
  // where the drawing under way's maps showed before a run could end it.
  test('repro: a drawing a document replaced once it drew its maps leaves none of them, though a document the checks refuse took that one\'s place', async () => {
    // The sandbox's answer to the drawing's keep of what it computed, held.
    const keeps: Array<() => void> = [];
    const interpretCode = jest.fn(
      (_unresolved: string, _code: string, _input: string, _types: unknown[], answer: (json: unknown) => void) => {
        keeps.push(() => answer({ stdout: [], stderr: '', output: { path: 'art-kept', dataType: 'outputs' } }));
      },
    );
    const outputCallback = jest.fn();
    const node = mountAutkNode('map-1', undefined, { data: { jsInterpreter: { interpretCode }, outputCallback } });
    const first = await node.start({
      compute: [{ dataRef: 'input_0', attributes: { v: 'pop' }, wgslFunction: 'return v * 2.0;', outputColumnName: 'twice' }],
      map: MAP,
    });
    let drawnFirst: HTMLElement | null = null;
    try {
      // It drew its maps, which the node holds, and waits for the sandbox to
      // keep what it computed.
      await waitFor(() => expect(interpretCode).toHaveBeenCalledTimes(1));
      drawnFirst = document.getElementById(viewElementId('map-1', 'map', 0));
      expect(drawnFirst).not.toBeNull();
      // A document the checks pass replaces it, once they have.
      await node.start({ map: MAP });
      await act(async () => { await settle(); });
      // One they refuse takes that document's place.
      await node.start(NOT_JSON);
      await act(async () => { await settle(); });
    } finally {
      keeps.splice(0).forEach((keep) => keep());
      await act(async () => { await first.ended; });
    }
    // Its maps went with its grammar as it ended, and their pane with them.
    expect(grammarRuns[0].destroy).toHaveBeenCalledTimes(1);
    expect(drawnFirst!.isConnected).toBe(false);
    // It handed nothing on and gave the node no outcome: the refusal shows.
    expect(AutkGrammar).toHaveBeenCalledTimes(1);
    expect(outputCallback).not.toHaveBeenCalled();
    expect(node.outputs().map((output) => output?.code)).not.toContain('success');
    expect(node.lastOutput()).toEqual({ code: 'error', content: 'Invalid JSON grammar spec.' });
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

  // A database's end that never settles, as one of autk-db 5.0.0 from npm
  // whose DuckDB-Wasm worker hangs: its destroy() waits for its connection to
  // close, which that worker never answers. The autk-db Curio installs does
  // not wait; the 10 s limit stands in for an end that still hangs.
  test('one whose end never settles gives its place back after 10 s, its worker ended', async () => {
    jest.useFakeTimers({ doNotFake: ['queueMicrotask', 'nextTick'] });
    let finish = () => {};
    try {
      const four = await Promise.all([0, 1, 2, 3].map(() => newAutkDb()));
      // The DuckDB-Wasm database autk-db keeps (`db`), which its destroy()
      // lets go of before it waits.
      const terminate = jest.fn(async () => undefined);
      four[0].db = { terminate };
      four[0].destroy.mockImplementation(() => {
        four[0].db = undefined;
        return new Promise<void>((resolve) => { finish = resolve; });
      });
      let fifth: unknown = null;
      void newAutkDb().then((db) => { fifth = db; });

      closeAutkDb(four[0]);
      await flushed();
      jest.advanceTimersByTime(9_999);
      await flushed();
      expect(mockDatabases).toHaveLength(4);
      expect(fifth).toBeNull();
      expect(terminate).not.toHaveBeenCalled();

      jest.advanceTimersByTime(1);
      await flushed();
      expect(mockDatabases).toHaveLength(5);
      expect(fifth).toBe(mockDatabases[4].db);
      expect(terminate).toHaveBeenCalledTimes(1);

      // Its end settling late gives no second place back: a sixth waits.
      finish();
      await flushed();
      let sixth: unknown = null;
      void newAutkDb().then((db) => { sixth = db; });
      await flushed();
      expect(sixth).toBeNull();
      expect(mockDatabases).toHaveLength(5);
    } finally {
      finish();
      jest.useRealTimers();
    }
  });

  // A database held for five minutes, longer than a run of the Lower
  // Manhattan park shade dataflow holds one, counts against the four no
  // more: one more can be made, and never more than five are alive at once.
  describe('held for five minutes', () => {
    const HELD_FOR_MS = 300_000;

    test('four let a fifth be made, and never a sixth until one of them ends', async () => {
      jest.useFakeTimers({ doNotFake: ['queueMicrotask', 'nextTick'] });
      try {
        const four = await Promise.all([0, 1, 2, 3].map(() => newAutkDb()));
        let fifth: unknown = null;
        void newAutkDb().then((db) => { fifth = db; });
        await flushed();
        await jest.advanceTimersByTimeAsync(HELD_FOR_MS - 1);
        await flushed();
        expect(fifth).toBeNull();
        expect(__autkDbAsksWaiting()).toBe(1);

        await jest.advanceTimersByTimeAsync(1);
        await fakeSettledUntil(() => fifth !== null);
        expect(fifth).toBe(mockDatabases[4]?.db);

        // Five alive: a sixth waits, even once every one of them has been held for five minutes.
        let sixth: unknown = null;
        void newAutkDb().then((db) => { sixth = db; });
        await jest.advanceTimersByTimeAsync(HELD_FOR_MS);
        await flushed();
        expect(sixth).toBeNull();
        expect(mockDatabases).toHaveLength(5);

        closeAutkDb(four[0]);
        await fakeSettledUntil(() => sixth !== null);
        expect(sixth).toBe(mockDatabases[5]?.db);
      } finally {
        jest.useRealTimers();
      }
    });

    test('one of them that ends gives its place back once', async () => {
      jest.useFakeTimers({ doNotFake: ['queueMicrotask', 'nextTick'] });
      try {
        const four = await Promise.all([0, 1, 2, 3].map(() => newAutkDb()));
        await jest.advanceTimersByTimeAsync(HELD_FOR_MS);
        let fifth: unknown = null;
        void newAutkDb().then((db) => { fifth = db; });
        await fakeSettledUntil(() => fifth !== null);
        expect(fifth).toBe(mockDatabases[4]?.db);
        let sixth: unknown = null;
        let seventh: unknown = null;
        void newAutkDb().then((db) => { sixth = db; });
        void newAutkDb().then((db) => { seventh = db; });
        await flushed();
        expect(__autkDbAsksWaiting()).toBe(2);

        // Its place goes to the next ask in line, and to no other.
        closeAutkDb(four[0]);
        await fakeSettledUntil(() => sixth !== null);
        expect(sixth).toBe(mockDatabases[5]?.db);
        await flushed();
        expect(seventh).toBeNull();
        expect(__autkDbAsksWaiting()).toBe(1);
      } finally {
        jest.useRealTimers();
      }
    });
  });
});

// DuckDB-Wasm drops what it was asked with no answer once its worker failed:
// the run that held the database waited in its running state for ever and
// kept its place, and four such failures left every later map, data step and
// compute step waiting until the page was loaded again.
describe('a database whose DuckDB-Wasm worker fails', () => {
  // What the worker's `error` event says: it names no DuckDB extension, so no
  // run tries a fresh database again (duckdbExtensionRetry).
  const WORKER_FAILED = 'Uncaught RuntimeError: memory access out of bounds';
  /** The worker of the *k*-th database the page made fires `error`, saying WORKER_FAILED. */
  const failWorker = (k: number) => act(() => {
    mockDatabases[k].duckDb!._worker!.dispatchEvent(new ErrorEvent('error', { message: WORKER_FAILED }));
  });
  /**
   * A map draw of each of *nodes*, one after the other, each on a database of
   * its own, the k-th node's made k-th, and each held once it made its maps
   * (`heldDraws`): the end of each in *drawn*.
   */
  const drawEach = async (nodes: MountedAutkNode[], drawn: Array<Promise<void>>) => {
    for (const [k, node] of nodes.entries()) {
      drawn.push((await node.start({ map: MAP })).ended);
      await waitFor(() => expect(grammarRuns).toHaveLength(k + 1));
    }
  };

  test("gives its place back at once, and the drawing that held it fails in the worker's words", async () => {
    let release = () => {};
    heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
    const nodes = [1, 2, 3, 4].map((k) => mountAutkNode(`map-${k}`));
    const drawn: Array<Promise<void>> = [];
    try {
      await drawEach(nodes, drawn);
      let fifth: unknown = null;
      void newAutkDb().then((db) => { fifth = db; });
      await act(async () => { await settle(); });
      expect(mockDatabases).toHaveLength(4);
      expect(fifth).toBeNull();

      failWorker(0);
      await act(async () => { await settle(); });

      expect(mockDatabases).toHaveLength(5);
      expect(fifth).toBe(mockDatabases[4].db);
      expect(mockDatabases[0].destroy).toHaveBeenCalledTimes(1);
      expect(mockDatabases[0].duckDb!.terminate).toHaveBeenCalledTimes(1);
      expect(nodes[0].lastOutput()).toEqual({ code: 'error', content: WORKER_FAILED });
      expect(nodes.slice(1).map((node) => node.lastOutput()?.code)).toEqual(['exec', 'exec', 'exec']);
    } finally {
      release();
      await act(async () => { await Promise.all(drawn); });
    }
    expect(nodes.slice(1).map((node) => node.lastOutput()?.code)).toEqual(['success', 'success', 'success']);
  });

  test('whose end settles later gives no place back a second time', async () => {
    let release = () => {};
    heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
    let finish = () => {};
    const nodes = [1, 2, 3, 4].map((k) => mountAutkNode(`map-${k}`));
    const drawn: Array<Promise<void>> = [];
    try {
      await drawEach(nodes, drawn);
      // The first database's end waits until the test lets it settle.
      const first = mockDatabases[0];
      first.destroy.mockImplementation(() => {
        first.db.db = undefined;
        return new Promise<void>((resolve) => { finish = resolve; });
      });
      let fifth: unknown = null;
      void newAutkDb().then((db) => { fifth = db; });
      await act(async () => { await settle(); });

      failWorker(0);
      await act(async () => { await settle(); });
      expect(mockDatabases).toHaveLength(5);
      expect(fifth).toBe(mockDatabases[4].db);

      // Its end settling late gives no second place back: a sixth waits.
      finish();
      await act(async () => { await settle(); });
      let sixth: unknown = null;
      void newAutkDb().then((db) => { sixth = db; });
      await act(async () => { await settle(); });
      expect(sixth).toBeNull();
      expect(mockDatabases).toHaveLength(5);
    } finally {
      finish();
      release();
      await act(async () => { await Promise.all(drawn); });
    }
  });

  test("of a data step fails the step in the worker's words", async () => {
    let release = () => {};
    mockRequests.until = new Promise<void>((resolve) => { release = resolve; });
    let failure: unknown = null;
    try {
      void loadSpecLayers({
        data: [{ type: 'geojson', outputTableName: 'parks', geojsonObject: { type: 'FeatureCollection', features: ONE_POINT } }],
      }).catch((err) => { failure = err; });
      // The step's load of its source waits for the worker's answer.
      await waitFor(() => expect(mockDatabases[0]?.duckDb?.requests.size).toBe(1));

      failWorker(0);
      await act(async () => { await settle(); });

      expect((failure as Error | null)?.message).toBe(WORKER_FAILED);
      expect(mockDatabases[0].destroy).toHaveBeenCalledTimes(1);
    } finally {
      release();
    }
  });

  test("of a compute step fails the step in the worker's words", async () => {
    // autk-grammar's steps of a run, which load each table the step holds
    // into its database, as the grammar's data adapter does.
    mockComputeSteps.make = () => ({
      resolveWorkspaces: async (db: any) => db,
      resolveSource: async (db: any, source: any) => {
        await db.loadGeojson(source);
        return db;
      },
      resolveCompute: async (db: any) => db,
      computed: () => undefined,
    });
    let release = () => {};
    mockRequests.until = new Promise<void>((resolve) => { release = resolve; });
    const parks = { name: 'parks', type: 'parks', geojson: { type: 'FeatureCollection', features: ONE_POINT } };
    const pass = { dataRef: 'parks', outputTableName: 'twice', wgslFunction: 'fn compute() {}', writeBack: true };
    const failures: string[] = [];
    let handed: unknown = null;
    try {
      void computeOnADatabase([parks], [pass], [], { compute: [pass] }, failures).then((layers) => { handed = layers; });
      // The step's load of the table it holds waits for the worker's answer.
      await waitFor(() => expect(mockDatabases[0]?.duckDb?.requests.size).toBe(1));

      failWorker(0);
      await act(async () => { await settle(); });

      expect(failures).toEqual([`compute: ${WORKER_FAILED}`]);
      expect(handed).toEqual([parks]);
      expect(mockDatabases[0].destroy).toHaveBeenCalledTimes(1);
    } finally {
      release();
    }
  });

  // autk-db holds its DuckDB-Wasm database only once its `init()` has ended,
  // so while a database starts the page has no worker of its own to listen
  // to: the start waits on a request DuckDB-Wasm's own database asked its
  // worker, which fails in the worker's words.
  test("while it starts gives its place back at once, and the drawing that held it fails in the worker's words", async () => {
    await Promise.all([0, 1, 2].map(() => newAutkDb()));
    mockInits.onAsyncDuckDb = 1;
    const node = mountAutkNode('map-1');
    await node.start({ map: MAP });
    // The map's database starts: its worker was asked, and has not answered.
    await waitFor(() => expect(mockDatabases[3]?.started?.worker.postMessage).toHaveBeenCalledTimes(1));
    let fifth: unknown = null;
    void newAutkDb().then((db) => { fifth = db; });
    await act(async () => { await settle(); });
    expect(mockDatabases).toHaveLength(4);
    expect(fifth).toBeNull();

    act(() => {
      mockDatabases[3].started!.worker.dispatchEvent(new ErrorEvent('error', { message: WORKER_FAILED }));
    });
    await act(async () => { await settle(); });

    expect(mockDatabases).toHaveLength(5);
    expect(fifth).toBe(mockDatabases[4].db);
    expect(mockDatabases[3].destroy).toHaveBeenCalledTimes(1);
    expect(node.lastOutput()).toEqual({ code: 'error', content: WORKER_FAILED });
    expect(grammarRuns).toHaveLength(0);
  });

  // A start that fails once it has connected, as at the spatial extension's
  // load, closes its connection, and waits for that, before it ends its
  // DuckDB-Wasm database, as autk-db 5.0.0 from npm does. A failed worker
  // answers nothing, so that close waited for ever, and the start held its
  // place.
  test("once connected, while it starts, gives its place back at once, and the drawing that held it fails in the worker's words", async () => {
    await Promise.all([0, 1, 2].map(() => newAutkDb()));
    mockInits.connectedOnAsyncDuckDb = 1;
    const node = mountAutkNode('map-1');
    await node.start({ map: MAP });
    // The map's database starts, connected: its worker was asked to load the
    // spatial extension, and has not answered.
    await waitFor(() => expect(mockDatabases[3]?.started?.worker.postMessage).toHaveBeenCalledTimes(1));
    let fifth: unknown = null;
    void newAutkDb().then((db) => { fifth = db; });
    await act(async () => { await settle(); });
    expect(mockDatabases).toHaveLength(4);
    expect(fifth).toBeNull();

    act(() => {
      mockDatabases[3].started!.worker.dispatchEvent(new ErrorEvent('error', { message: WORKER_FAILED }));
    });
    await act(async () => { await settle(); });

    expect(mockDatabases).toHaveLength(5);
    expect(fifth).toBe(mockDatabases[4].db);
    expect(mockDatabases[3].destroy).toHaveBeenCalledTimes(1);
    expect(mockDatabases[3].started!.worker.terminate).toHaveBeenCalledTimes(1);
    expect(node.lastOutput()).toEqual({ code: 'error', content: WORKER_FAILED });
    expect(grammarRuns).toHaveLength(0);
  });

  // Once a database has started, the page hears its worker itself (autkDbClose
  // `heedItsWorker`), after DuckDB-Wasm's own database, which fails what the
  // worker owed and ends that worker first. A worker may fail with nothing
  // owed, and a drawing that asks its database nothing more draws, as it
  // would have with the worker alive: the database's place comes back once,
  // at once, and the database ends once, as the drawing ends.
  test("once it started on DuckDB-Wasm's own database, with nothing owed, gives its place back once, at once, and the drawing that holds it draws", async () => {
    let release = () => {};
    heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
    await Promise.all([0, 1, 2].map(() => newAutkDb()));
    mockInits.runOnAsyncDuckDb = 1;
    const node = mountAutkNode('map-1');
    const { ended: drawn } = await node.start({ map: MAP });
    let sixth: unknown = null;
    try {
      // The map's database has started, on DuckDB-Wasm's own, and its drawing
      // holds it, owing nothing.
      await waitFor(() => expect(grammarRuns).toHaveLength(1));
      const { worker } = mockDatabases[3].runsOn!;
      let fifth: unknown = null;
      void newAutkDb().then((db) => { fifth = db; });
      void newAutkDb().then((db) => { sixth = db; });
      await act(async () => { await settle(); });
      expect(mockDatabases).toHaveLength(4);
      expect(__autkDbAsksWaiting()).toBe(2);

      act(() => {
        worker.dispatchEvent(new ErrorEvent('error', { message: WORKER_FAILED }));
      });
      await act(async () => { await settle(); });

      // One place came back: the fifth ask has it, and the sixth waits. The
      // worker was ended, and the drawing goes on.
      expect(mockDatabases).toHaveLength(5);
      expect(fifth).toBe(mockDatabases[4].db);
      expect(sixth).toBeNull();
      expect(__autkDbAsksWaiting()).toBe(1);
      expect(worker.terminate).toHaveBeenCalledTimes(1);
      expect(node.lastOutput()?.code).toBe('exec');
      expect(worker.thrown).toEqual([]);
    } finally {
      release();
      await act(async () => { await drawn; });
    }
    expect(node.lastOutput()?.code).toBe('success');
    // Its database ended once, as the drawing ended, and gave no place back a second time.
    expect(mockDatabases[3].destroy).toHaveBeenCalledTimes(1);
    expect(sixth).toBeNull();
    expect(__autkDbAsksWaiting()).toBe(1);
  });

  test("of a drawing that asks its database once its worker failed, with nothing owed, fails at that ask, in the event's words, whatever its code does with the failure", async () => {
    let release = () => {};
    heldDraws.until = new Promise<void>((resolve) => { release = resolve; });
    mockInits.runOnAsyncDuckDb = 1;
    // Once it goes on, the drawing asks its database, and lets that ask's failure go.
    drawAsks.of = (database) => database.db.getVersion().catch(() => undefined);
    const node = mountAutkNode('map-1');
    const { ended: drawn } = await node.start({ map: MAP });
    try {
      await waitFor(() => expect(grammarRuns).toHaveLength(1));
      act(() => {
        mockDatabases[0].runsOn!.worker.dispatchEvent(new ErrorEvent('error', { message: WORKER_FAILED }));
      });
      await act(async () => { await settle(); });
      // Nothing was owed: the drawing goes on.
      expect(node.lastOutput()?.code).toBe('exec');
    } finally {
      release();
      await act(async () => { await drawn; });
    }
    expect(node.lastOutput()).toEqual({ code: 'error', content: WORKER_FAILED });
    // The ask never reached the worker.
    expect(mockDatabases[0].runsOn!.worker.postMessage).not.toHaveBeenCalled();
  });

  // A browser runs every promise callback that is due once each listener of
  // an event returns, so the drawing's own code goes on between DuckDB-Wasm's
  // listener, which fails what the worker owed, and the page's own. Code that
  // catches that failure and asks again got nothing from the ended worker,
  // and failed with what that nothing made it throw.
  test("of a drawing whose code asks again once what it was owed failed fails in the event's words, fired as a browser fires it", async () => {
    mockInits.runOnAsyncDuckDb = 1;
    // The drawing asks its database, goes on once that ask failed, and reads what it asks next.
    drawAsks.of = async (database) => {
      const duckDb = database.db;
      try {
        await duckDb.getVersion();
      } catch {
        const version = await duckDb.getVersion();
        return version.toString();
      }
      return undefined;
    };
    const node = mountAutkNode('map-1');
    const { ended: drawn } = await node.start({ map: MAP });
    // The drawing asked its database, whose worker has not answered.
    await waitFor(() => expect(mockDatabases[0]?.runsOn?.worker.postMessage).toHaveBeenCalledTimes(1));
    const { worker } = mockDatabases[0].runsOn!;

    await act(async () => {
      await fireAsTheBrowserDoes(worker, new ErrorEvent('error', { message: WORKER_FAILED }));
    });
    await act(async () => { await drawn; });

    expect(node.lastOutput()).toEqual({ code: 'error', content: WORKER_FAILED });
    expect(worker.thrown).toEqual([]);
  });

  // The page's code reads what DuckDB-Wasm's own database (`AsyncDuckDB`)
  // does not publish: the worker it runs in, which the page listens to once a
  // database has started (autkDbClose `heedItsWorker`), the requests that
  // worker owes, which the page fails in the worker's words once it fires
  // `error`, before it ends that worker, and the way it sends each request
  // (`postTask`), which then fails each one asked after that in those words.
  // These read the class itself, so a DuckDB-Wasm that renames any of them
  // fails one of them.
  describe("DuckDB-Wasm's own database, as the page reads it", () => {
    test('guard: keeps the worker it runs in as its `_worker`', () => {
      const worker = mockWorker();
      const duckDb = mockAsyncDuckDb(worker);

      expect(duckDb._worker).toBe(worker);
    });

    test("guard: once the page made a database, a request its worker owed when it fired `error` fails in the event's words", async () => {
      closeAutkDb(await newAutkDb());
      const worker = mockWorker();
      const duckDb = mockAsyncDuckDb(worker);
      let failure: unknown = null;
      void duckDb.getVersion().catch((err: unknown) => { failure = err; });
      expect(worker.postMessage).toHaveBeenCalledTimes(1);

      worker.dispatchEvent(new ErrorEvent('error', { message: WORKER_FAILED }));
      await flushed();

      expect((failure as Error | null)?.message).toBe(WORKER_FAILED);
      // DuckDB-Wasm's own handler ran too, and let the request go.
      expect(duckDb._pendingRequests.size).toBe(0);
    });

    test("once the page made a database, a worker that fired `error` is ended, and what it is asked after that fails at once, in the event's words", async () => {
      closeAutkDb(await newAutkDb());
      const worker = mockWorker();
      const duckDb = mockAsyncDuckDb(worker);

      worker.dispatchEvent(new ErrorEvent('error', { message: WORKER_FAILED }));
      let answer: unknown = 'no answer yet';
      void duckDb.getVersion().then((value: unknown) => { answer = value; }, (err: unknown) => { answer = err; });
      await flushed();

      expect((answer as Error | null)?.message).toBe(WORKER_FAILED);
      expect(worker.terminate).toHaveBeenCalledTimes(1);
    });

    // DuckDB-Wasm answers what it is asked once its worker was ended at once,
    // with nothing: a file it was asked to write would read as written.
    test("once the page made a database, a write a worker that fired `error` is asked for after that fails at once, in the event's words, and never reaches it", async () => {
      closeAutkDb(await newAutkDb());
      const worker = mockWorker();
      const duckDb = mockAsyncDuckDb(worker);

      worker.dispatchEvent(new ErrorEvent('error', { message: WORKER_FAILED }));
      let written: unknown = 'no answer yet';
      void duckDb.registerFileBuffer('parks.json', new Uint8Array([91, 93])).then(
        () => { written = 'written'; },
        (err: unknown) => { written = err; },
      );
      await flushed();

      expect((written as Error | null)?.message).toBe(WORKER_FAILED);
      expect(worker.postMessage).not.toHaveBeenCalled();
    });
  });
});

describe("a map's draw that waits for the page's WebGPU device", () => {
  // autk-map asks the browser for the device as the grammar makes a map. A
  // map that held a database place meanwhile kept it from every other ask.
  test('holds no database place meanwhile: a data step loads at once, and every map draws', async () => {
    let release = () => {};
    mockDevice.until = new Promise<void>((resolve) => { release = resolve; });
    mapDevices.on = true;
    const nodes = [1, 2, 3, 4].map((k) => mountAutkNode(`map-${k}`));
    const drawn: Array<Promise<void>> = [];
    try {
      for (const node of nodes) drawn.push((await node.start({ map: MAP })).ended);
      await waitFor(() => expect(mockDevice.asked).toBe(4));

      let loaded: any[] | null = null;
      void loadSpecLayers({
        data: [{ type: 'geojson', outputTableName: 'parks', geojsonObject: { type: 'FeatureCollection', features: ONE_POINT } }],
      }).then((layers) => { loaded = layers; });
      await waitFor(() => expect(loaded).not.toBeNull());
      expect(mockDatabases).toHaveLength(1);
    } finally {
      release();
      await act(async () => { await Promise.all(drawn); });
    }
    expect(nodes.map((node) => node.lastOutput()?.code)).toEqual(['success', 'success', 'success', 'success']);
    expect(mockDatabases).toHaveLength(5);
    expect(ended()).toEqual([1, 1, 1, 1]);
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
