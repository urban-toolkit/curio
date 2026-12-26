/**
 * The wiring that holds the dashboard together, asserted against the source.
 *
 * Each of these is one line in a large file (the route table, a 1400-line node
 * container, the dataflow's bar) whose render pulls in the whole provider
 * stack, and each one fails silently when it drifts: a route that loses its
 * `presentation` flag renders the canvas's editor chrome on a share link, a tile
 * whose handle class drifts from the selector cannot be dragged, and a bar that
 * regains a toggle brings back the canvas mode this replaced. The same approach
 * as `noContentNodeDelete.test.ts`, for the same reason.
 */
import fs from "fs";
import path from "path";

import { DASHBOARD_TILE_DRAG_HANDLE } from "../../utils/dashboardLayout";

const SRC = path.resolve(__dirname, "../..");
const read = (rel: string) => fs.readFileSync(path.join(SRC, rel), "utf8");

describe("the route", () => {
  const index = read("index.tsx");

  it("serves /dashboard/:id behind the same sign-in as the canvas", () => {
    expect(index).toMatch(/path="\/dashboard\/:id"\s*element=\{\s*<RequireAuth>\s*<DashboardRoute \/>/);
  });

  it("mounts the page in presentation mode", () => {
    expect(index).toMatch(/DashboardRoute = pagePart\(\(\) => import\([^)]*"\.\/pages\/dashboard\/DashboardRoute"\)\)/);
    const route = read("pages/dashboard/DashboardRoute.tsx");
    expect(route).toContain("<DataflowProviders presentation>");
    expect(route).toContain("<DashboardPage />");
  });

  it("and the canvas without it", () => {
    expect(index).toMatch(/MainCanvasRoute = pagePart\(\(\) => import\([^)]*"\.\/pages\/dataflow\/CanvasRoute"\)\)/);
    expect(read("pages/dataflow/CanvasRoute.tsx")).toMatch(/<DataflowProviders>\s*<MainCanvas \/>\s*<\/DataflowProviders>/);
  });

  it("is in the one router that knows a page served with a dashboard's data", () => {
    // Under a plain BrowserRouter, Open dataflow on such a page opens the
    // canvas on the dashboard's data (standalone/PageRouter.tsx).
    expect(index).toMatch(/<PageRouter>\s*<BackendHealthBanner>[\s\S]*<\/BackendHealthBanner>\s*<\/PageRouter>/);
    expect(index).not.toContain("BrowserRouter");
  });
});

describe("the provider stack", () => {
  const providers = read("components/DataflowProviders.tsx");

  it("hands the flag to the provider and to the loader", () => {
    expect(providers).toContain("<FlowProvider dashboardOn={presentation}>");
    expect(providers).toContain("<ProjectLoader presentation={presentation}>");
  });

  it("leaves collaboration out of a dashboard", () => {
    expect(providers).toContain(
      "{presentation ? body : <CollaborationProvider>{body}</CollaborationProvider>}",
    );
  });
});

describe("the dataflow's bar", () => {
  const upMenu = read("components/menus/top/UpMenu.tsx");

  it("reaches the dashboard through Share, and no longer toggles a mode", () => {
    expect(upMenu).toContain("<ShareMenu");
    expect(upMenu).toMatch(/<ShareMenu[\s\S]*?includeOpenDashboard[\s\S]*?\/>/);
    expect(upMenu).not.toContain("Dashboard Mode");
    expect(upMenu).not.toContain("setDashBoardMode");
    expect(upMenu).not.toContain("dashboardOn");
  });

  it("puts Share before the save status, where a user reads left to right", () => {
    // The save status is a component of its own, which carries the state.
    expect(read("components/menus/top/SaveStatus.tsx")).toContain("data-curio-save-state=");
    const share = upMenu.indexOf("<ShareMenu");
    const saveStatus = upMenu.indexOf("<SaveStatus ");
    expect(share).toBeGreaterThan(-1);
    expect(saveStatus).toBeGreaterThan(share);
  });
});

describe("a tile", () => {
  it("is dragged by the band that carries the handle class", () => {
    const styles = read("components/styles.tsx");
    const handleClass = DASHBOARD_TILE_DRAG_HANDLE.replace(/^\./, "");
    expect(styles).toContain(`className="${handleClass}"`);
  });

  it("nothing still refers to the canvas mode this replaced", () => {
    // FlowProvider's sections are hooks in providers/flow/, so read every file there.
    const flowModules = fs.readdirSync(path.join(SRC, "providers/flow")).map((f) => `providers/flow/${f}`);
    expect(flowModules).toContain("providers/flow/useDashboardPins.ts");
    for (const file of [
      "providers/FlowProvider.tsx",
      ...flowModules,
      "components/MainCanvas.tsx",
      "hook/useWorkflowOperations.ts",
    ]) {
      const source = read(file);
      for (const gone of [
        "setDashBoardMode",
        "DashboardPanel",
        "updatePositionDashboard",
        "updatePositionWorkflow",
        "setPositionsInDashboard",
        "setPositionsInWorkflow",
        "handleDashboardToggle",
      ]) {
        expect({ file, gone, found: source.includes(gone) }).toEqual({ file, gone, found: false });
      }
    }
  });
});
