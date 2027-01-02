/**
 * A node's inputs as tabs, one way for the Data Pool (hook/useTableData) and
 * Simple View (adapters/node/simpleVisBehavior): each input read, by the
 * artifact it names when it names one, and each table, layer or raster it
 * holds a tab of its own; an input that holds none of those is one tab, the
 * input itself.
 */
import { fetchData } from "../services/api";
import { refusalIn } from "../services/refusedReads";
import { carriesItsRows, gatheredRefs, gathersInputs, outputOfTabs, sandboxArtifactId } from "./flowOutputRef";
import { everyTab, withEveryTab, type EmptyTab } from "./poolNumbers";
import { keyedFramesAsOutputs } from "./sandboxEnvelope";
import { keepTables } from "./tablesHeld";
import { RASTER_DATA_TYPE } from "./raster/rasterWire";

/** A Python node's raster as the sandbox answers for it: its envelope's data is
 * the sandbox's file of it (`parseOutput`), where an Autark node's holds its cells. */
function isPythonRaster(value: any): boolean {
  return !!value && typeof value === "object" && value.dataType === RASTER_DATA_TYPE && typeof value.data === "string";
}

/** A raster that names the artifact it is read from, as a Python node's does once an Autark node hands it on. */
function namesItsArtifact(value: any): boolean {
  return value?.dataType === RASTER_DATA_TYPE && typeof value.artifact === "string" && value.artifact !== "";
}

/** A reference to a raster: one that names its artifact and carries no data. */
function isRasterRef(value: any): boolean {
  return !!value && typeof value === "object" && value.dataType === RASTER_DATA_TYPE
    && value.data === undefined && sandboxArtifactId(value) !== null;
}

// Known application-level shapes the rest of this module handles directly.
// Anything else (e.g. the sandbox's generic 'dict'/'list' envelope wrap on
// a persisted artifact) is peeled until we reach one of these. A raster's
// envelope is one: it is a tab of its own, as a layer is.
const KNOWN_TYPES = new Set(["geodataframe", "dataframe", "outputs", RASTER_DATA_TYPE]);
const unwrapToKnown = (v: any): any => {
  while (
    v && typeof v === "object" &&
    typeof v.dataType === "string" &&
    !KNOWN_TYPES.has(v.dataType) &&
    "data" in v
  ) {
    v = v.data;
  }
  return v;
};

// Expand multi-layer envelopes into one tab per layer. autk-grammar has
// two emit shapes the pool must accept:
//   - compute-only / data+compute: `layersToPoolWrapper` →
//     `{dataType:'outputs', data:[{dataType:'geodataframe', data:FC, layerName, layerType}, ...]}`
//   - data-only: `compileDataSpecToAutkDbJs` returns `[{name, type, geojson}, ...]`,
//     then each raster table (a heatmap, a GeoTIFF) in its envelope, which
//     the sandbox stores as `kind='list'`. After unwrap, the input is a
//     plain JS array of those (each wrapped in `{dataType:'dict', data:{...}}`
//     by parseOutput's list traversal).
// Without expansion, `tabd = [theWholeWrapper]` and `createTableData`
// has no branch for either → empty table. Normalise both shapes to
// individual geodataframe entries so the downstream code stays uniform.
// A raster among them keeps its envelope, in its place. A Python node's
// raster (its data is the sandbox's file of it) names the artifact it
// was read from and its part there, which is where a node after the pool
// reads it (utils/grammarInput). One that names them already, as an Autark
// node hands it on, keeps its own, and says which artifact named it
// (`namedBy`). An input that holds no table nor raster of its own has no tabs.
// *places* is told the place of each tab among what the input holds.
const tabsOf = (value: any, artifact: string | null, places: number[] = []): any[] => {
  const named = (item: any) => (artifact && namesItsArtifact(item) ? { ...item, namedBy: artifact } : item);
  const placed = (item: any, part: number) =>
    artifact && isPythonRaster(item) && !namesItsArtifact(item) ? { ...item, artifact, part } : named(item);
  // A dict of frames is drawn as a tuple of them is: a tab per frame,
  // named after its key.
  const x = keyedFramesAsOutputs(value) ?? value;
  if (x == null) return [];
  if (x.dataType === 'outputs' && Array.isArray(x.data)) {
    return x.data.flatMap((item: any, part: number) => {
      if (!item) return [];
      places.push(part);
      return [placed(item, part)];
    });
  }
  if (Array.isArray(x)) {
    const tabs: any[] = [];
    x.forEach((item: any, part: number) => {
      if (!item) return;
      // parseOutput on a `list` recursively wraps each dict element
      // as `{dataType:'dict', data:{...}}`; peel any non-known envelope
      // until we reach the underlying layer record, or a raster.
      let rec: any = item;
      while (
        rec && typeof rec === 'object' &&
        typeof rec.dataType === 'string' &&
        !KNOWN_TYPES.has(rec.dataType) &&
        'data' in rec
      ) {
        rec = rec.data;
      }
      if (rec && rec.dataType === RASTER_DATA_TYPE) {
        tabs.push(placed(rec, part));
      } else if (rec && (rec.dataType === 'geodataframe' || rec.dataType === 'dataframe')) {
        // A Python list's frame, as a tuple's.
        tabs.push(rec);
      } else if (rec && rec.geojson?.type === 'FeatureCollection') {
        tabs.push({
          dataType: 'geodataframe',
          data: rec.geojson,
          layerName: rec.name,
          layerType: rec.type,
          // A table of another workspace than the default one stays in it.
          ...(typeof rec.workspace === 'string' && rec.workspace ? { workspace: rec.workspace } : {}),
        });
      }
      if (tabs.length > places.length) places.push(part);
    });
    return tabs;
  }
  return typeof x === 'object' && KNOWN_TYPES.has(x.dataType) ? [named(x)] : [];
};

/** Whether *w*, one of a node's inputs, is several that a view hands on as they
 *  came to it: some by their references, some a Data Pool's, with several tabs
 *  or with tables with no rows beside them. A pool's own are its tabs, read already. */
const holdsInputs = (w: any): boolean =>
  gathersInputs(w) && !Array.isArray(w.gathered)
  && w.data.some((each: any) => !carriesItsRows(each) || each.dataType === "outputs" || each.noRows);

/** *w*, one of several gathered on a circle, whose rows are read as they came,
 *  with their flags, and not again from the artifact they name: its tabs, or
 *  the one it is, with its tables with no rows. */
function asItCame(w: any): any {
  if (!carriesItsRows(w) || !sandboxArtifactId(w)) return w;
  const tabs = w.dataType === "outputs" && Array.isArray(w.data) ? w.data : [w];
  return { dataType: "outputs", data: tabs, ...(w.noRows ? { noRows: w.noRows } : {}) };
}

/** The inputs a node's input holds: each of a bundle's, those a view gathered
 *  on one circle in their place, at any depth, else the one. */
export function inputsOf(input: any): any[] {
  if (input && typeof input === "object") {
    if (input.dataType === "outputs" && Array.isArray(input.data)) {
      return input.data.flatMap((each: any) => (holdsInputs(each) ? inputsOf(withEveryTab(each)).map(asItCame) : [each]));
    }
    return [input];
  }
  return typeof input === "string" && input.trim() ? [{ path: input.trim() }] : [];
}

/** How a node reads its inputs. */
export interface InputReadOptions {
  /**
   * Read the rows an input carries (`carriesItsRows`: a Data Pool's, with the
   * flags a selection set on them) as they came, not again from the artifact
   * they name.
   */
  asCarried?: boolean;
}

/** One input, read. */
export interface InputRead {
  /** The input, as the node was handed it. */
  input: any;
  /** What was read of it: what its artifact holds, else the input itself. */
  read: any;
  /** Its tabs, in their order, but those of tables with no rows. */
  tabs: any[];
  /** Those of tables with no rows, each with its number among all its tabs (utils/poolNumbers). */
  noRows: EmptyTab[];
  /** Its read failed, in other words than a refusal's: it has no tabs. */
  failed?: boolean;
}

/** The artifact *w* is read from, or null for an input read as it came. */
function artifactToRead(w: any, options: InputReadOptions): string | null {
  if (isRasterRef(w)) return null;
  if (options.asCarried && carriesItsRows(w)) return null;
  return sandboxArtifactId(w);
}

/** The tabs of an input read as it came. An inline input is peeled as a stored
 *  one is (`unwrapToKnown`): a dict of frames in its `dict` envelope, as a
 *  dashboard's tile is handed one, is a tab per frame. */
function tabsAsItCame(w: any): any[] {
  if (isRasterRef(w)) return [w];
  if (!w || typeof w !== 'object') return [];
  const tabs = tabsOf(unwrapToKnown(w), null);
  return tabs.length > 0 || typeof w.dataType !== 'string' ? tabs : [w];
}

/** The tabs of an input read from its artifact, *fileId*, which held *raw*. */
function tabsAsStored(w: any, fileId: string, raw: any): any[] {
  const known = unwrapToKnown(raw);
  const places: number[] = [];
  const tabs = isPythonRaster(known) ? [] : tabsOf(known, fileId, places);
  keepTables(fileId, tabs.length > 0 ? tabs.map((one, at) => ({ at: places[at] ?? 0, one })) : [{ at: 0, one: known }], Array.isArray(known));
  if (tabs.length > 0) return tabs;
  const stored = typeof raw?.dataType === 'string' && raw.dataType ? { dataType: raw.dataType } : {};
  return [typeof w.dataType === 'string' && w.dataType ? w : { ...w, ...stored }];
}

/** Whether a pool shows a tab for *item*: anything but a table or a layer with no rows. */
function hasRows(item: any): boolean {
  if (item.dataType === 'geodataframe') {
    return Array.isArray(item.data?.features) && item.data.features.length > 0;
  }
  if (item.dataType === 'dataframe') {
    const cols = item.data ? Object.keys(item.data) : [];
    return cols.length > 0 && Object.keys(item.data[cols[0]] ?? {}).length > 0;
  }
  return true;
}

/** A layer with no rows, whose list of features autk-db can hand on as null. */
const emptied = (tab: any) => (tab.dataType === 'geodataframe' ? { ...tab, data: { ...tab.data, features: [] as any[] } } : tab);

/**
 * *tabs*, all of an input's or of a node's in order, told apart: those with
 * rows, and the others with their numbers. autk-db can hand the pool an empty
 * or null-feature layer (e.g. a PBF area with no parks), which would show as a
 * blank tab, and whose features the pool's own loop (hook/useTableData) cannot
 * read.
 */
function toldApart(tabs: any[]): Pick<InputRead, 'tabs' | 'noRows'> {
  const all = tabs.filter(Boolean);
  return {
    tabs: all.filter(hasRows),
    noRows: all.flatMap((tab, at) => (hasRows(tab) ? [] : [{ at, tab: emptied(tab) }])),
  };
}

/**
 * The tabs of the input *w*, told apart, with those of tables with no rows a
 * pool before this one names beside it. The artifact of a pool's one input, a
 * tuple, a list or a dict read again, holds those among its own.
 */
function tabsRead(w: any, tabs: any[]): Pick<InputRead, 'tabs' | 'noRows'> {
  const own = toldApart(tabs);
  return own.noRows.length > 0 ? own : toldApart(everyTab(tabs, w?.noRows));
}

/** The tabs *reads*, those of the inputs of *input*, give in all, told apart, each numbered among them all. */
export function tabsInAll(input: any, reads: readonly InputRead[]): Pick<InputRead, 'tabs' | 'noRows'> {
  const all = reads.flatMap(({ tabs, noRows }) => everyTab(tabs, noRows));
  // Those of a pool before this one that hands on several name its own, one an input here.
  return toldApart(input?.dataType === 'outputs' ? everyTab(all, input.noRows) : all);
}

/**
 * What a Data Pool of *input* hands on: the tabs *tabs* of its inputs, as
 * *reads* read them, beside what it names, its tables with no rows, *noRows*,
 * among it. Null when none of its tabs has a row and it has one input.
 *
 * It sends the fetched data object itself (no path attached), so that what it
 * feeds, such as an Autark node, uses the rows in memory rather than reading
 * them again and losing their `interacted` flags. Layers read from one
 * artifact, one or several, name it (`filename`): a code node is sent that
 * artifact (utils/flowOutputRef `executionInputRef`), the one a run on the
 * server hands it through the pool. One layer an Autark node's list holds is
 * built here, without it. Several inputs are named beside the tabs too, in
 * circle order, each by the output it is read from, whatever tabs it gave
 * (`gathered`): a code node is sent the list of them. Not when one names no
 * stored output, nor when what one holds names another output, as a Python
 * node's raster an Autark node hands on does: a run reads that one among the
 * tabs alone. The one input of a pool is named too when it may hold several
 * tables (`tabsOf`): a node that goes by the tabs is sent that one as theirs.
 * And the tables with no rows, each with its number (`noRows`,
 * utils/poolNumbers), by which the nodes below count the tabs.
 */
export function poolHandsOn(input: any, reads: readonly InputRead[], tabs: readonly any[], noRows: readonly EmptyTab[]): any {
  const sourceIds = reads.map((one) => sandboxArtifactId(one.input));
  const inherited = input && typeof input === "object" && input.dataType === "outputs"
    && typeof input.filename === "string" && input.filename ? input.filename : null;
  const source = inherited ?? (sourceIds.length === 1 && sourceIds[0] ? sourceIds[0] : null);
  const namesAnother = reads.some((one, at) => one.tabs.some((tab) =>
    tab.namedBy || (sourceIds[at] && tab.path && tab.path !== sourceIds[at])));
  const gathered = namesAnother ? null : gatheredRefs(input);
  const tabsOfOne = outputOfTabs(input, reads[0]?.read?.dataType);
  const names = {
    ...(source ? { filename: source } : {}), ...(gathered ? { gathered } : {}), ...(tabsOfOne ? { tabsOf: tabsOfOne } : {}),
    ...(noRows.length > 0 && tabs.length > 0 ? { noRows } : {}),
  };
  if (tabs.length === 1) return Object.keys(names).length > 0 ? { ...tabs[0], ...names } : tabs[0];
  if (tabs.length > 1) return { data: tabs, dataType: "outputs", ...names };
  // None has a row. Several go on all the same, every tab of theirs: a pool
  // below counts them as it does once one has rows.
  return gathered ? { data: noRows.map(({ tab }) => tab), dataType: "outputs", ...names } : null;
}

/**
 * The tabs of *inputs* now, when none of them is read from its artifact;
 * null when one is, which `readInputTabs` reads.
 */
export function inputTabsAtOnce(inputs: any[], options: InputReadOptions = {}): InputRead[] | null {
  if (inputs.some((w) => artifactToRead(w, options) !== null)) return null;
  return inputs.map((w) => ({ input: w, read: w, ...tabsRead(w, tabsAsItCame(w)) }));
}

/**
 * Each of *inputs* read, with its tabs. A read the server refused in words
 * throws; any other failed read is `failed`, with no tabs.
 */
export function readInputTabs(inputs: any[], options: InputReadOptions = {}): Promise<InputRead[]> {
  // The tabs of each input. One that names an artifact is fetched by its
  // filename or path, its generic envelopes unwrapped so the dataframe and
  // geodataframe processing of its tabs reads a recognized shape. One that
  // carries its content inline (no filename/path), e.g. the safety-net
  // path in autk-grammar when the JS interpreter is unavailable, is read
  // as it is. A Python node's raster is not fetched: there are no rows in
  // it to show or flag, and the node it goes to reads it by its reference,
  // as the Autark node does (utils/grammarInput). It, and an input that
  // holds no table nor raster (a text, a number, a JSON list or dict), is
  // one tab, the reference it came as, with the type the store gives it,
  // and is handed on as that.
  return Promise.all(
    inputs.map(async (w): Promise<InputRead> => {
      const fileId = artifactToRead(w, options);
      if (!fileId) return { input: w, read: w, ...tabsRead(w, tabsAsItCame(w)) };
      let raw: any;
      try {
        raw = await fetchData(fileId);
      } catch (err) {
        // A read the server refused in words is the pool's error, in
        // them, which its node's line shows; any other drops its tab.
        if (refusalIn(err)) throw err;
        console.error("Fetch failed for", fileId, err);
        return { input: w, read: undefined, tabs: [], noRows: [], failed: true };
      }
      return { input: w, read: raw, ...tabsRead(w, tabsAsStored(w, fileId, raw)) };
    })
  );
}

// A tab is previewed from the server (its first 100 rows, `/get-preview`)
// only when it is the one frame its input names: tabs map one to one to
// the inputs, and its input is a frame's reference. Tabs a bundle expands
// into (a tuple's, a list's, an Autark node's tables; see
// readInputTabs) are no input of their own: piped the input
// at their place, a tab showed another input's rows, or a preview of the
// whole bundle, which no table reads (an Autark node's one layer showed a
// column "0" of blanks). They use outputTable, which already holds the
// active tab's rows.
const previewable = (input: any, options: InputReadOptions) => !!input && artifactToRead(input, options) !== null
  && (input.dataType === undefined || input.dataType === 'dataframe' || input.dataType === 'geodataframe');

/** The input the server previews for the tab at *index* of *tabs*, else ''. */
export function previewedInput(inputs: any[], tabs: any[], index: number, options: InputReadOptions = {}): any {
  const hasData = Array.isArray(tabs) && tabs.length > 0;
  return hasData && inputs.length === tabs.length && previewable(inputs[index], options)
    ? inputs[index]
    : '';
}
