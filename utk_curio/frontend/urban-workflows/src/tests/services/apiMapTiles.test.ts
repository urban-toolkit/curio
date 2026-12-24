/**
 * `mintMapTiles` asks the server for a link to an output's map tiles, on the
 * route of the page it is on: a dashboard's page the dashboard's, with the
 * token of the viewer's run that made the output, and, for a raster an Autark
 * node handed on, the output that named it; a canvas its dataflow's, and one
 * with no dataflow yet a route of its own. The link opens the image to
 * whoever holds it, so the console never has it. An image that a tile service
 * holds is answered with that service's address, which the page takes as it is.
 */
import { mapTilesRoute, mintMapTiles } from "../../services/api";
import { setOpenDataflow } from "../../services/dataflowReads";
import { forgetDashboardRunFiles, rememberDashboardRunFiles } from "../../services/runs/dashboardRunFiles";
import { pageDashboard } from "../../utils/requestHeaders";

const FLOW = "0f8c2a4e-1111-4111-8111-111111111111";
const DASH = "0f8c2a4e-2222-4222-8222-222222222222";
const TEMPLATE = `/api/projects/${FLOW}/map-tiles/{z}/{x}/{y}?t=signed-token`;
const LINK = {
    urlTemplate: TEMPLATE,
    bounds: [-87.7, 41.8, -87.6, 41.9],
    minZoom: 0,
    maxZoom: 15,
    tileSize: 256,
    attribution: "A city, 2024",
    expiresIn: 28800,
};

const originalFetch = global.fetch;
let asked: Array<{ url: string; method?: string; headers: Record<string, string>; body: unknown; signal: unknown }>;
let answer: { status: number; body?: unknown; text?: string } | "no answer";

function onPage(path: string) {
    window.history.pushState({}, "", path);
}

beforeEach(() => {
    asked = [];
    answer = { status: 200, body: LINK };
    onPage("/dataflow/new");
    localStorage.clear();
    forgetDashboardRunFiles();
    setOpenDataflow(null);
    global.fetch = jest.fn(async (url: string, init: any) => {
        asked.push({
            url: String(url), method: init.method, headers: { ...init.headers }, body: JSON.parse(init.body), signal: init.signal,
        });
        if (answer === "no answer") throw new TypeError("Failed to fetch");
        const { status, body, text } = answer;
        return {
            ok: status >= 200 && status < 300,
            status,
            json: async () => {
                if (text !== undefined) throw new SyntaxError("Unexpected token <");
                return body;
            },
        };
    }) as unknown as typeof fetch;
});

afterEach(() => {
    delete (window as any).__CURIO_BACKEND_URL__;
    global.fetch = originalFetch;
    forgetDashboardRunFiles();
    setOpenDataflow(null);
    onPage("/");
});

describe("the page picks the route", () => {
    it("asks a canvas's dataflow, with the output and its part", async () => {
        onPage(`/dataflow/${FLOW}`);
        setOpenDataflow(FLOW);
        await mintMapTiles("art-1", { part: 2 });
        expect(asked).toHaveLength(1);
        expect(asked[0].url).toBe(`/api/projects/${FLOW}/map-tiles`);
        expect(asked[0].method).toBe("POST");
        expect(asked[0].body).toEqual({ fileName: "art-1", part: 2 });
        expect(asked[0].headers["Content-Type"]).toBe("application/json");
    });

    it("asks the route of a canvas with no dataflow yet", async () => {
        await mintMapTiles("art-1", { part: null });
        expect(asked[0].url).toBe("/api/map-tiles");
        expect(asked[0].body).toEqual({ fileName: "art-1", part: null });
    });

    it("asks the dashboard on its page for a card's saved output, though its dataflow is open too", async () => {
        onPage(`/dashboard/${DASH}`);
        setOpenDataflow(DASH);
        await mintMapTiles("art-1", { part: null });
        expect(asked[0].url).toBe(`/api/projects/${DASH}/dashboard/map-tiles`);
        expect(asked[0].headers).not.toHaveProperty("X-Curio-Run-Token");
    });

    it("sends the token of the viewer's run that made the output, and no other output's", async () => {
        onPage(`/dashboard/${DASH}`);
        rememberDashboardRunFiles(DASH, "run-token", ["art-1"]);
        await mintMapTiles("art-1", { part: null });
        await mintMapTiles("art-2", { part: null });
        expect(asked.map(({ url }) => url)).toEqual([
            `/api/projects/${DASH}/dashboard/map-tiles`,
            `/api/projects/${DASH}/dashboard/map-tiles`,
        ]);
        expect(asked[0].headers["X-Curio-Run-Token"]).toBe("run-token");
        expect(asked[1].headers).not.toHaveProperty("X-Curio-Run-Token");
    });

    it("says which output named a raster an Autark node handed on, with the token of the run that made either", async () => {
        onPage(`/dashboard/${DASH}`);
        rememberDashboardRunFiles(DASH, "run-token", ["handed-on", "made"]);
        await mintMapTiles("pair", { part: 1, namedBy: "handed-on" });
        await mintMapTiles("pair", { part: 1, namedBy: "saved" });
        await mintMapTiles("made", { part: null, namedBy: "saved" });
        await mintMapTiles("pair", { part: 1 });
        expect(asked.map(({ url }) => url)).toEqual(Array(4).fill(`/api/projects/${DASH}/dashboard/map-tiles`));
        expect(asked.map(({ body }) => body)).toStrictEqual([
            { fileName: "pair", part: 1, namedBy: "handed-on" },
            { fileName: "pair", part: 1, namedBy: "saved" },
            { fileName: "made", part: null, namedBy: "saved" },
            { fileName: "pair", part: 1 },
        ]);
        expect(asked.map(({ headers }) => headers["X-Curio-Run-Token"]))
            .toEqual(["run-token", undefined, "run-token", undefined]);
    });

    it("asks the canvas's dataflow once the dashboard's page opened it, but for what a viewer's run made", () => {
        onPage(`/dashboard/${DASH}`);
        setOpenDataflow(DASH);
        rememberDashboardRunFiles(DASH, "run-token", ["art-2"]);
        expect(pageDashboard()).toBe(DASH);
        expect(mapTilesRoute("art-1")).toBe(`/api/projects/${DASH}/dashboard/map-tiles`);
        onPage(`/dataflow/${DASH}`);
        expect(pageDashboard()).toBeNull();
        expect(mapTilesRoute("art-1")).toBe(`/api/projects/${DASH}/map-tiles`);
        expect(mapTilesRoute("art-2")).toBe(`/api/projects/${DASH}/dashboard/map-tiles`);
    });

    it("names the page's dataflow and hands the request the signal it was given", async () => {
        onPage(`/dataflow/${FLOW}`);
        setOpenDataflow(FLOW);
        const { signal } = new AbortController();
        await mintMapTiles("art-1", { part: null, signal });
        expect(asked[0].headers["X-Curio-Dataflow"]).toBe(FLOW);
        expect(asked[0].signal).toBe(signal);
    });
});

describe("the answer", () => {
    it("is the link, as the server gave it", async () => {
        expect(await mintMapTiles("art-1", { part: null })).toEqual({ state: "ready", ...LINK });
        answer = { status: 200, body: { ...LINK, attribution: null } };
        expect(await mintMapTiles("art-1", { part: null })).toEqual({ state: "ready", ...LINK, attribution: null });
    });

    it("has the server's address in front of its own link, and nothing in front of a tile service's", async () => {
        (window as any).__CURIO_BACKEND_URL__ = "https://curio.example.test/app/api";
        expect(await mintMapTiles("art-1", { part: null })).toEqual({
            state: "ready", ...LINK, urlTemplate: `https://curio.example.test/app/api${TEMPLATE}`,
        });
        const { expiresIn: _none, ...given } = LINK;
        for (const urlTemplate of [
            "https://photos.example.test/2025/{z}/{x}/{reverseY}.v1.png?format=image%2Fpng&key=a+b",
            "https://photos.example.test/export?bbox={bbox-epsg-3857}&size=256,256&format=image%2Fpng",
        ]) {
            const service = { ...given, urlTemplate, fromService: true };
            answer = { status: 200, body: service };
            // Nor an end: the answer names none.
            expect(await mintMapTiles("art-1", { part: null })).toStrictEqual({ state: "ready", ...service });
        }
    });

    it("says the image is being prepared", async () => {
        answer = { status: 202, body: { state: "preparing" } };
        expect(await mintMapTiles("art-1", { part: null })).toEqual({ state: "preparing" });
    });

    it("is a refusal with the server's code and words", async () => {
        answer = { status: 422, body: { error: "not-a-raster", message: "it has no raster file" } };
        expect(await mintMapTiles("art-1", { part: null })).toEqual({
            state: "refused", status: 422, code: "not-a-raster", message: "it has no raster file",
        });
    });

    it("is a refusal with no words where the server gave none, never a rejection", async () => {
        answer = { status: 401, body: { error: "Authorization required." } };
        expect(await mintMapTiles("art-1", { part: null })).toMatchObject({ state: "refused", status: 401, message: null });
        answer = { status: 502, text: "<html>Bad gateway</html>" };
        expect(await mintMapTiles("art-1", { part: null })).toEqual({ state: "refused", status: 502, code: null, message: null });
        answer = "no answer";
        expect(await mintMapTiles("art-1", { part: null })).toEqual({ state: "refused", status: 0, code: null, message: null });
        answer = { status: 200, body: { state: "something else" } };
        expect(await mintMapTiles("art-1", { part: null })).toMatchObject({ state: "refused", status: 200 });
    });

    it("never reaches the console", async () => {
        const said: unknown[][] = [];
        const spies = (["log", "info", "warn", "error", "debug"] as const)
            .map((level) => jest.spyOn(console, level).mockImplementation((...args) => { said.push(args); }));
        try {
            await mintMapTiles("art-1", { part: null });
            answer = "no answer";
            await mintMapTiles("art-1", { part: null });
        } finally {
            spies.forEach((spy) => spy.mockRestore());
        }
        expect(said).toEqual([]);
    });
});
