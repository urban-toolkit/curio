/**
 * Every request a page sends the backend names the dataflow the page shows,
 * in the `X-Curio-Dataflow` header (`utils/requestHeaders.ts`). With several
 * backend processes (`curio.py start --backend-processes N`), the router
 * sends each request to the process that owns that dataflow
 * (`cli/backend_group.py`), a request whose path names no dataflow too: a
 * run's `/api/runs/<run>`, `/processPythonCode`, `/storeOutput`,
 * `/nodeRuntime` and the outputs' reads.
 *
 * The dataflow is the one the page's route names: the canvas's
 * (`/dataflow/<id>`) or the dashboard's (`/dashboard/<id>`), under the app's
 * base path too, and the route's even while the canvas still holds the
 * dataflow before it. On `/dataflow/new` it is the id a new dataflow gets on
 * its first save, the one its reads are on (`services/dataflowReads.ts`). Any
 * other page, the projects, a catalog or the monitor, names none. A request
 * that names its dataflow itself, in its body or its query, names that one.
 *
 * A hosted guest's canvas of an example names the guest's own copy of it once
 * the canvas's load of the example answers with the copy's id (`copy_id`,
 * `nameDataflow`): every request, one that names the example itself among
 * them, and its room's socket's query. The server keeps each copy on the
 * backend process its own id names, so the guests of one example spread over
 * the processes. Its socket waits for the answer
 * (`providers/collabSocketNamesDataflow.test.tsx`).
 *
 * Everyone opens the same dataflows of Curio's, and the server keeps nothing
 * live for an account on one. So the canvas of one names an id of the page's
 * own, which any process answers: an account's for as long as it shows it, a
 * hosted guest's until its load names the guest's copy.
 *
 * The guest's dashboard of the example names the copy the same way, once its
 * load, or the data its page was served with, names it: its viewer's runs,
 * their streams and what the page sends them are the copy's process's. Paths
 * keep the example's id.
 *
 * The helper is loaded in each test, so a checkout without it fails each test
 * on its own.
 */
import fs from "fs";
import path from "path";

import { apiFetch } from "../../utils/authApi";
import { postSseStream } from "../../utils/sseStream";
import { runNodeOnBackend } from "../../utils/nodeRunRequest";
import { fetchData, fetchPreviewData, fetchRaster, storeOutput } from "../../services/api";
import { setOpenDataflow } from "../../services/dataflowReads";
import { fetchOutputFile } from "../../services/outputFiles";
import { reportNodeRuntime, resetNodeRuntimeReports } from "../../services/nodeRuntimeReport";
import { datasetCatalogApi } from "../../services/datasetCatalog/datasetCatalogApi";
import { forgetDashboardRunFiles, rememberDashboardRunFiles } from "../../services/runs/dashboardRunFiles";
import { dashboardRunsApi } from "../../services/runs/dashboardRunsApi";
import { runsApi } from "../../services/runs/runsApi";
import useStarters from "../../providers/starters";

const HEADER = "X-Curio-Dataflow";
const A = "11111111-2222-4333-8444-555555555555";
const B = "66666666-7777-4888-9999-000000000000";
const NEW = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee";
/** A hosted guest's own copy of A, as the canvas's load of A answers it. */
const COPY = "99999999-8888-5777-a666-555555555555";

/** The helper, loaded when a test asks for it. */
const helper = (): any => require("../../utils/requestHeaders");

/** The file the frontend and the router share the header's name in. */
const route = (): { header: string; query: string } =>
  JSON.parse(fs.readFileSync(path.resolve(__dirname, "../../contracts/dataflowRoute.json"), "utf8"));

/** Put the page at *where*, as the router's navigation does. */
const at = (where: string) => window.history.replaceState(null, "", where);

function servedUnder(base: string) {
  const element = document.createElement("base");
  element.setAttribute("href", base);
  document.head.appendChild(element);
}

afterEach(() => {
  at("/");
  setOpenDataflow(null);
  // What a load named, which a page that starts knows nothing of.
  helper().resetDataflowNames?.();
  document.querySelectorAll("base").forEach((element) => element.remove());
});

describe("the dataflow a page names", () => {
  test("the header is the file's, which the router reads, and so is the socket's query", () => {
    expect(helper().DATAFLOW_HEADER).toBe(route().header);
    expect(helper().DATAFLOW_QUERY).toBe(route().query);
    expect(route().header).toBe(HEADER);
  });

  test("the canvas names the dataflow its route opens", () => {
    at(`/dataflow/${A}`);

    expect(helper().pageDataflow()).toBe(A);
    expect(helper().requestHeaders("tok")).toEqual({ Authorization: "Bearer tok", [HEADER]: A });
  });

  test("the dashboard names its dataflow", () => {
    at(`/dashboard/${A}`);

    expect(helper().requestHeaders("tok")).toEqual({ Authorization: "Bearer tok", [HEADER]: A });
  });

  test("a page served under a base path names the dataflow its route opens", () => {
    servedUnder("/app-dev/");
    at(`/app-dev/dataflow/${A}`);
    expect(helper().pageDataflow()).toBe(A);

    at(`/app-dev/dashboard/${B}`);
    expect(helper().pageDataflow()).toBe(B);
  });

  test("the canvas names the route's dataflow while it still holds the one before it", () => {
    setOpenDataflow(B);
    at(`/dataflow/${A}`);

    expect(helper().pageDataflow()).toBe(A);
  });

  test("a new dataflow names none until its first save, then the id it got", () => {
    at("/dataflow/new");
    expect(helper().pageDataflow()).toBeNull();
    expect(helper().requestHeaders("tok")).toEqual({ Authorization: "Bearer tok" });

    // What the first save's answer sets, as ProjectLoader does on a reload.
    setOpenDataflow(NEW);
    expect(helper().requestHeaders("tok")).toEqual({ Authorization: "Bearer tok", [HEADER]: NEW });

    // The canvas with no id in its route is the same new dataflow.
    at("/dataflow");
    expect(helper().pageDataflow()).toBe(NEW);
  });

  test.each([
    "/projects",
    "/catalog/data",
    `/catalog/scenarios/${A}/s1`,
    "/monitor",
    "/settings/keys",
    "/auth/signin",
    "/",
  ])("%s names no dataflow, even right after a canvas closed", (where) => {
    // The canvas that closed last opened A; nothing on this page is about it.
    setOpenDataflow(A);
    at(where);

    expect(helper().pageDataflow()).toBeNull();
    expect(helper().requestHeaders("tok")).toEqual({ Authorization: "Bearer tok" });
  });

  test("a request that names its dataflow names that one, on any page", () => {
    at("/projects");
    expect(helper().requestHeaders("tok", {}, A)).toEqual({ Authorization: "Bearer tok", [HEADER]: A });

    at(`/dataflow/${B}`);
    expect(helper().requestHeaders("tok", {}, A)[HEADER]).toBe(A);
    // A request that names none names the page's.
    expect(helper().requestHeaders("tok", {}, null)[HEADER]).toBe(B);
  });

  test("with no sign-in a request names the dataflow alone, and on a page with none, nothing", () => {
    at(`/dashboard/${A}`);
    expect(helper().requestHeaders(undefined)).toEqual({ [HEADER]: A });

    at("/projects");
    expect(helper().requestHeaders(null)).toEqual({});
  });

  test("a request keeps the headers of its own", () => {
    at(`/dataflow/${A}`);

    expect(helper().requestHeaders("tok", { "Content-Type": "application/json", "X-Curio-Run-Token": "t1" })).toEqual({
      "Content-Type": "application/json",
      "X-Curio-Run-Token": "t1",
      Authorization: "Bearer tok",
      [HEADER]: A,
    });
  });
});

describe("a hosted guest's canvas names its own copy", () => {
  test("once its load answers with the copy, every request and the socket name the copy", () => {
    at(`/dataflow/${A}`);
    // ProjectLoader starts the load: its reads name the example, and the
    // room's socket waits for its answer.
    helper().awaitDataflowName(A);
    expect(helper().dataflowNameKnown(A)).toBe(false);
    expect(helper().requestHeaders("tok")[HEADER]).toBe(A);

    // The load's answer names the guest's own copy (`copy_id`).
    helper().nameDataflow(A, COPY);

    expect(helper().dataflowNameKnown(A)).toBe(true);
    expect(helper().requestHeaders("tok")).toEqual({ Authorization: "Bearer tok", [HEADER]: COPY });
    expect(helper().socketQuery(A)).toEqual({ dataflow: COPY });
    // A request that names the example itself, a node's outcome or an import
    // for it, names the copy too; one of another dataflow names that one.
    expect(helper().requestHeaders("tok", {}, A)[HEADER]).toBe(COPY);
    expect(helper().requestHeaders("tok", {}, B)[HEADER]).toBe(B);
    expect(helper().socketQuery(B)).toEqual({ dataflow: B });
  });

  test("an account's load, or one from the link, names the dataflow itself", () => {
    at(`/dataflow/${A}`);
    helper().awaitDataflowName(A);

    helper().nameDataflow(A, null);

    expect(helper().dataflowNameKnown(A)).toBe(true);
    expect(helper().requestHeaders("tok")[HEADER]).toBe(A);
    expect(helper().socketQuery(A)).toEqual({ dataflow: A });
  });

  test("a load that ends naming nothing lets the socket go on, by what the page knew", () => {
    at(`/dataflow/${A}`);
    helper().nameDataflow(A, COPY);
    // The canvas loads it again, and that load fails or the page leaves it.
    helper().awaitDataflowName(A);
    expect(helper().requestHeaders("tok")[HEADER]).toBe(COPY);

    helper().releaseDataflowName(A);

    expect(helper().dataflowNameKnown(A)).toBe(true);
    expect(helper().socketQuery(A)).toEqual({ dataflow: COPY });
  });

  test("only the dataflow whose load is in flight waits", () => {
    at(`/dataflow/${B}`);
    helper().awaitDataflowName(A);
    helper().awaitDataflowName(B);

    expect([helper().dataflowNameKnown(A), helper().dataflowNameKnown(B)]).toEqual([true, false]);
    // A load of A that answers late keeps B waiting.
    helper().releaseDataflowName(A);
    expect(helper().dataflowNameKnown(B)).toBe(false);
  });

  test("every change to the names is heard, and a listener that leaves hears no more", () => {
    const heard = jest.fn();
    const leave = helper().subscribeDataflowNames(heard);

    helper().awaitDataflowName(A);
    helper().nameDataflow(A, COPY);
    leave();
    helper().nameDataflow(A, null);

    expect(heard).toHaveBeenCalledTimes(2);
  });

  test("the dashboard of the example names the guest's own copy, as its canvas does", () => {
    // The dashboard's load answered with the guest's copy, or its page was
    // served with it (`copy_id`): its runs are the copy's process's.
    helper().nameDataflow(A, COPY);
    at(`/dashboard/${A}`);

    expect(helper().requestHeaders("tok")[HEADER]).toBe(COPY);
    expect(helper().requestHeaders("tok", {}, A)[HEADER]).toBe(COPY);
    // A request of another dataflow names that one.
    expect(helper().requestHeaders("tok", {}, B)[HEADER]).toBe(B);

    // Under the app's base path too.
    servedUnder("/app-dev/");
    at(`/app-dev/dashboard/${A}`);
    expect(helper().requestHeaders("tok")[HEADER]).toBe(COPY);

    // A dashboard whose load named no copy names its dataflow.
    helper().nameDataflow(A, null);
    expect(helper().requestHeaders("tok")[HEADER]).toBe(A);
  });

  test("another page names none, even after a guest's canvas named its copy", () => {
    helper().nameDataflow(A, COPY);
    setOpenDataflow(A);
    at("/projects");

    expect(helper().requestHeaders("tok")).toEqual({ Authorization: "Bearer tok" });
  });
});

describe("the canvas of one of Curio's dataflows names an id of the page's own", () => {
  /** A dataflow Curio ships: its id is made from its file's name. */
  const CURIOS = "0b1c2d3e-4f50-5a6b-8c7d-9e0f1a2b3c4d";
  const named = (dataflow?: string) => helper().requestHeaders("tok", {}, dataflow)[HEADER];

  test("an account's, from its load on", () => {
    at(`/dataflow/${CURIOS}`);
    helper().awaitDataflowName(CURIOS);
    const own = named();
    expect(own).toMatch(/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/);
    expect(own).not.toBe(CURIOS);

    // The load's answer: one of Curio's, which has no room for an account.
    helper().nameDataflow(CURIOS, null, false);

    expect(named()).toBe(own);
    // A request that names the dataflow itself too, and one of another names that one.
    expect(named(CURIOS)).toBe(own);
    expect(named(B)).toBe(B);
  });

  test("a hosted guest's, until its load names the guest's copy", () => {
    at(`/dataflow/${CURIOS}`);
    helper().awaitDataflowName(CURIOS);
    expect(named()).not.toBe(CURIOS);

    helper().nameDataflow(CURIOS, COPY);

    expect(named()).toBe(COPY);
  });

  test("one of the account's own with such an id, as the examples it got at sign-up have, names itself once it is told", () => {
    at(`/dataflow/${CURIOS}`);
    helper().awaitDataflowName(CURIOS);
    expect(named()).not.toBe(CURIOS);

    helper().nameDataflow(CURIOS, null);

    expect(named()).toBe(CURIOS);
  });

  test("each page makes its own, so many that open one at once spread over the processes", () => {
    at(`/dataflow/${CURIOS}`);
    const made = ["1a", "2b"].map((lead) => `${lead}000000-0000-4000-8000-000000000000`);
    const own = made.map((id) => {
      let name = "";
      jest.isolateModules(() => {
        jest.doMock("uuid", () => ({ v4: () => id }));
        const page = helper();
        page.nameDataflow(CURIOS, null, false);
        name = page.requestHeaders("tok")[HEADER];
      });
      return name;
    });
    jest.dontMock("uuid");
    expect(own).toEqual(made);
  });

  test("its dashboard names the dataflow, whose process keeps its viewer's runs", () => {
    at(`/dashboard/${CURIOS}`);
    helper().awaitDataflowName(CURIOS);
    expect(named()).toBe(CURIOS);

    helper().nameDataflow(CURIOS, null, false);

    expect(named()).toBe(CURIOS);
  });

  test("the canvas of another dataflow that asks for something of it names it", () => {
    // A scenario of Curio's dragged into the account's own dataflow.
    helper().nameDataflow(CURIOS, null, false);
    at(`/dataflow/${B}`);

    expect(named(CURIOS)).toBe(CURIOS);
  });
});

describe("what each client sends", () => {
  const originalFetch = global.fetch;
  let asked: { url: string; headers: Record<string, string> }[] = [];

  function answer(url: string) {
    const body = url.includes("/storeOutput")
      ? { output: { path: "art-2", dataType: "dataframe" } }
      : url.includes("/starters") ? [] : { dataType: "str", data: "Month" };
    return {
      ok: true,
      status: 200,
      headers: { get: () => null, forEach: () => {} },
      json: async () => body,
      text: async () => "",
      blob: async () => new Blob(["x"]),
      arrayBuffer: async () => new ArrayBuffer(4),
      body: { getReader: () => ({ read: async () => ({ done: true, value: undefined }) }) },
    };
  }

  beforeEach(() => {
    asked = [];
    resetNodeRuntimeReports();
    forgetDashboardRunFiles();
    document.cookie = "session_token=tok; path=/";
    global.fetch = jest.fn(async (url: string, init?: { headers?: Record<string, string> }) => {
      asked.push({ url: String(url), headers: { ...(init?.headers ?? {}) } });
      return answer(String(url));
    }) as unknown as typeof fetch;
    // The canvas of A, which ProjectLoader opened.
    at(`/dataflow/${A}`);
    setOpenDataflow(A);
  });

  afterEach(() => {
    global.fetch = originalFetch;
    forgetDashboardRunFiles();
    document.cookie = "session_token=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  });

  const clients: Array<[string, () => Promise<unknown>]> = [
    ["a run's state (apiFetch)", () => apiFetch("/api/runs/r1")],
    ["a run's stream (postSseStream)", () => postSseStream("/api/runs/r1/stream", null, () => {}, undefined, "GET")],
    ["a node's run (runNodeOnBackend)", () => new Promise((settle) =>
      runNodeOnBackend("/processPythonCode", { code: "return 1" }, "n1", settle, settle))],
    ["rows kept as an output (storeOutput)", () => storeOutput("n1", { dataType: "dataframe", data: {} })],
    ["an output's read (fetchData)", () => fetchData("art-1")],
    ["an output's preview (fetchPreviewData)", () => fetchPreviewData("art-1")],
    ["a raster (fetchRaster)", () => fetchRaster("art-1", { maxCells: 10, maxSide: 5 })],
    ["an output's file (fetchOutputFile)", () => fetchOutputFile("art-1")],
    ["a node's outcome (reportNodeRuntime)", () => reportNodeRuntime({ dataflowId: A, nodeId: "n1", status: "ok" })],
    ["the starters (useStarters)", () => useStarters()],
    ["a dataset's import (importDataset)", () =>
      datasetCatalogApi.importDataset(new File(["a,b\n1,2\n"], "rows.csv"), { dataflowId: A })],
  ];

  test.each(clients)("%s names the page's dataflow, with the sign-in", async (_what, send) => {
    await send();

    expect(asked.length).toBeGreaterThan(0);
    for (const { url, headers } of asked) {
      expect({ url, named: headers[HEADER], signedIn: headers.Authorization }).toEqual({
        url, named: A, signedIn: "Bearer tok",
      });
    }
  });

  test.each(clients)("%s names a hosted guest's own copy once the canvas's load named it", async (_what, send) => {
    // The canvas of the example A, whose load answered with the guest's copy.
    helper().nameDataflow(A, COPY);

    await send();

    expect(asked.length).toBeGreaterThan(0);
    for (const { url, headers } of asked) {
      expect({ url, named: headers[HEADER], signedIn: headers.Authorization }).toEqual({
        url, named: COPY, signedIn: "Bearer tok",
      });
    }
  });

  /** What a dashboard's page sends of a viewer's run (`useDashboardRun`). */
  const dashboardClients: Array<[string, () => Promise<unknown>]> = [
    ["a viewer's run (dashboardRunsApi.start)", () => dashboardRunsApi.start(A, {})],
    ["the start that goes on from the page's steps (dashboardRunsApi.start)", () =>
      dashboardRunsApi.start(A, {}, { token: "t1", browserOutputs: { n1: "page-1" } })],
    ["the run's stream (dashboardRunsApi.follow)", () => dashboardRunsApi.follow(A, "r1", "t1", () => {})],
    ["what the page made of a step (dashboardRunsApi.keepStep)", () =>
      dashboardRunsApi.keepStep(A, "r1", "t1", "n1", { dataType: "outputs", data: [] })],
    ["what the run made (fetchPreviewData)", () => {
      rememberDashboardRunFiles(A, "t1", ["art-1"]);
      return fetchPreviewData("art-1");
    }],
  ];

  test.each(dashboardClients)(
    "%s names a hosted guest's own copy once the dashboard's load named it, its path the example",
    async (_what, send) => {
      // The guest's dashboard of the example A, whose load answered with the
      // guest's copy, or whose page was served with it.
      at(`/dashboard/${A}`);
      helper().nameDataflow(A, COPY);

      await send();

      expect(asked.length).toBeGreaterThan(0);
      for (const { url, headers } of asked) {
        const path = new URL(url, "http://backend").pathname;
        expect({ path, named: headers[HEADER] }).toEqual({
          path: expect.stringMatching(new RegExp(`^/api/projects/${A}/dashboard/`)),
          named: COPY,
        });
      }
    },
  );

  test("a dashboard viewer's read names the dashboard's dataflow beside its run's token", async () => {
    at(`/dashboard/${A}`);
    rememberDashboardRunFiles(A, "t1", ["art-1"]);

    await fetchPreviewData("art-1");

    expect(asked).toHaveLength(1);
    expect(asked[0].url).toContain(`/api/projects/${A}/dashboard/outputs/get-preview`);
    expect(asked[0].headers).toMatchObject({ "X-Curio-Run-Token": "t1", [HEADER]: A });
  });

  test("a node's outcome sent as its canvas closes names its own dataflow", async () => {
    at("/projects");
    setOpenDataflow(null);

    await reportNodeRuntime({ dataflowId: A, nodeId: "n2", status: "error", message: "boom" });

    expect(asked).toHaveLength(1);
    expect(asked[0].headers[HEADER]).toBe(A);
  });

  test("a run of another dataflow names that one, and so do its list and its stream", async () => {
    // A scenario drop runs its context in the scenario's own project, B, from
    // the canvas of A (components/scenarios/useScenarioDrop.ts), and follows
    // that run to its end.
    await runsApi.start(B, { targets: ["n1"] });
    await runsApi.listForProject(B);
    await runsApi.follow("r1", () => {}, undefined, B);
    // A run the page's own canvas follows names the page's.
    await runsApi.follow("r2", () => {});

    expect(asked.map(({ url, headers }) => [new URL(url, "http://backend").pathname, headers[HEADER]])).toEqual([
      [`/api/projects/${B}/runs`, B],
      [`/api/projects/${B}/runs`, B],
      ["/api/runs/r1/stream", B],
      ["/api/runs/r2/stream", A],
    ]);
  });

  test("the same client on a page with no dataflow names none", async () => {
    await apiFetch("/api/runs/r1");
    at("/projects");
    setOpenDataflow(null);
    await apiFetch("/api/projects");

    expect(asked.map(({ headers }) => [headers.Authorization, headers[HEADER]])).toEqual([
      ["Bearer tok", A],
      ["Bearer tok", undefined],
    ]);
  });
});
