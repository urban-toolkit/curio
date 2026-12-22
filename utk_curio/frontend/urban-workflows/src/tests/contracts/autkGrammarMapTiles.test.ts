/**
 * The "mapTiles" cases of contracts/autkGrammar.cases.json, run through the
 * node's own rule (contracts/autkGrammar.ts): which maps draw an input as map
 * tiles, which of those inputs the document names nowhere else, and what a
 * document is told whose basemap names an input its node does not have.
 * backend/tests/test_agents/test_autk_grammar_map_tiles.py runs the same cases
 * through contracts.autk_map_tiles and its neighbors, so the node, the agents'
 * document check and a dashboard's page read a basemap alike.
 */
import fs from "fs";
import path from "path";

const CONTRACTS = path.join(__dirname, "../../contracts");

interface MapTilesCase {
  name: string;
  spec: unknown;
  /** Each map that draws an input as map tiles, and that input. */
  draws: Array<{ path: string; input: string }>;
  /** The inputs drawn so that the document names nowhere else. */
  only: string[];
  /** The names of the node's inputs, or null when they are not known. */
  inputs: string[] | null;
  /** The sentence the document is told, or null. */
  says: string | null;
}

const CASES: { mapTiles: MapTilesCase[] } = JSON.parse(
  fs.readFileSync(path.join(CONTRACTS, "autkGrammar.cases.json"), "utf8"),
);

/** Read when a test runs, so a checkout without it fails each test on its own. */
const shared = (): { mapTilesInputMissing: string } =>
  JSON.parse(fs.readFileSync(path.join(CONTRACTS, "autkGrammar.json"), "utf8"));

/** Loaded when a test runs, for the same reason. */
const autkGrammar = () =>
  require("../../contracts/autkGrammar") as {
    autkMapTilesInput: (map: unknown) => string | null;
    autkMapTiles: (spec: unknown) => Array<{ path: string; input: string }>;
    autkMapTilesOnly: (spec: unknown) => string[];
    autkMapTilesProblem: (spec: unknown, inputs: readonly string[] | null) => string | null;
  };

describe("the map tiles cases", () => {
  test("cover both answers of each question", () => {
    const { mapTiles } = CASES;
    expect(mapTiles.some((c) => c.draws.length === 0)).toBe(true);
    expect(mapTiles.some((c) => c.draws.length > 1)).toBe(true);
    expect(mapTiles.some((c) => c.draws.length > 0 && c.only.length === 0)).toBe(true);
    expect(mapTiles.some((c) => c.only.length > 0)).toBe(true);
    const said = mapTiles.flatMap((c) => (c.says === null ? [] : [c.says]));
    expect(said.length).toBeGreaterThan(0);
    expect(said.length).toBeLessThan(mapTiles.length);
  });
});

describe("autkMapTiles", () => {
  test.each(CASES.mapTiles.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    expect(autkGrammar().autkMapTiles(c.spec)).toEqual(c.draws);
  });

  // A digit of another script is no digit of an input's name.
  test("reads a name in the digits an input's name is written in", () => {
    const map = (urlTemplate: string) => ({ basemap: { source: { urlTemplate, attribution: "" } } });
    expect(autkGrammar().autkMapTilesInput(map("input_12"))).toBe("input_12");
    expect(autkGrammar().autkMapTilesInput(map(`input_${String.fromCharCode(0x0661)}`))).toBeNull();
  });

  test("asks nothing of what is no map", () => {
    for (const nothing of [null, undefined, "input_0", 3, [], {}]) {
      expect(autkGrammar().autkMapTilesInput(nothing)).toBeNull();
      expect(autkGrammar().autkMapTiles(nothing)).toEqual([]);
      expect(autkGrammar().autkMapTilesOnly(nothing)).toEqual([]);
    }
  });
});

describe("autkMapTilesOnly", () => {
  test.each(CASES.mapTiles.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    const before = JSON.stringify(c.spec);
    expect(autkGrammar().autkMapTilesOnly(c.spec)).toEqual(c.only);
    expect(JSON.stringify(c.spec)).toBe(before);
  });
});

describe("autkMapTilesProblem", () => {
  test.each(CASES.mapTiles.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    const said = autkGrammar().autkMapTilesProblem(c.spec, c.inputs);
    expect(said).toBe(c.says);
    if (said === null) return;
    // Whatever the document, the sentence is the file's.
    const shape = shared().mapTilesInputMissing.replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\{\w+\}/g, ".*");
    expect(said).toMatch(new RegExp(`^${shape}$`));
  });
});
