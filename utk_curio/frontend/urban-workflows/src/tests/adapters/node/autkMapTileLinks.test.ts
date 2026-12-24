/**
 * The links a page holds to the map tiles of the outputs its Autark maps draw
 * as images (adapters/node/autkMapTileLinks): asked for again while the server
 * prepares an image, which can take minutes, held for the sign-in, the route,
 * the output and the part each was asked for, and on a dashboard the output
 * that named it, the address of a tile service that holds an image, which never
 * lapses, and what a run of a document has of the inputs its maps draw so, or
 * why it has none.
 */
const mockMint = jest.fn();
const mockFetchData = jest.fn();
let mockRoute = "";
let mockSignIn = "";
jest.mock("../../../services/api", () => ({
    mintMapTiles: (...args: unknown[]) => mockMint(...args),
    mapTilesRoute: () => mockRoute,
    fetchData: (path: string) => mockFetchData(path),
}));
jest.mock("../../../utils/authApi", () => ({ getToken: () => mockSignIn }));

import {
    tilesForRun, tilesLink, tilesRefusal, type RunTiles, type TilesAsk, type TilesLink,
} from "../../../adapters/node/autkMapTileLinks";
import { readAutkInput } from "../../../utils/autkInput";

const MINUTE = 60_000;
const HOURS_8 = 8 * 60 * MINUTE;
const PHOTO = { fileName: "photo", part: null };

/** The address the server signs for *opens*, what a link opens and for whom, at one time. */
const address = (opens: string, signed = "1.first") => `/api/projects/flow/map-tiles/{z}/{x}/{y}?t=${opens}.${signed}`;
const ready = (over: object = {}) => ({
    state: "ready", urlTemplate: address("photo-for-ana"), bounds: [-87.7, 41.8, -87.6, 41.9],
    minZoom: 0, maxZoom: 15, tileSize: 256, attribution: "Cook County", expiresIn: HOURS_8 / 1000, ...over,
});
const PREPARING = { state: "preparing" };
const refused = (status: number, code: string | null = null, message: string | null = null) => ({ state: "refused", status, code, message });

/** The page asks for *output* and gets a link. */
const linkTo = async (output = PHOTO, ask?: TilesAsk) => (await tilesLink(output, ask)) as TilesLink;

/** What *asking* ended with, with no more time gone, or that it has not ended. */
async function byNow<T>(asking: Promise<T>): Promise<T | "still asking"> {
    let ended: T | "still asking" = "still asking";
    void asking.then((value) => { ended = value; });
    await jest.advanceTimersByTimeAsync(0);
    return ended;
}

let sessions = 0;

beforeEach(() => {
    jest.useFakeTimers();
    mockMint.mockReset();
    mockMint.mockImplementation(async () => ready());
    mockRoute = "/api/projects/flow/map-tiles";
    // Each test signs in anew, so none finds a link another left.
    sessions += 1;
    mockSignIn = `ana-${sessions}`;
});

afterEach(() => {
    jest.useRealTimers();
    window.history.pushState({}, "", "/");
});

describe("while the server prepares the image", () => {
    test("the link is asked for again after 1, 2 and 3 seconds, then every 5, for as long as it takes", async () => {
        const start = Date.now();
        const askedAt: number[] = [];
        mockMint.mockImplementation(async () => {
            const seconds = (Date.now() - start) / 1000;
            askedAt.push(seconds);
            return seconds < 300 ? PREPARING : ready();
        });
        const link = tilesLink(PHOTO);
        await jest.advanceTimersByTimeAsync(6 * MINUTE);
        expect(await link).toMatchObject({ state: "ready", urlTemplate: address("photo-for-ana") });
        expect(askedAt.slice(0, 7)).toEqual([0, 1, 3, 6, 11, 16, 21]);
        expect(askedAt[askedAt.length - 1]).toBe(301);
    });

    test("a node stopped, run again or gone asks no more, and keeps nothing of an answer on its way", async () => {
        const stop = new AbortController();
        mockMint.mockResolvedValue(PREPARING);
        const waiting = tilesLink(PHOTO, { signal: stop.signal });
        await jest.advanceTimersByTimeAsync(1_500);
        expect(mockMint).toHaveBeenCalledTimes(2);
        expect(mockMint).toHaveBeenLastCalledWith("photo", { part: null, signal: stop.signal });
        stop.abort();
        expect(await byNow(waiting)).toBeNull();
        expect(jest.getTimerCount()).toBe(0);

        const leave = new AbortController();
        let answer: (value: unknown) => void = () => undefined;
        mockMint.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
        const asking = tilesLink(PHOTO, { signal: leave.signal });
        leave.abort();
        answer(ready());
        expect(await byNow(asking)).toBeNull();
        mockMint.mockResolvedValue(refused(404));
        expect(await byNow(tilesLink(PHOTO, { held: true }))).toMatchObject({ state: "refused" });

        mockMint.mockClear();
        expect(await byNow(tilesLink(PHOTO, { signal: leave.signal }))).toBeNull();
        expect(mockMint).not.toHaveBeenCalled();
    });
});

describe("a link held", () => {
    test("is due five minutes before it lapses, counted from when it was asked for", async () => {
        const askedAt = Date.now();
        mockMint.mockImplementation(() => new Promise((resolve) => { setTimeout(() => resolve(ready()), 20_000); }));
        const link = linkTo();
        await jest.advanceTimersByTimeAsync(20_000);
        expect(await link).toMatchObject({ renewAt: askedAt + HOURS_8 - 5 * MINUTE, lapsesAt: askedAt + HOURS_8 });
        expect(await link).not.toHaveProperty("expiresIn");
        // One that lasts minutes is due halfway, not before it came.
        mockMint.mockResolvedValue(ready({ expiresIn: 120 }));
        const brief = await linkTo({ fileName: "brief", part: null });
        expect(brief.renewAt).toBe(Date.now() + MINUTE);
    });

    test("is taken as it is for a map drawn again after an edit, until it is due", async () => {
        const first = await linkTo();
        const onWait = jest.fn();
        expect(await tilesLink(PHOTO, { held: true, onWait })).toBe(first);
        expect(mockMint).toHaveBeenCalledTimes(1);
        expect(onWait).not.toHaveBeenCalled();
        jest.setSystemTime(first.renewAt);
        await tilesLink(PHOTO, { held: true, onWait });
        expect(mockMint).toHaveBeenCalledTimes(2);
        expect(onWait).toHaveBeenCalledTimes(1);
    });

    test("a run asks for it again, and goes on with its address while that opens the same image", async () => {
        // What a token opens can hold a dot of its own.
        mockMint.mockResolvedValueOnce(ready({ urlTemplate: address(".photo", "1.first") }));
        const first = await linkTo();
        mockMint.mockResolvedValueOnce(ready({ urlTemplate: address(".photo", "2.second"), maxZoom: 17 }));
        const again = await linkTo();
        expect(mockMint).toHaveBeenCalledTimes(2);
        expect(again).toEqual({ ...first, maxZoom: 17 });
        // An image that changed since has an address of its own.
        mockMint.mockResolvedValueOnce(ready({ urlTemplate: address(".photo-of-more-files", "3.third") }));
        expect((await linkTo()).urlTemplate).toBe(address(".photo-of-more-files", "3.third"));
    });

    test("is renewed with another address once it is due", async () => {
        const first = await linkTo();
        jest.setSystemTime(first.renewAt);
        mockMint.mockResolvedValue(ready({ urlTemplate: address("photo-for-ana", "2.second") }));
        const second = await linkTo();
        expect(second.urlTemplate).toBe(address("photo-for-ana", "2.second"));
        expect(second.renewAt).toBe(first.renewAt + HOURS_8 - 5 * MINUTE);
    });

    test("serves the output, the part, the page and the sign-in it was asked for, and no other", async () => {
        const asks = async (output: { fileName: string; part: number | null }) => {
            mockMint.mockClear();
            await tilesLink(output, { held: true });
            return mockMint.mock.calls.length;
        };
        const pair = { fileName: "pair", part: 0 };
        expect(await asks(pair)).toBe(1);
        expect(await asks(pair)).toBe(0);
        expect(await asks({ fileName: "pair", part: 1 })).toBe(1);
        expect(await asks({ fileName: "other", part: 0 })).toBe(1);
        mockRoute = "/api/projects/flow/dashboard/map-tiles";
        expect(await asks(pair)).toBe(1);
        mockRoute = "/api/projects/flow/map-tiles";
        expect(await asks(pair)).toBe(0);
        const ana = mockSignIn;
        mockSignIn = "bo";
        expect(await asks(pair)).toBe(1);
        mockSignIn = ana;
        expect(await asks(pair)).toBe(1);
    });

    test("serves on a dashboard's page the output that named its raster, and on a canvas any that does", async () => {
        const namersAsked = async (namedBy?: string) => {
            mockMint.mockClear();
            await tilesLink({ fileName: "pair", part: 0, ...(namedBy ? { namedBy } : {}) }, { held: true });
            return mockMint.mock.calls.map(([, opts]) => opts.namedBy);
        };
        window.history.pushState({}, "", "/dashboard/0f8c2a4e-2222-4222-8222-222222222222");
        mockRoute = "/api/projects/flow/dashboard/map-tiles";
        expect(await namersAsked("handed-on")).toEqual(["handed-on"]);
        expect(await namersAsked("handed-on")).toEqual([]);
        expect(await namersAsked("another")).toEqual(["another"]);
        expect(await namersAsked()).toEqual([undefined]);
        window.history.pushState({}, "", "/dataflow/0f8c2a4e-2222-4222-8222-222222222222");
        mockRoute = "/api/projects/flow/map-tiles";
        expect(await namersAsked("handed-on")).toEqual([undefined]);
        expect(await namersAsked("another")).toEqual([]);
        expect(await namersAsked()).toEqual([]);
    });

    test("goes on while the server fails in a way that may pass, until it lapses", async () => {
        const first = await linkTo();
        for (const status of [0, 429, 500, 503]) {
            jest.setSystemTime(first.renewAt);
            mockMint.mockResolvedValue(refused(status));
            expect(await tilesLink(PHOTO, { held: true })).toBe(first);
        }
        jest.setSystemTime(first.lapsesAt);
        expect(await tilesLink(PHOTO, { held: true })).toEqual(refused(503));
    });

    test("is given up when the server refuses the image", async () => {
        await linkTo();
        const gone = refused(404, "output-not-found", "its output is not on the server");
        mockMint.mockResolvedValueOnce(gone);
        expect(await tilesLink(PHOTO)).toEqual(gone);
        expect(await tilesLink(PHOTO, { held: true })).toMatchObject({ state: "ready" });
        expect(mockMint).toHaveBeenCalledTimes(3);
    });
});

describe("the address of the tile service that holds an image", () => {
    const EDGES = "https://photos.example.test/export?bbox={bbox-epsg-3857}&size=256,256";
    /** The server's answer for one: the service's own address, which names no end. */
    const service = (urlTemplate = EDGES) => {
        const { expiresIn: _none, ...answer } = ready({ urlTemplate, fromService: true });
        return answer;
    };

    test("never lapses, so a map drawn again takes it as it is, however late", async () => {
        mockMint.mockResolvedValue(service());
        const first = await linkTo();
        expect(first).toMatchObject({ urlTemplate: EDGES, fromService: true, renewAt: Infinity, lapsesAt: Infinity });
        jest.setSystemTime(Date.now() + 1_000 * HOURS_8);
        expect(await linkTo(PHOTO, { held: true })).toBe(first);
        expect(mockMint).toHaveBeenCalledTimes(1);
        // A run asks, and goes on with it when no answer comes.
        mockMint.mockResolvedValue(refused(0));
        expect(await linkTo()).toBe(first);
        expect(mockMint).toHaveBeenCalledTimes(2);
    });

    test("is compared whole: one that differs only in its end is another image's", async () => {
        const [older, newer] = [2023, 2025].map((year) => `https://photos.example.test/{z}/{x}/{y}.${year}.png`);
        mockMint.mockResolvedValue(service(older));
        await linkTo();
        mockMint.mockResolvedValue(service(newer));
        expect((await linkTo(PHOTO, { held: true })).urlTemplate).toBe(older);
        expect((await linkTo()).urlTemplate).toBe(newer);
        expect((await linkTo(PHOTO, { held: true })).urlTemplate).toBe(newer);
    });

    test("is given up when the server refuses the image", async () => {
        mockMint.mockResolvedValueOnce(service());
        await linkTo();
        const gone = refused(404, "output-not-found", "its output is not on the server");
        mockMint.mockResolvedValue(gone);
        expect(await tilesLink(PHOTO)).toEqual(gone);
        expect(await tilesLink(PHOTO, { held: true })).toEqual(gone);
    });
});

describe("why an image is not drawn", () => {
    const why = (...answer: Parameters<typeof refused>) => tilesRefusal("input_0", refused(...answer) as never);

    test("is the server's reason, with the input it is about", () => {
        expect(why(422, "unsupported-raster", "it has 5 bands, and map tiles draw images of 1, 3 or 4"))
            .toBe("input_0 cannot be drawn: it has 5 bands, and map tiles draw images of 1, 3 or 4.");
    });

    test("is in Curio's words where the server gave none", () => {
        expect(why(401)).toBe("input_0 cannot be drawn: you are signed out; sign in, then run this node again.");
        expect(why(0)).toBe("input_0 cannot be drawn: the server did not answer; try again in a moment.");
        expect(why(502)).toBe("input_0 cannot be drawn: the server failed to open it (HTTP 502); try again in a moment.");
    });

    test("says that a reader may not have it here, and what shows it to them", () => {
        expect(why(403, "collection-not-readable", "its files are private")).toBe(
            "The imagery of input_0 comes from a dataset you cannot read in this dataflow. "
            + "Once the owner adds that dataset to the dataflow, everyone who opens the dataflow or its dashboard sees it.",
        );
    });
});

describe("what a run of a document has of its map tiles", () => {
    const map = (input: string) => ({ basemap: { source: { urlTemplate: input, attribution: "" } }, layerRefs: [] });
    const input = {
        dataType: "outputs", data: ["photo", "files", "walks"].map((path) => ({ path, dataType: "dataframe" })),
    };
    const forRun = (spec: unknown, ask: TilesAsk = {}) => byNow(tilesForRun(input, spec, { read: jest.fn(), ...ask }));
    const said = (tiles: RunTiles | null | "still asking") => {
        const { links, unread, problem } = tiles as RunTiles;
        return { links: [...links.keys()], unread: Object.fromEntries(unread), problem };
    };

    test("one link for each input, whichever maps draw it, asked for all at once", async () => {
        const answers: Array<() => void> = [];
        mockMint.mockImplementation((fileName: string) => new Promise((resolve) => {
            answers.push(() => resolve(ready({ urlTemplate: address(fileName) })));
        }));
        const onWait = jest.fn();
        const spec = { map: [map("input_0"), map("[!! input_1 !!]"), map("input_0")] };
        const asking = tilesForRun(input, spec, { read: jest.fn(), onWait });
        expect(await byNow(asking)).toBe("still asking");
        expect(mockMint.mock.calls.map(([fileName]) => fileName)).toEqual(["photo", "files"]);
        expect(onWait).toHaveBeenCalled();
        answers.forEach((answer) => answer());
        const tiles = (await byNow(asking)) as RunTiles;
        expect(said(tiles)).toEqual({ links: ["input_0", "input_1"], unread: {}, problem: null });
        expect(tiles.links.get("input_1")!.urlTemplate).toBe(address("files"));
        expect(tiles.outputs.get("input_1")).toEqual({ fileName: "files", part: null });
    });

    test("nothing is asked for a document that draws no input so, nor for one that names none of the node's", async () => {
        expect(said(await forRun({ map: { layerRefs: [{ dataRef: "input_0" }] } }))).toEqual({ links: [], unread: {}, problem: null });
        const { links, problem } = said(await forRun({ map: map("input_7") }));
        expect(links).toEqual([]);
        expect(problem).toContain("input_7, an input this node does not have");
        expect(mockMint).not.toHaveBeenCalled();
    });

    test("an input that cannot be read is why the document is not drawn, and nothing is asked", async () => {
        const read = jest.fn().mockRejectedValue(new Error("the server did not answer."));
        const pair = { path: "pair", dataType: "outputs" };
        expect(said(await byNow(tilesForRun(pair, { map: map("[!! input_1 !!]") }, { read })))).toEqual({
            links: [], unread: {}, problem: "input_1 cannot be drawn: the server did not answer.",
        });
        expect(read).toHaveBeenCalledWith(pair);
        expect(mockMint).not.toHaveBeenCalled();
    });

    test("an image whose files its reader may not see is left out, and the others are drawn", async () => {
        mockMint.mockImplementation(async (fileName: string) => (
            fileName === "files" ? refused(403, "collection-not-readable", "its files are private") : ready()));
        const { links, unread, problem } = said(await forRun({ map: [map("input_0"), map("input_1")] }));
        expect(links).toEqual(["input_0"]);
        expect(Object.keys(unread)).toEqual(["input_1"]);
        expect(unread.input_1).toMatch(/^The imagery of input_1 comes from a dataset you cannot read in this dataflow\. Once /);
        expect(problem).toBeNull();
    });

    test("another refusal is the document's, at once, and no more is asked for the rest", async () => {
        mockMint.mockImplementation(async (fileName: string) => (
            fileName === "files" ? refused(422, "not-a-raster", "it has no raster file") : PREPARING));
        const tiles = await forRun({ map: [map("input_0"), map("input_1")] });
        expect(tiles).not.toBe("still asking");
        expect(said(tiles)).toEqual({ links: [], unread: {}, problem: "input_1 cannot be drawn: it has no raster file." });
        expect(jest.getTimerCount()).toBe(0);
    });

    describe("an image of a Python node's raster that an Autark node's output names", () => {
        const FLOOD = { path: "flood", dataType: "dict" };
        const told = (tiles: RunTiles | null | "still asking") => ({ ...said(tiles), gone: (tiles as RunTiles).gone });
        const WHY = "input_0 cannot be drawn: the server's words.";
        const GONE = refused(404, "gone", "the server's words");

        beforeEach(() => {
            mockFetchData.mockReset();
            mockFetchData.mockResolvedValue({
                dataType: "dict", data: { dataType: "raster", data: "/store/depth.tif", artifact: "tuple", part: 1 },
            });
        });

        test("is left out once its dashboard's dataflow no longer has it, and told by that output", async () => {
            mockMint.mockResolvedValue(GONE);
            const tiles = await byNow(tilesForRun(FLOOD, { map: map("input_0") }, { read: readAutkInput }));
            expect(told(tiles)).toEqual({ links: [], unread: { input_0: WHY }, problem: null, gone: ["flood"] });
            expect(mockMint.mock.calls.map(([fileName, { part }]) => [fileName, part])).toEqual([["tuple", 1]]);
        });

        test("left out so leaves the others to be asked for until they come", async () => {
            mockMint.mockImplementation(async (fileName: string) => (fileName === "tuple" ? GONE : PREPARING));
            const several = { dataType: "outputs", data: [FLOOD, { path: "photo", dataType: "raster" }] };
            const asking = tilesForRun(several, { map: [map("input_0"), map("input_1")] }, { read: readAutkInput });
            expect(await byNow(asking)).toBe("still asking");
            mockMint.mockResolvedValue(ready());
            await jest.advanceTimersByTimeAsync(1_000);
            expect(told(await byNow(asking))).toEqual({
                links: ["input_1"], unread: { input_0: WHY }, problem: null, gone: ["flood"],
            });
        });

        test.each([["closed", 404], ["not-found", 404], ["unavailable", 503]])(
            "refused as %s is why the document is not drawn, and no output is told",
            async (code, status) => {
                mockMint.mockResolvedValue(refused(status, code, "the server's words"));
                const tiles = await byNow(tilesForRun(FLOOD, { map: map("input_0") }, { read: readAutkInput }));
                expect(told(tiles)).toEqual({ links: [], unread: {}, problem: WHY, gone: [] });
            },
        );
    });

    test("it has nothing once the run is stopped", async () => {
        const stop = new AbortController();
        mockMint.mockResolvedValue(PREPARING);
        const asking = tilesForRun(input, { map: map("input_0") }, { read: jest.fn(), signal: stop.signal });
        await jest.advanceTimersByTimeAsync(4_000);
        stop.abort();
        expect(await byNow(asking)).toBeNull();
        expect(jest.getTimerCount()).toBe(0);
        mockMint.mockClear();
        expect(await forRun({ map: map("input_0") }, { signal: stop.signal })).toBeNull();
        expect(mockMint).not.toHaveBeenCalled();
    });
});
