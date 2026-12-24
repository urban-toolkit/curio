/**
 * What a dashboard's page sends to start a viewer's run
 * (services/runs/dashboardRunsApi.ts), in the names the server's route reads
 * (`runs/viewer_routes.py`): the controls' values, what the page made of the
 * steps a run left to it, under that run's token, and the saved outputs whose
 * raster is to be made again.
 */
import { dashboardRunsApi, type StartNames } from "../../services/runs/dashboardRunsApi";

const DASH = "0f8c2a4e-3333-4333-8333-333333333333";
const VALUES = { param: { period: "Month" } };
const STARTED = { runId: "r1", token: "t1", joined: false, nodeIds: ["grid"] };

const originalFetch = global.fetch;
const mockFetch = jest.fn();

beforeEach(() => {
    mockFetch.mockReset().mockResolvedValue({ ok: true, status: 202, json: async () => STARTED });
    global.fetch = mockFetch as unknown as typeof fetch;
});

afterEach(() => {
    global.fetch = originalFetch;
});

const PAGE_MADE = { flood: "page-1" };

test.each<[string, StartNames | undefined, object, string | undefined]>([
    ["the controls' values alone", undefined, {}, undefined],
    [
        "what the page made of a run's steps, under that run's token",
        { token: "t0", browserOutputs: PAGE_MADE }, { browserOutputs: PAGE_MADE }, "t0",
    ],
    ["the outputs whose raster is to be made again, under no run's token", { again: ["saved"] }, { again: ["saved"] }, undefined],
    [
        "all of them, once the page made its part of such a run",
        { token: "t0", browserOutputs: PAGE_MADE, again: ["saved"] }, { browserOutputs: PAGE_MADE, again: ["saved"] }, "t0",
    ],
])("a start sends %s", async (_what, names, sent, token) => {
    const started = await (names ? dashboardRunsApi.start(DASH, VALUES, names) : dashboardRunsApi.start(DASH, VALUES));

    expect(started).toEqual(STARTED);
    expect(mockFetch).toHaveBeenCalledTimes(1);
    const [url, init] = mockFetch.mock.calls[0];
    expect(new URL(url, window.location.href).pathname).toBe(`/api/projects/${DASH}/dashboard/runs`);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ values: VALUES, ...sent });
    expect(init.headers["X-Curio-Run-Token"]).toBe(token);
});
