/**
 * The autk-db databases of a page: each made by `newAutkDb`, the one place in
 * the browser's code that makes one, and ended with `closeAutkDb`.
 *
 * Every run of an Autark map goes on a database of its own, which DuckDB-Wasm
 * runs in a worker that compiles its own WebAssembly. Firefox caps the
 * WebAssembly code a page may compile: the Crown Heights dashboard drew with
 * 5 workers alive and ran out of it with 9 ("failed to allocate executable
 * memory for module", then "out of memory"), and the Lower Manhattan park
 * shade dataflow's 10 maps ran out of memory loading DuckDB's spatial
 * extension. So a run ends its database as soon as its draw has read what it
 * needs, and the page keeps at most `MOST_AUTK_DBS` alive at once: an ask for
 * another waits until one of them has ended.
 */

/** The most autk-db databases, and so DuckDB-Wasm workers, a page keeps alive at once. */
export const MOST_AUTK_DBS = 4;

/**
 * What an ask for a database ends with when its run is gone before it has
 * one: its node deleted, its dataflow switched or closed, or the node run
 * again. Nothing went wrong, so nothing is told.
 */
export class RunCancelled extends Error {
    constructor() {
        super('The run ended before it had a database: its node left the page or ran again.');
        this.name = 'RunCancelled';
    }
}

/** Whether *err* is a run's database ask that its run gave up (`RunCancelled`). */
export function isRunCancelled(err: unknown): boolean {
    return err instanceof RunCancelled || (err instanceof Error && err.name === 'RunCancelled');
}

// The databases alive now, each holding a place, and the asks that wait for
// one, first come first served.
let alive = 0;
const waiting: Array<() => void> = [];
// The databases that hold a place, each giving it back once, and those
// already ended, each ended once.
const placed = new WeakSet<object>();
const ended = new WeakSet<object>();

/** A place for one more database, once one is free; refused at once when *signal* aborts first. */
function takePlace(signal?: AbortSignal): Promise<void> {
    if (signal?.aborted) return Promise.reject(new RunCancelled());
    if (alive < MOST_AUTK_DBS) {
        alive += 1;
        return Promise.resolve();
    }
    return new Promise<void>((resolve, reject) => {
        const granted = () => {
            signal?.removeEventListener('abort', gone);
            resolve();
        };
        // An ask whose run is gone leaves the line, and never takes a place.
        const gone = () => {
            const at = waiting.indexOf(granted);
            if (at >= 0) waiting.splice(at, 1);
            reject(new RunCancelled());
        };
        waiting.push(granted);
        signal?.addEventListener('abort', gone, { once: true });
    });
}

/** A place given back: the next ask in line takes it, else it is free. */
function givePlaceBack(): void {
    const next = waiting.shift();
    if (next) next();
    else alive = Math.max(0, alive - 1);
}

/**
 * How long a database's end may take before its place is given back all the
 * same, in milliseconds. autk-db's `destroy()` waits for its connection to
 * close, and DuckDB-Wasm drops what it was asked with no answer once its
 * worker failed, so such an end never settles: at this limit its DuckDB-Wasm
 * worker is ended directly.
 */
export const AUTK_DB_END_LIMIT_MS = 10_000;

// The limits of the ends under way, each cleared as its end settles.
const endLimits = new Set<ReturnType<typeof setTimeout>>();
// What ends each database whose end is under way at once, as its limit does:
// its DuckDB-Wasm worker ended directly, and its place given back.
const stuckEnds = new WeakMap<object, () => void>();
// The DuckDB-Wasm worker of each database `newAutkDb` made, as it is heard
// (`heedItsWorker`): what rejects in its words once it fails, and what stops
// listening to it once the database has ended.
const heardWorkers = new WeakMap<object, { failure: Promise<never>; deafen: () => void }>();

/**
 * The DuckDB-Wasm database an autk-db database runs on (its `db`), read
 * before its `destroy()`, which lets go of it before it waits.
 */
function duckDbOf(database: object): { terminate?: () => unknown } | null {
    try {
        const duckDb = (database as { db?: unknown }).db;
        return duckDb != null && typeof duckDb === 'object' ? duckDb as { terminate?: () => unknown } : null;
    } catch {
        return null;
    }
}

/** End the worker DuckDB-Wasm runs *duckDb* in, without waiting. Never throws. */
function terminateWorker(duckDb: { terminate?: () => unknown } | null): void {
    if (typeof duckDb?.terminate !== 'function') return;
    try {
        Promise.resolve(duckDb.terminate()).catch(() => undefined);
    } catch {
        // A worker that cannot be ended must not fail the run that drops it.
    }
}

/** The worker DuckDB-Wasm runs *duckDb* in (its `_worker`), or null. */
function workerOf(duckDb: object | null): EventTarget | null {
    try {
        const worker = (duckDb as { _worker?: unknown } | null)?._worker;
        return worker != null && typeof (worker as EventTarget).addEventListener === 'function'
            ? worker as EventTarget
            : null;
    } catch {
        return null;
    }
}

/** What the `error` event of a failed worker says, else that the worker failed. */
function wordsOf(event: Event): string {
    const message = (event as ErrorEvent).message;
    return typeof message === 'string' && message.trim() !== '' ? message : 'The DuckDB worker failed.';
}

/**
 * Listen for the `error` event of the worker *database*'s DuckDB-Wasm runs in,
 * read once its `init()` has ended: autk-db holds its DuckDB-Wasm database
 * only from then on. DuckDB-Wasm drops what it was asked with no answer once
 * its worker failed, so an await on the database would never settle. The
 * database then ends as an end that is stuck ends, its worker ended directly
 * and its place given back at once, and each await raced with it
 * (`whileItsWorkerLives`) fails in the event's words.
 */
function heedItsWorker(database: object): void {
    const worker = workerOf(duckDbOf(database));
    if (!worker) return;
    let fail: (err: Error) => void = () => undefined;
    const failure = new Promise<never>((_resolve, reject) => { fail = reject; });
    // A failure no await raced is no unhandled rejection.
    failure.catch(() => undefined);
    const failed = (event: Event) => {
        worker.removeEventListener('error', failed);
        fail(new Error(wordsOf(event)));
        void endAutkDb(database);
        stuckEnds.get(database)?.();
    };
    worker.addEventListener('error', failed);
    heardWorkers.set(database, { failure, deafen: () => worker.removeEventListener('error', failed) });
}

/** What rejects in its worker's words once *database*'s DuckDB-Wasm worker fails (`heedItsWorker`), if it is heard. */
function failureOf(database: unknown): Promise<never> | undefined {
    return database != null && typeof database === 'object' ? heardWorkers.get(database)?.failure : undefined;
}

/**
 * *work*, an await on *database*, a database `newAutkDb` made, which fails as
 * soon as the database's DuckDB-Wasm worker fails, in the words of its
 * `error` event, rather than wait for ever: DuckDB-Wasm drops what it was
 * asked once its worker failed.
 */
export function whileItsWorkerLives<T>(database: unknown, work: Promise<T>): Promise<T> {
    const failure = failureOf(database);
    return failure ? Promise.race([work, failure]) : work;
}

/**
 * End an autk-db database with its `destroy()`: its connection, the worker
 * DuckDB-Wasm runs it in, and with it the WebAssembly that worker compiled,
 * and its raster store. A database `newAutkDb` made gives its place back once
 * its `destroy()` has settled, or once `AUTK_DB_END_LIMIT_MS` has passed, or
 * its DuckDB-Wasm worker failed (`heedItsWorker`), when that worker is ended
 * directly. Settles once its place is given back; never rejects. A database
 * is ended once: a second call does nothing.
 */
export function endAutkDb(autkDb: unknown): Promise<void> {
    const database = autkDb as { destroy?: () => unknown } | null | undefined;
    if (database == null || (typeof database !== 'object' && typeof database !== 'function')) return Promise.resolve();
    if (ended.has(database)) return Promise.resolve();
    ended.add(database);
    const giveBack = placed.delete(database) ? givePlaceBack : () => undefined;
    if (typeof database.destroy !== 'function') {
        giveBack();
        return Promise.resolve();
    }
    const duckDb = duckDbOf(database);
    let destroyed: Promise<unknown>;
    try {
        destroyed = Promise.resolve(database.destroy());
    } catch {
        // A worker that cannot be ended must not fail the run that drops it.
        destroyed = Promise.resolve();
    }
    return new Promise<void>((resolve) => {
        let over = false;
        const end = () => {
            if (over) return;
            over = true;
            clearTimeout(limit);
            endLimits.delete(limit);
            stuckEnds.delete(database);
            heardWorkers.get(database)?.deafen();
            giveBack();
            resolve();
        };
        // An end that is stuck: its worker ended directly, and the place given back.
        const stuck = () => {
            terminateWorker(duckDb);
            end();
        };
        const limit = setTimeout(stuck, AUTK_DB_END_LIMIT_MS);
        endLimits.add(limit);
        stuckEnds.set(database, stuck);
        destroyed.then(end, end);
    });
}

/**
 * End an autk-db database (`endAutkDb`) without waiting for it. A database
 * with no `destroy()` is left as it is. Never throws.
 */
export function closeAutkDb(autkDb: unknown): void {
    void endAutkDb(autkDb);
}

/**
 * A fresh autk-db database, as autk-grammar's data adapter makes its own,
 * once the page has a place for it (`MOST_AUTK_DBS`), or in the place its
 * run already holds, with *held* (`RunDatabase.waitForPlace`). One whose
 * `init()` fails, as when its worker cannot fetch the spatial extension, is
 * ended and gives its place back before the failure is passed on. When
 * *signal*, its run's, aborts first, the ask leaves the line, or the database
 * it was given is ended at once, and it fails with `RunCancelled`. With
 * *held*, the place its run holds is given back when *signal* aborts before
 * the database is made, and when autk-db fails to import. Once its `init()`
 * has ended, a failure of its DuckDB-Wasm worker ends it and gives its place
 * back at once (`heedItsWorker`).
 */
export async function newAutkDb(signal?: AbortSignal, held = false): Promise<any> {
    const { AutkDb } = await import('@urban-toolkit/autk-db').catch((err: unknown) => {
        // The place held for the database is free again.
        if (held) givePlaceBack();
        throw err;
    });
    if (!held) await takePlace(signal);
    if (signal?.aborted) {
        givePlaceBack();
        throw new RunCancelled();
    }
    let db: any;
    try {
        db = new AutkDb();
    } catch (err) {
        givePlaceBack();
        throw err;
    }
    placed.add(db);
    try {
        await db.init();
    } catch (err) {
        await endAutkDb(db);
        throw err;
    }
    heedItsWorker(db);
    if (signal?.aborted) {
        closeAutkDb(db);
        throw new RunCancelled();
    }
    return db;
}

/** For tests: every place free, no ask waiting and no end under way, as on a page just opened. */
export function __resetAutkDbPlaces(): void {
    alive = 0;
    waiting.length = 0;
    endLimits.forEach((limit) => clearTimeout(limit));
    endLimits.clear();
}

/** For tests: how many asks wait in line for a place now. */
export function __autkDbAsksWaiting(): number {
    return waiting.length;
}

/**
 * A data adapter of autk-grammar's: it sets up a document's workspaces and
 * loads each of its sources on the database it is handed, and returns the
 * database the run goes on with.
 */
type DataAdapter = {
    resolveSource(context: unknown, source: any): Promise<unknown>;
    resolveWorkspaces?(context: unknown, workspaces: any[]): Promise<unknown>;
};

/**
 * The database one run of a map node goes on: the node's own, which the node
 * ends whether the run ends or fails (`closeAutkDb`). autk-grammar keeps the
 * database of a run only once the run ends, so the database a failed run had
 * made was out of the node's reach, and its DuckDB worker stayed.
 */
export type RunDatabase = {
    /**
     * A place for the run's database, taken before anything needs the
     * database (`MOST_AUTK_DBS`): the database, made when the run first needs
     * one, is made in it, and a place no database took is given back as the
     * run closes it. Fails with `RunCancelled` when the run's signal aborts
     * first, as `newAutkDb`'s ask does.
     */
    waitForPlace(): Promise<void>;
    /**
     * *adapter*, the grammar's data adapter, handed this database wherever
     * the run gives it none: the document's workspaces and its first source.
     * The node hands it to the grammar through autk-grammar's
     * `wrapDataAdapter` (5.7.0).
     */
    handedTo<A extends DataAdapter>(adapter: A): A;
    /**
     * *work*, an await of the run on its database, which fails as soon as the
     * DuckDB-Wasm worker of the database the run made fails, in the words of
     * its `error` event (`whileItsWorkerLives`): of a database made while
     * *work* runs too.
     */
    whileItsWorkerLives<T>(work: Promise<T>): Promise<T>;
    /** The database, made by the first call that needed one; undefined before. */
    readonly db: any;
    /**
     * End the database, if a call made one, and one made later at once, and
     * give back a place it holds that no database took. A second call does
     * nothing.
     */
    close(): void;
};

/**
 * A run's database (`RunDatabase`), made by *make* when the run's workspaces
 * or its first source first need one, as the grammar's data adapter makes its
 * own: a run with no source makes none. *signal* is the run's, which *make*
 * is handed (`newAutkDb`), with whether the run holds the database's place
 * already (`waitForPlace`).
 */
export function runDatabase(
    make: (signal?: AbortSignal, held?: boolean) => Promise<any> = newAutkDb,
    signal?: AbortSignal,
): RunDatabase {
    let db: any;
    let making: Promise<any> | null = null;
    let taking: Promise<void> | null = null;
    // Whether the run holds a place no database took yet.
    let holding = false;
    let closed = false;
    // What rejects once the worker of the database the run made fails.
    let failWith: (err: unknown) => void = () => undefined;
    const failed = new Promise<never>((_resolve, reject) => { failWith = reject; });
    // A failure no await raced is no unhandled rejection.
    failed.catch(() => undefined);
    // The database made in the place the run holds, if it holds one.
    const makeIt = (): Promise<any> => {
        const held = holding;
        holding = false;
        return make(signal, held);
    };
    const made = (): Promise<any> => {
        making ??= (taking ? taking.then(makeIt) : makeIt()).then((database) => {
            // A run that ended while its database was made ends it at once.
            if (closed) {
                closeAutkDb(database);
                throw new RunCancelled();
            }
            failureOf(database)?.catch(failWith);
            return (db = database);
        });
        return making;
    };
    return {
        waitForPlace(): Promise<void> {
            taking ??= takePlace(signal).then(() => {
                // A run gone by the time its place came gives it back.
                if (closed || signal?.aborted) {
                    givePlaceBack();
                    throw new RunCancelled();
                }
                holding = true;
            });
            return taking;
        },
        handedTo<A extends DataAdapter>(adapter: A): A {
            const resolveWorkspaces = adapter.resolveWorkspaces;
            return {
                ...adapter,
                resolveSource: async (context: unknown, source: any) => adapter.resolveSource(context ?? await made(), source),
                ...(typeof resolveWorkspaces === 'function'
                    ? {
                        resolveWorkspaces: async (context: unknown, workspaces: any[]) =>
                            resolveWorkspaces.call(adapter, context ?? await made(), workspaces),
                    }
                    : {}),
            };
        },
        whileItsWorkerLives<T>(work: Promise<T>): Promise<T> {
            return Promise.race([work, failed]);
        },
        get db() {
            return db;
        },
        close() {
            if (closed) return;
            closed = true;
            if (holding) {
                holding = false;
                givePlaceBack();
            }
            closeAutkDb(db);
        },
    };
}
