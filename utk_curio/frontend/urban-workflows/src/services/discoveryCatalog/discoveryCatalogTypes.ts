/**
 * The Discovery Catalog's wire types.
 *
 * Mirrors `backend/app/discovery/schemas/payloads.py`, which builds every row
 * by explicit allowlist. Keep the two in step: a field that exists on the
 * backend manifest but not in that builder never reaches here, which is
 * deliberate - it is how a credential cannot leak into a response.
 */

/** Matches `PROVIDER_TYPES` in `discovery/domain/manifest.py`: the portal
 *  types, then the storage types, then the service types. */
export type DiscoveryProviderType =
  | "socrata"
  | "ckan"
  | "arcgis"
  | "wfs"
  | "direct"
  | "folder"
  | "s3"
  | "huggingface"
  | "autark-osm"
  | "mapillary"
  | "google-streetview"
  | "overture"
  | "request"
  | "huggingface-models";

/** Matches `STORAGE_PROVIDER_TYPES`: sources that declare their resources. */
export const STORAGE_PROVIDER_TYPES: readonly DiscoveryProviderType[] = ["folder", "s3", "huggingface"];

/** Matches `SERVICE_PROVIDER_TYPES`: sources told where and what, which answer
 *  with one download, and those of endpoints (`isEndpointSource`). */
export const SERVICE_PROVIDER_TYPES: readonly DiscoveryProviderType[] = [
  "autark-osm",
  "mapillary",
  "google-streetview",
  "overture",
  "request",
];

/** A `portal` is searched for its datasets; a `storage` source declares them;
 *  a `service` declares what it can be asked for; a `model` source is searched
 *  for models, which it adds to the Model Catalog. */
export type DiscoverySourceKind = "portal" | "storage" | "service" | "model";

/** Matches `RESOURCE_KINDS`. `table` is copied; every other kind is a
 *  collection, referenced where its files are. A `files` row's files are of
 *  any type, with no thumbnails. */
export type DiscoveryResourceKind =
  | "table"
  | "rasters"
  | "frames"
  | "images"
  | "videos"
  | "media"
  | "audio"
  | "files"
  | "model";

/** Matches `KIND_LABEL` in `discovery/application/scan.py`, and a model
 *  source's rows. */
export const DISCOVERY_RESOURCE_KIND_LABEL: Record<DiscoveryResourceKind, string> = {
  table: "Table",
  rasters: "Rasters",
  frames: "Frames",
  images: "Images",
  videos: "Videos",
  media: "Photos and videos",
  audio: "Audio",
  files: "Files",
  model: "Model",
};

/** Matches `AUTH_MODES`. */
export type DiscoveryAuthMode = "public" | "optional-token" | "required-token";

/**
 * Matches `DISCOVERY_ACQUIRABLE_FORMATS`. A strict subset of the Data Catalog's
 * `DatasetFormat`: `shp` needs sibling files and `bundle` is a node output, so
 * neither is acquirable from a portal.
 */
export const DISCOVERY_ACQUIRABLE_FORMATS = [
  "csv",
  "geojson",
  "json",
  "parquet",
  "geotiff",
] as const;
export type DiscoveryAcquirableFormat = (typeof DISCOVERY_ACQUIRABLE_FORMATS)[number];

/** What a source's rows add as: a portal's formats, and a storage source's
 *  table formats and `collection`. */
export type DiscoverySourceFormat = DiscoveryAcquirableFormat | "shp" | "gpkg" | "pbf" | "jsonl" | "collection";

export const DISCOVERY_PROVIDER_LABEL: Record<DiscoveryProviderType, string> = {
  socrata: "Socrata",
  ckan: "CKAN",
  arcgis: "ArcGIS",
  wfs: "OGC WFS",
  direct: "Direct URL",
  folder: "Folder",
  s3: "S3 bucket",
  huggingface: "Hugging Face",
  "autark-osm": "OpenStreetMap (Autark)",
  mapillary: "Mapillary",
  "google-streetview": "Google Street View",
  overture: "Overture Maps",
  request: "Endpoint",
  "huggingface-models": "Hugging Face models",
};

export const DISCOVERY_AUTH_LABEL: Record<DiscoveryAuthMode, string> = {
  public: "Public",
  "optional-token": "Token optional",
  "required-token": "Token required",
};

export interface DiscoverySourceAuth {
  mode: DiscoveryAuthMode;
  /** True only for `required-token`: this source cannot be used without one. */
  required: boolean;
  usesToken: boolean;
  /** The secret id of the key this source sends, never a value. Null when public. */
  secretId: string | null;
  /** Whether a key will be sent: this account's, or the one this Curio supplies. */
  present: boolean;
  helpUrl: string | null;
}

/** One key the sources' manifests declare, as API Settings lists it
 *  (`GET /api/discovery/keys`). */
export interface DiscoveryKeyRow {
  /** The manifests' `auth.secretId`, which `PATCH /api/auth/me` saves the key
   *  under (`source_keys`). */
  slot: string;
  label: string;
  helpUrl: string | null;
  placeholder: string | null;
  note: string | null;
  /** This account saved one. */
  present: boolean;
  /** The deployment supplies one everybody gets. */
  inherited: boolean;
  /** The sources on this Curio that send it. */
  sources: { name: string; dirName: string }[];
}

export interface DiscoveryKeysResponse {
  keys: DiscoveryKeyRow[];
}

export interface DiscoverySourceCapabilities {
  search: boolean;
  describe: boolean;
  download: boolean;
  formats: DiscoverySourceFormat[];
  maxDownloadBytes: number;
}

/** One resource a storage manifest declares, before any scan. */
/** The type of one declared parameter: what its field asks for. */
export type DiscoveryParameterType =
  | "area"
  | "dateRange"
  | "choice"
  | "number"
  | "integer"
  | "boolean"
  | "text"
  | "url"
  | "tags";

/** One question a source asks before an add (`domain/parameters.py`). */
export interface DiscoveryParameter {
  id: string;
  type: DiscoveryParameterType;
  label: string;
  description: string;
  required: boolean;
  default?: unknown;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
  minDate?: string;
  maxDate?: string;
  options?: { value: string; label: string }[];
  multiple?: boolean;
  /** area: `box` is [west, south, east, north]; `names` is named OSM areas. */
  accepts?: ("box" | "names")[];
  maxAreaKm2?: number;
  /** tags: OpenStreetMap keys the field suggests. */
  suggestions?: string[];
}

/** One answer of the place search: its box, and its own OSM name. */
export interface DiscoveryPlace {
  name: string;
  label: string;
  /** [west, south, east, north], WGS84. */
  box: number[];
  kind: string;
  /** An administrative boundary, which is what a named area must be. */
  boundary: boolean;
}

export interface DiscoveryPlacesResponse {
  places: DiscoveryPlace[];
}

/** An area answer: a WGS84 box, or named OpenStreetMap areas. */
export type DiscoveryAreaValue =
  | { box: [number, number, number, number]; label?: string }
  | { names: { geocodeArea: string; areas: string[] } };

export interface DiscoveryDeclaredResource {
  resourceId: string;
  name: string;
  description: string;
  kind: DiscoveryResourceKind;
  /** What lands in the Data Catalog: a table's file format, or `collection`. */
  format: string;
  /** A table's file format; null for a collection. */
  fileFormat: string | null;
  path: string;
  datasets: string;
  splitBy: string[];
  fields: { name: string; type: string }[];
  /** What an add of it asks: the source's parameters, with its own over them. */
  parameters?: DiscoveryParameter[];
}

export interface DiscoverySourceRow {
  sourceId: string;
  /** The versioned coordinate, `<sourceId>@<major>`. This is the route param. */
  dirName: string;
  name: string;
  version: string;
  description: string;
  publisher: string;
  homepage: string | null;
  license: string;
  tags: string[];
  /** Null when the source ships no icon, or its file is missing or oversized.
   *  The UI renders the shared source glyph for a null. */
  iconUrl: string | null;
  provider: DiscoveryProviderType;
  baseUrl: string;
  auth: DiscoverySourceAuth;
  capabilities: DiscoverySourceCapabilities;
  kind: DiscoverySourceKind;
  /** A storage source's declared resources; empty for a portal. */
  resources: DiscoveryDeclaredResource[];
  /** What an add asks, for every resource of the source. */
  parameters?: DiscoveryParameter[];
  createdAt: string | null;
  updatedAt: string | null;
}

export interface DiscoveryCatalogFacets {
  provider: Record<string, number>;
  auth: Record<string, number>;
}

export interface DiscoveryCatalogResponse {
  sources: DiscoverySourceRow[];
  facets: DiscoveryCatalogFacets;
}

export interface DiscoveryCatalogQuery {
  q?: string;
  provider?: DiscoveryProviderType | "";
  auth?: DiscoveryAuthMode | "";
}

export function isStorageSource(source: Pick<DiscoverySourceRow, "kind">): boolean {
  return source.kind === "storage";
}

export function isServiceSource(source: Pick<DiscoverySourceRow, "kind">): boolean {
  return source.kind === "service";
}

/** A service source of endpoints: an add downloads nothing, and a node
 *  downloads the map tiles it reads. */
export function isEndpointSource(source: Pick<DiscoverySourceRow, "provider">): boolean {
  return source.provider === "request";
}

export function isModelSource(source: Pick<DiscoverySourceRow, "kind">): boolean {
  return source.kind === "model";
}

/** What a source's rows are, as its card and its details say it. */
export function sourceFormatLabels(source: Pick<DiscoverySourceRow, "provider" | "capabilities">): string[] {
  return isEndpointSource(source) ? ["MAP TILES"] : source.capabilities.formats.map((f) => f.toUpperCase());
}

/** What the buttons and the menu row that open a source's page say. */
export function browseSourceLabel(source: DiscoverySourceRow): string {
  if (isLinkSource(source)) return "Add by link";
  return isEndpointSource(source) ? "Browse endpoints" : "Browse datasets";
}

/**
 * What a row's Download sends. A portal's dataset takes the row's name, or it
 * would land named after the remote file ("ijzp-q8t2.csv" rather than
 * "Crimes - 2001 to Present"). A service's is named after the place it covers
 * ("Parks, Golf (Illinois)") unless the person typed a name.
 */
export function downloadBody(
  source: Pick<DiscoverySourceRow, "kind"> | undefined,
  row: { name: string },
  format: string,
  parameters?: Record<string, unknown>,
  title?: string,
): DiscoveryAcquireBody {
  const service = source ? isServiceSource(source) : false;
  const name = title?.trim() || (service ? undefined : row.name);
  return {
    format,
    ...(name ? { title: name } : {}),
    ...(parameters ? { parameters } : {}),
  };
}

/** The declared resource a storage row belongs to. A row's id is the
 *  resource's, or `<resource>@<field>=<value>` for one split value, or
 *  `<resource>/<relpath>` for one file. */
export function declaredResourceFor(
  source: Pick<DiscoverySourceRow, "resources">,
  resourceId: string,
): DiscoveryDeclaredResource | undefined {
  const head = resourceId.split(/[@/]/, 1)[0];
  return (source.resources ?? []).find((r) => r.resourceId === head);
}

/** A source you can actually search. Narrower than `capabilities.search`
 *  alone, because a required token you do not hold also rules it out. */
export function isSearchable(source: DiscoverySourceRow): boolean {
  if (!source.capabilities.search) return false;
  return !source.auth.required || source.auth.present;
}

/** Why a source cannot be searched, phrased for a user. Null when it can. */
/** A source with nothing to search, whose page adds a file by its link. */
export function isLinkSource(source: DiscoverySourceRow): boolean {
  return source.provider === "direct";
}

export function unsearchableReason(source: DiscoverySourceRow): string | null {
  if (isLinkSource(source)) {
    return `${source.name} has nothing to browse: it adds a file by its link.`;
  }
  if (!source.capabilities.search) {
    return `${source.name} has nothing to browse.`;
  }
  if (source.auth.required && !source.auth.present) {
    return `${source.name} needs a token before it can be searched.`;
  }
  return null;
}


// ── Live search ────────────────────────────────────────────────────────────

/** Why one portal's leg of a federated search did not return rows.
 *  Mirrors `LEG_STATUSES` in `discovery/application/browse.py`. */
export type DiscoveryLegStatus =
  | "ok"
  | "failed"
  | "refused"
  | "rate-limited"
  | "unsupported"
  | "needs-token"
  | "scanning";

export interface DiscoverySearchLeg {
  sourceId: string;
  status: DiscoveryLegStatus;
  /** Present on anything but `ok`. Written for a user, not a log. */
  detail?: string;
  count?: number;
  /** A storage source whose scan failed, while the scan started again after
   *  it runs: the line reads `failed`, with that scan's words. */
  rescanning?: boolean;
}

/** What a storage row's files took for one path field: every value when
 *  there are few, the range otherwise. */
export interface DiscoveryFieldValues {
  name: string;
  type: string;
  distinct: number;
  values?: string[];
  min?: string;
  max?: string;
}

export interface DiscoveryResource {
  sourceId: string;
  sourceName: string;
  resourceId: string;
  name: string;
  description: string;
  publisher: string;
  /** A portal's downloadable formats, or what a storage row adds as
   *  (`collection`, `parquet`, `csv`...). */
  formats: string[];
  updatedAt: string | null;
  landingUrl: string | null;
  sizeHint: number | null;
  acquirable: boolean;
  /** Why the row cannot be added or downloaded, in the words its add would
   *  fail with; null when it can. */
  unavailableReason?: string | null;
  /** Set when this account already downloaded this resource, so the row links
   *  to the dataset instead of offering a second copy. */
  alreadyHeldDatasetId: string | null;
  /** A model row's twin: the Model Catalog model this account added from it. */
  alreadyHeldModelId?: string | null;
  /** The datasets held from this row, by format. Holding the CSV is not
   *  holding the GeoJSON. */
  heldFormats?: Record<string, string>;
  /** What an add of this row asks, such as an area. */
  parameters?: DiscoveryParameter[];
  /** Storage rows only, null for a portal's. */
  kind?: DiscoveryResourceKind | null;
  fileCount?: number | null;
  fieldValues?: DiscoveryFieldValues[];
  /** Relpaths of the row's first files, whose thumbnails the row shows. */
  samples?: string[];
}

export interface DiscoveryResourceField {
  name: string;
  type: string | null;
  description: string;
}

export interface DiscoveryResourceDetail extends DiscoveryResource {
  fields: DiscoveryResourceField[];
  license: string;
  /** Provider-specific extras, e.g. a WFS layer's crs and bbox. */
  extra: Record<string, string | number | boolean | unknown[]>;
}

export interface DiscoverySearchResponse {
  resources: DiscoveryResource[];
  sources: DiscoverySearchLeg[];
  nextCursor: string | null;
  totalHint: number | null;
  truncated: boolean;
  /** Storage sources: what a listing cut short says of the limits it met. */
  cutShort?: string | null;
  /** Storage sources: files under the source that no resource declares. */
  unmatched?: number;
  scannedAt?: string | null;
}

/** One file of a storage row, from its Files list. */
export interface DiscoveryStorageFile {
  /** Its position in the row, which its thumbnail is addressed by. */
  index: number;
  relpath: string;
  size: number;
  updatedAt: string | null;
  values: Record<string, string>;
}

export interface DiscoveryStorageFilesPage {
  files: DiscoveryStorageFile[];
  total: number;
  offset: number;
  /** True for a collection row, whose files have thumbnails. */
  previews: boolean;
}

/** How a storage row is narrowed when it is added: the values to keep per
 *  field, or an inclusive range. */
export type DiscoveryFieldFilter = string[] | { min: string; max: string };

export interface DiscoveryAcquireBody {
  format?: string;
  title?: string;
  refresh?: boolean;
  filters?: Record<string, DiscoveryFieldFilter>;
  files?: string[];
  /** The answers to what the resource declares, such as an area. */
  parameters?: Record<string, unknown>;
}

/** Where a collection's files are, from `GET /collections/<id>`. */
export interface DiscoveryCollectionStatus {
  datasetId: string;
  provider: DiscoveryProviderType;
  /** A folder on this machine, or a bucket read in place: every file is
   *  readable as it is. */
  local: boolean;
  fileCount: number;
  totalBytes: number;
  cachedFiles: number;
  cachedBytes: number;
  /** Its bucket is read in place, through this deployment's mount of it:
   *  nothing to cache. */
  readInPlace?: boolean;
  /** The host of a bucket read in place, mounted or down. */
  bucketHost?: string | null;
  /** Why a bucket read in place cannot be read now. */
  mountProblem?: string | null;
  samples: { fileId: string; name: string; kind: string }[];
  /** A photo of map tiles alone: the address a map asks its service at,
   *  whose blanks the map fills in for each tile. Null when its source has
   *  the photo no more. */
  mapAddress?: string | null;
  /** A photo of map tiles alone: how many of its tiles are here, whoever's
   *  runs brought them, and their bytes. Null when its source has the photo no
   *  more. */
  tilesHere?: { count: number; bytes: number } | null;
  /** Your Cache files job for it while one runs: a panel opened or reloaded
   *  meanwhile follows it. One runs at a time for a collection. */
  cacheJob?: DiscoveryAcquireJob | null;
}

export interface DiscoverySearchQuery {
  q: string;
  format?: DiscoveryAcquirableFormat | "";
  limit?: number;
  cursor?: string;
  /** Narrow a federated search to one provider family. */
  provider?: DiscoveryProviderType | "";
  /** Narrow a federated search to the sources with this access, as the roster is. */
  auth?: DiscoveryAuthMode | "";
}

/** The legs worth telling the user about: everything that is not a plain `ok`,
 *  and not the "this source has nothing to browse" that a link-only source
 *  reports every single time and which is not news. */
export function notableLegs(legs: DiscoverySearchLeg[]): DiscoverySearchLeg[] {
  return legs.filter(
    (leg) => leg.status !== "ok" && leg.status !== "unsupported" && leg.status !== "scanning"
  );
}

function namesOf(legs: DiscoverySearchLeg[], nameOf: (sourceId: string) => string): string {
  const names = legs.map((leg) => nameOf(leg.sourceId) || leg.sourceId);
  return names.length === 1
    ? names[0]
    : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** One line naming the portals that did not answer. Null when all did. */
export function partialFailureMessage(
  legs: DiscoverySearchLeg[],
  nameOf: (sourceId: string) => string
): string | null {
  const notable = notableLegs(legs);
  if (notable.length === 0) return null;
  return `${namesOf(notable, nameOf)} did not answer. Showing what the other portals returned.`;
}

/** One line naming the storage sources still being scanned, whose rows join
 *  the results when they are. Null when none is. */
export function scanningMessage(
  legs: DiscoverySearchLeg[],
  nameOf: (sourceId: string) => string
): string | null {
  const scanning = legs.filter((leg) => leg.status === "scanning");
  if (scanning.length === 0) return null;
  const names = namesOf(scanning, nameOf);
  return scanning.length === 1
    ? `${names} is still being scanned; its rows appear here when it is done.`
    : `${names} are still being scanned; their rows appear here when they are done.`;
}


// ── Acquisition ────────────────────────────────────────────────────────────

export type DiscoveryJobStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "refused"
  | "cancelled";

export const DISCOVERY_JOB_TERMINAL: readonly DiscoveryJobStatus[] = [
  "completed",
  "failed",
  "refused",
  "cancelled",
];

export function isTerminal(status: DiscoveryJobStatus): boolean {
  return DISCOVERY_JOB_TERMINAL.includes(status);
}

export interface DiscoveryAcquireJob {
  jobId: string;
  status: DiscoveryJobStatus;
  bytesRead: number;
  /** From the portal's Content-Length when it sent one. Null means the bar is
   *  indeterminate - plenty of portals stream without declaring a length. */
  totalBytes: number | null;
  stageMessage: string;
  error: string | null;
  datasetId: string | null;
  dataset: Record<string, unknown> | null;
  /** A model source's add: the Model Catalog model, in place of a dataset. */
  model?: { id: string; name?: string; [key: string]: unknown } | null;
  /** What installing that model's libraries reported. */
  dependencies?: { importErrors?: Record<string, string>; dependencyError?: string } | null;
  alreadyPresent: boolean;
  unchanged: boolean;
  /** What a completed job left out, which its toast says after its sentence
   *  (`landedToast`), such as the images an image job could not fetch, "1
   *  could not be fetched" (`test_mapillary.py`), or the layers of a file
   *  that could not be read
   *  (`test_a_layer_that_cannot_be_read_is_named_and_adding_the_row_again_reads_the_file_again`). */
  note?: string | null;
  sourceId: string;
  resourceId: string;
  /** Files done and in all, when the work is counted in files. */
  itemsDone?: number;
  itemsTotal?: number | null;
}

/** What `POST .../acquire` answers: either a job to poll, or the dataset you
 *  already had - in which case no portal was contacted at all. */
export interface DiscoveryAcquireStart extends Partial<DiscoveryAcquireJob> {
  dataset?: Record<string, unknown> | null;
  alreadyPresent?: boolean;
}

/** 0..1, or null when the total is unknown. Files when the job counts
 *  files, bytes otherwise. */
export function jobProgress(job: DiscoveryAcquireJob): number | null {
  if (job.itemsTotal && job.itemsTotal > 0) {
    return Math.min(1, (job.itemsDone ?? 0) / job.itemsTotal);
  }
  if (!job.totalBytes || job.totalBytes <= 0) return null;
  return Math.min(1, job.bytesRead / job.totalBytes);
}

/** The progress label: files done, bytes read, or the stage. */
export function jobProgressLabel(job: DiscoveryAcquireJob): string {
  if (job.itemsTotal && job.itemsTotal > 0) {
    return `${(job.itemsDone ?? 0).toLocaleString()} of ${job.itemsTotal.toLocaleString()} files`;
  }
  return job.bytesRead > 0 ? formatBytes(job.bytesRead) : job.stageMessage;
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}
