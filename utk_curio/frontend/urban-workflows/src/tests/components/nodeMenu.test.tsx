/**
 * A node's menu: its rows, each there only where what it does can be done, and
 * where it opens, so that it never lies over its node. What a press in it does
 * to the node is nodeHeaderAndMenu.test.tsx's; that it shows a node's row in
 * its palette, nodeShownInItsPalette.test.tsx's.
 */
import { faCode, faEye } from "@fortawesome/free-solid-svg-icons";

// The menu reads the node registry, whose behaviors draw with Vega.
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

import { nodeMenuItems, placeNodeMenu, type NodeMenuRows } from "../../components/nodes/NodeMenu";

/** A chart from a package, on a canvas its viewer edits. */
const CHART: NodeMenuRows = {
  type: "Donuts",
  run: true,
  running: false,
  rename: true,
  settings: true,
  about: true,
  listedIn: "Node Catalog",
  provenance: true,
  savesOutput: null,
  pinned: false,
  tabs: [],
  fold: "Minimize",
  delete: true,
};
const labels = (over: Partial<NodeMenuRows> = {}) => nodeMenuItems({ ...CHART, ...over }).map((item) => item.label);

describe("a node's menu", () => {
  test("says in words what its header does and does not, Delete node last and apart", () => {
    expect(labels({ savesOutput: false })).toEqual([
      "Run this node",
      "Rename",
      "Node settings",
      "About Donuts",
      "Show in Node Catalog",
      "Provenance",
      "Save output",
      "Pin to dashboard",
      "Minimize",
      "Delete node",
    ]);
    const last = nodeMenuItems(CHART).at(-1)!;
    expect(last).toMatchObject({ id: "delete", destructive: true, apart: true });
    expect(nodeMenuItems(CHART).filter((item) => item.destructive || item.apart)).toHaveLength(1);
  });

  test.each<[string, Partial<NodeMenuRows>, string]>([
    ["a node with nothing to run, as a note", { run: false }, "Run this node"],
    ["a read-only canvas, which keeps the names", { rename: false }, "Rename"],
    ["a node of no package", { settings: false }, "Node settings"],
    ["a type that says nothing of itself", { about: false }, "About Donuts"],
    ["a type no palette lists here", { listedIn: null }, "Show in Node Catalog"],
    ["a type that turns its runs' list off", { provenance: false }, "Provenance"],
    ["a node that keeps its size, as a notebook cell", { fold: null }, "Minimize"],
    ["a canvas its viewer does not edit", { delete: false }, "Delete node"],
  ])("%s has no row for it", (_node, over, label) => {
    expect(labels()).toContain(label);
    expect(labels(over)).toEqual(labels().filter((one) => one !== label));
  });

  test("a chart, which has no output of its own to save, has no Save output", () => {
    expect(labels()).not.toContain("Save output");
  });

  test("Save output and Pin to dashboard say whether they are on", () => {
    const states = (over: Partial<NodeMenuRows>) =>
      nodeMenuItems({ ...CHART, ...over }).flatMap((item) => (item.checked === undefined ? [] : [[item.label, item.checked]]));
    expect(states({ savesOutput: true })).toEqual([["Save output", true], ["Pin to dashboard", false]]);
    expect(states({ pinned: true })).toEqual([["Pin to dashboard", true]]);
  });

  test("while the node runs, a run and what it saves are settled", () => {
    const disabled = (running: boolean) =>
      nodeMenuItems({ ...CHART, savesOutput: true, running }).filter((item) => item.disabled).map((item) => item.label);
    expect(disabled(false)).toEqual([]);
    expect(disabled(true)).toEqual(["Run this node", "Save output"]);
  });

  test("a narrow node has its tabs there, and a folded one opens from there", () => {
    const tabs = [
      { key: "grammar", word: "Grammar", icon: faCode },
      { key: "output", word: "Output", icon: faEye },
    ];
    expect(labels({ tabs }).slice(-4)).toEqual(["Show grammar", "Show output", "Minimize", "Delete node"]);
    expect(nodeMenuItems({ ...CHART, tabs }).find((item) => item.label === "Show output")!.id).toBe("tab:output");
    expect(labels({ fold: "Open" }).slice(-2)).toEqual(["Open", "Delete node"]);
  });
});

describe("where a node's menu opens", () => {
  const SIZE = { width: 270, height: 360 };
  const VIEW = { width: 1280, height: 720 };
  const over = (at: { left: number; top: number }, node: { left: number; top: number; right: number; bottom: number }) =>
    at.left < node.right && at.left + SIZE.width > node.left && at.top < node.bottom && at.top + SIZE.height > node.top;

  test("above the node, its right edge at the button's", () => {
    const node = { left: 400, top: 400, right: 925, bottom: 700 };
    const at = placeNodeMenu(SIZE, node, { right: 880 }, VIEW);
    expect(at).toEqual({ left: 880 - 270, top: 400 - 360 - 4 });
    expect(over(at, node)).toBe(false);
  });

  test("above the node, at the pointer, for a right-click", () => {
    const node = { left: 400, top: 400, right: 925, bottom: 700 };
    expect(placeNodeMenu(SIZE, node, { x: 500 }, VIEW)).toEqual({ left: 500, top: 36 });
  });

  test("beside a node too near the window's top, on the side with room", () => {
    const left = { left: 100, top: 90, right: 625, bottom: 440 };
    expect(placeNodeMenu(SIZE, left, { right: 580 }, VIEW)).toEqual({ left: 631, top: 90 });
    const right = { left: 700, top: 90, right: 1225, bottom: 440 };
    expect(placeNodeMenu(SIZE, right, { right: 1180 }, VIEW)).toEqual({ left: 700 - 270 - 6, top: 90 });
    for (const node of [left, right]) expect(over(placeNodeMenu(SIZE, node, { x: 300 }, VIEW), node)).toBe(false);
  });

  test("always inside the window", () => {
    const nodes = [
      { left: -300, top: 500, right: 225 },
      { left: 1100, top: 500, right: 1625 },
      { left: -900, top: -400, right: 2400 },
      { left: 20, top: 300, right: 90 },
    ];
    for (const node of nodes) {
      for (const at of [{ right: node.right }, { x: node.left }]) {
        const { left, top } = placeNodeMenu(SIZE, node, at, VIEW);
        expect(left).toBeGreaterThanOrEqual(8);
        expect(left + SIZE.width).toBeLessThanOrEqual(VIEW.width - 8);
        expect(top).toBeGreaterThanOrEqual(8);
        expect(top + SIZE.height).toBeLessThanOrEqual(VIEW.height - 8);
      }
    }
  });
});
