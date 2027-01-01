/**
 * The short lines a node's summary says of it while the canvas is zoomed out:
 * its first settings and what it gives, or, of a node that loads data, what it
 * loads (`loadedByNode`).
 */
import {
  SOURCE_KIND_LABELS,
  detectLoaderProfile,
  loaderTitle,
  type LoaderDatasetInfo,
  type LoaderProfile,
} from "../services/datasetCatalog/loaderProfile";
import { datasetWidgetBindings, datasetWidgetReadBy } from "./widgets/datasetWidgets";
import { effectiveValue, isPicked, normalizeWidgets, type LocationValue, type WidgetDef } from "./widgets/widgetModel";

/** How many settings a summary has room for. */
const SETTINGS_SHOWN = 2;

/** A widget's value as words, or "" when it holds none a line can say. */
function valueWords(widget: WidgetDef): string {
  const value = effectiveValue(widget);
  const units = widget.options?.units;
  const measured = (text: string) => (units ? `${text}${units === "%" ? "" : " "}${units}` : text);
  if (widget.type === "file" || widget.type === "dataset" || value === null || value === undefined) return "";
  if (typeof value === "boolean") return value ? "On" : "Off";
  if (typeof value === "number") return measured(String(value));
  if (typeof value === "string") return widget.type === "datetime" ? value.replace("T", " ") : value.trim();
  if (Array.isArray(value)) {
    return widget.type === "range" && value.length === 2 ? measured(value.join(" to ")) : value.join(", ");
  }
  const { lat, lon } = value as LocationValue;
  return Number.isFinite(lat) && Number.isFinite(lon) ? `${lat}, ${lon}` : "";
}

/** The first settings of a node's *widgets* that hold a value: "Minimum area: 500 m²". */
export function settingFacts(widgets: unknown): string[] {
  return normalizeWidgets(widgets)
    .map((widget) => [widget.label || widget.name, valueWords(widget)])
    .filter(([, value]) => value !== "")
    .slice(0, SETTINGS_SHOWN)
    .map(([label, value]) => `${label}: ${value}`);
}

const GIVES: Record<string, string> = {
  dataframe: "Gives a table",
  geodataframe: "Gives a geo table",
  raster: "Gives a raster",
  dict: "Gives JSON",
  list: "Gives JSON",
};

/** What a node whose result is of *dataType* gives, or null when that says nothing. */
export function givesFact(dataType: string | null | undefined): string | null {
  return GIVES[String(dataType ?? "").toLowerCase()] ?? null;
}

/**
 * What a node that loads data loads: the dataset its Data box holds, else what
 * its *code* reads. A box that holds none loads nothing yet.
 */
export function loadedByNode(
  data: { widgets?: unknown; datasetWidgets?: unknown },
  code: string | undefined,
  known: {
    dataset: (id: string) => LoaderDatasetInfo | undefined;
    /** The `dataType` of its last result. */
    ran?: string | null;
    /** The types its template says it gives. */
    gives?: readonly string[];
  },
): LoaderProfile {
  const evidence = { lookupDataset: known.dataset, runDataType: known.ran, portTypes: known.gives };
  const box = datasetWidgetReadBy(data.widgets, code);
  if (!box || isPicked(box)) return detectLoaderProfile(code, evidence);
  const id = effectiveValue(box);
  if (typeof id !== "string" || id === "") return { dataType: "unknown", sources: [], extraTypes: 0 };
  const bound = Object.values(datasetWidgetBindings(data)).find((one) => one.id === id);
  const lookupDataset = (asked: string): LoaderDatasetInfo | undefined =>
    known.dataset(asked)
    ?? (bound && { title: bound.title, format: (bound.format || undefined) as LoaderDatasetInfo["format"] });
  // Its loader line, as a run writes it.
  return detectLoaderProfile(`curio_load_data(${JSON.stringify(id)})`, { ...evidence, lookupDataset });
}

/** What a loader's summary says of what it loads. */
export function loadedFacts(loaded: LoaderProfile): string[] {
  const [first, ...more] = loaded.sources;
  if (!first) return ["No data chosen"];
  const where = SOURCE_KIND_LABELS[first.kind];
  return [`${loaderTitle(first)}${more.length > 0 ? ` +${more.length}` : ""}`, ...(where ? [where] : [])];
}
