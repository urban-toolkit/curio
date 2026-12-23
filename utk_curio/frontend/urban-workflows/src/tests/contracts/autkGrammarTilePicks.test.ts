/**
 * The "tilePicks" cases of contracts/autkGrammar.cases.json, run through the
 * node's own rule (contracts/autkGrammar.ts): the maps of a document whose
 * tiles people select, and the zoom of those tiles.
 * backend/tests/test_agents/test_autk_grammar_tile_picks.py runs the same cases
 * through contracts.autk_tile_picks, so the canvas, a selection tag and an
 * agent's selection tell such a map alike.
 */
import fs from "fs";
import path from "path";

import { autkTableNamed, autkTilePicks } from "../../contracts/autkGrammar";
import { documentViews } from "../../utils/autkDocumentViews";

interface TilePicksCase {
  name: string;
  spec: any;
  /** Each map whose tiles people select: its place among the maps, and the tiles' zoom. */
  picks: Array<{ index: number; zoom: number | null }>;
}

const CASES: TilePicksCase[] = JSON.parse(
  fs.readFileSync(path.join(__dirname, "../../contracts/autkGrammar.cases.json"), "utf8"),
).tilePicks;

describe("autkTilePicks", () => {
  test("its cases cover both answers, several maps, and a zoom left to the source", () => {
    expect(CASES.some((c) => c.picks.length === 0)).toBe(true);
    expect(CASES.some((c) => c.picks.length > 1)).toBe(true);
    expect(CASES.some((c) => c.picks.some(({ index }) => index > 0))).toBe(true);
    expect(CASES.some((c) => c.picks.some(({ zoom }) => zoom === null))).toBe(true);
  });

  test.each(CASES.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    expect(autkTilePicks(c.spec)).toEqual(c.picks);
  });

  test("finds no map in what is no document", () => {
    for (const nothing of [null, undefined, "input_0", 3, [], {}, { map: null }, { map: "city" }, { map: [null, 3] }]) {
      expect(autkTilePicks(nothing)).toEqual([]);
    }
  });
});

describe("autkTableNamed", () => {
  test("reads a table's name, and its chip as the table it stands for", () => {
    const named = ["buildings", " input_0 ", "[!! input_0 !!]", "[!!input_12!!]", "[!! input 3 !!]"];
    expect(named.map(autkTableNamed)).toEqual(["buildings", "input_0", "input_0", "input_12", "input_3"]);
  });

  test("a value that names no table is none", () => {
    for (const nothing of ["", "  ", "[!!  !!]", null, undefined, 3, { dataRef: "input_0" }]) {
      expect(autkTableNamed(nothing)).toBeUndefined();
    }
  });
});

describe("a document's views", () => {
  const photo = { source: { urlTemplate: "input_0", attribution: "" }, isPick: true, pickZoom: 19 };
  const viewsOf = (spec: unknown) => documentViews(JSON.stringify(spec));

  test("a map whose tiles people select is picked on them, and on no table", () => {
    expect(viewsOf({ map: { id: "photo", basemap: photo, layerRefs: [{ dataRef: "input_1" }] } }))
      .toEqual([{ kind: "map", index: 0, id: "photo", tiles: true }]);
    expect(viewsOf({ map: { basemap: photo, layerRefs: [] } })).toEqual([{ kind: "map", index: 0, tiles: true }]);
  });

  test("a map is picked on the table of the layer that takes its picks", () => {
    expect(viewsOf({
      map: [
        { basemap: photo, layerRefs: [{ dataRef: "input_1", isPick: true }] },
        { basemap: { ...photo, isPick: false }, layerRefs: [{ dataRef: "[!! input_2 !!]" }] },
      ],
      plot: { dataRef: "input_1", mark: "bar", axis: ["area"] },
    })).toEqual([
      { kind: "map", index: 0, table: "input_1" },
      { kind: "map", index: 1, table: "input_2" },
      { kind: "plot", index: 0, table: "input_1" },
    ]);
  });
});
