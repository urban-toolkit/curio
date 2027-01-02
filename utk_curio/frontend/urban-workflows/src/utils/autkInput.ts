/**
 * The Autark node's input, turned into the tables its document reads.
 *
 * Read through the same path as the Vega-Lite node's (utils/grammarInput): the
 * same gate, fetch, schema and geometry column, and the same refusals. Two
 * things are Autark's own. A document reads tables by name, so each input is
 * the table `input_0`, `input_1`, ... in circle order, the names Vega-Lite's
 * datasets have too (#662), while the layers an input carries keep their own
 * names, but one that is another circle's number (`byTheirCircles`). A layer
 * chip on an input of one frame names its `input_<k>` table
 * (utils/references/codeReferences). And a table needs geometry to be drawn at
 * all, so a DataFrame becomes a FeatureCollection from its geometry column, or
 * is refused the way Vega refuses a geoshape over data with no geometry. The
 * table of trips a map's `flowData` reads needs none: only its columns are
 * read (`tripsForMaps`). Nor does the table of a `shade` pass's sun
 * (`sunsAlone`).
 *
 * A raster is a table too, under the same names, but it is not a geojson
 * source: it is listed in `rasters` with where it is, and the node loads it
 * (adapters/node/autkRasters).
 *
 * A table an upstream Autark node handed on from another workspace than the
 * default one keeps it (`workspace`), and the node loads it there. A document
 * reads a table in the workspace of the map, plot or pass that names it, so
 * tables are told apart by their key (`autkTableKey`): the name in the default
 * workspace, `<workspace>/<name>` in another.
 *
 * No autk import here: this stays testable under jest.
 */
import type { FeatureCollection } from "geojson";
import { autkMapTiles, inputTableName, listOf as asList, nameOnCircle, seesFromPlaces, sunTable, writesRaster, type InputLayer } from "../contracts/autkGrammar";
import {
  AUTK_DEFAULT_WORKSPACE,
  autkTableKey,
  autkWorkspaceOf,
  loadableFeatures,
  loadedSources,
  requestedLayerTables,
  sectionInputTables,
  sectionOwnTables,
  sourcesAfterPasses,
  tablesReadBy,
  withDistinctIds,
} from "../adapters/node/autkDataCompile";
import {
  deriveBuildingHeight,
  readableBuildingFeatures,
  withDefaultHeight,
  withoutEmptyHeights,
} from "./buildingHeight";
import { systemOfLayer } from "./geoCrs";
import { resolveGeometryField } from "./geometryField";
import { readGrammarInput, withNoRows, type GrammarFrame, type GrammarInput, type RasterPayload } from "./grammarInput";
import { circlesIn } from "./inputSlots";
import type { NodeEmptyReason } from "./nodeEmptyState";
import { lazyRows, toRows, type Row } from "./rowSource";
import type { PointValue } from "./selectionMatch";

export const AUTK_INPUT_LABEL = "the Autark node";

export type AutkSource = {
  type: "geojson";
  geojsonObject: FeatureCollection;
  outputTableName: string;
  coordinateFormat: string;
  layerType?: string;
  /** The workspace it is loaded into, when it is not the default one. */
  workspace?: string;
};

/** A raster the input provides, by the table name the document reads it by. */
export type AutkRasterInput = {
  outputTableName: string;
  payload: RasterPayload;
  /** The workspace it is loaded into, when it is not the default one. */
  workspace?: string;
};

/** The key a source, a raster or a table of a document is told apart by (`autkTableKey`). */
export function tableKeyOf(table: { outputTableName?: unknown; workspace?: unknown }): string {
  return autkTableKey(autkWorkspaceOf(table), typeof table?.outputTableName === "string" ? table.outputTableName : "");
}

export type PreparedAutkInput = {
  /** One geojson source per table the input provides, plus `input_<k>` for an
   * input holding one named layer, when the document names it. */
  sources: AutkSource[];
  /** The rasters the input provides, named as the geojson sources are. */
  rasters: AutkRasterInput[];
  /** The tables the input provides, by key. */
  tables: string[];
  /** Tables the input names but cannot provide, because they cannot be drawn, by key. */
  unusable: string[];
  /**
   * In a compute step, whose tables keep their own names (`alias: false`), what
   * each input's name stands for that is no table's: the name of the one named
   * layer the input brings, by the key of `input_<k>` in that layer's
   * workspace (`withInputNames`).
   */
  names?: Map<string, string>;
  /**
   * In a compute step, what a drop of an input that brings several layers
   * drops (`withInputNames`): the names of those the step holds, by the key of
   * `input_<k>` in their workspace. None where that is the name of one of
   * several tables with no names, a tuple's. A layer whose name an earlier
   * input's has is that input's.
   */
  brings?: Map<string, string[]>;
  /**
   * The rows of each table a map's `flowData` reads its trips from that has no
   * geometry, as a DataFrame of trips has none, by key. Left out when there is
   * none.
   */
  trips?: Map<string, Row[]>;
  /** Features that can be drawn. `undefined` when nothing arrived. */
  rowsIn?: number;
  /** Why some or all of the input cannot be drawn, in one sentence. */
  inputProblem?: string;
  /** The state the node's body shows when none of it can be drawn. */
  emptyReason?: NodeEmptyReason;
  detail?: string;
};

/**
 * Every table the document reads in the browser, by key (`autkTableKey`): map
 * layers, the raster a map's `terrain` raises its ground to, the table of
 * trips its `flowData` draws, the one its `lens` starts at and the one whose
 * row its camera stands at (`standAt`), plots (and the map a plot links to),
 * and compute
 * passes: a GPGPU, windows or clusters pass's table and a GPGPU pass's
 * `fromFeature` uniforms, a render or impact pass's viewpoints and the tables
 * of its layers, those that take their place in an impact pass's second city
 * (`afterRef`) among them, a shade pass's receivers, its layers and its sun,
 * each in the workspace of the map, plot or pass that names it (`sunTable`,
 * for a sun); and the tables a source that runs in the browser
 * after the passes reads (`sourcesAfterPasses`, `tablesReadBy`) that the data
 * section does not make (`sectionOwnTables`), in the source's workspace: the
 * tables of the node's input it reads, and those a pass writes. `trips: false`
 * leaves out the tables only a `flowData` reads, `suns: false` those only a
 * shade pass's `sun` reads, and `lenses: false` those only a `lens` starts at.
 */
export function documentTableRefs(
  spec: any, { trips = true, suns = true, lenses = true }: { trips?: boolean; suns?: boolean; lenses?: boolean } = {},
): string[] {
  const names = new Set<string>();
  const add = (entry: unknown, name: unknown) => {
    if (typeof name === "string" && name) names.add(autkTableKey(autkWorkspaceOf(entry), name));
  };
  for (const map of asList(spec?.map)) {
    for (const ref of asList((map as any)?.layerRefs)) add(map, (ref as any)?.dataRef);
    add(map, (map as any)?.terrain?.dataRef);
    if (trips) add(map, (map as any)?.flowData?.dataRef);
    if (lenses) add(map, (map as any)?.lens?.dataRef);
    add(map, (map as any)?.camera?.standAt?.dataRef);
  }
  for (const plot of asList(spec?.plot)) {
    add(plot, (plot as any)?.dataRef);
    add(plot, (plot as any)?.mapRef);
  }
  for (const block of asList(spec?.compute)) {
    add(block, (block as any)?.dataRef);
    add(block, (block as any)?.viewpoints?.dataRef);
    add(block, (block as any)?.receivers?.dataRef);
    for (const layer of asList((block as any)?.layers)) {
      add(block, (layer as any)?.dataRef);
      add(block, (layer as any)?.afterRef);
    }
    const sun = suns ? sunKeyOf(block) : null;
    if (sun !== null) names.add(sun);
    for (const group of [(block as any)?.uniforms, (block as any)?.uniformMatrices]) {
      if (group == null || typeof group !== "object") continue;
      for (const value of Object.values(group)) add(block, (value as any)?.fromFeature?.layer);
    }
  }
  const own = sectionOwnTables(Array.isArray(spec?.data) ? spec.data : []);
  for (const source of sourcesAfterPasses(spec)) {
    for (const table of tablesReadBy(source)) {
      if (!own.has(autkTableKey(autkWorkspaceOf(source), table))) add(source, table);
    }
  }
  return Array.from(names);
}

/** The key of the table a shade pass reads its sun from, in the sun's workspace, or null for any other pass, and for one that names none. */
function sunKeyOf(pass: any): string | null {
  const sun = sunTable(pass);
  return passKind(pass) === "shade" && typeof sun.dataRef === "string" && sun.dataRef
    ? autkTableKey(autkWorkspaceOf(sun), sun.dataRef)
    : null;
}

/**
 * The tables, by key, *spec* reads as the sun of a shade pass and in no other
 * way but to drop them: rows alone, in the order of time, of which nothing
 * reads a shape. So one needs none, and autk-db is handed it without
 * (`tablesToLoad`): it cuts and orders a table by its shapes.
 */
export function sunsAlone(spec: any): Set<string> {
  return readAlone(spec, asList<any>(spec?.compute).map(sunKeyOf), { suns: false });
}

/**
 * The tables, by key, *spec* reads as the place a map's `lens` starts at and in
 * no other way but to drop them. autk-grammar takes that place from a table's
 * rows as they were given, so nothing hangs on what autk-db keeps of them.
 */
export function lensPlacesAlone(spec: any): Set<string> {
  const places = asList<any>(spec?.map).map((map) =>
    (typeof map?.lens?.dataRef === "string" && map.lens.dataRef ? autkTableKey(autkWorkspaceOf(map), map.lens.dataRef) : null));
  return readAlone(spec, places, { lenses: false });
}

/** Those of *keys* that nothing of *spec* reads but a drop, and what `documentTableRefs` leaves out by *without*. */
function readAlone(spec: any, keys: Array<string | null>, without: { suns?: boolean; lenses?: boolean }): Set<string> {
  const reads = Array.isArray(spec?.data) ? { ...spec, data: spec.data.filter((source: any) => source?.type !== "drop") } : spec;
  const otherwise = new Set([...documentTableRefs(reads, without), ...sectionInputRefs(reads)]);
  return new Set(keys.filter((key): key is string => key !== null && !otherwise.has(key)));
}

/** *fc* with no shape in any of its rows, which keep their order. */
const withoutShapes = (fc: any): FeatureCollection =>
  ({ ...fc, features: asList<any>(fc?.features).map((feature) => ({ ...feature, geometry: null })) });

/** The layer type autk-db gives an OSM load's surface, and how its name ends. */
const OSM_SURFACE = "surface";
const OSM_SURFACE_SUFFIX = `_${OSM_SURFACE}`;
/** The layers an OSM load makes, each typed as it is named. */
const OSM_LAYERS: ReadonlySet<string> = new Set([OSM_SURFACE, "parks", "water", "roads", "buildings"]);

/**
 * The tables a node that draws hands autk-db, in the order it loads them, out
 * of *tables*, those at hand (its input's, then its own data section's,
 * *own*). autk-db makes the first table it loads the workspace's extent, and
 * the first polygon table its crop layer, and clips every later table to both
 * (#886). So of the input's tables only those the document names go: one it
 * does not draw would cut the ones it does. Every table of its own data
 * section goes. And a table the document names that is a layer of an OSM load
 * brings that load's surface, when it is at hand, loaded first, so the map is
 * cropped to the load's query area and no layer of the load cuts another.
 *
 * An OSM load named `X` makes the tables `X_surface`, `X_parks`, `X_water`,
 * `X_roads` and `X_buildings`, and `X_<set>_<type>` for its tag sets
 * (autk-db's names, which `requestedLayerTables` writes too), and autk-db
 * types its surface `surface`. So a table of type `surface` named `X_surface`
 * is the surface of load `X`, and a table is a layer of the load whose name,
 * with `_` after it, is the longest one that starts its own. The layers of a
 * Discovery Catalog OpenStreetMap download carry no load name: its group's
 * loader keys them `surface`, `parks`, `water`, `roads` and `buildings`, each
 * typed as it is named. So a table `surface` of type `surface` is the surface
 * of such a load, and its layers are the tables named and typed as they are.
 * A load's layers and its surface are in one workspace, so a layer brings
 * the surface of its own workspace only.
 *
 * A table a map reads as its source gave it (`rowsAsGiven`) goes last: its
 * points, loaded first, would cut the map's other tables to their own box. So
 * does one that is where a lens starts and nothing else (`lensPlacesAlone`),
 * whose region would cut them to itself.
 *
 * Each goes with feature ids autk-db takes (`withDistinctIds`), and the sun of
 * a shade pass with no shapes (`sunsAlone`).
 */
export function tablesToLoad<T extends { outputTableName?: unknown; layerType?: unknown; workspace?: unknown; geojsonObject?: unknown }>(
  tables: readonly T[],
  spec: any,
  own: readonly T[] = [],
): T[] {
  const named = new Set(documentTableRefs(spec));
  const nameOf = (table: T): string => (typeof table?.outputTableName === "string" ? table.outputTableName : "");
  // The load a surface is of: `X` for `X_surface`, "" for a surface named
  // `surface` alone, and null for any other table.
  const surfaceLoad = (table: T): string | null => {
    const name = nameOf(table);
    if (table?.layerType !== OSM_SURFACE) return null;
    if (name === OSM_SURFACE) return "";
    return name.endsWith(OSM_SURFACE_SUFFIX) && name.length > OSM_SURFACE_SUFFIX.length
      ? name.slice(0, -OSM_SURFACE_SUFFIX.length)
      : null;
  };
  const loads = tables.flatMap((table) => {
    const load = surfaceLoad(table);
    return load === null ? [] : [{ load, workspace: autkWorkspaceOf(table) }];
  });
  // The load a table is a layer of, in its own workspace, or null.
  const layerLoad = (table: T): string | null => {
    const name = nameOf(table);
    const workspace = autkWorkspaceOf(table);
    let load: string | null = null;
    for (const { load: prefix, workspace: at } of loads) {
      if (at !== workspace) continue;
      const isLayer = prefix === ""
        ? OSM_LAYERS.has(name) && table?.layerType === name
        : name.startsWith(`${prefix}_`);
      if (isLayer && (load === null || prefix.length > load.length)) load = prefix;
    }
    return load;
  };
  // The surfaces of the loads the document names a layer of, by key.
  const surfaces = new Set<string>();
  const lensPlaces = lensPlacesAlone(spec);
  for (const table of tables) {
    if (!named.has(tableKeyOf(table)) || lensPlaces.has(tableKeyOf(table))) continue;
    const load = layerLoad(table);
    if (load !== null) {
      surfaces.add(autkTableKey(autkWorkspaceOf(table), load === "" ? OSM_SURFACE : load + OSM_SURFACE_SUFFIX));
    }
  }
  const brought = (table: T) => surfaceLoad(table) !== null && surfaces.has(tableKeyOf(table));
  const loaded = tables.filter((table) => own.includes(table) || named.has(tableKeyOf(table)) || brought(table));
  const asGiven = rowsAsGiven(spec);
  const last = (table: T) => !brought(table) && (asGiven.has(tableKeyOf(table)) || lensPlaces.has(tableKeyOf(table)));
  const suns = sunsAlone(spec);
  return [
    ...loaded.filter(brought),
    ...loaded.filter((table) => !brought(table) && !last(table)),
    ...loaded.filter(last),
  ].map((table) => withDistinctIds(suns.has(tableKeyOf(table)) && table.geojsonObject != null
    ? { ...table, geojsonObject: withoutShapes(table.geojsonObject) }
    : table));
}

/**
 * The tables, by key (`autkTableKey`), whose rows a map reads as their source
 * gave them, never as autk-db cut them: those a layer draws as windows
 * (`layerType: "windows"`), and the one its camera stands at a row of
 * (`standAt`).
 */
export function rowsAsGiven(spec: any): Set<string> {
  const keys = new Set<string>();
  const add = (map: any, name: unknown) => {
    if (typeof name === "string" && name) keys.add(autkTableKey(autkWorkspaceOf(map), name));
  };
  for (const map of asList<any>(spec?.map)) {
    for (const ref of asList<any>(map?.layerRefs)) if (ref?.layerType === "windows") add(map, ref.dataRef);
    add(map, map?.camera?.standAt?.dataRef);
  }
  return keys;
}

/** A table a compute pass of the document writes. */
export type WrittenTable = {
  /** Its name: the pass's `outputTableName`, else its `dataRef`. */
  name: string;
  /**
   * The table the pass computes over: a GPGPU, windows or clusters pass's
   * `dataRef`, a render or impact pass's viewpoints, a shade pass's receivers,
   * and for an impact or shade pass that counts buildings, whose rows are
   * those, the first table of theirs it names. The table it writes is empty
   * when this one is, and with `also`, when those are too.
   */
  from: string;
  /** The other tables of buildings of a pass that counts them. */
  also?: string[];
  /**
   * Whether it holds the rows of `from`, one feature each: every pass's table
   * but a windows pass's and a render or impact pass's over building windows,
   * which hold one point per window, one of a pass that gives a row for each
   * building (`countsBuildings`, a shade pass's `surfaces`), and a shade pass's
   * raster or, with `by`, its row for each receiver and value.
   */
  holdsRows: boolean;
  /** Whether an impact pass writes it, with the columns of its comparison. */
  compared?: boolean;
  /** Whether a shade pass writes it, with the columns it measures. */
  shaded?: boolean;
  /**
   * The type the pass draws and hands it on as (`layerType`), read only with an
   * `outputTableName`, or the `points` of windows, the `raster` of a shade
   * pass's cells, or the type a pass that counts buildings draws them as.
   */
  layerType?: string;
  /** The pass's workspace, where it reads `from` and writes the table, when it is not the default one. */
  workspace?: string;
};

/**
 * A compute pass's kind: `render`; `impact`, two cities rendered and compared;
 * `shade`, where buildings cast shade; `windows` and `clusters`, which
 * autk-grammar runs on the CPU; `gpgpu` for the default; or null for none of
 * them, which autk-grammar refuses by its name.
 */
export function passKind(pass: any): "gpgpu" | "render" | "impact" | "shade" | "windows" | "clusters" | null {
  if (pass == null || typeof pass !== "object") return null;
  if (["render", "impact", "shade", "windows", "clusters"].includes(pass.type)) return pass.type;
  return pass.type == null || pass.type === "gpgpu" ? "gpgpu" : null;
}

/**
 * The table a compute pass computes over: a GPGPU, windows or clusters pass's
 * `dataRef`, a render or impact pass's viewpoints, a shade pass's receivers.
 */
export function passSource(pass: any): unknown {
  const kind = passKind(pass);
  if (kind === "shade") return pass.receivers?.dataRef;
  return kind === "render" || kind === "impact" ? pass.viewpoints?.dataRef : pass?.dataRef;
}

/**
 * Whether a pass writes windows, one point a window: a windows pass, and a
 * render pass, or an impact pass that counts classes, that looks out from
 * building windows.
 */
function overWindows(pass: any): boolean {
  const kind = passKind(pass);
  if (kind === "windows") return true;
  const looksOut = pass?.viewpoints?.strategy?.type === "building-windows";
  return looksOut && (kind === "render" || (kind === "impact" && !countsBuildings(pass)));
}

/**
 * Whether *pass* gives a row for each building of its layers, and not for each
 * place: an impact pass that counts objects, and a shade pass that counts who
 * casts the shade.
 */
function countsBuildings(pass: any): boolean {
  const kind = passKind(pass);
  return (kind === "impact" && pass.aggregation?.type === "objects") || (kind === "shade" && pass.aggregation !== undefined);
}

/** The layers of a pass that name the column of their buildings' ids, whose buildings are its rows (`countsBuildings`). */
const layersOfBuildings = (pass: any): any[] =>
  asList<any>(pass?.layers).filter((layer) => layer?.objectIdProperty !== undefined);

/** Whether *pass* is a shade pass on the walls and roofs of its receivers, buildings, which gives a row for each. */
const measuresFaces = (pass: any): boolean => passKind(pass) === "shade" && pass.receivers?.strategy?.type === "surfaces";

/** The tables of *layer* of a pass, the first city's and the second's, each once. */
const tablesOfLayer = (layer: any): string[] =>
  [...new Set([layer?.dataRef, layer?.afterRef])].filter((name): name is string => typeof name === "string" && name !== "");

/**
 * The tables the document's compute passes write, in pass order, so a table a
 * pass writes from another's comes after it: each under the pass's
 * `outputTableName`, else in place of the table it computes over, as
 * autk-grammar's compute adapter keeps them (`store`), in the pass's
 * workspace; a windows pass writes only under its own name. A map or a plot
 * draws a table a pass wrote from that result, which holds every feature of
 * the table the pass computed over, in the order autk-db stores them, but for
 * windows, whose table holds one point per window, for a pass that gives a row
 * for each building, and for a shade pass's raster and its rows by a column of
 * the sun's. A table a pass names is drawn as its `layerType`, else as `points`
 * for windows, `raster` for a shade pass's cells or `buildings` for its walls
 * and roofs, else as the first layer of buildings a pass counts, else as the
 * table it is computed from.
 */
export function writtenTables(spec: any): WrittenTable[] {
  const written: WrittenTable[] = [];
  for (const pass of asList<any>(spec?.compute)) {
    const kind = passKind(pass);
    if (kind === null) continue;
    const { outputTableName, layerType } = pass;
    const named = typeof outputTableName === "string" && outputTableName !== "";
    // autk-grammar writes none of these in place of a table: an impact or shade pass without a name is refused.
    if ((kind === "windows" || kind === "impact" || kind === "shade") && !named) continue;
    const buildings = countsBuildings(pass) ? layersOfBuildings(pass) : null;
    const [from, ...also] = buildings ? [...new Set(buildings.flatMap(tablesOfLayer))] : [passSource(pass)];
    if (typeof from !== "string" || !from) continue;
    const windows = overWindows(pass);
    const faces = measuresFaces(pass);
    const workspace = autkWorkspaceOf(pass);
    const drawnAs = [layerType, windows ? "points" : undefined, writesRaster(pass) ? "raster" : faces ? "buildings" : buildings?.[0]?.type]
      .find((type) => typeof type === "string" && type);
    written.push({
      name: named ? outputTableName : from,
      from,
      ...(also.length > 0 ? { also: also as string[] } : {}),
      holdsRows: !windows && !buildings && !faces && !writesRaster(pass) && !(kind === "shade" && pass.by !== undefined),
      ...(kind === "impact" ? { compared: true } : {}),
      ...(kind === "shade" ? { shaded: true } : {}),
      ...(named && drawnAs ? { layerType: drawnAs } : {}),
      ...(workspace ? { workspace } : {}),
    });
  }
  return written;
}

/**
 * The tables the document's passes make, by key (`autkTableKey`): those
 * written under a name other than the table they are computed from.
 */
export function madeTables(spec: any): string[] {
  return writtenTables(spec)
    .filter((table) => table.name !== table.from)
    .map((table) => autkTableKey(table.workspace, table.name));
}

/**
 * The document's compute passes as they run over the tables at hand, each
 * table by key (`autkTableKey`), in the workspace of the pass that names it:
 * of *known*, every table the node has, those in *atHand*, which have rows.
 * autk-db holds no table without rows, so a pass whose own table (a GPGPU
 * pass's `dataRef`, a render pass's viewpoints) has none does not run, and
 * neither does a pass over the table one that does not run would write. A
 * render layer whose table has no rows draws nothing in the frames: its pass
 * runs without it, and does not run with no layer left. A table not in
 * *known* is left as the document writes it, for the run to name. Each pass
 * left out is told in *leftOut*, in words, for the node to say.
 *
 * In an impact pass a table without rows stands in no city, which autk-grammar
 * writes as `null` in place of its name (`citiesAtHand`). A shade pass runs
 * without a layer of no rows, as a render pass does: nothing there casts
 * shade. A pass that measures what is seen from places (`seesFromPlaces`) is
 * never left out: one with nowhere to look from, nothing to see or no sun fails
 * here in words, and so does one over a table in *unusable*, which arrived and
 * cannot be drawn: it is not empty, and *problem* says what is wrong with it.
 */
export function passesAtHand(
  passes: readonly any[],
  known: ReadonlySet<string>,
  atHand: ReadonlySet<string>,
  { leftOut = [], unusable = new Set(), problem = "" }: { leftOut?: string[]; unusable?: ReadonlySet<string>; problem?: string } = {},
): any[] {
  const present = new Set(atHand);
  const kept: any[] = [];
  for (const pass of passes) {
    const kind = passKind(pass);
    if (kind === null) {
      kept.push(pass);
      continue;
    }
    const workspace = autkWorkspaceOf(pass);
    const keyOf = (name: unknown) => (typeof name === "string" && name ? autkTableKey(workspace, name) : null);
    const emptied = (name: unknown) => {
      const key = keyOf(name);
      return key !== null && known.has(key) && !present.has(key);
    };
    const source = passSource(pass);
    const writes = keyOf(typeof pass.outputTableName === "string" && pass.outputTableName ? pass.outputTableName : source);
    const strict = seesFromPlaces(pass);
    const leave = (why: string) => {
      if (strict) throw new Error(`${writes}: ${why}`);
      leftOut.push(`${writes}: this pass did not run, since ${why}`);
    };
    if (strict) {
      const unread = documentTableRefs({ compute: [pass] }).find((key) => unusable.has(key));
      if (unread !== undefined) throw new Error(`${writes}: ${unread} cannot be read. ${problem}`.trim());
    }
    if (emptied(source)) {
      leave(`${keyOf(source)} has no rows.`);
      continue;
    }
    const sun = sunKeyOf(pass);
    if (sun !== null && known.has(sun) && !present.has(sun)) {
      leave(`${sun} has no rows.`);
      continue;
    }
    let runs = pass;
    if (Array.isArray(pass.layers) && (kind === "render" || kind === "impact" || kind === "shade")) {
      const layers = kind === "impact" ? citiesAtHand(pass.layers, emptied) : pass.layers.filter((layer: any) => !emptied(layer?.dataRef));
      if (layers.length === 0 && pass.layers.length > 0) {
        leave(kind === "shade" ? "none of its layers has a building to cast shade." : "none of its layers has a row to draw.");
        continue;
      }
      if (layers.length < pass.layers.length || layers.some((layer: any, at: number) => layer !== pass.layers[at])) {
        runs = { ...pass, layers };
      }
    }
    kept.push(runs);
    if (writes !== null) present.add(writes);
  }
  return kept;
}

/**
 * What a compute step says of *pass* when it does not run it, *holds* telling
 * whether the step holds a table, by key, or null when the pass runs: one with
 * no table to compute over, or over a table the step does not hold, since
 * chained compute nodes can compute over different tables, and a GPGPU pass
 * with nothing to compute. A pass of a type autk-grammar does not know, and one
 * that measures what is seen from places (`seesFromPlaces`), always reach
 * autk-grammar, which refuses what it cannot run.
 */
export function passLeftOut(pass: any, holds: (key: string) => boolean): string | null {
  if (pass != null && typeof pass === "object" && (passKind(pass) === null || seesFromPlaces(pass))) return null;
  const source = passSource(pass);
  const named = typeof source === "string" && source !== "";
  const why = !named ? "it names no table to compute over."
    : passKind(pass) === "gpgpu" && !pass.wgslFunction ? "it has no wgslFunction."
      : !holds(autkTableKey(autkWorkspaceOf(pass), source)) ? `this node holds no table ${autkTableKey(autkWorkspaceOf(pass), source)}.`
        : null;
  if (why === null) return null;
  return `${passName(pass)}: this pass did not run, since ${why}`;
}

/** What a node calls *pass* where it says something of it: the key of the table it writes, else of the one it computes over. */
function passName(pass: any): string {
  const name = [pass?.outputTableName, passSource(pass)].find((table) => typeof table === "string" && table !== "");
  return autkTableKey(autkWorkspaceOf(pass), name ?? "compute");
}

/**
 * What a node that draws says of *passes* when its run loads no table at all,
 * as under a map of a basemap alone: autk-grammar's run has no database then,
 * and runs none of them without a word. Each is told in *leftOut*, as a
 * compute step tells one whose table it does not hold (`passLeftOut`), and one
 * that is never left out fails here in words.
 */
export function noPassRuns(passes: readonly any[], leftOut: string[]): void {
  for (const pass of passes) {
    const told = passLeftOut(pass, () => false);
    if (told === null) {
      const [table = "it names"] = documentTableRefs({ compute: [pass] });
      throw new Error(`${passName(pass)}: this pass cannot run, since this node holds no table ${table}.`);
    }
    leftOut.push(told);
  }
}

/**
 * The layers of an impact pass as they stand in its two cities, *emptied*
 * telling whether a table the node has holds no rows: such a table's side is
 * `null`, and a layer that then stands in neither city is left out. Any other
 * layer is as the document writes it, for autk-grammar to refuse where it is
 * wrong. With no layer left that changes, the two cities are the same, which
 * the first says by taking its own table's place.
 */
function citiesAtHand(layers: readonly any[], emptied: (name: unknown) => boolean): any[] {
  const changes = (layer: any) => layer?.afterRef !== undefined;
  const standing = layers.flatMap((layer) => {
    if (!emptied(layer?.dataRef) && !emptied(layer?.afterRef)) return [layer];
    const [before, after] = [layer.dataRef, layer.afterRef].map((table) => (emptied(table) ? null : table));
    if (before === null && (after === null || after === undefined)) return [];
    return [{ ...layer, dataRef: before, afterRef: after }];
  });
  if (standing.length > 0 && layers.some(changes) && !standing.some(changes)) {
    standing[0] = { ...standing[0], afterRef: standing[0].dataRef };
  }
  return standing;
}

/**
 * A table of trips a node hands autk-db for a map's `flowData`: its rows, whose
 * fields autk-db keeps as columns.
 */
export type AutkTripsSource = {
  type: "json";
  jsonObject: Row[];
  outputTableName: string;
  /** The workspace it is loaded into, its map's, when it is not the default one. */
  workspace?: string;
};

/** The table a map's `flowData` reads its trips from, by key, or null when it names none. */
function tripsTableOf(map: any): string | null {
  const table = map?.flowData?.dataRef;
  return typeof table === "string" && table ? autkTableKey(autkWorkspaceOf(map), table) : null;
}

/** A trip's coordinate as a number, or null for a value that is none, whose trip a map leaves out. */
function tripCoordinate(value: unknown): number | null {
  if (value == null || (typeof value === "string" && value.trim() === "")) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

/** Whether a row holds *column*, empty or not. */
function anyRowHolds(rows: Iterable<Row>, column: string): boolean {
  for (const row of rows) {
    if (row != null && Object.prototype.hasOwnProperty.call(row, column)) return true;
  }
  return false;
}

/**
 * The document with each map's `flowData` reading its trips from a table made
 * for it, and those tables, for the node to hand autk-db beside its others.
 *
 * autk-grammar reads the columns a `flowData` names from its table, and a
 * table a node hands autk-db as GeoJSON keeps them all in one, `properties`.
 * So the rows of the table (*rowsOf*, by its key) go again as a `json` source,
 * with the columns the `flowData` names alone, in the map's workspace, under a
 * name none of *taken*, the keys of the document's tables, has. A `flowData`
 * over a table with no rows is left out, as a layer of one is, and one that
 * names a column no row has fails the run. One whose rows are not at hand is
 * left as it is written: a table a source after compute loads has its own
 * columns, and the run names a table that is not there. So is one that does
 * not name two columns for each end, which the grammar refuses.
 */
export function tripsForMaps(
  spec: any,
  rowsOf: (table: string) => readonly Row[] | undefined,
  taken: Iterable<string>,
): { spec: any; sources: AutkTripsSource[] } {
  const sources: AutkTripsSource[] = [];
  // Two names that differ in capitals alone are one table's to autk-db.
  const used = new Set(Array.from(taken, (key) => key.toLowerCase()));
  let changed = false;
  const maps = asList<any>(spec?.map).map((map) => {
    const { dataRef, origin, destination } = map?.flowData ?? {};
    const table = tripsTableOf(map);
    const ends = [origin, destination];
    if (table === null || !ends.every((end) => Array.isArray(end) && end.length === 2)) return map;
    const rows = rowsOf(table);
    if (rows === undefined) return map;
    changed = true;
    if (rows.length === 0) {
      const { flowData: _flowData, ...rest } = map;
      return rest;
    }
    const columns = ends.flat() as string[];
    const missing = columns.find((column) => !anyRowHolds(rows, column));
    if (missing !== undefined) throw new Error(`flowData names ${missing}, which no row of ${dataRef} has.`);
    const workspace = autkWorkspaceOf(map);
    const isUsed = (name: string) => used.has(autkTableKey(workspace, name).toLowerCase());
    let outputTableName = `${dataRef}_trips`;
    for (let n = 1; isUsed(outputTableName); n += 1) outputTableName = `${dataRef}_trips_${n}`;
    used.add(autkTableKey(workspace, outputTableName).toLowerCase());
    sources.push({
      type: "json",
      jsonObject: rows.map((row) => Object.fromEntries(columns.map((column) => [column, tripCoordinate(row?.[column])]))),
      outputTableName,
      ...(workspace ? { workspace } : {}),
    });
    return { ...map, flowData: { ...map.flowData, dataRef: outputTableName } };
  });
  return { spec: changed ? { ...spec, map: Array.isArray(spec.map) ? maps : maps[0] } : spec, sources };
}

/** The tables the document's own data section creates, by key. */
export function ownTableNames(spec: any): string[] {
  const sources: any[] = Array.isArray(spec?.data) ? spec.data : [];
  return requestedLayerTables(sources);
}

/**
 * Whether the document reads its input at all: a compute-only document works
 * on what arrives, and any other reads it when it names a table that neither
 * its own data section nor one of its compute passes creates. A document that
 * makes everything it draws does not, so it never says "connect something".
 */
export function autkNeedsInput(spec: any): boolean {
  if (spec == null || typeof spec !== "object") return false;
  const hasRender = spec.map != null || spec.plot != null;
  const hasCompute = asList(spec.compute).length > 0;
  const hasData = Array.isArray(spec.data) && spec.data.length > 0;
  if (hasCompute && !hasRender && !hasData) return true;
  const own = new Set([...ownTableNames(spec), ...madeTables(spec)]);
  return documentTableRefs(spec).some((name) => !own.has(name));
}

/**
 * The tables of the input the document's data section reads, by key: each a
 * source of the section reads that none of its own sources loads
 * (`sectionInputTables`). The node finds them among its input's tables by the
 * names it reads its input by, as it finds a map's.
 */
export function sectionInputRefs(spec: any): string[] {
  return sectionInputTables(Array.isArray(spec?.data) ? spec.data : [])
    .map((table) => autkTableKey(table.workspace, table.name));
}

/**
 * Whether the document needs the node's input: when it names a table it does
 * not make (`autkNeedsInput`), when its data section reads tables of the
 * input (`sectionInputRefs`), or when a map draws an input as map tiles
 * (contracts/autkGrammar `autkMapTiles`). Until one arrives, the node says what
 * feeds it, as any node that reads its input does.
 */
export function autkReadsInput(spec: any): boolean {
  return autkNeedsInput(spec) || sectionInputRefs(spec).length > 0 || autkMapTiles(spec).length > 0;
}

/** The table a frame becomes: its own name, else `input_<k>`, after its place
 * among the node's inputs (or in the one bundle it arrived in). */
export function autkTableName(frame: GrammarFrame): string {
  if (frame.name) return frame.name;
  return inputTableName(frame.fromBundle ? frame.index : 0);
}

/**
 * Each of *frames* with the table a node reads it by (`autkTableName`), the
 * unnamed frames of one input told apart by count. A name an earlier frame of
 * its workspace has stays that one's: `earlier` is then the input that brought
 * it, and the frame is no table of that name.
 */
export function namedFrames(frames: readonly GrammarFrame[]): Array<{ frame: GrammarFrame; name: string; earlier?: number }> {
  const broughtBy = new Map<string, number>();
  return frames.map((frame) => {
    // Two tables of one name are two tables when they are in two workspaces.
    const keyOf = (table: string) => autkTableKey(frame.workspace, table);
    const first = autkTableName(frame);
    const earlier = broughtBy.get(keyOf(first));
    if (earlier !== undefined && frame.name) return { frame, name: first, earlier };
    let name = first;
    for (let n = 1; broughtBy.has(keyOf(name)); n += 1) name = `${first}_${n}`;
    broughtBy.set(keyOf(name), frame.circle);
    return { frame, name };
  });
}

/**
 * Whether *frame* is all that its input brings among *frames*: the only one,
 * or the only one but for the layers a Map Editor drew there. A named one then
 * answers to its input's name too, `input_<k>`.
 */
export function isAllItsInputBrings(frame: GrammarFrame, frames: readonly GrammarFrame[]): boolean {
  const brought = frames.filter(({ circle }) => circle === frame.circle);
  const came = brought.length === 1 ? brought : brought.filter(({ mapEditor }) => !mapEditor?.made);
  return came.length === 1 && came[0] === frame;
}

/**
 * *read*, what the *circles* circles of a node bring, with each number left to
 * its circle: `input_0` is what circle 0 brings. A node above hands a table on
 * as `input_0` when it changed it in place, or drew beside it in a Map Editor,
 * by the circle it had there. On another circle here that is no name of it: it
 * goes by its own circle's number, as a table with no name does, or, among
 * several of its circle, by both (contracts/autkGrammar `nameOnCircle`). What
 * comes on a node's only circle, a Data Pool's tabs among it, keeps its names.
 */
export function byTheirCircles(read: GrammarInput, circles: number): GrammarInput {
  if (circles < 2) return read;
  let some = false;
  const frames = read.frames.map((frame): GrammarFrame => {
    const name = frame.name && nameOnCircle(frame.name, frame.circle, circles);
    if (!name || name === frame.name) return frame;
    some = true;
    const alone = isAllItsInputBrings(frame, read.frames);
    return { ...frame, name: alone ? null : name, came: alone ? [name, frame.name!] : [frame.name!] };
  });
  return some ? { ...read, frames } : read;
}

/** Those of the names *frame* came with (`byTheirCircles`) that no other of *frames* is called by, in its workspace. */
function namesKept(frame: GrammarFrame, frames: readonly GrammarFrame[]): string[] {
  const others = frame.came ? frames.filter((other) => other !== frame && other.workspace === frame.workspace) : [];
  return (frame.came ?? []).filter((name) => !others.some((other) => autkTableName(other) === name
    || (inputTableName(other.circle) === name && isAllItsInputBrings(other, frames))));
}

/**
 * The names a document can read *frame* by among *frames*: its table's, *name*;
 * its input's when it is a named layer that is all the input brings, unless
 * that is another table's own; the one a Map Editor's map showed it by; and
 * those it came with that no other table has (`byTheirCircles`).
 */
export function namesOf(frame: GrammarFrame, frames: readonly GrammarFrame[], name: string = autkTableName(frame)): string[] {
  const input = inputTableName(frame.circle);
  const also = frame.name && isAllItsInputBrings(frame, frames)
    && !frames.some((other) => other !== frame && other.workspace === frame.workspace && other.name === input) ? [input] : [];
  return [name, ...also, ...(frame.mapEditor?.name ? [frame.mapEditor.name] : []), ...namesKept(frame, frames)];
}

/**
 * The named layers that input *circle* brings among *frames*, those of a node of
 * *circles* wired circles, in *workspace*, the default one when none is given,
 * each with whether it has a row: what a map that asks the input for a layer is
 * given (contracts/autkGrammar `withLayersFound`). All that comes on a node's
 * only circle is its input's, each of a Data Pool's tabs among it. One that the
 * node calls by its own circle's number (`byTheirCircles`) is asked for by the
 * name it came with.
 */
export function layersOfInput(frames: readonly GrammarFrame[], circle: number, workspace: string | undefined, circles: number): InputLayer[] {
  const hasRows = ({ dataType, payload }: GrammarFrame): boolean => (dataType === "geodataframe"
    ? asList((payload as any)?.features).length > 0
    : dataType === "raster" || toRows({ data: payload }).length > 0);
  const brought = circles < 2 && circle === 0 ? frames : frames.filter((frame) => frame.circle === circle);
  return brought.filter((frame) => autkWorkspaceOf(frame) === workspace && (frame.name || frame.came))
    .map((frame) => ({
      rows: hasRows(frame),
      ...(frame.came ? { name: frame.came[frame.came.length - 1], table: autkTableName(frame) } : { name: frame.name! }),
    }));
}

/**
 * What a compute step says of each shade pass of *spec* that measures the table
 * an input came with, where the input brings layers a Map Editor drew beside it
 * and the document names none of them: which one it took, and their tags.
 */
export function drawnLayersUnread(spec: any, frames: readonly GrammarFrame[]): string[] {
  const reads = (frame: GrammarFrame, keys: readonly string[]) => namesOf(frame, frames).some((name) => keys.includes(autkTableKey(frame.workspace, name)));
  const measured = asList<any>(spec?.compute).filter((pass) => passKind(pass) === "shade").map((pass) => autkTableKey(autkWorkspaceOf(pass), pass.receivers?.dataRef));
  return frames.filter((frame) => isAllItsInputBrings(frame, frames) && reads(frame, measured)).flatMap(({ circle, name }) => {
    const drawn = frames.filter((frame) => frame.circle === circle && frame.mapEditor?.made);
    if (drawn.length === 0 || drawn.some((frame) => reads(frame, documentTableRefs(spec)))) return [];
    const input = inputTableName(circle);
    return [`On ${input} it took ${name ?? "the table that came in"}, and not ${drawn.map((frame) => frame.name).join(" or ")}, drawn in a Map Editor. `
      + `To take that, put its tag in place of [!! ${input} !!]: ${drawn.map((frame) => `[!! ${input}:${frame.name} !!]`).join(" or ")}.`];
  });
}

type FrameResult =
  | { fc: FeatureCollection }
  | { reason: NodeEmptyReason; detail: string };

const hasGeometry = (feature: any) => feature?.geometry != null;

/**
 * The frame as a FeatureCollection, every row kept in its place: a map pick and
 * a Data Pool's flags address features by position, so a row without geometry
 * stays where it is and simply draws nothing.
 */
function featuresOf(frame: GrammarFrame, name: string): FrameResult {
  let fc: FeatureCollection;
  if (frame.dataType === "geodataframe") {
    fc = frame.payload;
  } else {
    // A DataFrame: its geometry column, found the way the Vega-Lite node finds it.
    const rows = toRows({ data: frame.payload });
    const { field, candidates } = resolveGeometryField(rows, null);
    if (!field) {
      return candidates.length === 0
        ? {
            reason: "geometry-unresolved",
            detail: `${name} has no geometry column, so there is nothing to draw. Return a GeoDataFrame.`,
          }
        : {
            reason: "geometry-ambiguous",
            detail: `${name} has several geometry columns (${candidates.join(", ")}). `
              + "Return a GeoDataFrame with its active geometry set.",
          };
    }
    fc = {
      type: "FeatureCollection",
      features: rows.map((row) => {
        const cell = row[field] as any;
        const { [field]: _geometry, ...properties } = row;
        return { type: "Feature", geometry: cell?.type === "Feature" ? cell.geometry : cell ?? null, properties };
      }),
    } as FeatureCollection;
  }
  const features: any[] = Array.isArray((fc as any)?.features) ? (fc as any).features : [];
  if (features.length > 0 && !features.some(hasGeometry)) {
    return {
      reason: "geometry-unresolved",
      detail: `No row of ${name} has a geometry, so there is nothing to draw.`,
    };
  }
  return { fc };
}

/** *fc* with each feature's properties as *rewrite* makes them; the same object when it changes none. */
function withEachFeature(fc: FeatureCollection, rewrite: (properties: any) => any): FeatureCollection {
  const features: any[] = Array.isArray((fc as any)?.features) ? (fc as any).features : [];
  let changed = false;
  const next = features.map((feature) => {
    const properties = feature?.properties;
    const rewritten = rewrite(properties);
    if (rewritten === properties) return feature;
    changed = true;
    return { ...feature, properties: rewritten };
  });
  return changed ? ({ ...fc, features: next } as FeatureCollection) : fc;
}

/**
 * A buildings table whose heights autk-map and a compute can read, one feature
 * per row as it came: a feature autk-map would misread, or one with a height
 * and no `height` key, gets its `height` written, and every other one is the
 * same object. A feature with no height keeps none. A node reads its input's
 * buildings and those its own data section loads through it.
 */
export function withReadableHeights(fc: FeatureCollection): FeatureCollection {
  return readableBuildingFeatures(fc);
}

/**
 * A buildings table as a map draws it and a compute pass reads it: readable
 * (`withReadableHeights`), and each feature with no height
 * `DEFAULT_BUILDING_HEIGHT` m tall above its base (utils/buildingHeight
 * `withDefaultHeight`).
 */
export function withDefaultHeights(fc: FeatureCollection): FeatureCollection {
  return withEachFeature(fc, withDefaultHeight);
}

/**
 * A buildings table a layer with `buildingsZeroHeight` draws: no feature holds
 * a key of its height that holds no number (utils/buildingHeight
 * `withoutEmptyHeights`), so autk-map raises each with no height at its own
 * random 3 to 7 floors.
 */
export function withoutEmptyBuildingHeights(fc: FeatureCollection): FeatureCollection {
  return withEachFeature(fc, withoutEmptyHeights);
}

/**
 * *result*, a table a compute pass wrote from *held*, with each feature that
 * has no height in *held* holding the height it holds there: the pass read
 * `DEFAULT_BUILDING_HEIGHT` m for it (`withDefaultHeights`), which the table
 * handed on does not keep. A pass keeps the features of the table it computes
 * over in their order, one each; a result of another length is the same object.
 */
export function withHeightsAsHeld(result: FeatureCollection, held: FeatureCollection): FeatureCollection {
  const features: any[] = Array.isArray((result as any)?.features) ? (result as any).features : [];
  const before: any[] = Array.isArray((held as any)?.features) ? (held as any).features : [];
  if (features.length !== before.length) return result;
  let changed = false;
  const next = features.map((feature, at) => {
    const own = before[at]?.properties ?? {};
    const properties = feature?.properties;
    if (deriveBuildingHeight(own) === null || properties == null || typeof properties !== "object") return feature;
    const restored: Record<string, any> = { ...properties };
    if ("height" in own) restored.height = own.height;
    else delete restored.height;
    changed = true;
    return { ...feature, properties: restored };
  });
  return changed ? ({ ...result, features: next } as FeatureCollection) : result;
}

/**
 * The tables, by key (`autkTableKey`), a layer with `buildingsZeroHeight`
 * draws: autk-map raises a part of them with no height at random, so a node
 * hands them on with none.
 */
export function zeroHeightTables(spec: any): Set<string> {
  const keys = new Set<string>();
  for (const map of asList<any>(spec?.map)) {
    for (const ref of asList<any>(map?.layerRefs)) {
      if (ref?.buildingsZeroHeight === true && typeof ref?.dataRef === "string" && ref.dataRef) {
        keys.add(autkTableKey(autkWorkspaceOf(map), ref.dataRef));
      }
    }
  }
  return keys;
}

/** Where a document uses a table's building heights, each table by key (`autkTableKey`). */
export type HeightUses = {
  /** The tables a map layer draws or a compute pass reads, which read a building with no height at the default. */
  numbered: Set<string>;
  /** The tables a layer with `buildingsZeroHeight` draws (`zeroHeightTables`). */
  zero: Set<string>;
  /**
   * The tables a map layer (its `layerType`) or a render, impact or shade
   * pass's layer (its `type`) draws as buildings, and those whose walls and
   * roofs a shade pass measures, whatever their own type.
   */
  asBuildings: Set<string>;
};

/**
 * Where *spec* uses the heights of its tables: each table a map layer draws,
 * or a compute pass reads (its table, a render or impact pass's viewpoints and
 * layers in both cities, a shade pass's receivers and layers, a GPGPU pass's
 * `fromFeature` tables), takes a
 * building with no height at the default, but one a layer with
 * `buildingsZeroHeight` draws; a table only a plot reads takes none.
 */
export function heightUses(spec: any): HeightUses {
  const zero = zeroHeightTables(spec);
  const numbered = new Set<string>();
  const asBuildings = new Set<string>();
  const add = (entry: unknown, name: unknown) => {
    if (typeof name !== "string" || !name) return;
    const key = autkTableKey(autkWorkspaceOf(entry), name);
    if (!zero.has(key)) numbered.add(key);
  };
  const drawnAsBuildings = (entry: unknown, type: unknown, name: unknown) => {
    if (type === "buildings" && typeof name === "string" && name) asBuildings.add(autkTableKey(autkWorkspaceOf(entry), name));
  };
  for (const map of asList<any>(spec?.map)) {
    for (const ref of asList<any>(map?.layerRefs)) {
      add(map, ref?.dataRef);
      drawnAsBuildings(map, ref?.layerType, ref?.dataRef);
    }
  }
  for (const pass of asList<any>(spec?.compute)) {
    add(pass, pass?.dataRef);
    add(pass, pass?.viewpoints?.dataRef);
    add(pass, pass?.receivers?.dataRef);
    if (measuresFaces(pass)) drawnAsBuildings(pass, "buildings", pass.receivers.dataRef);
    for (const layer of asList<any>(pass?.layers)) {
      for (const table of [layer?.dataRef, layer?.afterRef]) {
        add(pass, table);
        drawnAsBuildings(pass, layer?.type, table);
      }
    }
    for (const group of [pass?.uniforms, pass?.uniformMatrices]) {
      if (group == null || typeof group !== "object") continue;
      for (const value of Object.values(group)) add(pass, (value as any)?.fromFeature?.layer);
    }
  }
  return { numbered, zero, asBuildings };
}

/**
 * A source as a node hands it to its grammar, by where the document uses its
 * heights (`heightUses`): a buildings table a map layer draws or a pass reads
 * holds each feature with no height `DEFAULT_BUILDING_HEIGHT` m tall above its
 * base (`withDefaultHeights`), one a layer with `buildingsZeroHeight` draws
 * holds no key of a height that holds no number (`withoutEmptyBuildingHeights`),
 * and any other source is the same object. A table is a buildings table when it
 * is typed so or a layer draws it so.
 *
 * One that a layer draws so and that names no type of its own is loaded as
 * buildings when a row of it is a building of several parts, each a geometry
 * that `properties.parts` names by its place. Loaded as plain areas, it would
 * give a row for each geometry with every part listed on each, which autk-map
 * refuses.
 */
export function heightsAtUse<T extends { type?: unknown; geojsonObject?: unknown; outputTableName?: unknown; layerType?: unknown; workspace?: unknown }>(
  source: T,
  uses: HeightUses,
): T {
  if (source?.type !== "geojson" || source.geojsonObject == null) return source;
  const key = tableKeyOf(source);
  if (source.layerType !== "buildings" && !uses.asBuildings.has(key)) return source;
  const fc = source.geojsonObject as FeatureCollection;
  const geojsonObject = uses.zero.has(key)
    ? withoutEmptyBuildingHeights(fc)
    : uses.numbered.has(key) ? withDefaultHeights(fc) : fc;
  const inParts = source.layerType === undefined && (fc.features ?? []).some((feature) => {
    const parts = feature?.properties?.parts;
    return Array.isArray(parts) && parts.length > 0;
  });
  if (geojsonObject === fc && !inParts) return source;
  return { ...source, geojsonObject, ...(inParts ? { layerType: "buildings" } : {}) };
}

/**
 * Which input row each position of a loaded table stands for. `load` is the
 * table as Curio hands it to autk-db (what a plot reads and selects in); `map`
 * is the table as autk-db stores it, for a layer whose drawn rows cannot be
 * read back (`drawnRows`). `null` means positions and input rows agree.
 */
export type LoadOrder = { load: number[] | null; map: number[] | null };

/**
 * The property each feature handed to autk-db for a map carries: its input
 * row. A map draws a layer as autk-db exports it (`getLayer`), which can leave
 * rows out and keep the others in an order of its own, so the rows a map draws
 * are read back from what it exported (`drawnRows`).
 */
export const INPUT_ROW = "__curio_row";

/** *text*, what Autark says of a table a map draws, without the input row among the columns it lists. */
export const withoutInputRow = (text: string): string =>
  text.replace(new RegExp(`(?:, | and )${INPUT_ROW}\\b|\\b${INPUT_ROW}(?:, | and )`, "g"), "");

/**
 * The source as autk-db will load it, and the order that lets a pick or a
 * highlight still name the input's rows. The rows go through
 * `loadableFeatures`: a row with no geometry gets an empty one, and a first row
 * with none trades places with the first that has one. autk-db then stores the
 * rows whose geometry is empty before the others, each in the order handed. A
 * source for a map (*tagRows*) has each feature carry its input row
 * (`INPUT_ROW`), by which the rows the map draws are read back.
 */
export function loadableSource(
  source: AutkSource,
  { tagRows = false }: { tagRows?: boolean } = {},
): { source: AutkSource; order: LoadOrder } {
  const features: any[] = (source.geojsonObject as any)?.features ?? [];
  const loadable = loadableFeatures(features);
  const load = loadable.order;
  const rows = load ?? features.map((_, i) => i);
  const empty = rows.filter((i) => !hasGeometry(features[i]));
  const map = empty.length > 0 ? [...empty, ...rows.filter((i) => hasGeometry(features[i]))] : load;
  const handed = tagRows
    ? loadable.features.map((feature: any, at: number) => ({ ...feature, properties: { ...(feature?.properties ?? {}), [INPUT_ROW]: rows[at] } }))
    : loadable.features;
  return {
    source: handed === features
      ? source
      : { ...source, geojsonObject: { ...source.geojsonObject, features: handed } as FeatureCollection },
    order: { load, map },
  };
}

/**
 * The features of a layer autk-db exported (`getLayer`) as autk-grammar hands
 * them to a map: those with a geometry, in the export's order.
 */
export function drawnFeatures(exported: { features?: any[] } | null | undefined): any[] {
  const features: any[] = Array.isArray(exported?.features) ? exported!.features! : [];
  return features.filter((feature) => feature?.geometry != null);
}

/** What autk-map draws a feature it was handed as: one component, which names the feature by its index. */
export type DrawnComponent = { featureIndex?: number };

/**
 * The input row each position of a map layer stands for, from the features it
 * was handed (*features*, `drawnFeatures`). autk-map draws each one as one
 * component, in their order, and none for a feature with nothing to draw; a
 * component names its feature (*components*, autk-map's `featureIndex`), and
 * the feature carries its input row (`INPUT_ROW`). Without *components*, each
 * feature is a position. The roofs autk-grammar draws over a layer of windows
 * are components of no feature, after the windows, and stand for no row. Null
 * when a feature drawn carries no row, as one a document loads itself does not.
 */
export function drawnRows(
  features: readonly any[] | null | undefined,
  components?: readonly DrawnComponent[] | null,
): number[] | null {
  if (!features || features.length === 0) return null;
  const count = Array.isArray(components) ? components.length : features.length;
  const rows: number[] = [];
  for (let position = 0; position < count; position++) {
    const index = components?.[position]?.featureIndex;
    if (Number.isInteger(index) && index! >= features.length) break;
    const row = features[Number.isInteger(index) ? index! : position]?.properties?.[INPUT_ROW];
    if (!Number.isInteger(row)) return null;
    rows.push(row);
  }
  return rows;
}

/** The input row a table position stands for. */
export function inputRow(position: number, order: number[] | null | undefined): number {
  return order ? order[position] ?? position : position;
}

/** The table positions of these input rows; a row that is not drawn has none, and one that a layer draws several marks of has each of theirs. */
export function tablePositions(rows: number[], order: number[] | null | undefined): number[] {
  if (!order) return rows;
  const at = new Map<number, number[]>();
  order.forEach((row, position) => {
    const positions = at.get(row);
    if (positions) positions.push(position);
    else at.set(row, [position]);
  });
  return rows.flatMap((row) => at.get(row) ?? []);
}

/**
 * The key columns a map layer or a plot names its rows by (`selectFields`): a
 * pick or a brush on it sends their values. Null when it names none.
 */
export function selectFieldsOf(view: any): string[] | null {
  const fields = view?.selectFields;
  return Array.isArray(fields) && fields.length > 0 && fields.every((f) => typeof f === "string" && f !== "")
    ? fields
    : null;
}

/**
 * Why a pick or a brush could not send the key columns a document names
 * (`selectFields`), or null when it can. They are read from the features of
 * the node's input, the rows the charts linked to it hold. A table the
 * document loads itself is not among them: the map draws it with the features
 * that have no geometry left out, so its picks name none of these rows. And a
 * column that no feature of its table has names nothing.
 */
export function selectFieldsProblem(spec: any, sources: readonly AutkSource[]): string | null {
  const own = new Set([
    ...ownTableNames(spec),
    ...asList<any>(spec?.data).filter((source) => typeof source?.outputTableName === "string").map(tableKeyOf),
  ]);
  // Each layer and plot, with the workspace its table is read from: its map's, or the plot's own.
  const views = [
    ...asList<any>(spec?.map).flatMap((map) => asList<any>(map?.layerRefs).map((view) => ({ view, workspace: autkWorkspaceOf(map) }))),
    ...asList<any>(spec?.plot).map((view) => ({ view, workspace: autkWorkspaceOf(view) })),
  ];
  for (const { view, workspace } of views) {
    const fields = selectFieldsOf(view);
    if (!fields || typeof view?.dataRef !== "string") continue;
    const table = autkTableKey(workspace, view.dataRef);
    const source = sources.find((s) => tableKeyOf(s) === table);
    if (!source) {
      if (!own.has(table)) continue;
      return `selectFields needs ${table} to come from this node's input, but this document loads it. `
        + `Load ${table} in an upstream node and connect that node here.`;
    }
    const features: any[] = (source.geojsonObject as any)?.features ?? [];
    // An empty table is reported as one when the node draws.
    if (features.length === 0) continue;
    const missing = fields.find((field) => !features.some(
      (feature) => feature?.properties != null && Object.prototype.hasOwnProperty.call(feature.properties, field),
    ));
    if (missing) return `selectFields names ${missing}, which no feature of ${table} has.`;
  }
  return null;
}

/**
 * The values input *rows* hold for *fields*, one point per row, as a Vega-Lite
 * point select over fields sends them (#847): `{unit_id: 103}`. Each is sent
 * once, in row order, and a row that holds no value for one of them is left
 * out. Whatever reads them marks every row holding those values, in its own
 * rows (utils/selectionMatch).
 */
export function keyValues(rows: number[], features: readonly any[], fields: string[]): PointValue[] {
  const own = (properties: any, field: string) =>
    properties != null && Object.prototype.hasOwnProperty.call(properties, field) ? properties[field] : undefined;
  // The values sent so far, field by field.
  const sent = new Map<unknown, any>();
  const points: PointValue[] = [];
  for (const row of rows) {
    const values = fields.map((field) => own(features[row]?.properties, field));
    if (values.some((value) => value === undefined)) continue;
    let level = sent;
    let isNew = false;
    for (const value of values) {
      if (!level.has(value)) {
        level.set(value, new Map());
        isNew = true;
      }
      level = level.get(value);
    }
    if (isNew) points.push(Object.fromEntries(fields.map((field, i) => [field, values[i]])));
  }
  return points;
}

/** What a frame becomes under a name: a geojson source and its rows, a
 * raster, or the reason it cannot be drawn. */
type FrameTable =
  | { source: AutkSource; rows: number }
  | { raster: AutkRasterInput }
  | { refusal: { reason: NodeEmptyReason; detail: string } };

/** *placed*: whether the document needs the table to be where it is, so one Autark cannot place is refused. */
function frameTable(frame: GrammarFrame, name: string, readable: boolean, placed: boolean): FrameTable {
  // A table handed on from another workspace than the default one is loaded there.
  const workspace = frame.workspace ? { workspace: frame.workspace } : {};
  if (frame.dataType === "raster") return { raster: { outputTableName: name, payload: frame.payload, ...workspace } };
  const result = featuresOf(frame, name);
  if ("reason" in result) return { refusal: result };
  const { format, problem } = systemOfLayer(result.fc, name);
  if (placed && problem !== null) return { refusal: { reason: "input-type-rejected", detail: problem } };
  // A layer an Autark data node stored empty comes back with no feature
  // list: it has no rows, and the render leaves it out like any empty table.
  const features = (result.fc as any).features;
  const geojsonObject = readable && frame.layerType === "buildings" ? withReadableHeights(result.fc) : result.fc;
  return {
    source: {
      type: "geojson",
      geojsonObject,
      outputTableName: name,
      coordinateFormat: format,
      ...(frame.layerType ? { layerType: frame.layerType } : {}),
      ...workspace,
    },
    rows: Array.isArray(features) ? features.length : 0,
  };
}

/** Read the Autark node's input: the fetch, done once per input object. */
export function readAutkInput(input: any, opts: { preview?: boolean } = {}): Promise<GrammarInput> {
  return readGrammarInput(input, { label: AUTK_INPUT_LABEL, bundles: true, rasters: true, preview: opts.preview });
}

/** Read what an Autark node's document reads of its circles: its input (`readAutkInput`), each table called as `byTheirCircles` says. */
export function readAutkCircles(input: any, opts: { preview?: boolean } = {}): Promise<GrammarInput> {
  const circles = circlesIn(input);
  const read = readAutkInput(input, opts);
  return circles > 1 ? read.then((all) => byTheirCircles(all, circles)) : read;
}

/**
 * *pass*, or a source that runs after the passes, with each table it reads by
 * an input's name (`input_<k>`) named as the layer that name stands for in
 * *names* (`PreparedAutkInput`): the one table, with no copy of it.
 */
export function namedByItsLayers(entry: any, names: ReadonlyMap<string, string>): any {
  if (names.size === 0 || entry == null || typeof entry !== "object") return entry;
  const from = (at: unknown) => (table: any) =>
    (typeof table === "string" ? names.get(autkTableKey(autkWorkspaceOf(at), table)) ?? table : table);
  const own = from(entry);
  // *held* with what it names under each of *keys* renamed: the same object when it names none so.
  const renamed = (held: any, keys: readonly string[], name = own): any => {
    if (held == null || typeof held !== "object") return held;
    const changed = keys.filter((key) => name(held[key]) !== held[key]);
    return changed.length === 0 ? held : { ...held, ...Object.fromEntries(changed.map((key) => [key, name(held[key])])) };
  };
  const uniforms = (group: any) => (group == null || typeof group !== "object" ? group : Object.fromEntries(
    Object.entries<any>(group).map(([key, value]) => [key, value?.fromFeature ? { ...value, fromFeature: renamed(value.fromFeature, ["layer"]) } : value]),
  ));
  return {
    ...renamed(entry, ["dataRef", "joinDataRef"]),
    ...("viewpoints" in entry ? { viewpoints: renamed(entry.viewpoints, ["dataRef"]) } : {}),
    ...("receivers" in entry ? { receivers: renamed(entry.receivers, ["dataRef"]) } : {}),
    ...("sun" in entry ? { sun: renamed(entry.sun, ["dataRef"], from(sunTable(entry))) } : {}),
    ...(Array.isArray(entry.layers) ? { layers: entry.layers.map((layer: any) => renamed(layer, ["dataRef", "afterRef"])) } : {}),
    ...("uniforms" in entry ? { uniforms: uniforms(entry.uniforms) } : {}),
    ...("uniformMatrices" in entry ? { uniformMatrices: uniforms(entry.uniformMatrices) } : {}),
  };
}

/**
 * *spec*, a compute step's, with its passes and its sources after compute
 * reading each layer an input's name stands for by that layer's own name
 * (`namedByItsLayers`), until one of them makes a table under the input's name.
 * A drop of an input that brings several layers drops each of them (*brings*,
 * `PreparedAutkInput`), so a step hands on its new tables alone whatever its
 * inputs bring.
 */
export function withInputNames(
  spec: any, names: ReadonlyMap<string, string> = new Map(), brings: ReadonlyMap<string, string[]> = new Map(),
): any {
  if (names.size === 0 && brings.size === 0) return spec;
  const left = new Map(names);
  const several = new Map(brings);
  const named = (entry: any): any => {
    const read = namedByItsLayers(entry, left);
    if (typeof entry?.outputTableName === "string") for (const inputs of [left, several]) inputs.delete(tableKeyOf(entry));
    return read;
  };
  const compute = asList<any>(spec.compute).map(named);
  const dropped = (source: any): string[] | undefined =>
    (source?.type === "drop" ? several.get(autkTableKey(autkWorkspaceOf(source), source.dataRef)) : undefined);
  const after = new Map<any, any[]>(sourcesAfterPasses(spec).map((source) =>
    [source, dropped(source)?.map((dataRef) => ({ ...source, dataRef })) ?? [named(source)]]));
  return { ...spec, compute, ...(Array.isArray(spec.data) ? { data: spec.data.flatMap((source: any) => after.get(source) ?? [source]) } : {}) };
}

/**
 * *spec*, a compute step's, with each pass, and each source after compute, that
 * names no workspace in the one its tables came in among the step's input
 * *all*: the only other workspace that holds every one of them, where the
 * default one holds none. So the document of a package's node is the same
 * whatever workspace the node above it keeps a city in. A shade pass placed so
 * reads its sun where the sun came, and what a pass or a source makes is in its
 * workspace, for those after it. No pass computes over a raster, so none is
 * looked for.
 */
export function inItsTablesWorkspace(spec: any, all: GrammarInput): any {
  const frames = withNoRows(all).frames.filter(({ dataType }) => dataType !== "raster");
  const others = [...new Set(frames.flatMap(({ workspace }) => workspace ?? []))];
  if (others.length === 0) return spec;
  const held = new Set([
    ...sectionOwnTables(loadedSources(spec)),
    ...frames.flatMap((frame) => [...namesOf(frame, frames), inputTableName(frame.circle)].map((name) => autkTableKey(frame.workspace, name))),
  ]);
  const workspaceOf = (...tables: string[]): string | undefined => {
    const holding = others.filter((workspace) => tables.every((table) => !held.has(table) && held.has(autkTableKey(workspace, table))));
    return tables.length > 0 && holding.length === 1 ? holding[0] : undefined;
  };
  const placed = (entry: any, tables: string[]): any => {
    const workspace = entry?.workspace ? undefined : workspaceOf(...tables);
    let there = entry;
    if (workspace !== undefined) {
      there = { ...entry, workspace };
      const sun = passKind(entry) === "shade" && !entry.sun?.workspace ? entry.sun?.dataRef : undefined;
      if (typeof sun === "string" && !held.has(autkTableKey(workspace, sun))) {
        there.sun = { ...entry.sun, workspace: workspaceOf(sun) ?? AUTK_DEFAULT_WORKSPACE };
      }
    }
    if (typeof there?.outputTableName === "string") held.add(tableKeyOf(there));
    return there;
  };
  const compute = asList<any>(spec.compute).map((pass) => placed(pass, documentTableRefs({ compute: [pass] }, { suns: false })));
  const after = new Map<any, any>(sourcesAfterPasses(spec).map((source) => [source, placed(source, tablesReadBy(source))]));
  return { ...spec, compute, ...(Array.isArray(spec.data) ? { data: spec.data.map((source: any) => after.get(source) ?? source) } : {}) };
}

/**
 * The geojson sources a document reads from an input already read.
 * `alias: false` leaves the `input_<k>` names of named layers out: a compute
 * step passes its layers on under their own names, and *names* says which layer
 * an input's name stands for, or, where an earlier input brings a layer of that
 * name, the layer is a table under its input's name. A buildings table holds its
 * heights as a map reads them (`withReadableHeights`); with `asHeld: true`, as
 * the data holds them, which the Map Editor's edits apply to, as its run
 * applies them. A frame with no geometry whose table a map's `flowData` reads
 * its trips from keeps its rows (`trips`), and is no problem of the input
 * unless something else of the document reads it. Nor is one it reads as the
 * sun of a shade pass alone (`sunsAlone`), whose rows are a table without
 * shapes. The frames of `leaveOut`,
 * those a map draws as map tiles (utils/mapTiledInputs `mapTiledFrames`), are
 * no tables: the others keep the names they have beside them. A table the
 * document places, in a system Autark cannot place it by, is refused in words
 * (`systemOfLayer`). With `noRows: true`, the tables with no rows that a Data
 * Pool names beside its tabs are among them, as a view's are, so a node whose
 * document reads one says that it has none.
 */
export function autkSourcesFrom(
  all: GrammarInput,
  spec: any,
  opts: { alias?: boolean; asHeld?: boolean; leaveOut?: ReadonlySet<GrammarFrame>; noRows?: boolean } = {},
): PreparedAutkInput {
  const read = opts.noRows ? withNoRows(all) : all;
  if (read.emptyReason) {
    return {
      sources: [],
      rasters: [],
      tables: [],
      unusable: [inputTableName(0)],
      emptyReason: read.emptyReason,
      detail: read.detail,
      inputProblem: read.detail,
    };
  }
  if (read.frames.length === 0) return { sources: [], rasters: [], tables: [], unusable: [] };

  const sources: AutkSource[] = [];
  // Where each goes among them: its frame's place, after the inputs' names.
  const places = new Map<AutkSource, number>();
  const rasters: AutkRasterInput[] = [];
  const unusable: string[] = [];
  const problems: string[] = [];
  let firstRefusal: { reason: NodeEmptyReason; detail: string } | null = null;
  let rowsIn = 0;
  // What each frame became, so an input's `input_<k>` reads the frame that
  // input brought, also when an earlier input took its layer's name (#744).
  const became = new Map<GrammarFrame, { table: FrameTable; taken: boolean }>();
  // Names two inputs bring, and where their message goes among the problems:
  // it says where the second layer is, which is known once every frame is in.
  const clashes: Array<{ at: number; earlier: number; frame: GrammarFrame; name: string }> = [];
  // The tables the maps read trips from, and those anything else reads.
  const ofTrips = new Set(asList(spec?.map).map(tripsTableOf));
  const drawn = new Set([...documentTableRefs(spec, { trips: false }), ...sectionInputRefs(spec)]);
  // Those the document places: a map with its passes, and its data section. A
  // plot reads columns alone, and a compute step's own database says what it
  // cannot place (adapters/node/autkComputeDatabase).
  const placed = new Set([
    ...(asList(spec?.map).length > 0 ? documentTableRefs({ ...spec, plot: undefined }, { trips: false }) : []),
    ...sectionInputRefs(spec),
  ]);
  // What the document can read a frame by: its name, when it is all its input
  // holds its input's, the one a Map Editor's map shows it by, and those it came with.
  const keysOf = (frame: GrammarFrame, name: string): string[] => {
    const names = isAllItsInputBrings(frame, read.frames) ? [name, inputTableName(frame.circle)] : [name];
    return [...names, ...(frame.mapEditor?.name ? [frame.mapEditor.name] : []), ...namesKept(frame, read.frames)]
      .map((each) => autkTableKey(frame.workspace, each));
  };
  // The rows of a frame that a shade pass reads its sun from, and nothing else reads, as a table with no shapes.
  const suns = sunsAlone(spec);
  const asSun = (frame: GrammarFrame, name: string, table: FrameTable): FrameTable => {
    if (!("refusal" in table) || frame.dataType === "raster" || !keysOf(frame, name).some((key) => suns.has(key))) return table;
    const fc = frame.dataType === "geodataframe" ? frame.payload : {
      type: "FeatureCollection",
      features: toRows({ data: frame.payload }).map((properties) => ({ type: "Feature", geometry: null, properties })),
    };
    return {
      source: {
        type: "geojson",
        geojsonObject: withoutShapes(fc),
        outputTableName: name,
        coordinateFormat: "EPSG:4326",
        ...(frame.workspace ? { workspace: frame.workspace } : {}),
      },
      rows: asList(fc?.features).length,
    };
  };
  const trips = new Map<string, Row[]>();
  // Keeps the rows of a frame with no geometry that a map reads trips from.
  // Whether the document reads it for nothing else, so that it needs no
  // geometry.
  const keptAsTrips = (frame: GrammarFrame, name: string): boolean => {
    const keys = keysOf(frame, name);
    const asTrips = keys.filter((key) => ofTrips.has(key));
    for (const key of asTrips) trips.set(key, lazyRows({ dataType: frame.dataType, data: frame.payload }));
    return asTrips.length > 0 && !keys.some((key) => drawn.has(key));
  };

  for (const { frame, name, earlier } of namedFrames(read.frames)) {
    const taken = earlier !== undefined;
    if (earlier !== undefined) {
      clashes.push({ at: problems.length, earlier, frame, name });
      problems.push("");
    }
    if (opts.leaveOut?.has(frame)) continue;
    const table = asSun(frame, name, frameTable(frame, name, opts.asHeld !== true, keysOf(frame, name).some((key) => placed.has(key))));
    became.set(frame, { table, taken });
    if (taken) continue;
    if ("raster" in table) {
      rasters.push(table.raster);
    } else if ("refusal" in table) {
      if (keptAsTrips(frame, name)) continue;
      unusable.push(autkTableKey(frame.workspace, name));
      problems.push(table.refusal.detail);
      firstRefusal ??= table.refusal;
    } else {
      rowsIn += table.rows;
      sources.push(table.source);
      places.set(table.source, read.frames.indexOf(frame));
    }
  }

  if (read.skipped?.length) problems.push(`Left out: ${read.skipped.join(", ")}.`);

  // `input_<k>` also names the one named layer an input brings, and a table
  // that came through a Map Editor answers to the name its map shows it by,
  // unless one of the input's tables already has that name. An input of
  // several layers keeps their names, and `alias: false` passes layers on
  // under their own names. The alias is the same table under another name, so
  // it is in that table's workspace.
  const inputOf = (frame: GrammarFrame) =>
    (frame.name && isAllItsInputBrings(frame, read.frames) ? inputTableName(frame.circle) : undefined);
  const isTable = (key: string) => sources.some((s) => tableKeyOf(s) === key) || rasters.some((r) => tableKeyOf(r) === key);
  // The names the document reads tables by, those of its passes and its sources after compute alone for a node's
  // tables under their own names, which the node's views never read.
  const refs = new Set(opts.alias === false
    ? documentTableRefs({ ...spec, map: undefined, plot: undefined })
    : [...documentTableRefs(spec), ...sectionInputRefs(spec)]);
  const names = new Map<string, string>();
  const brings = new Map<string, string[]>();
  if (opts.alias === false) {
    const own = new Set(ownTableNames(spec));
    for (const [frame, { taken, table }] of became) {
      const held = !taken && ("source" in table ? table.source : "raster" in table ? table.raster : null);
      for (const name of held ? namesKept(frame, read.frames) : []) {
        const key = autkTableKey(frame.workspace, name);
        if (held && !own.has(key)) names.set(key, held.outputTableName);
      }
      const input = autkTableKey(frame.workspace, inputTableName(frame.circle));
      if (own.has(input)) continue;
      const free = !isTable(input);
      if (free && !taken && inputOf(frame)) names.set(input, frame.name!);
      // Of a tuple's tables, `input_1` is one alone. The table a Map Editor's drawn layers come with is all its input brings else.
      const brought = read.frames.filter(({ circle }) => circle === frame.circle);
      if (brought.length < 2 || !(free || brought.some((each) => isAllItsInputBrings(each, read.frames)))) continue;
      brings.set(input, [...(brings.get(input) ?? []), ...(held ? [held.outputTableName] : [])]);
    }
  }
  const aliasOf = (frame: GrammarFrame, alias: string | undefined): string | null => {
    if (!alias) return null;
    const key = autkTableKey(frame.workspace, alias);
    // A compute step takes a layer under its input's name only where an earlier input's layer has its own.
    if (opts.alias === false && !(alias === inputOf(frame) && became.get(frame)?.taken && refs.has(key))) return null;
    return isTable(key) ? null : alias;
  };

  for (const { at, earlier, frame, name } of clashes) {
    const alias = aliasOf(frame, inputOf(frame));
    problems[at] = `input_${earlier} and input_${frame.circle} both bring a layer named ${name}: `
      + `${name} means the one from input_${earlier}, and `
      + (alias
        ? `${alias} means the one from input_${frame.circle}.`
        : `the one from input_${frame.circle} is left out. Rename one of them.`);
  }

  // The alias is added only when the document reads it, as the Vega-Lite node
  // attaches geometry only when the spec draws it: in a map, a plot or a pass,
  // or in a source of its data section. The first table autk-db
  // loads bounds the others (`tablesToLoad`). An input's name goes first, but
  // that of a single table beside layers drawn in a Map Editor, which keeps the
  // place it had with none drawn, and any in a compute step, which loads none
  // of them. A table under the name a Map Editor's map shows it by goes where
  // it does on that map, and an OSM load's surface, which is known by its name,
  // goes there whether the document reads it or not. One under a name it came
  // with goes where it does by its own.
  const goesFirst = (frame: GrammarFrame) => opts.alias !== false
    && (!frame.mapEditor?.single || read.frames.every((other) => other === frame || other.circle !== frame.circle));
  for (const { frame, also, first, shown } of [
    ...read.frames.map((frame) => ({ frame, also: inputOf(frame), first: goesFirst(frame), shown: false })),
    ...read.frames.map((frame) => ({ frame, also: frame.mapEditor?.name, first: false, shown: true })),
    ...read.frames.flatMap((frame) => namesKept(frame, read.frames).map((also) => ({ frame, also, first: false, shown: false }))),
  ]) {
    const alias = aliasOf(frame, also);
    const key = alias === null ? null : autkTableKey(frame.workspace, alias);
    const kept = became.get(frame);
    if (!alias || !key || !kept || !(refs.has(key) || (shown && frame.layerType === OSM_SURFACE))) continue;
    const { table, taken } = kept;
    if ("source" in table) {
      const source = { ...table.source, outputTableName: alias };
      sources.push(source);
      places.set(source, first ? -1 - frame.circle : read.frames.indexOf(frame));
      if (taken) rowsIn += table.rows;
    } else if ("raster" in table) {
      rasters.unshift({ ...table.raster, outputTableName: alias });
    } else if (!keptAsTrips(frame, alias) && !unusable.includes(key)) {
      unusable.push(key);
      if (taken) {
        problems.push(table.refusal.detail);
        firstRefusal ??= table.refusal;
      }
    }
  }
  sources.sort((one, other) => places.get(one)! - places.get(other)!);

  const prepared: PreparedAutkInput = {
    sources,
    rasters,
    tables: [...sources.map(tableKeyOf), ...rasters.map(tableKeyOf)],
    unusable,
    rowsIn,
    ...(problems.length ? { inputProblem: problems.join(" ") } : {}),
    ...(trips.size > 0 ? { trips } : {}),
    ...(names.size > 0 ? { names } : {}),
    ...(brings.size > 0 ? { brings } : {}),
  };
  if (sources.length === 0 && rasters.length === 0 && firstRefusal) {
    prepared.emptyReason = firstRefusal.reason;
    prepared.detail = firstRefusal.detail;
  }
  return prepared;
}

/** Turn `data.input` into the geojson sources an Autark document reads. */
export async function prepareAutkInput(
  input: any,
  spec: any,
  opts: { preview?: boolean; alias?: boolean } = {},
): Promise<PreparedAutkInput> {
  return autkSourcesFrom(await readAutkCircles(input, opts), spec, opts);
}
