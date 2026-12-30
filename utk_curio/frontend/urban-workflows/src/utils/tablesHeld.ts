/**
 * What each stored output holds, as the page last read it: what tells the
 * numbers of the tables below a Data Pool or a view once a connection above
 * them goes (utils/references/followedNames), with nothing read again. A pool
 * and a Simple View keep it as they read their inputs (utils/inputTabs), and a
 * map as it reads its own (utils/grammarInput).
 */
import { MAY_HOLD_SEVERAL, carriesItsRows, sandboxArtifactId } from "./flowOutputRef";
import { everyTab } from "./poolNumbers";
import { IN_A_LIST, type Held, type Tables } from "./references/followedNames";

const TABLES = new Set<unknown>(["dataframe", "geodataframe", "raster"]);

type Thing = { dataType?: unknown; layerName?: unknown } | null | undefined;

/** What *one*, of what an output holds, is called by there. */
const heldAs = (one: Thing): Held =>
  (!TABLES.has(one?.dataType) ? true : typeof one?.layerName === "string" && one.layerName ? one.layerName : null);

/** By the output's artifact, which Curio writes once. */
const held = new Map<string, Tables>();

/** Keep that *artifact* holds *things*, each at its place there; *listed*, in a list. */
export function keepTables(artifact: string, things: ReadonlyArray<{ at: number; one: Thing }>, listed = false): void {
  const names: Held[] = new Array(Math.max(...things.map(({ at }) => at)) + 1).fill(false);
  for (const { at, one } of things) names[at] = listed && one?.dataType === "dataframe" ? IN_A_LIST : heldAs(one);
  held.set(artifact, names);
}

/** What *input*, what a circle holds, holds: of an output that says it is one thing, that one; null when nobody read it. */
export function tablesHeldBy(input: any): Tables {
  const artifact = sandboxArtifactId(input);
  const read = artifact === null ? undefined : held.get(artifact);
  if (read) return read;
  if (carriesItsRows(input) && input.dataType === "outputs" && Array.isArray(input.data)) return everyTab(input.data, input.noRows).map(heldAs);
  return MAY_HOLD_SEVERAL.has(input?.dataType) ? null : [heldAs(input)];
}
