/**
 * An Autark node's run reads its views as a list (adapters/node/autkViews,
 * autkMapState): each map and each plot of the document, known by the key
 * autk-grammar knows it by, a map's `id` else its index and a plot's `id`
 * else its `dataRef`. A highlight lights each map's layers on that map alone,
 * and a pick is read from the map that picked.
 *
 * Keys are read from the panes autk-grammar's arrangeViews gives the
 * document's views (here its stand-in, _support/autkArrangeViews). These
 * tests drive the per-view helpers with a grammar that drew two maps (`grammarThatRan`,
 * whose highlights address one map as autk-grammar 5.7.0's do), and two
 * plots where it matters. The modules are loaded in each test, so a checkout
 * without them fails each test on its own.
 */
import { grammarThatRan } from "../../_support/autkGrammarMaps";
import { arrangeViews, panesOf } from "../../_support/autkArrangeViews";

const views = () =>
  require("../../../adapters/node/autkViews") as {
    mapEntries: (spec: unknown) => any[];
    plotEntries: (spec: unknown) => any[];
    mapKey: (panes: unknown, index: number) => string | number;
    plotKey: (panes: unknown, index: number) => string | undefined;
    mapIndexOf: (panes: unknown, mapId: unknown) => number;
    plotEntryOf: (spec: unknown, panes: unknown, plotId: unknown) => { index: number; entry: any } | null;
    pickLayerOf: (entry: unknown) => string | undefined;
    mapLayerRefs: (spec: unknown) => Array<{ index: number; entry: any; ref: any }>;
    lightViews: (
      grammar: unknown,
      views: ReadonlyArray<
        | { kind: "map"; index: number; table: string; positions: number[] }
        | { kind: "tiles"; index: number; title: string; positions: number[] }
        | { kind: "plot"; plot: string; positions: number[] }
      >,
      lit: Map<string, string>,
    ) => void;
  };

const mapState = () =>
  require("../../../adapters/node/autkMapState") as {
    pickOn: (
      grammar: unknown, spec: unknown, mapId: unknown, layerId?: string, panes?: unknown,
    ) => { index: number; entry: any; table: string | undefined } | null;
    tilesPickedOn: (
      grammar: unknown, spec: unknown, mapId: unknown, layerId?: string, panes?: unknown,
    ) => { index: number; entry: any; zoom: number } | null;
  };

/**
 * A map as autk-map keeps it for a highlight: what each of its layers lights,
 * by layer id. autk-map 5's `setSelection` replaces what a layer lights, and
 * no positions light none.
 */
function litMap() {
  const lit: Record<string, number[]> = {};
  const map = {
    setSelection: (layerId: string, ids: number[]) => {
      if (ids.length > 0) lit[layerId] = [...ids];
      else delete lit[layerId];
    },
  };
  return { map, lit };
}

/** Two maps of one table, each in a workspace of its own: the second has an id. */
const TWO_MAPS_OF_ONE_TABLE = {
  map: [
    { workspace: "north", layerRefs: [{ dataRef: "trees" }] },
    { id: "south", workspace: "south", layerRefs: [{ dataRef: "trees" }] },
  ],
};

describe("the views a document draws", () => {
  test("a map or plot written as one object is a list of one, and none is an empty list", () => {
    const map = { layerRefs: [{ dataRef: "trees" }] };
    expect(views().mapEntries({ map })).toEqual([map]);
    expect(views().mapEntries({ map: [map, map] })).toEqual([map, map]);
    expect(views().mapEntries({})).toEqual([]);
    expect(views().plotEntries({ plot: { dataRef: "trees" } })).toEqual([{ dataRef: "trees" }]);
    expect(views().plotEntries(null)).toEqual([]);
  });

  test("a map is known by its id, else its index, and a mapId finds it either way", () => {
    const panes = panesOf(TWO_MAPS_OF_ONE_TABLE);
    expect(views().mapKey(panes, 0)).toBe(0);
    expect(views().mapKey(panes, 1)).toBe("south");
    expect(views().mapIndexOf(panes, 0)).toBe(0);
    expect(views().mapIndexOf(panes, 1)).toBe(1);
    expect(views().mapIndexOf(panes, "south")).toBe(1);
    // A name of no map, an index past the last, and no name at all find none.
    expect(views().mapIndexOf(panes, "east")).toBe(-1);
    expect(views().mapIndexOf(panes, 2)).toBe(-1);
    expect(views().mapIndexOf(panes, undefined)).toBe(-1);
  });

  test("two plots of one table with ids are two views, each found by its id", () => {
    const spec = {
      plot: [
        { id: "heights", dataRef: "trees", mark: "bar" },
        { id: "species", dataRef: "trees", mark: "bar" },
      ],
    };
    expect(views().plotEntries(spec).map((_, index) => views().plotKey(panesOf(spec), index))).toEqual(["heights", "species"]);
    expect(views().plotEntryOf(spec, panesOf(spec), "species")).toEqual({ index: 1, entry: spec.plot[1] });
    // A plot without an id is known by its table.
    const trees = { plot: { dataRef: "trees" } };
    expect(views().plotKey(panesOf(trees), 0)).toBe("trees");
    expect(views().plotEntryOf(trees, panesOf(trees), "trees")).toEqual({ index: 0, entry: { dataRef: "trees" } });
    expect(views().plotEntryOf(spec, panesOf(spec), "trees")).toBeNull();
  });

  test("each layer of each map is listed with the index of its map", () => {
    expect(views().mapLayerRefs(TWO_MAPS_OF_ONE_TABLE).map(({ index, entry, ref }) => [index, entry.workspace, ref.dataRef]))
      .toEqual([[0, "north", "trees"], [1, "south", "trees"]]);
  });

  test("a map's own picking layer is its first that picks, else its first", () => {
    expect(views().pickLayerOf({ layerRefs: [{ dataRef: "roads" }, { dataRef: "parks", isPick: true }] })).toBe("parks");
    expect(views().pickLayerOf({ layerRefs: [{ dataRef: "roads" }, { dataRef: "parks" }] })).toBe("roads");
    expect(views().pickLayerOf({ layerRefs: [] })).toBeUndefined();
  });
});

describe("a highlight lights each map alone", () => {
  test("two maps of one table, in two workspaces, each light only their own rows", () => {
    const north = litMap();
    const south = litMap();
    const grammar = grammarThatRan(TWO_MAPS_OF_ONE_TABLE, north.map, south.map);
    const lit = new Map<string, string>();
    const trees = (index: number, positions: number[]) => ({ kind: "map" as const, index, table: "trees", positions });

    views().lightViews(grammar, [trees(0, [1]), trees(1, [0, 2])], lit);
    expect(north.lit).toEqual({ trees: [1] });
    expect(south.lit).toEqual({ trees: [0, 2] });

    // A map whose layer lights nothing is cleared, and the other keeps its rows.
    views().lightViews(grammar, [trees(0, []), trees(1, [2])], lit);
    expect(north.lit).toEqual({});
    expect(south.lit).toEqual({ trees: [2] });
  });

  test("the marks of a row are lit in each layer of them at its own positions, and not asked again while they stay", () => {
    const marks = litMap();
    const setSelection = jest.spyOn(marks.map, "setSelection");
    const spec = { map: { layerRefs: [
      { dataRef: "trees", title: "Left", mark: { width: "tall" } }, { dataRef: "trees", title: "Right", isPick: true, mark: { width: "old" } },
    ] } };
    const grammar = grammarThatRan(spec, marks.map);
    const lit = new Map<string, string>();
    /** The row that the layer that picks has no mark of: the grammar is given no position, and the other layer lights its mark. */
    const view = (left: number[], right: number[]) => ({
      kind: "map" as const, index: 0, table: "trees", positions: right, marks: [{ id: "Left", positions: left }, { id: "Right", positions: right }],
    });
    views().lightViews(grammar, [view([2], [])], lit);
    expect(marks.lit).toEqual({ Left: [2] });
    setSelection.mockClear();
    views().lightViews(grammar, [view([2], [])], lit);
    expect(setSelection).not.toHaveBeenCalled();
    views().lightViews(grammar, [view([], [0])], lit);
    expect(marks.lit).toEqual({ Right: [0] });
    views().lightViews(grammar, [view([], [])], lit);
    expect(marks.lit).toEqual({});
  });

  test("each layer is lit once, on its own map, in the order the maps list them", () => {
    const asked: Array<[string, number[], string | number | undefined]> = [];
    const grammar = {
      highlightOnMap: (table: string, positions: number[], mapId?: string | number) => { asked.push([table, positions, mapId]); },
      clearHighlightOnMap: (table: string, mapId?: string | number) => { asked.push([table, [], mapId]); },
    };
    const spec = { map: [{ layerRefs: [{ dataRef: "roads" }, { dataRef: "trees" }] }, { layerRefs: [{ dataRef: "trees" }] }] };
    // Each layer of each map as a run lists them, each lighting its place in that list; the first is listed twice.
    const layers = views().mapLayerRefs(spec).map(({ index, ref }, at) => ({ kind: "map" as const, index, table: ref.dataRef, positions: [at] }));
    views().lightViews(grammar, [...layers, layers[0]], new Map());
    expect(asked).toEqual([["roads", [0], 0], ["trees", [1], 0], ["trees", [2], 1]]);
  });

  test("a map's tiles are lit on that map alone, though a map draws a table named as its basemap", () => {
    const north = litMap();
    const south = litMap();
    // autk-grammar would light the table trees, on every map that draws one.
    const grammar = grammarThatRan(TWO_MAPS_OF_ONE_TABLE, north.map, south.map);
    const lit = new Map<string, string>();
    const tiles = (index: number, positions: number[]) => ({ kind: "tiles" as const, index, title: "trees", positions });
    views().lightViews(grammar, [tiles(1, [7, 9])], lit);
    expect([north.lit, south.lit]).toEqual([{}, { trees: [7, 9] }]);
    views().lightViews(grammar, [tiles(1, [])], lit);
    expect([north.lit, south.lit]).toEqual([{}, {}]);
  });

  test("a map's tiles that have not changed are not lit again, nor taken for its layer's rows", () => {
    const setSelection = jest.fn();
    const grammar = grammarThatRan(TWO_MAPS_OF_ONE_TABLE, { setSelection }, litMap().map);
    const lit = new Map<string, string>();
    const tiles = (positions: number[]) => ({ kind: "tiles" as const, index: 0, title: "Photo", positions });
    views().lightViews(grammar, [tiles([7])], lit);
    views().lightViews(grammar, [tiles([7])], lit);
    expect(setSelection.mock.calls).toEqual([["Photo", [7]]]);
    // Rows of a table of the map are another view of it: a sync that lights them alone leaves the tiles.
    views().lightViews(grammar, [{ kind: "map", index: 0, table: "trees", positions: [7] }], lit);
    views().lightViews(grammar, [tiles([7])], lit);
    expect(setSelection.mock.calls).toEqual([["Photo", [7]], ["trees", [7]]]);
  });
});

describe("a pick is read from the map that picked", () => {
  /** A map whose picking layer is *picking*, as autk-map keeps it. */
  const pickingMap = (picking: string | null) => ({ activeClickLayer: picking ? { layerInfo: { id: picking } } : null });
  /** Two maps whose layers share a title: each draws another table under it. */
  const spec = {
    map: [
      { layerRefs: [{ dataRef: "roads", title: "Streets", isPick: true }, { dataRef: "parks" }] },
      { id: "detail", workspace: "south", layerRefs: [{ dataRef: "lanes", title: "Streets" }, { dataRef: "trees", isPick: true }] },
    ],
  };

  test("a pick on the second map names its table, though the first map's layer has the same title", () => {
    const grammar = grammarThatRan(spec, pickingMap("Streets"), pickingMap("Streets"));
    expect(mapState().pickOn(grammar, spec, "detail", undefined, panesOf(spec))).toEqual({ index: 1, entry: spec.map[1], table: "lanes" });
    expect(mapState().pickOn(grammar, spec, 1, undefined, panesOf(spec))).toEqual({ index: 1, entry: spec.map[1], table: "lanes" });
    expect(mapState().pickOn(grammar, spec, 0, undefined, panesOf(spec))).toEqual({ index: 0, entry: spec.map[0], table: "roads" });
  });

  test("a map with no layer picking now names its entry's own picking layer", () => {
    const grammar = grammarThatRan(spec, pickingMap("Streets"), pickingMap(null));
    expect(mapState().pickOn(grammar, spec, "detail", undefined, panesOf(spec))).toEqual({ index: 1, entry: spec.map[1], table: "trees" });
  });

  test("a pick that names no map is the first map's, and one that names a map the document has not is none", () => {
    const grammar = grammarThatRan(spec, pickingMap("parks"), pickingMap("Streets"));
    expect(mapState().pickOn(grammar, spec, undefined, undefined, panesOf(spec))).toEqual({ index: 0, entry: spec.map[0], table: "parks" });
    expect(mapState().pickOn(grammar, spec, "east", undefined, panesOf(spec))).toBeNull();
  });

  test("a pick that names its layer is on that layer's table, though the map's menu gave picking to another by then", () => {
    const grammar = grammarThatRan(spec, pickingMap("parks"), pickingMap("trees"));
    expect(mapState().pickOn(grammar, spec, 0, "Streets", panesOf(spec))).toEqual({ index: 0, entry: spec.map[0], table: "roads" });
    expect(mapState().pickOn(grammar, spec, "detail", "Streets", panesOf(spec))).toEqual({ index: 1, entry: spec.map[1], table: "lanes" });
  });

  // The id a basemap has in its map: the title autk-grammar gives one with none, else its own, an empty one too.
  test.each([
    ["with no title", {}, "Basemap"],
    ["with a title", { title: "Aerial photo" }, "Aerial photo"],
    ["with an empty title", { title: "" }, ""],
  ])("a pick on the map tiles of a basemap %s is on no table, under layers or alone", (_name, titled, layerId) => {
    const basemap = { source: { preset: "osmLight" }, ...titled };
    const picked = [{ basemap, layerRefs: [{ dataRef: "roads", isPick: true }] }, { basemap, layerRefs: [] }, { basemap }].map((map) => {
      const drawn = { map };
      // The basemap picks, as the map's menu made it, or a layer over it does again by then.
      return [layerId, "roads"].map((picking) =>
        mapState().pickOn(grammarThatRan(drawn, pickingMap(picking)), drawn, 0, layerId, panesOf(drawn)));
    });
    expect(picked).toEqual([[null, null], [null, null], [null, null]]);
  });

  /** *map* with the layer of a basemap of the id *title*, whose tiles of *pickZoom* can be picked, as autk-map keeps it. */
  const onTiles = (map: object, title: string, pickZoom = 16) => ({
    ...map, layerManager: { layers: [{ layerInfo: { id: title, typeLayer: "tiles" }, pickZoom }] },
  });

  test.each([
    ["with no title", {}, "Basemap"],
    ["with a title", { title: "Aerial photo" }, "Aerial photo"],
    ["with an empty title", { title: "" }, ""],
  ])("a pick on the map tiles of a basemap %s is of tiles, of the zoom the map drew them at, whichever layer picks by then", (_name, titled, layerId) => {
    const drawn = { map: [
      { layerRefs: [{ dataRef: "roads", isPick: true }] },
      { id: "photo", basemap: { source: "osmLight", pickZoom: 19, ...titled }, layerRefs: [{ dataRef: "roads" }] },
    ] };
    for (const picking of [layerId, "roads", null]) {
      const grammar = grammarThatRan(drawn, pickingMap("roads"), onTiles(pickingMap(picking), layerId, 18));
      expect(mapState().tilesPickedOn(grammar, drawn, "photo", layerId, panesOf(drawn))).toEqual({ index: 1, entry: drawn.map[1], zoom: 18 });
      // The map without a basemap, a layer of rows, and a pick that says too little are of no tiles.
      expect(mapState().tilesPickedOn(grammar, drawn, 0, layerId, panesOf(drawn))).toBeNull();
      expect(mapState().tilesPickedOn(grammar, drawn, "photo", "roads", panesOf(drawn))).toBeNull();
      expect(mapState().tilesPickedOn(grammar, drawn, undefined, layerId, panesOf(drawn))).toBeNull();
      expect(mapState().tilesPickedOn(grammar, drawn, "photo", undefined, panesOf(drawn))).toBeNull();
    }
  });

  test("a pick under a title that a layer of the map has is on that layer, not on the basemap", () => {
    const drawn = { map: { basemap: { source: "osmLight" }, layerRefs: [{ dataRef: "roads", title: "Basemap" }] } };
    const grammar = grammarThatRan(drawn, onTiles(pickingMap("Basemap"), "Basemap"));
    expect(mapState().tilesPickedOn(grammar, drawn, 0, "Basemap", panesOf(drawn))).toBeNull();
    expect(mapState().pickOn(grammar, drawn, 0, "Basemap", panesOf(drawn))).toEqual({ index: 0, entry: drawn.map, table: "roads" });
  });

  test("a layer that has the title a basemap gets is picked as any other", () => {
    const own = { map: { layerRefs: [{ dataRef: "parks", isPick: true }, { dataRef: "roads", title: "Basemap" }] } };
    expect(mapState().pickOn(grammarThatRan(own, pickingMap("Basemap")), own, 0, "Basemap", panesOf(own)))
      .toEqual({ index: 0, entry: own.map, table: "roads" });
  });

  test("a pick on the circles autk-grammar draws of a map's trips is on no table", () => {
    const trips = { map: { flowData: { dataRef: "trips" }, layerRefs: [{ dataRef: "roads", isPick: true }] } };
    const grammar = grammarThatRan(trips, pickingMap("flow-origins"));
    expect(mapState().pickOn(grammar, trips, 0, "flow-origins", panesOf(trips))).toBeNull();
    expect(mapState().pickOn(grammar, trips, 0, "roads", panesOf(trips))).toEqual({ index: 0, entry: trips.map, table: "roads" });
  });
});

describe("each view's element and the grammar's targets", () => {
  // Loaded in each test, as the module's first version had none of these.
  const panesModule = () =>
    require("../../../adapters/node/autkViews") as {
      viewElementId: (nodeId: string, kind: "map" | "plot", index: number) => string;
      viewTargets: (nodeId: string, kept: { maps: number[]; plots: number[] }) => Record<string, string | string[]>;
      linksAtHand: (spec: unknown) => any[];
      mapIndexOf: (panes: unknown, mapId: unknown) => number;
    };

  test("the first view of a kind keeps the node's id, and view k adds its index", () => {
    expect(panesModule().viewElementId("n1", "map", 0)).toBe("autk-grammar-map-n1");
    expect(panesModule().viewElementId("n1", "map", 2)).toBe("autk-grammar-map-n1-2");
    expect(panesModule().viewElementId("n1", "plot", 0)).toBe("autk-grammar-plot-n1");
    expect(panesModule().viewElementId("n1", "plot", 1)).toBe("autk-grammar-plot-n1-1");
  });

  test("one view of a kind is named by its id, several by a list, each the element of its place as written", () => {
    expect(panesModule().viewTargets("n1", { maps: [0], plots: [] })).toEqual({ map: "autk-grammar-map-n1" });
    expect(panesModule().viewTargets("n1", { maps: [0, 1], plots: [1] })).toEqual({
      map: ["autk-grammar-map-n1", "autk-grammar-map-n1-1"],
      plot: "autk-grammar-plot-n1-1",
    });
    expect(panesModule().viewTargets("n1", { maps: [], plots: [] })).toEqual({});
  });

  test("a number names a map by its index, whether or not it has an id, and a string by its id alone", () => {
    const panes = panesOf(TWO_MAPS_OF_ONE_TABLE);
    expect(panesModule().mapIndexOf(panes, 1)).toBe(1);
    expect(panesModule().mapIndexOf(panes, "south")).toBe(1);
    expect(panesModule().mapIndexOf(panes, "1")).toBe(-1);
    expect(panesModule().mapIndexOf(null, 0)).toBe(-1);
  });

  test("the links at hand name a plot, a map and a layer the document draws", () => {
    const spec = {
      map: { id: "city", layerRefs: [{ dataRef: "trees" }] },
      plot: [{ id: "heights", dataRef: "trees" }, { id: "areas", dataRef: "parks" }],
      links: [
        { source: "heights", target: "city" },
        { source: "areas", target: "city" },
        { source: "gone", target: "city" },
        { source: "heights", target: "town" },
        { source: "heights", target: "city", layer: "trees" },
      ],
    };
    expect(panesModule().linksAtHand(spec)).toEqual([spec.links[0], spec.links[4]]);
    expect(panesModule().linksAtHand({ map: spec.map })).toEqual([]);
  });
});

test("a drawing held in place still shows, out of reach, and its views' names are those of the ones laid out unseen over it, until they show", () => {
  const { holdInPlace, layOutPanes, showSheet, unseenSheet } = require("../../../adapters/node/autkViews") as typeof import("../../../adapters/node/autkViews");
  const arrangement = arrangeViews({ map: { layerRefs: [] }, plot: { dataRef: "trees" } });
  const wrapper = document.createElement("div");
  document.body.appendChild(wrapper);
  const named = () => ["autk-grammar-map-n1", "autk-grammar-plot-n1"].map((id) => document.getElementById(id) as HTMLElement);
  layOutPanes(wrapper, "n1", arrangement);
  const first = named();
  // A plot names parts of its own SVG, which it draws with.
  first[1].innerHTML = '<svg><clipPath id="autk-grammar-plot-n1-clip"></clipPath></svg>';

  const held = holdInPlace(wrapper);
  const sheet = unseenSheet(wrapper);
  layOutPanes(sheet, "n1", arrangement);
  const second = named();
  expect(second.map((view) => sheet.contains(view))).toEqual([true, true]);
  expect(document.getElementById("autk-grammar-plot-n1-clip")).not.toBeNull();
  expect(Array.from(wrapper.querySelectorAll("[data-curio-autk-pane]")).every((pane) => sheet.contains(pane))).toBe(true);
  for (const view of first) {
    expect(view).toBeVisible();
    expect(view.closest("[inert]")).toBe(held[0]);
  }
  for (const view of second) expect(view).not.toBeVisible();

  showSheet(sheet);
  held.forEach((element) => element.remove());
  for (const view of second) {
    expect(view).toBeVisible();
    expect(view.closest("[inert]")).toBeNull();
  }
  // Held in its turn, a sheet is a drawing like any other.
  expect(holdInPlace(wrapper)).toEqual([sheet]);
  expect(named()).toEqual([null, null]);
  wrapper.remove();
});
