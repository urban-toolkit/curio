/**
 * What a selection chip's preview reads: the rows a selection tag's ids pick
 * in its view (viewRowsOf, rowsHeldBy), once the view has drawn, or the first
 * tiles of a tag on a map's tiles, drawn or not.
 */
import { provideViewRows, readSelectionRows, resetViewSelections } from "../../utils/references/viewSelections";

const ROWS = [
  { zip: "60601", count: 12 },
  { zip: "60602", count: 7 },
  { zip: "60610", count: 1 },
  { zip: "60603", count: 3 },
  { zip: "60604", count: 9 },
];

const held = () => ({
  rows: { count: ROWS.length, value: (index: number, column: string) => (ROWS[index] as any)[column] },
  columns: ["zip", "count"],
});

describe("readSelectionRows", () => {
  afterEach(resetViewSelections);

  test("the first 3 rows the tag's ids pick, in the view's row order, with its columns", async () => {
    provideViewRows("zip-bars", held);
    const tag = { name: "picked", node: "zip-bars", column: "zip", ids: ["60603", "60601", "60602", "60604"] };
    expect(await readSelectionRows(tag)).toEqual({
      columns: ["zip", "count"],
      rows: [ROWS[0], ROWS[1], ROWS[3]],
    });
  });

  test("a view that answers later is waited for", async () => {
    provideViewRows("zip-bars", async () => held());
    const tag = { name: "picked", node: "zip-bars", column: "zip", ids: ["60610"] };
    expect(await readSelectionRows(tag)).toEqual({ columns: ["zip", "count"], rows: [ROWS[2]] });
  });

  test("null while the view has not drawn", async () => {
    expect(await readSelectionRows({ name: "picked", node: "zip-bars", column: "zip", ids: ["60601"] })).toBeNull();
  });

  test("a view that fails to hand over its rows is unreadable, not undrawn", async () => {
    provideViewRows("zip-bars", () => {
      throw new Error("the chart's dataset is gone");
    });
    expect(await readSelectionRows({ name: "picked", node: "zip-bars", column: "zip", ids: ["60601"] })).toEqual({
      unreadable: true,
    });
  });

  test("a tag that holds a count in place of its ids picks no row", async () => {
    provideViewRows("zip-bars", held);
    expect(await readSelectionRows({ name: "picked", node: "zip-bars", column: "zip", count: 12000 })).toEqual({
      columns: ["zip", "count"],
      rows: [],
    });
  });

  describe("on a map whose tiles people select", () => {
    const ids = ["17/33632/48716", "17/33633/48716", "17/33632/48717", "17/33633/48717"];
    const tiles = { name: "tiles", node: "photo", column: "tile_id", ids };
    const first = { columns: ["tile_id"], rows: ids.slice(0, 3).map((tile_id) => ({ tile_id })) };

    test("the first 3 tiles the tag holds, before the map has drawn", async () => {
      expect(await readSelectionRows(tiles, { ofTiles: true })).toEqual(first);
    });

    test("the same once it has, over a layer whose rows name no tile", async () => {
      provideViewRows("photo", held);
      expect(await readSelectionRows(tiles, { ofTiles: true })).toEqual(first);
    });

    test("no tile when none is selected, or when there are too many to name", async () => {
      expect(await readSelectionRows({ ...tiles, ids: [] }, { ofTiles: true })).toEqual({ columns: ["tile_id"], rows: [] });
      const { ids: _ids, ...over } = tiles;
      expect(await readSelectionRows({ ...over, count: 16384 }, { ofTiles: true })).toEqual({ columns: ["tile_id"], rows: [] });
    });

    test("a tag on a column of the rows of the node's other views reads them still", async () => {
      provideViewRows("photo", held);
      const tag = { name: "picked", node: "photo", column: "zip", ids: ["60610"] };
      expect(await readSelectionRows(tag, { ofTiles: true })).toEqual({ columns: ["zip", "count"], rows: [ROWS[2]] });
    });
  });

  test("a chart's tag on tile_id shows its rows, once the chart has drawn", async () => {
    const tag = { name: "tiles", node: "areas", column: "tile_id", ids: ["17/33632/48716"] };
    expect(await readSelectionRows(tag)).toBeNull();
    const row = { tile_id: "17/33632/48716", sidewalk: 0.12 };
    provideViewRows("areas", () => ({
      rows: { count: 1, value: (_index: number, column: string) => (row as any)[column] },
      columns: ["tile_id", "sidewalk"],
    }));
    expect(await readSelectionRows(tag)).toEqual({ columns: ["tile_id", "sidewalk"], rows: [row] });
  });
});
