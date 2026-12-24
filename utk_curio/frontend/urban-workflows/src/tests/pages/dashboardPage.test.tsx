/**
 * The dashboard page: its bar, its states, and what it refuses to do.
 *
 * The page is a view someone may open from a link, so most of what matters here
 * is restraint: it offers no editor chrome, it cannot delete a node, it only
 * moves tiles for the owner, and its only write (Save layout) leaves the
 * dataflow's recorded outputs alone. The rest is being legible about which of
 * three empty-looking states it is in: still loading, nothing pinned, or a link
 * that does not open.
 */
import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(global as any).ResizeObserver = ResizeObserverStub;

const ID = "11111111-2222-3333-4444-555555555555";

let mockLoadState = "loaded";
let mockFlow: any = {};
let mockUser: any = { user: { name: "Owner", is_guest: false }, enableUserAuth: true };
let mockReactFlowProps: any = null;
const mockShowToast = jest.fn();
/** Every page load the page asked for: its address, and whether it replaces the page. */
const mockLoadPage = jest.fn();
const mockReactFlowInstance = {
  getNode: (id: string) => ({ id, data: { nodeId: id, title: "Renamed meanwhile" } }),
  getNodes: () => [],
  fitView: jest.fn(),
  setViewport: jest.fn(),
};

jest.mock("reactflow", () => ({
  __esModule: true,
  default: (props: any) => {
    mockReactFlowProps = props;
    return <div data-testid="react-flow" />;
  },
  ConnectionMode: { Loose: "loose" },
  useReactFlow: () => mockReactFlowInstance,
  // useViewportMotionHint reads the flow's wrapper from the store, and follows its view.
  useStoreApi: () => ({ getState: () => ({ domNode: null }), subscribe: () => () => undefined }),
}));
jest.mock("reactflow/dist/style.css", () => ({}), { virtual: true });
jest.mock("../../components/UniversalNode", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/edges/BiDirectionalEdge", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/edges/UniDirectionalEdge", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/VersionBadge", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/login/Loading", () => ({ Loading: () => <div data-testid="loading" /> }));
jest.mock("../../components/menus/top/ShareMenu", () => ({
  __esModule: true,
  default: (props: any) => (
    <div data-testid="share-menu" data-id={props.id} data-open-dashboard={String(props.includeOpenDashboard)} />
  ),
}));
jest.mock("../../components/ProjectLoader", () => ({
  useProjectLoadState: () => mockLoadState,
}));
jest.mock("../../utils/fitViewWithMenuOffset", () => ({
  ...jest.requireActual("../../utils/fitViewWithMenuOffset"),
  fitViewWithMenuOffset: () => true,
  fitViewWithMenuOffsetNow: () => ({ x: 0, y: 0, zoom: 1 }),
}));
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => mockFlow,
  useNodeActionsContext: () => ({ workflowName: "Chicago trips" }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));
jest.mock("../../providers/UserProvider", () => ({
  useUserContext: () => mockUser,
}));
// jsdom loads no page.
jest.mock("../../utils/pageLoad", () => ({
  loadPage: (...args: unknown[]) => mockLoadPage(...args),
}));

import DashboardPage, {
  LOAD_FAILED_BODY,
  LOAD_FAILED_TITLE,
  NOTHING_PINNED_TITLE,
} from "../../pages/dashboard/DashboardPage";
import { PageRouter } from "../../standalone/PageRouter";
import { resetEmbeddedDashboardForTests } from "../../standalone/dashboardPayload";

function flow(over: Record<string, unknown> = {}) {
  return {
    nodes: [{ id: "chart", position: { x: 0, y: 0 }, data: {} }],
    edges: [],
    onNodesChange: jest.fn(),
    onEdgesChange: jest.fn(),
    dashboardPins: { chart: true },
    dashboardLocked: true,
    setDashboardLocked: jest.fn(),
    updateDataNode: jest.fn(),
    markDirty: jest.fn(),
    viewerMode: "owner",
    projectId: ID,
    projectName: "Chicago trips",
    projectDirty: false,
    saveDashboardLayout: jest.fn().mockResolvedValue(undefined),
    saveDataflow: jest.fn().mockResolvedValue({ id: ID, created: false }),
    recordOutputs: jest.fn().mockResolvedValue(undefined),
    ...over,
  };
}

const ROUTES = (
  <Routes>
    <Route path="/dashboard/:id" element={<DashboardPage />} />
    <Route path="/dataflow/:id" element={<div data-testid="canvas" />} />
    <Route path="/projects" element={<div data-testid="projects" />} />
    <Route path="/auth/signin" element={<div data-testid="sign-in" />} />
  </Routes>
);

async function renderPage(
  page = <MemoryRouter initialEntries={[`/dashboard/${ID}`]}>{ROUTES}</MemoryRouter>,
) {
  let utils: ReturnType<typeof render>;
  await act(async () => {
    utils = render(page);
  });
  return utils!;
}

const PAYLOAD_ID = "curio-dashboard-payload";

/** The page as the page server serves it, with *payload* inside, in the
 *  router `index.tsx` gives it. */
function renderServedPage(payload: object) {
  const el = document.createElement("script");
  el.id = PAYLOAD_ID;
  el.type = "application/json";
  el.textContent = JSON.stringify(payload);
  document.body.appendChild(el);
  resetEmbeddedDashboardForTests();
  window.history.replaceState(null, "", `/dashboard/${ID}`);
  return renderPage(<PageRouter>{ROUTES}</PageRouter>);
}

afterEach(() => {
  document.getElementById(PAYLOAD_ID)?.remove();
  resetEmbeddedDashboardForTests();
  window.history.replaceState(null, "", "/");
});

beforeEach(() => {
  jest.clearAllMocks();
  mockLoadState = "loaded";
  mockFlow = flow();
  mockUser = { user: { name: "Owner", is_guest: false }, enableUserAuth: true };
  mockReactFlowProps = null;
});

describe("the bar", () => {
  test("is the shared top bar, holding only dashboard actions", async () => {
    const { container } = await renderPage();

    // The same GlobalPageHeader as the dataflow's bar and every section page
    // (identity-obj-proxy maps class names to themselves), so they look like
    // one product.
    const bar = container.querySelector("header.header[data-curio-menu-bar]");
    expect(bar).not.toBeNull();
    expect(bar!.querySelector(".logo")).not.toBeNull();
    expect(screen.getByRole("heading", { name: "Chicago trips" })).toBeTruthy();
    expect(screen.getByTestId("user-menu")).toBeTruthy();
    // None of the editor's menus, and none of its catalogs.
    for (const menu of ["File", "View", "Data", "Provenance"]) {
      expect(screen.queryByText(new RegExp(`^${menu}`))).toBeNull();
    }
    expect(screen.queryByRole("button", { name: /Catalog$/ })).toBeNull();
  });

  test("links back to the dataflow", async () => {
    await renderPage();

    const link = screen.getByTestId("open-dataflow-link");
    expect(link.getAttribute("href")).toBe(`/dataflow/${ID}`);
  });

  test("shares both links but does not offer to open itself", async () => {
    await renderPage();

    const share = screen.getByTestId("share-menu");
    expect(share.getAttribute("data-id")).toBe(ID);
    expect(share.getAttribute("data-open-dashboard")).toBe("false");
  });
});

describe("editing the layout", () => {
  test("the owner can unlock it", async () => {
    await renderPage();

    fireEvent.click(screen.getByTestId("edit-layout-btn"));

    expect(mockFlow.setDashboardLocked).toHaveBeenCalledWith(false);
  });

  test("saving writes the layout alone: no save of the dataflow, and the outputs left alone", async () => {
    // The tiles' places are all it sends, so a control's value tried on the
    // page is never written (#1117; useWorkflowOperations.presentation.test.ts
    // checks what the layout's PUT carries).
    mockFlow = flow({ dashboardLocked: false });
    await renderPage();

    await act(async () => { fireEvent.click(screen.getByTestId("save-layout-btn")); });

    expect(mockFlow.saveDashboardLayout).toHaveBeenCalledTimes(1);
    expect(mockFlow.saveDashboardLayout).toHaveBeenCalledWith();
    expect(mockFlow.saveDataflow).not.toHaveBeenCalled();
    expect(mockFlow.recordOutputs).not.toHaveBeenCalled();
    expect(mockFlow.setDashboardLocked).toHaveBeenCalledWith(true);
    expect(mockShowToast).toHaveBeenCalledWith("Dashboard layout saved.", "success");
  });

  test("a failed save says so and stays unlocked", async () => {
    mockFlow = flow({
      dashboardLocked: false,
      saveDashboardLayout: jest.fn().mockRejectedValue(new Error("disk full")),
    });
    await renderPage();

    await act(async () => { fireEvent.click(screen.getByTestId("save-layout-btn")); });

    expect(mockShowToast).toHaveBeenCalledWith("disk full", "error");
    expect(mockFlow.setDashboardLocked).not.toHaveBeenCalled();
  });

  test("a visitor on a share link gets no edit controls", async () => {
    mockFlow = flow({ viewerMode: "shared", projectId: null });
    await renderPage();

    expect(screen.queryByTestId("edit-layout-btn")).toBeNull();
  });

  // A visitor is not told that the page is shared, read-only or never saved:
  // nothing lies over the tiles, whatever controls they show.
  test.each([
    ["no control", null],
    ["a choice the visitor changes", {
      id: "param", position: { x: 0, y: 0 },
      data: { dashboardPinned: true, widgets: [{ name: "period", type: "choice", default: "Date", options: { choices: ["Date", "Month"] } }] },
    }],
    ["a date the visitor changes", {
      id: "day", position: { x: 0, y: 0 },
      data: { dashboardPinned: true, widgets: [{ name: "day", type: "date", label: "Day", default: "2027-12-21" }] },
    }],
    ["a text widget that stays read-only", {
      id: "note", position: { x: 0, y: 0 },
      data: { dashboardPinned: true, widgets: [{ name: "note", type: "text", default: "" }] },
    }],
  ])("a visitor on a dashboard with %s sees no notice over its tiles", async (_what, tile) => {
    mockFlow = flow({
      viewerMode: "shared",
      projectId: null,
      ...(tile ? { nodes: [{ id: "chart", position: { x: 0, y: 0 }, data: {} }, tile] } : {}),
    });
    await renderPage();

    expect(screen.queryByTestId("shared-view-banner")).toBeNull();
    expect(document.body.textContent).not.toMatch(/shared dashboard|read-only|not saved/i);
  });

  test("a guest under auth gets no edit controls", async () => {
    mockUser = { user: { name: "Guest", is_guest: true }, enableUserAuth: true };
    await renderPage();

    expect(screen.queryByTestId("edit-layout-btn")).toBeNull();
  });

  test("the shared guest of a no-auth install can edit its own dataflow", async () => {
    // Everyone is the one guest there, and it owns the dataflows it saves.
    mockUser = { user: { name: "Guest", is_guest: true }, enableUserAuth: false };
    await renderPage();

    expect(screen.getByTestId("edit-layout-btn")).toBeTruthy();
  });
});

describe("a viewer's runs", () => {
  test("the page hands its id to them once it has loaded, and once only", async () => {
    const dashboardOpened = jest.fn();
    mockFlow = flow({ dashboardOpened });
    const { rerender } = await renderPage();
    rerender(
      <MemoryRouter initialEntries={[`/dashboard/${ID}`]}>
        <Routes>
          <Route path="/dashboard/:id" element={<DashboardPage />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(dashboardOpened).toHaveBeenCalledTimes(1);
    expect(dashboardOpened).toHaveBeenCalledWith(ID);
  });

  test("a page still loading hands nothing", async () => {
    const dashboardOpened = jest.fn();
    mockLoadState = "loading";
    mockFlow = flow({ dashboardOpened });
    await renderPage();

    expect(dashboardOpened).not.toHaveBeenCalled();
  });
});

describe("arranging by scenario", () => {
  // A loader the two scenarios share, each scenario's one tile, all pinned.
  const tile = (id: string, x: number, y: number) => ({
    id,
    position: { x, y },
    data: { nodeId: id, nodeType: "curio.builtin/python-computation", code: "return input_0", title: id },
  });
  const withScenarios = (over: Record<string, unknown> = {}) =>
    flow({
      nodes: [tile("load", 0, 0), tile("a", 600, 0), tile("b", 600, 600)],
      edges: [
        { id: "e1", source: "load", target: "a", sourceHandle: "out", targetHandle: "in" },
        { id: "e2", source: "load", target: "b", sourceHandle: "out", targetHandle: "in" },
      ],
      dashboardPins: { load: true, a: true, b: true },
      scenarios: [
        { id: "base", name: "Baseline", color: "#2a9d8f", nodes: ["a"] },
        { id: "tall", name: "Twice as tall", color: "#e86a3c", nodes: ["b"] },
      ],
      ...over,
    });

  test("is offered while the owner edits the layout of a dashboard with a scenario's tiles", async () => {
    mockFlow = withScenarios({ dashboardLocked: false });
    await renderPage();

    expect(screen.getByTestId("arrange-by-scenario-btn").textContent).toBe("Arrange by scenario");
  });

  test("is not offered while the layout is locked, or without a scenario's tile", async () => {
    mockFlow = withScenarios({ dashboardLocked: true });
    const { unmount } = await renderPage();
    expect(screen.queryByTestId("arrange-by-scenario-btn")).toBeNull();
    unmount();

    mockFlow = flow({ dashboardLocked: false });
    await renderPage();
    expect(screen.queryByTestId("save-layout-btn")).toBeTruthy();
    expect(screen.queryByTestId("arrange-by-scenario-btn")).toBeNull();
  });

  test("moves every tile into its column and records the slots a Save layout writes", async () => {
    mockFlow = withScenarios({ dashboardLocked: false });
    await renderPage();

    act(() => { fireEvent.click(screen.getByTestId("arrange-by-scenario-btn")); });

    const moves = mockFlow.onNodesChange.mock.calls.flat(1).flat();
    const x = Object.fromEntries(moves.map((change: any) => [change.id, change.position.x]));
    expect(moves.every((change: any) => change.type === "position")).toBe(true);
    expect(Object.keys(x).sort()).toEqual(["a", "b", "load"]);
    // The shared loader first, then one column per scenario, in their order.
    expect(x.load).toBeLessThan(x.a);
    expect(x.a).toBeLessThan(x.b);

    const slots = Object.fromEntries(
      mockFlow.updateDataNode.mock.calls.map(([id, data]: [string, any]) => [id, data]),
    );
    for (const change of moves) {
      expect([slots[change.id].dashboardX, slots[change.id].dashboardY]).toEqual([
        change.position.x,
        change.position.y,
      ]);
      // The rest of the node's data stays.
      expect(slots[change.id].title).toBe(change.id);
    }
    expect(mockFlow.markDirty).toHaveBeenCalled();
  });
});

describe("the canvas", () => {
  test("is locked by default: no drag, no pan, no zoom", async () => {
    await renderPage();

    expect(mockReactFlowProps.nodesDraggable).toBe(false);
    expect(mockReactFlowProps.panOnDrag).toBe(false);
    expect(mockReactFlowProps.zoomOnScroll).toBe(false);
    expect(mockReactFlowProps.nodesConnectable).toBe(false);
  });

  test("locked, its tiles still take the pointer, so a visitor can change a control (#1117)", async () => {
    await renderPage();

    // React Flow gives a node no pointer events when it can be neither
    // selected nor dragged and the flow has no handler for it.
    expect(mockReactFlowProps.elementsSelectable).toBe(false);
    expect(mockReactFlowProps.nodesDraggable).toBe(false);
    expect(typeof mockReactFlowProps.onNodeClick).toBe("function");
  });

  test("never enlarges a tile past its authored size", async () => {
    await renderPage();

    expect(mockReactFlowProps.maxZoom).toBe(1);
  });

  test("cannot delete a node, by key or by change", async () => {
    await renderPage();

    // React Flow's default is Backspace, and the provider would apply it.
    expect(mockReactFlowProps.deleteKeyCode).toBeNull();
    act(() => {
      mockReactFlowProps.onNodesChange([
        { type: "remove", id: "chart" },
        { type: "select", id: "chart", selected: true },
      ]);
    });
    expect(mockFlow.onNodesChange).toHaveBeenCalledWith([
      { type: "select", id: "chart", selected: true },
    ]);
  });

  test("moving a tile is an edit", async () => {
    mockFlow = flow({ dashboardLocked: false });
    await renderPage();

    act(() => {
      mockReactFlowProps.onNodesChange([
        { type: "position", id: "chart", position: { x: 5, y: 6 }, dragging: true },
      ]);
    });

    expect(mockFlow.markDirty).toHaveBeenCalled();
  });

  test("dropping a tile records its slot, keeping the rest of the node", async () => {
    mockFlow = flow({ dashboardLocked: false });
    await renderPage();

    act(() => {
      mockReactFlowProps.onNodeDragStop({}, { id: "chart", position: { x: 40, y: 80 }, data: {} });
    });

    // Read from the live node, so a rename or an input that came meanwhile is
    // not clobbered by a stale copy.
    expect(mockFlow.updateDataNode).toHaveBeenCalledWith("chart", {
      nodeId: "chart",
      title: "Renamed meanwhile",
      dashboardX: 40,
      dashboardY: 80,
    });
  });

  test("the test hooks the Playwright helpers read are exposed", async () => {
    await renderPage();

    expect((window as any).__curio_reactFlow).toBe(mockReactFlowInstance);
    expect(typeof (window as any).__curio_fitViewWithMenuOffset).toBe("function");
  });
});

describe("the states", () => {
  test("loading shows a spinner, not the empty message", async () => {
    mockLoadState = "loading";
    mockFlow = flow({ nodes: [], dashboardPins: {} });
    await renderPage();

    expect(screen.getByTestId("loading")).toBeTruthy();
    expect(screen.queryByText(NOTHING_PINNED_TITLE)).toBeNull();
  });

  test("nothing pinned says so, with a way to the dataflow", async () => {
    mockFlow = flow({ dashboardPins: {} });
    await renderPage();

    expect(screen.getByText(NOTHING_PINNED_TITLE)).toBeTruthy();
    expect(screen.getByText("Open the dataflow").getAttribute("href")).toBe(`/dataflow/${ID}`);
  });

  test("the empty state's way out asks before dropping an unsaved layout", async () => {
    // The top bar's "Open dataflow" always asked; this link, to the same place,
    // did not, so the same unsaved layout was protected on one control only.
    mockFlow = flow({ dashboardPins: {}, dashboardLocked: false, projectDirty: true });
    await renderPage();

    fireEvent.click(screen.getByText("Open the dataflow"));
    expect(screen.getByRole("dialog", { name: "Discard unsaved layout?" })).toBeTruthy();
    expect(screen.queryByTestId("canvas")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Stay here" }));
    expect(screen.queryByRole("dialog", { name: "Discard unsaved layout?" })).toBeNull();
    expect(screen.queryByTestId("canvas")).toBeNull();

    fireEvent.click(screen.getByText("Open the dataflow"));
    fireEvent.click(screen.getByRole("button", { name: "Discard and continue" }));
    expect(screen.getByTestId("canvas")).toBeTruthy();
  });

  test("with nothing unsaved, the empty state's link simply goes", async () => {
    mockFlow = flow({ dashboardPins: {} });
    await renderPage();

    fireEvent.click(screen.getByText("Open the dataflow"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByTestId("canvas")).toBeTruthy();
  });

  test("a link that does not open says so", async () => {
    mockLoadState = "failed";
    mockFlow = flow({ nodes: [], dashboardPins: {} });
    await renderPage();

    expect(screen.getByText(LOAD_FAILED_TITLE)).toBeTruthy();
    expect(screen.queryByText(NOTHING_PINNED_TITLE)).toBeNull();
  });

  describe("a dashboard the server refused", () => {
    // The backend would not build it as a page of its own, so the page server
    // carried the backend's reason instead of the data (cli/static_server.py).
    const REASON = [
      "This dashboard needs 31.0 MB of data embedded in the page, over the 25.0 MB limit.",
      "",
      "Heaviest outputs:",
      "  trips-by-hour  31.0 MB  dataframe",
      "",
      "Aggregate or filter upstream of these nodes, or unpin the tiles that use them.",
    ].join("\n");
    const REFUSED = {
      meta: { projectId: ID, name: "Chicago trips" },
      refused: { status: 413, message: REASON },
    };

    test("says why, in the server's own words", async () => {
      mockLoadState = "failed";
      mockFlow = flow({ nodes: [], dashboardPins: {} });
      await renderServedPage(REFUSED);

      const failed = screen.getByTestId("dashboard-load-failed");
      expect(failed.textContent).toContain(LOAD_FAILED_TITLE);
      // The whole reason, rows and all: the heaviest node is the thing to fix.
      expect(failed.textContent).toContain(REASON);
      expect(screen.queryByText(LOAD_FAILED_BODY)).toBeNull();
      expect(screen.queryByText(NOTHING_PINNED_TITLE)).toBeNull();
    });

    test("opens the dataflow as a page of its own, not inside this one", async () => {
      // The refused page carries nothing to open the dataflow with: routed to
      // within this document, the canvas would come up empty, as the page's
      // signed-out viewer. A full load of the link is the dataflow itself.
      mockLoadState = "failed";
      mockFlow = flow({ nodes: [], dashboardPins: {} });
      await renderServedPage(REFUSED);

      const link = screen.getByTestId("open-dataflow-link");
      expect(link.getAttribute("href")).toBe(`/dataflow/${ID}`);
      fireEvent.click(link);

      expect(mockLoadPage.mock.calls).toEqual([[`/dataflow/${ID}`, false]]);
      expect(screen.queryByTestId("canvas")).toBeNull();
    });
  });

  describe("a dashboard served with its data", () => {
    // The page holds that dashboard's data for as long as it is open, so each
    // way out loads the page it goes to (standalone/PageRouter.tsx).
    const SERVED = {
      meta: { projectId: ID, name: "Chicago trips" },
      spec: { dataflow: { nodes: [], edges: [] } },
      outputs: {},
      outputRefs: [],
    };
    const WAYS_OUT: [string, () => HTMLElement, string, Record<string, unknown>][] = [
      ["the bar's Open dataflow", () => screen.getByTestId("open-dataflow-link"), `/dataflow/${ID}`, {}],
      ["the empty state's link", () => screen.getByText("Open the dataflow"), `/dataflow/${ID}`, { dashboardPins: {} }],
      ["the logo", () => screen.getByAltText("Curio"), "/projects", {}],
    ];

    /** The dashboard is on screen, and no other page in its place. */
    function expectTheDashboard() {
      expect(screen.getByTestId("open-dataflow-link")).toBeTruthy();
      for (const other of ["canvas", "projects", "sign-in"]) expect(screen.queryByTestId(other)).toBeNull();
    }

    test.each(WAYS_OUT)("%s loads the page it goes to", async (_way, exit, href, over) => {
      mockFlow = flow(over);
      await renderServedPage(SERVED);

      fireEvent.click(exit());

      expect(screen.queryByRole("dialog")).toBeNull();
      expect(mockLoadPage.mock.calls).toEqual([[href, false]]);
      expectTheDashboard();
    });

    test.each(WAYS_OUT)("%s asks about an unsaved layout first", async (_way, exit, href, over) => {
      mockFlow = flow({ ...over, dashboardLocked: false, projectDirty: true });
      await renderServedPage(SERVED);

      fireEvent.click(exit());
      expect(screen.getByRole("dialog", { name: "Discard unsaved layout?" })).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: "Stay here" }));
      expect(mockLoadPage).not.toHaveBeenCalled();

      fireEvent.click(exit());
      expect(mockLoadPage).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole("button", { name: "Discard and continue" }));
      expect(mockLoadPage.mock.calls).toEqual([[href, false]]);
      expectTheDashboard();
    });

    test("Sign out loads the sign-in page, once the session has ended", async () => {
      let ended!: () => void;
      const signout = jest.fn(() => new Promise<void>((resolve) => { ended = resolve; }));
      mockUser = { ...mockUser, signout };
      await renderServedPage(SERVED);

      await act(async () => { fireEvent.click(screen.getByTestId("signout-button")); });
      expect(signout).toHaveBeenCalledTimes(1);
      expect(mockLoadPage).not.toHaveBeenCalled();

      await act(async () => { ended(); });
      expect(mockLoadPage.mock.calls).toEqual([["/auth/signin", false]]);
      expectTheDashboard();
    });
  });

  test("the owner gets no read-only notice", async () => {
    await renderPage();

    expect(screen.queryByTestId("shared-view-banner")).toBeNull();
  });

  test("the notice waits for the load, so it cannot flash on a page that fails", async () => {
    mockLoadState = "loading";
    mockFlow = flow({ viewerMode: "shared", projectId: null });
    await renderPage();

    expect(screen.queryByTestId("shared-view-banner")).toBeNull();
  });

  test("pinned tiles show no state overlay", async () => {
    await renderPage();

    expect(screen.queryByTestId("dashboard-empty")).toBeNull();
    expect(screen.queryByTestId("dashboard-load-failed")).toBeNull();
    expect(screen.queryByTestId("loading")).toBeNull();
  });
});
