/**
 * What the asker has selected reaches the agent: each chat message to an
 * agent that reads `externalSelection` carries, for each view on screen that
 * holds a selection, its node, its view, the field that names its rows, which
 * of the node's inputs the rows are of, when the view can tell, how many rows
 * and up to 200 of their keys (`viewSelections.liveSelections`), from the
 * latest selection each view made, read over the rows it holds. On a map whose
 * tiles people select, how many tiles, and up to 200 of their ids.
 */
jest.mock("../../registry/nodeRegistry", () => ({
  getPaletteNodeTypes: () => [],
  tryGetNodeDescriptor: () => undefined,
}));

import { NodeType, VisInteractionType } from "../../constants";
import { composeAgentRunContext, type AgentAttachment } from "../../services/agents";
import { objectRows } from "../../utils/selectionMatch";
import { tileSelect } from "../../utils/references/tileSelections";
import {
  LIVE_SELECTION_KEYS,
  liveSelections,
  provideViewRows,
  recordViewSelection,
  resetViewSelections,
} from "../../utils/references/viewSelections";

const ZIPS = [
  { zip: "60601", area: 5 },
  { zip: "60602", area: 3 },
  { zip: "60603", area: 1 },
];
const BUILDINGS = [
  { building_id: 1, height: 50 },
  { building_id: 2, height: 200 },
  { building_id: 3, height: 450 },
];
/** An Autark node of a map `city` on `buildings` and a plot `greens` on `parks`. */
const TABLES: Record<string, Array<Record<string, unknown>>> = {
  buildings: [{ osm_id: 101 }, { osm_id: 102 }, { osm_id: 103 }],
  parks: [{ osm_id: 201 }, { osm_id: 202 }],
};
const autarkPick = (layerRef: string, data: number[], priority: number) => ({
  type: VisInteractionType.POINT, data, priority, source: NodeType.AUTK_GRAMMAR, layerRef,
});

const rowsOf = (rows: Array<Record<string, unknown>>) => ({ rows: objectRows(rows), columns: Object.keys(rows[0]) });

beforeEach(() => {
  resetViewSelections();
  provideViewRows("chart", () => rowsOf(ZIPS));
  provideViewRows("heights", () => rowsOf(BUILDINGS));
  provideViewRows("views", async (layer) => (TABLES[layer ?? "buildings"] ? rowsOf(TABLES[layer ?? "buildings"]) : null));
});

describe("each view's live selection", () => {
  test("a point selection over fields names its rows by its field", async () => {
    recordViewSelection("chart", {
      pick: { type: VisInteractionType.POINT, data: [{ zip: "60601" }, { zip: "60603" }], priority: 1 },
    });
    expect(await liveSelections()).toEqual([{ node: "chart", field: "zip", rows: 2, keys: ["60601", "60603"] }]);
  });

  test("a brush names its rows by the column a new tag starts on", async () => {
    recordViewSelection("heights", { brush: { type: VisInteractionType.INTERVAL, data: { height: [100, 500] }, priority: 1 } });
    expect(await liveSelections()).toEqual([{ node: "heights", field: "building_id", rows: 2, keys: [2, 3] }]);
  });

  test("an Autark node of several views gives each view's selection over its own table", async () => {
    recordViewSelection("views", {
      "autk_selection@city": autarkPick("buildings", [2], 0),
      "autk_selection@greens": autarkPick("parks", [0, 1], 1),
    });
    expect(await liveSelections()).toEqual([
      { node: "views", view: "city", field: "osm_id", rows: 1, keys: [103] },
      { node: "views", view: "greens", field: "osm_id", rows: 2, keys: [201, 202] },
    ]);
  });

  test("names the input its rows are of when the view can tell", async () => {
    provideViewRows("views", (layer) => ({ ...rowsOf(TABLES[layer!]), ...(layer === "parks" ? { input: 1 } : {}) }));
    recordViewSelection("views", {
      "autk_selection@city": autarkPick("buildings", [2], 0),
      "autk_selection@greens": autarkPick("parks", [0, 1], 1),
    });
    expect(await liveSelections()).toEqual([
      { node: "views", view: "city", field: "osm_id", rows: 1, keys: [103] },
      { node: "views", view: "greens", field: "osm_id", inputs: [1], rows: 2, keys: [201, 202] },
    ]);
  });

  test("a chart's select names each input it picks rows of, and counts them all, by a field those rows hold", async () => {
    // Its selects as the chart holds them: the newest, `pick`, stands for them.
    const asked: unknown[] = [];
    provideViewRows("chart", () => rowsOf(ZIPS), (name, select) => {
      asked.push([name, select.data]);
      return [{ ...rowsOf(ZIPS), input: 0, picked: [0, 1] }, { ...rowsOf([...ZIPS].reverse()), input: 2, picked: [2] }];
    });
    const data = [{ scenario_name: "Today", zip: "60601" }];
    recordViewSelection("chart", {
      zoom: { type: VisInteractionType.INTERVAL, data: { area: [0, 9] }, priority: 0 },
      pick: { type: VisInteractionType.POINT, data, priority: 1 },
    });
    // `scenario_name` is a column the chart stacks its inputs under: no input's rows hold it.
    expect(await liveSelections()).toEqual([{ node: "chart", field: "zip", inputs: [0, 2], rows: 3, keys: ["60601", "60602"] }]);
    expect(asked).toEqual([["pick", data]]);

    // A chart that cannot tell its inputs apart is read over the rows it hands over.
    provideViewRows("chart", () => rowsOf(ZIPS), () => null);
    recordViewSelection("chart", { pick: { type: VisInteractionType.POINT, data: [{ zip: "60601" }], priority: 1 } });
    expect(await liveSelections()).toEqual([{ node: "chart", field: "zip", rows: 1, keys: ["60601"] }]);
  });

  test("names the first keys and counts every row", async () => {
    const many = Array.from({ length: LIVE_SELECTION_KEYS + 50 }, (_, i) => ({ building_id: i }));
    provideViewRows("many", () => rowsOf(many));
    recordViewSelection("many", { brush: { type: VisInteractionType.INTERVAL, data: { building_id: [0, 1e6] }, priority: 1 } });
    const [selection] = await liveSelections();
    expect(selection.rows).toBe(LIVE_SELECTION_KEYS + 50);
    expect(selection.keys).toEqual(many.slice(0, LIVE_SELECTION_KEYS).map((row) => row.building_id));
  });

  test("a cleared selection, and a view that holds no rows, give none", async () => {
    recordViewSelection("chart", { pick: { type: VisInteractionType.POINT, data: [], priority: 1 } });
    recordViewSelection("gone", { pick: { type: VisInteractionType.POINT, data: [{ zip: "60601" }], priority: 1 } });
    expect(await liveSelections()).toEqual([]);
  });

  test("an agent's selection a view shows is not the person's, but the one it went back to is", async () => {
    // The View Analyst's selection in the chart, and in the city map of the
    // Autark node, each marked with the change that made it.
    recordViewSelection("chart", {
      pick: { type: VisInteractionType.POINT, data: [{ zip: "60601" }], priority: 1, agentChange: "change-1" },
    });
    recordViewSelection("views", {
      "autk_selection@city": { ...autarkPick("buildings", [2], 0), agentChange: "change-2" },
      "autk_selection@greens": autarkPick("parks", [0], 1),
    });
    expect(await liveSelections()).toEqual([{ node: "views", view: "greens", field: "osm_id", rows: 1, keys: [201] }]);

    // Taken off, the chart went back to the person's own selection.
    recordViewSelection("chart", {
      pick: { type: VisInteractionType.POINT, data: [{ zip: "60602" }], priority: 1, agentChange: null },
    });
    expect(await liveSelections()).toEqual([
      { node: "chart", field: "zip", rows: 1, keys: ["60602"] },
      { node: "views", view: "greens", field: "osm_id", rows: 1, keys: [201] },
    ]);
  });
});

describe("the live selection of a map's tiles", () => {
  /** *count* tiles of zoom 17 in one row, from its first, and the select a pick of them makes. */
  const tiles = (count: number) => Array.from({ length: count }, (_, x) => `17/${x}/0`);
  const picked = (count: number, more: object = {}) => ({
    ...tileSelect(Array.from({ length: count }, (_, x) => x), 17), priority: 1, source: NodeType.AUTK_GRAMMAR, ...more,
  });

  beforeEach(() => {
    // A map that draws no layer hands over no rows.
    provideViewRows("photo", () => null);
  });

  test("says how many there are and names the first, by tile_id, though the map holds no rows", async () => {
    recordViewSelection("photo", { autk_selection: picked(3) });
    expect(await liveSelections()).toEqual([{ node: "photo", field: "tile_id", tiles: 3, keys: tiles(3) }]);
    recordViewSelection("photo", { autk_selection: picked(LIVE_SELECTION_KEYS + 50) });
    expect(await liveSelections()).toEqual([
      { node: "photo", field: "tile_id", tiles: LIVE_SELECTION_KEYS + 50, keys: tiles(LIVE_SELECTION_KEYS) },
    ]);
  });

  test("says how many there are when they are too many to name", async () => {
    recordViewSelection("photo", { autk_selection: picked(16384) });
    expect(await liveSelections()).toEqual([{ node: "photo", field: "tile_id", tiles: 16384, keys: [] }]);
  });

  test("stands beside the rows selected in another view of the node", async () => {
    recordViewSelection("views", {
      "autk_selection@photo": picked(2, { priority: 0 }),
      "autk_selection@greens": autarkPick("parks", [0, 1], 1),
    });
    expect(await liveSelections()).toEqual([
      { node: "views", view: "photo", field: "tile_id", tiles: 2, keys: tiles(2) },
      { node: "views", view: "greens", field: "osm_id", rows: 2, keys: [201, 202] },
    ]);
  });

  test("is none when no tile is selected, on a map no longer on the canvas, or an agent's", async () => {
    recordViewSelection("photo", { autk_selection: picked(0) });
    recordViewSelection("gone", { autk_selection: picked(3) });
    expect(await liveSelections()).toEqual([]);
    recordViewSelection("photo", { autk_selection: picked(3, { agentChange: "change-1" }) });
    expect(await liveSelections()).toEqual([]);
  });
});

describe("the message's context", () => {
  const attachment = (reads: string[]): AgentAttachment => ({
    attachmentId: "a1",
    coord: "agent.curio.view-analyst@1",
    target: { kind: "canvas" },
    sessionId: "s1",
    revision: 1,
    name: "View Analyst",
    category: "view",
    hooks: [],
    intent: null,
    intentEdited: false,
    title: null,
    titleEdited: false,
    reads,
  });
  const canvas = { nodes: [], edges: [], workflowName: "", workflowGoal: "" };

  test("carries the selections to an agent that reads them, and nothing when there are none", async () => {
    recordViewSelection("chart", { pick: { type: VisInteractionType.POINT, data: [{ zip: "60602" }], priority: 1 } });
    const selections = await liveSelections();

    expect(composeAgentRunContext(attachment(["externalSelection"]), { ...canvas, selections })).toBe(
      'Selections in the user\'s views: [{"node":"chart","field":"zip","rows":1,"keys":["60602"]}]',
    );
    const photo = [{ node: "photo", field: "tile_id", tiles: 16384, keys: [] }];
    expect(composeAgentRunContext(attachment(["externalSelection"]), { ...canvas, selections: photo })).toBe(
      'Selections in the user\'s views: [{"node":"photo","field":"tile_id","tiles":16384,"keys":[]}]',
    );
    expect(composeAgentRunContext(attachment(["externalSelection"]), { ...canvas, selections: [] })).toBeNull();
    expect(composeAgentRunContext(attachment(["externalSelection"]), canvas)).toBeNull();
    expect(composeAgentRunContext(attachment(["mission"]), { ...canvas, selections })).toBeNull();
  });
});
