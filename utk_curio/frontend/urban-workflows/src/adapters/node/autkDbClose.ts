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
 * needs, or as soon as its run is no longer wanted, and the page keeps at
 * most `MOST_AUTK_DBS` in use at once: an ask for another waits until one of
 * them has ended, or has been held for `AUTK_DB_HELD_LIMIT_MS`, and the page
 * never keeps more than `MOST_AUTK_DBS_AT_ALL`.
 */

/**
 * The most autk-db databases, each with its DuckDB-Wasm worker, a page keeps
 * in use at once, those held for `AUTK_DB_HELD_LIMIT_MS` aside.
 */
export const MOST_AUTK_DBS = 4;

/**
 * How long a database may be held before it counts against `MOST_AUTK_DBS`
 * no more, in milliseconds: five minutes, longer than the 3 minutes the e2e
 * test of the Lower Manhattan park shade dataflow gives each of its nodes. A
 * database held longer counts against `MOST_AUTK_DBS_AT_ALL` alone.
 */
export const AUTK_DB_HELD_LIMIT_MS = 300_000;

/** The most autk-db databases a page keeps in use at once, those held for long among them. */
export const MOST_AUTK_DBS_AT_ALL = 5;

/**
 * What a run's work on its databases ends with once its run is gone: its
 * node deleted, its dataflow switched or closed, or the node run again. An
 * ask for a database leaves the line, a database the run was given ends at
 * once, and what the run had under way on it ends so once it has settled.
 * Nothing went wrong, so nothing is told.
 */
export class RunCancelled extends Error {
    constructor() {
        super('The run ended early: its node left the page or ran again.');
        this.name = 'RunCancelled';
    }
}

/** Whether *err* ends a run's work on its databases that its run gave up (`RunCancelled`). */
export function isRunCancelled(err: unknown): boolean {
    return err instanceof RunCancelled || (err instanceof Error && err.name === 'RunCancelled');
}

/**
 * A database's place, held from when its ask is granted until it ends: it
 * ages once held for `AUTK_DB_HELD_LIMIT_MS` (`ageing` until then).
 */
export type AutkDbPlace = { aged: boolean; ageing: ReturnType<typeof setTimeout> | null };

// The places held now, and the asks that wait for one, first come first served.
const held = new Set<AutkDbPlace>();
const waiting: Array<() => void> = [];
// The place each database `newAutkDb` made holds, given back once, and the
// databases already ended, each ended once.
const placeOf = new WeakMap<object, AutkDbPlace>();
const ended = new WeakSet<object>();

/**
 * Whether one more place may be held now: fewer than `MOST_AUTK_DBS` held for
 * less than `AUTK_DB_HELD_LIMIT_MS`, and fewer than `MOST_AUTK_DBS_AT_ALL`.
 */
function roomForOne(): boolean {
    let young = 0;
    held.forEach((place) => {
        if (!place.aged) young += 1;
    });
    return young < MOST_AUTK_DBS && held.size < MOST_AUTK_DBS_AT_ALL;
}

/** Give a place to each ask in line, first come first served, while there is room. */
function serveTheLine(): void {
    while (waiting.length > 0 && roomForOne()) waiting.shift()!();
}

/** A place held from now on, which ages at `AUTK_DB_HELD_LIMIT_MS` and lets the line move then. */
function holdPlace(): AutkDbPlace {
    const place: AutkDbPlace = { aged: false, ageing: null };
    held.add(place);
    place.ageing = setTimeout(() => {
        place.ageing = null;
        if (!held.has(place)) return;
        place.aged = true;
        serveTheLine();
    }, AUTK_DB_HELD_LIMIT_MS);
    return place;
}

/** A place for one more database, once there is room; refused at once when *signal* aborts first. */
function takePlace(signal?: AbortSignal): Promise<AutkDbPlace> {
    if (signal?.aborted) return Promise.reject(new RunCancelled());
    if (waiting.length === 0 && roomForOne()) return Promise.resolve(holdPlace());
    return new Promise<AutkDbPlace>((resolve, reject) => {
        const granted = () => {
            signal?.removeEventListener('abort', gone);
            resolve(holdPlace());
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

/** *place* given back, once: the asks in line take the room it leaves. */
function givePlaceBack(place: AutkDbPlace): void {
    if (!held.delete(place)) return;
    if (place.ageing !== null) clearTimeout(place.ageing);
    place.ageing = null;
    serveTheLine();
}

/** The place *database* holds given back, if it holds one. */
function givePlaceOf(database: object): void {
    const place = placeOf.get(database);
    placeOf.delete(database);
    if (place) givePlaceBack(place);
}

/**
 * How long a database's end may take before its place is given back all the
 * same, in milliseconds. The autk-db Curio installs, from the tarball in the
 * frontend's `vendor/autark/`, ends a database at once: its `destroy()` ends
 * the DuckDB-Wasm worker of a start under way, and asks a started database's
 * connection to close without waiting for the answer. This limit stands in
 * only for a `destroy()` that does not settle, until Curio takes autk-db from
 * npm again: at it, the DuckDB-Wasm worker of a database that has started
 * (autk-db's `db`) is ended directly, and what that worker still owes fails.
 */
export const AUTK_DB_END_LIMIT_MS = 10_000;

// The limits of the ends under way, each cleared as its end settles.
const endLimits = new Set<ReturnType<typeof setTimeout>>();
// What ends each database whose end is under way at once, as its limit does:
// its DuckDB-Wasm worker ended directly, and its place given back.
const stuckEnds = new WeakMap<object, () => void>();
// What the requests a database's worker still owes fail with as the database ends.
const ENDED_WORDS = 'The database was closed before its DuckDB worker answered.';

/**
 * Who hears that a database's DuckDB-Wasm worker failed: what it said, once
 * it failed (`failedWith`), and each that listens until then.
 */
type Hearing = { failedWith: string | null; hearers: Set<(words: string) => void> };

function newHearing(): Hearing {
    return { failedWith: null, hearers: new Set() };
}

/** Tell *hearing* its worker failed, saying *words*: once, its first words kept. */
function tell(hearing: Hearing | null | undefined, words: string): void {
    if (!hearing || hearing.failedWith !== null) return;
    hearing.failedWith = words;
    const hearers = [...hearing.hearers];
    hearing.hearers.clear();
    hearers.forEach((hear) => hear(words));
}

/** Have *hear* called once *hearing* is told its worker failed, at once if it was. Returns what stops that. */
function hearOf(hearing: Hearing, hear: (words: string) => void): () => void {
    if (hearing.failedWith !== null) {
        hear(hearing.failedWith);
        return () => undefined;
    }
    hearing.hearers.add(hear);
    return () => {
        hearing.hearers.delete(hear);
    };
}

// What each DuckDB-Wasm database whose worker fired `error` said, once
// DuckDB-Wasm, as the page made it, failed what that worker owed and ended
// it (`failOwedRequestsOnError`): each request it is asked from then on fails
// in those words.
const workerFailures = new WeakMap<object, string>();
// Who hears that the worker of each DuckDB-Wasm database the page's
// databases run on failed (`heedItsWorker`).
const hearings = new WeakMap<object, Hearing>();
// Each database `newAutkDb` made, as it is heard (`heedItsWorker`): who hears
// that its DuckDB-Wasm worker failed, and what stops listening to that
// worker once the database has ended.
const heardWorkers = new WeakMap<object, { hearing: Hearing; deafen: () => void }>();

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

/** A request a DuckDB-Wasm worker owes, as DuckDB-Wasm keeps it: what fails it. */
type OwedRequest = { promiseRejecter: (err: Error) => void };

/**
 * The requests *duckDb*'s worker owes, as DuckDB-Wasm keeps them, by id
 * (`_pendingRequests`), each failed by its `promiseRejecter`: null while
 * either is not as the page reads it.
 */
function owedRequests(duckDb: unknown): { owed: Map<unknown, unknown>; requests: OwedRequest[] } | null {
    try {
        const owed = (duckDb as { _pendingRequests?: unknown } | null)?._pendingRequests;
        if (!(owed instanceof Map)) return null;
        const requests = [...owed.values()] as Array<{ promiseRejecter?: unknown } | null>;
        return requests.every((request) => typeof request?.promiseRejecter === 'function')
            ? { owed, requests: requests as OwedRequest[] }
            : null;
    } catch {
        return null;
    }
}

/** Fail each request *duckDb*'s worker owes, in *words*, where the page reads them (`owedRequests`). Never throws. */
function failOwed(duckDb: unknown, words: string): void {
    const read = owedRequests(duckDb);
    if (!read) return;
    read.owed.clear();
    for (const request of read.requests) {
        try {
            request.promiseRejecter(new Error(words));
        } catch {
            // A request that cannot fail must not fail the end that drops it.
        }
    }
}

/**
 * Listen for the `error` event of the worker *database*'s DuckDB-Wasm runs in,
 * read once its `init()` has ended: autk-db holds its DuckDB-Wasm database
 * only from then on. DuckDB-Wasm, as the page made it, has failed what the
 * worker owed by then, and the run waiting on it, in the event's words, ended
 * the worker, and fails each request it is asked after that so too
 * (`failOwedRequestsOnError`): the database's place comes back at once, and
 * the run that holds the database goes on, until it asks it something. Where
 * DuckDB-Wasm could not be made so, the database ends as an end that is stuck
 * ends, its worker ended directly and its place given back at once, and the
 * run's awaits on it (`whileItsWorkerLives`) fail in the event's words.
 */
function heedItsWorker(database: object): void {
    const duckDb = duckDbOf(database);
    if (!duckDb) return;
    const hearing = newHearing();
    // A worker that failed as the database started, owing nothing.
    if (workerFailures.has(duckDb)) {
        hearings.set(duckDb, hearing);
        heardWorkers.set(database, { hearing, deafen: () => undefined });
        givePlaceOf(database);
        return;
    }
    const worker = workerOf(duckDb);
    if (!worker) return;
    hearings.set(duckDb, hearing);
    const failed = (event: Event) => {
        worker.removeEventListener('error', failed);
        if (workerFailures.has(duckDb)) {
            givePlaceOf(database);
            return;
        }
        tell(hearing, wordsOf(event));
        void endAutkDb(database);
        stuckEnds.get(database)?.();
    };
    worker.addEventListener('error', failed);
    heardWorkers.set(database, { hearing, deafen: () => worker.removeEventListener('error', failed) });
}

/**
 * *work*, an await of a run on its database, which fails as soon as
 * *hearing* is told the database's DuckDB-Wasm worker failed, in its words.
 * Once *signal*, the run's, aborts, the database ends at once (*end*), and
 * *work* fails with `RunCancelled` as soon as it has settled, however it
 * settles: the database's end fails what its worker owes, at its limit
 * (`AUTK_DB_END_LIMIT_MS`) if not before.
 */
function whileItLasts<T>(
    work: Promise<T>,
    hearing: Hearing | null | undefined,
    end: () => void,
    signal?: AbortSignal,
): Promise<T> {
    if (!hearing && !signal) return work;
    return new Promise<T>((resolve, reject) => {
        let over = false;
        let gone = false;
        let deafen: () => void = () => undefined;
        const cancel = () => {
            if (over || gone) return;
            gone = true;
            deafen();
            end();
        };
        const done = () => {
            over = true;
            deafen();
            signal?.removeEventListener('abort', cancel);
        };
        const settled = (settle: () => void) => {
            if (over) return;
            done();
            if (gone) reject(new RunCancelled());
            else settle();
        };
        work.then((value) => settled(() => resolve(value)), (err: unknown) => settled(() => reject(err)));
        if (signal?.aborted) cancel();
        else signal?.addEventListener('abort', cancel, { once: true });
        if (hearing && !gone && !over) {
            deafen = hearOf(hearing, (words) => {
                if (over || gone) return;
                done();
                reject(new Error(words));
            });
        }
    });
}

/**
 * *work*, an await on *database*, a database `newAutkDb` made, which fails
 * once the database's DuckDB-Wasm worker fails, in the words of its `error`
 * event, at once when the worker owed it an answer, else at its next
 * request, rather than go on with nothing or wait for ever: a DuckDB-Wasm
 * worker that failed answers nothing it is asked from then on.
 * When *signal*, the run's, aborts, the database ends at once, and *work*
 * fails with `RunCancelled` once it has settled (`whileItLasts`).
 */
export function whileItsWorkerLives<T>(database: unknown, work: Promise<T>, signal?: AbortSignal): Promise<T> {
    const heard = database != null && typeof database === 'object' ? heardWorkers.get(database) : undefined;
    return whileItLasts(work, heard?.hearing, () => closeAutkDb(database), signal);
}

// The mark DuckDB-Wasm's `AsyncDuckDB` carries once its `onError` fails what
// its worker owed (`failOwedRequestsOnError`), which makes it so once.
const FAILS_OWED_REQUESTS = Symbol.for('curio.autkDb.failsOwedRequestsOnError');
// DuckDB-Wasm loaded to make it so, once, as the page makes its first
// database (`failWhatFailedWorkersOwe`).
let failingOwedRequests: Promise<void> | null = null;

/**
 * *AsyncDuckDB*, DuckDB-Wasm's database class, made to fail each request its
 * worker still owes, in the words of the worker's `error` event, before its
 * own `onError` drops them unanswered, then to end that worker, with the
 * database's own `terminate()`, and to fail each request it is asked after
 * that at once, in the same words, rather than answer it with nothing (its
 * `postTask`): a start of autk-db's that fails asks it to close its
 * connection first, which a failed worker would never answer, and a request
 * answered with nothing would read as done. The run waiting on what the
 * worker owed, and the run that asks it something after that, are told first
 * (`heedItsWorker`), so each fails in the event's words before its own code
 * hears of the failure. It reads what DuckDB-Wasm does not publish: the
 * requests waiting (`_pendingRequests`), how each fails (`promiseRejecter`),
 * and how each is sent (`postTask`). While these are not as it reads them,
 * DuckDB-Wasm's own `onError` alone runs, or its requests are sent as they
 * were, and a guard of autkDuckdbWorkers.test.tsx fails.
 */
function failOwedRequestsOnError(AsyncDuckDB: unknown): void {
    const prototype = (AsyncDuckDB as { prototype?: Record<PropertyKey, unknown> } | null | undefined)?.prototype;
    const dropsThem = prototype?.onError;
    if (prototype == null || typeof dropsThem !== 'function' || prototype[FAILS_OWED_REQUESTS]) return;
    const sends = prototype.postTask;
    const failsLaterAsks = typeof sends === 'function';
    if (failsLaterAsks) {
        prototype.postTask = function postTask(this: object, ...task: unknown[]): unknown {
            const words = workerFailures.get(this);
            if (words === undefined) return (sends as (...task: unknown[]) => unknown).apply(this, task);
            tell(hearings.get(this), words);
            return Promise.reject(new Error(words));
        };
    }
    prototype.onError = function onError(this: object, event: Event): unknown {
        const read = owedRequests(this);
        if (read) {
            const words = wordsOf(event);
            if (failsLaterAsks) workerFailures.set(this, words);
            if (read.requests.length > 0) tell(hearings.get(this), words);
            failOwed(this, words);
        }
        const dropped = dropsThem.call(this, event);
        if (read) terminateWorker(this);
        return dropped;
    };
    Object.defineProperty(prototype, FAILS_OWED_REQUESTS, { value: true });
}

/**
 * Make DuckDB-Wasm's databases fail what their worker owed once it fails, and
 * end that worker (`failOwedRequestsOnError`), before the page makes its
 * first: DuckDB-Wasm binds its `onError` as each is made. A database whose
 * worker fails while it starts, before autk-db holds the DuckDB-Wasm database
 * (`heedItsWorker`), then fails its `init()` in the worker's words, once it
 * has connected too, and `newAutkDb` ends it and gives its place back. Never
 * rejects.
 */
function failWhatFailedWorkersOwe(): Promise<void> {
    // DuckDB-Wasm's browser build reads the page's `Worker` as it loads: a
    // page with none, as jsdom's, starts no DuckDB-Wasm worker to fail.
    // It is autk-db's dependency, not Curio's: the one copy both import (autkDbDuckdbCopy.test.ts).
    if (typeof Worker !== 'function') return Promise.resolve();
    failingOwedRequests ??= import('@duckdb/duckdb-wasm')
        .then(({ AsyncDuckDB }) => failOwedRequestsOnError(AsyncDuckDB))
        .catch(() => {
            // DuckDB-Wasm did not load, or would not be made so: the next
            // database asks again.
            failingOwedRequests = null;
        });
    return failingOwedRequests;
}

/**
 * End an autk-db database with its `destroy()`, at once, while it starts
 * too: its connection, the worker DuckDB-Wasm runs it in, and with it the
 * WebAssembly that worker compiled, and its raster store. A database
 * `newAutkDb` made gives its place back once its `destroy()` has settled, or,
 * should it not, once `AUTK_DB_END_LIMIT_MS` has passed, or once its
 * DuckDB-Wasm worker failed where DuckDB-Wasm could not be made to fail what
 * it owed (`heedItsWorker`): then the DuckDB-Wasm worker of a database that
 * has started is ended directly. What that worker still owes fails as the end
 * settles, so an await of a run on it settles too. Settles once its place is
 * given back; never rejects. A database is ended once: a second call does
 * nothing.
 */
export function endAutkDb(autkDb: unknown): Promise<void> {
    const database = autkDb as { destroy?: () => unknown } | null | undefined;
    if (database == null || (typeof database !== 'object' && typeof database !== 'function')) return Promise.resolve();
    if (ended.has(database)) return Promise.resolve();
    ended.add(database);
    if (typeof database.destroy !== 'function') {
        givePlaceOf(database);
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
            failOwed(duckDb, ENDED_WORDS);
            givePlaceOf(database);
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
 * *work*, which fails with `RunCancelled` as soon as *signal*, its run's,
 * aborts, rather than wait for it: *work* goes on, and how it ends then is
 * let go.
 */
function whileItsRunLasts<T>(work: Promise<T>, signal?: AbortSignal): Promise<T> {
    if (!signal) return work;
    return new Promise<T>((resolve, reject) => {
        const gone = () => reject(new RunCancelled());
        signal.addEventListener('abort', gone, { once: true });
        work.then(resolve, reject).finally(() => signal.removeEventListener('abort', gone));
        if (signal.aborted) gone();
    });
}

/**
 * A fresh autk-db database, as autk-grammar's data adapter makes its own,
 * once the page has a place for it (`MOST_AUTK_DBS`), or in the place its
 * run already holds, *held* (`RunDatabase.waitForPlace`). One whose `init()`
 * fails, as when its worker cannot fetch the spatial extension, or its
 * DuckDB-Wasm worker fails as it starts (`failWhatFailedWorkersOwe`), is
 * ended and gives its place back before the failure is passed on. When
 * *signal*, its run's, aborts first, the ask leaves the line, or the database
 * it was given is ended at once, while it starts too, and it fails with
 * `RunCancelled`: autk-db's `destroy()` ends a start that hangs, and its
 * worker, at once, so its place comes back then. With *held*, that place is
 * given back when *signal* aborts before the database is made, and when
 * autk-db fails to import. Once its `init()` has ended, a failure of its
 * DuckDB-Wasm worker gives its place back at once (`heedItsWorker`).
 */
export async function newAutkDb(signal?: AbortSignal, held?: AutkDbPlace): Promise<any> {
    await failWhatFailedWorkersOwe();
    const { AutkDb } = await import('@urban-toolkit/autk-db').catch((err: unknown) => {
        // The place held for the database is free again.
        if (held) givePlaceBack(held);
        throw err;
    });
    const place = held ?? await takePlace(signal);
    if (signal?.aborted) {
        givePlaceBack(place);
        throw new RunCancelled();
    }
    let db: any;
    try {
        db = new AutkDb();
    } catch (err) {
        givePlaceBack(place);
        throw err;
    }
    placeOf.set(db, place);
    try {
        await whileItsRunLasts(db.init(), signal);
    } catch (err) {
        // A run gone while its database starts ends that database at once.
        // autk-db's `destroy()` ends the start and its worker, a start that
        // hangs too, so its place comes back at once.
        if (signal?.aborted) {
            closeAutkDb(db);
            throw new RunCancelled();
        }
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
    held.forEach((place) => {
        if (place.ageing !== null) clearTimeout(place.ageing);
        place.ageing = null;
    });
    held.clear();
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
     * *work*, an await of the run on its database, which fails once the
     * DuckDB-Wasm worker of the database the run made fails, in the words of
     * its `error` event, at once when the worker owed it an answer, else at
     * its next request (`whileItsWorkerLives`): of a database made while
     * *work* runs too. When the run's signal aborts, the run closes its
     * database at once, and *work* fails with `RunCancelled` once it has
     * settled.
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
 * is handed (`newAutkDb`), with the place the run holds for the database
 * already, if it holds one (`waitForPlace`).
 */
export function runDatabase(
    make: (signal?: AbortSignal, held?: AutkDbPlace) => Promise<any> = newAutkDb,
    signal?: AbortSignal,
): RunDatabase {
    let db: any;
    let making: Promise<any> | null = null;
    let taking: Promise<void> | null = null;
    // The place the run holds that no database took yet.
    let holding: AutkDbPlace | null = null;
    let closed = false;
    // Who hears that the worker of the database the run made failed.
    const hearing = newHearing();
    // The database made in the place the run holds, if it holds one.
    const makeIt = (): Promise<any> => {
        const held = holding ?? undefined;
        holding = null;
        return make(signal, held);
    };
    const made = (): Promise<any> => {
        making ??= (taking ? taking.then(makeIt) : makeIt()).then((database) => {
            // A run that ended while its database was made ends it at once.
            if (closed) {
                closeAutkDb(database);
                throw new RunCancelled();
            }
            const heard = database != null && typeof database === 'object' ? heardWorkers.get(database) : undefined;
            if (heard) hearOf(heard.hearing, (words) => tell(hearing, words));
            return (db = database);
        });
        return making;
    };
    const close = () => {
        if (closed) return;
        closed = true;
        if (holding) {
            const place = holding;
            holding = null;
            givePlaceBack(place);
        }
        closeAutkDb(db);
    };
    return {
        waitForPlace(): Promise<void> {
            taking ??= takePlace(signal).then((place) => {
                // A run gone by the time its place came gives it back.
                if (closed || signal?.aborted) {
                    givePlaceBack(place);
                    throw new RunCancelled();
                }
                holding = place;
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
            return whileItLasts(work, hearing, close, signal);
        },
        get db() {
            return db;
        },
        close,
    };
}
