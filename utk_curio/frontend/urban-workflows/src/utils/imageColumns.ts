/**
 * Which columns of a frame hold images, and how to turn one cell into an
 * <img> source.
 *
 * Simple View used to answer the first question with `input.data.image_id`,
 * which is a DataFrame *column map* - so a GeoDataFrame, whose columns live at
 * `data.features[i].properties`, could never reach image mode, and a column of
 * image URLs had no path at all. Three separate docs described three different
 * rules (see `docs/ARCHITECTURE.md` and the note in `simpleVisBehavior`); this
 * module is the one rule they now all point at.
 *
 * The rule, in order:
 *
 *   1. If any RECOGNIZED_COLUMNS name is present and holds image-like values,
 *      those are the image columns and nothing else is considered. A
 *      `thumbnail` column stands in for `image_url` when both are present.
 *   2. Otherwise sniff every column's values.
 *
 * That is what a view shows until a column is picked in it: any column either
 * step finds images in may be, `image_url` too (`everyImageColumn`).
 *
 * Bare base64 is only honoured in step 1. A column of long hex ids passes any
 * base64 charset test, so sniffing for it would turn ordinary id columns into
 * broken image grids; a caller who really has base64 names the column.
 * Likewise step 2 requires a recognisable image extension on http(s) URLs,
 * while step 1 does not - Street View's `image_url` is a query-string API call
 * with no extension, and it reaches us under a recognized name.
 *
 * The recognized names, the extensions and the threshold are
 * `contracts/visDefaults.json`, which the backend reads too and the agents'
 * shared preamble states.
 *
 * Pure and React-free so it can be tested directly.
 */

import visDefaults from '../contracts/visDefaults.json';
import { isCuriosMediaPath } from './collectionMedia';

export type FrameRow = Record<string, unknown>;

/** Names checked first, in this order. */
export const RECOGNIZED_COLUMNS: readonly string[] = visDefaults.imageColumns;

/** Fraction of a column's non-null cells that must look like images. */
const MATCH_THRESHOLD = visDefaults.imageMatchThreshold;

/** Long enough that ordinary words and short ids cannot qualify. */
const MIN_BASE64_LENGTH = 64;

const BASE64_RE = /^[A-Za-z0-9+/\s]+={0,2}$/;
const IMAGE_EXTENSION_RE = new RegExp(`\\.(${visDefaults.imageExtensions.join('|')})(\\?|#|$)`, 'i');

/**
 * How a single cell can become an `<img>` source.
 *
 * `authed` is the interesting one: a path of Curio's media routes
 * (`isCuriosMediaPath`) is served by Curio's own backend, which resolves
 * WHICH user is asking from the bearer token. A bare `<img src>` cannot send
 * that header, so those have to be fetched and handed to the DOM as an object
 * URL instead. Any other `/api/` path is not an image Simple View draws: the
 * viewer's sign-in goes with Curio's media routes alone.
 */
export type ImageSource =
  | { kind: 'direct'; src: string }
  | { kind: 'authed'; path: string };

function isBareBase64(value: string): boolean {
  return value.length >= MIN_BASE64_LENGTH && BASE64_RE.test(value);
}

/**
 * Resolve one cell, or null when it is not an image.
 *
 * `allowBase64` is false while sniffing unnamed columns; see the module note.
 */
export function resolveImageSource(
  value: unknown,
  { allowBase64 = true, requireExtension = false } = {},
): ImageSource | null {
  if (typeof value !== 'string') return null;
  const raw = value.trim();
  if (!raw) return null;

  if (raw.startsWith('data:image/')) return { kind: 'direct', src: raw };
  if (raw.startsWith('/api/')) return isCuriosMediaPath(raw) ? { kind: 'authed', path: raw } : null;
  if (/^https?:\/\//i.test(raw)) {
    if (requireExtension && !IMAGE_EXTENSION_RE.test(raw)) return null;
    return { kind: 'direct', src: raw };
  }
  if (allowBase64 && isBareBase64(raw)) {
    // The historical `image_content` contract: raw PNG bytes, no data: prefix.
    return { kind: 'direct', src: `data:image/png;base64,${raw}` };
  }
  return null;
}

/**
 * Every image in one cell.
 *
 * A cell usually holds one image, but `parseOutput` serialises a DataFrame
 * whose cells are numpy arrays as a list per row (see
 * `test_image_serialization.py`), and Simple View has always flattened that
 * into several pictures. A card renders them together.
 */
export function resolveImageSources(
  value: unknown,
  opts: { allowBase64?: boolean; requireExtension?: boolean } = {},
): ImageSource[] {
  if (Array.isArray(value)) {
    return value
      .map((item) => resolveImageSource(item, opts))
      .filter((s): s is ImageSource => s != null);
  }
  const single = resolveImageSource(value, opts);
  return single ? [single] : [];
}

function columnHoldsImages(
  rows: readonly FrameRow[],
  column: string,
  opts: { allowBase64: boolean; requireExtension: boolean },
): boolean {
  let present = 0;
  let matched = 0;
  for (const row of rows) {
    const value = row?.[column];
    if (value == null || value === '') continue;
    if (Array.isArray(value) && value.length === 0) continue;
    present += 1;
    if (resolveImageSources(value, opts).length > 0) matched += 1;
  }
  if (present === 0) return false;
  return matched / present >= MATCH_THRESHOLD;
}

/** Column names of *rows*, taken from the union so a holey frame still works. */
function columnsOf(rows: readonly FrameRow[]): string[] {
  const seen = new Set<string>();
  for (const row of rows) {
    if (row && typeof row === 'object') {
      for (const key of Object.keys(row)) seen.add(key);
    }
  }
  return Array.from(seen);
}

/** The recognized names among *columns* that hold images (step 1). */
const recognizedImageColumns = (rows: readonly FrameRow[], columns: string[]): string[] =>
  RECOGNIZED_COLUMNS.filter(
    (name) =>
      columns.includes(name) &&
      columnHoldsImages(rows, name, { allowBase64: true, requireExtension: false }),
  );

/** The columns of *columns* whose values are images, whatever their names (step 2). */
const sniffedImageColumns = (rows: readonly FrameRow[], columns: string[]): string[] =>
  columns.filter((name) => columnHoldsImages(rows, name, { allowBase64: false, requireExtension: true }));

/**
 * Every column of *rows* that holds images, by either step, the recognized
 * names first: what a person or an agent may pick one of, an `image_url`
 * beside its `thumbnail` too.
 */
export function everyImageColumn(rows: readonly FrameRow[]): string[] {
  const columns = columnsOf(rows);
  return Array.from(new Set([...recognizedImageColumns(rows, columns), ...sniffedImageColumns(rows, columns)]));
}

/**
 * The image columns of *rows* a view shows until one is picked, in display
 * order. Empty means "render a table", which is exactly what Simple View did
 * before this existed.
 */
export function resolveImageColumns(rows: readonly FrameRow[]): string[] {
  if (!Array.isArray(rows) || rows.length === 0) return [];
  const columns = columnsOf(rows);

  const recognized = recognizedImageColumns(rows, columns);
  // A `thumbnail` is the small view of the row's `image_url`, as a
  // collection's rows carry both: drawing the two would show every file twice
  // and fetch each one at full size.
  if (recognized.includes('thumbnail')) {
    return recognized.filter((name) => name !== 'image_url');
  }
  return recognized.length > 0 ? recognized : sniffedImageColumns(rows, columns);
}
