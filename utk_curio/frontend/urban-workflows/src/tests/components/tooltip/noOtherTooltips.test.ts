/**
 * Every hover in Curio is the one Curio tooltip (components/tooltip): text in
 * a `data-tooltip` attribute, or content a target registers with
 * useTooltipContent, drawn by the one TooltipLayer on document.body. Nothing
 * else may draw one:
 *
 * - a `title` on an element, which the browser shows as its own grey box,
 *   after about a second and never on keyboard focus or touch. That covers
 *   react-flow's Handle, which hands its props to a div; FontAwesomeIcon, which
 *   turns a `title` into an SVG <title>, shown the same way; every MUI
 *   component, which hands a prop it does not know to its root element; an
 *   SVG <title> written out; and a title set with setAttribute. A component's
 *   own `title` prop (a dialog's heading, a tab's label) is its own business;
 * - react-bootstrap's OverlayTrigger and Tooltip, and MUI's Tooltip;
 * - a Monaco decoration's hoverMessage, and an editor whose own hover is on.
 *   Monaco draws its hovers inside the node, so the canvas's zoom scales them
 *   and the card clips them.
 *
 * Nor may an element ask the one tooltip for a side: every tooltip opens the
 * one way (tooltipPlacement.ts), and only a chart's goes to the pointer:
 * vegaTooltip.ts alone may ask for it, with `data-tooltip-side="pointer"`. That covers a
 * `data-tooltip-side` in JSX, in props spread onto an element or set with
 * setAttribute, and a `tooltipSide` prop that would carry one.
 *
 * Read with the TypeScript parser, as the other source guards read the files
 * with patterns, so a comment or a string that names one of these is no use
 * of it.
 */
import fs from "fs";
import path from "path";
import ts from "typescript";

const SRC = path.resolve(__dirname, "../../..");

/**
 * What the guard does not read yet, each with its reason: a folder or a file
 * under src/.
 */
const EXCEPTIONS: ReadonlyArray<{ what: string; under: string; reason: string }> = [];

/** Curio's code editor, Monaco's loaded on demand, which every other file mounts. */
const EDITOR = path.join(SRC, "components/editing/Editor");

/** The editors the app mounts, each of which has to turn Monaco's hover off. */
const EDITORS = ["components/editing/CodeEditor.tsx", "components/editing/GrammarEditor.tsx"];

/** Components that hand a `title` to the page as a native one: [module, export]. */
const NATIVE_TITLE_COMPONENTS: Array<[string, string]> = [
  ["reactflow", "Handle"],
  ["@reactflow/core", "Handle"],
  ["@fortawesome/react-fontawesome", "FontAwesomeIcon"],
];

/** Libraries each of whose components hands a `title` to the page: imported from it or a module under it. */
const NATIVE_TITLE_LIBRARIES = ["@mui/material"];

/** Other tooltips, which may not be imported: [module, export], "default" for a default import. */
const OTHER_TOOLTIPS: Array<[string, string]> = [
  ["react-bootstrap", "OverlayTrigger"],
  ["react-bootstrap", "Tooltip"],
  ["react-bootstrap/OverlayTrigger", "default"],
  ["react-bootstrap/Tooltip", "default"],
  ["@mui/material", "Tooltip"],
  ["@mui/material/Tooltip", "default"],
];

const relative = (file: string) => path.relative(SRC, file).split(path.sep).join("/");

/** Every TypeScript file under src/, the tests, the Jest mocks and type declarations left out. */
function sourceFiles(dir: string = SRC): string[] {
  const files: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (full !== path.join(SRC, "tests") && entry.name !== "jestMocks") files.push(...sourceFiles(full));
    } else if (/\.tsx?$/.test(entry.name) && !/\.(test|spec)\.tsx?$/.test(entry.name) && !entry.name.endsWith(".d.ts")) {
      files.push(full);
    }
  }
  return files;
}

const excepted = (file: string) => EXCEPTIONS.some((exception) => relative(file).startsWith(exception.under));

function parse(file: string, text: string): ts.SourceFile {
  const kind = file.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  return ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind);
}

/** The names *source*'s imports give *exported* of *module* ("default" for its default export). */
function localNames(source: ts.SourceFile, module: string, exported: string): string[] {
  const names: string[] = [];
  for (const statement of source.statements) {
    if (!ts.isImportDeclaration(statement) || !ts.isStringLiteral(statement.moduleSpecifier)) continue;
    if (statement.moduleSpecifier.text !== module || !statement.importClause) continue;
    const clause = statement.importClause;
    if (exported === "default" && clause.name) names.push(clause.name.text);
    if (clause.namedBindings && ts.isNamedImports(clause.namedBindings)) {
      for (const element of clause.namedBindings.elements) {
        if ((element.propertyName ?? element.name).text === exported) names.push(element.name.text);
      }
    }
  }
  return names;
}

/** Every name *source* imports from *library*, or from a module under it (`@mui/material/Checkbox`). */
function libraryNames(source: ts.SourceFile, library: string): string[] {
  const names: string[] = [];
  for (const statement of source.statements) {
    if (!ts.isImportDeclaration(statement) || !ts.isStringLiteral(statement.moduleSpecifier)) continue;
    const module = statement.moduleSpecifier.text;
    if ((module !== library && !module.startsWith(`${library}/`)) || !statement.importClause) continue;
    const clause = statement.importClause;
    if (clause.name) names.push(clause.name.text);
    if (clause.namedBindings && ts.isNamedImports(clause.namedBindings)) {
      for (const element of clause.namedBindings.elements) names.push(element.name.text);
    }
  }
  return names;
}

/** An element the page draws as it is written (`div`, `button`, `svg:title`), not a component. */
const intrinsic = (tag: ts.JsxTagNameExpression) =>
  (ts.isIdentifier(tag) && /^[a-z]/.test(tag.text)) || ts.isJsxNamespacedName(tag);

interface Finding {
  rule: "title" | "import" | "hoverMessage" | "side";
  at: string;
}

/** The attribute an element would ask its tooltip for a side with. */
const SIDE = "data-tooltip-side";

/** The one file that may ask for the pointer: Vega's tooltip handler, for a chart's marks. */
const CHART_TOOLTIP = "components/tooltip/vegaTooltip.ts";

/** Whether *value* is the string "pointer", in JSX braces or not: a chart's ask. */
function atPointer(value: ts.Node | undefined): boolean {
  const inner = value && ts.isJsxExpression(value) ? value.expression : value;
  return !!inner && ts.isStringLiteralLike(inner) && inner.text === "pointer";
}

/** Each title, other tooltip, hoverMessage and side asked for in *text*, the file *file*. */
function findings(file: string, text: string): Finding[] {
  const source = parse(file, text);
  const out: Finding[] = [];
  /** A chart's ask for the pointer, which only CHART_TOOLTIP may make. */
  const chartAsk = (value: ts.Node | undefined) => relative(file) === CHART_TOOLTIP && atPointer(value);
  const at = (node: ts.Node) =>
    `${relative(file)}:${source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1}: ` +
    node.getText(source).split("\n")[0].slice(0, 120);

  for (const [module, exported] of OTHER_TOOLTIPS) {
    for (const name of localNames(source, module, exported)) {
      out.push({ rule: "import", at: `${relative(file)}: ${name}, ${exported} of ${module}` });
    }
  }
  const titleToPage = new Set([
    ...NATIVE_TITLE_COMPONENTS.flatMap(([module, exported]) => localNames(source, module, exported)),
    ...NATIVE_TITLE_LIBRARIES.flatMap((library) => libraryNames(source, library)),
  ]);

  const visit = (node: ts.Node): void => {
    if (ts.isJsxAttribute(node) && node.name.getText(source) === "title") {
      const tag = node.parent.parent.tagName;
      if (intrinsic(tag) || (ts.isIdentifier(tag) && titleToPage.has(tag.text))) out.push({ rule: "title", at: at(node) });
    }
    if ((ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) && ts.isIdentifier(node.tagName) && node.tagName.text === "title") {
      out.push({ rule: "title", at: at(node) });
    }
    if (
      ts.isCallExpression(node) &&
      ts.isPropertyAccessExpression(node.expression) &&
      node.expression.name.text === "setAttribute" &&
      node.arguments.length > 0 &&
      ts.isStringLiteralLike(node.arguments[0]) &&
      node.arguments[0].text === "title"
    ) {
      out.push({ rule: "title", at: at(node) });
    }
    if ((ts.isIdentifier(node) || ts.isStringLiteralLike(node)) && node.text === "hoverMessage") {
      out.push({ rule: "hoverMessage", at: at(node) });
    }
    if (ts.isJsxAttribute(node) && node.name.getText(source) === SIDE && !chartAsk(node.initializer)) {
      out.push({ rule: "side", at: at(node) });
    }
    if (
      (ts.isPropertyAssignment(node) || ts.isPropertySignature(node)) &&
      ts.isStringLiteralLike(node.name) &&
      node.name.text === SIDE &&
      !(ts.isPropertyAssignment(node) && chartAsk(node.initializer))
    ) {
      out.push({ rule: "side", at: at(node) });
    }
    if (
      ts.isCallExpression(node) &&
      ts.isPropertyAccessExpression(node.expression) &&
      node.expression.name.text === "setAttribute" &&
      node.arguments.length > 1 &&
      ts.isStringLiteralLike(node.arguments[0]) &&
      node.arguments[0].text === SIDE &&
      !chartAsk(node.arguments[1])
    ) {
      out.push({ rule: "side", at: at(node) });
    }
    if (ts.isIdentifier(node) && node.text === "tooltipSide") {
      out.push({ rule: "side", at: at(node) });
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return out;
}

/** The names *source*, the file *file*, imports a code editor under: Curio's, or Monaco's React wrapper itself. */
function editorNames(file: string, source: ts.SourceFile): Set<string> {
  const modules = source.statements.flatMap((statement) =>
    ts.isImportDeclaration(statement) && ts.isStringLiteral(statement.moduleSpecifier) ? [statement.moduleSpecifier.text] : [],
  );
  const own = modules.filter((module) => module.startsWith(".") && path.resolve(path.dirname(file), module) === EDITOR);
  return new Set([
    ...[...own, "@monaco-editor/react"].flatMap((module) => localNames(source, module, "default")),
    ...localNames(source, "@monaco-editor/react", "Editor"),
  ]);
}

/** The Monaco editors *text* renders, and how many of them turn Monaco's own hover off in their own options. */
function editorHovers(file: string, text: string): { editors: number; hoverOff: number } {
  const source = parse(file, text);
  const names = editorNames(file, source);
  const property = (object: ts.ObjectLiteralExpression, name: string) =>
    object.properties.find(
      (p): p is ts.PropertyAssignment => ts.isPropertyAssignment(p) && p.name.getText(source) === name,
    );
  let editors = 0;
  let hoverOff = 0;
  const visit = (node: ts.Node): void => {
    if ((ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) && ts.isIdentifier(node.tagName) && names.has(node.tagName.text)) {
      editors += 1;
      const options = node.attributes.properties.find(
        (a): a is ts.JsxAttribute => ts.isJsxAttribute(a) && a.name.getText(source) === "options",
      );
      const value = options?.initializer && ts.isJsxExpression(options.initializer) ? options.initializer.expression : undefined;
      const hover = value && ts.isObjectLiteralExpression(value) ? property(value, "hover") : undefined;
      const enabled = hover && ts.isObjectLiteralExpression(hover.initializer) ? property(hover.initializer, "enabled") : undefined;
      if (enabled?.initializer.kind === ts.SyntaxKind.FalseKeyword) hoverOff += 1;
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return { editors, hoverOff };
}

describe("no hover but the one Curio tooltip", () => {
  const files = sourceFiles().filter((file) => !excepted(file));
  const read = (file: string) => fs.readFileSync(file, "utf8");
  const found = files.flatMap((file) => findings(file, read(file)));
  const of = (rule: Finding["rule"]) => found.filter((finding) => finding.rule === rule).map((finding) => finding.at);

  test("reads the app's code, its editors among it", () => {
    // A guard on the guard: if the walk stopped short, every rule below would pass.
    expect(files.length).toBeGreaterThan(300);
    expect(files.map(relative)).toEqual(expect.arrayContaining(EDITORS));
  });

  test("finds each kind of hover it forbids, and nothing else", () => {
    const probe = [
      'import { OverlayTrigger, Tooltip as Tip } from "react-bootstrap";',
      'import Overlay from "react-bootstrap/OverlayTrigger";',
      'import { Tooltip } from "@mui/material";',
      'import { Handle as Port } from "reactflow";',
      'import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";',
      'import { Checkbox, FormControlLabel as Labelled } from "@mui/material";',
      'import Switch from "@mui/material/Switch";',
      "// title=\"Delete node\" and hoverMessage, named in a comment, are no use of either",
      'const button = <button title="Delete node" />;',
      'const port = <Port title="input_0" />;',
      'const icon = <FontAwesomeIcon icon={faPlay} title="Run" />;',
      'const box = <Checkbox title="Use edit 1" />;',
      'const row = <Labelled title="Hide the other layers" control={box} label="Solo" />;',
      'const toggle = <Switch title="On" />;',
      "const map = <svg><title>Map</title></svg>;",
      'const chip = { hoverMessage: { value: "season" } };',
      'el.setAttribute("title", "Delete node");',
      'const dialog = <ConfirmDialog title="Delete it?" />;',
      'const tab = <Tab title="Code" />;',
      'const label = "title=";',
      "// data-tooltip-side=\"right\" and tooltipSide, named in a comment, ask for no side",
      'const square = <button data-tooltip="View details" data-tooltip-side="right" />;',
      'const close = <button data-tooltip="Close" data-tooltip-side={"bottom"} />;',
      'const kind = <CatalogKindIcon kind="source" tooltipSide="right" />;',
      'const asks = { "data-tooltip-side": side };',
      'interface Asks { "data-tooltip-side"?: string }',
      'el.setAttribute("data-tooltip-side", "right");',
      'const chart = <div data-tooltip="zip: 60614" data-tooltip-side="pointer" />;',
      'el.setAttribute("data-tooltip-side", "pointer");',
      'const asked = el.getAttribute("data-tooltip-side");',
      'const watched = ["data-tooltip", "data-tooltip-side"];',
    ].join("\n");
    const rules = findings(path.join(SRC, "probe.tsx"), probe).map((finding) => finding.rule);
    expect({
      import: rules.filter((rule) => rule === "import").length,
      title: rules.filter((rule) => rule === "title").length,
      hoverMessage: rules.filter((rule) => rule === "hoverMessage").length,
      side: rules.filter((rule) => rule === "side").length,
    }).toEqual({ import: 4, title: 8, hoverMessage: 1, side: 8 });

    // A chart's marks alone go to the pointer: Vega's tooltip handler may ask
    // for it, where the probe above, any other file, may not; and any other
    // side asked there is still a side.
    const chart = [
      'el.setAttribute("data-tooltip-side", "pointer");',
      'const asks = { "data-tooltip-side": "pointer" };',
      'el.setAttribute("data-tooltip-side", "right");',
    ].join("\n");
    expect(findings(path.join(SRC, CHART_TOOLTIP), chart).map((finding) => finding.rule)).toEqual(["side"]);

    const editors = [
      'import Editor from "@monaco-editor/react";',
      'import CurioEditor from "./components/editing/Editor";',
      'import Other from "./components/Editor";',
      "const on = <Editor options={{ fontSize: 13, ...look.editorOptions }} />;",
      "const off = <Editor options={{ fontSize: 13, hover: { enabled: false } }} />;",
      "const mine = <CurioEditor options={{ fontSize: 13 }} />;",
      "const mineOff = <CurioEditor options={{ hover: { enabled: false } }} />;",
      "const none = <Other options={{ fontSize: 13 }} />;",
    ].join("\n");
    expect(editorHovers(path.join(SRC, "probe.tsx"), editors)).toEqual({ editors: 4, hoverOff: 2 });
  });

  test("no element carries a native title", () => {
    expect(of("title")).toEqual([]);
  });

  test("no other tooltip is imported", () => {
    expect(of("import")).toEqual([]);
  });

  test("no Monaco decoration carries a hoverMessage", () => {
    expect(of("hoverMessage")).toEqual([]);
  });

  test("no element asks its tooltip for a side; a chart's alone goes to the pointer", () => {
    expect(of("side")).toEqual([]);
  });

  test("every Monaco editor turns its own hover off, in its own options", () => {
    const editors = files
      .filter((file) => /@monaco-editor\/react|\/Editor["']/.test(read(file)))
      .map((file) => ({ file: relative(file), ...editorHovers(file, read(file)) }))
      .filter((editor) => editor.editors > 0);
    expect(editors.map((editor) => editor.file)).toEqual(expect.arrayContaining(EDITORS));
    expect(editors.filter((editor) => editor.hoverOff < editor.editors).map((editor) => editor.file)).toEqual([]);
  });

  test("each exception names files that are there, and says why", () => {
    for (const exception of EXCEPTIONS) {
      expect({ under: exception.under, there: fs.existsSync(path.join(SRC, exception.under)) }).toEqual({
        under: exception.under,
        there: true,
      });
      expect(exception.reason).not.toBe("");
    }
  });
});
