/**
 * What a grammar node calls its inputs, the views of an Autark document it
 * refuses, the keys of a document it does not run, a column of ids left empty,
 * the layers its maps ask an input for, the inputs a document draws as map
 * tiles, and the maps whose tiles people select, over the values in
 * autkGrammar.json, which the backend reads too (contracts.input_table_name,
 * autk_view_problem, autk_key_problem, autk_raster_pass_problem,
 * without_empty_ids, with_layers_found, autk_map_tiles and autk_tile_picks,
 * and code_references.asked_text and layer_asked_for).
 * autkGrammar.cases.json holds the cases both sides run.
 */
import autkGrammar from "./autkGrammar.json";

/** The name a grammar node's input at *position* is read by: input_0, input_1, ... in circle order. */
export function inputTableName(position: number): string {
  return `${autkGrammar.inputTablePrefix}${position}`;
}

/** *value* as a list: none (or null) is an empty list, and one value a list of one. */
export function listOf<T>(value: T | T[] | null | undefined): T[] {
  if (value == null) return [];
  return Array.isArray(value) ? value : [value];
}

/** A view's own string field *key*, or undefined when it writes none. */
function fieldOf(view: unknown, key: string): string | undefined {
  if (view === null || typeof view !== "object" || Array.isArray(view)) return undefined;
  const value = (view as Record<string, unknown>)[key];
  return typeof value === "string" ? value : undefined;
}

/** The name autk-grammar knows a plot by: its `id`, else its `dataRef`. */
const plotNameOf = (plot: unknown): string | undefined => fieldOf(plot, "id") ?? fieldOf(plot, "dataRef");

/** A map layer's id in its map: its `title`, else its `dataRef`, as autk-grammar names it. */
const layerIdOf = (layer: unknown): string | undefined => fieldOf(layer, "title") ?? fieldOf(layer, "dataRef");

/**
 * What a document whose views autk-grammar refuses is told before anything
 * runs, in the grammar's own words (autkGrammar.json's `viewRules`), else
 * null. An id names one view: no id is empty, and no two maps or plots share
 * one. A plot without an id is known by its `dataRef`, so no two plots are
 * known by one name. Each link names a plot (its `id`, else its `dataRef`), a
 * map by its `id`, and a layer of that map: its `layer`, a layer's `title`,
 * else its `dataRef`, or without it a layer that draws the plot's table. A
 * link whose target names a plot and no map links two plots, which the grammar
 * draws and a node does not run yet (autkPlotLinkProblem). A map whose `lens`
 * is a name shares the lens of the map with that `id`, another map of its
 * workspace that has a lens of its own. The grammar checks its ids and lenses
 * as its run starts and its links once it drew, so a node checks them all
 * before it loads anything. Links join views: a document that draws none is
 * told it runs nothing, not of its links.
 */
export function autkViewProblem(spec: unknown): string | null {
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) return null;
  const document = spec as Record<string, unknown>;
  const rules = autkGrammar.viewRules;
  const maps = listOf(document.map);
  const plots = listOf(document.plot);
  const ids = new Set<string>();
  for (const view of [...maps, ...plots]) {
    const id = fieldOf(view, "id");
    if (id === undefined) continue;
    if (id === "") return rules.emptyId;
    if (ids.has(id)) return fill(rules.sharedId, { id });
    ids.add(id);
  }
  const named = new Map<string, boolean>();
  for (const plot of plots) {
    const name = plotNameOf(plot);
    if (name === undefined) continue;
    const hasId = fieldOf(plot, "id") !== undefined;
    if (named.has(name)) {
      return !named.get(name) && !hasId
        ? fill(rules.plotsWithoutIds, { table: name })
        : fill(rules.plotIdIsDataRef, { id: name });
    }
    named.set(name, hasId);
  }
  for (const [index, map] of maps.entries()) {
    const id = fieldOf(map, "lens");
    if (id === undefined) continue;
    const owner = maps.find((other) => other !== map && fieldOf(other, "id") === id) as Record<string, unknown> | undefined;
    const values = { map: String(index), id };
    if (owner === undefined) return fill(rules.lensMap, values);
    if (owner.lens === undefined) return fill(rules.lensMissing, values);
    if (typeof owner.lens === "string") return fill(rules.lensShared, { ...values, owner: owner.lens });
    if (workspaceOf(owner) !== workspaceOf(map)) return fill(rules.lensWorkspace, values);
  }
  const links = maps.length + plots.length > 0 && Array.isArray(document.links) ? document.links : [];
  for (const link of links) {
    const source = String(fieldOf(link, "source"));
    const target = String(fieldOf(link, "target"));
    const plot = plots.find((p) => plotNameOf(p) === source);
    if (plot === undefined) return fill(rules.linkSource, { source });
    const map = maps.find((m) => fieldOf(m, "id") === target);
    if (map === undefined && plots.some((p) => plotNameOf(p) === target)) continue;
    if (map === undefined) return fill(rules.linkTarget, { target });
    const layer = fieldOf(link, "layer");
    const table = fieldOf(plot, "dataRef");
    const layers = listOf((map as Record<string, unknown>).layerRefs);
    const drawn = layers.some((l) => (layer !== undefined ? layerIdOf(l) === layer : fieldOf(l, "dataRef") === table));
    if (!drawn) {
      return layer !== undefined
        ? fill(rules.linkLayer, { source, target, layer })
        : fill(rules.linkTable, { source, target, table: String(table) });
    }
  }
  return null;
}

/**
 * A key autkGrammar.json names, where it is written: `in` is "" for the
 * document, or a section, whose one object or each object of its list holds
 * the key ("map[]" a map, "compute[]" a pass), or a list in each of those
 * objects, a dot before it ("map[].layerRefs[]" each layer of each map); with
 * `value`, only that value of the key counts.
 */
type KeyRule = { in: string; key: string; value?: string };

/**
 * Each object *spec* holds where *place* says, with its path ("map",
 * "compute[0]", "map[1].layerRefs[0]"): through each step of the place, the
 * one object or each object of a list its key holds in each object before.
 */
function objectsAt(spec: Record<string, unknown>, place: string): Array<{ path: string; object: unknown }> {
  let found: Array<{ path: string; object: unknown }> = [{ path: "", object: spec }];
  if (place === "") return found;
  for (const step of place.split(".")) {
    const key = step.replace(/\[\]$/, "");
    found = found.flatMap(({ path, object }) => {
      if (object === null || typeof object !== "object" || Array.isArray(object)) return [];
      const held = (object as Record<string, unknown>)[key];
      if (held == null) return [];
      const at = path ? `${path}.${key}` : key;
      if (Array.isArray(held)) return held.map((item, i) => ({ path: `${at}[${i}]`, object: item }));
      return [{ path: at, object: held }];
    });
  }
  return found;
}

/** The path of the first object of *spec* that writes *rule*'s key, or null. */
function written(spec: Record<string, unknown>, rule: KeyRule): string | null {
  for (const { path, object } of objectsAt(spec, rule.in)) {
    if (object === null || typeof object !== "object" || Array.isArray(object)) continue;
    const value = (object as Record<string, unknown>)[rule.key];
    if (value == null) continue;
    if (rule.value !== undefined && value !== rule.value) continue;
    return path;
  }
  return null;
}

/** *template* with each `{name}` replaced by its value. */
function fill(template: string, values: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (whole, name: string) => values[name] ?? whole);
}

/**
 * What a document is told of *what* it uses that a node does not run yet,
 * written at *path* ("" for the document itself): autkGrammar.json's
 * `notRunYetKey`, filled.
 */
export function autkNotRunYet(what: string, path: string): string {
  return fill(autkGrammar.notRunYetKey, { what, at: path ? fill(autkGrammar.keyAt, { path }) : "" });
}

/** A raster table: its name, and its workspace when it is not the default one. */
export type AutkRasterTable = { name: string; workspace?: string };

/**
 * The workspace *object* (a source, a pass or a raster) names, or undefined for
 * autk-db's default one (autkGrammar.json's `defaultWorkspace`), named or not.
 */
function workspaceOf(object: unknown): string | undefined {
  const workspace = object !== null && typeof object === "object"
    ? (object as Record<string, unknown>).workspace
    : undefined;
  return typeof workspace === "string" && workspace !== "" && workspace !== autkGrammar.defaultWorkspace
    ? workspace
    : undefined;
}

/**
 * Whether *pass* measures what is seen from places: an `impact` pass, a
 * `shade` pass, which asks of each place whether a building hides the sun
 * there, and a `render` pass whose viewpoints look their own way (`direction`)
 * or that counts by class (`by`, a layer's `classProperty`). Such a pass never
 * leaves a table out without a word: it runs over every row of the tables it
 * names, or the node says why it cannot.
 */
export function seesFromPlaces(pass: any): boolean {
  if (pass?.type === "impact" || pass?.type === "shade") return true;
  return pass?.type === "render" && (
    pass.viewpoints?.direction !== undefined || pass.aggregation?.by !== undefined
    || listOf(pass.layers).some((layer: any) => layer?.classProperty !== undefined)
  );
}

/**
 * The table of the sun's steps a `shade` pass reads, with its workspace: the
 * one `sun` names, `autk` among them for the default one, else the pass's own.
 */
export function sunTable(pass: any): { dataRef: unknown; workspace: unknown } {
  return { dataRef: pass?.sun?.dataRef, workspace: pass?.sun?.workspace ?? pass?.workspace };
}

/**
 * *spec* as autk-grammar runs it, with each column of ids that a `shade` pass
 * names by an empty text taken out, of its layers' buildings and of what it
 * measures. A widget a person emptied leaves such a text, and it names no
 * column: each row is then a building of its own, as where none is written,
 * and the grammar refuses it as a name. The same object when it writes none.
 */
export function withoutEmptyIds(spec: any): any {
  if (!Array.isArray(spec?.compute)) return spec;
  const named = (held: any): any => {
    if (typeof held?.objectIdProperty !== "string" || held.objectIdProperty.trim() !== "") return held;
    const { objectIdProperty: _none, ...rest } = held;
    return rest;
  };
  const compute = spec.compute.map((pass: any) => {
    if (pass?.type !== "shade") return pass;
    const layers = Array.isArray(pass.layers) ? pass.layers.map(named) : pass.layers;
    const receivers = named(pass.receivers);
    const kept = receivers === pass.receivers && listOf(layers).every((layer, at) => layer === pass.layers[at]);
    return kept ? pass : { ...pass, layers, receivers };
  });
  return compute.every((pass: any, at: number) => pass === spec.compute[at]) ? spec : { ...spec, compute };
}

/** The name of an input, as inputTableName writes it. */
const INPUT_NAME = new RegExp(`^${autkGrammar.inputTablePrefix}(?:0|[1-9][0-9]*)$`);

/**
 * What a node of *circles* wired circles calls a table that came on the one at
 * *position* under the name *name*: that name, but for the number of another
 * circle, `input_0`, which is what that one brings. A node above hands a table
 * that it changed in place on so, by the circle it had there. Here it is
 * `input_1_input_0`. The twin of `name_on_circle` in
 * `utk_curio/sandbox/util/input_names.py`.
 */
export function nameOnCircle(name: string, position: number, circles: number): string {
  const number = INPUT_NAME.test(name) ? Number(name.slice(autkGrammar.inputTablePrefix.length)) : position;
  return number === position || number >= circles ? name : `${inputTableName(position)}_${name}`;
}

/** What stands before the kind of a layer that a chip asks for, `[!! input_1:*roads !!]`, in place of its name. */
const ANY = "*";

/** Whether a chip asks for *layer* by its kind, `*roads`. */
export const asksByKind = (layer: string): boolean => layer.startsWith(ANY);

/**
 * The one of *names* that *layer* asks for: the one of that name, or, for a
 * kind such as `*roads`, one named `roads` or that ends in `_roads`; of
 * several, the shortest, and the first of those.
 */
export function layerAskedFor(layer: string, names: readonly string[]): string | undefined {
  if (!asksByKind(layer)) return names.find((name) => name === layer);
  const kind = layer.slice(ANY.length);
  return names.filter((name) => name === kind || name.endsWith(`_${kind}`)).sort((one, other) => one.length - other.length)[0];
}

/**
 * What a chip writes in an Autark document for a layer that only the run can
 * find, and that no table is called: `input_1:*roads`, the roads of the input
 * at *position*; `input_1?:*roads`, of one whose circle may stay empty, which
 * can lack them; and `input_?:*roads` where nothing is connected to it, whose
 * *position* is none. `withLayersFound` reads them.
 */
export function askedText(position: number, mayStayEmpty: boolean, layer?: string): string {
  const input = position < 0 ? `${autkGrammar.inputTablePrefix}?` : `${inputTableName(position)}${mayStayEmpty ? "?" : ""}`;
  return layer === undefined ? input : `${input}:${layer}`;
}

/** A text of `askedText`, and an input's own name. */
const ASKED = new RegExp(`^${autkGrammar.inputTablePrefix}(?:(\\d+)(\\??)|\\?)(?::(.+))?$`);

/** What *ref* asks of an input (`askedText`), the one at a position or one that nothing is connected to (null), or null for the name of a table. */
function askedOf(ref: unknown): { input: number | null; mayLack: boolean; layer: string } | null {
  const [whole, input, lacks, layer = ""] = (typeof ref === "string" && ASKED.exec(ref)) || [];
  if (whole === undefined || (input !== undefined && !lacks && !layer)) return null;
  return { input: input === undefined ? null : Number(input), mayLack: input === undefined || lacks !== "", layer };
}

/** A layer that an input carries: its name there, whether it has a row, and the *table* the node calls it, where that is another name (`nameOnCircle`). */
export type InputLayer = { name: string; rows: boolean; table?: string };

/**
 * *spec* with each layer its maps ask an input for (`askedText`) under the
 * name that the node calls it. *layersOf* gives the layers of the input at a
 * position in a workspace, or null where they are not known, which leaves what
 * is asked of it as it is. Of an input whose circle may stay empty, a map
 * layer it does not have, or has no row of, is left out without a word: so is
 * one of an input that is not there. `missing` is the first layer asked of
 * another input that does not have it. `unread` lists each input that is
 * there and that no map found a layer of, with what the maps asked of it.
 */
export function withLayersFound(
  spec: any,
  layersOf: (input: number, workspace: string | undefined) => readonly InputLayer[] | null,
): { spec: any; missing: { input: number; layer: string; layers: string[] } | null; unread: Array<{ input: number; asked: string[]; layers: string[] }> } {
  let missing: { input: number; layer: string; layers: string[] } | null = null;
  const unread = new Map<number, { asked: string[]; layers: string[] }>();
  const found = new Set<number>();
  const inMap = (view: any): any => {
    if (!Array.isArray(view?.layerRefs)) return view;
    const layerRefs: any[] = view.layerRefs.flatMap((ref: any) => {
      const asked = askedOf(ref?.dataRef);
      if (asked === null) return [ref];
      const { input, mayLack, layer } = asked;
      if (input === null) return [];
      const layers = layersOf(input, workspaceOf(view));
      if (layers === null) return [ref];
      const names = layers.map(({ name }) => name);
      const name = layerAskedFor(layer, names);
      if (name !== undefined && (!mayLack || layers.some((each) => each.name === name && each.rows))) {
        found.add(input);
        return [{ ...ref, dataRef: layers.find((each) => each.name === name)?.table ?? name }];
      }
      if (!mayLack) {
        missing ??= { input, layer, layers: names };
        return [ref];
      }
      const held = unread.get(input) ?? { asked: [], layers: layers.filter(({ rows }) => rows).map((each) => each.name) };
      unread.set(input, { ...held, asked: [...new Set([...held.asked, layer.slice(asksByKind(layer) ? ANY.length : 0)])] });
      return [];
    });
    const same = layerRefs.length === view.layerRefs.length && layerRefs.every((ref, at) => ref === view.layerRefs[at]);
    return same ? view : { ...view, layerRefs };
  };
  const map = Array.isArray(spec?.map) ? spec.map.map(inMap) : inMap(spec?.map);
  const same = Array.isArray(map) ? map.every((view: any, at: number) => view === spec.map[at]) : map === spec?.map;
  return {
    spec: same ? spec : { ...spec, map },
    missing,
    unread: [...unread].filter(([input]) => !found.has(input)).map(([input, held]) => ({ input, ...held })),
  };
}

/** The keys a document names a table at, in a view, a pass, a source of its data, a link or a basemap. */
const TABLE_KEYS = new Set(["dataRef", "joinDataRef", "afterRef", "mapRef", "layer", "urlTemplate"]);

/**
 * What a document is told that asks an input for a layer (`askedText`) where
 * no run looks for one, anywhere but as a layer of a map, else null. Once its
 * chips are resolved: before, each names what it asks for.
 */
export function autkAskedElsewhereProblem(spec: unknown): string | null {
  const askedIn = (held: unknown, path: string, isLayer: boolean): string | null => {
    if (Array.isArray(held)) {
      return held.map((each, at) => askedIn(each, `${path}[${at}]`, isLayer)).find((said) => said !== null) ?? null;
    }
    if (held === null || typeof held !== "object") return null;
    for (const [key, value] of Object.entries(held)) {
      // The rows a source writes inline name no table.
      if (key.endsWith("Object")) continue;
      const at = path ? `${path}.${key}` : key;
      const asked = TABLE_KEYS.has(key) && !(isLayer && key === "dataRef") ? askedOf(value) : null;
      if (asked !== null) return fill(asked.input === null ? autkGrammar.notConnected : autkGrammar.askedElsewhere, { at, layer: asked.layer });
      const said = askedIn(value, at, key === "layerRefs" && /^map(?:\[\d+\])?$/.test(path));
      if (said !== null) return said;
    }
    return null;
  };
  return askedIn(spec, "", false);
}

/** Whether *pass* writes a raster: a `shade` pass over the `cells` of its areas. */
export function writesRaster(pass: any): boolean {
  return pass?.type === "shade" && pass.receivers?.strategy?.type === "cells";
}

/**
 * The tables of *pass* that may be no raster, each with the workspace it is
 * read in: its `dataRef`, and all that a pass sees from places
 * (`seesFromPlaces`), a `shade` pass's sun among them.
 */
function tablesOfRows(pass: any): Array<{ name: unknown; workspace: string | undefined }> {
  const names = seesFromPlaces(pass)
    ? [pass.viewpoints?.dataRef, pass.receivers?.dataRef, ...listOf(pass.layers).flatMap((layer: any) => [layer?.dataRef, layer?.afterRef])]
    : [pass?.dataRef];
  const sun = sunTable(pass);
  return [
    ...names.map((name) => ({ name, workspace: workspaceOf(pass) })),
    ...(pass?.type === "shade" ? [{ name: sun.dataRef, workspace: workspaceOf(sun) }] : []),
  ];
}

/**
 * What a document is told when one of its compute passes reads a raster, else
 * null: the first pass whose `dataRef`, in the pass's workspace, is one of
 * *rasters*, or one of the tables a pass sees from places (`tablesOfRows`), or
 * the raster a pass before it wrote (`writesRaster`), with where it is
 * written, as a key a node does not run yet is told (autkGrammar.json's
 * `rasterPass`). A pass computes one value for each feature of the table it
 * reads, and a raster holds all its cells in one feature, of which nothing is
 * seen.
 */
export function autkRasterPassProblem(spec: unknown, rasters: Iterable<AutkRasterTable>): string | null {
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) return null;
  const held = [...rasters].map((raster) => ({ name: raster.name as unknown, workspace: workspaceOf(raster) }));
  // The rasters the passes before this one wrote: a later pass can write rows under the name of one.
  let made: typeof held = [];
  for (const { path, object } of objectsAt(spec as Record<string, unknown>, "compute[]")) {
    const isOf = (table: { name: unknown; workspace: string | undefined }) => (raster: (typeof held)[number]) =>
      raster.name === table.name && raster.workspace === table.workspace;
    const read = tablesOfRows(object).find((table) => typeof table.name === "string" && [...held, ...made].some(isOf(table)));
    if (read) return autkNotRunYet(fill(autkGrammar.rasterPass, { table: read.name as string }), path);
    const written = { name: fieldOf(object, "outputTableName"), workspace: workspaceOf(object) };
    if (written.name === undefined) continue;
    made = made.filter((raster) => !isOf(written)(raster));
    if (writesRaster(object)) made.push(written);
  }
  return null;
}

/**
 * The tables *document*'s own data sources of autkGrammar.json's
 * `rasterSources` kinds write, its heatmaps and GeoTIFFs, each in its workspace.
 */
function ownRasters(document: Record<string, unknown>): AutkRasterTable[] {
  const rasters: AutkRasterTable[] = [];
  for (const { object } of objectsAt(document, "data[]")) {
    if (object === null || typeof object !== "object" || Array.isArray(object)) continue;
    const { type, outputTableName } = object as Record<string, unknown>;
    if (typeof type === "string" && autkGrammar.rasterSources.includes(type)
      && typeof outputTableName === "string" && outputTableName) {
      rasters.push({ name: outputTableName, workspace: workspaceOf(object) });
    }
  }
  return rasters;
}

/** The key of a table in a workspace: its name in the default one, `<workspace>/<name>` in another. */
const tableKeyIn = (workspace: string | undefined, name: string): string => (workspace ? `${workspace}/${name}` : name);

/**
 * The tables a document's compute passes change in place without keeping the
 * result in autk-db, each by its key with the first such pass's place in
 * `compute`: a GPGPU or clusters pass without `outputTableName` or
 * `writeBack`, in the pass's workspace.
 */
function changedInPlace(document: Record<string, unknown>): Map<string, number> {
  const changed = new Map<string, number>();
  listOf(document.compute).forEach((pass, at) => {
    if (pass === null || typeof pass !== "object" || Array.isArray(pass)) return;
    const { type, dataRef, outputTableName, writeBack } = pass as Record<string, unknown>;
    const inPlace = (type == null || type === "gpgpu" || type === "clusters")
      && !(typeof outputTableName === "string" && outputTableName !== "");
    if (!inPlace || Boolean(writeBack) || typeof dataRef !== "string" || dataRef === "") return;
    const key = tableKeyIn(workspaceOf(pass), dataRef);
    if (!changed.has(key)) changed.set(key, at);
  });
  return changed;
}

/**
 * What a document is told when its views read an OpenStreetMap table its own
 * data section loads both as OpenStreetMap elements (`osmElements`) and row
 * by row, else null: the first view that reads such a table otherwise than
 * the first view of it did, with where it is written, as a key a node does not
 * run yet is told (autkGrammar.json's `osmElementsMixed`). A node's loaders
 * read such a table one way, which every view of it then draws. Its tables are
 * an area's layers, `<outputTableName>_<layer>`, and tag sets,
 * `<outputTableName>_<name>_<type>`, each in the source's workspace; a view
 * reads its table in its own. A table of the node's input is read row by row,
 * whatever a view says. The maps' layers are read first, then the plots.
 *
 * So is a view that reads such a table as elements while a compute pass
 * changes the table in place without `writeBack` (autkGrammar.json's
 * `osmElementsInPlace`): autk-grammar draws the elements autk-db holds,
 * without the pass's columns, and the pass computes over the table's rows,
 * where a node's loaders hand the table on as its elements, which the pass
 * would compute over. With `writeBack`, autk-grammar reads the table row by
 * row, the pass's rows, and so do the node's loaders (osmElementTables).
 */
export function autkOsmElementsProblem(spec: unknown): string | null {
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) return null;
  const document = spec as Record<string, unknown>;
  const own = new Set<string>();
  for (const { object } of objectsAt(document, "data[]")) {
    const source = object as Record<string, any> | null;
    if (source?.type !== "osm" || typeof source.outputTableName !== "string" || !source.outputTableName) continue;
    const out = source.outputTableName;
    const layers = listOf(source.autoLoadLayers?.layers).map((layer) => `${out}_${layer}`);
    const tagSets = listOf(source.tagSets)
      .filter((set: any) => set?.name && set?.type)
      .map((set: any) => `${out}_${set.name}_${set.type}`);
    for (const table of [...layers, ...tagSets]) own.add(tableKeyIn(workspaceOf(source), table));
  }
  // Each such table and the way its first view reads it, by key.
  const firstWay = new Map<string, boolean>();
  const inPlace = changedInPlace(document);
  // What a view that reads such a table is told, or null.
  const problemOf = (view: unknown, reader: unknown): string | null => {
    const table = fieldOf(reader, "dataRef");
    if (table === undefined) return null;
    const key = tableKeyIn(workspaceOf(view), table);
    if (!own.has(key)) return null;
    const asElements = (reader as Record<string, unknown>).osmElements === true;
    if (!firstWay.has(key)) firstWay.set(key, asElements);
    if (firstWay.get(key) !== asElements) return fill(autkGrammar.osmElementsMixed, { table: key });
    return asElements && inPlace.has(key)
      ? fill(autkGrammar.osmElementsInPlace, { table: key, pass: String(inPlace.get(key)) })
      : null;
  };
  for (const { path, object: map } of objectsAt(document, "map[]")) {
    const layers = (map as Record<string, unknown> | null)?.layerRefs;
    for (const [i, layer] of listOf(layers).entries()) {
      const what = problemOf(map, layer);
      if (what !== null) {
        const at = Array.isArray(layers) ? `${path}.layerRefs[${i}]` : `${path}.layerRefs`;
        return autkNotRunYet(what, at);
      }
    }
  }
  for (const { path, object: plot } of objectsAt(document, "plot[]")) {
    const what = problemOf(plot, plot);
    if (what !== null) return autkNotRunYet(what, path);
  }
  return null;
}

/**
 * What a document is told when one of its links joins two plots, else null:
 * the first link whose target names a plot (its `id`, else its `dataRef`) and
 * no map (by its `id`), with where it is written, as a key a node does not run
 * yet is told (autkGrammar.json's `plotToPlotLink`). autk-grammar 5.7.4 draws
 * such a link, and a node links a plot to a map only.
 */
export function autkPlotLinkProblem(spec: unknown): string | null {
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) return null;
  const document = spec as Record<string, unknown>;
  const maps = listOf(document.map);
  const plots = listOf(document.plot);
  for (const { path, object: link } of objectsAt(document, "links[]")) {
    const target = fieldOf(link, "target");
    if (target === undefined || maps.some((m) => fieldOf(m, "id") === target)) continue;
    if (plots.some((p) => plotNameOf(p) === target)) {
      const source = String(fieldOf(link, "source"));
      return autkNotRunYet(fill(autkGrammar.plotToPlotLink, { source, target }), path);
    }
  }
  return null;
}

/**
 * What a document is told when a map's `flowData` reads its trips from a table
 * a compute pass writes under a name of its own, else null: the first such
 * map, with where it is written, as a key a node does not run yet is told
 * (autkGrammar.json's `flowDataOfPass`). autk-grammar reads the columns a
 * `flowData` names from autk-db, which holds a pass's table only with the
 * pass's `writeBack`, and then with its columns in one. Both are of one
 * workspace, the map's and the pass's. A pass that changes a table in place
 * leaves the columns the table was loaded with, which a `flowData` reads.
 */
export function autkFlowDataProblem(spec: unknown): string | null {
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) return null;
  const document = spec as Record<string, unknown>;
  const passes = listOf(document.compute);
  for (const { path, object: map } of objectsAt(document, "map[]")) {
    const table = fieldOf((map as Record<string, unknown> | null)?.flowData, "dataRef");
    if (!table) continue;
    const pass = passes.findIndex((entry) => {
      const { viewpoints, receivers } = (entry ?? {}) as Record<string, unknown>;
      const over = fieldOf(entry, "dataRef") ?? fieldOf(viewpoints, "dataRef") ?? fieldOf(receivers, "dataRef");
      return fieldOf(entry, "outputTableName") === table && over !== table && workspaceOf(entry) === workspaceOf(map);
    });
    if (pass >= 0) return autkNotRunYet(fill(autkGrammar.flowDataOfPass, { table, pass: String(pass) }), path);
  }
  return null;
}

/**
 * What a document is told when people would select the tiles of a map with
 * terrain, else null: a map whose basemap sets `isPick: true` and that writes a
 * `terrain`, whichever layer takes the map's picks. The words are the
 * grammar's own (autkGrammar.json's `tilesOnTerrain`), which it says as its run
 * starts, so a node says them before it loads anything.
 */
export function autkTilesOnTerrainProblem(spec: unknown): string | null {
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) return null;
  const refused = objectsAt(spec as Record<string, unknown>, "map[]").some(({ object: map }) => {
    const { basemap, terrain } = (map ?? {}) as Record<string, unknown>;
    return (basemap as Record<string, unknown> | null | undefined)?.isPick === true && Boolean(terrain);
  });
  return refused ? autkGrammar.tilesOnTerrain : null;
}

/** What a `nearby` source takes of the points near a row: each is a list of their columns. */
const NEARBY_TAKES = ["sum", "mean", "min", "max"];

/**
 * What a document is told with a `nearby` source that takes no column of its
 * points, as the widgets of a new node leave it, else null (autkGrammar.json's
 * `nothingTaken`): in a document of several sources, with where it is written.
 * The grammar refuses it too, once its tables are loaded.
 */
export function autkNothingTakenProblem(spec: unknown): string | null {
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) return null;
  const sources = objectsAt(spec as Record<string, unknown>, "data[]");
  const empty = sources.find(({ object }) => fieldOf(object, "type") === "nearby"
    && NEARBY_TAKES.every((take) => listOf((object as Record<string, unknown>)[take]).length === 0));
  if (empty === undefined) return null;
  return fill(autkGrammar.nothingTaken, { at: sources.length > 1 ? fill(autkGrammar.keyAt, { path: empty.path }) : "" });
}

/**
 * What a document that writes a key a node does not run is told, else null.
 * A key autk-grammar 5 renamed comes first, named with its new name; then a
 * key of autk-grammar 5 a node does not run yet. The first of autkGrammar.json's
 * keys the document writes is the one it is told of, with where it is written.
 * Then a link from one plot to another (autkPlotLinkProblem), then a map's
 * trips read from a table a compute pass writes (autkFlowDataProblem), then an
 * OpenStreetMap table of its own read both as elements and row by row
 * (autkOsmElementsProblem), then a compute pass over a raster the document's
 * own data, or a pass before it, writes, which a node does not run either
 * (autkRasterPassProblem). Then tiles selected on a map with terrain
 * (autkTilesOnTerrainProblem).
 * Last, a layer asked of an input anywhere but as a layer of a map
 * (autkAskedElsewhereProblem), and a source that takes no column of the points
 * near its rows (autkNothingTakenProblem).
 */
export function autkKeyProblem(spec: unknown): string | null {
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) return null;
  const document = spec as Record<string, unknown>;
  const at = (path: string) => (path ? fill(autkGrammar.keyAt, { path }) : "");
  for (const rule of autkGrammar.renamedKeys) {
    const path = written(document, rule);
    if (path !== null) return fill(autkGrammar.renamedKey, { key: rule.key, at: at(path), renamedTo: rule.renamedTo });
  }
  for (const rule of autkGrammar.notRunYet as Array<KeyRule & { what: string }>) {
    const path = written(document, rule);
    if (path !== null) return autkNotRunYet(rule.what, path);
  }
  return autkPlotLinkProblem(document)
    ?? autkFlowDataProblem(document)
    ?? autkOsmElementsProblem(document)
    ?? autkRasterPassProblem(document, ownRasters(document))
    ?? autkTilesOnTerrainProblem(document)
    ?? autkAskedElsewhereProblem(document)
    ?? autkNothingTakenProblem(document);
}

/** A chip standing as a whole value: `REFERENCE_PATTERN` in utils/references/codeReferences.ts, with nothing around it. */
const WHOLE_CHIP = /^\[!!\s*(.*?)\s*!!\]$/;

/**
 * The input *map* draws as map tiles, or null. A map names it as the
 * `urlTemplate` of its basemap's source, where a tile service's address
 * stands otherwise: `"basemap": {"source": {"urlTemplate": "input_0",
 * "attribution": ""}}`. Before a document's chips are resolved the name
 * stands there as its chip, `"[!! input_0 !!]"`, which names the same input.
 */
export function autkMapTilesInput(map: unknown): string | null {
  const basemap = (map as Record<string, unknown> | null | undefined)?.basemap;
  const template = fieldOf((basemap as Record<string, unknown> | null | undefined)?.source, "urlTemplate");
  if (template === undefined) return null;
  const name = WHOLE_CHIP.exec(template)?.[1] ?? template;
  return INPUT_NAME.test(name) ? name : null;
}

/** Each map of *spec* that draws an input as map tiles (autkMapTilesInput): where the map is written, and that input. */
export function autkMapTiles(spec: unknown): Array<{ path: string; input: string }> {
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) return [];
  return objectsAt(spec as Record<string, unknown>, "map[]").flatMap(({ path, object }) => {
    const input = autkMapTilesInput(object);
    return input === null ? [] : [{ path, input }];
  });
}

/**
 * The inputs *spec* draws as map tiles and names nowhere else, each once: the
 * node loads none of them, and a dashboard's page holds none of their rasters
 * (projects/dashboard_payload.py). A basemap reads no table, so its title and
 * its credit may say the input's name. Every other text of the document counts,
 * whatever it says of the input: a layer's or a plot's `dataRef`, a query, a
 * plot's title, and the name of another table the input brings, `input_0_1`.
 * So an input the document may read is never one of these.
 */
export function autkMapTilesOnly(spec: unknown): string[] {
  const drawn = [...new Set(autkMapTiles(spec).map(({ input }) => input))];
  if (drawn.length === 0) return [];
  const texts: string[] = [];
  const left: unknown[] = [spec];
  while (left.length > 0) {
    const value = left.pop();
    if (typeof value === "string") {
      texts.push(value);
    } else if (Array.isArray(value)) {
      for (const item of value) left.push(item);
    } else if (value !== null && typeof value === "object") {
      for (const [key, held] of Object.entries(value)) {
        texts.push(key);
        if (key !== "basemap") left.push(held);
      }
    }
  }
  return drawn.filter((input) => {
    const named = new RegExp(`(?<![A-Za-z0-9_])${input}(?![A-Za-z0-9])`);
    return !texts.some((text) => named.test(text));
  });
}

/**
 * What a document is told when a map draws as map tiles an input its node does
 * not have, else null: the first such map, with where it is written
 * (autkGrammar.json's `mapTilesInputMissing`). *inputs* are the names of the
 * node's inputs, or null when they are not known. Nothing is said over a node
 * with no input yet, which asks for one itself.
 */
export function autkMapTilesProblem(spec: unknown, inputs: readonly string[] | null): string | null {
  if (inputs === null || inputs.length === 0) return null;
  const missing = autkMapTiles(spec).find(({ input }) => !inputs.includes(input));
  if (missing === undefined) return null;
  return fill(autkGrammar.mapTilesInputMissing, {
    at: fill(autkGrammar.keyAt, { path: missing.path }),
    input: missing.input,
    inputs: inputs.join(", "),
  });
}

/**
 * The table *ref* names, as a layer's or a plot's `dataRef` and a plot's
 * `mapRef` do, or undefined. Before a document's chips are resolved it stands
 * there as its chip, `[!! input_0 !!]` or `[!! input 0 !!]`.
 */
export function autkTableNamed(ref: unknown): string | undefined {
  if (typeof ref !== "string") return undefined;
  const chip = WHOLE_CHIP.exec(ref.trim());
  const name = chip ? chip[1].replace(/^input\s+(\d+)$/, "input_$1") : ref.trim();
  return name === "" ? undefined : name;
}

/**
 * The maps of *spec* whose tiles people select, each by its place among the
 * maps, with the zoom of the tiles a selection holds: the basemap's `pickZoom`,
 * or null when no whole number is written there, which leaves it to the
 * basemap's source. A basemap says so with `isPick: true`, as a layer does.
 * One layer of a map takes its picks, and the basemap comes last: a layer takes
 * them that sets `isPick`, whose table a plot names as its `mapRef`, or that a
 * link joins to a plot.
 */
export function autkTilePicks(spec: unknown): Array<{ index: number; zoom: number | null }> {
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) return [];
  const document = spec as Record<string, unknown>;
  const joined = listOf(document.plot).map((plot) => autkTableNamed(fieldOf(plot, "mapRef")));
  const linked = listOf(document.links).map((link) => fieldOf(link, "target"));
  return listOf(document.map).flatMap((map, index) => {
    const { id, basemap, layerRefs } = (map ?? {}) as Record<string, unknown>;
    const { isPick, pickZoom } = (basemap ?? {}) as Record<string, unknown>;
    if (isPick !== true || (typeof id === "string" && linked.includes(id))) return [];
    const taken = listOf(layerRefs).some((layer) => {
      const table = autkTableNamed(fieldOf(layer, "dataRef"));
      return (layer as Record<string, unknown> | null)?.isPick === true || (table !== undefined && joined.includes(table));
    });
    return taken ? [] : [{ index, zoom: Number.isInteger(pickZoom) ? (pickZoom as number) : null }];
  });
}
