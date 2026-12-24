/**
 * On a dashboard's page, a Python node's raster that an Autark node handed on
 * is asked of the dashboard's own route (`runs/viewer_routes.py`), which is
 * told the output that named it (`namedBy`), with the token of the viewer's
 * run that made that output. What the page carries and what a viewer's run
 * made come first, as for any raster. A raster the dashboard does not find is
 * then asked for where the reads of whoever is signed in go; any other answer
 * is the answer, and so is the dashboard's when the raster is not there
 * either, with the code of its reason. A canvas asks no dashboard.
 */
import { fetchRaster } from "../../services/api";
import { setOpenDataflow } from "../../services/dataflowReads";
import { forgetDashboardRunFiles, rememberDashboardRunFiles } from "../../services/runs/dashboardRunFiles";
import { resetEmbeddedDashboardForTests } from "../../standalone/dashboardPayload";
import { clearToken, setToken } from "../../utils/authApi";

const DASH = "0f8c2a4e-2222-4222-8222-222222222222";
const HANDED_ON = { part: 1, maxCells: 10, maxSide: 5, namedBy: "handed-on" };
const QUERY = "fileName=tuple&maxCells=10&maxSide=5&part=1";
const OF_THE_DASHBOARD = `/api/projects/${DASH}/dashboard/outputs/raster?${QUERY}&namedBy=handed-on`;
const OF_ITS_DATAFLOW = `/api/projects/${DASH}/outputs/raster?${QUERY}`;
const META = { width: 1, height: 1 };

const originalFetch = global.fetch;
let asked: Array<{ url: string; headers: Record<string, string> }>;
/** What the dashboard's route answers, and every other route, which has the raster unless a test says not. */
let dashboardAnswers: { status: number; body?: unknown };
let othersAnswer: { status: number; body?: unknown };

function onPage(path: string) {
    window.history.pushState({}, "", path);
}

function serve(payload: unknown) {
    const el = document.createElement("script");
    el.id = "curio-dashboard-payload";
    el.type = "application/json";
    el.textContent = JSON.stringify(payload);
    document.body.appendChild(el);
    resetEmbeddedDashboardForTests();
}

const urls = () => asked.map(({ url }) => url);

beforeEach(() => {
    document.body.innerHTML = "";
    resetEmbeddedDashboardForTests();
    forgetDashboardRunFiles();
    clearToken();
    onPage(`/dashboard/${DASH}`);
    setOpenDataflow(DASH);
    asked = [];
    dashboardAnswers = { status: 200 };
    othersAnswer = { status: 200, body: null };
    global.fetch = jest.fn(async (url: string, init?: { headers?: Record<string, string> }) => {
        asked.push({ url: String(url), headers: { ...(init?.headers ?? {}) } });
        const { status, body } = String(url).includes("/dashboard/") ? dashboardAnswers : othersAnswer;
        return {
            ok: status === 200,
            status,
            headers: {
                get: (name: string) => (status === 200 && name === "X-Curio-Raster" ? JSON.stringify(META) : null),
            },
            json: async () => body,
            arrayBuffer: async () => new ArrayBuffer(4),
        };
    }) as unknown as typeof fetch;
});

afterEach(() => {
    global.fetch = originalFetch;
    forgetDashboardRunFiles();
    setOpenDataflow(null);
    clearToken();
    document.body.innerHTML = "";
    resetEmbeddedDashboardForTests();
    onPage("/");
});

describe("a raster an Autark node handed on, on a dashboard's page", () => {
    it("is asked of the dashboard with the output that named it, for a visitor who is not signed in", async () => {
        expect(await fetchRaster("tuple", HANDED_ON)).toMatchObject({ ok: true, meta: META });
        expect(urls()).toEqual([OF_THE_DASHBOARD]);
        expect(asked[0].headers).not.toHaveProperty("Authorization");
        expect(asked[0].headers).not.toHaveProperty("X-Curio-Run-Token");
    });

    it("is asked of the dashboard first for someone signed in", async () => {
        setToken("an-editors");
        expect(await fetchRaster("tuple", HANDED_ON)).toMatchObject({ ok: true, meta: META });
        expect(urls()).toEqual([OF_THE_DASHBOARD]);
        expect(asked[0].headers.Authorization).toBe("Bearer an-editors");
    });

    it("goes with the token of the viewer's run that made the output that named it", async () => {
        rememberDashboardRunFiles(DASH, "run-token", ["handed-on"]);
        await fetchRaster("tuple", HANDED_ON);
        expect(urls()).toEqual([OF_THE_DASHBOARD]);
        expect(asked[0].headers["X-Curio-Run-Token"]).toBe("run-token");
    });

    it("not found there, is refused in the dashboard's words to a visitor who is not signed in", async () => {
        dashboardAnswers = { status: 404, body: { error: "not-found", message: "no card of this dashboard reads it" } };
        expect(await fetchRaster("tuple", HANDED_ON)).toEqual({
            ok: false, status: 404, meta: undefined, code: "not-found", message: "no card of this dashboard reads it",
        });
        expect(urls()).toEqual([OF_THE_DASHBOARD]);
    });

    it("not found there, is asked of the dataflow for someone signed in", async () => {
        setToken("an-editors");
        dashboardAnswers = { status: 404, body: { error: "not-found", message: "no card of this dashboard reads it" } };
        expect(await fetchRaster("tuple", HANDED_ON)).toMatchObject({ ok: true, meta: META });
        expect(urls()).toEqual([OF_THE_DASHBOARD, OF_ITS_DATAFLOW]);
        expect(asked[1].headers.Authorization).toBe("Bearer an-editors");
    });

    it("found in neither, is refused to someone signed in as the dashboard refused it, which says that it is gone", async () => {
        setToken("an-editors");
        dashboardAnswers = { status: 404, body: { error: "gone", message: "this dataflow no longer has it" } };
        othersAnswer = { status: 404, body: { error: "not-found", message: "no such output" } };
        expect(await fetchRaster("tuple", HANDED_ON)).toEqual({
            ok: false, status: 404, meta: undefined, code: "gone", message: "this dataflow no longer has it",
        });
        expect(urls()).toEqual([OF_THE_DASHBOARD, OF_ITS_DATAFLOW]);
    });

    it("not found there, is refused in the dataflow's words to someone signed in when it cannot read it now", async () => {
        setToken("an-editors");
        dashboardAnswers = { status: 404, body: { error: "gone", message: "this dataflow no longer has it" } };
        othersAnswer = { status: 503, body: { error: "unavailable", message: "the sandbox did not answer" } };
        expect(await fetchRaster("tuple", HANDED_ON)).toEqual({
            ok: false, status: 503, meta: undefined, code: "unavailable", message: "the sandbox did not answer",
        });
    });

    it.each([413, 422, 503])("is asked for once when the dashboard answers %s, whoever asks", async (status) => {
        setToken("an-editors");
        dashboardAnswers = { status, body: { message: "the dashboard's words", meta: META } };
        expect(await fetchRaster("tuple", HANDED_ON)).toEqual({
            ok: false, status, meta: META, message: "the dashboard's words",
        });
        expect(urls()).toEqual([OF_THE_DASHBOARD]);
    });
});

describe("guards: where a raster is read as before", () => {
    it("the page carries the answer", async () => {
        serve({
            meta: {}, spec: {}, outputs: {},
            rasters: [{ filename: "tuple", part: 1, status: 413, meta: META, message: "carried by the page" }],
        });
        expect(await fetchRaster("tuple", HANDED_ON)).toMatchObject({ status: 413, message: "carried by the page" });
        expect(asked).toEqual([]);
    });

    it("a viewer's run made it", async () => {
        rememberDashboardRunFiles(DASH, "run-token", ["tuple"]);
        await fetchRaster("tuple", HANDED_ON);
        expect(urls()).toEqual([`/api/projects/${DASH}/dashboard/outputs/raster?${QUERY}`]);
        expect(asked[0].headers["X-Curio-Run-Token"]).toBe("run-token");
    });

    it("its own output brought it, or the page is a canvas", async () => {
        const { namedBy: _none, ...itsOwn } = HANDED_ON;
        await fetchRaster("tuple", itsOwn);
        onPage(`/dataflow/${DASH}`);
        await fetchRaster("tuple", HANDED_ON);
        expect(urls()).toEqual([OF_ITS_DATAFLOW, OF_ITS_DATAFLOW]);
    });
});
