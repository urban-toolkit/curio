/**
 * The tables of an `impact` pass, of a map whose camera stands at a row of a
 * table (`standAt`) and of one that draws windows (utils/autkInput):
 *
 * - the pass reads its viewpoints and its layers' tables in both cities
 *   (`dataRef` and `afterRef`), and the map the table it stands at;
 * - counting classes the pass writes its viewers' rows, and counting objects a
 *   row for each building of either city, a table of buildings of its own;
 * - a table with no rows stands nowhere, `null` on its side. A pass that
 *   measures what is seen from places is never left out without a word, and
 *   any other pass a node leaves out is told in words;
 * - a table a map reads as its source gave it loads after the others, and a
 *   roof over a layer of windows stands for no row.
 */
jest.mock("../../services/api", () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));

import {
  INPUT_ROW, documentTableRefs, drawnRows, heightUses, noPassRuns, passLeftOut, passesAtHand, rowsAsGiven, tablesToLoad, writtenTables,
} from "../../utils/autkInput";

const CITY = { id: "city", dataRef: "city", afterRef: "city_with_tower", type: "buildings", objectIdProperty: "building_id" };
const GROUND = { id: "ground", dataRef: "ground", type: "polygons" };

/** An impact pass over the city and the ground, as seen from the eyes, that counts what *more* says. */
const impact = (more: object = {}): any => ({
  type: "impact", outputTableName: "change", layers: [CITY, GROUND], viewpoints: { dataRef: "eyes" },
  aggregation: { type: "classes" }, ...more,
});
const byBuilding = (more: object = {}) => impact({ aggregation: { type: "objects" }, ...more });

describe("the tables a document reads", () => {
  test("are both cities of an impact pass and its viewpoints, in its workspace", () => {
    expect(documentTableRefs({ compute: [impact()] }).sort()).toEqual(["city", "city_with_tower", "eyes", "ground"]);
    const tower = { id: "tower", dataRef: null, afterRef: "tower", type: "buildings" };
    expect(documentTableRefs({ compute: [impact({ layers: [tower], workspace: "east" })] }).sort()).toEqual(["east/eyes", "east/tower"]);
  });

  test("are the one a map's camera stands at, though no layer draws it", () => {
    const map = { camera: { standAt: { dataRef: "eyes", direction: { bearing: "b" } } }, layerRefs: [{ dataRef: "city" }] };
    expect(documentTableRefs({ map }).sort()).toEqual(["city", "eyes"]);
    expect(rowsAsGiven({ map })).toEqual(new Set(["eyes"]));
    expect(rowsAsGiven({ map: [{ ...map, workspace: "east" }, { layerRefs: [{ dataRef: "facades", layerType: "windows" }, { dataRef: "city" }] }] }))
      .toEqual(new Set(["east/eyes", "facades"]));
  });

  test("hold their buildings at the default height where an impact pass draws them as buildings, in either city", () => {
    const uses = heightUses({ compute: [impact()] });
    expect([...uses.asBuildings].sort()).toEqual(["city", "city_with_tower"]);
    expect([...uses.numbered].sort()).toEqual(["city", "city_with_tower", "eyes", "ground"]);
  });
});

describe("the table an impact pass writes", () => {
  test("holds its viewers' rows when it counts classes, or windows, which are points", () => {
    expect(writtenTables({ compute: [impact()] })).toEqual([{ name: "change", from: "eyes", holdsRows: true, compared: true }]);
    const windows = { dataRef: "city", strategy: { type: "building-windows", floors: 3 } };
    expect(writtenTables({ compute: [impact({ viewpoints: windows })] }))
      .toEqual([{ name: "change", from: "city", holdsRows: false, compared: true, layerType: "points" }]);
  });

  test("holds a row for each building when it counts them, a table of the layer that names their ids, or of the pass's own type", () => {
    const rows = { name: "change", from: "city", also: ["city_with_tower"], holdsRows: false, compared: true };
    expect(writtenTables({ compute: [byBuilding()] })).toEqual([{ ...rows, layerType: "buildings" }]);
    expect(writtenTables({ compute: [byBuilding({ layerType: "polygons", workspace: "east" })] }))
      .toEqual([{ ...rows, layerType: "polygons", workspace: "east" }]);
    // One city has none of them: the rows are the other's. Counted from windows, they are still buildings.
    const tower = { ...CITY, dataRef: null };
    expect(writtenTables({ compute: [byBuilding({ layers: [GROUND, tower], viewpoints: { dataRef: "city", strategy: { type: "building-windows", floors: 3 } } })] }))
      .toEqual([{ name: "change", from: "city_with_tower", holdsRows: false, compared: true, layerType: "buildings" }]);
  });

  test("is none without a name of its own, which autk-grammar refuses", () => {
    expect(writtenTables({ compute: [impact({ outputTableName: undefined })] })).toEqual([]);
  });
});

describe("an impact pass over the tables at hand", () => {
  const ALL = ["city", "city_with_tower", "ground", "eyes", "change"];
  /** The pass as it runs when the tables of *empty* arrived with no rows, and what the node says of passes it left out. */
  const runs = (pass: any, empty: string[], more: object = {}) =>
    passesAtHand([pass], new Set(ALL), new Set(ALL.slice(0, 4).filter((name) => !empty.includes(name))), more);

  test("is as the document writes it when each of its tables has rows, or is none the node knows", () => {
    const pass = impact();
    expect(runs(pass, [])[0]).toBe(pass);
    const elsewhere = impact({ layers: [{ ...CITY, afterRef: "elsewhere" }] });
    expect(runs(elsewhere, [])[0]).toBe(elsewhere);
  });

  test("reads null on the side whose table has no rows, and leaves out a layer that stands in neither city", () => {
    expect(runs(impact(), ["city"])[0].layers).toEqual([{ ...CITY, dataRef: null }, GROUND]);
    expect(runs(impact(), ["city_with_tower"])[0].layers).toEqual([{ ...CITY, afterRef: null }, GROUND]);
    expect(runs(impact(), ["ground"])[0].layers).toEqual([CITY]);
    const tower = { id: "tower", dataRef: null, afterRef: "city_with_tower", type: "buildings" };
    expect(runs(impact({ layers: [tower, GROUND, { ...CITY, afterRef: "ground" }] }), ["city_with_tower"])[0].layers)
      .toEqual([GROUND, { ...CITY, afterRef: "ground" }]);
  });

  test("compares two equal cities when nothing it changes stands in either", () => {
    expect(runs(impact(), ["city", "city_with_tower"])[0].layers).toEqual([{ ...GROUND, afterRef: "ground" }]);
  });

  test("leaves a layer the document wrote for no city to autk-grammar, which refuses it", () => {
    const wrong = impact({ layers: [{ ...CITY, dataRef: null, afterRef: undefined }, GROUND] });
    expect(runs(wrong, [])[0]).toBe(wrong);
  });

  test("fails, in words, with nowhere to look from or nothing to see, and so does a render pass that looks from places", () => {
    expect(() => runs(impact(), ["eyes"])).toThrow("change: eyes has no rows.");
    expect(() => runs(impact(), ["city", "city_with_tower", "ground"])).toThrow("change: none of its layers has a row to draw.");
    const looks = { ...impact({ outputTableName: "views", layers: [GROUND] }), type: "render", viewpoints: { dataRef: "eyes", direction: { bearing: "b" } } };
    expect(() => runs(looks, ["eyes"])).toThrow("views: eyes has no rows.");
    expect(() => runs({ ...looks, workspace: "autk" }, ["ground"])).toThrow("views: none of its layers has a row to draw.");
  });

  test("fails over a table that arrived and cannot be read, which is no empty one, and says why", () => {
    const unusable = { unusable: new Set(["city_with_tower"]), problem: "city_with_tower has no geometry column, so there is nothing to draw." };
    expect(() => runs(impact(), ["city_with_tower"], unusable)).toThrow(
      "change: city_with_tower cannot be read. city_with_tower has no geometry column, so there is nothing to draw.",
    );
  });
});

describe("a pass a node leaves out is told", () => {
  const sky = { type: "render", outputTableName: "sky", layers: [GROUND], viewpoints: { dataRef: "eyes" }, aggregation: { type: "classes" } };

  test("when its table has no rows, or none of its layers has", () => {
    const told = (empty: string[]) => {
      const leftOut: string[] = [];
      const known = ["eyes", "ground", "sky", "group"];
      const kept = passesAtHand(
        [sky, { type: "clusters", dataRef: "sky", outputColumnName: "group" }], new Set(known),
        new Set(["eyes", "ground"].filter((name) => !empty.includes(name))), { leftOut },
      );
      return { kept: kept.length, leftOut };
    };
    expect(told([])).toEqual({ kept: 2, leftOut: [] });
    expect(told(["eyes"])).toEqual({ kept: 0, leftOut: [
      "sky: this pass did not run, since eyes has no rows.", "sky: this pass did not run, since sky has no rows.",
    ] });
    expect(told(["ground"]).leftOut[0]).toBe("sky: this pass did not run, since none of its layers has a row to draw.");
  });

  test("when a compute step does not hold its table, names none, or has nothing to compute", () => {
    const holds = (key: string) => key === "eyes";
    const gpgpu = { dataRef: "eyes", wgslFunction: "return 1.0;", outputColumnName: "one" };
    expect(passLeftOut(gpgpu, holds)).toBeNull();
    expect(passLeftOut(sky, holds)).toBeNull();
    expect(passLeftOut({ ...gpgpu, dataRef: "roads" }, holds)).toBe("roads: this pass did not run, since this node holds no table roads.");
    expect(passLeftOut({ ...sky, workspace: "east" }, holds)).toBe("east/sky: this pass did not run, since this node holds no table east/eyes.");
    expect(passLeftOut({ ...gpgpu, wgslFunction: "" }, holds)).toBe("eyes: this pass did not run, since it has no wgslFunction.");
    expect(passLeftOut({ type: "windows", outputTableName: "panes" }, holds)).toBe("panes: this pass did not run, since it names no table to compute over.");
    expect(passLeftOut(null, holds)).toBe("compute: this pass did not run, since it names no table to compute over.");
  });

  test("but a pass that measures what is seen from places, and one of a type autk-grammar does not know, always reach it", () => {
    const holds = () => false;
    expect(passLeftOut(impact(), holds)).toBeNull();
    expect(passLeftOut({ type: "impcat", outputTableName: "change" }, holds)).toBeNull();
    expect(passLeftOut({ ...sky, viewpoints: { dataRef: "eyes", direction: { bearing: "b" } } }, holds)).toBeNull();
    expect(passLeftOut({ ...sky, aggregation: { type: "classes", by: "class" } }, holds)).toBeNull();
    expect(passLeftOut({ ...sky, layers: [{ ...GROUND, classProperty: "class" }] }, holds)).toBeNull();
  });

  test("when the node loads no table at all, where one that is never left out fails", () => {
    const leftOut: string[] = [];
    noPassRuns([sky, { type: "windows", dataRef: "city", floors: 2, outputTableName: "panes", workspace: "east" }], leftOut);
    expect(leftOut).toEqual([
      "sky: this pass did not run, since this node holds no table eyes.", "east/panes: this pass did not run, since this node holds no table east/city.",
    ]);
    const fails = (pass: object, words: string) => expect(() => noPassRuns([pass], [])).toThrow(words);
    fails(impact({ workspace: "east" }), "east/change: this pass cannot run, since this node holds no table east/eyes.");
    fails({ ...sky, aggregation: { type: "classes", by: "class" } }, "sky: this pass cannot run, since this node holds no table eyes.");
    fails({ type: "impcat", outputTableName: "change" }, "change: this pass cannot run, since this node holds no table it names.");
  });
});

describe("a table a map reads as its source gave it", () => {
  const table = (outputTableName: string, layerType: string) => ({ type: "geojson", outputTableName, layerType, geojsonObject: { type: "FeatureCollection", features: [] } });
  const tables = [table("facades", "points"), table("eyes", "points"), table("city", "buildings"), table("ground", "polygons")];
  const order = (map: object) => tablesToLoad(tables, { map }).map((source) => source.outputTableName);

  test("loads after the others: the windows a layer draws and the places a camera stands at", () => {
    const layers = (layerType?: string) => [{ dataRef: "ground" }, { dataRef: "city" }, { dataRef: "facades", ...(layerType ? { layerType } : {}) }];
    expect(order({ layerRefs: layers("windows") })).toEqual(["city", "ground", "facades"]);
    expect(order({ layerRefs: layers("windows"), camera: { standAt: { dataRef: "eyes", direction: { bearing: "b" } } } }))
      .toEqual(["city", "ground", "facades", "eyes"]);
    // Drawn as points, it loads where the input has it, as every table does.
    expect(order({ layerRefs: layers() })).toEqual(["facades", "city", "ground"]);
  });

  test("names the rows of its windows, and none for the roofs drawn after them", () => {
    const windows = [4, 2, 7].map((row) => ({ properties: { [INPUT_ROW]: row } }));
    const drawn = [{ featureIndex: 0 }, { featureIndex: 1 }, { featureIndex: 2 }, { featureIndex: 3 }, { featureIndex: 4 }];
    expect(drawnRows(windows, drawn)).toEqual([4, 2, 7]);
  });
});
