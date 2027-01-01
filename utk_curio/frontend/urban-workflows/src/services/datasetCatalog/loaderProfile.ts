/**
 * What a node that loads data loads, read from its code: what its summary says
 * and the badge on its icon.
 *
 * Two answers, both derived and never stored:
 *
 * - the **sources**: a Data Catalog dataset, a file on disk, an external API,
 *   data defined in the code, or a loader the rules do not recognise;
 * - the **data type**: the strongest evidence wins, in this order:
 *   the catalog record's format, what the code reads (a reader call or a file
 *   extension), the node's last result, the template's single declared output
 *   type, and otherwise nothing. It is never run to find out.
 *
 * The catalog ids come from `datasetIdsInCode`, the one scanner of
 * `curio_load_data` / `curio_data_path` / `curio_load_collection`, so the
 * preview and the lineage never read a loader differently.
 *
 * Addresses are what the preview prints, so they never carry a secret: an API is
 * shown by its host only (no path, no query, no user:pass@), and a
 * `curio_secret("…")` argument is never an address.
 */
import type { DatasetFormat } from "./datasetCatalogTypes";
import { datasetIdsInCode } from "./datasetLoaderSnippets";

export type LoaderSourceKind = "catalog" | "disk" | "api" | "inline" | "unknown";

/** A dataset format, or what a run or the code says when no format is known. */
export type LoaderDataType =
  | DatasetFormat
  | "dataframe"
  | "geodataframe"
  | "raster"
  | "unknown";

export interface LoaderSource {
  kind: LoaderSourceKind;
  /** What the preview prints: a dataset id, a file path, an API host, a call. Never a secret. */
  address: string;
  /** The catalog title, when the dataset is known. */
  title?: string;
  /** Catalog sources only: the id that opens the dataset's details. */
  datasetId?: string;
  /** The type this one source reads, when it says. */
  dataType?: LoaderDataType;
}

export interface LoaderProfile {
  dataType: LoaderDataType;
  /** In order of first appearance in the code; empty only for empty code. */
  sources: LoaderSource[];
  /** How many other data types the sources read (its summary shows "+N"). */
  extraTypes: number;
}

/** What a catalog lookup gives the profile. */
export interface LoaderDatasetInfo {
  title?: string;
  format?: DatasetFormat;
}

export interface LoaderEvidence {
  /** The installed catalog dataset with this id, if any. */
  lookupDataset?: (datasetId: string) => LoaderDatasetInfo | undefined;
  /** The `dataType` of the node's last artifact in this tab (flow outputs). */
  runDataType?: string | null;
  /** The template's declared output types, when it declares exactly one. */
  portTypes?: readonly string[] | null;
}

/** Only the head of a pasted literal or a generated loader is read. */
export const LOADER_SCAN_CHARS = 64_000;

const DATA_EXTENSIONS: Record<string, DatasetFormat> = {
  csv: "csv",
  tsv: "csv",
  parquet: "parquet",
  pq: "parquet",
  geojson: "geojson",
  json: "json",
  shp: "shp",
  gpkg: "gpkg",
  tif: "geotiff",
  tiff: "geotiff",
  nc: "netcdf",
  nc4: "netcdf",
  pbf: "osm",
  osm: "osm",
};

// A literal that names a file: a data extension at its end (a URL's path, or a
// local path). `.zip`, `.xlsx` and the like name a file too but say nothing of
// its type, so they are files of unknown format.
const FILE_LITERAL_RE = /(["'])((?:[^"'\\\n]|\\.){1,400}?\.(?:csv|tsv|parquet|pq|geojson|json|shp|gpkg|tif|tiff|nc|nc4|pbf|osm|zip|xlsx|xls|feather|gz))\1/gi;
const URL_LITERAL_RE = /(["'])(https?:\/\/[^"'\s]{1,2000})\1/gi;
// A reader handed a literal path that has no recognised extension.
const READER_LITERAL_RE = /\b(?:read_csv|read_table|read_parquet|read_feather|read_excel|read_json|read_file|open_rasterio|open_dataset|open_mfdataset|rasterio\.open)\(\s*(["'])([^"'\n]{1,400})\1/g;
// A reader handed something else: a path built at run time.
const READER_CALL_RE = /\b(?:read_csv|read_table|read_parquet|read_feather|read_excel|read_json|read_file|open_rasterio|open_dataset|open_mfdataset|rasterio\.open)\(/;
// Socrata's client names the portal as its first argument: `Socrata("data.cityofchicago.org", …)`.
const SOCRATA_RE = /\bSocrata\(\s*(["'])([A-Za-z0-9.-]{1,253})\1/g;
/** What stands before a literal the code writes to, or asks a server for. */
const WRITES_BEFORE_RE = /\.(?:to_[a-z_]+|savefig|save)\(\s*[fr]?$/;
const REQUEST_BEFORE_RE = /\b(?:requests|httpx|session)\.(?:get|post|request)\(\s*[fr]?$/;
const HTTP_CALL_RE = /\b(?:requests|httpx|session)\.(?:get|post|request)\(|\burlopen\(|\burllib\.request\b|\bfetch\(/;
const INLINE_RE = /\b(?:pd|pandas)\.DataFrame\(\s*[[{]|\b(?:gpd|geopandas)\.GeoDataFrame\(\s*[[{]|\bGeoDataFrame\(\s*[[{]|\bDataFrame\.from_(?:dict|records)\(\s*[[{]|^\s*return\s+[[{]/m;

/** Remove `#` comments, leaving `#` inside string literals alone. */
export function stripPythonComments(code: string): string {
  const out: string[] = [];
  for (const line of code.split("\n")) {
    let quote: string | null = null;
    let cut = line.length;
    for (let i = 0; i < line.length; i += 1) {
      const ch = line[i];
      if (quote) {
        if (ch === "\\") i += 1;
        else if (ch === quote) quote = null;
      } else if (ch === '"' || ch === "'") {
        quote = ch;
      } else if (ch === "#") {
        cut = i;
        break;
      }
    }
    out.push(line.slice(0, cut));
  }
  return out.join("\n");
}

/**
 * The host of *url*, and nothing else: no scheme, path, query, fragment,
 * port or credentials. ``null`` when it is not a URL.
 */
export function urlHost(url: string): string | null {
  const m = /^[a-z][a-z0-9+.-]*:\/\/(?:[^@/?#\s]*@)?([^/?#:\s]+)/i.exec(url.trim());
  return m ? m[1].toLowerCase() : null;
}

/** The format a file name or a URL's path ends in, if it names one. */
export function formatOfPath(path: string): DatasetFormat | undefined {
  const withoutQuery = path.split(/[?#]/)[0];
  const m = /\.([A-Za-z0-9]{1,8})$/.exec(withoutQuery);
  return m ? DATA_EXTENSIONS[m[1].toLowerCase()] : undefined;
}

/** What a sandbox `dataType` says about a loader, or undefined when it says nothing useful. */
export function loaderTypeFromRunType(dataType: string | null | undefined): LoaderDataType | undefined {
  switch (String(dataType ?? "").trim().toLowerCase()) {
    case "dataframe":
      return "dataframe";
    case "geodataframe":
      return "geodataframe";
    case "raster":
      return "raster";
    case "dict":
    case "list":
      return "json";
    default:
      return undefined;
  }
}

/** A port type (`DATAFRAME`, `GEODATAFRAME`, `RASTER`, …) as a loader type. */
function loaderTypeFromPortType(type: string): LoaderDataType | undefined {
  return loaderTypeFromRunType(type.toLowerCase() === "json" ? "dict" : type);
}

/** What the code's reader calls say, when no source names a format. */
function codeReaderType(code: string): LoaderDataType | undefined {
  if (/\bcurio_load_collection\(/.test(code)) return "collection";
  if (/\bread_csv\(|\bread_table\(/.test(code)) return "csv";
  if (/\bread_parquet\(/.test(code)) return "parquet";
  if (/\bopen_mfdataset\(|\bxr\.open_dataset\(|\bxarray\.open_dataset\(/.test(code)) return "netcdf";
  if (/\bopen_rasterio\(|\brasterio\.open\(/.test(code)) return "geotiff";
  if (/\bread_json\(|\bjson\.loads?\(|\.json\(\)/.test(code)) return "json";
  if (/\bGeoDataFrame\(|\bgpd\.read_file\(|\bgeopandas\.read_file\(/.test(code)) return "geodataframe";
  if (/\bDataFrame\(/.test(code)) return "dataframe";
  return undefined;
}

interface Found {
  at: number;
  source: LoaderSource;
}

/** The host of *url*, or "" when the code fills some of it in as it runs. */
function knownHost(url: string): string {
  const host = urlHost(url) ?? "";
  return /[{}]/.test(host) ? "" : host;
}

function findSources(code: string, lookup?: LoaderEvidence["lookupDataset"]): LoaderSource[] {
  const found: Found[] = [];
  const add = (at: number, source: LoaderSource) => {
    const key = `${source.kind}::${source.address}`;
    if (found.some((f) => `${f.source.kind}::${f.source.address}` === key)) return;
    found.push({ at, source });
  };

  for (const id of datasetIdsInCode(code)) {
    const info = lookup?.(id);
    add(code.indexOf(id), {
      kind: "catalog",
      address: id,
      datasetId: id,
      ...(info?.title ? { title: info.title } : {}),
      ...(info?.format ? { dataType: info.format } : {}),
    });
  }

  for (const m of code.matchAll(URL_LITERAL_RE)) {
    if (!urlHost(m[2])) continue;
    const format = formatOfPath(m[2]);
    add(m.index ?? 0, { kind: "api", address: knownHost(m[2]), ...(format ? { dataType: format } : {}) });
  }
  for (const m of code.matchAll(SOCRATA_RE)) {
    add(m.index ?? 0, { kind: "api", address: m[2].toLowerCase() });
  }

  const catalogIds = new Set(found.map((f) => f.source.address));
  const fileAt = (literal: string, at: number) => {
    if (catalogIds.has(literal)) return;
    const before = code.slice(Math.max(0, at - 80), at);
    if (WRITES_BEFORE_RE.test(before)) return;
    const format = formatOfPath(literal);
    const type = format ? { dataType: format } : {};
    // An address, though a prefix such as GDAL's /vsicurl/ comes first, or a
    // request whose address starts with a value: its host at most.
    const url = /[a-z][a-z0-9+.-]*:\/\/.*$/i.exec(literal);
    if (url) add(at, { kind: "api", address: knownHost(url[0]), ...type });
    else if (REQUEST_BEFORE_RE.test(before)) add(at, { kind: "api", address: "", ...type });
    else add(at, { kind: "disk", address: literal, ...type });
  };
  for (const m of code.matchAll(FILE_LITERAL_RE)) fileAt(m[2], m.index ?? 0);
  for (const m of code.matchAll(READER_LITERAL_RE)) fileAt(m[2], m.index ?? 0);

  if (found.length === 0 && HTTP_CALL_RE.test(code)) {
    // An API reached through a URL built at run time.
    add(code.search(HTTP_CALL_RE), { kind: "api", address: "" });
  }
  if (found.length === 0 && READER_CALL_RE.test(code)) {
    // A reader handed a path built at run time.
    add(code.search(READER_CALL_RE), { kind: "disk", address: "" });
  }
  if (found.length === 0 && INLINE_RE.test(code)) {
    add(code.search(INLINE_RE), { kind: "inline", address: "" });
  }

  return found.sort((a, b) => a.at - b.at).map((f) => f.source);
}

const EMPTY_PROFILE: LoaderProfile = {
  dataType: "unknown",
  sources: [],
  extraTypes: 0,
};

/** Whether *code* has anything to load: not empty, not only comments. */
export function hasLoaderCode(code: unknown): boolean {
  return typeof code === "string" && stripPythonComments(code.slice(0, LOADER_SCAN_CHARS)).trim().length > 0;
}

/**
 * The profile of a loader's *code*, with whatever *evidence* the caller has.
 * Pure: the same code and evidence always give the same profile.
 */
export function detectLoaderProfile(code: unknown, evidence: LoaderEvidence = {}): LoaderProfile {
  if (!hasLoaderCode(code)) return EMPTY_PROFILE;
  const raw = code as string;
  const scanned = stripPythonComments(raw.slice(0, LOADER_SCAN_CHARS));

  let sources = findSources(scanned, evidence.lookupDataset);
  if (sources.length === 0) sources = [{ kind: "unknown", address: "" }];

  const sourceTypes = sources
    .map((s) => s.dataType)
    .filter((t): t is LoaderDataType => !!t && t !== "unknown");
  const distinct = Array.from(new Set(sourceTypes));

  const ports = evidence.portTypes ?? [];
  const dataType =
    // The first source that says a type leads.
    sourceTypes[0]
    ?? codeReaderType(scanned)
    ?? loaderTypeFromRunType(evidence.runDataType)
    ?? (ports.length === 1 ? loaderTypeFromPortType(ports[0]) : undefined)
    ?? "unknown";
  return {
    dataType,
    sources,
    extraTypes: distinct.filter((t) => t !== dataType).length,
  };
}

/** The line under the type: what the node reads, in words a user knows. */
export function loaderTitle(source: LoaderSource): string {
  switch (source.kind) {
    case "catalog":
      return source.title || source.address;
    case "disk":
      return source.address.split(/[?#]/)[0].split(/[\\/]/).filter(Boolean).pop() ?? "File (path built in code)";
    case "api":
      return source.address || "API (address built in code)";
    case "inline":
      return "Defined in code";
    default:
      return "Custom loader";
  }
}

/** Where a source is, for the line under its title: none for one in the code. */
export const SOURCE_KIND_LABELS: Record<LoaderSourceKind, string | null> = {
  catalog: "Data Catalog",
  disk: "File",
  api: "API",
  inline: null,
  unknown: null,
};

/** The `dataType` of an artifact as the flow's outputs hold it (an object or its JSON). */
export function artifactDataType(output: unknown): string | null {
  let value = output;
  if (typeof value === "string") {
    try {
      value = JSON.parse(value);
    } catch {
      return null;
    }
  }
  if (value && typeof value === "object" && typeof (value as any).dataType === "string") {
    return (value as any).dataType;
  }
  return null;
}
