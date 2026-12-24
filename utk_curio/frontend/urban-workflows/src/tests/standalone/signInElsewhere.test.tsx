/**
 * A dashboard's page after another tab of the browser signs in or out
 * (`standalone/signInElsewhere.ts`).
 *
 * The server refuses a start whose page was opened under another sign-in, with
 * the code `opened-as-another`. The page then loads again, for whoever is
 * signed in now, whichever of its starts that was, and says nothing meanwhile.
 * It does so once: the mark it leaves in the tab's session storage is there for
 * the page that comes, which says the server's words when it is refused again,
 * and goes once the server takes a start.
 *
 * A hosted guest's page goes on with the guest's sign-in whatever another tab
 * signs in to. When the guest comes back to it and the browser holds another
 * sign-in, or none, it asks whether its own still stands, and loads again when
 * that is over.
 */
import React from "react";
import { act, fireEvent, render, renderHook, waitFor } from "@testing-library/react";

/** Each time the page loaded its address again, and whether the browser would
 *  have asked first about the unsaved work the page holds. */
const mockLoadsAgain: { asked: boolean }[] = [];

/** Whether the page asks first as the browser closes it. */
function mockClosingAsks(): boolean {
  const closing = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(closing);
  return closing.defaultPrevented;
}

// jsdom loads no page. This tells the open page that it closes, as a browser
// does at a load, and leaves it open.
jest.mock("../../utils/pageLoad", () => ({
  loadPage: jest.fn(),
  reloadPage: () => {
    mockLoadsAgain.push({ asked: mockClosingAsks() });
  },
}));

/** Sends the page an event of the run it follows. */
let mockEmit: (event: object) => void = () => undefined;

// A start goes to the server the case stands in. The run it starts sends the
// events the case gives it, and never ends by itself.
jest.mock("../../services/runs/dashboardRunsApi", () => {
  const actual = jest.requireActual("../../services/runs/dashboardRunsApi");
  const follow = (_projectId: string, _runId: string, _token: string, onEvent: (event: object) => void) => {
    mockEmit = onEvent;
    return new Promise(() => undefined);
  };
  return { ...actual, dashboardRunsApi: { ...actual.dashboardRunsApi, follow } };
});

import { useDashboardRun } from "../../providers/flow/useDashboardRun";
import { useLeavePageGuard } from "../../providers/flow/useSaveState";
import { PageRouter } from "../../standalone/PageRouter";
import { resetEmbeddedDashboardForTests } from "../../standalone/dashboardPayload";
import { clearToken, getToken, setToken } from "../../utils/authApi";

const PAYLOAD_ID = "curio-dashboard-payload";
const originalFetch = global.fetch;

interface Answer {
  status: number;
  body?: object;
}

/** What the server answers the page's requests with, in turn. An error is a
 *  request that got no answer. */
function serverAnswers(...answers: (Answer | Error)[]) {
  global.fetch = jest.fn(async () => {
    const answer = answers.shift();
    if (!answer) throw new Error("the page asked the server for more than this case answers");
    if (answer instanceof Error) throw answer;
    return { ok: answer.status < 400, status: answer.status, json: async () => answer.body ?? {} };
  }) as unknown as typeof fetch;
}

/** Each request the page made: where to, and the sign-in it carried. */
const asked = () =>
  (global.fetch as unknown as jest.Mock).mock.calls.map(([url, init]) => [
    new URL(url, window.location.href).pathname,
    init.headers.Authorization,
  ]);

/** Time for the answers to what the page asked to reach it. */
const aMoment = () => new Promise<void>((resolve) => setTimeout(resolve, 0));

afterEach(() => {
  global.fetch = originalFetch;
  mockLoadsAgain.length = 0;
  window.sessionStorage.clear();
  document.getElementById(PAYLOAD_ID)?.remove();
  resetEmbeddedDashboardForTests();
  // A page with no data of its own takes the cookie away, whichever tab made it.
  clearToken();
});

describe("a start refused because the page was opened under another sign-in", () => {
  const ID = "11111111-2222-3333-4444-555555555555";
  const ANOTHER_ID = "66666666-7777-8888-9999-000000000000";
  const NODES: any[] = [
    { id: "grid", data: { nodeId: "grid", code: "return input_0", widgets: [] } },
    { id: "chart", data: { nodeId: "chart", dashboardPinned: true } },
  ];
  const EDGES = [{ id: "grid-chart", source: "grid", target: "chart" }];
  const SAVED_GRID = { nodeId: "grid", output: { path: "saved-grid", dataType: "str" } };

  const WORDS = "This page was opened under another sign-in. Load it again to go on.";
  const REFUSED = { status: 409, body: { error: WORDS, code: "opened-as-another" } };
  const RUN = { status: 202, body: { runId: "r1", token: "t1", joined: false, nodeIds: ["grid"] } };
  const NOTHING_TO_RUN = { status: 200, body: { runId: null, token: null, joined: false, nodeIds: [] } };

  /** The modules that draw the page, which each load of it has of its own. */
  const THIS_LOAD = { act, renderHook, useDashboardRun, useLeavePageGuard };

  /** The next load of the page in the tab. */
  function theNextLoad(): typeof THIS_LOAD {
    let load!: typeof THIS_LOAD;
    jest.isolateModules(() => {
      load = {
        // Without the clean-up after each test, which a test under way cannot add.
        ...require("@testing-library/react/pure"),
        ...require("../../providers/flow/useDashboardRun"),
        ...require("../../providers/flow/useSaveState"),
      };
    });
    return load;
  }

  /**
   * A dashboard whose chart reads Grid, open in the tab, with work a browser
   * would ask about as it closes. Without Grid's *saved* output it runs Grid by
   * itself as it opens.
   */
  async function openTheDashboard({ id = ID, saved = [SAVED_GRID], load = THIS_LOAD } = {}) {
    const showToast = jest.fn();
    const outputsRef: { current: any[] } = { current: [...saved] };
    // What the page makes of a step the run leaves to it.
    const playNodes = jest.fn((nodeIds: string[], hooks: any) => {
      for (const nodeId of nodeIds) {
        outputsRef.current.push({ nodeId, output: { path: `page-${nodeId}`, dataType: "dict" } });
        hooks.onNodeDone(nodeId, { failed: false });
      }
      hooks.onFinish();
      return true;
    });
    const reactFlow: any = {
      getNodes: () => NODES,
      getEdges: () => EDGES,
      getNode: (nodeId: string) => NODES.find((node) => node.id === nodeId),
    };
    const outcomes = { showOnNode: jest.fn(), showResult: jest.fn(), showSkipped: jest.fn() };
    const hook = load.renderHook(() => {
      load.useLeavePageGuard(null, true);
      return load.useDashboardRun({ enabled: true, reactFlow, outcomes, outputsRef, showToast, playNodes });
    });
    /** The page does *what*, and hears what the server answers to it. */
    const does = (what: () => unknown) =>
      load.act(async () => {
        what();
        await aMoment();
      });
    await does(() => hook.result.current.opened(id));
    return { hook, showToast, does };
  }
  type Page = Awaited<ReturnType<typeof openTheDashboard>>;

  /** The page stayed and says *words*, as after any start the server refuses. */
  function says(words: string, { hook, showToast }: Page) {
    expect(showToast.mock.calls).toEqual([[words, "error"]]);
    expect(hook.result.current.stopped).toBe(words);
    expect(hook.result.current.active).toBe(false);
  }

  /** Each start a page makes, refused. */
  const STARTS: [string, () => Promise<Page>][] = [
    ["its own as it opens", () => {
      serverAnswers(REFUSED);
      return openTheDashboard({ saved: [] });
    }],
    ["a changed control's", async () => {
      serverAnswers(REFUSED);
      const page = await openTheDashboard();
      await page.does(() => page.hook.result.current.start());
      return page;
    }],
    ["the one that goes on from a step the page ran", async () => {
      serverAnswers(RUN, REFUSED);
      const page = await openTheDashboard({ saved: [] });
      await page.does(() => {
        mockEmit({ kind: "step_finished", nodeId: "gpu", status: "browser" });
        mockEmit({ kind: "run_finished", status: "needs_canvas", ok: 1, failed: 0, skipped: 0, waiting: 1 });
      });
      return page;
    }],
    ["the one for a raster its map was told is gone", async () => {
      serverAnswers(REFUSED);
      const page = await openTheDashboard();
      await page.does(() => page.hook.result.current.drawn("chart", ["saved-grid"]));
      return page;
    }],
  ];

  test.each(STARTS)("%s: the page loads again, and says nothing meanwhile", async (_start, refused) => {
    const { hook, showToast } = await refused();

    await waitFor(() => expect(mockLoadsAgain).toEqual([{ asked: false }]));
    expect(showToast).not.toHaveBeenCalled();
    // Its tiles go on computing until the page that comes takes its place.
    expect(hook.result.current.stopped).toBeNull();
    expect(hook.result.current.active).toBe(true);
  });

  test("the page that comes says the server's words when it is refused again, and stays", async () => {
    serverAnswers(REFUSED, REFUSED);
    (await openTheDashboard({ saved: [] })).hook.unmount();
    expect(mockLoadsAgain).toHaveLength(1);

    const page = await openTheDashboard({ saved: [], load: theNextLoad() });
    page.hook.unmount();

    says(WORDS, page);
    expect(mockLoadsAgain).toHaveLength(1);
  });

  test.each([
    ["a run", RUN],
    ["nothing to run", NOTHING_TO_RUN],
  ])("once the server took a start, which had %s, a later refusal loads the page again", async (_had, taken) => {
    serverAnswers(REFUSED, taken, REFUSED);
    const opensAndGoes = async () => (await openTheDashboard({ saved: [] })).hook.unmount();

    await opensAndGoes();
    await opensAndGoes();
    expect(mockLoadsAgain).toHaveLength(1);

    await opensAndGoes();
    expect(mockLoadsAgain).toHaveLength(2);
  });

  test("another dashboard loads again in the same tab for a refusal of its own", async () => {
    serverAnswers(REFUSED, REFUSED);

    (await openTheDashboard({ saved: [] })).hook.unmount();
    (await openTheDashboard({ saved: [], id: ANOTHER_ID })).hook.unmount();

    expect(mockLoadsAgain).toHaveLength(2);
  });

  test("the page goes by the refusal's code, not its status, which is another backend process's own", async () => {
    const theirs = "Dataflow d1 belongs to backend process 1, and this is process 0 of 2.";
    serverAnswers({ status: 421, body: { ...REFUSED.body, process: theirs } });
    (await openTheDashboard({ saved: [] })).hook.unmount();
    expect(mockLoadsAgain).toHaveLength(1);

    // With no mark left, the missing code alone keeps the page.
    window.sessionStorage.clear();
    serverAnswers({ status: 421, body: { error: theirs } });
    says(theirs, await openTheDashboard({ saved: [] }));
    expect(mockLoadsAgain).toHaveLength(1);
  });

  test("a page whose browser keeps no mark says the server's words, and stays", async () => {
    const setItem = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("storage is blocked");
    });
    try {
      serverAnswers(REFUSED);

      says(WORDS, await openTheDashboard({ saved: [] }));

      expect(mockLoadsAgain).toEqual([]);
    } finally {
      setItem.mockRestore();
    }
  });
});

describe("a hosted guest's dashboard, as the guest comes back to it", () => {
  /** What the data of a hosted guest's own page says. */
  const A_GUEST = { hosted_guest: true, signed_out: false };

  /** A dashboard that holds work the browser would ask about as it closes. */
  function Dashboard() {
    useLeavePageGuard(null, true);
    return null;
  }

  /** Opens the page as the page server served it to *whom*, or a page with no data of its own. */
  function openServedTo(whom: object | null) {
    if (whom) {
      const element = document.createElement("script");
      element.id = PAYLOAD_ID;
      element.type = "application/json";
      element.textContent = JSON.stringify({ meta: {}, spec: {}, outputs: {}, ...whom });
      document.body.appendChild(element);
      resetEmbeddedDashboardForTests();
    }
    render(
      <PageRouter>
        <Dashboard />
      </PageRouter>,
    );
  }

  /** What another tab leaves in the browser, telling this page nothing: the
   *  sign-in *token*, or none once it signed out. */
  function anotherTabLeaves(token?: string) {
    document.cookie = token
      ? `session_token=${token}; path=/`
      : "session_token=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  }

  const theTabShows = () => fireEvent(document, new Event("visibilitychange"));
  const theWindowTakesTheFocus = () => fireEvent(window, new Event("focus"));
  const theGuestComesBack = () => {
    theTabShows();
    theWindowTakesTheFocus();
  };

  beforeEach(() => setToken("a-guests"));

  test.each([
    ["the tab shows again, another tab having signed in", () => anotherTabLeaves("an-accounts"), theTabShows],
    ["the window takes the focus, another tab having signed out", () => anotherTabLeaves(), theWindowTakesTheFocus],
  ])("loads again once the guest's sign-in is over: %s", async (_when, elsewhere, back) => {
    serverAnswers({ status: 401 });
    openServedTo(A_GUEST);
    elsewhere();

    back();

    await waitFor(() => expect(mockLoadsAgain).toEqual([{ asked: false }]));
    expect(asked()).toEqual([["/api/auth/me", "Bearer a-guests"]]);
  });

  test.each<[string, Answer | Error]>([
    ["still stands", { status: 200, body: { username: "guest", is_guest: true } }],
    ["cannot be told, the server failing", { status: 500 }],
    ["cannot be told, no answer coming", new TypeError("Failed to fetch")],
  ])("stays, with the guest's sign-in, when that %s", async (_how, answer) => {
    serverAnswers(answer);
    openServedTo(A_GUEST);
    anotherTabLeaves("an-accounts");

    theGuestComesBack();
    await act(aMoment);

    expect(asked()).toEqual([["/api/auth/me", "Bearer a-guests"]]);
    expect(mockLoadsAgain).toEqual([]);
    expect(getToken()).toBe("a-guests");
  });

  test("asks once for each sign-in the browser comes to hold, however often the guest comes back", async () => {
    const stands = { status: 200 };
    serverAnswers(stands, stands, stands);
    openServedTo(A_GUEST);

    anotherTabLeaves("an-accounts");
    theGuestComesBack();
    theGuestComesBack();
    expect(asked()).toHaveLength(1);

    anotherTabLeaves("another-accounts");
    theGuestComesBack();
    theGuestComesBack();
    expect(asked()).toHaveLength(2);

    anotherTabLeaves();
    theGuestComesBack();
    theGuestComesBack();
    await act(aMoment);
    expect(asked()).toHaveLength(3);
    expect(mockLoadsAgain).toEqual([]);
  });

  test("asks nothing while the browser holds the guest's sign-in, or while the tab is hidden", async () => {
    serverAnswers({ status: 200 });
    openServedTo(A_GUEST);

    theGuestComesBack();
    expect(asked()).toEqual([]);

    anotherTabLeaves("an-accounts");
    const hidden = jest.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    try {
      theTabShows();
    } finally {
      hidden.mockRestore();
    }
    expect(asked()).toEqual([]);

    // The tab shows: now it asks.
    theTabShows();
    await act(aMoment);
    expect(asked()).toHaveLength(1);
  });

  test.each<[string, object | null]>([
    ["an account's dashboard", { hosted_guest: false, signed_out: false }],
    ["a dashboard asked for with no sign-in", { hosted_guest: false, signed_out: true }],
    ["a page that reads its data from the server", null],
  ])("%s asks nothing as its visitor comes back", (_page, whom) => {
    serverAnswers();
    openServedTo(whom);
    anotherTabLeaves("another-accounts");

    theGuestComesBack();

    expect(asked()).toEqual([]);
  });
});
