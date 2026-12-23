/**
 * An Autark map drawn again that selects the map tiles its tags hold again
 * leaves those tags as they are: `clearViewTags`, told what they read the map
 * by and the report the draw told of it (adapters/node/autkViewBehavior). They
 * are never empty in between, whether the flow reads that report before or
 * after, and their nodes stay as fresh as they were. Every other tag on the map
 * is emptied, as selectionTagsRedraw.test.tsx has it, and tiles let go of right
 * after the draw empty the kept ones too. In a room, whose tab wrote a tag
 * counts as selectionTagsShared.test.tsx has it.
 */
import React from "react";
import { act, render } from "@testing-library/react";
import { useSelectionTags, type SelectionTagRoom } from "../../providers/flow/useSelectionTags";
import type { TagRead } from "../../providers/flow/flowContextTypes";
import { VisInteractionType } from "../../constants";
import { resetViewSelections, selectionStateOf } from "../../utils/references/viewSelections";
import type { SelectionTag } from "../../utils/references/selectionTags";

/** Two tiles side by side, then the four that the coarser tile COARSER stands for. */
const TILES = ["19/134528/194864", "19/134529/194864"];
const COARSER = "18/67264/97432";
const ITS_FOUR = [...TILES, "19/134528/194865", "19/134529/194865"];

/** The select of the tiles *ids*, with what *more* it says. */
const tiles = (ids: string[], more: object = {}) => ({
  type: ids.length > 0 ? VisInteractionType.POINT : VisInteractionType.UNDETERMINED,
  data: ids.map((tile_id) => ({ tile_id })), tileZoom: 19, priority: 1, ...more,
});
/** What a person's pick tells, and what a draw that selects those tiles again does. */
const picked = (ids: string[]) => ({ autk_selection: tiles(ids) });
const drawnAgain = (ids: string[]) => ({ autk_selection: tiles(ids, { drawnAgain: true }) });

const onMap = (extra: Partial<SelectionTag>): SelectionTag => ({ name: "picked", node: "map", column: "tile_id", ...extra });
/** A tag on the rows of the map's layers. */
const onRows = (extra: Partial<SelectionTag>): SelectionTag => onMap({ name: "walks", column: "id", ...extra });
/** What a tag on the tiles of the whole node reads it by. */
const ON_TILES: TagRead[] = [{ view: undefined, column: "tile_id" }];

let api: ReturnType<typeof useSelectionTags>;
function Harness(props: Parameters<typeof useSelectionTags>[0]) {
  api = useSelectionTags(props);
  return null;
}

/** A tab holding the map and a node per entry of *tags*, by its id, in the room *room* says when asked. */
function tabHolding(tags: Record<string, SelectionTag[]>, room?: () => SelectionTagRoom) {
  const store = {
    nodes: [{ id: "map", data: {} }, ...Object.entries(tags).map(([id, selections]) => ({ id, data: { selections } }))] as any[],
  };
  const stale = jest.fn();
  const props = {
    reactFlow: { getNodes: () => store.nodes } as any,
    setNodes: ((update: any) => { store.nodes = typeof update === "function" ? update(store.nodes) : update; }) as any,
    markNodeStaleRef: { current: stale },
    markDirtyRef: { current: jest.fn() },
    room,
  };
  let told: any[] = [];
  const view = render(<Harness {...props} interactions={told} />);
  /** The flow renders with *details*, which the map told last: their ids are still being read. */
  const hand = (details: unknown) => {
    told = [{ nodeId: "map", details, priority: 1 }];
    act(() => view.rerender(<Harness {...props} interactions={told} />));
  };
  const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
  return {
    stale,
    hand,
    settle,
    /** The flow reads *details*, which the map told last. */
    read: async (details: unknown) => {
      hand(details);
      await settle();
    },
    /** The flow renders again, with nothing new told. */
    renderAgain: async () => {
      act(() => view.rerender(<Harness {...props} interactions={told} />));
      await settle();
    },
    /** The map says which tags its run keeps, and the report the draw told. */
    keep: (kept: TagRead[], report?: unknown) => act(() => api.clearViewTags("map", kept, report)),
    tagsOf: (id: string): SelectionTag[] => store.nodes.find((node) => node.id === id).data.selections,
  };
}

/** The orders in which the flow reads a draw's report and hears which tags it keeps. */
const EITHER_ORDER: Array<[string, string[]]> = [
  ["read before it says so", ["read", "keep"]],
  ["read after", ["keep", "read"]],
];

afterEach(() => resetViewSelections());

describe("a map drawn again that selects its tags' tiles again", () => {
  test.each(EITHER_ORDER)("leaves those tags and empties the others at once, its report %s", async (_order, steps) => {
    // Two maps in one node: the draw selects the tiles of one again, and of the other's no more than a count was held.
    const told = {
      "autk_selection@port": tiles([], { priority: 0, drawnAgain: true }),
      "autk_selection@city": tiles(TILES, { drawnAgain: true }),
    };
    const kept = [onMap({ ids: TILES }), onMap({ name: "in_city", view: "city", ids: TILES })];
    const tab = tabHolding({ reader: kept, counter: [onRows({ ids: [1] }), onMap({ name: "many", view: "port", count: 12_000 })] });
    for (const step of steps) {
      if (step === "read") await tab.read(told);
      else tab.keep([...ON_TILES, { view: "city", column: "tile_id" }], told);
      expect(tab.tagsOf("reader")).toEqual(kept);
      expect(tab.tagsOf("counter")).toEqual([onRows({ ids: [] }), onMap({ name: "many", view: "port", ids: [] })]);
    }
    expect(tab.stale.mock.calls).toEqual([["counter"]]);
    // A tag added now starts from the tiles the map shows.
    expect(await selectionStateOf("map", "tile_id")).toEqual({ ids: TILES });
  });

  test("writes the ids of the map's own zoom into them, though they are still being read as it says so", async () => {
    const tab = tabHolding({ reader: [onMap({ ids: [COARSER] })] });
    const told = drawnAgain(ITS_FOUR);
    tab.hand(told);
    tab.keep(ON_TILES, told);
    expect(tab.tagsOf("reader")).toEqual([onMap({ ids: [COARSER] })]);
    await tab.settle();
    expect(tab.tagsOf("reader")).toEqual([onMap({ ids: ITS_FOUR })]);
  });

  test.each([
    ...EITHER_ORDER,
    // Of several reports told in one moment the flow reads the last alone.
    ["never read, as both were told at once", ["keep"]] as [string, string[]],
  ])("empties them when the person lets go of the tiles right after, its report %s", async (_order, steps) => {
    const tab = tabHolding({ reader: [onMap({ ids: TILES })] });
    const told = drawnAgain(TILES);
    for (const step of steps) {
      if (step === "read") await tab.read(told);
      else tab.keep(ON_TILES, told);
    }
    expect(tab.stale).not.toHaveBeenCalled();
    await tab.read(picked([]));
    expect(tab.tagsOf("reader")).toEqual([onMap({ ids: [] })]);
    expect(tab.stale.mock.calls).toEqual([["reader"]]);
  });

  test("writes no pick over them that was still being read as it drew", async () => {
    const tab = tabHolding({ reader: [onMap({ ids: TILES })] });
    tab.hand(picked([ITS_FOUR[2]]));
    const told = drawnAgain(TILES);
    tab.keep(ON_TILES, told);
    await tab.read(told);
    expect(tab.tagsOf("reader")).toEqual([onMap({ ids: TILES })]);
    expect(tab.stale).not.toHaveBeenCalled();
  });

  test("leaves a person's tags as they are under an agent's selection it shows too", async () => {
    const tab = tabHolding({ reader: [onMap({ ids: TILES })] });
    const agents = { autk_selection: tiles([ITS_FOUR[2]], { drawnAgain: true, agentChange: "change-1" }) };
    tab.keep(ON_TILES, agents);
    await tab.read(agents);
    expect(tab.tagsOf("reader")).toEqual([onMap({ ids: TILES })]);
    expect(tab.stale).not.toHaveBeenCalled();
  });
});

describe("a map whose run drew nothing", () => {
  test("leaves its tags on tiles for its next draw, though it reports no selection before that", async () => {
    const tab = tabHolding({ reader: [onMap({ ids: TILES })], counter: [onRows({ ids: [1] })] });
    await tab.read(picked(TILES));
    tab.stale.mockClear();
    tab.keep(ON_TILES);
    // It shows no tile now: there is nothing for a tag added to start from.
    expect(await selectionStateOf("map", "tile_id")).toBeNull();
    await tab.read(picked([]));
    expect(tab.tagsOf("reader")).toEqual([onMap({ ids: TILES })]);

    const told = drawnAgain(TILES);
    tab.keep(ON_TILES, told);
    await tab.read(told);
    expect(tab.tagsOf("reader")).toEqual([onMap({ ids: TILES })]);
    expect(tab.tagsOf("counter")).toEqual([onRows({ ids: [] })]);
    expect(tab.stale).not.toHaveBeenCalled();
  });
});

describe("a map drawn again in Bob's tab of a shared dataflow", () => {
  const ANA_TAB = 11;
  const ANAS_CLOSED_TAB = 12;
  const BOB_TAB = 22;
  const person = (account: number, role: string) => ({ user: { user_id: account, role } });
  /** The room as Bob's tab is in it, an editor's or a watcher's, beside *others*. */
  const bobsRoom = (synced: boolean, others: Array<[number, unknown]> = [], role = "editor"): SelectionTagRoom =>
    ({ tab: BOB_TAB, account: 2, synced, presence: new Map<number, unknown>([[BOB_TAB, person(2, role)], ...others]) });

  // The dataflow opened again: the tab that wrote its tags is closed, which the room has yet to say.
  test.each([
    ...EITHER_ORDER,
    ["none, as its run drew nothing", ["fail"]] as [string, string[]],
  ])("leaves its tags on tiles once a late room answers, its report %s", async (_order, steps) => {
    let answered = false;
    const onTiles = onMap({ ids: TILES, tab: ANAS_CLOSED_TAB });
    const tab = tabHolding({ reader: [onTiles], counter: [onRows({ ids: [1], tab: ANAS_CLOSED_TAB })] }, () => bobsRoom(answered));
    const told = drawnAgain(TILES);
    for (const step of steps) {
      if (step === "read") await tab.read(told);
      else tab.keep(ON_TILES, step === "fail" ? undefined : told);
    }
    expect([tab.tagsOf("reader")[0].ids, tab.tagsOf("counter")[0].ids]).toEqual([TILES, [1]]);

    // The room's answer renders the flow again.
    answered = true;
    await tab.renderAgain();
    expect(tab.tagsOf("reader")).toEqual([onTiles]);
    expect(tab.tagsOf("counter")).toEqual([onRows({ ids: [] })]);
    expect(tab.stale.mock.calls).toEqual([["counter"]]);
  });

  test.each([["an editor", "editor"], ["a watcher", "watcher"]])("as %s's, leaves the tag Ana's tab wrote hers", async (_who, role) => {
    const anas = onMap({ ids: [COARSER], tab: ANA_TAB });
    const tab = tabHolding({ reader: [anas] }, () => bobsRoom(true, [[ANA_TAB, person(1, "owner")]], role));
    const told = drawnAgain(ITS_FOUR);
    tab.keep(ON_TILES, told);
    await tab.read(told);
    expect(tab.tagsOf("reader")).toEqual([anas]);
    expect(tab.stale).not.toHaveBeenCalled();
  });
});
