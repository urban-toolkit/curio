/**
 * Map tiles as a selection (utils/references/tileSelections): Autark's numbers
 * and Curio's ids are one tile each, an id of another zoom is read as
 * `curio_load_tiles` reads it, and a pick on a map's tiles is a point selection
 * over `tile_id`, which a tag, a linked view and the next draw read back.
 */
import fs from "fs";
import * as path from "path";

import { VisInteractionType } from "../../constants";
import { newestAutkSelect } from "../../utils/autkSelects";
import { isActiveSelect } from "../../utils/selectionMatch";
import { SELECTION_ID_CAP } from "../../utils/references/selectionTags";
import {
  isTileSelect,
  tileIdOf,
  tileIdsPicked,
  tileOfId,
  tilesAt,
  tileSelect,
  tileSelectState,
} from "../../utils/references/tileSelections";
import { provideViewRows, resetViewSelections, selectionStateOf } from "../../utils/references/viewSelections";

// autk-map requires autk-core's package, whose CommonJS entry loads its ES
// build: it gets autk-core's own CommonJS build.
jest.mock("@urban-toolkit/autk-core", () => require("../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });
/** Autark's own functions between a tile and its number, of the build the app bundles. */
const { numberToTile, tileToNumber } = require(
  path.resolve(__dirname, "../../../node_modules/@urban-toolkit/autk-map/dist/autk-map.umd.cjs"),
);

const { POINT, INTERVAL, UNDETERMINED } = VisInteractionType;

const CASES: Array<{ name: string; ids: string[]; zoom: number; count: number; tiles: string[] | null }> = JSON.parse(
  fs.readFileSync(path.join(__dirname, "../../utils/references/tileSelections.cases.json"), "utf8"),
).cases;

/** Four tiles of zoom 19 around one corner, in the order of Autark's numbers. */
const BLOCK = ["19/134528/194864", "19/134529/194864", "19/134528/194865", "19/134529/194865"];
const numberOf = (id: string): number => tileToNumber(tileOfId(id));

describe("a tile's id and its number", () => {
  test("are the ones Autark gives the tile", () => {
    for (const id of [...BLOCK, "0/0/0", "8/65/95", "16/16816/24358", "20/1048575/1048575", "26/67108863/67108863"]) {
      const { z, x, y } = tileOfId(id)!;
      const number = tileToNumber({ z, x, y });
      expect(tilesAt([id], z)).toEqual({ count: 1, numbers: [number] });
      expect(tileIdOf(number, z)).toBe(id);
      expect(numberToTile(number, z)).toEqual({ z, x, y });
    }
  });

  test("text that names no tile is no id, nor is a tile's id written another way", () => {
    for (const text of ["", "19", "19/134528", "19/134528/194864/1", "19/524288/0", "19/0/524288", "27/0/0", "019/1/2",
      "19/01/2", " 19/1/2", "19/1/2 ", "19/-1/2", "19/1.5/2", "19,1,2", "1e1/0/0", null, undefined, 19, ["19/1/2"]]) {
      expect(tileOfId(text)).toBeNull();
    }
  });
});

describe("the tiles a list of ids stands for", () => {
  test.each(CASES.map((c) => [c.name, c] as const))("%s", (_name, { ids, zoom, count, tiles }) => {
    const found = tilesAt(ids, zoom, 100);
    expect(found.count).toBe(count);
    expect(found.numbers?.map((number) => tileIdOf(number, zoom)) ?? null).toEqual(tiles);
  });

  test("as many as a map holds are listed, and one more is a count alone", () => {
    const most = tilesAt(["9/131/190"], 19);
    expect(most.count).toBe(1048576);
    expect(new Set(most.numbers).size).toBe(1048576);
    expect(tilesAt(["9/131/190", "19/0/0"], 19)).toEqual({ count: 1048577, numbers: null });
  });

  test("what is no tile's id stands for none", () => {
    expect(tilesAt([BLOCK[0], "19/134528", null, 7, { tile_id: BLOCK[1] }], 19)).toEqual({ count: 1, numbers: [numberOf(BLOCK[0])] });
  });
});

describe("the select of the tiles picked on a map", () => {
  test("holds their ids in the numbers' order, whatever the order the map lists them in", () => {
    const picked = BLOCK.map(numberOf);
    const select = tileSelect([picked[3], picked[0], picked[2], picked[1]], 19);
    expect(select).toEqual({ type: POINT, data: BLOCK.map((tile_id) => ({ tile_id })), tileZoom: 19 });
    expect(tileSelect(picked, 19)).toEqual(select);
    expect(isActiveSelect(select)).toBe(true);
    expect(tileSelectState(select)).toEqual({ ids: BLOCK });
  });

  test("says its zoom when no tile is selected, so a tag knows that none is", () => {
    const select = tileSelect([], 19);
    expect(select).toEqual({ type: UNDETERMINED, data: [], tileZoom: 19 });
    expect([isTileSelect(select), isActiveSelect(select)]).toEqual([true, false]);
    expect(tileSelectState(select)).toEqual({ ids: [] });
  });

  test("of more tiles than a tag takes says how many, and still is the node's selection", () => {
    const numbers = Array.from({ length: SELECTION_ID_CAP + 1 }, (_, at) => at);
    expect(tileSelect(numbers.slice(1), 19).data).toHaveLength(SELECTION_ID_CAP);
    const select = tileSelect(numbers, 19);
    expect(select).toEqual({ type: POINT, data: [], count: SELECTION_ID_CAP + 1, tileZoom: 19 });
    expect(isActiveSelect(select)).toBe(true);
    expect(tileSelectState(select)).toEqual({ count: SELECTION_ID_CAP + 1 });
    // Of a node's views, the one that holds a selection stands for it, though it holds a count alone.
    const settled = { "autk_selection@a": { type: UNDETERMINED, data: [], priority: 0 }, "autk_selection@b": { ...select, priority: 0 } };
    expect(newestAutkSelect(settled)).toBe(settled["autk_selection@b"]);
  });

  test("is told from a pick on a layer's rows", () => {
    expect(isTileSelect({ type: POINT, data: [{ tile_id: BLOCK[0] }], layerRef: "input_1" })).toBe(false);
    expect(isTileSelect(undefined)).toBe(false);
  });
});

describe("the tiles the selections a map receives pick", () => {
  const from = (priority: number, details: Record<string, any>) => ({ priority, details });

  test("are those a linked view names by tile_id, each once, whatever their zoom", () => {
    const chart = { pick: { type: POINT, data: [{ tile_id: BLOCK[1] }, { tile_id: "17/33632/48716" }, { tile_id: BLOCK[1] }], priority: 1 } };
    expect(tileIdsPicked([from(1, chart)])).toEqual([BLOCK[1], "17/33632/48716"]);
    const brush = { brush: { type: INTERVAL, data: { tile_id: [BLOCK[0], BLOCK[2], "west"] }, priority: 1 } };
    expect(tileIdsPicked([from(1, brush)])).toEqual([BLOCK[0], BLOCK[2]]);
    expect(tileIdsPicked([from(1, { autk_selection: { ...tileSelect(BLOCK.map(numberOf), 19), priority: 1 } })])).toEqual(BLOCK);
  });

  test("are the newest selection's, as in every linked view", () => {
    const older = from(0, { pick: { type: POINT, data: [{ tile_id: BLOCK[0] }], priority: 1 } });
    const newer = from(1, { pick: { type: POINT, data: [{ tile_id: BLOCK[3] }], priority: 1 } });
    expect(tileIdsPicked([older, newer])).toEqual([BLOCK[3]]);
    expect(tileIdsPicked([older, from(1, { pick: { type: UNDETERMINED, data: [], priority: 1 } })])).toEqual([]);
  });

  test("are none when the selection names rows by their position, or values of another field", () => {
    expect(tileIdsPicked([
      from(0, { pick: { type: POINT, data: [{ tile_id: BLOCK[0] }], priority: 1 } }),
      from(1, { autk_selection: { type: POINT, data: [0, 1], priority: 1, layerRef: "input_1" } }),
    ])).toEqual([]);
    expect(tileIdsPicked([from(1, { pick: { type: POINT, data: [{ zone: "A" }], priority: 1 } })])).toEqual([]);
    expect(tileIdsPicked([from(1, { brush: { type: INTERVAL, data: { area: [0, 9] }, priority: 1 } })])).toEqual([]);
    expect(tileIdsPicked([])).toEqual([]);
  });
});

describe("a tag on a map's tiles", () => {
  beforeEach(resetViewSelections);
  const sent = (select: ReturnType<typeof tileSelect>) => ({ autk_selection: { ...select, priority: 1 } });
  const picked = tileSelect(BLOCK.map(numberOf), 19);

  test("reads their ids from the selection, on a map that holds no rows", async () => {
    expect(await selectionStateOf("map", "tile_id", sent(picked))).toEqual({ ids: BLOCK });
    expect(await selectionStateOf("map", "tile_id", sent(tileSelect([], 19)))).toEqual({ ids: [] });
    expect(await selectionStateOf("map", "tile_id", sent({ ...picked, data: [], count: 262144 }))).toEqual({ count: 262144 });
  });

  test("on another column holds none of them, though the map holds rows", async () => {
    provideViewRows("map", () => ({ rows: { count: 1, value: () => 7 }, columns: ["osm_id"] }));
    expect(await selectionStateOf("map", "osm_id", sent(picked))).toEqual({ ids: [] });
  });

  test("of one view of several reads that view's tiles, though another view's selection is newer", async () => {
    provideViewRows("views", () => ({ rows: { count: 1, value: (_row, column) => (column === "tile_id" ? "19/1/2" : 7) }, columns: ["tile_id"] }));
    const views = {
      "autk_selection@photo": { ...picked, priority: 0 },
      "autk_selection@areas": { type: POINT, data: [0], priority: 1, layerRef: "input_1" },
    };
    expect(await selectionStateOf("views", "tile_id", views, "photo")).toEqual({ ids: BLOCK });
    // The node's newest selection is on the plot's rows, which name tiles by a column of their own.
    expect(await selectionStateOf("views", "tile_id", views)).toEqual({ ids: ["19/1/2"] });
  });
});
