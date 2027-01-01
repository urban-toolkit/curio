/**
 * A narrow node's header shows its title (`useHeaderFit`), a step at a time,
 * each taken only while the title would show less than its floor beside the
 * header's tools: the pills go compact, the tabs are icons, the tabs and
 * Minimize are in the node's menu alone, and last so are Rename and Delete
 * node. Each step is undone, the last first, once the header has room for the
 * title's floor without it. The title's room is worked out from the other
 * parts, the hidden tools among them, so the steps are the same with the
 * pointer over the node and away from it. The layout is faked: jsdom measures
 * nothing.
 */
import React, { useState } from "react";
import { act, render, screen } from "@testing-library/react";

import { TITLE_FLOOR_PX, useHeaderFit, type HeaderFit } from "../../components/nodes/useHeaderFit";

/** What the fake layout measures: the header's width, the title's whole width,
 *  and each other part's, by what the header draws of it. */
const LAYOUT = {
  header: 525,
  whole: 250,
  playAndIcon: 48,
  pencil: 26,
  pills: 60,
  compactPills: 24,
  // One place with the tools, as wide as the wider.
  status: 39,
  tabWords: 240,
  tabIcons: 150,
  menuAndBin: 70,
  menuAlone: 26,
};
const layout: Record<string, number> = { ...LAYOUT };

/** The least header each step leaves the title its floor in, from the widths above. */
const NEEDS = {
  whole: TITLE_FLOOR_PX + 48 + 26 + 60 + 240,
  compact: TITLE_FLOOR_PX + 48 + 26 + 24 + 240,
  icons: TITLE_FLOOR_PX + 48 + 26 + 24 + 150,
  inMenu: TITLE_FLOOR_PX + 48 + 26 + 24 + 70,
};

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

let fit: HeaderFit;

/** A header as NodeHeader draws it; with *editing*, its title's field stands in
 *  the title's place, as EditableNodeHeaderLabel's does. */
function Header({ resetKey = "title", editing = false, tabs = ["widgets", "grammar", "output"] }: {
  resetKey?: string;
  editing?: boolean;
  tabs?: string[];
}) {
  const [header, setHeader] = useState<HTMLElement | null>(null);
  fit = useHeaderFit(header, resetKey);
  return (
    <div ref={setHeader} data-testid="header">
      <span data-part="playAndIcon" />
      <span data-curio-node-title-box="true">
        {editing ? (
          <input aria-label="Node title" defaultValue="Mean accumulated shadow by scenario" />
        ) : (
          <span data-curio-node-title="true">Mean accumulated shadow by scenario</span>
        )}
      </span>
      {fit.bare ? null : <span data-part="pencil" />}
      <span data-part={fit.pillsCompact ? "compactPills" : "pills"} />
      <span data-curio-header-end="true">
        {fit.bare ? null : <span data-part="status" data-curio-node-status-word="true" />}
        <span
          data-testid="tools"
          data-part={fit.bare ? "menuAlone" : fit.tabsInMenu ? "menuAndBin" : fit.tabIcons ? "tabIcons" : "tabWords"}
        >
          {tabs.map((key) => <a key={key} data-rr-ui-event-key={key} />)}
        </span>
      </span>
    </div>
  );
}

/** How many steps the header takes: 0 whole, 1 compact pills, 2 tabs as
 *  icons, 3 tabs in the menu, 4 bare. Each comes with those before it. */
function steps(): number {
  const taken = [fit.pillsCompact, fit.tabIcons, fit.tabsInMenu, fit.bare];
  expect(taken).toEqual([...taken].sort((a, b) => Number(b) - Number(a)));
  return taken.filter(Boolean).length;
}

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
      // With the pointer away, the title runs over the hidden tools: what it
      // shows then says nothing of its room beside them.
      return this.hasAttribute("data-curio-node-title") && layout.header > 0 ? layout.whole : 0;
    },
  });
  Object.defineProperty(HTMLElement.prototype, "scrollWidth", {
    configurable: true,
    get(this: HTMLElement) {
      return this.hasAttribute("data-curio-node-title") && layout.header > 0 ? layout.whole : 0;
    },
  });
  Object.defineProperty(HTMLElement.prototype, "offsetWidth", {
    configurable: true,
    get(this: HTMLElement) {
      return layout.header > 0 ? layout[this.dataset.part ?? ""] ?? 0 : 0;
    },
  });
});

afterAll(() => {
  delete (globalThis as any).ResizeObserver;
  delete (HTMLElement.prototype as any).clientWidth;
  delete (HTMLElement.prototype as any).scrollWidth;
  delete (HTMLElement.prototype as any).offsetWidth;
});

beforeEach(() => {
  observers.length = 0;
  Object.assign(layout, LAYOUT);
});

test.each([
  ["keeps its pills whole and its tabs in words", NEEDS.whole, 0],
  ["has compact pills", NEEDS.whole - 1, 1],
  ["still has room for its tabs in words beside compact pills", NEEDS.compact, 1],
  ["has its tabs as icons", NEEDS.compact - 1, 2],
  ["still has room for its tabs", NEEDS.icons, 2],
  ["has its tabs and Minimize in its menu alone", NEEDS.icons - 1, 3],
  ["still has room for the pencil, the status and Delete node", NEEDS.inMenu, 3],
  ["has no pencil, status or Delete node", NEEDS.inMenu - 1, 4],
])("a header that %s: %i px wide", (_what, width, taken) => {
  layout.header = width;
  render(<Header />);
  expect(steps()).toBe(taken);
});

test("a short title that shows whole keeps the pills whole", () => {
  Object.assign(layout, { header: NEEDS.whole - TITLE_FLOOR_PX + 30, whole: 30 });
  render(<Header />);
  expect(steps()).toBe(0);
});

test("a short title that shows whole beside compact pills keeps the tabs in words", () => {
  // Whole at 40 px, its floor is its width.
  Object.assign(layout, { header: NEEDS.compact - TITLE_FLOOR_PX + 40, whole: 40 });
  render(<Header />);
  expect(steps()).toBe(1);
});

test("a header made wider undoes each step once it has room for the title's floor without it, not before", () => {
  layout.header = 200;
  render(<Header />);
  expect(steps()).toBe(4);
  for (const [width, left] of [
    [NEEDS.inMenu, 3],
    [NEEDS.icons, 2],
    [NEEDS.compact, 1],
    [NEEDS.whole, 0],
  ]) {
    resize(width - 1);
    expect(steps()).toBe(left + 1);
    resize(width);
    expect(steps()).toBe(left);
  }
});

test("the header is measured again when what sits beside the title grows, though the header keeps its width", () => {
  // Room at first, with the editor's tabs not there yet. Only the tools report
  // a change, not the header.
  Object.assign(layout, { header: NEEDS.icons, tabWords: 60 });
  render(<Header />);
  expect(steps()).toBe(0);
  layout.tabWords = LAYOUT.tabWords;
  sizeChanged(screen.getByTestId("tools"));
  expect(steps()).toBe(2);
});

test("a status word wider than the tools, as Needs a package beside the few a read-only canvas has, takes the room it needs", () => {
  Object.assign(layout, { header: NEEDS.whole, status: LAYOUT.tabWords });
  const { unmount } = render(<Header />);
  expect(steps()).toBe(0);
  unmount();
  layout.status = LAYOUT.tabWords + 1;
  render(<Header />);
  expect(steps()).toBe(1);
});

test("a tab that goes measures the header anew, though the tabs are in the menu and no size changes", async () => {
  layout.header = NEEDS.icons - 1;
  const { rerender } = render(<Header />);
  expect(steps()).toBe(3);
  // One tab is left, which has room as a word.
  layout.tabWords = 60;
  await act(async () => {
    rerender(<Header tabs={["output"]} />);
  });
  expect(steps()).toBe(0);
});

test("a new key, such as a new title or a pill gone, measures the header anew from its first step", () => {
  layout.header = NEEDS.whole - TITLE_FLOOR_PX + 40;
  const { rerender } = render(<Header />);
  expect(steps()).toBe(1);
  // A shorter title that shows whole beside the whole pills.
  layout.whole = 40;
  rerender(<Header resetKey="a shorter title" />);
  expect(steps()).toBe(0);
});

test("a new key while the title is edited keeps the steps, and the title's return measures the header anew", async () => {
  layout.header = NEEDS.icons;
  const { rerender } = render(<Header />);
  expect(steps()).toBe(2);
  // The dataset's pill goes while the title is edited: its field stands in its
  // place, and there is no title to measure.
  rerender(<Header resetKey="title|no pill" editing />);
  expect(steps()).toBe(2);
  // The edit ends with no size changed, and the header now has room for the
  // title beside words: the title's return alone measures it anew.
  Object.assign(layout, { pills: 0, tabWords: 60 });
  await act(async () => {
    rerender(<Header resetKey="title|no pill" />);
  });
  expect(steps()).toBe(0);
});

test("a new key while the header is not laid out keeps the steps until it is", () => {
  layout.header = NEEDS.icons;
  const { rerender } = render(<Header />);
  expect(steps()).toBe(2);
  // The node is minimized, its header 0 px wide.
  layout.header = 0;
  rerender(<Header resetKey="title|no pill" />);
  expect(steps()).toBe(2);
  // Opened again, its header has room for the title beside words.
  Object.assign(layout, { pills: 0, tabWords: 60 });
  resize(NEEDS.icons);
  expect(steps()).toBe(0);
});
