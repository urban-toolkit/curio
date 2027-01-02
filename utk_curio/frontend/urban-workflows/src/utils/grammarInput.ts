/**
 * The one path from a grammar node's `data.input` to the frames it draws.
 *
 * The Vega-Lite and Autark nodes read their input here: the same gate on what
 * they accept and the same sentence when they refuse, the same fetch (Arrow
 * first, JSON as the fallback), the same schema and geometry column. Both take
 * several inputs, one per input circle, which arrive as an `outputs` bundle:
 * each becomes its own frame. An Autark document also takes an input that is
 * itself a bundle of named layers (a tuple, a dict of frames, a Data Pool with
 * tabs, an upstream Autark node's tables), and a raster; those are the only
 * things it asks of this module that Vega does not. A raster is not fetched
 * here: its frame says where it is (an artifact, or one part of a tuple) or
 * holds the collection an upstream Autark node handed on, and the Autark node
 * loads it.
 *
 * Never throws for an input problem: a refusal comes back as an `emptyReason`
 * and a `detail` the node shows in its body.
 *
 * No parsing of rows here, and no `vega` import: callers decide what to
 * materialize, and this stays testable under jest.
 */
import { fetchData, fetchPreviewData } from "../services/api";
import { autkWorkspaceOf } from "../adapters/node/autkDataCompile";
import { AUTARK_LAYER_TYPES } from "./autarkLayerTypes";
import type { NodeEmptyReason } from "./nodeEmptyState";
import { activeGeometryName } from "./parsing";
import { tabNumbers, withEveryTab, type EmptyTab } from "./poolNumbers";
import { keyedFramesAsOutputs } from "./sandboxEnvelope";
import { keepTables } from "./tablesHeld";

export type FrameType = "dataframe" | "geodataframe" | "raster";

/**
 * Where a raster frame's raster is: an artifact (a Python node's rasterio
 * dataset, `part` naming its place in a tuple), or the envelope an upstream
 * Autark node handed on (utils/raster/rasterWire). `namedBy` is the stored
 * output that named the artifact, when that is another one: an Autark node's,
 * which handed the raster on.
 */
export type RasterPayload =
  | { artifact: string; part?: number; namedBy?: string }
  | { envelope: any };

export type GrammarFrame = {
  /** The layer's own name, when it has one (a bundle item, a pool tab). */
  name: string | null;
  dataType: FrameType;
  /** A column-major frame or a FeatureCollection, as the wire carries it; for
   * a raster, a `RasterPayload`. */
  payload: any;
  /** Column name to pandas dtype, when the envelope carries one. */
  schema: Record<string, string> | null;
  /** The column the payload declares as its geometry (geodataframes only). */
  geometryName: string | null;
  /** The CRS urn a geodataframe declares, e.g. `urn:ogc:def:crs:EPSG::3395`. */
  crsName: string | null;
  /** The autk-db layer type (`roads`, `buildings`, ...) a layer record carries or a geodataframe's metadata names. */
  layerType?: string;
  /** The autk-db workspace the table is in, when a layer record or an envelope an
   * Autark node handed on names one other than the default. */
  workspace?: string;
  /** What the Map Editor node that handed the table on says of it beside its
   * name (`curioMapEditor` in its GeoJSON's `metadata`): the name its map shows
   * the table by, which a document can read the table by too, and whether it
   * is a layer drawn there, or the single table the node had, beside one. */
  mapEditor?: { name?: string; made?: boolean; single?: boolean };
  /** The names it came with, where they say another of the node's circles
   * (utils/autkInput `byTheirCircles`): a document can read it by each while no
   * other table is called so. */
  came?: string[];
  /** Came out of a bundle, so it is named by position when it has no name. */
  fromBundle: boolean;
  /** Its position in the bundle. */
  index: number;
  /** The position of the input it came from, among the node's inputs: its
   * bundle position, or 0 for a single input and for the layers of one. */
  circle: number;
  /** How many rows the table has, when it was read from a preview cut from
   * it (`/get-preview`'s `totalRows`). */
  totalRows?: number;
  /** How many rows that preview kept (`previewRows`). */
  previewRows?: number;
  /** The frame's columns in its own order, when its envelope lists them
   * (`parseOutput`'s `columns`): its schema and data are JSON objects, whose
   * keys the sandbox sends sorted. */
  columnOrder?: string[];
  /** Which of a DataFrame's columns are its index levels, when it has any
   * and its envelope lists them (`parseOutput`'s `indexColumns`): the next
   * node holds them as its index, not as columns. In the index's order, a
   * level whose name no chip can carry among them. */
  indexColumns?: string[];
  /** Which of those levels the next node's `reset_index()` makes a column
   * of under that name, when any (`resettableIndexColumns`). */
  resettableIndexColumns?: string[];
  /** What the sandbox read of a Python raster, when its envelope sends it
   * beside the file's path (`meta`: its size, CRS and transform, and its
   * bands' labels), as a frame's envelope sends its schema. */
  rasterMeta?: Record<string, unknown>;
};

export type GrammarInput = {
  frames: GrammarFrame[];
  /** The tables with no rows of the Data Pool the input came from, which it
   * names beside its tabs, each in the place its number says among them all
   * (utils/poolNumbers): a document that reads one is told that it is empty. */
  noRows?: GrammarFrame[];
  /** With `values`: the inputs that are values, by the position of their
   * circle, each as the plain value it holds. */
  values?: Array<{ circle: number; value: unknown }>;
  /** Set when the node has nothing to draw from this input and should say why. */
  emptyReason?: NodeEmptyReason;
  /** The sentence the node shows for it. */
  detail?: string;
  /** Bundle items that are not layers, named so the node can say so. */
  skipped?: string[];
};

export type ReadOptions = {
  /** What the node is called in a refusal: "the 2D Plot (Vega-Lite)". */
  label: string;
  /** Accept bundles of named layers (Autark), and expand an input that holds
   * layers into them. */
  bundles?: boolean;
  /** Accept several inputs, one frame each (an `outputs` bundle), but no
   * other bundle (Vega-Lite). */
  circles?: boolean;
  /** Accept rasters, as frames that say where the raster is (Autark). */
  rasters?: boolean;
  /** Accept inputs that are values (a number, a text, true or false, a list
   * or a dict), kept as the plain values they hold in `values`: a Vega-Lite
   * spec that stacks its inputs as `inputs` reads them as rows. */
  values?: boolean;
  /** Read the 100-row preview instead of the whole artifact (starter specs). */
  preview?: boolean;
  /** Read an artifact with this instead of `fetchPreviewData` or `fetchData`:
   * a caller that keeps what was read, as a chip's preview does
   * (utils/references/inputScope). */
  read?: (path: string) => Promise<any>;
};

const FRAME_TYPES = new Set<string>(["dataframe", "geodataframe"]);
const BUNDLE_TYPES = new Set<string>(["outputs", "list", "dict"]);
/** The envelopes the sandbox writes a value in (`parseOutput`). */
const VALUE_TYPES = new Set<string>(["int", "float", "bool", "str", "list", "dict"]);

/** Whether *item* is a value's envelope. */
const isValueEnvelope = (item: unknown): item is { dataType: string; data: unknown } =>
  isObject(item) && typeof item.dataType === "string" && VALUE_TYPES.has(item.dataType) && "data" in item;

/** The plain value a value's envelope holds, as Python reads it back
 * (`parseInput`): a list's items each unwrapped too, and a frame among them
 * kept in its envelope. A float that is no number (NaN) is written as null
 * under `float` (`parseOutput`), and is read as the number it is, not as a
 * missing value. */
function plainValue(envelope: { dataType: string; data: unknown }): unknown {
  const { dataType, data } = envelope;
  if (dataType === "list" && Array.isArray(data)) {
    return data.map((item) => (isValueEnvelope(item) ? plainValue(item) : item));
  }
  if (dataType === "float" && data === null) return Number.NaN;
  return data;
}

/**
 * The layer type a geodataframe's own metadata names (`gdf.metadata =
 * {"layerType": "buildings"}`), which the sandbox sends with its rows.
 */
function declaredLayerType(payload: any): string | undefined {
  const declared = isObject(payload?.metadata) ? payload.metadata.layerType : undefined;
  return typeof declared === "string" && AUTARK_LAYER_TYPES.has(declared) ? declared : undefined;
}

function isObject(value: unknown): value is Record<string, any> {
  return value != null && typeof value === "object" && !Array.isArray(value);
}

const isCount = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;

/** The row counts a preview's *envelope* says, when it was cut from a longer
 * table: how many rows the table has, and how many the preview kept. */
function previewCounts(envelope: any): { totalRows?: number; previewRows?: number } {
  const counts: { totalRows?: number; previewRows?: number } = {};
  if (isCount(envelope?.totalRows)) counts.totalRows = envelope.totalRows;
  if (isCount(envelope?.previewRows)) counts.previewRows = envelope.previewRows;
  return counts;
}

function refused(dataType: unknown, label: string): GrammarInput {
  return {
    frames: [],
    emptyReason: "input-type-rejected",
    detail: `${dataType} is not a valid input type for ${label}.`,
  };
}

function frameOf(
  dataType: FrameType,
  payload: any,
  envelope: any,
  input: any,
  place: { fromBundle: boolean; index: number; circle?: number; name?: string | null; layerType?: string; workspace?: string },
): GrammarFrame {
  const geo = dataType === "geodataframe";
  const mapEditor = geo && isObject(payload?.metadata) ? payload.metadata.curioMapEditor : undefined;
  // Named by a layer record, an envelope, or a geodataframe's own metadata
  // (`gdf.metadata = {"workspace": "east"}`), which the sandbox sends with its rows.
  const workspace = place.workspace ?? autkWorkspaceOf(envelope)
    ?? (geo && isObject(payload?.metadata) ? autkWorkspaceOf(payload.metadata) : undefined);
  return {
    name: place.name ?? envelope?.layerName ?? null,
    ...(workspace ? { workspace } : {}),
    dataType,
    payload,
    // The dtypes sit BESIDE `data` on parseOutput's envelope; a FeatureCollection
    // assembled elsewhere may carry its own.
    schema: envelope?.schema ?? payload?.schema ?? input?.schema ?? null,
    geometryName: geo ? activeGeometryName(payload) : null,
    crsName: geo ? payload?.crs?.properties?.name ?? null : null,
    layerType: place.layerType ?? envelope?.layerType ?? (geo ? declaredLayerType(payload) : undefined),
    ...(isObject(mapEditor) ? { mapEditor } : {}),
    fromBundle: place.fromBundle,
    index: place.index,
    circle: place.circle ?? 0,
    ...previewCounts(envelope),
    ...(isColumnList(envelope?.columns) ? { columnOrder: envelope.columns } : {}),
    ...(!geo && isColumnList(envelope?.indexColumns) && envelope.indexColumns.length > 0
      ? { indexColumns: envelope.indexColumns }
      : {}),
    ...(!geo && isColumnList(envelope?.resettableIndexColumns) && envelope.resettableIndexColumns.length > 0
      ? { resettableIndexColumns: envelope.resettableIndexColumns }
      : {}),
  };
}

const isColumnList = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every((column) => typeof column === "string");

/** The place of the one tab a Data Pool hands on, *input*, among its tabs: by
 * itself, unless a table with no rows stands before it (utils/poolNumbers). */
function placeOfOne(input: any): { fromBundle: boolean; index: number; circle: number } {
  const [index] = tabNumbers(1, input?.noRows);
  return { fromBundle: index > 0, index, circle: index };
}

/** The tables with no rows *input*, a Data Pool's, names beside its tabs, as
 * frames in their places, or on the circle *circle* of a node with several. */
function framesWithNoRows(input: any, circle?: number): GrammarFrame[] {
  const tabs: EmptyTab[] = Array.isArray(input?.noRows) ? input.noRows : [];
  return tabs.filter(({ tab }) => FRAME_TYPES.has(tab?.dataType)).map(({ at, tab }) => (
    frameOf(tab.dataType, tab.data, tab, null, { fromBundle: true, index: circle ?? at, circle: circle ?? at })
  ));
}

type RasterOptions = { rasters?: boolean; source?: string; values?: boolean; bundles?: boolean };

/**
 * The element each raster payload came in, by the payload: an Autark node's
 * envelope, or a Python node's raster as a Data Pool hands it on, its
 * artifact and its place there beside what the sandbox answered for it
 * (hook/useTableData). Read through `rasterAsItCame`.
 */
const rasterElements = new WeakMap<object, any>();

/**
 * The element the raster of *payload* came in, which a node that hands a
 * raster on as it came hands on (adapters/node/autkHandOn): an Autark node's
 * envelope, or a Python node's raster by its artifact and its place there,
 * never by the output that named it (`namedBy`).
 */
export function rasterAsItCame(payload: RasterPayload): any {
  if ("envelope" in payload) return payload.envelope;
  return rasterElements.get(payload) ?? {
    dataType: "raster", artifact: payload.artifact, ...(payload.part == null ? {} : { part: payload.part }),
  };
}

function rasterFrameOf(
  payload: RasterPayload,
  name: string | null,
  place: { fromBundle: boolean; index: number; circle?: number; workspace?: string },
  meta?: unknown,
): GrammarFrame {
  return {
    name,
    ...(place.workspace ? { workspace: place.workspace } : {}),
    dataType: "raster",
    payload,
    schema: null,
    geometryName: null,
    crsName: null,
    layerType: "raster",
    fromBundle: place.fromBundle,
    index: place.index,
    circle: place.circle ?? 0,
    ...(isObject(meta) ? { rasterMeta: meta } : {}),
  };
}

/**
 * Which stored output named *artifact*, where the raster *item* is read, when
 * that is another one (`RasterPayload`'s `namedBy`): *source*, the one the
 * value it came in was read from, else the one a Data Pool says of the raster
 * (utils/inputTabs).
 */
export function namedByAnother(artifact: string, item: any, source?: string): { namedBy?: string } {
  const namedBy = source ?? (typeof item.namedBy === "string" ? item.namedBy : undefined);
  return namedBy && namedBy !== artifact ? { namedBy } : {};
}

/**
 * The frame for a `{dataType: "raster"}` value: the collection it holds, or,
 * for a Python raster (its data is the file's path), the artifact `source`
 * that holds it, with `part` its place in a tuple or a list, and what the
 * sandbox read of it. A raster a Data Pool took out of an artifact, or one an
 * Autark node handed on, names that artifact and its part there itself
 * (`artifact`, `part`; hook/useTableData), and its payload keeps the output
 * that named it (`namedByAnother`).
 * Null when rasters are not read or there is nothing to say where it is.
 */
function rasterFrame(
  item: any,
  opts: RasterOptions,
  place: { fromBundle: boolean; index: number; circle?: number; part?: number },
): GrammarFrame | null {
  if (!opts.rasters || !isObject(item) || item.dataType !== "raster") return null;
  const name = typeof item.layerName === "string" && item.layerName ? item.layerName : null;
  if (isObject(item.data) && item.data.type === "FeatureCollection") {
    return rasterFrameOf({ envelope: item }, name, { ...place, workspace: autkWorkspaceOf(item) });
  }
  const named = typeof item.artifact === "string" && item.artifact !== "";
  const artifact = named ? item.artifact : opts.source;
  if (typeof item.data === "string" && artifact) {
    const part = named ? (isCount(item.part) ? item.part : undefined) : place.part;
    const at = part == null ? { artifact } : { artifact, part };
    const payload: RasterPayload = { ...at, ...namedByAnother(artifact, item, opts.source) };
    // What a Data Pool says of where it read the raster is no part of it.
    const { namedBy: _namedBy, filename: _filename, ...element } = item;
    rasterElements.set(payload, { ...element, ...at });
    return rasterFrameOf(payload, name, place, item.meta);
  }
  return null;
}

/**
 * The raster envelope a list's item is, under the envelopes `parseOutput` writes
 * a list's items in (`{dataType: "dict", data}`), or null: a raster an Autark
 * node's data section made, which it hands on after its layers.
 */
function rasterEnvelopeIn(item: any): any | null {
  let value = item;
  while (
    isObject(value)
    && typeof value.dataType === "string"
    && value.dataType !== "raster"
    && !FRAME_TYPES.has(value.dataType)
    && "data" in value
  ) {
    value = value.data;
  }
  return isObject(value) && value.dataType === "raster" ? value : null;
}

/** Where a table that was read is stored, by its payload: its artifact, and its
 * place there when that holds several. Read through `storedPlaceOf`. */
const storedPlaces = new WeakMap<object, { artifact: string; part?: number }>();

/** Keep that the table of *payload* was read from *artifact*, whole or at *part*. */
function keepPlace(payload: unknown, artifact: string | undefined, part?: number): void {
  if (!artifact || payload === null || typeof payload !== "object") return;
  storedPlaces.set(payload, { artifact, ...(part === undefined ? {} : { part }) });
}

/** The frames *found* in the artifact *source*, each table's place there kept (`keepPlace`), and what it holds when they are all of it, with no value beside them (utils/tablesHeld). */
function readFrom(source: string | undefined, { frames, refs, skipped, values = [] }: ReturnType<typeof framesFromPayload>): GrammarFrame[] {
  if (source && frames.length > 0 && refs.length + skipped.length + values.length === 0) {
    keepTables(source, frames.map(({ dataType, name, fromBundle, index }) => ({ at: fromBundle ? index : 0, one: { dataType, layerName: name } })));
  }
  for (const frame of frames) {
    if (frame.dataType !== "raster") keepPlace(frame.payload, source, frame.fromBundle ? frame.index : undefined);
  }
  return frames;
}

/**
 * Where what *frame* holds is stored: its artifact, and its place there when
 * the artifact is a tuple, a list or a dict of several; for a raster an Autark
 * node handed on, also the output that named it (`RasterPayload`). Null for a
 * table or a raster the browser holds alone, as one an Autark node made.
 */
export function storedPlaceOf(frame: GrammarFrame): { artifact: string; part?: number; namedBy?: string } | null {
  if (frame.dataType !== "raster") return storedPlaces.get(frame.payload) ?? null;
  return "artifact" in frame.payload ? frame.payload : null;
}

/** Strip Curio's `{dataType, data}` envelopes down to the value inside. */
function unwrap(value: any): any {
  return isObject(value) && "data" in value && "dataType" in value ? unwrap(value.data) : value;
}

function asFeatureCollection(value: any): any | null {
  const inner = unwrap(value);
  if (!isObject(inner)) return null;
  if (inner.geojson?.type === "FeatureCollection") return inner.geojson;
  if (inner.type === "FeatureCollection") return inner;
  return null;
}

/**
 * The layers in an already-fetched payload, peeling the envelopes the sandbox
 * adds around a persisted artifact. No gate and no aliasing: the Autark node
 * also reads its own backend-loaded tables through this.
 *
 * Bundle items that are references (a node's input circles) come back in
 * `refs` for the caller to fetch, and with `bundles` so does a circle that
 * holds several without one, for it to read: a Data Pool's tabs, or what a
 * view gathers.
 *
 * With `rasters`, a raster becomes a frame too; `source` is the artifact the
 * payload was read from, which is where a Python raster in it is loaded from,
 * unless the raster names another, and then what named it (`namedBy`).
 * With `values`, a bundle item that is a value comes back in `values`, as the
 * plain value it holds.
 */
export function framesFromPayload(value: any, opts: RasterOptions = {}): {
  frames: GrammarFrame[];
  refs: Array<{ index: number; ref: any }>;
  skipped: string[];
  values?: Array<{ circle: number; value: unknown }>;
} {
  const frames: GrammarFrame[] = [];
  const refs: Array<{ index: number; ref: any }> = [];
  const skipped: string[] = [];
  if (value == null || value === "") return { frames, refs, skipped };

  // Peel generic envelopes (`dict`, `list`, ...) until a shape this reads.
  let payload: any = value;
  while (
    isObject(payload)
    && typeof payload.dataType === "string"
    && payload.dataType !== "outputs"
    && !(opts.rasters && payload.dataType === "raster")
    && !FRAME_TYPES.has(payload.dataType)
    && "data" in payload
  ) {
    payload = payload.data;
  }
  if (payload == null) return { frames, refs, skipped };
  // A dict of frames is read as a tuple of them is, each named after its key.
  payload = keyedFramesAsOutputs(payload) ?? payload;

  if (isObject(payload) && FRAME_TYPES.has(payload.dataType)) {
    if (payload.data != null) {
      frames.push(frameOf(payload.dataType, payload.data, payload, null, placeOfOne(payload)));
    }
    return { frames, refs, skipped };
  }

  if (isObject(payload) && payload.dataType === "raster") {
    const frame = rasterFrame(payload, opts, placeOfOne(payload));
    if (frame) frames.push(frame);
    else skipped.push("raster at position 0");
    return { frames, refs, skipped };
  }

  if (isObject(payload) && payload.dataType === "outputs" && Array.isArray(payload.data)) {
    const values: Array<{ circle: number; value: unknown }> = [];
    // A Data Pool's tabs are counted with those of its tables with no rows.
    const numbers = tabNumbers(payload.data.length, payload.noRows);
    payload.data.forEach((item: any, at: number) => {
      const index = numbers[at];
      // A circle left out (a Map Editor node's, on an Autark map) brings nothing.
      if (item === null) return;
      const place = { fromBundle: true, index, circle: index };
      const one = isObject(item) && FRAME_TYPES.has(item.dataType) && item.data != null
        ? frameOf(item.dataType, item.data, item, null, place) : rasterFrame(item, opts, { ...place, part: at });
      const several = opts.bundles && !opts.source && isObject(item) && item.dataType === "outputs" && Array.isArray(item.data);
      if (several || (isObject(item) && typeof item.path === "string" && item.path)) {
        refs.push({ index, ref: item });
      } else if (one) {
        // The one tab of a Data Pool on this circle is counted among the pool's tables with no rows, each in its place.
        const none = opts.bundles ? framesWithNoRows(item, index) : [];
        frames.push(...none.slice(0, placeOfOne(item).index), one, ...none.slice(placeOfOne(item).index));
      } else if (opts.values && isValueEnvelope(item)) {
        values.push({ circle: index, value: plainValue(item) });
      } else {
        skipped.push(`${isObject(item) ? item.dataType ?? "an item" : "an item"} at position ${index}`);
      }
    });
    return opts.values ? { frames, refs, skipped, values } : { frames, refs, skipped };
  }

  // A layer array from an upstream Autark node: `{name, type, geojson}` records,
  // then a raster table its data section made (a heatmap), in its envelope. Or
  // a Python list, a raster in it read from its place there.
  if (Array.isArray(payload)) {
    payload.forEach((item: any, index: number) => {
      const raster = rasterEnvelopeIn(item);
      if (raster) {
        const frame = rasterFrame(raster, opts, { fromBundle: true, index, part: index });
        if (frame) frames.push(frame);
        else skipped.push(`raster at position ${index}`);
        return;
      }
      const fc = asFeatureCollection(item);
      if (!fc) {
        skipped.push(`an item at position ${index}`);
        return;
      }
      const record = unwrap(item);
      const name = isObject(record) && record.name ? String(record.name) : null;
      // A record's `type` is its autk-db layer type; a bare FeatureCollection's
      // own `type` is not.
      const layerType = isObject(record) && record.geojson && typeof record.type === "string"
        ? record.type
        : undefined;
      // The workspace a record of a table in another one than the default names.
      const workspace = isObject(record) && record.geojson ? autkWorkspaceOf(record) : undefined;
      // A Python list's GeoDataFrame comes in its own envelope, which says how
      // many rows it has when a preview cut it.
      frames.push({
        ...frameOf("geodataframe", fc, null, null, { fromBundle: true, index, name, layerType, workspace }),
        ...previewCounts(item),
      });
    });
    return { frames, refs, skipped };
  }

  // A bare FeatureCollection, or `{geojson: FeatureCollection}`.
  const fc = asFeatureCollection(payload);
  if (fc) frames.push(frameOf("geodataframe", fc, null, null, { fromBundle: false, index: 0 }));
  return { frames, refs, skipped };
}

/**
 * The one table an Autark node handed on, in its envelope, which the sandbox
 * stores as a dict: *stored* is that output, of type *type*. Null for any other
 * dict, one of frames by their keys among them.
 */
function loneTable(stored: any, type: unknown): any | null {
  const held = type === "dict" && isObject(stored) ? stored.data : null;
  return isObject(held) && FRAME_TYPES.has(held.dataType) && held.data != null ? held : null;
}

/** *read* with the tables with no rows its Data Pool names among its frames, each in its place, as a view's are. */
export function withNoRows(read: GrammarInput): GrammarInput {
  const { noRows, ...rest } = read;
  return noRows?.length ? { ...rest, frames: [...read.frames, ...noRows].sort((a, b) => a.index - b.index) } : read;
}

/** Turn `data.input` into the frames a grammar node draws. */
export async function readGrammarInput(input: any, opts: ReadOptions): Promise<GrammarInput> {
  const read = await readTables(input, opts);
  const noRows = framesWithNoRows(input);
  return noRows.length > 0 ? { ...read, noRows } : read;
}

async function readTables(input: any, opts: ReadOptions): Promise<GrammarInput> {
  if (input == null || input === "") return { frames: [] };

  const accepts = (type: unknown) =>
    typeof type === "string" && (
      FRAME_TYPES.has(type)
      || (!!opts.bundles && BUNDLE_TYPES.has(type))
      || (!!opts.circles && type === "outputs")
      || (!!opts.rasters && type === "raster")
      || (!!opts.values && VALUE_TYPES.has(type))
    );

  // A reference that names its type is gated before anything is fetched, but
  // for a dict a chart is given: it can hold an Autark node's one table.
  const declared: string | undefined = isObject(input) && typeof input.dataType === "string"
    ? input.dataType
    : undefined;
  const looksInside = !!opts.circles && declared === "dict";
  if (declared !== undefined && !accepts(declared) && !looksInside) return refused(declared, opts.label);

  // A reference can name the table it is read as, as an envelope's
  // `layerName` does.
  const named = isObject(input) && typeof input.layerName === "string" && input.layerName ? input.layerName : null;

  // A raster artifact is not fetched here: the frame names it, and the node
  // asks for the raster itself when it loads it.
  if (declared === "raster" && isObject(input) && typeof input.path === "string" && input.path) {
    return { frames: [rasterFrameOf({ artifact: input.path }, named, placeOfOne(input))] };
  }

  const read = opts.read ?? ((path: string) => (opts.preview ? fetchPreviewData(path) : fetchData(path)));
  const source = isObject(input) && typeof input.path === "string" && input.path ? input.path : undefined;
  const envelope: any = source ? await read(source) : input;
  if (envelope == null) return { frames: [] };

  // One restored without its type (a project saved without `data_type`) is
  // gated on what the artifact turns out to be.
  const dataType = declared ?? envelope.dataType;
  const lone = opts.circles ? loneTable(envelope, dataType) : null;
  if (lone) {
    keepPlace(lone.data, source);
    return { frames: [frameOf(lone.dataType, lone.data, lone, input, { fromBundle: false, index: 0, name: named })] };
  }
  if (!accepts(dataType)) return refused(dataType, opts.label);

  if (FRAME_TYPES.has(dataType)) {
    const payload = envelope.data;
    if (payload == null) return { frames: [] };
    keepPlace(payload, source);
    return { frames: [frameOf(dataType, payload, envelope, input, { ...placeOfOne(input), name: named })] };
  }

  // A value, read as itself by a spec that stacks its inputs.
  const asValue = opts.values && isObject(envelope) ? { ...envelope, dataType } : null;
  if (asValue && isValueEnvelope(asValue)) {
    return { frames: [], values: [{ circle: 0, value: plainValue(asValue) }] };
  }

  const rasterOpts: RasterOptions = { rasters: opts.rasters, bundles: opts.bundles };
  const found = framesFromPayload(envelope, { ...rasterOpts, source, values: opts.values });
  const frames = [...readFrom(source, found)];
  const skipped = [...found.skipped];
  const values = [...(found.values ?? [])];
  for (const { index, ref } of found.refs) {
    if (opts.rasters && ref.dataType === "raster") {
      frames.push(rasterFrameOf({ artifact: ref.path }, null, { fromBundle: true, index, circle: index }));
      continue;
    }
    if (!ref.path) {
      // A Data Pool's tabs, those with no rows in their places, or a view's
      // inputs: read as they are on a node's only circle, and each brought
      // under this one's position, as the layers of a reference are below.
      const { frames: held } = await readTables(withEveryTab(ref), opts);
      for (const frame of held) frames.push({ ...frame, fromBundle: true, index, circle: index });
      if (held.length === 0) skipped.push(`${ref.dataType} at position ${index}`);
      continue;
    }
    const fetched = await read(ref.path);
    const type = ref.dataType ?? fetched?.dataType;
    if (FRAME_TYPES.has(type) && fetched?.data != null) {
      keepPlace(fetched.data, ref.path);
      frames.push(frameOf(type, fetched.data, fetched, ref, { fromBundle: true, index, circle: index }));
      continue;
    }
    const alone = opts.circles ? loneTable(fetched, type) : null;
    if (alone) {
      keepPlace(alone.data, ref.path);
      frames.push(frameOf(alone.dataType, alone.data, alone, ref, { fromBundle: true, index, circle: index }));
      continue;
    }
    const fetchedValue = opts.values && isObject(fetched) ? { ...fetched, dataType: type } : null;
    if (fetchedValue && isValueEnvelope(fetchedValue)) {
      values.push({ circle: index, value: plainValue(fetchedValue) });
      continue;
    }
    // An input that is itself a bundle of layers (an Autark node's tables, a
    // tuple, a pool with tabs) or a raster brings each of them, under the
    // input's position.
    const inner = (opts.bundles || opts.rasters) && fetched != null
      ? readFrom(ref.path, framesFromPayload(fetched, { ...rasterOpts, source: ref.path })).filter(
        (frame) => opts.bundles || frame.dataType === "raster",
      )
      : [];
    if (inner.length > 0) {
      for (const frame of inner) frames.push({ ...frame, fromBundle: true, index, circle: index });
    } else {
      skipped.push(`${type ?? "an item"} at position ${index}`);
    }
  }
  // A reference that names its table names the one frame it holds, whatever
  // its type turned out to be (a raster's difference arrives undeclared).
  if (named && frames.length === 1) frames[0] = { ...frames[0], name: named };
  // Stable, so the layers one input brought keep their order.
  frames.sort((a, b) => a.circle - b.circle || a.index - b.index);
  values.sort((a, b) => a.circle - b.circle);

  if (frames.length === 0 && values.length === 0) {
    return {
      frames: [],
      emptyReason: "input-type-rejected",
      detail: `This ${dataType} holds nothing ${opts.label} can draw.`,
      ...(skipped.length ? { skipped } : {}),
    };
  }
  return { frames, ...(values.length ? { values } : {}), ...(skipped.length ? { skipped } : {}) };
}
