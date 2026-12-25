/**
 * The map tiles people select on an Autark node's maps
 * (adapters/node/autkTileSelection): which maps have them, the select a pick
 * is told as, what a draw puts back from the selection tags on the node and
 * tells of it, and the tiles each map lights.
 *
 * The tiles are of zoom 3 unless a test says otherwise, where tile 1 is
 * `3/1/0` and tile 9 is `3/1/1`, a row further south. The run itself, on the
 * real autk-map, is autkTilePicksNode.test.tsx.
 */
import { NodeType, VisInteractionType } from "../../../constants";
import {
  agentTilesOn, emptiedSelect, selectsAfterDraw, tileMapsOf, tileReadsHeld, tileReadsKept, tilesBounds, tilesLit, tilesPutBack,
  tilesTold,
  type AgentTiles, type PutBack, type TileMap,
} from "../../../adapters/node/autkTileSelection";
import type { AutkSelect } from "../../../utils/autkSelects";
import { AGENT_CHANGE, type AgentSelectionEntry } from "../../../utils/references/agentSelections";
import { DRAWN_AGAIN, SELECTION_ID_CAP, type SelectionTag } from "../../../utils/references/selectionTags";
import { panesOf } from "../../_support/autkArrangeViews";

const source = NodeType.AUTK_GRAMMAR;

/** A map whose tiles of zoom 3 people select, of the id `m<index>`. */
const mapAt = (index: number, extra: Partial<TileMap> = {}): TileMap =>
  ({ index, id: `m${index}`, title: "Photo", zoom: 3, selects: true, hasClick: true, picked: [], ...extra });

/** A tag on the tiles of the node, or of its view *view*. */
const tag = (ids: string[], view?: string): SelectionTag =>
  ({ name: `tiles_${view ?? "all"}`, node: "map", column: "tile_id", ids, ...(view === undefined ? {} : { view }) });

/** The agent's selection that map *at* shows, of the tiles *numbers*. */
const agentOn = (at: number, numbers: number[]) => ({ index }: TileMap): AgentTiles | null =>
  (index === at ? { numbers, count: numbers.length, change: "asked" } : null);

/** What *tags* put back on *maps*, each map by its place. */
const putBack = (tags: SelectionTag[], maps: TileMap[], given: Partial<Parameters<typeof tilesPutBack>[2]> = {}) => {
  const { back, newestIsEmpty } = tilesPutBack(tags, maps, { ofOneView: false, agentTiles: () => null, before: new Map(), ...given });
  return { back: back.map(({ map, numbers, change }) => [map.index, numbers, change]), newestIsEmpty };
};

const nothing = { back: [], newestIsEmpty: false };

describe("the maps whose tiles can be selected", () => {
  const layer = (id: string, pickZoom: number, isClick: boolean, extra: object = {}) =>
    ({ layerInfo: { id, typeLayer: "tiles" }, layerRenderInfo: { isClick }, pickZoom, supportsPicking: true, ...extra });
  const drawn = (...layers: object[]) => ({ layerManager: { layers } });

  test("each says what its document asks and what a click on it does now, with the zoom it was drawn at", () => {
    const spec = { map: [
      { id: "photo", basemap: { source: { urlTemplate: "input_0" }, isPick: true, pickedComps: [5, "6"] } },
      { basemap: { source: "osmLight", title: "Streets", isPick: true, pickZoom: 19 } },
      { id: "roads", basemap: { source: "osmLight" }, layerRefs: [{ dataRef: "roads", isPick: true }] },
      { layerRefs: [{ dataRef: "roads" }] },
    ] };
    const roads = { layerInfo: { id: "roads", typeLayer: "roads" }, layerRenderInfo: { isClick: true } };
    const grammar = { maps: [
      // Its menu gave Click to a layer; its image's finest zoom is 16.
      drawn(layer("Basemap", 16, false)),
      drawn(layer("Streets", 19, true)),
      drawn(layer("Basemap", 19, false), roads),
      drawn(roads),
    ] };
    expect(tileMapsOf(grammar, spec, panesOf(spec))).toEqual([
      { index: 0, id: "photo", title: "Basemap", zoom: 16, selects: true, hasClick: false, picked: [5] },
      { index: 1, id: null, title: "Streets", zoom: 19, selects: true, hasClick: true, picked: [] },
      { index: 2, id: "roads", title: "Basemap", zoom: 19, selects: false, hasClick: false, picked: [] },
    ]);
  });

  test("people select no tiles on a map whose picks a plot takes, by the layer it names as its mapRef or by a link", () => {
    const map = (id: string, table: string) =>
      ({ id, basemap: { source: "osmLight", isPick: true, pickZoom: 19 }, layerRefs: [{ dataRef: table }] });
    const spec = {
      map: [map("joined", "input_1"), map("linked", "input_2"), map("free", "input_2")],
      plot: [
        { id: "areas", dataRef: "input_1", mapRef: "input_1", mark: "bar", axis: ["area"] },
        { id: "lengths", dataRef: "input_2", mark: "bar", axis: ["length"] },
      ],
      links: [{ source: "lengths", target: "linked" }],
    };
    const grammar = { maps: spec.map.map(() => drawn(layer("Basemap", 19, false))) };
    expect(tileMapsOf(grammar, spec, panesOf(spec)).map(({ id, selects }) => [id, selects]))
      .toEqual([["joined", false], ["linked", false], ["free", true]]);
  });

  test("a map with terrain has none: autk-map selects no tile there", () => {
    const spec = { map: { basemap: { source: "osmLight", isPick: true }, terrain: { exaggeration: 1 } } };
    expect(tileMapsOf({ maps: [drawn(layer("Basemap", 19, false, { supportsPicking: false }))] }, spec, panesOf(spec))).toEqual([]);
    expect(tileMapsOf(null, spec, panesOf(spec))).toEqual([]);
  });
});

describe("the select a map tells of its tiles", () => {
  test("it holds their ids, row by row from the north, whatever order autk-map lists them in", () => {
    const told = { type: VisInteractionType.POINT, data: [{ tile_id: "3/3/0" }, { tile_id: "3/1/1" }], tileZoom: 3, priority: 1, source };
    expect(tilesTold([9, 3], 3)).toEqual(told);
    expect(tilesTold([3, 9], 3)).toEqual(told);
    // The same numbers of another zoom are other tiles.
    expect(tilesTold([3, 9], 16).data).toEqual([{ tile_id: "16/3/0" }, { tile_id: "16/9/0" }]);
  });

  test("more than a tag takes are told as how many they are", () => {
    const many = Array.from({ length: SELECTION_ID_CAP + 1 }, (_, number) => number);
    expect(tilesTold(many, 16)).toEqual({ type: VisInteractionType.POINT, data: [], count: many.length, tileZoom: 16, priority: 1, source });
    expect(tilesTold(many.slice(1), 16).data).toHaveLength(SELECTION_ID_CAP);
  });

  test("emptied, it says it is of tiles, and of rows its table", () => {
    const empty = { type: VisInteractionType.UNDETERMINED, data: [], priority: 1, source };
    expect(emptiedSelect(tilesTold([3], 3))).toEqual({ ...empty, tileZoom: 3 });
    expect(emptiedSelect({ type: VisInteractionType.POINT, data: [4], layerRef: "roads" })).toEqual({ ...empty, layerRef: "roads" });
  });
});

describe("the tiles an agent's selection stands for", () => {
  const entry = (values: Array<string | number>, extra: Partial<AgentSelectionEntry> = {}): AgentSelectionEntry =>
    ({ field: "tile_id", values, changeId: "asked", ...extra });

  test("ids of any zoom are tiles of the map's, each of which is counted once", () => {
    // A tile of zoom 2 is four of zoom 3, and two of zoom 4 are in one.
    expect(agentTilesOn(mapAt(0), entry(["2/0/0"]))).toEqual({ numbers: [0, 1, 8, 9], count: 4, change: "asked" });
    expect(agentTilesOn(mapAt(0), entry(["4/2/0", "4/3/1", "3/3/0", "3/3/0", "3/8/0", "north", 7])))
      .toEqual({ numbers: [1, 3], count: 2, change: "asked" });
  });

  test("more of them than a map selects are none of its tiles, and are counted all the same", () => {
    expect(agentTilesOn(mapAt(0, { zoom: 19 }), entry(["8/65/95"]))).toEqual({ numbers: [], count: 4 ** 11, change: "asked" });
  });

  test("an entry on a layer, or on another field, is on rows, and a map nobody selects tiles on takes none", () => {
    expect(agentTilesOn(mapAt(0), entry(["3/1/0"], { layer: "tiles" }))).toBeNull();
    expect(agentTilesOn(mapAt(0), entry(["3/1/0"], { field: "name" }))).toBeNull();
    expect(agentTilesOn(mapAt(0, { selects: false }), entry(["3/1/0"]))).toBeNull();
    expect(agentTilesOn(undefined, entry(["3/1/0"]))).toBeNull();
  });
});

describe("the tiles a draw puts back from the tags on the node", () => {
  test("in a node of one view, every tag's tiles come back together, of any zoom, at the map's", () => {
    expect(putBack([tag(["3/1/0"]), tag(["2/1/0"], "old")], [mapAt(0)], { ofOneView: true }))
      .toEqual({ ...nothing, back: [[0, [1, 2, 3, 10, 11], null]] });
  });

  test("a tag on rows, one that holds only how many, and an empty one put nothing back, beside an agent's selection too", () => {
    const rows: SelectionTag = { name: "roads", node: "map", column: "name", ids: ["3/1/0"] };
    const { ids: _ids, ...counted } = { ...tag([]), count: 12000 };
    for (const ofOneView of [true, false]) {
      for (const agentTiles of [() => null, agentOn(0, [1, 2])]) {
        expect(putBack([rows, counted, tag([])], [mapAt(0)], { ofOneView, agentTiles }).back).toEqual([]);
      }
    }
  });

  test("a tag that names a view comes back on that view alone, with every other tag on it", () => {
    expect(putBack([tag(["3/1/0"], "m1"), tag(["3/2/0"], "m1"), tag(["3/3/0"], "gone")], [mapAt(0), mapAt(1)]))
      .toEqual({ ...nothing, back: [[1, [1, 2], null]] });
  });

  test("a tag on the whole node comes back where a tag of the view holds the same tiles, else on the first map that no tag names", () => {
    const maps = [mapAt(0), mapAt(1), mapAt(2, { id: null })];
    expect(putBack([tag(["3/1/0"], "m1"), tag(["3/1/0"])], maps).back).toEqual([[1, [1], null]]);
    // Never joined with another view's own: its map comes last, the newest.
    expect(putBack([tag(["3/2/0"]), tag(["3/1/0"], "m0")], maps)).toEqual({ ...nothing, back: [[0, [1], null], [1, [2], null]] });
    expect(putBack([tag(["3/2/0"]), tag(["3/1/0"], "m0"), tag([], "m1")], maps).back).toEqual([[0, [1], null], [2, [2], null]]);
  });

  test("a tag on the whole node comes back on the map that held its tiles before the draw", () => {
    const before = new Map<number, AutkSelect>([[1, tilesTold([2], 3)], [0, tilesTold([1], 3)]]);
    expect(putBack([tag(["3/2/0"])], [mapAt(0), mapAt(1)], { before }).back).toEqual([[1, [2], null]]);
    expect(putBack([tag(["3/4/0"])], [mapAt(0), mapAt(1)], { before }).back).toEqual([[0, [4], null]]);
  });

  test("a tag on the whole node that is empty, or comes back on no map, stays apart from the tiles of a view", () => {
    // Its newest selection was elsewhere: another view's tiles are not it.
    expect(putBack([tag([]), tag(["3/1/0"], "m0")], [mapAt(0), mapAt(1)])).toEqual({ back: [[0, [1], null]], newestIsEmpty: true });
    expect(putBack([tag(["3/2/0"]), tag(["3/1/0"], "m0")], [mapAt(0)])).toEqual({ back: [[0, [1], null]], newestIsEmpty: true });
  });

  test("nothing comes back where a click selects no tile", () => {
    const maps = [mapAt(0, { hasClick: false }), mapAt(1)];
    expect(putBack([tag(["3/1/0"])], [maps[0]], { ofOneView: true })).toEqual(nothing);
    expect(putBack([tag(["3/1/0"], "m0")], maps)).toEqual(nothing);
    // One on the whole node comes back on the map that takes it.
    expect(putBack([tag(["3/1/0"])], maps).back).toEqual([[1, [1], null]]);
  });

  test("the maps come back in the order their selections were made, those of none first", () => {
    const tags = [tag(["3/1/0"], "m0"), tag(["3/2/0"], "m1"), tag(["3/3/0"], "m2")];
    const before = new Map<number, AutkSelect>([[1, tilesTold([2], 3)], [0, tilesTold([1], 3)]]);
    expect(putBack(tags, [mapAt(0), mapAt(1), mapAt(2)], { before }).back.map(([index]) => index)).toEqual([2, 1, 0]);
    // With none made before, the document's first map is the newest.
    expect(putBack(tags, [mapAt(0), mapAt(1), mapAt(2)]).back.map(([index]) => index)).toEqual([2, 1, 0]);
  });

  test("tiles that are just those of the agent's selection the map shows are the agent's, not a person's", () => {
    const maps = [mapAt(0), mapAt(1)];
    expect(putBack([tag(["2/0/0"], "m0")], maps, { agentTiles: agentOn(0, [0, 1, 8, 9]) }).back).toEqual([[0, [0, 1, 8, 9], "asked"]]);
    expect(putBack([tag(["3/1/0"], "m0")], maps, { agentTiles: agentOn(0, [2]) }).back).toEqual([[0, [1], null]]);
    // On the whole node, the map that shows them, whether or not a click selects tiles there.
    expect(putBack([tag(["3/1/0"])], [maps[0], mapAt(1, { hasClick: false })], { agentTiles: agentOn(1, [1]) }).back).toEqual([[1, [1], "asked"]]);
  });

  test("one tile more than the agent's selection, or one fewer, makes them a person's, by the map's tags together", () => {
    const given = { ofOneView: true, agentTiles: agentOn(0, [1, 2]) };
    expect(putBack([tag(["3/1/0"])], [mapAt(0)], given).back).toEqual([[0, [1], null]]);
    expect(putBack([tag(["3/1/0", "3/2/0", "3/3/0"])], [mapAt(0)], given).back).toEqual([[0, [1, 2, 3], null]]);
    // Just the agent's, in two tags whose ids are of two zooms.
    expect(putBack([tag(["3/2/0"]), tag(["4/2/0"], "old")], [mapAt(0)], given).back).toEqual([[0, [1, 2], "asked"]]);
    // A person's do not come back where a click selects no tile.
    expect(putBack([tag(["3/3/0"])], [mapAt(0, { hasClick: false })], given)).toEqual(nothing);
  });

  test("a person's tiles of the whole node leave the map that shows an agent's, when another is free or holds them", () => {
    expect(putBack([tag(["3/2/0"])], [mapAt(0), mapAt(1)], { agentTiles: agentOn(0, [1]) }).back).toEqual([[1, [2], null]]);
    expect(putBack([tag(["3/2/0"])], [mapAt(0)], { agentTiles: agentOn(0, [1]) }).back).toEqual([[0, [2], null]]);
    expect(putBack([tag(["3/2/0"]), tag(["3/2/0"], "m1")], [mapAt(0), mapAt(1)], { agentTiles: agentOn(0, [1]) }).back).toEqual([[1, [2], null]]);
  });
});

describe("what a draw tells of the selections its node held", () => {
  const keys = ["autk_selection@m0", "autk_selection@m1", "autk_selection@chart"];
  const keyOf = ({ index }: TileMap) => keys[index];
  const roads: AutkSelect = { type: VisInteractionType.POINT, data: [4], priority: 1, source, layerRef: "roads" };
  const back = (index: number, numbers: number[], change: string | null = null) => ({ map: mapAt(index), numbers, change });
  const after = (last: Array<[string, AutkSelect]>, all: PutBack["back"], newestIsEmpty = false) =>
    selectsAfterDraw(new Map(last), { back: all, newestIsEmpty }, keys, keyOf);
  const drawn = { [DRAWN_AGAIN]: true };

  test("with nothing back, each select that held a selection is told empty, as a new one", () => {
    const { told, held, emptied } = after([[keys[0], { ...tilesTold([1], 3), priority: 0 }], [keys[1], emptiedSelect(roads)], [keys[2], roads]], []);
    expect(told).toEqual({
      [keys[0]]: { ...emptiedSelect(tilesTold([1], 3)), ...drawn },
      [keys[2]]: { ...emptiedSelect(roads), ...drawn },
    });
    expect(emptied).toEqual(Object.entries(told));
    expect(held.size).toBe(0);
    // A selection of too many tiles to name is one too.
    expect(after([[keys[0], { type: VisInteractionType.POINT, data: [], count: 12000, tileZoom: 3 }]], []).emptied).toHaveLength(1);
  });

  test("one report tells the tiles put back and the selects emptied, the tiles last and alone at priority 1", () => {
    const { told, held } = after([[keys[0], tilesTold([1, 2], 3)], [keys[2], roads]], [back(1, [2]), back(0, [1])]);
    expect(Object.entries(told)).toEqual([
      [keys[2], { ...emptiedSelect(roads), priority: 0, ...drawn }],
      [keys[1], { ...tilesTold([2], 3), priority: 0, ...drawn }],
      [keys[0], { ...tilesTold([1], 3), priority: 1, ...drawn }],
    ]);
    // What each view holds from then on is a person's select, as a pick made it.
    expect([...held]).toEqual([[keys[1], tilesTold([2], 3)], [keys[0], tilesTold([1], 3)]]);
  });

  test("an agent's selection put back is told as the agent's, and is not what the view goes back to", () => {
    const { told, held, emptied } = after([[keys[0], { ...tilesTold([1], 3), [AGENT_CHANGE]: "asked" } as AutkSelect]], [back(0, [1], "asked")]);
    expect(told).toEqual({ [keys[0]]: { ...tilesTold([1], 3), [AGENT_CHANGE]: "asked", ...drawn } });
    expect([held.size, emptied]).toEqual([0, []]);
  });

  test("an agent's selection that does not come back is told taken off, as no person's", () => {
    const asked = { ...tilesTold([1], 3), [AGENT_CHANGE]: "asked" } as AutkSelect;
    expect(after([[keys[0], asked]], []).told).toEqual({ [keys[0]]: { ...emptiedSelect(asked), [AGENT_CHANGE]: null, ...drawn } });
  });

  test("where the node's newest selection is an empty one, an empty select is told last", () => {
    expect(Object.entries(after([[keys[2], roads]], [back(0, [1])], true).told)).toEqual([
      [keys[0], { ...tilesTold([1], 3), priority: 0, ...drawn }],
      [keys[2], { ...emptiedSelect(roads), priority: 1, ...drawn }],
    ]);
    // With no select to empty, another view of the node tells it.
    const { told } = after([], [back(0, [1])], true);
    expect(Object.keys(told)).toEqual([keys[0], keys[1]]);
    expect(told[keys[0]].priority).toBe(0);
    expect(told[keys[1]]).toMatchObject({ type: VisInteractionType.UNDETERMINED, data: [], priority: 1 });
  });
});

describe("the tags a run leaves as they are", () => {
  const rows: SelectionTag = { name: "roads", node: "map", column: "name", ids: ["Lake Shore"] };
  const key = (view: string) => `autk_selection@${view}`;

  test("a run that drew nothing leaves those that hold tiles", () => {
    expect(tileReadsHeld([rows, tag(["3/1/0"]), tag([], "m0"), tag(["3/2/0"], "m1")]))
      .toEqual([{ view: undefined, column: "tile_id" }, { view: "m1", column: "tile_id" }]);
  });

  test("a draw leaves those it gave their tiles: of the view they name, or of the node's newest selection", () => {
    const tags = [rows, tag(["3/1/0"]), tag(["3/2/0"], "m0"), tag(["3/3/0"], "m1"), tag([], "m2")];
    const told = { [key("m0")]: { ...tilesTold([2], 3), priority: 0 }, [key("m1")]: { ...emptiedSelect(tilesTold([3], 3)), priority: 0 }, [key("m2")]: tilesTold([1], 3) };
    expect(tileReadsKept(tags, told)).toEqual([{ view: undefined, column: "tile_id" }, { view: "m0", column: "tile_id" }]);
    // The newest is an empty one, so the tag on the whole node goes.
    expect(tileReadsKept(tags, { ...told, [key("m2")]: emptiedSelect(tilesTold([1], 3)) })).toEqual([{ view: "m0", column: "tile_id" }]);
    // A node of one view, whose tags all read its one select.
    expect(tileReadsKept([tag(["3/1/0"]), tag(["3/1/0"], "m0")], { autk_selection: tilesTold([1], 3) })).toHaveLength(2);
    expect(tileReadsKept([tag(["3/1/0"])], { autk_selection: { type: VisInteractionType.POINT, data: [4], priority: 1, layerRef: "roads" } })).toEqual([]);
    expect(tileReadsKept([tag(["3/1/0"])], {})).toEqual([]);
  });
});

describe("the tiles a map lights", () => {
  const map = mapAt(0, { picked: [40] });
  const received = [{ details: { bar: { type: VisInteractionType.POINT, data: [{ tile_id: "3/2/0" }], priority: 1 } }, priority: 1 }];
  const ofAnotherTable = [{ details: { bar: { type: VisInteractionType.POINT, data: [{ species: "oak" }], priority: 1 } }, priority: 1 }];
  const agents: AgentTiles = { numbers: [3], count: 1, change: "asked" };
  const own = tilesTold([1], 3);

  test("those of the agent's selection it shows, else those it receives, else its own, else its document's", () => {
    expect(tilesLit(map, { agents, received, own })).toEqual([3]);
    expect(tilesLit(map, { agents: null, received, own })).toEqual([2]);
    // A chart of another table that is brushed names no tile, and leaves the map its own.
    expect(tilesLit(map, { agents: null, received: ofAnotherTable, own })).toEqual([1]);
    expect(tilesLit(map, { agents: null, received: [], own })).toEqual([1]);
    expect(tilesLit(map, { agents: null, received: [], own: undefined })).toEqual([40]);
    // An agent's selection of no tile of the map is shown as one: it lights none.
    expect(tilesLit(map, { agents: { ...agents, numbers: [] }, received, own })).toEqual([]);
  });

  test("what a Map Editor node's pick left lit gives way to tiles the pick names, and to nothing else it names", () => {
    const before = [{ details: { bar: { type: VisInteractionType.POINT, data: [{ tile_id: "3/5/0" }], priority: 1 } }, priority: 1 }];
    expect(tilesLit(map, { agents: null, received: ofAnotherTable, before, own })).toEqual([5]);
    expect(tilesLit(map, { agents: null, received: [], before, own: undefined })).toEqual([5]);
    expect(tilesLit(map, { agents: null, received, before, own })).toEqual([2]);
    expect(tilesLit(map, { agents, received, before, own })).toEqual([3]);
    // Not on a map whose menu has given the click to another layer.
    expect(tilesLit({ ...map, hasClick: false }, { agents: null, received, before, own })).toEqual([]);
  });

  test("a person who let go of every tile lights none, and the document's come back as an agent's go", () => {
    expect(tilesLit(map, { agents: null, received: [], own: emptiedSelect(own) })).toEqual([]);
    expect(tilesLit(map, { agents: null, received: [], own: { ...emptiedSelect(own), [AGENT_CHANGE]: null } as AutkSelect })).toEqual([40]);
    expect(tilesLit(map, { agents: null, received: [], own: { ...own, [AGENT_CHANGE]: null } as AutkSelect })).toEqual([1]);
    // Rows picked on a layer of the map are its own selection, and no tiles.
    expect(tilesLit(map, { agents: null, received: [], own: { type: VisInteractionType.POINT, data: [4], layerRef: "roads" } })).toEqual([]);
  });

  test("a pick of too many tiles to name is left as autk-map lit it", () => {
    const many: AutkSelect = { type: VisInteractionType.POINT, data: [], count: 12000, tileZoom: 3 };
    expect(tilesLit(map, { agents: null, received: [], own: many })).toBeNull();
    expect(tilesLit(map, { agents: null, received, own: many })).toEqual([2]);
  });

  test("a map on which a click selects no tile lights none but an agent's", () => {
    const off = mapAt(0, { hasClick: false, picked: [40] });
    expect(tilesLit(off, { agents: null, received, own })).toEqual([]);
    expect(tilesLit(off, { agents: null, received: [], own: undefined })).toEqual([]);
    expect(tilesLit(off, { agents, received, own })).toEqual([3]);
  });
});

test("tiles lie between the west of the first column and the east of the last, the north of the first row and the south of the last", () => {
  expect(tilesBounds([0], 0)).toEqual([-180, expect.closeTo(-85.0511, 3), 180, expect.closeTo(85.0511, 3)]);
  // Columns 3 and 4 of row 2 and column 3 of row 3, of zoom 3: rows 2 and 3 are the 66.5 degrees north of the equator.
  expect(tilesBounds([19, 20, 27], 3)).toEqual([-45, expect.closeTo(0, 9), 45, expect.closeTo(66.5133, 3)]);
});
