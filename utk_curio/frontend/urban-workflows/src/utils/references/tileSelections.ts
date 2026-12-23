/**
 * Map tiles as a selection: what a pick on a map's basemap holds, and what the
 * tiles another view, a tag or an agent names are on a map.
 *
 * Autark numbers a tile among those of its zoom, `y * 2 ** zoom + x`, and a
 * pick lists numbers. Curio names a tile by its `tile_id`: its zoom, its
 * column from the west and its row from the north, `19/134528/194864`, as
 * `curio_load_tiles` and every table of tiles do. So the tiles selected on a
 * map are a point selection over the field `tile_id`, which selection tags,
 * linked views and the saved dataflow hold as they hold any other. The select
 * says the zoom of its tiles (`tileZoom`), which tells it from a pick on a
 * layer's rows.
 *
 * A map selects tiles of one zoom, its basemap's `pickZoom`. An id of another
 * zoom is read as `curio_load_tiles` reads it: a coarser tile stands for all
 * its tiles, a finer one for the tile that holds it. This module and
 * `tiles_of_ids` in `utk_curio/common/tile_grid.py` both run the cases in
 * `tileSelections.cases.json`.
 */
import { VisInteractionType } from "../../constants";
import type { AutkSelect } from "../autkSelects";
import { matchSelections, objectRows, type IncomingSelection, type SelectDetail } from "../selectionMatch";
import { SELECTION_ID_CAP, type SelectionState } from "./selectionTags";

/** The field that names a tile. */
export const TILE_ID = "tile_id";

/** The finest zoom whose tiles autk-map selects. */
const FINEST_ZOOM = 26;

/** The most tiles autk-map holds selected on a map: handed more, it changes nothing. */
export const MOST_SELECTED_TILES = 2 ** 20;

/** A map tile: its zoom, its column from the west and its row from the north. */
export interface MapTile {
  z: number;
  x: number;
  y: number;
}

/** The select of the tiles picked on a map, all of one zoom. */
export type TileSelect = AutkSelect & { tileZoom: number };

const TILE_ID_FORM = /^(0|[1-9]\d?)\/(0|[1-9]\d{0,7})\/(0|[1-9]\d{0,7})$/;

/** The tile *id* names, or null when it names none. A tile has one id: no leading zero, no space. */
export function tileOfId(id: unknown): MapTile | null {
  const found = typeof id === "string" ? TILE_ID_FORM.exec(id) : null;
  if (!found) return null;
  const [z, x, y] = found.slice(1).map(Number);
  return z <= FINEST_ZOOM && x < 2 ** z && y < 2 ** z ? { z, x, y } : null;
}

/** The `tile_id` of the tile of *zoom* that Autark knows by *number*. */
export function tileIdOf(number: number, zoom: number): string {
  const columns = 2 ** zoom;
  return `${zoom}/${number % columns}/${Math.floor(number / columns)}`;
}

/**
 * The tiles of *zoom* that *ids* stand for, by Autark's numbers, each once and
 * in the numbers' order: row by row from the north, each row from the west.
 * What is no tile's id stands for none. They are counted before any is listed:
 * more than *most* come back as their count alone.
 */
export function tilesAt(
  ids: readonly unknown[],
  zoom: number,
  most: number = MOST_SELECTED_TILES,
): { count: number; numbers: number[] | null } {
  const named = new Map<string, MapTile>();
  for (const id of ids) {
    const tile = tileOfId(id);
    if (!tile) continue;
    const finer = 2 ** Math.max(0, tile.z - zoom);
    const held = { z: Math.min(tile.z, zoom), x: Math.floor(tile.x / finer), y: Math.floor(tile.y / finer) };
    named.set(`${held.z}/${held.x}/${held.y}`, held);
  }
  // Two of them share no tile of this zoom unless one holds the other.
  const zooms = [...new Set([...named.values()].map(({ z }) => z))];
  const blocks = [...named.values()].filter(({ z, x, y }) =>
    !zooms.some((up) => up < z && named.has(`${up}/${Math.floor(x / 2 ** (z - up))}/${Math.floor(y / 2 ** (z - up))}`)));
  const count = blocks.reduce((sum, { z }) => sum + 4 ** (zoom - z), 0);
  if (count > most) return { count, numbers: null };
  const columns = 2 ** zoom;
  const numbers: number[] = [];
  for (const { z, x, y } of blocks) {
    const side = 2 ** (zoom - z);
    for (let row = y * side; row < (y + 1) * side; row += 1) {
      for (let column = x * side; column < (x + 1) * side; column += 1) numbers.push(row * columns + column);
    }
  }
  return { count, numbers: numbers.sort((a, b) => a - b) };
}

/**
 * What a pick that leaves the tiles *numbers* of *zoom* selected holds: their
 * ids in the numbers' order, since autk-map lists them block by block and the
 * same tiles have to be the same selection. More than a tag takes come as
 * their count alone, with no id made. An empty one says its zoom too, so a tag
 * knows that no tile is selected.
 */
export function tileSelect(
  numbers: readonly number[],
  zoom: number,
): { type: VisInteractionType; data: Array<{ tile_id: string }>; count?: number; tileZoom: number } {
  if (numbers.length === 0) return { type: VisInteractionType.UNDETERMINED, data: [], tileZoom: zoom };
  if (numbers.length > SELECTION_ID_CAP) {
    return { type: VisInteractionType.POINT, data: [], count: numbers.length, tileZoom: zoom };
  }
  const data = [...numbers].sort((a, b) => a - b).map((number) => ({ [TILE_ID]: tileIdOf(number, zoom) }));
  return { type: VisInteractionType.POINT, data, tileZoom: zoom };
}

/** Whether *select* is one of map tiles, an empty one too. */
export function isTileSelect(select: unknown): select is TileSelect {
  return typeof (select as TileSelect | null | undefined)?.tileZoom === "number";
}

/** What a tag on `tile_id` holds of the tiles *select* picks: their ids, or how many there are when a tag takes no more. */
export function tileSelectState(select: TileSelect): SelectionState {
  if (select.count !== undefined) return { count: select.count };
  const picked: unknown[] = Array.isArray(select.data) ? select.data : [];
  return { ids: picked.map((tile) => (tile as Record<string, string>)[TILE_ID]) };
}

/** The values *select* names in the field `tile_id`: those of its points, or of a brush over the ids. */
function tileIdsIn(select: SelectDetail | undefined): unknown[] {
  if (select?.type === VisInteractionType.POINT && Array.isArray(select.data)) {
    return select.data.map((point: any) => point?.[TILE_ID]);
  }
  const brushed = select?.type === VisInteractionType.INTERVAL ? select.data?.[TILE_ID] : undefined;
  return Array.isArray(brushed) ? brushed : [];
}

/**
 * The ids of the tiles that the selections a map receives pick, each once: a
 * map's tiles have no rows to match, so the ids the selections name are the
 * rows here, resolved as every linked view resolves what it receives
 * (`matchSelections`). One that names rows by their position, or values of
 * another field, picks no tile.
 */
export function tileIdsPicked(selections: readonly IncomingSelection[]): string[] {
  const ids = new Set<string>();
  const told = selections.map((selection) => ({
    ...selection,
    details: Object.fromEntries(Object.entries(selection?.details ?? {}).map(([key, select]) => {
      for (const id of tileIdsIn(select)) if (tileOfId(id)) ids.add(id as string);
      const byPosition = select?.type === VisInteractionType.POINT && Array.isArray(select.data)
        && !select.data.some((point: unknown) => point !== null && typeof point === "object");
      return [key, byPosition ? { ...select, data: [] } : select];
    })),
  }));
  const named = [...ids];
  return matchSelections(told, objectRows(named.map((id) => ({ [TILE_ID]: id })))).map((index) => named[index]);
}
