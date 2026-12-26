/**
 * @jest-environment node
 */
/**
 * What each page downloads. webpack makes the main script of what src/index.tsx
 * imports directly, and every page loads it, sign-in included. Each page's own
 * part is what index.tsx asks for with `import()`. The canvas and the dashboard
 * draw nodes, and only their parts may hold what that takes: React Flow, the
 * charts, the maps, co-editing and every kind of node (src/adapters). One
 * import of any of it on another page's way brings all of it to that page.
 *
 * Monaco, the code editor, is a part of its own beside theirs, which
 * components/editing/Editor asks for when a page first shows an editor. An
 * import of its React wrapper's own editor would do more than put it in a
 * page's script: one mounted before Monaco was handed to it downloads Monaco
 * from a CDN.
 */
import * as path from "path";
import { importedLater, importsOf, partsAskedBy, staticImportsFrom, type Reached } from "../_support/staticImports";

const SRC = path.resolve(__dirname, "../..");
const ENTRY = path.join(SRC, "index.tsx");
const CANVAS = "pages/dataflow/CanvasRoute.tsx";
const DASHBOARD = "pages/dashboard/DashboardRoute.tsx";
const MONITOR = "pages/monitor/MonitorPage.tsx";

const MONACO = /^(monaco-editor|@monaco-editor|y-monaco)(\/|$)/;
const CHARTS = /^(vega|vega-lite|vega-embed)(\/|$)/;
const CANVAS_PACKAGES = /^(reactflow|@reactflow|yjs|y-protocols|socket\.io-client|@urban-toolkit)(\/|$)/;
const CANVAS_FILES = /^(adapters\/|components\/MainCanvas\.tsx$|providers\/FlowProvider\.tsx$|registry\/(index|packagesClient|builtinBehaviors)\.ts$)/;

// Not in a case, whose 5 s a first read of the whole app can outlast.
const main = staticImportsFrom(ENTRY, SRC);
const parts = partsAskedBy(ENTRY, SRC);

/** How *reached* comes to each package's code that *pattern* names. A stylesheet is no code. */
const waysTo = (reached: Reached, pattern: RegExp) =>
  [...reached.packages].filter(([module]) => pattern.test(module) && !module.endsWith(".css")).map(([, chain]) => chain.join(" > "));
const filesOf = (reached: Reached, pattern: RegExp) => [...reached.files].filter((file) => pattern.test(file));

describe("the main script, which every page loads", () => {
  it("holds the sign-in page, and the styles every page needs", () => {
    // A guard on the guard: a walk that stopped short would find nothing below.
    expect([...main.files]).toEqual(
      expect.arrayContaining(["pages/auth/SignIn.tsx", "providers/UserProvider.tsx", "components/tooltip/TooltipLayer.tsx", "styles/base.css", "components/Node.css"]),
    );
    expect([...main.packages.keys()]).toEqual(expect.arrayContaining(["react", "react-dom/client", "bootstrap/dist/css/bootstrap.min.css"]));
  });

  it("holds no canvas, no kind of node, no chart and no code editor", () => {
    expect(waysTo(main, CANVAS_PACKAGES)).toEqual([]);
    expect(waysTo(main, CHARTS)).toEqual([]);
    expect(waysTo(main, MONACO)).toEqual([]);
    expect(filesOf(main, CANVAS_FILES)).toEqual([]);
  });

  it("holds no page but the sign-in's, nor the window of a dataset's details", () => {
    expect(filesOf(main, /^pages\/(?!auth\/|pageParts\.tsx$)/)).toEqual([]);
    expect(filesOf(main, /DatasetDetail(Modal|Panel)\.tsx$/)).toEqual([]);
  });
});

describe("each page's own part", () => {
  it("is followed whole: the canvas's holds its nodes' editors, their kinds and their libraries", () => {
    const canvas = parts.get(CANVAS);
    if (!canvas) throw new Error(`index.tsx asks for no ${CANVAS}: ${[...parts.keys()].join(", ")}`);
    expect(canvas.files.size).toBeGreaterThan(400);
    expect([...canvas.files]).toEqual(
      expect.arrayContaining([
        "components/MainCanvas.tsx",
        "components/editing/CodeEditor.tsx",
        "components/editing/GrammarEditor.tsx",
        "adapters/node/vegaBehavior.ts",
        "adapters/node/autkGrammarBehavior.tsx",
        "registry/packagesClient.ts",
      ]),
    );
    expect([...canvas.packages.keys()]).toEqual(expect.arrayContaining(["reactflow", "vega", "vega-lite", "yjs"]));
    // A dashboard draws the same nodes.
    expect([...(parts.get(DASHBOARD)?.files ?? [])]).toEqual(
      expect.arrayContaining(["pages/dashboard/DashboardPage.tsx", "adapters/node/vegaBehavior.ts", "registry/packagesClient.ts"]),
    );
  });

  it("is there for every page the app has", () => {
    expect([...parts.keys()].sort()).toEqual([
      "pages/agents/AgentCatalogBrowse.tsx",
      "pages/catalog/CatalogMasterPage.tsx",
      "pages/catalog/NodeCatalogBrowse.tsx",
      DASHBOARD,
      "pages/dataCatalog/DataCatalogBrowse.tsx",
      CANVAS,
      "pages/discovery/DiscoveryCatalogBrowse.tsx",
      "pages/discovery/DiscoverySourceDetail.tsx",
      "pages/models/ModelCatalogBrowse.tsx",
      MONITOR,
      "pages/projects/ProjectsRoute.tsx",
      "pages/scenarios/ScenarioCatalogBrowse.tsx",
      "pages/settings/SettingsPage.tsx",
      "pages/skills/SkillCatalogBrowse.tsx",
    ]);
  });

  it("holds the canvas's code only on the canvas and the dashboard, and charts on the monitor besides", () => {
    for (const [file, part] of parts) {
      if (file === CANVAS || file === DASHBOARD) continue;
      expect({ file, ways: waysTo(part, CANVAS_PACKAGES), files: filesOf(part, CANVAS_FILES) }).toEqual({ file, ways: [], files: [] });
      if (file !== MONITOR) expect({ file, ways: waysTo(part, CHARTS) }).toEqual({ file, ways: [] });
    }
  });

  it("holds no code editor", () => {
    expect([...parts].flatMap(([, part]) => waysTo(part, MONACO))).toEqual([]);
  });
});

describe("what a file imports", () => {
  const text = [
    'import "./styles.css";',
    'import type { A } from "a";',
    'import { B } from "b";',
    'import { c, type D } from "c";',
    'import Shown from "shown";',
    'export { e } from "e";',
    'export type { F } from "f";',
    'export * from "g";',
    'const later = () => import(/* webpackChunkName: "later" */ "later");',
    'const h = () => require("h").point as typeof import("typed");',
    "let b: B | A | D = c;",
    "export const element = <Shown value={b} later={later} h={h} />;",
  ].join("\n");

  it("counts each require() too, and leaves out an import used only as a type, which Babel drops, and an import()", () => {
    expect(importsOf(path.join(SRC, "probe.tsx"), text)).toEqual(["./styles.css", "c", "shown", "e", "g", "h"]);
  });

  it("asks for a part with import(), and not with a type's", () => {
    expect(importedLater(path.join(SRC, "probe.tsx"), text)).toEqual(["later"]);
  });
});
