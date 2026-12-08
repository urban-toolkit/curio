/**
 * An X that closes or dismisses says its name on hover, in the one Curio
 * tooltip, as the chat's own X already did: its `data-tooltip` is the name its
 * `aria-label` gives it, word for word.
 *
 * - The source: every control whose face is only an X has a name, since the
 *   glyph is none, and its tooltip says that name when the X closes or
 *   dismisses. A control is a button, a component named for one, or an element
 *   whose role is button; its X is the glyph, as text or as a string, an icon
 *   of one (Font Awesome's xmark, or an icon component named for an X), or
 *   either inside a wrapper such as a span. A name, or a glyph or an icon's
 *   definition, that the file holds in a const is read through to its value.
 *   An X that removes or detaches something is another control. Read with the
 *   TypeScript parser, as noOtherTooltips.test.ts reads the code.
 * - A library's X: no header or alert of react-bootstrap draws an X that takes
 *   a tooltip. A toast's header draws one unless its `closeButton` is false; a
 *   dialog's or a side panel's header draws one when its `closeButton` is on,
 *   an alert when it is dismissible. A `CloseButton` on its own would take
 *   one, but no guard reads it for a name, so it is listed too. The toast
 *   turns its header's X off and draws its own.
 * - On screen: the X of a drawer's header and of a browse page's details
 *   drawer open their tooltips below them, since under the top bar one above
 *   would lie over the account's Sign out and take its click; a dialog's X
 *   says Close to the keyboard, and its tooltip goes with the dialog it closes.
 */
import fs from "fs";
import path from "path";
import React from "react";
import ts from "typescript";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import ModalShell from "../../../components/ModalShell";
import { HeaderDrawer } from "../../../components/layout/HeaderDrawer";
import { DrawerHeader } from "../../../components/packages/publishing/DrawerHeader";
import { TooltipLayer } from "../../../components/tooltip/TooltipLayer";
import { resetTooltipStore } from "../../../components/tooltip/tooltipStore";
import { CatalogBrowseDrawerBody } from "../../../pages/catalog/CatalogBrowseDrawerBody";
import { getByTooltip } from "../../_support/tooltips";

const SRC = path.resolve(__dirname, "../../..");

const relative = (file: string) => path.relative(SRC, file).split(path.sep).join("/");

/** Every TSX file under src/, the tests and the Jest mocks left out. */
function tsxFiles(dir: string = SRC): string[] {
  const files: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (full !== path.join(SRC, "tests") && entry.name !== "jestMocks") files.push(...tsxFiles(full));
    } else if (entry.name.endsWith(".tsx") && !/\.(test|spec)\.tsx$/.test(entry.name)) {
      files.push(full);
    }
  }
  return files;
}

/** The glyphs of an X, as a page shows them: `&times;` in JSX text is ×. */
const X_GLYPHS = ["×", "✕", "✖", "✗", "✘", "⨯", "❌"];
/** Font Awesome's icons of an X. */
const X_ICONS = ["faXmark", "faTimes", "faClose", "faCircleXmark", "faRectangleXmark", "faSquareXmark"];
/** An icon component named for an X: MUI's CloseIcon or ClearIcon, an XIcon, an IconX. */
const X_ICON_COMPONENTS =
  /^(?:Close|Clear|Cancel|Cross|Times|X|Xmark|XMark)(?:Rounded|Outlined|Sharp)?Icon$|^Icon(?:Close|Cross|Times|X|Xmark|XMark)$/;

/** *element*'s attribute *name*, if it has it. */
function attribute(element: ts.JsxOpeningLikeElement, name: string, source: ts.SourceFile): ts.JsxAttribute | undefined {
  return element.attributes.properties.find(
    (a): a is ts.JsxAttribute => ts.isJsxAttribute(a) && a.name.getText(source) === name,
  );
}

/** *text*, JSX text, with its character references read as the page reads them: `&times;` is ×, `&#x2715;` is ✕. */
function referencesRead(text: string): string {
  return text.replace(/&(?:#x([0-9a-f]+)|#(\d+)|(\w+));/gi, (whole: string, hex?: string, decimal?: string, name?: string) => {
    if (hex) return String.fromCodePoint(parseInt(hex, 16));
    if (decimal) return String.fromCodePoint(parseInt(decimal, 10));
    return name === "times" ? "×" : whole;
  });
}

/** Whether the binding *binding* declares *name*: as itself, or inside a pattern it takes apart. */
function binds(binding: ts.BindingName, name: string): boolean {
  if (ts.isIdentifier(binding)) return binding.text === name;
  return binding.elements.some((element) => !ts.isOmittedExpression(element) && binds(element.name, name));
}

/**
 * The value of the const *name* names where *at* reads it: the nearest scope
 * that declares the name. Undefined when that is a parameter (a prop), a `let`,
 * a const taken apart from an object, or nothing in the file.
 */
function constValue(name: string, at: ts.Node): ts.Expression | undefined {
  for (let scope: ts.Node | undefined = at.parent; scope; scope = scope.parent) {
    if (ts.isFunctionLike(scope) && scope.parameters.some((parameter) => binds(parameter.name, name))) return undefined;
    const statements = ts.isSourceFile(scope) || ts.isBlock(scope) || ts.isModuleBlock(scope) ? scope.statements : [];
    for (const statement of statements) {
      if (!ts.isVariableStatement(statement)) continue;
      const declaration = statement.declarationList.declarations.find((each) => binds(each.name, name));
      if (!declaration) continue;
      const isConst = (statement.declarationList.flags & ts.NodeFlags.Const) !== 0;
      return isConst && ts.isIdentifier(declaration.name) ? declaration.initializer : undefined;
    }
  }
  return undefined;
}

/**
 * What *expression* says, word for word: a string's text; a template's, each
 * part it holds read the same way; a const of the file, read through to its
 * value; and anything else as `${its code}`, which only the same code matches.
 */
function words(expression: ts.Expression, source: ts.SourceFile, through: ReadonlySet<string> = new Set()): string {
  if (ts.isParenthesizedExpression(expression) || ts.isAsExpression(expression) || ts.isSatisfiesExpression(expression)) {
    return words(expression.expression, source, through);
  }
  if (ts.isStringLiteralLike(expression)) return expression.text;
  if (ts.isTemplateExpression(expression)) {
    return (
      expression.head.text +
      expression.templateSpans.map((span) => words(span.expression, source, through) + span.literal.text).join("")
    );
  }
  if (ts.isIdentifier(expression) && !through.has(expression.text)) {
    const value = constValue(expression.text, expression);
    if (value) return words(value, source, new Set([...through, expression.text]));
  }
  return `\${${expression.getText(source)}}`;
}

/** What *element*'s attribute *name* says (`words`), or null when it has none. */
function says(element: ts.JsxOpeningLikeElement, name: string, source: ts.SourceFile): string | null {
  const attr = attribute(element, name, source);
  if (!attr) return null;
  const value = attr.initializer;
  if (!value) return "${true}";
  const expression = ts.isJsxExpression(value) ? value.expression : value;
  return expression ? words(expression, source) : null;
}

/**
 * Whether an X named *name* closes or dismisses: its name says so, or its
 * first words are not in the file (a prop's, as DrawerHeader's), so it is held
 * to the rule.
 */
function closes(name: string): boolean {
  const lead = name.trimStart();
  return lead.startsWith("${") || /^(Close|Dismiss)\b/.test(lead);
}

/** *children* without blank text and empty expressions (a comment): what the page shows. */
function face(children: ts.NodeArray<ts.JsxChild>): ts.JsxChild[] {
  return children.filter(
    (child) =>
      !(ts.isJsxText(child) && child.containsOnlyTriviaWhiteSpaces) && !(ts.isJsxExpression(child) && !child.expression),
  );
}

/** Whether *element* is an icon of an X: one handed an X's icon (Font Awesome's), or a component named for an X. */
function isXIcon(element: ts.JsxOpeningLikeElement, source: ts.SourceFile): boolean {
  if (X_ICON_COMPONENTS.test(element.tagName.getText(source).split(".").pop() ?? "")) return true;
  const icon = says(element, "icon", source);
  const named = icon === null ? null : /^\$\{(?:[\w$]+\.)*([\w$]+)\}$/.exec(icon);
  return !!named && X_ICONS.includes(named[1]);
}

/** Whether *child*, all a control's face, is an X: its glyph, as text or a string, an icon of one, or either in a wrapper. */
function isX(child: ts.JsxChild, source: ts.SourceFile): boolean {
  if (ts.isJsxText(child)) return X_GLYPHS.includes(referencesRead(child.text).trim());
  if (ts.isJsxExpression(child)) return !!child.expression && X_GLYPHS.includes(words(child.expression, source).trim());
  if (ts.isJsxSelfClosingElement(child)) return isXIcon(child, source);
  if (ts.isJsxElement(child) && isXIcon(child.openingElement, source)) return true;
  const inner = ts.isJsxElement(child) || ts.isJsxFragment(child) ? face(child.children) : [];
  return inner.length === 1 && isX(inner[0], source);
}

/** Whether *element* is a control: a button, a component named for one, or an element whose role is button. */
function isControl(element: ts.JsxOpeningLikeElement, source: ts.SourceFile): boolean {
  const tag = element.tagName.getText(source);
  return tag === "button" || /Button$/.test(tag) || says(element, "role", source) === "button";
}

/**
 * Whether *node* is a control that shows nothing but an X: one whose children
 * are an X, or an icon of an X that is a button itself (role="button"). A
 * component handed its icon as a prop, as HeaderIconButton and ApiKeysTab's
 * iconButton are, draws its button where the icon is a parameter, so the guard
 * does not read that button as an X; each names its own button and gives it
 * its tooltip.
 */
function isXControl(node: ts.Node, source: ts.SourceFile): node is ts.JsxElement | ts.JsxSelfClosingElement {
  if (ts.isJsxElement(node)) {
    if (!isControl(node.openingElement, source)) return false;
    const parts = face(node.children);
    return parts.length === 1 && isX(parts[0], source);
  }
  return ts.isJsxSelfClosingElement(node) && says(node, "role", source) === "button" && isXIcon(node, source);
}

interface XFinding {
  /** "unnamed": its glyph is all the name it has. "untold": its tooltip is not its name. */
  problem: "unnamed" | "untold";
  at: string;
}

/** How many X controls *text*, the file *file*, holds, and what is wrong with each. */
function xButtons(file: string, text: string): { xs: number; found: XFinding[] } {
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: XFinding[] = [];
  let xs = 0;
  const visit = (node: ts.Node): void => {
    if (isXControl(node, source)) {
      xs += 1;
      const opening = ts.isJsxElement(node) ? node.openingElement : node;
      const at = `${relative(file)}:${source.getLineAndCharacterOfPosition(opening.getStart(source)).line + 1}`;
      const name = says(opening, "aria-label", source);
      if (name === null) found.push({ problem: "unnamed", at });
      else if (closes(name) && says(opening, "data-tooltip", source) !== name) found.push({ problem: "untold", at });
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return { xs, found };
}

/**
 * The parts of react-bootstrap that draw an X of their own, and the prop that
 * turns it on, with whether the part draws it when that prop is left out. The
 * guard reads the tag as written (`Toast.Header`, `Alert`, `CloseButton`),
 * never the file's imports, so an aliased import would be missed. A
 * `CloseButton` is that X on its own.
 */
const LIBRARY_XS = new Map<string, { prop: string; byDefault: boolean }>([
  ["Toast.Header", { prop: "closeButton", byDefault: true }],
  ["ToastHeader", { prop: "closeButton", byDefault: true }],
  ["Modal.Header", { prop: "closeButton", byDefault: false }],
  ["ModalHeader", { prop: "closeButton", byDefault: false }],
  ["Offcanvas.Header", { prop: "closeButton", byDefault: false }],
  ["OffcanvasHeader", { prop: "closeButton", byDefault: false }],
  ["Alert", { prop: "dismissible", byDefault: false }],
]);

/** Whether *part*, a `CloseButton` or a part LIBRARY_XS names, draws its X. Only a literal false turns it off. */
function drawsAnX(part: ts.JsxOpeningLikeElement, source: ts.SourceFile): boolean {
  const switchedBy = LIBRARY_XS.get(part.tagName.getText(source));
  // A CloseButton is the X itself.
  if (!switchedBy) return true;
  const prop = attribute(part, switchedBy.prop, source);
  if (!prop) return switchedBy.byDefault;
  const value = prop.initializer;
  const expression = value && ts.isJsxExpression(value) ? value.expression : value;
  return expression?.kind !== ts.SyntaxKind.FalseKeyword;
}

/** How many parts of react-bootstrap that can draw an X *text*, the file *file*, holds, and where each that does is. */
function libraryXs(file: string, text: string): { parts: number; drawn: string[] } {
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const drawn: string[] = [];
  let parts = 0;
  const visit = (node: ts.Node): void => {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tag = node.tagName.getText(source);
      if (tag === "CloseButton" || LIBRARY_XS.has(tag)) {
        parts += 1;
        if (drawsAnX(node, source)) {
          drawn.push(`${relative(file)}:${source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1}`);
        }
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return { parts, drawn };
}

describe("every X that closes or dismisses says its name on hover", () => {
  const files = tsxFiles();
  const results = files.map((file) => ({ file: relative(file), ...xButtons(file, fs.readFileSync(file, "utf8")) }));
  const library = files.map((file) => ({ file: relative(file), ...libraryXs(file, fs.readFileSync(file, "utf8")) }));

  test("reads the app's code, and finds its Xs", () => {
    // A guard on the guard: if the walk stopped short, the rule below would pass.
    expect(files.length).toBeGreaterThan(250);
    // The chat's X already said its name on hover on main. A widget's
    // choice is taken off by a span whose role is button.
    expect(results.filter((result) => result.xs > 0).map((result) => result.file)).toEqual(
      expect.arrayContaining([
        "components/ModalShell.tsx",
        "components/agents/attach/chat/ChatHeader.tsx",
        "components/editing/widgets/WidgetControl.tsx",
      ]),
    );
  });

  test("finds an X with no name, and one whose tooltip is not its name, and nothing else", () => {
    const probe = [
      'const a = <button aria-label="Close" onClick={close}><FontAwesomeIcon icon={faXmark} /></button>;',
      'const b = <button aria-label="Dismiss" data-tooltip="Dismiss" onClick={go}>×</button>;',
      "const c = <button onClick={go}>×</button>;",
      "const d = <button aria-label={label} data-tooltip={label}>✕</button>;",
      'const e = <button aria-label={`Close ${title}`} data-tooltip="Close">✕</button>;',
      "const f = <button aria-label={label}>✕</button>;",
      "const g = <button aria-label={`Remove ${name}`}>×</button>;",
      'const h = <button aria-label="Close dialog" data-tooltip="Close dialog">Close</button>;',
      'const i = <button className="scrim" aria-label="Dismiss Monitor" onClick={close} />;',
      'const j = <button aria-label="Dismiss">{/* the glyph */}\n  ×\n</button>;',
    ].join("\n");
    expect(xButtons(path.join(SRC, "probe.tsx"), probe)).toEqual({
      xs: 8,
      found: [
        { problem: "untold", at: "probe.tsx:1" },
        { problem: "unnamed", at: "probe.tsx:3" },
        { problem: "untold", at: "probe.tsx:5" },
        { problem: "untold", at: "probe.tsx:6" },
        { problem: "untold", at: "probe.tsx:10" },
      ],
    });
  });

  test("finds an X in a wrapper, as a string, as an icon, on a span that is a button, and named by a const", () => {
    const probe = [
      'const a = <button aria-label="Close"><span aria-hidden="true">×</span></button>;',
      'const b = <button aria-label="Close" data-tooltip="Close"><span aria-hidden="true">✕</span></button>;',
      'const c = <button aria-label="Dismiss">{"×"}</button>;',
      'const d = <button aria-label="Close" data-tooltip="Close">{"\\u2715"}</button>;',
      'const e = <IconButton aria-label="Close"><CloseIcon /></IconButton>;',
      'const f = <button aria-label="Close" data-tooltip="Close"><Icon icon={faTimes} /></button>;',
      'const g = <span role="button" aria-label="Close" onClick={close}>×</span>;',
      'const h = <span role="button" tabIndex={0} onClick={close}>&times;</span>;',
      'const i = <FontAwesomeIcon role="button" icon={faXmark} aria-label="Close" onClick={close} />;',
      'const CLOSE = "Close";',
      'const j = <button aria-label={CLOSE} data-tooltip="Close">×</button>;',
      "const k = <button aria-label={CLOSE}>×</button>;",
      "const l = <button aria-label={`${verb} the panel`}>×</button>;",
      "const REMOVE = `Remove ${name}`;",
      "const m = <button aria-label={REMOVE}>×</button>;",
      'const GLYPH = "×";',
      'const n = <button aria-label="Dismiss">{GLYPH}</button>;',
      "const X_ICON = faXmark;",
      'const o = <button aria-label="Close" data-tooltip="Close"><FontAwesomeIcon icon={X_ICON} /></button>;',
      'const p = <button aria-label="Close"><FontAwesomeIcon icon={X_ICON} /></button>;',
      'const q = <HeaderIconButton icon={faXmark} title="Delete node" onActivate={remove} />;',
      "const r = (label: string) => <button aria-label={label}>×</button>;",
    ].join("\n");
    expect(xButtons(path.join(SRC, "probe.tsx"), probe)).toEqual({
      xs: 17,
      found: [
        // A glyph in a span, as a string, and an icon component's X.
        { problem: "untold", at: "probe.tsx:1" },
        { problem: "untold", at: "probe.tsx:3" },
        { problem: "untold", at: "probe.tsx:5" },
        // On a span whose role is button, and an icon that is a button itself.
        { problem: "untold", at: "probe.tsx:7" },
        { problem: "unnamed", at: "probe.tsx:8" },
        { problem: "untold", at: "probe.tsx:9" },
        // Named by a const, or by a template that a part not in the file leads.
        { problem: "untold", at: "probe.tsx:12" },
        { problem: "untold", at: "probe.tsx:13" },
        // A glyph and an icon held in a const.
        { problem: "untold", at: "probe.tsx:17" },
        { problem: "untold", at: "probe.tsx:20" },
        // Named by a parameter: not in the file, so held to the rule.
        { problem: "untold", at: "probe.tsx:22" },
      ],
    });
  });

  test("each X is named, and its tooltip says that name", () => {
    expect(results.flatMap((result) => result.found)).toEqual([]);
  });

  test("reads the parts of react-bootstrap that can draw an X, the toast's header among them", () => {
    // A guard on the guard, as above: a walk that missed them would let the
    // rule below pass.
    expect(library.filter((result) => result.parts > 0).map((result) => result.file)).toEqual(
      expect.arrayContaining(["providers/ToastProvider.tsx"]),
    );
  });

  test("finds each part of react-bootstrap that draws an X, and none turned off", () => {
    const probe = [
      "const a = <Toast.Header><strong>Error</strong></Toast.Header>;",
      "const b = <Toast.Header />;",
      "const c = <Toast.Header closeButton={false}>Error</Toast.Header>;",
      "const d = <Toast.Header closeButton>Saved</Toast.Header>;",
      "const e = <Modal.Header closeButton>Details</Modal.Header>;",
      "const f = <Modal.Header>Details</Modal.Header>;",
      "const g = <Offcanvas.Header closeButton={open} />;",
      "const h = <CloseButton onClick={close} />;",
      'const i = <Alert variant="danger" dismissible onClose={hide}>Failed</Alert>;',
      'const j = <Alert variant="info">Saved</Alert>;',
      "const k = <ModalHeader closeButton={true}>Details</ModalHeader>;",
    ].join("\n");
    expect(libraryXs(path.join(SRC, "probe.tsx"), probe)).toEqual({
      parts: 11,
      drawn: [
        "probe.tsx:1",
        "probe.tsx:2",
        "probe.tsx:4",
        "probe.tsx:5",
        "probe.tsx:7",
        "probe.tsx:8",
        "probe.tsx:9",
        "probe.tsx:11",
      ],
    });
  });

  test("no part of react-bootstrap draws an X of its own", () => {
    // Turn the part's own X off and draw one that says its name, as the toast does.
    expect(library.flatMap((result) => result.drawn)).toEqual([]);
  });
});

/** The layer may place a tooltip in the animation frame after it decides to show it. */
const FRAME = 16;

const MOUSE = { pointerType: "mouse", isPrimary: true, pointerId: 1 };

/** The tooltips on screen. */
function shown(): HTMLElement[] {
  return Array.from(document.querySelectorAll<HTMLElement>('[role="tooltip"]'));
}

/** The one tooltip on screen, or null. */
function tooltip(): HTMLElement | null {
  const tips = shown();
  expect(tips.length).toBeLessThanOrEqual(1);
  return tips[0] ?? null;
}

/** What the tooltip on screen says. */
const said = () => (tooltip()?.textContent ?? "").trim();

/** Run the clock *ms* on, then whatever that started. */
async function advance(ms: number) {
  await act(async () => {
    jest.advanceTimersByTime(ms);
    for (let i = 0; i < 10; i += 1) await Promise.resolve();
  });
}

/** The mouse comes to rest on *el*. */
function hover(el: Element) {
  fireEvent.pointerOver(el, MOUSE);
  fireEvent.pointerMove(el, { ...MOUSE, clientX: 10, clientY: 10 });
}

/** A box on screen, as getBoundingClientRect gives one. */
function box(left: number, top: number, width: number, height: number): DOMRect {
  return { left, top, width, height, right: left + width, bottom: top + height, x: left, y: top, toJSON: () => ({}) };
}

describe("on screen", () => {
  beforeEach(() => {
    jest.useFakeTimers();
    resetTooltipStore();
  });

  afterEach(() => {
    act(() => resetTooltipStore());
    cleanup();
    jest.useRealTimers();
  });

  test("a drawer's X says its name below it: under the top bar, the bar's Sign out stays clear", async () => {
    render(
      <>
        <TooltipLayer />
        <DrawerHeader
          onClose={jest.fn()}
          onPinToggle={jest.fn()}
          kind="dataset"
          title="Data Catalog"
          titleId="data-catalog-title"
          subtitle={null}
          closeAriaLabel="Close Data Catalog drawer"
        />
      </>,
    );
    const close = screen.getByRole("button", { name: "Close Data Catalog drawer" });
    expect(getByTooltip(document.body, "Close Data Catalog drawer")).toBe(close);
    // Where Define scenario's X is, under the 65 px top bar: room above it.
    jest.spyOn(close, "getBoundingClientRect").mockReturnValue(box(952, 83, 28, 28));
    hover(close);
    await advance(400 + FRAME);
    expect(said()).toBe("Close Data Catalog drawer");
    expect(tooltip()?.dataset.placement).toBe("bottom");
  });

  test("a header drawer's X says Close and its title, the name it had", () => {
    render(
      <HeaderDrawer presented onRequestClose={jest.fn()} onExitComplete={() => undefined} title="Monitor" titleId="m" name="monitor">
        <p>Usage</p>
      </HeaderDrawer>,
    );
    const close = screen.getByRole("button", { name: "Close Monitor" });
    expect(getByTooltip(document.body, "Close Monitor")).toBe(close);
    expect(close).toHaveAttribute("data-tooltip-side", "bottom");
  });

  test("a browse page's details drawer's X says Close, below it", () => {
    render(
      <CatalogBrowseDrawerBody
        kind="dataset"
        headerTitle="Dataset details"
        onClose={jest.fn()}
        hero={null}
        title="Crimes"
        badges={null}
        subtitle="City of Chicago"
        metaLeft="CSV"
        metaRight=""
        fresh={false}
        infoLabel="About"
        infoRows={[]}
      />,
    );
    const close = screen.getByRole("button", { name: "Close" });
    expect(getByTooltip(document.body, "Close")).toBe(close);
    expect(close).toHaveAttribute("data-tooltip-side", "bottom");
  });

  test("a dialog's X says Close to the keyboard, and its tooltip goes with the dialog it closes", async () => {
    function Dialog() {
      const [open, setOpen] = React.useState(true);
      return open ? (
        <ModalShell onClose={() => setOpen(false)} label="Example">
          <p>Body</p>
        </ModalShell>
      ) : null;
    }
    render(
      <>
        <TooltipLayer />
        <Dialog />
      </>,
    );
    const close = screen.getByRole("button", { name: "Close" });
    expect(getByTooltip(document.body, "Close")).toBe(close);
    expect(close).not.toHaveAttribute("data-tooltip-side");

    // Tab brings the keyboard's focus to the X, and its tooltip shows at once.
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Tab", code: "Tab" });
    act(() => close.focus());
    await advance(FRAME);
    expect(said()).toBe("Close");

    // Enter clicks it with no pointer pressed, and the dialog goes, its X and
    // the focus with it: no blur comes, and the tooltip goes all the same.
    fireEvent.keyDown(close, { key: "Enter", code: "Enter" });
    fireEvent.click(close);
    expect(screen.queryByRole("dialog")).toBeNull();
    await advance(0);
    expect(shown()).toHaveLength(0);
  });
});
