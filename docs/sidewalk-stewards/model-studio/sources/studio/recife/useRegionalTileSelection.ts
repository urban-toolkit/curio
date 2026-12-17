import React from 'react';
import {projectionOf} from '../../../../../utk_curio/frontend/urban-workflows/src/utils/editFeatures/mapEditGeometry';
import binding from '../binding.json';
import {imageryTileAt} from '../tileBoundaries';
import {liveMapBridge} from './liveTileHighlights';

const covered = new Set(binding.coveredTiles);
const FOCUS_ATTRIBUTE = 'data-curio-imagery-focus';
const REPLACEMENT_GRACE_MS = 650;
const canvasId = (mapNodeId: string): string => `autk-grammar-map-${mapNodeId}`;

type RegionalTileView = {
  tileId: string | null;
  confirmedTileId: string | null;
};
const EMPTY_TILE_VIEW: RegionalTileView = {tileId: null, confirmedTileId: null};

type TileStats = {
  visible: boolean; zoom: number | null; truncated: boolean;
  readyTiles: number; selectedTiles: number;
};

/** Native Autark basemaps expose readiness via getTileStats. Wait for the
 * actual images, since a lower-resolution fallback may still be visible. */
function basemapTile(mapNodeId: string, zoom: number): string | null {
  const map = liveMapBridge(true)?.editMap(mapNodeId);
  if (!map?.canvas.isConnected || zoom !== 19) return null;
  const native = map as typeof map & {getTileStats?: (id: string) => TileStats | null};
  if (!native.getTileStats) return null;
  const tiles = native.layerManager.layers.filter(layer =>
    (layer.layerInfo as {typeLayer?: string}).typeLayer === 'tiles');
  if (tiles.length !== 1) return null;
  const stats = native.getTileStats(tiles[0].layerInfo.id);
  if (!stats?.visible || stats.zoom !== zoom || stats.truncated ||
      !stats.selectedTiles || stats.readyTiles !== stats.selectedTiles) return null;
  const view = projectionOf(map, true);
  if (!view) return null;
  const tile = imageryTileAt(view.toData(view.width / 2, view.height / 2));
  return tile && covered.has(tile) ? tile : null;
}

/** Read the native XYZ map's full-resolution center, independently of feature picks. */
export function regionalTileSelection(mapNodeId: string | undefined, zoom = 19): string | null {
  if (!mapNodeId || typeof document === 'undefined') return null;
  const focus = document.getElementById(canvasId(mapNodeId))?.getAttribute(FOCUS_ATTRIBUTE);
  if (focus == null) return basemapTile(mapNodeId, zoom);
  if (!focus?.startsWith('{')) return null;
  try {
    const {z, x, y} = JSON.parse(focus);
    const limit = 2 ** zoom;
    if (z === zoom && Number.isInteger(x) && x >= 0 && x < limit
      && Number.isInteger(y) && y >= 0 && y < limit) return `${x}_${y}`;
  } catch {
    // No active tile while the map is replacing its canvas.
  }
  return null;
}

/** Keep the last confirmed view for read-only previews during a native redraw. */
export function useRegionalTileView(mapNodeId: string | undefined, enabled: boolean, zoom = 19): RegionalTileView {
  const [focus, setFocus] = React.useState<{mapNodeId: string; zoom: number; view: RegionalTileView} | null>(null);
  React.useEffect(() => {
    if (!enabled || !mapNodeId) {
      setFocus(null);
      return;
    }
    let canvas: HTMLElement | null;
    let previous: RegionalTileView | undefined;
    let grace: ReturnType<typeof setTimeout> | undefined;
    const stage = (tileId: string | null, confirmedTileId: string | null) => {
      if (grace !== undefined) clearTimeout(grace);
      grace = undefined;
      if (previous && tileId === previous.tileId && confirmedTileId === previous.confirmedTileId) return;
      previous = {tileId, confirmedTileId};
      setFocus({mapNodeId, zoom, view: previous});
    };
    const update = () => {
      canvas = document.getElementById(canvasId(mapNodeId));
      const tileId = regionalTileSelection(mapNodeId, zoom);
      if (tileId || !previous || canvas?.getAttribute(FOCUS_ATTRIBUTE) === 'unavailable') {
        stage(tileId, tileId);
        return;
      }
      // A native redraw replaces the canvas and reloads the same detail raster.
      // The previous display focus can settle briefly, but actions must use
      // regionalTileSelection() to confirm that a live tile is ready.
      if (previous.tileId && grace === undefined) {
        const {confirmedTileId} = previous;
        grace = setTimeout(() => stage(null, confirmedTileId), REPLACEMENT_GRACE_MS);
      }
    };
    const observer = new MutationObserver(records => {
      if (!canvas?.isConnected || records.some(record => record.target === canvas)) update();
    });
    observer.observe(document.body, {subtree: true, childList: true, attributes: true, attributeFilter: [FOCUS_ATTRIBUTE]});
    // WebGPU camera moves and tile arrivals do not mutate the DOM.
    const timer = window.setInterval(() => {
      if (!document.hidden && !canvas?.hasAttribute(FOCUS_ATTRIBUTE)) update();
    }, 200);
    update();
    return () => {
      window.clearInterval(timer);
      observer.disconnect();
      if (grace !== undefined) clearTimeout(grace);
    };
  }, [mapNodeId, enabled, zoom]);

  return enabled && focus && focus.mapNodeId === mapNodeId && focus.zoom === zoom ? focus.view : EMPTY_TILE_VIEW;
}

export function useRegionalTileSelection(mapNodeId: string | undefined, enabled: boolean, zoom = 19): string | null {
  return useRegionalTileView(mapNodeId, enabled, zoom).tileId;
}
