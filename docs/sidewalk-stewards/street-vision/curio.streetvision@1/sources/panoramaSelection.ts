import { validPoint, type Point } from './panoramaContract';

/**
 * Curio's Autark selection carries selected rows or keyed properties.
 * Offer an explicit lookup only for one unambiguous WGS84 position.
 * No midpoint guesses from row indices, tiles, polygons or brushes.
 */
export function selectedMapPoint(interactions: unknown, mapId?: string): Point | null {
  if (!Array.isArray(interactions)) return null;
  const selections = interactions.flatMap(entry => {
    if (mapId && entry?.nodeId && entry.nodeId !== mapId) return [];
    return Object.entries(entry?.details ?? {}).flatMap(([key, value]) => {
      if (!/^autk_selection(?:@.+|#[0-9]+)?$/.test(key) || !value || typeof value !== 'object') return [];
      const detail = value as {priority?: number; data?: unknown};
      return [{data: detail.data, priority: detail.priority ?? 0, sender: Number(entry.priority ?? 0)}];
    });
  });
  if (!selections.length) return null;
  const sender = Math.max(...selections.map(item => item.sender));
  const recent = selections.filter(item => item.sender === sender);
  const priority = Math.max(...recent.map(item => item.priority));
  const active = recent.filter(item => item.priority === priority);
  if (active.length !== 1 || !Array.isArray(active[0].data) || active[0].data.length !== 1) return null;
  const row = active[0].data[0];
  const point = [row?.longitude, row?.latitude];
  return validPoint(point) ? point : null;
}
