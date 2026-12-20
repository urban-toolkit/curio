/**
 * #884 in a shared dataflow: a view drawn again in one person's tab leaves the
 * selection tag another person's tab wrote while that tab is in the
 * dataflow's room. Ana's tab and Bob's tab hold the same nodes here, each with
 * its own useSelectionTags and its own view of the room: the tab's id there,
 * whether the room has told it who is in it, the account it is signed in as,
 * and the presence of every tab in the room. A tag names the tab that wrote
 * it. Any other tag a redraw empties, or writes again, as #884 does.
 */
import React from "react";
import { act, render, waitFor } from "@testing-library/react";
import { useSelectionTags } from "../../providers/flow/useSelectionTags";
import { VisInteractionType } from "../../constants";
import { objectRows } from "../../utils/selectionMatch";
import { provideViewRows, resetViewSelections } from "../../utils/references/viewSelections";
import type { SelectionTag } from "../../utils/references/selectionTags";

const ROWS = [
  { osm_id: 101, height: 10 },
  { osm_id: 102, height: 30 },
  { osm_id: 103, height: 50 },
];
const VIEW_ROWS = { rows: objectRows(ROWS), columns: ["osm_id", "height"] };

/** Each tab's id in the room, and the account each person signs in as. */
const ANA_TAB = 11;
const ANAS_CLOSED_TAB = 12;
const BOB_TAB = 22;
const BOBS_OTHER_TAB = 23;
const WATCHERS_TAB = 31;
const AGENTS_TAB = 41;
const ANA = 1;
const BOB = 2;
const WATCHER = 3;

/** A tag as the nodes hold it, with the tab it names when it names one. */
type Tag = SelectionTag & { tab?: number };

const brush = (low: number, high: number) => ({
  brush: { type: VisInteractionType.INTERVAL, data: { height: [low, high] }, priority: 1 },
});
/** A click on the rows at *rows*, as a chart's point select tells it. */
const click = (...rows: number[]) => ({ pick: { type: VisInteractionType.POINT, data: rows, priority: 1 } });
/** What a chart drawn again tells of the selection it put back from its tags
 * (hook/useVega): the rows at *rows*, marked as its draw's. */
const putBack = (...rows: number[]) => ({
  pick: { type: VisInteractionType.POINT, data: rows, priority: 1, drawnAgain: true },
});
/** A chart's empty select, as its signal listeners hear its first pulse. */
const firstDraw = { brush: { type: VisInteractionType.UNDETERMINED, data: [], priority: 1 } };

/** A tab's presence in the room: who its person is, as the server writes it. */
const person = (account: number, role: string) => ({ user: { user_id: account, role } });
const agent = { user: { user_id: null, name: "View Analyst", agent: { attachmentId: "a1", askedBy: { name: "Ana" } } } };

interface Room {
  tab: number;
  synced: boolean;
  account: number;
  presence: Map<number, unknown>;
}

/** The room as the tab *tab* of *account* sees it: its own presence, then *others*. */
function roomOf(tab: number, account: number, role: string, others: Array<[number, unknown]>, synced = true): Room {
  return { tab, account, synced, presence: new Map<number, unknown>([[tab, person(account, role)], ...others]) };
}
const anasRoom = () => roomOf(ANA_TAB, ANA, "owner", [[BOB_TAB, person(BOB, "editor")]]);
const bobsRoom = () => roomOf(BOB_TAB, BOB, "editor", [[ANA_TAB, person(ANA, "owner")]]);

type Api = { clearViewTags?: (viewId: string) => void } | undefined;
const apis = new Map<string, Api>();

function Harness({ who, ...props }: { who: string } & Record<string, unknown>) {
  apis.set(who, useSelectionTags(props as any) as Api);
  return null;
}

const node = (id: string, selections?: Tag[]) => ({ id, data: { nodeId: id, ...(selections ? { selections } : {}) } });
const onChart = (extra: Partial<SelectionTag>): SelectionTag => ({ name: "picked", node: "chart", column: "osm_id", ...extra });

/** The nodes both tabs hold: the chart, and a node holding *selections*. */
function dataflow(selections: Tag[]) {
  const store = { nodes: [node("chart"), node("counter", selections)] as any[] };
  /** The tab *who*, its view of the room what *room* says when asked. */
  const tab = (who: string, room: () => Room) => {
    const setNodes = jest.fn((update: any) => {
      store.nodes = typeof update === "function" ? update(store.nodes) : update;
    });
    const stale = jest.fn();
    const dirty = jest.fn();
    const props = {
      who,
      reactFlow: { getNodes: () => store.nodes },
      setNodes,
      markNodeStaleRef: { current: stale },
      markDirtyRef: { current: dirty },
      room,
    };
    let shown: unknown[] = [];
    const view = render(<Harness {...props} interactions={shown} />);
    /** The flow renders this tab, with what its views told it last. */
    const renderAgain = async () => {
      await act(async () => {
        view.rerender(<Harness {...props} interactions={shown} />);
      });
      await act(async () => {});
      await act(async () => {});
    };
    /** The chart in this tab tells the flow *details*. */
    const tell = async (details: unknown) => {
      shown = [{ nodeId: "chart", details, priority: 1 }];
      await renderAgain();
    };
    /** The chart in this tab drawn again without its tags' selection (#884). */
    const drawAgain = () => act(() => apis.get(who)!.clearViewTags!("chart"));
    return { setNodes, stale, dirty, tell, drawAgain, renderAgain };
  };
  const tags = (): Tag[] => store.nodes.find((n) => n.id === "counter").data.selections;
  return { tab, tags, tag: () => tags()[0] };
}

beforeEach(() => {
  apis.clear();
  provideViewRows("chart", () => VIEW_ROWS);
});
afterEach(() => resetViewSelections());

describe("a chart drawn again in Bob's tab", () => {
  test("leaves the tag Ana's brush wrote while her tab is in the room", async () => {
    const flow = dataflow([onChart({ ids: [] })]);
    const ana = flow.tab("ana", anasRoom);
    const bob = flow.tab("bob", bobsRoom);
    await ana.tell(brush(20, 60));
    await waitFor(() => expect(flow.tag().ids).toEqual([102, 103]));
    const written = flow.tag();

    bob.drawAgain();

    expect(flow.tag()).toEqual(written);
    expect(bob.setNodes).not.toHaveBeenCalled();
    expect(bob.stale).not.toHaveBeenCalled();
    expect(bob.dirty).not.toHaveBeenCalled();
  });

  test("putting back only some of Ana's ids, over the rows his run kept, leaves her tag as it was", async () => {
    const flow = dataflow([onChart({ ids: [] })]);
    const ana = flow.tab("ana", anasRoom);
    const bob = flow.tab("bob", bobsRoom);
    await ana.tell(brush(20, 60));
    await waitFor(() => expect(flow.tag().ids).toEqual([102, 103]));
    const written = flow.tag();

    // Bob's run kept the rows of 101 and 102: his chart puts back 102 alone.
    provideViewRows("chart", () => ({ rows: objectRows(ROWS.slice(0, 2)), columns: ["osm_id", "height"] }));
    await bob.tell(putBack(1));

    expect(flow.tag()).toEqual(written);
    expect(bob.setNodes).not.toHaveBeenCalled();
    expect(bob.stale).not.toHaveBeenCalled();
  });

  test("leaves Ana's tag when his chart then reports its selects empty, though his own brush held rows before", async () => {
    const flow = dataflow([onChart({ ids: [] })]);
    const ana = flow.tab("ana", anasRoom);
    const bob = flow.tab("bob", bobsRoom);
    await bob.tell(brush(20, 60));
    await waitFor(() => expect(flow.tag().ids).toEqual([102, 103]));
    await ana.tell(brush(40, 60));
    await waitFor(() => expect(flow.tag().ids).toEqual([103]));
    const written = flow.tag();

    bob.drawAgain();
    await bob.tell(firstDraw);

    expect(flow.tag()).toEqual(written);
  });

  test("before the room has told his tab who is in it, leaves a tag naming another tab", async () => {
    const anas: Tag = { ...onChart({ ids: [102] }), tab: ANA_TAB };
    const flow = dataflow([anas, onChart({ name: "plain", ids: [101] })]);
    const bob = flow.tab("bob", () => roomOf(BOB_TAB, BOB, "editor", [], false));

    bob.drawAgain();

    // A tag that names no tab is emptied as #884 empties it.
    expect(flow.tags()).toEqual([anas, onChart({ name: "plain", ids: [] })]);
  });

  test("once the room has told his tab who is in it, empties what his chart left before but the tag of another person's tab there", async () => {
    let answered = false;
    const anas: Tag = { ...onChart({ ids: [102] }), tab: ANA_TAB };
    const closed: Tag = { ...onChart({ name: "closed", ids: [101] }), tab: ANAS_CLOSED_TAB };
    const flow = dataflow([anas, closed]);
    const bob = flow.tab("bob", () => roomOf(BOB_TAB, BOB, "editor", [[ANA_TAB, person(ANA, "owner")]], answered));
    bob.drawAgain();
    expect(flow.tags()).toEqual([anas, closed]);
    expect(bob.stale).not.toHaveBeenCalled();

    // The room answers his tab's sync, which renders his flow again.
    answered = true;
    await bob.renderAgain();

    expect(flow.tags()).toStrictEqual([anas, onChart({ name: "closed", ids: [] })]);
    expect(bob.stale).toHaveBeenCalledWith("counter");
    expect(bob.dirty).toHaveBeenCalledTimes(1);
  });

  test("once the room has told his tab who is in it, writes what his chart put back before over the tag of a tab that left", async () => {
    let answered = false;
    const anas: Tag = { ...onChart({ ids: [102, 103] }), tab: ANA_TAB };
    const flow = dataflow([anas]);
    const bob = flow.tab("bob", () => roomOf(BOB_TAB, BOB, "editor", [], answered));
    // Bob's run kept the rows of 101 and 102: his chart puts back 102 alone.
    provideViewRows("chart", () => ({ rows: objectRows(ROWS.slice(0, 2)), columns: ["osm_id", "height"] }));
    await bob.tell(putBack(1));
    expect(flow.tags()).toEqual([anas]);
    expect(bob.stale).not.toHaveBeenCalled();

    answered = true;
    await bob.renderAgain();

    await waitFor(() => expect(flow.tag().ids).toEqual([102]));
    expect(bob.stale).toHaveBeenCalledWith("counter");
  });

  test("empties the tag of a tab that left the room", async () => {
    let anaIsIn = true;
    const flow = dataflow([onChart({ ids: [] })]);
    const ana = flow.tab("ana", anasRoom);
    const bob = flow.tab("bob", () => roomOf(BOB_TAB, BOB, "editor", anaIsIn ? [[ANA_TAB, person(ANA, "owner")]] : []));
    await ana.tell(brush(20, 60));
    await waitFor(() => expect(flow.tag().ids).toEqual([102, 103]));

    anaIsIn = false;
    bob.drawAgain();

    expect(flow.tag()).toStrictEqual(onChart({ ids: [] }));
    expect(bob.stale).toHaveBeenCalledWith("counter");
    expect(bob.dirty).toHaveBeenCalledTimes(1);
  });

  test("empties a tag naming no tab, a tab of his own account, a watcher's or an agent's", async () => {
    const tagged = (name: string, ids: number[], tab?: number): Tag => ({ ...onChart({ name, ids }), ...(tab ? { tab } : {}) });
    const flow = dataflow([
      tagged("plain", [101]),
      tagged("mine", [102], BOBS_OTHER_TAB),
      tagged("watched", [103], WATCHERS_TAB),
      tagged("agents", [101, 103], AGENTS_TAB),
    ]);
    const bob = flow.tab("bob", () => roomOf(BOB_TAB, BOB, "editor", [
      [ANA_TAB, person(ANA, "owner")],
      [BOBS_OTHER_TAB, person(BOB, "editor")],
      [WATCHERS_TAB, person(WATCHER, "watcher")],
      [AGENTS_TAB, agent],
    ]));

    bob.drawAgain();

    expect(flow.tags()).toStrictEqual(["plain", "mine", "watched", "agents"].map((name) => onChart({ name, ids: [] })));
    expect(bob.stale).toHaveBeenCalledWith("counter");
  });
});

describe("in Ana's tab", () => {
  test("her own chart drawn again empties her tag and marks the node holding it stale", async () => {
    const flow = dataflow([onChart({ ids: [] })]);
    const ana = flow.tab("ana", anasRoom);
    flow.tab("bob", bobsRoom);
    await ana.tell(brush(20, 60));
    await waitFor(() => expect(flow.tag().ids).toEqual([102, 103]));
    ana.stale.mockClear();
    ana.dirty.mockClear();

    ana.drawAgain();

    expect(flow.tag()).toStrictEqual(onChart({ ids: [] }));
    expect(ana.stale).toHaveBeenCalledWith("counter");
    expect(ana.dirty).toHaveBeenCalledTimes(1);
  });
});

describe("a click in Bob's tab", () => {
  test("writes the tag, as any click does, and names his tab", async () => {
    const flow = dataflow([onChart({ ids: [] })]);
    const ana = flow.tab("ana", anasRoom);
    const bob = flow.tab("bob", bobsRoom);
    await ana.tell(brush(20, 60));
    await waitFor(() => expect(flow.tag().ids).toEqual([102, 103]));

    await bob.tell(click(0));

    await waitFor(() => expect(flow.tag().ids).toEqual([101]));
    expect(flow.tag()).toEqual({ ...onChart({ ids: [101] }), tab: BOB_TAB });
    expect(bob.stale).toHaveBeenCalledWith("counter");
  });
});
