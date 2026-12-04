/**
 * An X that closes or dismisses says its name on hover, in the one Curio
 * tooltip, as the pin beside a drawer's X and the chat's own X already did:
 * its `data-tooltip` is the name its `aria-label` gives it, word for word.
 *
 * - The source: every button whose face is only an X (the glyph, or Font
 *   Awesome's xmark) has a name, since the glyph is none, and its tooltip says
 *   that name when the X closes or dismisses. An X that removes or detaches
 *   something is another control. Read with the TypeScript parser, as
 *   noOtherTooltips.test.ts reads the code.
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

/** The faces of an X: its glyphs, and Font Awesome's icons of it. */
const X_GLYPHS = ["×", "✕", "✖", "&times;"];
const X_ICONS = ["faXmark", "faTimes", "faClose", "faCircleXmark", "faRectangleXmark"];

/** *element*'s attribute *name*, if it has it. */
function attribute(element: ts.JsxOpeningLikeElement, name: string, source: ts.SourceFile): ts.JsxAttribute | undefined {
  return element.attributes.properties.find(
    (a): a is ts.JsxAttribute => ts.isJsxAttribute(a) && a.name.getText(source) === name,
  );
}

/** What *attr* says as the source writes it: a string's text, or its expression's code. */
function written(attr: ts.JsxAttribute | undefined, source: ts.SourceFile): string | null {
  const value = attr?.initializer;
  const expression = value && ts.isJsxExpression(value) ? value.expression : value;
  if (!expression) return null;
  return ts.isStringLiteralLike(expression) ? JSON.stringify(expression.text) : expression.getText(source);
}

/**
 * Whether the X its name *name* names closes or dismisses: the name says so,
 * or is held where the source does not spell it out (DrawerHeader's).
 */
function closes(name: ts.JsxAttribute): boolean {
  const value = name.initializer;
  const expression = value && ts.isJsxExpression(value) ? value.expression : value;
  if (!expression) return false;
  const lead = ts.isStringLiteralLike(expression)
    ? expression.text
    : ts.isTemplateExpression(expression)
      ? expression.head.text
      : null;
  return lead === null || /^(Close|Dismiss)\b/.test(lead);
}

/** Whether *button* shows nothing but an X: a glyph, or Font Awesome's. */
function isX(button: ts.JsxElement, source: ts.SourceFile): boolean {
  const face = button.children.filter(
    (child) =>
      !(ts.isJsxText(child) && child.containsOnlyTriviaWhiteSpaces) && !(ts.isJsxExpression(child) && !child.expression),
  );
  if (face.length !== 1) return false;
  const [only] = face;
  if (ts.isJsxText(only)) return X_GLYPHS.includes(only.text.trim());
  if (!ts.isJsxSelfClosingElement(only) || only.tagName.getText(source) !== "FontAwesomeIcon") return false;
  const icon = attribute(only, "icon", source)?.initializer;
  const expression = icon && ts.isJsxExpression(icon) ? icon.expression : undefined;
  return !!expression && ts.isIdentifier(expression) && X_ICONS.includes(expression.text);
}

interface XFinding {
  /** "unnamed": its glyph is all the name it has. "untold": its tooltip is not its name. */
  problem: "unnamed" | "untold";
  at: string;
}

/** How many X buttons *text*, the file *file*, holds, and what is wrong with each. */
function xButtons(file: string, text: string): { xs: number; found: XFinding[] } {
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: XFinding[] = [];
  let xs = 0;
  const visit = (node: ts.Node): void => {
    if (ts.isJsxElement(node) && node.openingElement.tagName.getText(source) === "button" && isX(node, source)) {
      xs += 1;
      const opening = node.openingElement;
      const at = `${relative(file)}:${source.getLineAndCharacterOfPosition(opening.getStart(source)).line + 1}`;
      const name = attribute(opening, "aria-label", source);
      if (!name) found.push({ problem: "unnamed", at });
      else if (closes(name) && written(attribute(opening, "data-tooltip", source), source) !== written(name, source)) {
        found.push({ problem: "untold", at });
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return { xs, found };
}

describe("every X that closes or dismisses says its name on hover", () => {
  const files = tsxFiles();
  const results = files.map((file) => ({ file: relative(file), ...xButtons(file, fs.readFileSync(file, "utf8")) }));

  test("reads the app's code, and finds its Xs", () => {
    // A guard on the guard: if the walk stopped short, the rule below would pass.
    expect(files.length).toBeGreaterThan(250);
    // The chat's X said its name on hover before any other X did.
    expect(results.filter((result) => result.xs > 0).map((result) => result.file)).toEqual(
      expect.arrayContaining(["components/ModalShell.tsx", "components/agents/attach/chat/ChatHeader.tsx"]),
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

  test("each X is named, and its tooltip says that name", () => {
    expect(results.flatMap((result) => result.found)).toEqual([]);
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
