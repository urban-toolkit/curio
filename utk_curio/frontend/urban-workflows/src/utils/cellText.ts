/**
 * What a preview table shows for one value.
 *
 * Rows built in the browser (the Data Pool reads a GeoJSON FeatureCollection)
 * carry a property's dict, list or secondary geometry as an object, which
 * `String()` prints as "[object Object]". A geometry reads as WKT, as the
 * server's catalog preview writes it (`sandbox/util/tabular_preview._as_wkt`,
 * shapely's `.wkt`); any other object as JSON. A sentence wraps, and what a
 * cell cuts is in its tooltip (`cellShown`).
 */

const WKT_TAG: Record<string, string> = {
  Point: "POINT",
  MultiPoint: "MULTIPOINT",
  LineString: "LINESTRING",
  MultiLineString: "MULTILINESTRING",
  Polygon: "POLYGON",
  MultiPolygon: "MULTIPOLYGON",
  GeometryCollection: "GEOMETRYCOLLECTION",
};

class NotAGeometry extends Error {}

function position(p: unknown): string {
  if (!Array.isArray(p) || p.length < 2 || !p.every((n) => typeof n === "number" && Number.isFinite(n))) {
    throw new NotAGeometry();
  }
  return p.join(" ");
}

const list = <T,>(items: unknown, each: (item: unknown) => T): T[] => {
  if (!Array.isArray(items)) throw new NotAGeometry();
  return items.map(each);
};

/** `(x y, x y)`: a line or a ring. */
const path = (ps: unknown) => `(${list(ps, position).join(", ")})`;

/** The first position of nested coordinate arrays, to tell 2D from 3D. */
function firstPosition(c: unknown): unknown[] | null {
  let cur: unknown = c;
  while (Array.isArray(cur) && Array.isArray(cur[0])) cur = cur[0];
  return Array.isArray(cur) && cur.length > 0 ? cur : null;
}

function body(type: string, c: unknown): string {
  switch (type) {
    case "Point":
      return `(${position(c)})`;
    case "LineString":
      return path(c);
    case "MultiPoint":
      return `(${list(c, (p) => `(${position(p)})`).join(", ")})`;
    case "Polygon":
    case "MultiLineString":
      return `(${list(c, path).join(", ")})`;
    case "MultiPolygon":
      return `(${list(c, (poly) => `(${list(poly, path).join(", ")})`).join(", ")})`;
    default:
      throw new NotAGeometry();
  }
}

/** A GeoJSON geometry as WKT, or null when `value` is not one. */
export function geojsonToWkt(value: unknown): string | null {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return null;
  const g = value as { type?: unknown; coordinates?: unknown; geometries?: unknown };
  const tag = typeof g.type === "string" ? WKT_TAG[g.type] : undefined;
  if (!tag) return null;
  try {
    if (g.type === "GeometryCollection") {
      const parts = list(g.geometries, (part) => {
        const wkt = geojsonToWkt(part);
        if (wkt === null) throw new NotAGeometry();
        return wkt;
      });
      return parts.length ? `${tag} (${parts.join(", ")})` : `${tag} EMPTY`;
    }
    if (!Array.isArray(g.coordinates)) return null;
    if (g.coordinates.length === 0) return `${tag} EMPTY`;
    const first = firstPosition(g.coordinates);
    const z = first && first.length >= 3 ? " Z" : "";
    return `${tag}${z} ${body(g.type as string, g.coordinates)}`;
  } catch (err) {
    if (err instanceof NotAGeometry) return null;
    throw err;
  }
}

/** `value` as text (null and undefined are the caller's). */
export function cellText(value: unknown): string {
  if (value !== null && typeof value === "object") {
    const wkt = geojsonToWkt(value);
    if (wkt !== null) return wkt;
    try {
      const json = JSON.stringify(value);
      if (json !== undefined) return json;
    } catch {
      // A circular structure has no JSON; String() still says something.
    }
  }
  return String(value);
}

/** The longest text a cell shows on one line, whatever it is: a date with its time, an id, a number. */
export const CELL_LINE = 40;
/** The longest sentence a cell shows, over about three lines. */
export const CELL_WORDS = 120;
/** How much a cell shows of a longer value that is no sentence. */
export const CELL_START = 15;
/** The most of a value a cell's tooltip says: a shape's coordinates would fill the screen. */
export const CELL_TOOLTIP = 600;

/** What a table's cell shows for a value. */
export interface CellShown {
  text: string;
  /** Whether it is a sentence longer than a line, which wraps and reads from the left. */
  wraps: boolean;
  /** The value, when the cell shows only its start. */
  tooltip?: string;
}

/** Text that is data, not words: a shape as WKT, a list or a dict as JSON. */
const DATA = new RegExp(`^(?:${Object.values(WKT_TAG).join("|")})\\b|^[[{][^]*[\\]}]$`);

/** The first *most* characters of *text* and "…", for a sentence up to a word's end where one is near; *text* itself when it is no longer. */
function startOf(text: string, most: number, sentence: boolean): string {
  if (text.length <= most) return text;
  const start = text.slice(0, most);
  const space = sentence ? start.search(/\s\S*$/) : -1;
  // Half of a character that takes two stays out.
  return `${start.slice(0, space > most * 0.7 ? space : most).replace(/[\uD800-\uDBFF]$/, "").trimEnd()}…`;
}

/** Whether *value*, *text* as text, is words and no data. */
const isSentence = (value: unknown, text: string): boolean =>
  typeof value === "string" && /\s/.test(text.trim()) && !DATA.test(text.trim());

/** What the tooltip of a cell that shows only the start of *value* says: all of it, as far as a screen holds it. */
export function cellTooltip(value: unknown): string {
  const text = cellText(value);
  return startOf(text, CELL_TOOLTIP, isSentence(value, text));
}

/** What a table's cell shows for *value* (null and undefined are the caller's). */
export function cellShown(value: unknown): CellShown {
  const text = cellText(value);
  if (text.length <= CELL_LINE) return { text, wraps: false };
  const wraps = isSentence(value, text);
  const shown = startOf(text, wraps ? CELL_WORDS : CELL_START, wraps);
  return { text: shown, wraps, ...(shown === text ? {} : { tooltip: startOf(text, CELL_TOOLTIP, wraps) }) };
}
