/**
 * A narrow node's header shows its title (`useHeaderFit`), a step at a time:
 * the pills go compact only while the title would show less than its floor
 * beside them whole, then the tools step aside only while it would still show
 * less beside compact pills; each step is undone, the last first, once the
 * header has room for the title's floor without it. The layout is faked: jsdom
 * measures nothing.
 */
import React, { useState } from "react";
import { act, render, screen } from "@testing-library/react";

import { TITLE_FLOOR_PX, useHeaderFit } from "../../components/nodes/useHeaderFit";

/** What the fake layout measures: the header's width, the title's whole width,
 *  and how much of it shows beside the whole pills, beside compact ones, and
 *  beside compact ones with the tools aside. */
const layout = { header: 340, whole: 250, besideWhole: 0, besideCompact: 60, besideAside: 200 };

/** Every fake ResizeObserver made, with the elements it watches now. */
const observers: Array<{ callback: () => void; watched: Set<Element> }> = [];
class FakeResizeObserver {
  private readonly made: { callback: () => void; watched: Set<Element> };
  constructor(callback: () => void) {
    this.made = { callback, watched: new Set() };
    observers.push(this.made);
  }
  observe(element: Element) {
    this.made.watched.add(element);
  }
  disconnect() {
    this.made.watched.clear();
  }
}

/** A header; with *editing*, its title's field stands in the title's place,
 *  as EditableNodeHeaderLabel's does. */
function Header({ resetKey = "title", editing = false }: { resetKey?: string; editing?: boolean }) {
  const [header, setHeader] = useState<HTMLElement | null>(null);
  const { pillsCompact, toolsAside } = useHeaderFit(header, resetKey);
  return (
    <div ref={setHeader} data-testid="header">
      <span data-curio-node-title-box="true" data-testid="title-box">
        {editing ? (
          <input aria-label="Node title" defaultValue="Mean accumulated shadow by scenario" />
        ) : (
          <span data-curio-node-title="true">Mean accumulated shadow by scenario</span>
        )}
      </span>
      <span data-testid="pills" data-compact={pillsCompact ? "true" : "false"}>
        {pillsCompact ? "icon" : "VIZ PACKAGE"}
      </span>
      <span data-testid="tools" data-aside={toolsAside ? "true" : "false"} />
    </div>
  );
}

const compactPills = () => screen.getByTestId("pills").getAttribute("data-compact") === "true";
const toolsAside = () => screen.getByTestId("tools").getAttribute("data-aside") === "true";

/** The observers that watch *element* told that it changed size. */
const sizeChanged = (element: Element) =>
  act(() => {
    observers.filter(({ watched }) => watched.has(element)).forEach(({ callback }) => callback());
  });

/** The header changed size, to *width*. */
const resize = (width: number) => {
  layout.header = width;
  sizeChanged(screen.getByTestId("header"));
};

beforeAll(() => {
  (globalThis as any).ResizeObserver = FakeResizeObserver;
  Object.defineProperty(HTMLElement.prototype, "clientWidth", {
    configurable: true,
    get(this: HTMLElement) {
      if (this.dataset.testid === "header") return layout.header;
      if (this.hasAttribute("data-curio-node-title")) {
        // A header not laid out (a minimized node's) lays out nothing in it.
        if (layout.header === 0) return 0;
        const header = this.closest('[data-testid="header"]');
        const pills = header?.querySelector('[data-testid="pills"]');
        const tools = header?.querySelector('[data-testid="tools"]');
        if (tools?.getAttribute("data-aside") === "true") return layout.besideAside;
        return pills?.getAttribute("data-compact") === "true" ? layout.besideCompact : layout.besideWhole;
      }
      return 0;
    },
  });
  Object.defineProperty(HTMLElement.prototype, "scrollWidth", {
    configurable: true,
    get(this: HTMLElement) {
      if (!this.hasAttribute("data-curio-node-title")) return 0;
      return layout.header === 0 ? 0 : layout.whole;
    },
  });
});

afterAll(() => {
  delete (globalThis as any).ResizeObserver;
  delete (HTMLElement.prototype as any).clientWidth;
  delete (HTMLElement.prototype as any).scrollWidth;
});

beforeEach(() => {
  observers.length = 0;
  Object.assign(layout, { header: 340, whole: 250, besideWhole: 0, besideCompact: 60, besideAside: 200 });
});

test("a narrow header shows its pills compact, so its title shows", () => {
  render(<Header />);
  expect(compactPills()).toBe(true);
});

test("a header with room for both keeps its pills whole", () => {
  layout.besideWhole = TITLE_FLOOR_PX + 80;
  render(<Header />);
  expect(compactPills()).toBe(false);
});

test("a short title that shows whole keeps the pills whole", () => {
  Object.assign(layout, { whole: 30, besideWhole: 30 });
  render(<Header />);
  expect(compactPills()).toBe(false);
});

test("compact pills are whole again once the header has room for them and the title's floor, not before", () => {
  render(<Header />);
  expect(compactPills()).toBe(true);
  // The pills went compact on a 340 px header with the title at 0: whole, they
  // fit back beside the floor at 340 + 64.
  resize(340 + TITLE_FLOOR_PX - 10);
  expect(compactPills()).toBe(true);
  layout.besideWhole = TITLE_FLOOR_PX + 10;
  resize(340 + TITLE_FLOOR_PX + 10);
  expect(compactPills()).toBe(false);
});

test("a header whose title shows less than its floor beside compact pills sets its tools aside too", () => {
  // Beside compact pills the title shows 60 px, short of its 64 px floor.
  render(<Header />);
  expect(compactPills()).toBe(true);
  expect(toolsAside()).toBe(true);
});

test("a header whose title shows its floor beside compact pills keeps its tools in the row", () => {
  layout.besideCompact = TITLE_FLOOR_PX + 16;
  render(<Header />);
  expect(compactPills()).toBe(true);
  expect(toolsAside()).toBe(false);
});

test("a header with room for its title keeps its pills whole and its tools in the row", () => {
  layout.besideWhole = TITLE_FLOOR_PX + 80;
  render(<Header />);
  expect(compactPills()).toBe(false);
  expect(toolsAside()).toBe(false);
});

test("a short title that shows whole beside compact pills keeps the tools in the row", () => {
  // Whole at 40 px, it shows whole beside compact pills: its floor is its width.
  Object.assign(layout, { whole: 40, besideWhole: 10, besideCompact: 40 });
  render(<Header />);
  expect(compactPills()).toBe(true);
  expect(toolsAside()).toBe(false);
});

test("tools set aside come back into the row once the header has room for the title's floor beside them, not before", () => {
  render(<Header />);
  expect(toolsAside()).toBe(true);
  // They stepped aside on a 340 px header with the title at 60 beside compact
  // pills: back in the row, the title reaches its floor at 340 + 4.
  resize(340 + (TITLE_FLOOR_PX - 60) - 1);
  expect(toolsAside()).toBe(true);
  layout.besideCompact = TITLE_FLOOR_PX + 1;
  resize(340 + (TITLE_FLOOR_PX - 60) + 1);
  expect(toolsAside()).toBe(false);
  expect(compactPills()).toBe(true);
});

test("the title is measured again when what sits beside it grows, though the header keeps its width", () => {
  // Room at first, then something beside the title takes room from it. Only
  // the title's box reports a change, not the header: the header takes both
  // steps.
  layout.besideWhole = TITLE_FLOOR_PX + 80;
  render(<Header />);
  expect(compactPills()).toBe(false);
  layout.besideWhole = 20;
  sizeChanged(screen.getByTestId("title-box"));
  expect(compactPills()).toBe(true);
  expect(toolsAside()).toBe(true);
});

test("a new key, such as a new title or another run status, measures the header anew from its first step", () => {
  const { rerender } = render(<Header />);
  expect(toolsAside()).toBe(true);
  // A shorter title that shows whole beside the whole pills.
  Object.assign(layout, { whole: 40, besideWhole: 40 });
  rerender(<Header resetKey="a shorter title" />);
  expect(compactPills()).toBe(false);
  expect(toolsAside()).toBe(false);
});

test("a new key while the title is edited keeps the steps, and the title's return measures the header anew", async () => {
  const { rerender } = render(<Header />);
  expect(toolsAside()).toBe(true);
  // A run ends while the title is edited: its field stands in its place, and
  // there is no title to measure.
  rerender(<Header resetKey="title|done" editing />);
  expect(compactPills()).toBe(true);
  expect(toolsAside()).toBe(true);
  // The edit ends with no size changed, and the header now has room for the
  // title beside the whole pills: the title's return alone measures it anew.
  layout.besideWhole = TITLE_FLOOR_PX + 80;
  await act(async () => {
    rerender(<Header resetKey="title|done" />);
  });
  expect(compactPills()).toBe(false);
  expect(toolsAside()).toBe(false);
});

test("a new key while the header is not laid out keeps the steps until it is", () => {
  const { rerender } = render(<Header />);
  expect(toolsAside()).toBe(true);
  // A run ends while the node is minimized, its header 0 px wide.
  layout.header = 0;
  rerender(<Header resetKey="title|done" />);
  expect(compactPills()).toBe(true);
  expect(toolsAside()).toBe(true);
  // Opened again, its header has room for the title beside the whole pills.
  layout.besideWhole = TITLE_FLOOR_PX + 80;
  resize(340);
  expect(compactPills()).toBe(false);
  expect(toolsAside()).toBe(false);
});
