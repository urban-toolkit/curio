/**
 * Autark maps draw on demand, and a map its node drops is destroyed
 * (adapters/node/autkMapDrawing).
 *
 * autk-grammar starts each map with autk-map's `draw()`, which draws on
 * demand: one frame, then a frame only when something asks for one. The first
 * tests pin that on the autk-map Curio installs, as Curio relies on it:
 * `draw()` draws once and then rests, `requestRender()` draws once per burst,
 * the map asks for a frame itself when its camera moves or the window resizes,
 * and `destroy()` frees what the map holds. The others drive Curio's own part:
 * the maps a node keeps draw nothing while nothing changes them and are
 * destroyed when it drops them, then the grammar that made them is let go
 * with autk-grammar's `destroy()`, and `renderMapsForReading`, through which
 * a reader of map pixels reads each map in the frame that renders it. An
 * agent's picture of a map (`mapPicture`) is read with the canvas's own
 * `toBlob` in the frame that renders the map, and read again in a later frame
 * while a read shows nothing.
 */
import * as path from "path";
import { PICTURE_WARNING } from "../../../utils/viewPictures";
import { grammarThatRan } from "../../_support/autkGrammarMaps";

// autk-map 5 requires autk-core's package, whose CommonJS entry loads its ES
// build: it gets autk-core's own CommonJS build, as the other tests of
// Autark's builds do.
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });

// The autk-map build the app bundles, as CommonJS. A map is made without
// WebGPU, which only its `init()` asks for.
const { AutkMap } = require(path.resolve(
    __dirname, "../../../../node_modules/@urban-toolkit/autk-map/dist/autk-map.umd.cjs",
));

type Started = { map: any; canvas: HTMLCanvasElement; renders: jest.SpyInstance };

/** A map on a canvas in the page, started as autk-grammar starts it: `draw()`. */
function startedMap(canvas: HTMLCanvasElement = document.createElement("canvas")): Started {
    if (!canvas.isConnected) document.body.appendChild(canvas);
    const map = new AutkMap(canvas);
    // jsdom has nothing to draw with: count the frames instead.
    const renders = jest.spyOn(map, "render").mockImplementation(() => undefined);
    map.draw();
    return { map, canvas, renders };
}

/** Let the page run its animation frames for *ms* milliseconds. */
const runFrames = (ms: number) => jest.advanceTimersByTime(ms);

/** Frames *started* draws while the page runs for *ms* milliseconds. */
function framesIn(started: Started, ms = 1000): number {
    const before = started.renders.mock.calls.length;
    runFrames(ms);
    return started.renders.mock.calls.length - before;
}

/** Quiet the console: without WebGPU, `init()` says so, then sets up the rest. */
function quietConsole() {
    jest.spyOn(console, "error").mockImplementation(() => undefined);
    jest.spyOn(console, "warn").mockImplementation(() => undefined);
}

beforeEach(() => {
    jest.useFakeTimers();
    document.body.innerHTML = "";
});

afterEach(() => {
    jest.useRealTimers();
    jest.restoreAllMocks();
});

describe("autk-map's on-demand rendering", () => {
    test("draw(), as autk-grammar starts a map, draws one frame, then none until something asks for one", () => {
        const started = startedMap();
        expect(framesIn(started)).toBe(1);
        expect(framesIn(started)).toBe(0);
    });

    test("requestRender() draws one frame for a burst of requests, and none without one", () => {
        const started = startedMap();
        runFrames(1000);

        started.map.requestRender();
        started.map.requestRender();
        started.map.requestRender();
        expect(framesIn(started)).toBe(1);
        expect(framesIn(started)).toBe(0);
    });

    test("a camera change and a window resize ask for a frame themselves", async () => {
        quietConsole();
        const canvas = document.createElement("canvas");
        document.body.appendChild(canvas);
        const map = new AutkMap(canvas);
        await map.init();
        const started = { map, canvas, renders: jest.spyOn(map, "render").mockImplementation(() => undefined) } as Started;
        map.draw();
        runFrames(1000);

        map.camera.resize(320, 200);
        expect(framesIn(started)).toBe(1);

        window.dispatchEvent(new Event("resize"));
        expect(framesIn(started)).toBe(1);
        expect(framesIn(started)).toBe(0);
    });

    test("a destroyed map draws nothing, asked or not", () => {
        const started = startedMap();
        runFrames(1000);
        started.map.destroy();

        started.map.requestRender();
        started.map.draw();
        started.map.draw(60);
        expect(framesIn(started)).toBe(0);
        expect(started.map._isDestroyed).toBe(true);
    });

    test("destroy() frees the window resize listener and the controls init() set up", async () => {
        quietConsole();
        const host = document.createElement("div");
        const canvas = document.createElement("canvas");
        host.appendChild(canvas);
        document.body.appendChild(host);
        const map = new AutkMap(canvas);
        await map.init();
        const resized = jest.spyOn(map.renderer, "resize");
        const controls = () => [...host.children].filter((child) => child !== canvas).length;
        expect(controls()).toBeGreaterThan(0);

        window.dispatchEvent(new Event("resize"));
        expect(resized).toHaveBeenCalledTimes(1);

        map.destroy();
        window.dispatchEvent(new Event("resize"));
        expect(resized).toHaveBeenCalledTimes(1);
        expect(controls()).toBe(0);
    });
});

/** A grammar that drew *map*, one map of two layers. */
const grammarOf = (map: any) => grammarThatRan({ map: { layerRefs: [{ dataRef: "roads" }, { dataRef: "buildings" }] } }, map);

/** A document whose two maps draw one table. */
const TWO_MAPS_OF_ONE_TABLE = { map: [{ layerRefs: [{ dataRef: "roads" }] }, { layerRefs: [{ dataRef: "roads" }] }] };

/**
 * *grammar* with autk-grammar's `destroy()`, which stops each plot of width
 * `'auto'` its run drew following its element, destroys each map of its run,
 * and keeps none: *log* gets "grammar let go" as it is called.
 */
function letGoAsAutkGrammar<G extends { maps: any[] }>(grammar: G, log: string[]): G & { destroy: jest.Mock } {
    const destroy = jest.fn(() => {
        log.push("grammar let go");
        for (const map of grammar.maps) map.destroy();
        grammar.maps.length = 0;
    });
    return Object.assign(grammar, { destroy });
}

describe("trackMaps", () => {
    // Loaded in each test, so a page that lacks the module fails the test, not the file.
    let trackMaps: (grammar: unknown) => () => void;
    beforeEach(() => {
        jest.isolateModules(() => {
            ({ trackMaps } = require("../../../adapters/node/autkMapDrawing"));
        });
    });

    test("each map the grammar made draws its frame, then nothing while nothing changes it", () => {
        const roads = startedMap();
        const buildings = startedMap();
        trackMaps(grammarThatRan({
            map: [{ layerRefs: [{ dataRef: "roads" }, { dataRef: "water" }] }, { layerRefs: [{ dataRef: "buildings" }] }],
        }, roads.map, buildings.map));

        runFrames(1000);
        expect(roads.renders).toHaveBeenCalledTimes(1);
        expect(buildings.renders).toHaveBeenCalledTimes(1);
        expect(framesIn(roads)).toBe(0);
        expect(framesIn(buildings)).toBe(0);
    });

    test("a node that drops its maps destroys them", () => {
        const started = startedMap();
        const destroyMaps = trackMaps(grammarOf(started.map));
        runFrames(1000);

        destroyMaps();
        expect(started.map._isDestroyed).toBe(true);
        started.map.requestRender();
        expect(framesIn(started)).toBe(0);
    });

    // autk-grammar's destroy() destroys the maps of its run, which the node
    // destroyed already: autk-map tears a map down once.
    test("a node that drops its maps then lets the grammar go, which tears none of them down again", () => {
        const log: string[] = [];
        const roads = startedMap();
        const buildings = startedMap();
        roads.map.onDestroy(() => log.push("roads torn down"));
        buildings.map.onDestroy(() => log.push("buildings torn down"));
        const grammar = letGoAsAutkGrammar(grammarThatRan({
            map: [{ layerRefs: [{ dataRef: "roads" }] }, { layerRefs: [{ dataRef: "buildings" }] }],
        }, roads.map, buildings.map), log);
        const destroyMaps = trackMaps(grammar);
        runFrames(1000);

        destroyMaps();
        expect(log).toEqual(["roads torn down", "buildings torn down", "grammar let go"]);
        expect(grammar.destroy).toHaveBeenCalledTimes(1);
        roads.map.requestRender();
        buildings.map.requestRender();
        expect(framesIn(roads)).toBe(0);
        expect(framesIn(buildings)).toBe(0);
    });

    test("a grammar that cannot be let go still has its maps destroyed, and the console says why", () => {
        const warned = jest.spyOn(console, "warn").mockImplementation(() => undefined);
        const started = startedMap();
        const failure = new Error("no device");
        const grammar = Object.assign(grammarOf(started.map), { destroy: jest.fn(() => { throw failure; }) });
        const destroyMaps = trackMaps(grammar);

        expect(destroyMaps).not.toThrow();
        expect(started.map._isDestroyed).toBe(true);
        expect(grammar.destroy).toHaveBeenCalledTimes(1);
        expect(warned).toHaveBeenCalledWith("[autk-grammar] letting a run go failed:", failure);
    });

    test("a map that cannot be torn down does not keep the node's other maps", () => {
        const warned = jest.spyOn(console, "warn").mockImplementation(() => undefined);
        const broken = startedMap();
        const other = startedMap();
        jest.spyOn(broken.map, "destroy").mockImplementation(() => { throw new Error("no context"); });
        const destroyMaps = trackMaps(grammarThatRan({
            map: [{ layerRefs: [{ dataRef: "roads" }] }, { layerRefs: [{ dataRef: "buildings" }] }],
        }, broken.map, other.map));

        expect(destroyMaps).not.toThrow();
        expect(warned).toHaveBeenCalled();
        expect(other.map._isDestroyed).toBe(true);
    });

    test("a grammar that drew no map is left alone", () => {
        expect(() => trackMaps(null)()).not.toThrow();
        expect(() => trackMaps(grammarThatRan({}))()).not.toThrow();
    });

    test("both maps of a document whose two maps draw one table are destroyed", () => {
        const first = startedMap();
        const second = startedMap();
        const destroyMaps = trackMaps(grammarThatRan(TWO_MAPS_OF_ONE_TABLE, first.map, second.map));
        runFrames(1000);

        destroyMaps();
        expect(first.map._isDestroyed).toBe(true);
        expect(second.map._isDestroyed).toBe(true);
    });
});

/**
 * The page's animation frames, run by hand the way a browser runs them: each
 * callback, then the microtasks it queued, then the next callback; a callback
 * asked for during a frame waits for the next one. A frame ends ("frame end")
 * after its last callback: the browser then presents what the frame rendered,
 * and a canvas read later reads that presented picture, not the frame's.
 */
function framesByHand() {
    const asked = new Map<number, FrameRequestCallback>();
    let next = 1;
    const real = { request: window.requestAnimationFrame, cancel: window.cancelAnimationFrame };
    window.requestAnimationFrame = (callback: FrameRequestCallback) => {
        asked.set(next, callback);
        return next++;
    };
    window.cancelAnimationFrame = (id: number) => {
        asked.delete(id);
    };
    const microtasks = async () => {
        for (let turn = 0; turn < 20; turn++) await Promise.resolve();
    };
    return {
        async run(log: string[] = []) {
            for (const id of [...asked.keys()]) {
                const callback = asked.get(id);
                if (!callback) continue;
                asked.delete(id);
                callback(0);
                await microtasks();
            }
            log.push("frame end");
        },
        restore() {
            window.requestAnimationFrame = real.request;
            window.cancelAnimationFrame = real.cancel;
        },
    };
}

describe("renderMapsForReading", () => {
    // Loaded in each test, so a page that lacks the module fails the test, not the file.
    let trackMaps: (grammar: unknown) => () => void;
    let renderMapsForReading: () => Promise<void>;
    let mapsShown: (grammar: unknown) => Promise<void>;
    let runShown: (signal?: AbortSignal) => Promise<void>;
    let frames: ReturnType<typeof framesByHand>;
    beforeEach(() => {
        jest.isolateModules(() => {
            ({ trackMaps, renderMapsForReading, mapsShown, runShown } = require("../../../adapters/node/autkMapDrawing"));
        });
        frames = framesByHand();
    });
    afterEach(() => frames.restore());

    /** *started*'s map, kept by its node, its first frame drawn; *log* gets its renders from now on. */
    async function kept(started: Started, name: string, log: string[]) {
        const destroyMaps = trackMaps(grammarOf(started.map));
        await frames.run();
        started.renders.mockImplementation(() => {
            log.push(`${name} rendered`);
        });
        return destroyMaps;
    }

    test("every map a node keeps renders once, and the reader goes on in that frame, before it ends", async () => {
        const log: string[] = [];
        await kept(startedMap(), "roads", log);
        await kept(startedMap(), "buildings", log);

        const read = renderMapsForReading().then(() => {
            log.push("read");
        });
        await frames.run(log);
        await frames.run(log);
        await read;
        expect(log).toEqual(["roads rendered", "buildings rendered", "read", "frame end", "frame end"]);
    });

    test("both maps of a document whose two maps draw one table render for the reader", async () => {
        const log: string[] = [];
        const first = startedMap();
        const second = startedMap();
        trackMaps(grammarThatRan(TWO_MAPS_OF_ONE_TABLE, first.map, second.map));
        await frames.run();
        first.renders.mockImplementation(() => {
            log.push("first rendered");
        });
        second.renders.mockImplementation(() => {
            log.push("second rendered");
        });

        const read = renderMapsForReading().then(() => {
            log.push("read");
        });
        await frames.run(log);
        await read;
        expect(log).toEqual(["first rendered", "second rendered", "read", "frame end"]);
    });

    test("a map already waiting for its frame renders once, before the reader", async () => {
        const log: string[] = [];
        const started = startedMap();
        await kept(started, "map", log);
        started.map.requestRender();

        const read = renderMapsForReading().then(() => {
            log.push("read");
        });
        await frames.run(log);
        await frames.run(log);
        await read;
        expect(log).toEqual(["map rendered", "read", "frame end", "frame end"]);
    });

    test("a map its node dropped is not asked, and the others still are", async () => {
        const log: string[] = [];
        const dropped = startedMap();
        const destroyDropped = await kept(dropped, "dropped", log);
        await kept(startedMap(), "kept", log);
        destroyDropped();
        const askedDropped = jest.spyOn(dropped.map, "requestRender");

        const read = renderMapsForReading().then(() => {
            log.push("read");
        });
        await frames.run(log);
        await read;
        expect(askedDropped).not.toHaveBeenCalled();
        expect(log).toEqual(["kept rendered", "read", "frame end"]);
    });

    test("with no map on the page, the reader goes on in the next frame", async () => {
        const log: string[] = [];
        const read = renderMapsForReading().then(() => {
            log.push("read");
        });
        await frames.run(log);
        await read;
        expect(log).toEqual(["read", "frame end"]);
    });

    test("in a hidden page, which runs no frames, the reader goes on at once and no map is asked", async () => {
        const started = startedMap();
        await kept(started, "map", []);
        const asked = jest.spyOn(started.map, "requestRender");
        jest.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");

        await expect(renderMapsForReading()).resolves.toBeUndefined();
        expect(asked).not.toHaveBeenCalled();
    });

    test("mapsShown: what takes the place of a map waits until the page has shown a frame of it, and asks no other map", async () => {
        const log: string[] = [];
        const own = startedMap();
        await kept(own, "own", log);
        await kept(startedMap(), "another", log);
        const shown = mapsShown(grammarOf(own.map)).then(() => {
            log.push("shown");
        });
        await frames.run(log);
        await frames.run(log);
        await shown;
        expect(log).toEqual(["own rendered", "frame end", "shown", "frame end"]);
    });

    test("runShown: a run goes on in a task after the next frame, 100 ms later on a page that draws none, and not once it was given up", async () => {
        const log: string[] = [];
        const waits = (name: string, signal?: AbortSignal) => runShown(signal).then(
            () => { log.push(name); },
            (error) => { log.push(`${name}: ${error.name}`); },
        );
        const shown = waits("shown");
        await frames.run(log);
        jest.advanceTimersByTime(1);
        await shown;

        const unseen = waits("no frame");
        jest.advanceTimersByTime(99);
        await Promise.resolve();
        log.push("99 ms");
        jest.advanceTimersByTime(1);
        await unseen;

        const run = new AbortController();
        const gone = waits("gone", run.signal);
        run.abort();
        jest.advanceTimersByTime(100);
        await gone;
        expect(log).toEqual(["frame end", "shown", "99 ms", "no frame", "gone: RunCancelled"]);
    });

    test("the page holds it for the e2e captures, which read maps the same way", () => {
        expect(typeof renderMapsForReading).toBe("function");
        expect((window as any).__curio_renderMapsForReading).toBe(renderMapsForReading);
    });
});

describe("mapPicture", () => {
    // Loaded in each test, so a page that lacks the module fails the test, not the file.
    let trackMaps: (grammar: unknown) => () => void;
    let mapPicture: (map: unknown, load?: (url: string) => Promise<unknown>) => Promise<unknown>;
    let MAP_READS: number;
    let MAP_READ_PAUSE_MS: number;
    let frames: ReturnType<typeof framesByHand>;
    const realDecode = (globalThis as any).createImageBitmap;
    beforeEach(() => {
        jest.isolateModules(() => {
            ({ trackMaps, mapPicture, MAP_READS, MAP_READ_PAUSE_MS } = require("../../../adapters/node/autkMapDrawing"));
        });
        frames = framesByHand();
    });
    afterEach(() => {
        frames.restore();
        if (realDecode === undefined) delete (globalThis as any).createImageBitmap;
        else (globalThis as any).createImageBitmap = realDecode;
    });

    /** How a read of the map's canvas goes: a PNG of the map drawn, a blank
     * one, or none. */
    type Read = "drawn" | "blank" | "none";

    /** The decoded pictures, to see each was let go. */
    let decodedPictures: Array<{ close: jest.Mock }>;
    /** Where each copy drew what it drew: "x,y WxH". */
    let placements: string[];

    /**
     * The page reads pictures on stand-ins, which jsdom lacks. *map*'s own
     * `toBlob` takes its picture as it is called (*log*: "read the map") and
     * gives a PNG of the map drawn, a blank one, or none, as *reads* says for
     * each read in turn (drawn once they run out). The browser decodes a PNG
     * (`createImageBitmap`) to a picture of the canvas's size and of the same
     * pixels. A 2D canvas a picture is copied onto (*log*: "copied WxH") reads
     * back that picture's pixels, opaque or wholly transparent, and a copy of
     * the map's canvas itself reads back blank, as Chrome draws a WebGPU canvas
     * where the page composites in software. A PNG of a copy takes a few bytes.
     * Where each copy draws is kept in `placements`.
     */
    function standIns(map: HTMLCanvasElement, log: string[], reads: Read[] = []) {
        const opaque = new WeakMap<object, boolean>();
        decodedPictures = [];
        placements = [];
        jest.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(function (this: HTMLCanvasElement, done) {
            if (this !== map) {
                done(new Blob(["png"], { type: "image/png" }));
                return;
            }
            log.push("read the map");
            const read = reads.shift() ?? "drawn";
            if (read === "none") {
                done(null);
                return;
            }
            const png = new Blob([read], { type: "image/png" });
            opaque.set(png, read === "drawn");
            done(png);
        });
        (globalThis as any).createImageBitmap = jest.fn(async (png: Blob) => {
            const picture = { width: map.width, height: map.height, close: jest.fn() };
            opaque.set(picture, opaque.get(png) ?? false);
            decodedPictures.push(picture);
            return picture;
        });
        jest.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (this: HTMLCanvasElement) {
            return {
                drawImage: (source: object, x: number, y: number, width: number, height: number) => {
                    log.push(`copied ${width}x${height}`);
                    placements.push(`${x},${y} ${width}x${height}`);
                    opaque.set(this, opaque.get(source) ?? false);
                },
                getImageData: () => ({
                    data: new Uint8ClampedArray(this.width * this.height * 4).fill(opaque.get(this) ? 255 : 0),
                }),
            } as unknown as CanvasRenderingContext2D;
        } as never);
    }

    /** A map on a canvas *width* by *height*, its first frame drawn, which its
     * node keeps unless *kept* is false. *log* gets its renders from now on,
     * each counted as autk-map counts a frame it rendered (`renderStats`). */
    async function readyMap(log: string[], width = 300, height = 150, kept = true): Promise<Started> {
        const started = startedMap();
        if (kept) trackMaps(grammarOf(started.map));
        await frames.run();
        started.canvas.width = width;
        started.canvas.height = height;
        started.renders.mockImplementation(() => {
            log.push("map rendered");
            started.map._frameStats.record(1, performance.now());
        });
        return started;
    }

    /** *log* without its copies, whose place among the frames does not matter. */
    const framesOf = (log: string[]) => log.filter((line) => !line.startsWith("copied"));

    /** What the console said of pictures not drawn. */
    const saidOfPictures = (warn: jest.SpyInstance) =>
        warn.mock.calls.filter(([line]) => String(line).startsWith(PICTURE_WARNING));

    test("an agent's picture of a map is read with the canvas's own toBlob in the frame that renders it", async () => {
        const log: string[] = [];
        const started = await readyMap(log);
        standIns(started.canvas, log);
        const picture = mapPicture(started.map);
        await frames.run(log);
        await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 300, height: 150 });
        expect(framesOf(log)).toEqual(["map rendered", "read the map", "frame end"]);
        expect(log.filter((line) => line.startsWith("copied"))).toEqual(["copied 300x150"]);
        expect(decodedPictures).toHaveLength(1);
        expect(decodedPictures[0].close).toHaveBeenCalled();
    });

    test("the picture holds the legend autk-map shows over the map, read in the frame the map is read in and drawn where the tab shows it", async () => {
        // The Evaluator's dev check: the tab showed the legend over the map,
        // and the picture was the map's canvas alone.
        const log: string[] = [];
        const started = await readyMap(log);
        standIns(started.canvas, log);
        const legend = document.createElement("div");
        legend.id = "autkMapLegend-1";
        legend.style.cssText = "position: absolute; visibility: visible; background-color: rgb(255, 255, 255); "
            + "border-radius: 10px; font-family: system-ui, sans-serif; font-size: 14px;";
        const title = document.createElement("div");
        title.style.cssText = "font-weight: 600; font-size: 13px; color: rgb(34, 34, 34);";
        title.textContent = "Building height (m)";
        const ramp = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        ramp.setAttribute("viewBox", "0 0 250 40");
        ramp.innerHTML = '<rect x="0" y="8" width="2.5" height="12" style="fill: rgb(68, 1, 84)"></rect>'
            + '<text x="0" y="33" style="font-size: 12px; fill: #333">0.00</text>';
        legend.append(title, ramp);
        started.canvas.parentElement!.appendChild(legend);
        // autk-map keeps it on its map's UI, which shows it over the canvas.
        started.map.ui._legend = legend;
        const box = (left: number, top: number, width: number, height: number) => ({
            left, top, width, height, right: left + width, bottom: top + height, x: left, y: top, toJSON: () => ({}),
        }) as DOMRect;
        // The canvas shows at half its pixels; the legend sits at its lower right.
        jest.spyOn(started.canvas, "getBoundingClientRect").mockReturnValue(box(0, 0, 150, 75));
        jest.spyOn(legend, "getBoundingClientRect").mockImplementation(() => {
            log.push("read the legend");
            return box(90, 40, 50, 30);
        });
        const realWords = Object.getOwnPropertyDescriptor(Range.prototype, "getClientRects");
        Object.defineProperty(Range.prototype, "getClientRects", {
            configurable: true, value: () => [box(100, 44, 30, 16)],
        });
        const markups: string[] = [];
        const load = jest.fn(async (url: string) => {
            markups.push(decodeURIComponent(url.slice(url.indexOf(",") + 1)));
            return { legend: "drawn" };
        });
        try {
            const picture = mapPicture(started.map, load);
            await frames.run(log);
            await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 300, height: 150 });
        } finally {
            if (realWords) Object.defineProperty(Range.prototype, "getClientRects", realWords);
            else delete (Range.prototype as any).getClientRects;
        }
        // Read beside the map, in the frame that renders it.
        const once = (lines: string[]) => lines.filter((line, i) => line !== lines[i - 1]);
        expect(once(framesOf(log))).toEqual(["map rendered", "read the map", "read the legend", "frame end"]);
        // Drawn over the map's copy where the tab shows it, at the canvas's own pixels.
        expect(placements).toEqual(["0,0 300x150", "180,80 100x60"]);
        // As plain SVG, which a canvas reads back: its words and its ramp.
        expect(load).toHaveBeenCalledTimes(1);
        const [markup] = markups;
        expect(markup).toContain(">Building</text>");
        expect(markup).toContain(">height</text>");
        expect(markup).toContain('viewBox="0 0 250 40"');
        expect(markup).toContain("fill: rgb(68, 1, 84)");
        expect(markup).not.toContain("foreignObject");
    });

    const box = (left: number, top: number, width: number, height: number) => ({
        left, top, width, height, right: left + width, bottom: top + height, x: left, y: top, toJSON: () => ({}),
    }) as DOMRect;

    /**
     * A legend titled *title*, in *style* besides autk-map's own, that the
     * map's UI keeps and the page shows over *started*'s canvas, at its lower
     * right, the canvas shown at half its pixels; each word of it where the
     * page lays it out until `done` is called.
     */
    function legendOver(started: Started, title: string, style = ""): { done: () => void } {
        const legend = document.createElement("div");
        legend.id = "autkMapLegend-1";
        legend.style.cssText = "position: absolute; visibility: visible; background-color: rgb(255, 255, 255); "
            + `border-radius: 10px; font-family: system-ui, sans-serif; font-size: 14px; ${style}`;
        const heading = document.createElement("div");
        heading.textContent = title;
        legend.append(heading);
        started.canvas.parentElement!.appendChild(legend);
        started.map.ui._legend = legend;
        jest.spyOn(started.canvas, "getBoundingClientRect").mockReturnValue(box(0, 0, 150, 75));
        jest.spyOn(legend, "getBoundingClientRect").mockReturnValue(box(90, 40, 50, 30));
        const realWords = Object.getOwnPropertyDescriptor(Range.prototype, "getClientRects");
        Object.defineProperty(Range.prototype, "getClientRects", {
            configurable: true, value: () => [box(100, 44, 30, 16)],
        });
        return {
            done: () => {
                if (realWords) Object.defineProperty(Range.prototype, "getClientRects", realWords);
                else delete (Range.prototype as any).getClientRects;
            },
        };
    }

    test("a legend the map's UI hides is left out of the picture: the map alone, its markup never loaded", async () => {
        const log: string[] = [];
        const started = await readyMap(log);
        standIns(started.canvas, log);
        const legend = legendOver(started, "Building height (m)", "visibility: hidden;");
        const load = jest.fn(async () => ({ legend: "drawn" }));
        try {
            const picture = mapPicture(started.map, load);
            await frames.run(log);
            await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 300, height: 150 });
        } finally {
            legend.done();
        }
        expect(load).not.toHaveBeenCalled();
        expect(placements).toEqual(["0,0 300x150"]);
    });

    test("a legend whose markup does not load leaves the map's picture as it is, and the console says so", async () => {
        const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
        const log: string[] = [];
        const started = await readyMap(log);
        standIns(started.canvas, log);
        const legend = legendOver(started, "Building height (m)");
        const load = jest.fn(async () => {
            throw new Error("the image did not load");
        });
        try {
            const picture = mapPicture(started.map, load);
            await frames.run(log);
            await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 300, height: 150 });
        } finally {
            legend.done();
        }
        expect(load).toHaveBeenCalledTimes(1);
        expect(placements).toEqual(["0,0 300x150"]);
        const said = saidOfPictures(warn);
        expect(said).toHaveLength(1);
        expect(String(said[0][0])).toContain("the map's legend could not be drawn into its picture");
    });

    test("a legend whose title holds < and & is drawn from markup that loads, its words as the tab shows them", async () => {
        const log: string[] = [];
        const started = await readyMap(log);
        standIns(started.canvas, log);
        const legend = legendOver(started, "Height < 10 m & rising");
        const markups: string[] = [];
        const load = jest.fn(async (url: string) => {
            markups.push(decodeURIComponent(url.slice(url.indexOf(",") + 1)));
            return { legend: "drawn" };
        });
        try {
            const picture = mapPicture(started.map, load);
            await frames.run(log);
            await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 300, height: 150 });
        } finally {
            legend.done();
        }
        expect(placements).toEqual(["0,0 300x150", "180,80 100x60"]);
        const [markup] = markups;
        expect(markup).toContain(">&lt;</text>");
        expect(markup).toContain(">&amp;</text>");
        const parsed = new DOMParser().parseFromString(markup, "image/svg+xml");
        expect(parsed.getElementsByTagName("parsererror")).toHaveLength(0);
        expect(Array.from(parsed.getElementsByTagName("text"), (word) => word.textContent)).toEqual(
            ["Height", "<", "10", "m", "&", "rising"],
        );
    });

    test("a map with no legend is pictured as it was before legends: its canvas alone, nothing loaded", async () => {
        const log: string[] = [];
        const started = await readyMap(log);
        standIns(started.canvas, log);
        expect(started.map.ui._legend ?? null).toBeNull();
        const load = jest.fn(async () => ({ legend: "drawn" }));
        const picture = mapPicture(started.map, load);
        await frames.run(log);
        await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 300, height: 150 });
        expect(load).not.toHaveBeenCalled();
        expect(framesOf(log)).toEqual(["map rendered", "read the map", "frame end"]);
        expect(placements).toEqual(["0,0 300x150"]);
        expect(decodedPictures).toHaveLength(1);
        expect(decodedPictures[0].close).toHaveBeenCalled();
    });

    test("a map larger than the picture's bounds is copied at the scale that brings it within them", async () => {
        const log: string[] = [];
        const started = await readyMap(log, 3200, 1000);
        standIns(started.canvas, log);
        const picture = mapPicture(started.map);
        await frames.run(log);
        await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 1600, height: 500 });
        expect(framesOf(log)).toEqual(["map rendered", "read the map", "frame end"]);
        expect(log.filter((line) => line.startsWith("copied"))).toEqual(["copied 1600x500"]);
    });

    test("the map itself is asked for the frame it is read in, whether a node keeps it or not", async () => {
        const log: string[] = [];
        const started = await readyMap(log, 300, 150, false);
        standIns(started.canvas, log);
        const picture = mapPicture(started.map);
        await frames.run(log);
        await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 300, height: 150 });
        expect(framesOf(log)).toEqual(["map rendered", "read the map", "frame end"]);
    });

    test("a map whose canvas has no size, or a map with no canvas, has drawn nothing", async () => {
        const started = await readyMap([], 0, 0);
        await expect(mapPicture(started.map)).resolves.toEqual({ declined: "not-drawn" });
        await expect(mapPicture({})).resolves.toEqual({ declined: "not-drawn" });
        await expect(mapPicture(undefined)).resolves.toEqual({ declined: "not-drawn" });
    });

    test("a map its node let go, as it draws again, has drawn nothing, though its canvas holds its last frame", async () => {
        const started = await readyMap([]);
        standIns(started.canvas, []);
        started.map.destroy();
        const picture = mapPicture(started.map);
        await frames.run();
        await expect(picture).resolves.toEqual({ declined: "not-drawn" });
    });

    test("a map whose read in the frame that renders it is blank is read again in a later frame, which gives the picture", async () => {
        const log: string[] = [];
        const started = await readyMap(log);
        standIns(started.canvas, log, ["blank", "drawn"]);
        const picture = mapPicture(started.map);
        await frames.run(log);
        // The next read waits MAP_READ_PAUSE_MS, then asks the map for its frame.
        await jest.advanceTimersByTimeAsync(MAP_READ_PAUSE_MS - 1);
        await frames.run(log);
        await jest.advanceTimersByTimeAsync(1);
        await frames.run(log);
        await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 300, height: 150 });
        expect(framesOf(log)).toEqual([
            "map rendered", "read the map", "frame end",
            "frame end",
            "map rendered", "read the map", "frame end",
        ]);
    });

    test("a read whose canvas gives no PNG is made again in a later frame too", async () => {
        const log: string[] = [];
        const started = await readyMap(log);
        standIns(started.canvas, log, ["none", "drawn"]);
        const picture = mapPicture(started.map);
        await frames.run(log);
        await jest.advanceTimersByTimeAsync(MAP_READ_PAUSE_MS);
        await frames.run(log);
        await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 300, height: 150 });
        expect(framesOf(log)).toEqual([
            "map rendered", "read the map", "frame end",
            "map rendered", "read the map", "frame end",
        ]);
    });

    test("a map that reads back blank in every read, as a canvas no frame rendered reads, could not be drawn, and the console says how the reads went", async () => {
        const log: string[] = [];
        const started = await readyMap(log);
        standIns(started.canvas, log, new Array<Read>(MAP_READS).fill("blank"));
        const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
        const picture = mapPicture(started.map);
        for (let read = 0; read < MAP_READS; read++) {
            if (read > 0) await jest.advanceTimersByTimeAsync(MAP_READ_PAUSE_MS);
            await frames.run(log);
        }
        await expect(picture).resolves.toEqual({ declined: "draw-failed" });
        expect(framesOf(log)).toEqual(
            new Array(MAP_READS).fill(["map rendered", "read the map", "frame end"]).flat(),
        );
        expect(saidOfPictures(warn)).toEqual([[
            `${PICTURE_WARNING} draw-failed: no read of the map showed it: of ${MAP_READS} reads, ` +
            `${MAP_READS} read back blank and 0 could not be read; the map rendered ${MAP_READS} frames for them`,
        ]]);
    });

    test("a page that gives no 2D canvas to copy the map onto could not draw it, and the console says so", async () => {
        const log: string[] = [];
        const started = await readyMap(log);
        standIns(started.canvas, log);
        jest.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
        const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
        const picture = mapPicture(started.map);
        await frames.run(log);
        await expect(picture).resolves.toEqual({ declined: "draw-failed" });
        expect(saidOfPictures(warn)).toEqual([[
            `${PICTURE_WARNING} draw-failed: the page gave no 2D canvas to copy the map onto`,
        ]]);
    });
});
