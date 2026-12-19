import React from 'react';
import {useStore} from 'reactflow';
import pointOnFeature from '@turf/point-on-feature';
import {projectionOf} from '../../../../utk_curio/frontend/urban-workflows/src/utils/editFeatures/mapEditGeometry';
import {liveMapBridge} from './recife/liveTileHighlights';
import type {CoeditingCollection} from './recife/coeditingGeometry';
import {imageryTileAt} from './tileBoundaries';

const tileEvent = 'west-loop-active-tile';
const tilePattern = /^(?:19\/(\d+)\/(\d+)|(\d+)_(\d+))$/;
const gestureSlop = 5;

function canonicalTile(value: unknown): string | undefined {
  const match = typeof value === 'string' && value.match(tilePattern);
  if (!match) return;
  return `${Number(match[1] ?? match[3])}_${Number(match[2] ?? match[4])}`;
}

export function selectActiveTile(mapId: string, tileId: string) {
  window.dispatchEvent(new CustomEvent(tileEvent, {detail: {mapId, tileId}}));
}

type RowKey = Record<string, string | number>;
type Selection = {kind: string; layer: string; rows: RowKey[]; detail: object};
function nodeSelection(interactions: unknown, nodeId: string): Selection | undefined {
  if (!Array.isArray(interactions)) return;
  const event = interactions.find(item => item?.nodeId === nodeId && item.priority === 1);
  const detail = event?.details?.autk_selection;
  if (!detail || typeof detail.layerRef !== 'string' || !Array.isArray(detail.data)
    || !detail.data.every((row: unknown) => row !== null && typeof row === 'object' && !Array.isArray(row))) return;
  return {kind: detail.type, layer: detail.layerRef, rows: detail.data, detail};
}

function equalRow(left: RowKey, right: RowKey) {
  const entries = Object.entries(left);
  return entries.length === Object.keys(right).length && entries.every(([key, value]) => value === right[key]);
}

/** Use the recorded tile of a selected proposal or a point on a committed feature. */
function tileForFeature(layer: CoeditingCollection | undefined, row: RowKey, covered: ReadonlySet<string>) {
  const keys = Object.entries(row);
  if (!layer || !keys.length) return;
  const feature = layer.features.find(item => keys.every(([key, value]) => item.properties[key] === value));
  if (!feature) return;
  const assigned = canonicalTile(feature.properties.tile_id);
  if (assigned && covered.has(assigned)) return assigned;
  try {
    const point = pointOnFeature(feature as Parameters<typeof pointOnFeature>[0]).geometry.coordinates;
    return imageryTileAt([point[0], point[1]]);
  } catch { return; }
}

type ClientPoint = [number, number];
type MapPointer = PointerEvent & {__curioMapZoomCorrected?: boolean};

/** Match the coordinates Curio sends through its existing scaled-canvas correction. */
function clientPoint(event: MapPointer, canvas: HTMLCanvasElement): ClientPoint {
  const rect = canvas.getBoundingClientRect();
  return event.__curioMapZoomCorrected ? [
    rect.left + (event.clientX - rect.left) * rect.width / canvas.offsetWidth,
    rect.top + (event.clientY - rect.top) * rect.height / canvas.offsetHeight,
  ] : [event.clientX, event.clientY];
}

function tileAtPress(map: Parameters<typeof projectionOf>[0], [x, y]: ClientPoint) {
  const rect = map.canvas.getBoundingClientRect();
  if (!(rect.width > 0 && rect.height > 0)) return;
  const nx = (x - rect.left) / rect.width;
  const ny = (y - rect.top) / rect.height;
  if (nx < 0 || nx > 1 || ny < 0 || ny > 1 || map.camera.getWorldRayDirection(nx, 1 - ny)[2] >= 0) return;
  const projection = projectionOf(map, true);
  if (projection) return imageryTileAt(projection.toData(nx * projection.width, ny * projection.height));
}

/** Coordinate shared focus without changing the camera, tool state, or batch selections. */
export function useActiveTile(mapId: string | undefined, editorId: string, covered: ReadonlySet<string>,
  layers: ReadonlyMap<string, CoeditingCollection> | undefined, mapInteractions: unknown) {
  const bridge = liveMapBridge(true);
  const [tile, setTile] = React.useState<string>();
  const lastMapPick = React.useRef<Selection>();
  const lastMapDetail = React.useRef<object>();
  const seen = React.useRef(new WeakSet<object>());
  const editorSelection = useStore(store => mapId ? store.nodeInternals.get(mapId)?.data?.interactions : undefined);

  React.useLayoutEffect(() => {
    if (!mapId) return;
    const update = (event: Event) => {
      const value = (event as CustomEvent).detail;
      const next = value?.mapId === mapId ? canonicalTile(value.tileId) : undefined;
      if (next && covered.has(next)) setTile(next);
    };
    window.addEventListener(tileEvent, update);
    return () => window.removeEventListener(tileEvent, update);
  }, [mapId, covered]);

  React.useLayoutEffect(() => {
    if (!mapId || !bridge) return;
    let gesture: {pointer: number; canvas: HTMLCanvasElement; start: ClientPoint; tile: string} | undefined;
    const cancel = () => {gesture = undefined;};
    const press = (event: MapPointer) => {
      cancel();
      const map = bridge.editMap(mapId);
      if (!map?.canvas.isConnected || event.target !== map.canvas || !event.isPrimary ||
        event.button !== 0 || event.altKey || event.metaKey || event.ctrlKey) return;
      const editor = document.getElementById(mapId + 'resizable')?.querySelector('[data-testid="map-edit-overlay"]');
      if (editor && editor.getAttribute('data-edit-mode') !== 'select') return;
      const start = clientPoint(event, map.canvas);
      const target = tileAtPress(map, start);
      if (target && covered.has(target)) gesture = {pointer: event.pointerId, canvas: map.canvas, start, tile: target};
    };
    const move = (event: MapPointer) => {
      if (!gesture || gesture.pointer !== event.pointerId) return;
      const [x, y] = clientPoint(event, gesture.canvas);
      if (Math.hypot(x - gesture.start[0], y - gesture.start[1]) > gestureSlop) cancel();
    };
    const click = (event: MouseEvent) => {
      const current = gesture;
      cancel();
      if (!current || event.target !== current.canvas || !current.canvas.isConnected ||
        Math.hypot(event.clientX - current.start[0], event.clientY - current.start[1]) > gestureSlop) return;
      selectActiveTile(mapId, current.tile);
    };
    window.addEventListener('pointerdown', press, true);
    window.addEventListener('pointermove', move, true);
    window.addEventListener('pointercancel', cancel, true);
    window.addEventListener('blur', cancel);
    window.addEventListener('click', click, true);
    return () => {
      window.removeEventListener('pointerdown', press, true);
      window.removeEventListener('pointermove', move, true);
      window.removeEventListener('pointercancel', cancel, true);
      window.removeEventListener('blur', cancel);
      window.removeEventListener('click', click, true);
    };
  }, [mapId, bridge, covered]);

  React.useLayoutEffect(() => {
    if (!mapId) return;
    const next = nodeSelection(mapInteractions, mapId);
    if (next && next.detail !== lastMapDetail.current) {
      lastMapDetail.current = next.detail;
      lastMapPick.current = next;
    }
    const editor = nodeSelection(editorSelection, editorId);
    if (!editor || seen.current.has(editor.detail) || !layers) return;
    seen.current.add(editor.detail);
    if (editor.kind !== 'POINT' || editor.rows.length !== 1) return;
    const [row] = editor.rows;
    const prior = lastMapPick.current;
    // The editor republishes a map hit. The map click already supplied the
    // exact tile, even when that feature spans several tiles.
    if (prior?.layer === editor.layer && prior.rows.some(value => equalRow(value, row))) {
      lastMapPick.current = undefined;
      return;
    }
    const featureTile = tileForFeature(layers.get(editor.layer), row, covered);
    if (featureTile) selectActiveTile(mapId, featureTile);
  }, [mapId, editorId, covered, layers, mapInteractions, editorSelection]);

  return tile;
}
