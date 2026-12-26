/**
 * @jest-environment node
 */
/**
 * Every page downloads what src/index.tsx's static imports reach: webpack
 * makes one main script of it. Monaco, the code editor, is 4 MB that sign-in,
 * the catalogs and a dashboard of charts never show, so nothing on that way may
 * import it, y-monaco or its React wrapper. An editor is mounted through
 * components/editing/Editor, which loads Monaco when a page first needs it. An
 * import of the wrapper's own editor would do more than put Monaco back: one
 * mounted before Monaco was handed to it downloads Monaco from a CDN.
 */
import * as path from "path";
import { importsOf, staticImportsFrom } from "../_support/staticImports";

const SRC = path.resolve(__dirname, "../..");
const MONACO = /^(monaco-editor|@monaco-editor|y-monaco)(\/|$)/;

// Not in a case, whose 5 s a first read of the whole app can outlast.
const reached = staticImportsFrom(path.join(SRC, "index.tsx"), SRC);

describe("the page's main script", () => {
  it("is read whole: the canvas, its nodes' editors, every page and their libraries", () => {
    // A guard on the guard: a walk that stopped short would find no Monaco.
    expect(reached.files.size).toBeGreaterThan(400);
    expect([...reached.files]).toEqual(
      expect.arrayContaining([
        "components/MainCanvas.tsx",
        "components/editing/CodeEditor.tsx",
        "components/editing/GrammarEditor.tsx",
        "pages/auth/SignIn.tsx",
        "pages/dashboard/DashboardPage.tsx",
        "styles/base.css",
      ]),
    );
    expect([...reached.packages.keys()]).toEqual(expect.arrayContaining(["react", "reactflow", "vega", "vega-lite", "yjs"]));
  });

  it("holds no code editor", () => {
    const ways = [...reached.packages].filter(([module]) => MONACO.test(module)).map(([, chain]) => chain.join(" > "));
    expect(ways).toEqual([]);
  });
});

describe("what a file imports", () => {
  it("counts each require() too, and leaves out an import used only as a type, which Babel drops, and an import()", () => {
    const text = [
      'import "./styles.css";',
      'import type { A } from "a";',
      'import { B } from "b";',
      'import { c, type D } from "c";',
      'import Shown from "shown";',
      'export { e } from "e";',
      'export type { F } from "f";',
      'export * from "g";',
      'const later = () => import("later");',
      'const h = () => require("h").point as typeof import("typed");',
      "let b: B | A | D = c;",
      "export const element = <Shown value={b} later={later} h={h} />;",
    ].join("\n");
    expect(importsOf(path.join(SRC, "probe.tsx"), text)).toEqual(["./styles.css", "c", "shown", "e", "g", "h"]);
  });
});
