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
 * a reader of map pixels reads each map in the frame that renders it.
 */
import * as path from "path";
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
    let frames: ReturnType<typeof framesByHand>;
    beforeEach(() => {
        jest.isolateModules(() => {
            ({ trackMaps, renderMapsForReading } = require("../../../adapters/node/autkMapDrawing"));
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

    test("the page holds it for the e2e captures, which read maps the same way", () => {
        expect(typeof renderMapsForReading).toBe("function");
        expect((window as any).__curio_renderMapsForReading).toBe(renderMapsForReading);
    });
});

describe("mapPicture", () => {
    // Loaded in each test, so a page that lacks the module fails the test, not the file.
    let trackMaps: (grammar: unknown) => () => void;
    let mapPicture: (map: unknown) => Promise<unknown>;
    let frames: ReturnType<typeof framesByHand>;
    beforeEach(() => {
        jest.isolateModules(() => {
            ({ trackMaps, mapPicture } = require("../../../adapters/node/autkMapDrawing"));
        });
        frames = framesByHand();
    });
    afterEach(() => frames.restore());

    /** The page's 2D canvases draw on a stand-in, which jsdom lacks: *log*
     * gets each copy, which reads back *alpha* in every pixel, and a PNG
     * takes a few bytes. */
    function standIn2d(log: string[], alpha = 255) {
        jest.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (this: HTMLCanvasElement) {
            const canvas = this;
            return {
                drawImage: (_source: unknown, _x: number, _y: number, width: number, height: number) => {
                    log.push(`copied ${width}x${height}`);
                },
                getImageData: () => ({ data: new Uint8ClampedArray(canvas.width * canvas.height * 4).fill(alpha) }),
            } as unknown as CanvasRenderingContext2D;
        } as never);
        jest.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((done) => {
            done(new Blob(["png"], { type: "image/png" }));
        });
    }

    /** A map its node keeps, its first frame drawn, on a canvas *width* by
     * *height*; *log* gets its renders from now on. */
    async function keptMap(log: string[], width = 300, height = 150): Promise<Started> {
        const started = startedMap();
        trackMaps(grammarOf(started.map));
        await frames.run();
        started.canvas.width = width;
        started.canvas.height = height;
        started.renders.mockImplementation(() => {
            log.push("map rendered");
        });
        return started;
    }

    test("an agent's picture of a map is copied in the frame that renders it, before that frame ends", async () => {
        const log: string[] = [];
        const started = await keptMap(log);
        standIn2d(log);
        const picture = mapPicture(started.map);
        await frames.run(log);
        await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 300, height: 150 });
        expect(log).toEqual(["map rendered", "copied 300x150", "frame end"]);
    });

    test("a map larger than the picture's bounds is copied at the scale that brings it within them", async () => {
        const log: string[] = [];
        const started = await keptMap(log, 3200, 1000);
        standIn2d(log);
        const picture = mapPicture(started.map);
        await frames.run(log);
        await expect(picture).resolves.toEqual({ png: expect.any(Blob), width: 1600, height: 500 });
        expect(log).toEqual(["map rendered", "copied 1600x500", "frame end"]);
    });

    test("a map whose canvas has no size, or a map with no canvas, has drawn nothing", async () => {
        const started = await keptMap([], 0, 0);
        await expect(mapPicture(started.map)).resolves.toEqual({ declined: "not-drawn" });
        await expect(mapPicture({})).resolves.toEqual({ declined: "not-drawn" });
        await expect(mapPicture(undefined)).resolves.toEqual({ declined: "not-drawn" });
    });

    test("a map that reads back blank, as a canvas no frame rendered reads, could not be drawn", async () => {
        const log: string[] = [];
        const started = await keptMap(log);
        standIn2d(log, 0);
        const picture = mapPicture(started.map);
        await frames.run(log);
        await expect(picture).resolves.toEqual({ declined: "draw-failed" });
    });
});
