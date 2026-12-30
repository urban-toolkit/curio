/**
 * Normalize a node execution output into the catalog / project OutputRef shape.
 *
 * Sandbox responses use ``{ path, dataType, dataset? }``.  Prefer the named
 * parquet ``dataset`` file when present; otherwise use DuckDB ``path``.
 */
import type { ByTabs } from "../registry/types";
import { withEveryTab } from "./poolNumbers";

export interface FlowOutputRef {
  node_id: string;
  filename: string;
  data_type?: string;
  /** Producing node's friendly display label (attached at save time). */
  node_name?: string;
  /** Producing node's type slug (attached at save time, for lineage). */
  node_type?: string;
}

export function flowOutputRefFromRaw(
  nodeId: string,
  raw: unknown,
): FlowOutputRef | null {
  let filename: string | null = null;
  let dataType: string | undefined;

  if (raw && typeof raw === "object") {
    const r = raw as { dataset?: unknown; path?: unknown; dataType?: unknown };
    if (typeof r.dataType === "string" && r.dataType.trim()) {
      dataType = r.dataType.trim();
    }
    if (typeof r.dataset === "string" && r.dataset.trim()) {
      filename = r.dataset.trim();
    } else if (typeof r.path === "string" && r.path.trim()) {
      filename = r.path.trim();
    }
  } else if (typeof raw === "string") {
    filename = raw.trim();
  }

  if (!filename || !nodeId) return null;

  const ref: FlowOutputRef = { node_id: nodeId, filename };
  if (dataType) ref.data_type = dataType;
  return ref;
}

/**
 * Artifact id for sandbox ``/get`` and ``/get-preview``.
 *
 * Prefer DuckDB ``path`` — the sandbox loads artifacts by id, not by the
 * catalog parquet ``dataset`` filename in the shared data directory.
 */
/** Shape stored on ``node.data.input`` for sandbox-backed nodes (e.g. Data Pool). */
export interface FlowNodeInput {
  path: string;
  dataType?: string;
  dataset?: string;
  /** The several inputs a Data Pool hands on, beside its one tab (`gathersInputs`). */
  gathered?: unknown[];
  /** The one a Data Pool hands on, when it may hold several tables (`outputOfTabs`). */
  tabsOf?: unknown;
  /** The tables with no rows of a Data Pool, beside its tabs (utils/poolNumbers). */
  noRows?: unknown;
}

/**
 * Normalize a cached or live node output into ``node.data.input`` form.
 * Always returns a fresh object so reconnects re-trigger input effects.
 */
export function normalizeFlowInput(raw: unknown): FlowNodeInput | Record<string, unknown> | "" {
  if (raw == null || raw === "") return "";

  if (typeof raw === "string") {
    const path = raw.trim();
    return path ? { path } : "";
  }

  if (typeof raw !== "object") return "";

  const r = raw as {
    path?: unknown;
    filename?: unknown;
    dataset?: unknown;
    dataType?: unknown;
    data?: unknown;
    gathered?: unknown;
    tabsOf?: unknown;
    noRows?: unknown;
  };

  // Rows that travel inline stay inline, even when the payload also names the
  // artifact they were read from. A Data Pool emits exactly that (its fetched
  // envelope, `filename` included, with the `interacted` flags set): reduced to
  // a reference, every chart it feeds re-fetched the original rows, so a
  // selection never reached them.
  if (carriesItsRows(raw)) {
    return { ...r };
  }

  const path = sandboxArtifactId(raw);
  if (!path) {
    // Input bundles and other in-memory payloads (no DuckDB artifact id).
    if (typeof r.dataType === "string" && r.dataType.trim()) {
      return { ...r };
    }
    return "";
  }

  const normalized: FlowNodeInput = { path };
  if (typeof r.dataType === "string" && r.dataType.trim()) {
    normalized.dataType = r.dataType.trim();
  }
  if (typeof r.dataset === "string" && r.dataset.trim()) {
    normalized.dataset = r.dataset.trim();
  }
  // A Data Pool whose one tab is a reference, a raster's or a text's, names its
  // several inputs beside it (`gathersInputs`), or its one (`outputOfTabs`), and
  // its tables with no rows.
  if (Array.isArray(r.gathered)) normalized.gathered = r.gathered;
  if (r.tabsOf) normalized.tabsOf = r.tabsOf;
  if (r.noRows) normalized.noRows = r.noRows;
  return normalized;
}

/**
 * Whether *value* is several inputs in one, as a Data Pool or a view of several
 * hands them on, which no one stored output holds. A pool names them beside
 * its tabs, by the outputs they are read from (`gathered`, hook/useTableData).
 */
export function gathersInputs(value: any): boolean {
  return Array.isArray(value?.gathered)
    || (value?.dataType === "outputs" && Array.isArray(value.data) && sandboxArtifactId(value) === null);
}

/**
 * What a code node sends the backend as its input: the reference alone, when
 * an inline payload also names its artifact. The backend reads only
 * `filename` / `path` and `dataType` (node_exec.py `parse_input_ref`), so a Data
 * Pool's rows riding along would be shipped in every request for nothing.
 * Input bundles keep their `data`: for them it is the list of references. A
 * Data Pool's several layers read from one artifact name it, and are sent as
 * that artifact, as one layer is: what a run on the server hands the node
 * through the pool, and a reference an isolated sandbox can stage. The several
 * inputs of a Data Pool are sent as the list of them that such a run hands on,
 * each by the output it names, in place of the pool's tabs (`gathersInputs`),
 * also when the pool feeds one circle of several.
 */
export function executionInputRef<T>(input: T): T | Record<string, unknown> {
  if (!input || typeof input !== "object" || Array.isArray(input)) return input;
  const r = input as Record<string, unknown>;
  if (Array.isArray(r.gathered)) return { dataType: "outputs", data: r.gathered };
  if (r.data === undefined) return namesBeside(r) ? rowsAlone(r) : input;
  const named = (v: unknown) => typeof v === "string" && v.trim() !== "";
  if (!named(r.filename) && !named(r.path)) {
    if (!gathersInputs(r)) return namesBeside(r) ? rowsAlone(r) : input;
    const held = r.data as unknown[];
    const data = held.map((each: any) => (gathersInputs(each) ? executionInputRef(each) : namesBeside(each) ? rowsAlone(each) : each));
    return data.every((each, at) => each === held[at]) && !namesBeside(r) ? input : { dataType: "outputs", data };
  }
  const ref: Record<string, unknown> = {};
  for (const key of ["path", "filename", "dataset", "dataType"]) {
    if (r[key] !== undefined) ref[key] = r[key];
  }
  return ref;
}

/** Whether *value* names something beside its tabs, as a Data Pool does (`rowsAlone`). */
const namesBeside = (value: any): boolean => Boolean(value?.gathered || value?.tabsOf || value?.noRows);

/**
 * *input* without what a Data Pool names beside its tabs, at any depth: their
 * rows, for what reads those (a tab of another pool, a package's handler).
 */
export function rowsAlone<T>(input: T): T {
  if (!input || typeof input !== "object" || Array.isArray(input)) return input;
  const { gathered: _gathered, tabsOf: _tabsOf, noRows: _noRows, ...rest } = input as Record<string, unknown>;
  if (rest.dataType === "outputs" && Array.isArray(rest.data)) rest.data = rest.data.map((each) => rowsAlone(each));
  return rest as T;
}

/** The data types under which a request lists inputs, a node's several or what a Data Pool gathered (`LISTS_INPUTS` in sandbox/util/stored_inputs.py). */
export const LISTS_INPUTS = new Set<unknown>(["outputs", "tabs", "tab"]);

/**
 * What is sent of *input* for a node that goes by its tabs, *how*
 * (registry/declaredNodes `goesByTabs`), as a run on the server sends it
 * (`as_tabs` in execution/workflow_spec.py): the inputs of a Data Pool under
 * the type that has the sandbox give the node the pool's tabs of them, or its
 * one tab (`OF_A_POOL` in sandbox/util/stored_inputs.py), or as any node is
 * sent them, where each is one table, whose list counts as the pool does, and
 * where the pool's one is a tuple or a dict, which a node that counts places
 * opens itself. The tabs when no stored output holds one of them, those with
 * no rows in their places, but for the one tab.
 */
export function tabsAlone<T>(input: T, how: ByTabs): T | Record<string, unknown> {
  const r = input as { gathered?: unknown; tabsOf?: unknown; dataType?: unknown; data?: unknown } | null;
  const several = Array.isArray(r?.gathered) ? (r!.gathered as Array<{ dataType?: unknown }>) : null;
  const inputs = several ?? (r?.tabsOf ? [r.tabsOf as { dataType?: unknown }] : null);
  if (inputs !== null) {
    if (how === "one") return { dataType: "tab", data: inputs };
    const opened = several || how === "each" ? MAY_HOLD_SEVERAL : LISTS;
    if (inputs.some((each) => opened.has(each?.dataType))) return { dataType: "tabs", data: inputs };
    return several ? { dataType: "outputs", data: several } : (inputs[0] as Record<string, unknown>);
  }
  const all = how === "one" ? input : withEveryTab(input);
  if (r?.dataType !== "outputs" || !Array.isArray(r.data) || sandboxArtifactId(r) !== null) return rowsAlone(all);
  const { noRows: _noRows, ...rest } = all;
  return { ...rest, data: all.data.map((each: unknown) => tabsAlone(each, how)) };
}

/** The data types of an output that is one table or one raster (`ONE_FRAME_TYPES` in execution/code_references.py). */
const ONE_TABLE = new Set<unknown>(["dataframe", "geodataframe", "raster"]);

/**
 * Whether *input*, what one circle of a node holds, may bring it more than one
 * table: anything but a table or a raster by itself, a value that is not there
 * yet among them, and a Data Pool's one tab beside inputs with no rows.
 */
export function mayHoldSeveral(input: unknown): boolean {
  return !ONE_TABLE.has((input as { dataType?: unknown } | null)?.dataType) || namesBeside(input);
}

/** The data types of a stored output that may hold several tables (`WRAPPER_KINDS` in execution/node_exec.py). */
export const MAY_HOLD_SEVERAL = new Set<unknown>(["outputs", "list", "dict", "", undefined]);
/** Those of one that may be a list, of whose values a Data Pool makes no tab. */
const LISTS = new Set<unknown>(["list", "", undefined]);

/**
 * The one stored output a Data Pool of *input* shows the tabs of, which it
 * names beside them (`tabsOf`) when it may hold several, as its type says, or
 * *found*, what the pool read, when it was restored with none: the tabs are not
 * all it holds, nor counted as it counts them, once a table has no rows. A
 * second pool names the first's.
 */
export function outputOfTabs(input: any, found?: unknown): unknown {
  if (input?.tabsOf) return input.tabsOf;
  const ref = storedInputRef(input) as { dataType?: unknown; data?: unknown } | "" | null;
  if (!ref || ref.data !== undefined || !MAY_HOLD_SEVERAL.has(ref.dataType || found)) return undefined;
  return { path: sandboxArtifactId(ref), ...(ref.dataType ? { dataType: ref.dataType } : {}) };
}

/**
 * *input*, a node's, as references alone, each value of several one: what says
 * what a step a browser ran read (`BrowserStep`, JavaScriptInterpreter), and
 * what a Data Pool of several inputs was given. Null when it holds rows that no
 * stored output has, as a layer handed on in the browser: nothing says what
 * those were made of.
 */
export function storedInputRef(input: unknown): unknown {
  if (input == null || input === "") return "";
  const ref = executionInputRef(input) as { dataType?: unknown; data?: unknown };
  if (LISTS_INPUTS.has(ref.dataType) && Array.isArray(ref.data)) {
    const data = ref.data.map(storedInputRef);
    return data.some((value) => !value) ? null : { ...ref, data };
  }
  return typeof ref === "object" && ref.data === undefined && sandboxArtifactId(ref) ? ref : null;
}

/**
 * The inputs of a Data Pool of *input*, when they are several, as references
 * (`storedInputRef`), by which it names them beside its tabs (`gathered`); null
 * for one input, or when one has no stored output. An input that is itself a
 * pool of one output goes by that output's type (`tabsOf`), as in a run on the
 * server, and not by the type of the one table with rows it shows.
 */
export function gatheredRefs(input: unknown): unknown[] | null {
  const ref = storedInputRef(input) as { data?: unknown } | "" | null;
  if (!ref || !Array.isArray(ref.data)) return null;
  const { gathered, data } = input as { gathered?: unknown; data?: unknown };
  const held: any[] = !Array.isArray(gathered) && Array.isArray(data) ? data : [];
  return ref.data.map((each, at) => held[at]?.tabsOf ?? each);
}

/**
 * Whether *raw* carries its rows inline, as a typed payload with no `path`,
 * whether or not it also names the artifact they were read from (`filename`):
 * a Data Pool's output, with the `interacted` flags it set on them. Such rows
 * travel inline (`normalizeFlowInput`).
 */
export function carriesItsRows(raw: unknown): boolean {
  if (!raw || typeof raw !== "object") return false;
  const r = raw as { path?: unknown; data?: unknown; dataType?: unknown };
  const hasPath = typeof r.path === "string" && r.path.trim() !== "";
  return r.data !== undefined && !hasPath && typeof r.dataType === "string" && r.dataType.trim() !== "";
}

export function sandboxArtifactId(raw: unknown): string | null {
  if (typeof raw === "string") {
    const id = raw.trim();
    return id || null;
  }
  if (!raw || typeof raw !== "object") return null;
  const r = raw as { path?: unknown; filename?: unknown; dataset?: unknown };
  if (typeof r.path === "string" && r.path.trim()) return r.path.trim();
  if (typeof r.filename === "string" && r.filename.trim()) return r.filename.trim();
  if (typeof r.dataset === "string" && r.dataset.trim()) return r.dataset.trim();
  return null;
}
