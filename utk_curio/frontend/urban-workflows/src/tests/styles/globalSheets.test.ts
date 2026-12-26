/**
 * The global stylesheets, the ones that are no CSS module, can style any
 * element of any page, so every page has them: src/index.tsx imports them
 * before anything else, in one order, and nothing else imports one. A page
 * brings the rest of its sheets with its own part of the app. A global sheet
 * that came with a component would be missing on the pages that do not draw
 * it, sign-in among them, and would come after a page's own sheets on another,
 * where the last of two rules as heavy as each other wins.
 */
import fs from "fs";
import path from "path";
import { declaredValue } from "../_support/cssRules";

const SRC = path.resolve(__dirname, "../..");
const read = (file: string) => fs.readFileSync(path.join(SRC, file), "utf8");

const GLOBAL_SHEETS = [
  "./styles/fonts.css",
  "./styles/curioTokens.css",
  "./styles/base.css",
  "reactflow/dist/style.css",
  "./components/editing/widgets/widgetReferences.css",
  "./components/styles.css",
  "bootstrap/dist/css/bootstrap.min.css",
  "./components/editing/WidgetsEditor.css",
  "./components/editing/NodeEditor.css",
  "./components/Node.css",
  "./components/MainCanvas.css",
];

function files(dir: string, pattern: RegExp): string[] {
  return fs.readdirSync(path.join(SRC, dir), { withFileTypes: true }).flatMap((entry) => {
    const file = path.posix.join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "tests" ? [] : files(file, pattern);
    return pattern.test(entry.name) ? [file] : [];
  });
}

/** Every import of *text*, in order: a sheet's, a module's, one across several lines. */
function importsIn(text: string): string[] {
  const code = text.replace(/\/\*[\s\S]*?\*\//g, "");
  return Array.from(code.matchAll(/^import\s(?:[^"';]*?from\s*)?["']([^"']+)["']/gm), (found) => found[1]);
}

const isGlobalSheet = (module: string) => module.endsWith(".css") && !module.endsWith(".module.css");

describe("the global stylesheets", () => {
  it("are the first thing index.tsx imports, in one order", () => {
    expect(importsIn(read("index.tsx")).slice(0, GLOBAL_SHEETS.length)).toEqual(GLOBAL_SHEETS);
  });

  it("come from index.tsx alone", () => {
    const code = files("", /\.tsx?$/);
    // A guard on the guard: a search that read nothing would find none.
    expect(code.length).toBeGreaterThan(500);
    const elsewhere = code
      .filter((file) => file !== "index.tsx")
      .flatMap((file) => importsIn(read(file)).filter(isGlobalSheet).map((sheet) => `${file} imports ${sheet}`));
    expect(elsewhere).toEqual([]);
  });

  it("include every sheet of Curio's that is no CSS module", () => {
    const own = files("", /\.css$/).filter(isGlobalSheet).map((file) => `./${file}`);
    expect(own.sort()).toEqual(GLOBAL_SHEETS.filter((sheet) => sheet.startsWith("./")).sort());
  });
});

describe("a look two sheets could give, which the order used to decide", () => {
  it("a chip that a click inserts shows a hand, not a chip to drag alone", () => {
    const chips = read("components/editing/widgets/WidgetTags.module.css");
    expect(declaredValue(chips, ".tag", "cursor")).toBe("grab");
    expect(declaredValue(chips, '.tag[role="button"]', "cursor")).toBe("pointer");
    // Pressed, either is grabbed: as heavy as the rule above, so it comes after it.
    expect(chips.indexOf(".tag:active {")).toBeGreaterThan(chips.indexOf('.tag[role="button"] {'));
  });

  it("a catalog's kind icon takes its caller's size and colors over its own", () => {
    const icons = read("components/catalog/CatalogKindVisuals.module.css").replace(/\/\*[\s\S]*?\*\//g, "");
    const own = Array.from(icons.matchAll(/([^{}]+)\{/g), (rule) => rule[1])
      .flatMap((selectors) => selectors.split(","))
      .map((selector) => selector.trim())
      .filter((selector) => /\.(kindIcon|size_)/.test(selector));
    expect(own).toHaveLength(12);
    expect(own.filter((selector) => !/^:where\(\.[\w-]+\)$/.test(selector))).toEqual([]);
  });

  it("the monitor's status heading keeps the row's margin over the page's", () => {
    const row = read("pages/monitor/StatusRow.module.css");
    expect(declaredValue(row, ".head .headTitle", "margin")).toBe("0");
  });
});
