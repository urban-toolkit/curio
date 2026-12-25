/**
 * What a map hears from the views linked to it
 * (utils/editFeatures/mapEditSelection `heardNow`): the newest selection takes
 * the place of the one before it, but a Map Editor node's own pick only on the
 * tables it is on. adapters/node/autkTilePicksNode.test.tsx has a map light by it.
 */
import { NodeType, VisInteractionType } from "../../constants";
import { NOTHING_HEARD, editSelection, heardNow, type HeardSelections } from "../../utils/editFeatures/mapEditSelection";

type Told = { nodeId: string; details: Record<string, any> };

/** A chart's brush, of the rows *ids*. */
const brush = (...ids: number[]): Told[] => [{
  nodeId: "chart", details: { bar: { type: VisInteractionType.POINT, data: ids.map((id) => ({ id })), priority: 1 } },
}];
/** A Map Editor node's pick of *ids* on *table*; none, its end. */
const pick = (table: string, ...ids: number[]): Told[] => [{ nodeId: "edits", details: editSelection(ids, "id", table, NodeType.EDIT_FEATURES) }];
/** A pick on another Autark map, which is no Map Editor node's. */
const mapPick = (table: string, ...ids: number[]): Told[] => [{ nodeId: "map", details: editSelection(ids, "id", table) }];

/** What is heard once each of *told* came, in order. */
const after = (...told: Told[][]): HeardSelections<Told> => told.reduce<HeardSelections<Told>>(heardNow, NOTHING_HEARD);

test("the newest selection takes the place of the one before it, whichever view sent it", () => {
  const [first, second] = [brush(1), mapPick("roads", 2)];
  expect(after(first, second)).toEqual({ newest: second, before: [], picked: new Set() });
  expect(after(second, first)).toEqual({ newest: first, before: [], picked: new Set() });
});

test("a Map Editor node's pick leaves what came before it, but on the table it is on", () => {
  const [brushed, picked] = [brush(1), pick("walks", 4)];
  const heard = after(brushed, picked);
  expect(heard).toEqual({ newest: picked, before: brushed, picked: new Set(["walks"]) });
  // The very selections the chart told: a pick of map tiles knows what came before it by them.
  expect(heard.before).toBe(brushed);
});

test("so do its next picks, on another table too, and their end, until another view tells something", () => {
  const brushed = brush(1);
  const heard = after(brushed, pick("walks", 4), pick("walks", 5), pick("findings", 9), pick("findings"));
  expect(heard.before).toBe(brushed);
  expect(heard.newest).toEqual(pick("findings"));
  expect(heard.picked).toEqual(new Set(["walks", "findings"]));
  const cleared = brush();
  expect(heardNow(heard, cleared)).toEqual({ newest: cleared, before: [], picked: new Set() });
});

test("guard: a pick with nothing before it leaves nothing, and neither does its end", () => {
  expect(after(pick("walks", 4)).before).toEqual([]);
  expect(after(pick("walks", 4), pick("walks")).before).toEqual([]);
});
