/**
 * Selection tags in a node's Widgets tab (#662): a view's current selection is
 * added as a tag, offered for a view whose rows have a stable id column and
 * refused for one without; the strip above the code drags its reference, and a
 * run writes the selected rows' ids in its place. A map whose tiles people
 * select names them by `tile_id`, with no rows to read.
 */
import React from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import WidgetsEditor from "../../components/editing/WidgetsEditor";
import { ReferenceStrip } from "../../components/editing/widgets/WidgetTag";
import { SELECTION_REF_MIME, WIDGET_REF_MIME } from "../../components/editing/widgets/monacoCodeReferences";
import { VisInteractionType } from "../../constants";
import type { SelectionView } from "../../hook/useSelectionViews";
import { objectRows } from "../../utils/selectionMatch";
import { SELECTION_ID_CAP, type SelectionTag } from "../../utils/references/selectionTags";
import { tilesAt, tileSelect } from "../../utils/references/tileSelections";
import {
  provideViewRows,
  recordViewSelection,
  resetViewSelections,
} from "../../utils/references/viewSelections";
import type { WidgetDef } from "../../utils/widgets/widgetModel";
import { openCategory } from "../_support/stripCategories";

const ROWS = [
  { osm_id: 101, height: 10 },
  { osm_id: 102, height: 30 },
  { osm_id: 103, height: 50 },
];
const CHART = { id: "chart-1", label: "Heights" };
const brush = (bounds: Record<string, unknown>) => ({
  brush: { type: VisInteractionType.INTERVAL, data: bounds, priority: 1 },
});

function holdRows(nodeId: string, rows: Record<string, unknown>[]) {
  return provideViewRows(nodeId, () => (rows.length ? { rows: objectRows(rows), columns: Object.keys(rows[0]) } : null));
}

const props = {
  sendReplacedCode: jest.fn(),
  nodeId: "n1",
  widgets: [] as WidgetDef[],
  onWidgetsChange: jest.fn(),
  language: "python" as const,
  onResolveError: jest.fn(),
  userCode: "",
  markersDirty: 0,
};

afterEach(() => resetViewSelections());

describe("the Selections part of a node's Widgets tab", () => {
  test("is not there in a dataflow without a view, so the tab looks as it did", () => {
    const view = render(<WidgetsEditor {...props} />);
    expect(view.container.querySelector("[data-selections-panel]")).toBeNull();
  });

  test("offers a tag for a view whose rows have an osm_id, holding the ids its selection picks", async () => {
    holdRows(CHART.id, ROWS);
    recordViewSelection(CHART.id, brush({ height: [20, 60] }));
    const onSelectionsChange = jest.fn();
    render(<WidgetsEditor {...props} views={[CHART]} nodeIds={new Set([CHART.id])} onSelectionsChange={onSelectionsChange} />);

    fireEvent.click(screen.getByRole("button", { name: "Add selection" }));
    const column = (await screen.findByLabelText("Selection id column")) as HTMLSelectElement;
    expect(column.value).toBe("osm_id");
    expect((screen.getByLabelText("Selection tag name") as HTMLInputElement).value).toBe("heights");
    const add = screen.getByRole("button", { name: "Add selection tag" });
    expect(add).not.toBeDisabled();
    fireEvent.click(add);
    await waitFor(() => expect(onSelectionsChange).toHaveBeenCalled());
    expect(onSelectionsChange).toHaveBeenCalledWith([
      { name: "heights", node: CHART.id, column: "osm_id", ids: [102, 103] },
    ]);
  });

  test("refuses a view whose rows no column tells apart, saying why", async () => {
    holdRows(CHART.id, [{ kind: "tree" }, { kind: "tree" }]);
    render(<WidgetsEditor {...props} views={[CHART]} nodeIds={new Set([CHART.id])} />);
    fireEvent.click(screen.getByRole("button", { name: "Add selection" }));
    const problem = await screen.findByText(/have no column that tells them apart, such as osm_id or building_id/);
    expect(problem.textContent).toContain("The rows of Heights");
    expect(screen.queryByLabelText("Selection id column")).toBeNull();
    expect(screen.getByRole("button", { name: "Add selection tag" })).toBeDisabled();
  });

  test("asks to run a view whose rows are not known yet", async () => {
    render(<WidgetsEditor {...props} views={[CHART]} nodeIds={new Set([CHART.id])} />);
    fireEvent.click(screen.getByRole("button", { name: "Add selection" }));
    expect(await screen.findByText("Run Heights first: its rows are not known yet.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add selection tag" })).toBeDisabled();
  });

  test("a selection over the cap is held as its count, with a message that says so", async () => {
    const many = Array.from({ length: SELECTION_ID_CAP + 1 }, (_, i) => ({ osm_id: i, v: 1 }));
    holdRows(CHART.id, many);
    recordViewSelection(CHART.id, brush({ v: [0, 2] }));
    const onSelectionsChange = jest.fn();
    const view = render(
      <WidgetsEditor {...props} views={[CHART]} nodeIds={new Set([CHART.id])} onSelectionsChange={onSelectionsChange} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Add selection" }));
    await screen.findByLabelText("Selection id column");
    fireEvent.click(screen.getByRole("button", { name: "Add selection tag" }));
    await waitFor(() => expect(onSelectionsChange).toHaveBeenCalled());
    const [tags] = onSelectionsChange.mock.calls[0] as [SelectionTag[]];
    expect(tags).toEqual([{ name: "heights", node: CHART.id, column: "osm_id", count: SELECTION_ID_CAP + 1 }]);

    view.rerender(<WidgetsEditor {...props} views={[CHART]} nodeIds={new Set([CHART.id])} selections={tags} />);
    expect(view.container.querySelector('[data-selection-state="heights"]')?.textContent).toBe(
      `The selection holds ${SELECTION_ID_CAP + 1} ids, more than the ${SELECTION_ID_CAP} a selection tag takes. `
        + "Select fewer in its view.",
    );
  });

  test("a map's tiles over the cap are told in the same words", () => {
    const tiles: SelectionTag = { name: "tiles", node: CHART.id, column: "tile_id", count: 16384 };
    const view = render(
      <WidgetsEditor {...props} views={[CHART]} nodeIds={new Set([CHART.id])} selections={[tiles]} />,
    );
    expect(view.container.querySelector('[data-selection-state="tiles"]')?.textContent).toBe(
      "The selection holds 16384 ids, more than the 10000 a selection tag takes. Select fewer in its view.",
    );
  });

  test("lists each tag with how many ids it holds, and deletes one", () => {
    const tags: SelectionTag[] = [
      { name: "heights", node: CHART.id, column: "osm_id", ids: [102, 103] },
      { name: "none_yet", node: CHART.id, column: "osm_id", ids: [] },
      { name: "gone", node: "deleted-view", column: "osm_id", ids: [1] },
    ];
    const onSelectionsChange = jest.fn();
    const view = render(
      <WidgetsEditor
        {...props}
        views={[CHART]}
        nodeIds={new Set([CHART.id])}
        selections={tags}
        onSelectionsChange={onSelectionsChange}
      />,
    );
    const state = (name: string) => view.container.querySelector(`[data-selection-state="${name}"]`)?.textContent;
    expect(state("heights")).toBe("2 selected");
    expect(state("none_yet")).toBe("Nothing selected");
    expect(state("gone")).toBe("Its view was deleted.");
    expect(view.container.querySelector('[data-selection-row="heights"] [data-selection-tag="heights"]')?.textContent).toBe(
      "selection heights",
    );
    fireEvent.click(screen.getByRole("button", { name: "Delete selection tag gone" }));
    expect(onSelectionsChange).toHaveBeenCalledWith(tags.slice(0, 2));
  });

  test("a run writes the selected rows' ids in place of the reference", () => {
    const sendReplacedCode = jest.fn();
    const onResolveError = jest.fn();
    const tags: SelectionTag[] = [{ name: "heights", node: CHART.id, column: "osm_id", ids: [102, 103] }];
    const code = "picked = [!! selection heights !!]\nreturn input_0[input_0['osm_id'].isin(picked)]";
    const make = (markersDirty: number) => (
      <WidgetsEditor
        {...props}
        sendReplacedCode={sendReplacedCode}
        onResolveError={onResolveError}
        userCode={code}
        markersDirty={markersDirty}
        selections={tags}
        views={[CHART]}
        nodeIds={new Set([CHART.id])}
      />
    );
    const view = render(make(0));
    act(() => view.rerender(make(1)));
    expect(onResolveError).not.toHaveBeenCalled();
    expect(sendReplacedCode).toHaveBeenCalledWith("picked = [102, 103]\nreturn input_0[input_0['osm_id'].isin(picked)]");
  });
});

describe("a tag on the tiles people select on a map", () => {
  const PHOTO = { id: "photo-1", label: "Aerial photo", tiles: "only" as const };
  /** A node of several views: its map, whose tiles are selected, and a plot of the rows of `input_1`. */
  const SEVERAL = [
    { id: "views-1", label: "Photo and areas", tiles: "too" as const },
    { id: "views-1", label: "Photo and areas · photo", view: "photo", tiles: "only" as const },
    { id: "views-1", label: "Photo and areas · areas", view: "areas", layer: "input_1" },
  ];
  /** Three tiles of zoom 17 that touch, and the select a pick of them on a map makes. */
  const TILES = ["17/33632/48716", "17/33633/48716", "17/33632/48717"];
  const picked = (view?: string) => ({
    [view ? `autk_selection@${view}` : "autk_selection"]: {
      ...tileSelect(TILES.map((id) => tilesAt([id], 17).numbers![0]), 17), priority: 1,
    },
  });

  /** The form, open on the first of *views*, with what the tab is told of the tags. */
  function openForm(views: SelectionView[], selections: SelectionTag[] = []) {
    const onSelectionsChange = jest.fn();
    render(
      <WidgetsEditor
        {...props}
        views={views}
        nodeIds={new Set(views.map((view) => view.id))}
        selections={selections}
        onSelectionsChange={onSelectionsChange}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Add selection" }));
    return onSelectionsChange;
  }
  const column = () => screen.getByLabelText("Selection id column") as HTMLSelectElement;
  const columns = () => Array.from(column().options).map((option) => option.value);
  const columnLabel = () => column().closest("label")?.firstChild?.textContent;
  const suggested = () => (screen.getByLabelText("Selection tag name") as HTMLInputElement).value;
  const choose = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
  const add = () => fireEvent.click(screen.getByRole("button", { name: "Add selection tag" }));
  const problem = () => document.querySelector("[data-selection-problem]")?.textContent ?? null;

  test("is offered at once, before the map is drawn and with no tile selected", async () => {
    const onSelectionsChange = openForm([PHOTO]);
    expect(columnLabel()).toBe("Identify the tiles by");
    expect(columns()).toEqual(["tile_id"]);
    expect(suggested()).toBe("tiles");
    expect(problem()).toBeNull();
    add();
    await waitFor(() => expect(onSelectionsChange).toHaveBeenCalledTimes(1));
    expect(onSelectionsChange).toHaveBeenCalledWith([{ name: "tiles", node: "photo-1", column: "tile_id", ids: [] }]);
  });

  test("holds the tiles the map has selected, under a name the node has not used", async () => {
    recordViewSelection("photo-1", picked());
    const first: SelectionTag = { name: "tiles", node: "photo-2", column: "tile_id", ids: [] };
    const onSelectionsChange = openForm([PHOTO], [first]);
    expect(suggested()).toBe("tiles_2");
    add();
    await waitFor(() => expect(onSelectionsChange).toHaveBeenCalledTimes(1));
    expect(onSelectionsChange).toHaveBeenCalledWith([first, { name: "tiles_2", node: "photo-1", column: "tile_id", ids: TILES }]);
  });

  test("holds how many there are when a tag takes no more", async () => {
    recordViewSelection("photo-1", { autk_selection: { type: VisInteractionType.POINT, data: [], count: 16384, tileZoom: 17, priority: 1 } });
    const onSelectionsChange = openForm([PHOTO]);
    add();
    await waitFor(() => expect(onSelectionsChange).toHaveBeenCalledTimes(1));
    expect(onSelectionsChange).toHaveBeenCalledWith([{ name: "tiles", node: "photo-1", column: "tile_id", count: 16384 }]);
  });

  test("of a node of several views names its map, whose tiles it reads though a plot is brushed later", async () => {
    holdRows("views-1", ROWS);
    recordViewSelection("views-1", {
      "autk_selection@photo": { ...picked("photo")["autk_selection@photo"], priority: 0 },
      "autk_selection@areas": { type: VisInteractionType.POINT, data: [0], priority: 1, layerRef: "input_1" },
    });
    const onSelectionsChange = openForm(SEVERAL);
    choose("Selection view", JSON.stringify(["views-1", "photo"]));
    expect(columnLabel()).toBe("Identify the tiles by");
    expect(columns()).toEqual(["tile_id"]);
    expect(suggested()).toBe("tiles");
    add();
    await waitFor(() => expect(onSelectionsChange).toHaveBeenCalledTimes(1));
    expect(onSelectionsChange).toHaveBeenCalledWith([
      { name: "tiles", node: "views-1", view: "photo", column: "tile_id", ids: TILES },
    ]);
  });

  test("on the whole of that node stands beside the columns of its rows, and is named as tiles once chosen", async () => {
    holdRows("views-1", ROWS);
    const onSelectionsChange = openForm(SEVERAL);
    await screen.findByLabelText("Selection id column");
    expect(columns()).toEqual(["osm_id", "height", "tile_id"]);
    expect([column().value, columnLabel(), suggested()]).toEqual(["osm_id", "Identify the rows by", "photo_and_areas"]);
    choose("Selection id column", "tile_id");
    expect([columnLabel(), suggested()]).toEqual(["Identify the tiles by", "tiles"]);
    add();
    await waitFor(() => expect(onSelectionsChange).toHaveBeenCalledTimes(1));
    expect(onSelectionsChange).toHaveBeenCalledWith([{ name: "tiles", node: "views-1", column: "tile_id", ids: [] }]);
  });

  test("on the whole of that node is all there is before its rows are known", async () => {
    const onSelectionsChange = openForm(SEVERAL);
    await screen.findByLabelText("Selection id column");
    expect(columns()).toEqual(["tile_id"]);
    expect([columnLabel(), suggested(), problem()]).toEqual(["Identify the tiles by", "tiles", null]);
    add();
    await waitFor(() => expect(onSelectionsChange).toHaveBeenCalledTimes(1));
    expect(onSelectionsChange).toHaveBeenCalledWith([{ name: "tiles", node: "views-1", column: "tile_id", ids: [] }]);
  });

  test("leaves the node's plot, whose rows are a table's, as it is", async () => {
    openForm(SEVERAL);
    choose("Selection view", JSON.stringify(["views-1", "areas"]));
    expect(await screen.findByText("Run Photo and areas · areas first: its rows are not known yet.")).toBeTruthy();
    expect(screen.queryByLabelText("Selection id column")).toBeNull();
  });

  test("keeps the name a person typed as they look at other views", async () => {
    holdRows(CHART.id, ROWS);
    openForm([PHOTO, CHART]);
    choose("Selection view", CHART.id);
    await screen.findByLabelText("Selection id column");
    expect(suggested()).toBe("heights");
    choose("Selection tag name", "mine");
    choose("Selection view", "photo-1");
    expect(suggested()).toBe("mine");
  });

  test("is listed by its map and tile_id, with how many tiles it holds", () => {
    const tag: SelectionTag = { name: "tiles", node: "photo-1", column: "tile_id", ids: TILES };
    const view = render(<WidgetsEditor {...props} views={[PHOTO]} nodeIds={new Set(["photo-1"])} selections={[tag]} />);
    const row = view.container.querySelector('[data-selection-row="tiles"]');
    expect(row?.textContent).toContain("Aerial photo, by tile_id");
    expect(row?.querySelector('[data-selection-state="tiles"]')?.textContent).toBe("3 selected");
  });
});

describe("the strip above a node's code", () => {
  const tag: SelectionTag = { name: "heights", node: CHART.id, column: "osm_id", ids: [102] };

  test("offers the node's selection tags under Selections", () => {
    const view = render(<ReferenceStrip widgets={[]} selections={[tag]} onInsert={jest.fn()} />);
    expect(view.container.querySelector("[data-selection-strip]")?.textContent).toBe("Selections");
    const chips = openCategory(view.container, "selections");
    expect(chips.querySelector('[data-selection-tag="heights"]')?.textContent).toBe("selection heights");
  });

  test("a selection tag drags its reference, as a selection and not a widget", () => {
    const store = new Map<string, string>();
    const view = render(<ReferenceStrip widgets={[]} selections={[tag]} onInsert={jest.fn()} />);
    openCategory(view.container, "selections");
    fireEvent.dragStart(view.container.querySelector('[data-selection-tag="heights"]')!, {
      dataTransfer: { setData: (type: string, value: string) => void store.set(type, value), effectAllowed: "" },
    });
    expect(store.get(SELECTION_REF_MIME)).toBe("selection heights");
    expect(store.get("text/plain")).toBe("[!! selection heights !!]");
    expect(store.has(WIDGET_REF_MIME)).toBe(false);
  });
});
