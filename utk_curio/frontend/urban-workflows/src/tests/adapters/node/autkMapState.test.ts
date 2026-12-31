import {
  drawnFeatureAt, layerIdFor, mapDrawingOf, mapStateOf, pickingTableOf, restoreMapLayers, showForEdits, snapshotBeforeSolo,
  snapshotMapLayers, soloMapLayer,
} from "../../../adapters/node/autkMapState";
import { INPUT_ROW } from "../../../utils/autkInput";

/** A map whose layers have *ids*, recording what each was set to. */
function fakeMap(ids: string[]) {
  const set: Record<string, Record<string, unknown>> = {};
  return {
    set,
    layerManager: { layers: ids.map((id) => ({ layerInfo: { id } })) },
    updateRenderInfo: (id: string, info: Record<string, unknown>) => {
      set[id] = { ...(set[id] ?? {}), ...info };
    },
    requestRender: () => undefined,
  };
}

const spec = {
  map: {
    layerRefs: [
      { dataRef: "input_0", title: "Social vulnerability" },
      { dataRef: "[!! input_1 !!]", title: "Building height (m)" },
      { dataRef: "input_2" },
    ],
  },
};

describe("layerIdFor", () => {
  test("a titled layer goes by its title, an untitled one by its table", () => {
    expect(layerIdFor(spec, "input_0")).toBe("Social vulnerability");
    expect(layerIdFor(spec, "input_1")).toBe("Building height (m)");
    expect(layerIdFor(spec, "input_2")).toBe("input_2");
    expect(layerIdFor(spec, "input_9")).toBe("input_9");
    expect(layerIdFor(null, "input_0")).toBe("input_0");
  });
});

test("showing a titled layer alone keeps it and hides the others", () => {
  // autk-grammar 4.2 ids: titles where there are titles.
  const map = fakeMap(["Social vulnerability", "Building height (m)", "input_2"]);
  soloMapLayer(map, layerIdFor(spec, "input_1"));
  expect(map.set["Building height (m)"]).toMatchObject({ isSkip: false, isClick: true });
  expect(map.set["Social vulnerability"]).toMatchObject({ isSkip: true });
  expect(map.set["input_2"]).toMatchObject({ isSkip: true });
});

test("showing a layer alone, and the others again, leaves the map's basemap under them as it was", () => {
  // autk-grammar 5.7.0's basemap: autk-map's tiles layer, under its title.
  const map = fakeMap(["Social vulnerability", "input_2"]);
  map.layerManager.layers.unshift({ layerInfo: { id: "Streets", typeLayer: "tiles" } } as any);
  soloMapLayer(map, "input_2");
  expect(map.set["Social vulnerability"]).toMatchObject({ isSkip: true });
  expect(map.set["input_2"]).toMatchObject({ isSkip: false, isClick: true });
  soloMapLayer(map, null, { "Social vulnerability": { isSkip: false }, input_2: { isSkip: false } });
  expect(map.set["Social vulnerability"]).toMatchObject({ isSkip: false });
  expect(map.set["Streets"]).toBeUndefined();
});

/**
 * A map as autk-map 5 keeps its layers, *picking* the one that picks (its
 * `isClick`, the map's `activeClickLayer`): each layer's render settings, and
 * one picking layer at a time.
 */
function pickingMap(ids: string[], picking: string) {
  const layers = ids.map((id) => ({ layerInfo: { id }, layerRenderInfo: { isSkip: false, isClick: id === picking } as Record<string, unknown> }));
  const map = {
    layerManager: { layers },
    get activeClickLayer() {
      return layers.find((layer) => layer.layerRenderInfo.isClick) ?? null;
    },
    updateRenderInfo: jest.fn((id: string, info: Record<string, unknown>) => {
      if (info.isClick === true) for (const layer of layers) layer.layerRenderInfo.isClick = false;
      Object.assign(layers.find((layer) => layer.layerInfo.id === id)!.layerRenderInfo, info);
    }),
    requestRender: () => undefined,
  };
  /** Each layer: whether it is shown, and whether it picks. */
  const shown = () =>
    Object.fromEntries(layers.map((layer) => [layer.layerInfo.id, { shown: !layer.layerRenderInfo.isSkip, picks: !!layer.layerRenderInfo.isClick }]));
  return { map, grammar: { maps: [map] }, shown };
}

describe("the map as a Map Editor node feeding it asks", () => {
  test("an action makes its layer the one that picks, and ending it puts the document's back", () => {
    const { map, grammar, shown } = pickingMap(["buildings", "parks"], "parks");
    const before = snapshotBeforeSolo(grammar);
    showForEdits(map, null, { solo: null, picking: "buildings" }, before);
    expect(shown()).toEqual({ buildings: { shown: true, picks: true }, parks: { shown: true, picks: false } });
    showForEdits(map, { solo: null, picking: "buildings" }, { solo: null, picking: null }, before);
    expect(shown()).toEqual({ buildings: { shown: true, picks: false }, parks: { shown: true, picks: true } });
  });

  test("Show only this layer turned on and off during an action leaves the action's layer the one that picks", () => {
    const { map, grammar, shown } = pickingMap(["buildings", "parks"], "parks");
    const before = snapshotBeforeSolo(grammar);
    showForEdits(map, null, { solo: null, picking: "buildings" }, before);
    showForEdits(map, { solo: null, picking: "buildings" }, { solo: "buildings", picking: "buildings" }, before);
    expect(shown()).toEqual({ buildings: { shown: true, picks: true }, parks: { shown: false, picks: false } });
    showForEdits(map, { solo: "buildings", picking: "buildings" }, { solo: null, picking: "buildings" }, before);
    expect(shown()).toEqual({ buildings: { shown: true, picks: true }, parks: { shown: true, picks: false } });
    showForEdits(map, { solo: null, picking: "buildings" }, { solo: null, picking: null }, before);
    expect(shown()).toEqual({ buildings: { shown: true, picks: false }, parks: { shown: true, picks: true } });
  });

  test("an action ended puts back only the layer that picked: a layer hidden meanwhile through the map's menu stays hidden", () => {
    const { map, grammar, shown } = pickingMap(["buildings", "parks"], "parks");
    const before = snapshotBeforeSolo(grammar);
    showForEdits(map, null, { solo: null, picking: "buildings" }, before);
    map.updateRenderInfo("parks", { isSkip: true });
    showForEdits(map, { solo: null, picking: "buildings" }, { solo: null, picking: null }, before);
    expect(shown()).toEqual({ buildings: { shown: true, picks: false }, parks: { shown: false, picks: true } });
  });

  test("a map drawn again during an action picks on the action's layer and keeps what was set on its layers", () => {
    const { map, shown } = pickingMap(["buildings", "parks"], "parks");
    // Hidden through the map's menu during the action, and kept across the draw.
    map.updateRenderInfo("parks", { isSkip: true });
    showForEdits(map, null, { solo: null, picking: "buildings" }, { buildings: { isSkip: false }, parks: { isSkip: false, isClick: true } });
    expect(shown()).toEqual({ buildings: { shown: true, picks: true }, parks: { shown: false, picks: false } });
  });

  test("an action makes its layer pick with isClick, and its end gives picking back to the layer whose snapshot had isClick", () => {
    const { map, grammar, shown } = pickingMap(["buildings", "parks"], "parks");
    const before = snapshotBeforeSolo(grammar);
    expect(before).toEqual({ buildings: { isSkip: false }, parks: { isSkip: false, isClick: true } });

    showForEdits(map, null, { solo: null, picking: "buildings" }, before);
    expect(map.updateRenderInfo.mock.calls).toEqual([["buildings", { isClick: true }, { keepSelection: true }]]);

    map.updateRenderInfo.mockClear();
    showForEdits(map, { solo: null, picking: "buildings" }, { solo: null, picking: null }, before);
    expect(map.updateRenderInfo.mock.calls).toEqual([["parks", { isClick: true }, { keepSelection: true }]]);
    expect(shown()).toEqual({ buildings: { shown: true, picks: false }, parks: { shown: true, picks: true } });
  });

  test("a basemap that picked before a layer was shown alone picks again once the others show, and is never hidden", () => {
    // The map's menu had given picking to the basemap's tiles.
    const { map, grammar, shown } = pickingMap(["Aerial photo", "buildings", "parks"], "Aerial photo");
    Object.assign(map.layerManager.layers[0].layerInfo, { typeLayer: "tiles" });
    const before = snapshotBeforeSolo(grammar);
    showForEdits(map, null, { solo: "buildings", picking: null }, before);
    expect(shown()).toEqual({
      "Aerial photo": { shown: true, picks: false }, buildings: { shown: true, picks: true }, parks: { shown: false, picks: false },
    });
    showForEdits(map, { solo: "buildings", picking: null }, { solo: null, picking: null }, before);
    expect(shown()).toEqual({
      "Aerial photo": { shown: true, picks: true }, buildings: { shown: true, picks: false }, parks: { shown: true, picks: false },
    });
    // So does one that picked before an action worked on a layer.
    showForEdits(map, null, { solo: null, picking: "parks" }, before);
    expect(shown()).toMatchObject({ "Aerial photo": { picks: false }, parks: { picks: true } });
    showForEdits(map, { solo: null, picking: "parks" }, { solo: null, picking: null }, before);
    expect(shown()).toMatchObject({ "Aerial photo": { picks: true }, parks: { picks: false } });
  });

  test("guard: a snapshot that marks autk-map 4's isPick gives picking back to no layer", () => {
    // autk-map 5 names the layer that picks by isClick and ignores a key it does not know.
    const { map } = pickingMap(["buildings", "parks"], "buildings");
    showForEdits(map, { solo: null, picking: "buildings" }, { solo: null, picking: null }, { buildings: { isSkip: false }, parks: { isSkip: false, isPick: true } });
    expect(map.updateRenderInfo).not.toHaveBeenCalled();
  });
});

/**
 * `pickingMap` of the layers of *lit*, each lighting its positions, as
 * autk-map 5 keeps them (`highlightedIds`): the layer that had the click lights
 * nothing once another takes it, unless autk-map is asked to keep what it
 * lights (`keepSelection`), and `setSelection` lights a layer whichever has it.
 */
function lightingMap(lit: Record<string, number[]>, picking: string) {
  const { map, grammar } = pickingMap(Object.keys(lit), picking);
  const layers: any[] = map.layerManager.layers;
  for (const layer of layers) layer.highlightedIds = [...lit[layer.layerInfo.id]];
  const set = map.updateRenderInfo;
  Object.assign(map, {
    updateRenderInfo: jest.fn((id: string, info: Record<string, unknown>, { keepSelection = false } = {}) => {
      const had = map.activeClickLayer as any;
      set(id, info);
      if (info.isClick === true && had && had.layerInfo.id !== id && !keepSelection) had.highlightedIds = [];
    }),
    setSelection: jest.fn((id: string, positions: number[]) => {
      layers.find((layer) => layer.layerInfo.id === id).highlightedIds = [...positions];
    }),
  });
  return {
    map: map as typeof map & { setSelection: jest.Mock },
    before: snapshotBeforeSolo(grammar),
    alight: () => Object.fromEntries(layers.map((layer) => [layer.layerInfo.id, layer.highlightedIds])),
  };
}

describe("what a map lights as a Map Editor node takes its click and gives it back", () => {
  const ON_BUILDINGS = { solo: null, picking: "buildings" };
  const DONE = { solo: null, picking: null };

  test("what the layer that had the click lights stays lit through an action on another layer", () => {
    const { map, before, alight } = lightingMap({ photo: [7, 8], buildings: [], parks: [2] }, "photo");
    expect(showForEdits(map, null, ON_BUILDINGS, before)).toBe(false);
    expect(alight()).toEqual({ photo: [7, 8], buildings: [], parks: [2] });
    // Nothing picked with the action's tools: its layer loses nothing.
    expect(showForEdits(map, ON_BUILDINGS, DONE, before)).toBe(false);
    expect(alight()).toEqual({ photo: [7, 8], buildings: [], parks: [2] });
    // It never went out: the map was not asked to light it again.
    expect(map.setSelection).not.toHaveBeenCalled();
  });

  test("what an action picked goes with it, and the map says so: a selection may still name rows of that layer", () => {
    const { map, before, alight } = lightingMap({ photo: [7], buildings: [], parks: [] }, "photo");
    showForEdits(map, null, ON_BUILDINGS, before);
    map.setSelection("buildings", [4]);
    expect(showForEdits(map, ON_BUILDINGS, DONE, before)).toBe(true);
    expect(alight()).toEqual({ photo: [7], buildings: [], parks: [] });
  });

  test("one action after another on two layers: the first's picks go, and what the others light stays", () => {
    const { map, before, alight } = lightingMap({ photo: [7], buildings: [], parks: [2] }, "photo");
    showForEdits(map, null, ON_BUILDINGS, before);
    map.setSelection("buildings", [4]);
    expect(showForEdits(map, ON_BUILDINGS, { solo: null, picking: "parks" }, before)).toBe(true);
    expect(alight()).toEqual({ photo: [7], buildings: [], parks: [2] });
  });

  test("a layer hidden while another is shown alone lights the same once it shows again", () => {
    const { map, before, alight } = lightingMap({ buildings: [], parks: [2, 3] }, "parks");
    showForEdits(map, null, { solo: "buildings", picking: "buildings" }, before);
    expect(showForEdits(map, { solo: "buildings", picking: "buildings" }, DONE, before)).toBe(false);
    expect(alight()).toEqual({ buildings: [], parks: [2, 3] });
    expect(map.setSelection).not.toHaveBeenCalled();
  });

  test("what an action picked stays on a map where no layer had the click before it, since none takes it then", () => {
    const { map, before, alight } = lightingMap({ buildings: [], parks: [2] }, "none");
    showForEdits(map, null, ON_BUILDINGS, before);
    map.setSelection("buildings", [4]);
    expect(showForEdits(map, ON_BUILDINGS, DONE, before)).toBe(false);
    expect(alight()).toEqual({ buildings: [4], parks: [2] });
  });

  test("guard: a map that lights nothing is asked to light nothing", () => {
    const { map, before } = lightingMap({ buildings: [], parks: [] }, "parks");
    showForEdits(map, null, ON_BUILDINGS, before);
    showForEdits(map, ON_BUILDINGS, DONE, before);
    expect(map.setSelection).not.toHaveBeenCalled();
    // Nor is a map that is not drawn.
    expect(showForEdits(undefined, null, ON_BUILDINGS, before)).toBe(false);
  });
});

/**
 * A grammar whose one map draws *layers*, the one of id *picking* the layer
 * that picks, each found by its table as autk-grammar finds it (`mapLayer`).
 */
function drawnGrammar(layers: any[], picking: string | null = null) {
  const map = {
    layerManager: { layers, origin: [100, 200] },
    get activeClickLayer() {
      return layers.find((layer) => layer.layerInfo.id === picking) ?? null;
    },
  };
  return {
    maps: [map],
    mapLayer: (table: string) => {
      const layerId = layerIdFor(spec, table);
      return layers.some((layer) => layer.layerInfo.id === layerId) ? { map, layerId } : undefined;
    },
  };
}

describe("pickingTableOf", () => {
  const layers = ["Social vulnerability", "Building height (m)", "input_2"].map((id) => ({ layerInfo: { id } }));

  test("a pick is on the layer that picks now, not the document's first that may", () => {
    expect(pickingTableOf(drawnGrammar(layers, "input_2"), spec, "input_0")).toBe("input_2");
    expect(pickingTableOf(drawnGrammar(layers, "Building height (m)"), spec, "input_0")).toBe("input_1");
  });

  test("guard: a map with no layer that picks names none", () => {
    expect(pickingTableOf(drawnGrammar(layers, null), spec, "input_0")).toBeNull();
    expect(pickingTableOf(null, spec, "input_0")).toBeNull();
  });

  test("guard: a pick named by the picked layer's id, its title or its table, is on that layer", () => {
    // autk-grammar 5's map:picking names the layer picked by its id: its title,
    // else its table. The grammar's mapLayer finds a map by a table only, so a
    // title finds no map there, and the node's one map is the map picked on.
    const titled = drawnGrammar(layers, "Building height (m)");
    const byTableOnly = {
      ...titled,
      mapLayer: (table: string) => (["input_0", "input_1", "input_2"].includes(table) ? titled.mapLayer(table) : undefined),
    };
    expect(pickingTableOf(byTableOnly, spec, "Building height (m)")).toBe("input_1");
    expect(pickingTableOf(drawnGrammar(layers, "input_2"), spec, "input_2")).toBe("input_2");
    expect(pickingTableOf(drawnGrammar(layers, "Social vulnerability"), spec, "Social vulnerability")).toBe("input_0");
  });
});

describe("a layer of one map of several", () => {
  // Loaded in each test with the map it names, which the module's first version had no place for.
  const state = () =>
    require("../../../adapters/node/autkMapState") as {
      mapLayerOf: (grammar: unknown, table: string, mapId?: string | number) => any;
      pickingTableOf: (
        grammar: unknown, spec: unknown, table: string | undefined, mapId?: string | number, panes?: unknown,
      ) => string | null;
    };
  const { grammarThatRan } = require("../../_support/autkGrammarMaps");
  const { panesOf } = require("../../_support/autkArrangeViews");
  /** A map whose one layer, of id *id*, is *layer*, and whose picking layer is *picking*. */
  const oneLayerMap = (id: string, layer: any, picking: string | null = null) => ({
    layerManager: { layers: [layer] },
    activeClickLayer: picking ? { layerInfo: { id: picking } } : null,
  });

  test("two maps of one table each find their own layer of it, by the map's index or id", () => {
    const north = { layerInfo: { id: "trees" }, components: [{ featureIndex: 0 }] };
    const south = { layerInfo: { id: "trees" }, components: [{ featureIndex: 1 }, { featureIndex: 0 }] };
    const twoMaps = { map: [{ layerRefs: [{ dataRef: "trees" }] }, { id: "south", workspace: "south", layerRefs: [{ dataRef: "trees" }] }] };
    const grammar = grammarThatRan(twoMaps, oneLayerMap("trees", north), oneLayerMap("trees", south));
    expect(state().mapLayerOf(grammar, "trees", 0)).toBe(north);
    expect(state().mapLayerOf(grammar, "trees", 1)).toBe(south);
    expect(state().mapLayerOf(grammar, "trees", "south")).toBe(south);
    // Without a map named, the last map's, as autk-grammar's mapLayer finds it.
    expect(state().mapLayerOf(grammar, "trees")).toBe(south);
  });

  test("a pick on the map it names is on that map's picking layer, among that map's layers alone", () => {
    // Both maps title a layer Streets, each over another table.
    const twoMaps = {
      map: [
        { layerRefs: [{ dataRef: "roads", title: "Streets" }] },
        { id: "detail", layerRefs: [{ dataRef: "lanes", title: "Streets" }] },
      ],
    };
    const streets = { layerInfo: { id: "Streets" } };
    const grammar = grammarThatRan(twoMaps, oneLayerMap("Streets", streets, "Streets"), oneLayerMap("Streets", streets, "Streets"));
    expect(state().pickingTableOf(grammar, twoMaps, "Streets", "detail", panesOf(twoMaps))).toBe("lanes");
    expect(state().pickingTableOf(grammar, twoMaps, "Streets", 1, panesOf(twoMaps))).toBe("lanes");
    expect(state().pickingTableOf(grammar, twoMaps, "Streets", 0, panesOf(twoMaps))).toBe("roads");
  });
});

describe("what a map draws and lights, as autk-map and autk-db hold it", () => {
  // autk-db exported three trees; autk-map drew none for the second, and holds
  // each point less the map's origin, [100, 200].
  const tree = (name: string, x: number, y: number, row: number) => ({
    type: "Feature", geometry: { type: "Point", coordinates: [x, y] }, properties: { name, [INPUT_ROW]: row },
  });
  const exported = [tree("oak", 110, 210, 4), tree("elm", 120, 220, 2), tree("ash", 130, 230, 7)];
  const trees = () => ({
    layerInfo: { id: "input_2" },
    layerRenderInfo: { isClick: true },
    components: [{ featureIndex: 0, nPoints: 1 }, { featureIndex: 2, nPoints: 2 }],
    pointInstances: new Float32Array([10, 10, 30, 30]),
    highlightedIds: [1],
  });
  const readBack = (features: any[]) => ({
    features: () => Promise.resolve(features),
    rows: () => Promise.resolve([4, 7]),
  });

  test("a layer lights the feature it drew there, without the row Curio tags it with", async () => {
    expect(await mapStateOf(drawnGrammar([trees()]), spec, readBack(exported))).toEqual({
      input_2: { pick: true, lit: [{ name: "ash" }], positions: [1], drawn: 2, rows: 2, pointDrift: 0 },
    });
  });

  test("guard: features read back in another order than the map was handed lie away from its points", async () => {
    const state = await mapStateOf(drawnGrammar([trees()]), spec, readBack([...exported].reverse()));
    expect(state!.input_2.pointDrift).toBeGreaterThan(20);
  });

  test("the feature a layer draws at a position, counted from the end when negative", () => {
    const grammar = drawnGrammar([trees()]);
    expect(drawnFeatureAt(grammar, "input_2", exported, 0)).toEqual({ name: "oak" });
    expect(drawnFeatureAt(grammar, "input_2", exported, -1)).toEqual({ name: "ash" });
    expect(drawnFeatureAt(grammar, "input_2", exported, 2)).toBeNull();
    expect(drawnFeatureAt(grammar, "input_0", exported, 0)).toBeNull();
  });
});

describe("each building's top, as a buildings layer draws it", () => {
  // Read off the module, so a checkout without the reader fails each case on its own.
  const { mapDrawingOf, handedFeaturesOf } = require("../../../adapters/node/autkMapState") as any;
  // Towers of 30, 12 and 45 m, each a box of 8 points: its floor at 0, its
  // roof at its height. autk-map keeps, on each component of a layer, the
  // points of it and of every component before it (`loadComponent`).
  const box = (x: number, top: number) => [0, top].flatMap((z) =>
    [[x, 0], [x + 10, 0], [x + 10, 10], [x, 10]].flatMap(([px, py]) => [px, py, z]));
  const HEIGHTS = [30, 12, 45];
  const towers = (heights: number[], counts: number[]) => ({
    layerInfo: { id: "towers", typeLayer: "buildings" },
    _dimension: 3,
    position: new Float32Array(heights.flatMap((height, at) => box(20 * at, height))),
    components: counts.map((nPoints, featureIndex) => ({ featureIndex, nPoints })),
  });
  const drawnTowers = (layer: any) => mapDrawingOf(drawnGrammar([layer])).layers.find((drawn: any) => drawn.id === "towers");

  test("each building's top is the highest of its own points, which the components count running", () => {
    const drawn = drawnTowers(towers(HEIGHTS, [8, 16, 24]));
    expect(drawn.spans).toEqual([[0, 8], [8, 16], [16, 24]]);
    expect(drawn.tops).toEqual(HEIGHTS);
  });

  test("a map's terrain is read from autk-map 5's terrain path: its height source's heights, and its finest level's grid", () => {
    // autk-map 5 keeps a terrain raster's heights as a height source, its
    // finest level first.
    const terrainMap = (path: unknown) => ({ maps: [{ layerManager: { layers: [] }, _terrainRenderPath: path }] });
    const heightSource = { minHeight: -3, maxHeight: 112.5, levels: [{ width: 257, height: 129 }, { width: 129, height: 65 }] };
    expect(mapDrawingOf(terrainMap({ heightSource })).terrain).toEqual({ minHeight: -3, maxHeight: 112.5, width: 257, height: 129 });
    // No terrain path, and a height source with no level, read as no terrain.
    expect(mapDrawingOf(terrainMap(undefined)).terrain).toBeNull();
    expect(mapDrawingOf(terrainMap({ heightSource: { ...heightSource, levels: [] } })).terrain).toBeNull();
  });

  test("a map's lens is read where it is on the ground and on the canvas, with the layers in it", () => {
    // A map of 200 by 100 units around (1000, 2000), whose matrix, column by column, takes a unit to 1/100 across and 1/50 up.
    const layer = (id: string, isLens?: boolean) => ({ layerInfo: { id, typeLayer: "polygons" }, layerRenderInfo: { isLens } });
    const lensMap = (lens: number[] | null) => ({ maps: [{
      lens,
      layerManager: { layers: [layer("rain"), layer("humidity", true)], origin: [1000, 2000] },
      camera: { getViewProjectionMatrix: () => [0.01, 0, 0, 0, 0, 0.02, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1] },
    }] });
    const { bounds, corners, layers } = mapDrawingOf(lensMap([950, 1975, 1050, 2050])).lens;
    expect({ bounds, layers }).toEqual({ bounds: [950, 1975, 1050, 2050], layers: ["humidity"] });
    // Half a view west of the middle and half a view south; half a view east and up to the canvas's top.
    [[0.25, 0.75], [0.75, 0]].forEach((corner, at) => corner.forEach((place, i) => expect(corners[at][i]).toBeCloseTo(place, 10)));
    expect(mapDrawingOf(lensMap(null)).lens).toBeNull();
  });

  test("a building drawn with no point has no top, and the one after it keeps its own", () => {
    // The second tower drew nothing: its running count stays at the first's.
    const drawn = drawnTowers(towers([30, 45], [8, 8, 16]));
    expect(drawn.spans).toEqual([[0, 8], [8, 8], [8, 16]]);
    expect(drawn.tops).toEqual([30, null, 45]);
  });

  test("the features a grammar handed autk-map for a table, each with its row and the keys of its top it holds", async () => {
    const collection = {
      type: "FeatureCollection",
      features: [
        { type: "Feature", geometry: { type: "Point", coordinates: [0, 0] }, properties: { height: 30, name: "a", [INPUT_ROW]: 0 } },
        { type: "Feature", geometry: null, properties: { height: 9, [INPUT_ROW]: 1 } },
        { type: "Feature", geometry: { type: "Point", coordinates: [1, 1] }, properties: { "building:levels": 2, [INPUT_ROW]: 2 } },
        { type: "Feature", geometry: { type: "Point", coordinates: [2, 2] }, properties: { name: "c" } },
      ],
    };
    // autk-grammar 5.6.0's lookup of a map's layer of a table: the map by its
    // index, and the collection the run handed autk-map for the layer.
    const grammar = {
      mapLayer: (dataRef: string, mapId?: string | number) => (
        dataRef === "towers" && mapId === 0 ? { map: {}, layerId: "towers", collection } : undefined
      ),
    };
    expect(await handedFeaturesOf(grammar, "towers", 0)).toEqual([
      { row: 0, tops: { height: 30 } },
      { row: 2, tops: { "building:levels": 2 } },
      { row: null, tops: {} },
    ]);
    expect(await handedFeaturesOf(grammar, "roads", 0)).toBeNull();
    // Another map draws no layer of the table.
    expect(await handedFeaturesOf(grammar, "towers", 1)).toBeNull();
    expect(await handedFeaturesOf({}, "towers", 0)).toBeNull();
  });
});

/**
 * A map whose layers *ids* are each colored by value, as autk-map keeps its
 * legend: on the layer the map UI's `activeLayer` names, which moves to each
 * layer whose colors are set (`updateColorMap`, or `updateRenderInfo` with
 * `isColorMap`), as autk-map's `refreshLegend(layer)` moves it.
 */
function legendMap(ids: string[], legend: string) {
  const layers = ids.map((id) => ({
    layerInfo: { id },
    layerRenderInfo: { isColorMap: true, colormap: { config: { interpolator: "interpolateViridis" } } } as Record<string, any>,
  }));
  const layer = (id: string) => layers.find((candidate) => candidate.layerInfo.id === id)!;
  const ui = { activeLayer: layer(legend) as any, refreshLegend: jest.fn() };
  const map = {
    layerManager: { layers },
    ui,
    updateRenderInfo: (id: string, info: Record<string, unknown>) => {
      Object.assign(layer(id).layerRenderInfo, info);
      if ("isColorMap" in info) ui.activeLayer = layer(id);
    },
    updateColorMap: (id: string) => {
      ui.activeLayer = layer(id);
    },
    requestRender: () => undefined,
  };
  return { map, grammar: { maps: [map] } };
}

describe("a layer's legend, across a draw that keeps what was set on the layers", () => {
  test("the legend shows the layer it showed before the draw, not the last layer whose colors were put back", () => {
    // The document's `legend: true` layer, or the one picked in the map's menu.
    const before = legendMap(["Income", "Schools"], "Income");
    const state = snapshotMapLayers(before.grammar, 0);

    // The new map's legend shows the layer its run set: Income again.
    const after = legendMap(["Income", "Schools"], "Income");
    restoreMapLayers(after.map, state);
    expect(after.map.ui.activeLayer.layerInfo.id).toBe("Income");
  });

  test("a legend the person moved to another layer stays on it", () => {
    const before = legendMap(["Income", "Schools", "Parks"], "Parks");
    before.map.ui.activeLayer = before.map.layerManager.layers[1];
    const state = snapshotMapLayers(before.grammar, 0);

    const after = legendMap(["Income", "Schools", "Parks"], "Income");
    restoreMapLayers(after.map, state);
    expect(after.map.ui.activeLayer.layerInfo.id).toBe("Schools");
  });
});

/**
 * A map with the map tiles *title* under one layer, as autk-map 5 keeps them:
 * *stats* are the tiles' (`getTileStats`), which only their layer has.
 */
function tiledMap(title: string, info: Record<string, unknown>, stats: Record<string, unknown>) {
  const layers = [
    { layerInfo: { id: title, typeLayer: "tiles" }, layerRenderInfo: { isSkip: false, opacity: 1, ...info } as Record<string, unknown> },
    { layerInfo: { id: "Sidewalks", typeLayer: "polylines" }, layerRenderInfo: { isSkip: false, opacity: 1 } as Record<string, unknown> },
  ];
  const map = {
    layerManager: { layers },
    getTileStats: (id: string) => (id === title ? stats : null),
    updateRenderInfo: (id: string, changed: Record<string, unknown>) => {
      Object.assign(layers.find((layer) => layer.layerInfo.id === id)!.layerRenderInfo, changed);
    },
    // autk-map leaves a tile layer's colors alone, with no error.
    updateColorMap: () => undefined,
    requestRender: () => undefined,
  };
  return { map, grammar: { maps: [map] } };
}

describe("the map tiles under a map's layers (`basemap`)", () => {
  test("their title, whether they show, their opacity, the zoom of those the view needs, and whether each of those came or was refused", () => {
    const loading = { zoom: 17, selectedTiles: 6, readyTiles: 2, fallbackTiles: 1, missingTiles: 3, idle: false };
    expect(mapDrawingOf(tiledMap("Photo", { opacity: 0.6 }, loading).grammar)!.tiles).toEqual({
      title: "Photo", shown: true, opacity: 0.6, zoom: 17, selected: 6, ready: 2, missing: 3, settled: false,
    });
    const settled = { ...loading, readyTiles: 5, fallbackTiles: 0, missingTiles: 1, idle: true };
    expect(mapDrawingOf(tiledMap("Photo", { isSkip: true }, settled).grammar)!.tiles).toMatchObject({ shown: false, missing: 1, settled: true });
    // The last tiles came, and autk-map is idle once its next frame has drawn them.
    const undrawn = { ...loading, readyTiles: 4, fallbackTiles: 2, missingTiles: 0, idle: false };
    expect(mapDrawingOf(tiledMap("Photo", {}, undrawn).grammar)!.tiles).toMatchObject({ selected: 6, ready: 4, missing: 0, settled: false });
    // A map asks for no tile before it draws its first frame.
    const unseen = { zoom: null, selectedTiles: 0, readyTiles: 0, missingTiles: 0, idle: true };
    expect(mapDrawingOf(tiledMap("Photo", {}, unseen).grammar)!.tiles).toMatchObject({ zoom: null, selected: 0, settled: false });
    expect(mapDrawingOf(legendMap(["Income"], "Income").grammar)!.tiles).toBeNull();
  });

  test("stay as the person set them across a draw that keeps what was set on the layers", () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
    const state = snapshotMapLayers(tiledMap("Photo", { isSkip: true, opacity: 0.4, colormap: { config: {} } }, {}).grammar);
    const after = tiledMap("Photo", {}, {});
    restoreMapLayers(after.map, state);
    expect(after.map.layerManager.layers[0].layerRenderInfo).toMatchObject({ isSkip: true, opacity: 0.4 });
    expect(after.map.layerManager.layers[1].layerRenderInfo).toMatchObject({ isSkip: false, opacity: 1 });
    expect(warn).not.toHaveBeenCalled();
    warn.mockRestore();
  });
});

describe("the color scale of the layer a map keeps for its legend, shown or not", () => {
  // Read off the module, so a checkout without the reader fails each case on its own.
  const { mapDrawingOf } = require("../../../adapters/node/autkMapState") as any;

  test("the labels autk-map computes for the legend's color bar, in order", () => {
    // A map whose showUi hides the legend builds no legend, and autk-map
    // keeps the layer and computes its labels all the same.
    const { map, grammar } = legendMap(["Income", "Schools"], "Schools");
    map.layerManager.layers[1].layerRenderInfo.colormap.computedLabels = ["0", "12.5", "25"];
    const drawn = mapDrawingOf(grammar);
    expect(drawn.legend).toBe("Schools");
    expect(drawn.scale).toEqual(["0", "12.5", "25"]);
  });

  test("a layer that is not colored by value has no scale", () => {
    const { map, grammar } = legendMap(["Income"], "Income");
    Object.assign(map.layerManager.layers[0].layerRenderInfo, { isColorMap: false });
    map.layerManager.layers[0].layerRenderInfo.colormap.computedLabels = ["0", "1"];
    expect(mapDrawingOf(grammar).scale).toBeNull();
    // Nor does a map with no such layer.
    map.ui.activeLayer = null;
    expect(mapDrawingOf(grammar).scale).toBeNull();
  });
});

describe("what a map draws of the keys autk-grammar 5.7.4 adds, as the e2e tests read it", () => {
  // Read off the module, so a checkout without the reader fails each case on its own.
  const { mapDrawingOf } = require("../../../adapters/node/autkMapState") as any;

  /** A map of autk-map 5 with *layers*, and what else of it *more* sets. */
  const mapOf = (layers: any[], more: Record<string, unknown> = {}) => ({ layerManager: { layers }, ...more });

  test("a raster's cells, as a true color image or as values, and the size and number of a layer's points", () => {
    const photo = {
      layerInfo: { id: "photo" }, rasterMode: "rgb", isCategoricalRaster: false, rasterResX: 2, rasterResY: 1,
      rasterData: new Float32Array([200, 40, 40, 255, 40.4, 160, 70, 255]), rasterValues: new Float32Array(0),
    };
    const classes = {
      layerInfo: { id: "classes" }, rasterMode: "scalar", isCategoricalRaster: true, rasterResX: 1, rasterResY: 2,
      rasterData: new Float32Array([31, 120, 180, 255, 51, 160, 44, 255]), rasterValues: new Float32Array([0, 1]),
    };
    const stops = {
      layerInfo: { id: "stops", typeLayer: "points" }, layerRenderInfo: { pointSize: 12 },
      pointInstances: new Float32Array([0, 0, 10, 5, 20, 10]),
    };
    const drawn = mapDrawingOf({ maps: [mapOf([photo, classes, stops])] });
    const layer = (id: string) => drawn.layers.find((candidate: any) => candidate.id === id);
    expect(layer("photo").raster).toEqual({
      mode: "rgb", categorical: false, width: 2, height: 1, rgba: [200, 40, 40, 255, 40, 160, 70, 255], values: null,
    });
    expect(layer("classes").raster).toEqual({
      mode: "scalar", categorical: true, width: 1, height: 2, rgba: [31, 120, 180, 255, 51, 160, 44, 255], values: [0, 1],
    });
    expect(layer("stops").raster).toBeNull();
    expect(layer("stops").pointSize).toBe(12);
    expect(layer("stops").points).toBe(3);
    expect(layer("photo").pointSize).toBeNull();
    expect(layer("photo").points).toBeNull();

    // A raster of more cells than are read gives its size alone.
    const big = { ...photo, rasterResX: 65, rasterResY: 64, rasterData: new Float32Array(65 * 64 * 4) };
    expect(mapDrawingOf({ maps: [mapOf([big])] }).layers[0].raster).toEqual({
      mode: "rgb", categorical: false, width: 65, height: 64, rgba: null, values: null,
    });
  });

  test("the named selections, the trips and buildings the grammar read, and the terrain tiles", () => {
    const region = { kind: "region", ring: [[0, 0], [1, 0], [1, 1], [0, 0]] };
    const map = mapOf([], {
      namedSelections: [
        { name: "West", color: "#126a82", places: [region] },
        { name: "Nowhere", color: "#6d28d9", places: [] },
      ],
      getTerrainTileStats: () => ({ readyTiles: 4, failedTiles: 0, complete: true, levels: 2 }),
    });
    const grammar = {
      maps: [map],
      getFlowRows: (index: number) => (index === 0 ? [0, 2] : undefined),
      getBuildingAnalysis: (index: number) => (index === 0 ? { type: "visibility", picked: 0, scores: [0, 0.5] } : undefined),
    };
    const drawn = mapDrawingOf(grammar);
    expect(drawn.namedSelections).toEqual([
      { name: "West", color: "#126a82", regions: 1 },
      { name: "Nowhere", color: "#6d28d9", regions: 0 },
    ]);
    expect(drawn.flowRows).toEqual([0, 2]);
    expect(drawn.buildingAnalysis).toEqual({ type: "visibility", picked: 0, scores: [0, 0.5] });
    expect(drawn.terrainTiles).toEqual({ readyTiles: 4, failedTiles: 0, complete: true });

    // A map with none of them reads none.
    const bare = mapDrawingOf({ maps: [mapOf([])] });
    expect(bare.namedSelections).toEqual([]);
    expect(bare.flowRows).toBeNull();
    expect(bare.buildingAnalysis).toBeNull();
    expect(bare.terrainTiles).toBeNull();
  });
});
