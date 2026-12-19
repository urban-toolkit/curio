import React from 'react';
import {buildTileHighlightLayers} from './coeditingPcpFilters';
import type {CoeditingCollection} from './coeditingGeometry';
import type {LinkedTypologyLayer} from './coeditingTypology';

type Coordinate = [number, number];

interface HighlightStyle {
  color: {r: number; g: number; b: number; alpha: number};
  opacity: number;
  strokeColor?: {r: number; g: number; b: number; alpha: number};
  showBorders?: boolean;
  polylinesWidth?: number;
}

interface MapLayer {
  layerInfo: {id: string; zIndex: number};
  components: Array<{featureId?: string | number}>;
  layerRenderInfo?: {isSkip?: boolean};
  skippedIds?: number[];
}

interface LiveMap {
  canvas: HTMLCanvasElement;
  layerManager: {layers: MapLayer[]; searchByLayerId(id: string): MapLayer | undefined};
  loadCollection(id: string, source: {collection: CoeditingCollection; type: string}): void;
  updateRenderInfo(id: string, style: Record<string, unknown>): void;
  removeLayer(id: string): void;
  clearSkippedIds(id: string): void;
  setSkippedIds(id: string, positions: number[]): void;
  requestRender(): void;
}

interface LiveMapBridge {
  editMap: (mapId: string) => LiveMap | undefined;
  editMapLayerId: (mapId: string, table: string) => string;
  onMapSession: (mapId: string, listener: () => void) => () => void;
  toMercator: (point: Coordinate) => Coordinate;
}

const STYLES: ReadonlyArray<{id: string; render: HighlightStyle}> = [
  {id: 'Matching tiles', render: {color: {r: 34, g: 211, b: 238, alpha: 1}, opacity: .48, showBorders: false}},
  {id: 'Matching tile border', render: {color: {r: 17, g: 24, b: 39, alpha: 1}, opacity: 1, polylinesWidth: 8}},
  {id: 'Matching tile outline', render: {color: {r: 103, g: 232, b: 249, alpha: 1}, opacity: 1, polylinesWidth: 4.5}},
] as const;

const SINGLE_STYLE: HighlightStyle = {
  color: {r: 34, g: 211, b: 238, alpha: 1}, opacity: .48,
  showBorders: true, strokeColor: {r: 17, g: 24, b: 39, alpha: 1},
};

export function liveMapBridge(enabled = false): LiveMapBridge | undefined {
  if (!enabled || typeof window === 'undefined') return;
  return (window as Window & {curioRecifeLiveMap?: LiveMapBridge}).curioRecifeLiveMap;
}

function projectCoordinates(value: Coordinate | unknown[], project: (point: Coordinate) => Coordinate): unknown {
  return typeof value[0] === 'number' ? project(value as Coordinate)
    : (value as unknown[][]).map(part => projectCoordinates(part, project));
}

function removeHighlights(map: LiveMap) {
  for (const {id} of STYLES) {
    if (map.layerManager.searchByLayerId(id)) map.removeLayer(id);
  }
}

type OrderedLayer = {layer: MapLayer; z: number};

function captureLayerOrder(map: LiveMap): OrderedLayer[] {
  return map.layerManager.layers.filter(layer => !STYLES.some(({id}) => id === layer.layerInfo.id))
    .map(layer => ({layer, z: layer.layerInfo.zIndex}));
}

function restoreLayerOrder(map: LiveMap, native: OrderedLayer[], editableLayerId: string, singleLayer = false) {
  // Autark recomputes z-indices when a layer is added or removed. Preserve
  // the special position of detailed imagery and the current native layers.
  for (const {layer, z} of native) layer.layerInfo.zIndex = z;
  const highlights = STYLES.map(({id}) => map.layerManager.searchByLayerId(id));
  const ordered = native.map(({layer}) => layer);
  const [fill, ...outlines] = highlights;
  if (fill) {
    const beforeEdits = ordered.findIndex(layer => layer.layerInfo.id === editableLayerId
      || (singleLayer && layer.layerInfo.id === 'Model Studio proposals'));
    const index = beforeEdits < 0 ? ordered.length : beforeEdits;
    const previousZ = ordered[index - 1]?.layerInfo.zIndex ?? 0;
    const followingZ = ordered[index]?.layerInfo.zIndex ?? previousZ + 1;
    fill.layerInfo.zIndex = (previousZ + followingZ) / 2;
    ordered.splice(index, 0, fill);
  }
  const top = Math.max(0, ...ordered.map(layer => layer.layerInfo.zIndex));
  for (const [index, outline] of outlines.entries()) {
    if (!outline) continue;
    outline.layerInfo.zIndex = top + (index + 1) / 4;
    ordered.push(outline);
  }
  const layers = map.layerManager.layers;
  layers.splice(0, layers.length, ...ordered);
}

/** Only this graph's temporary drawing layers change. Autark keeps its canvas and imagery. */
export function useLiveTileHighlights(bridge: LiveMapBridge | undefined, mapId: string | undefined,
  selection: LinkedTypologyLayer | null, polygonLayer = 'recife_sidewalk_areas', singleMatchingTilesLayer = false) {
  const latest = React.useRef(selection);
  latest.current = selection;
  const refresh = React.useRef<() => void>(() => {});
  // The native eye control writes to this layer object. Retain it until the
  // next brush/session so its latest value survives native map destruction.
  const visibility = React.useRef<{bridge?: LiveMapBridge; mapId?: string; hidden: boolean; layer?: MapLayer}>({hidden: false});

  React.useEffect(() => {
    if (!bridge || !mapId) return;
    if (visibility.current.bridge !== bridge || visibility.current.mapId !== mapId) {
      visibility.current = {bridge, mapId, hidden: false};
    }
    const rememberVisibility = () => {
      if (!singleMatchingTilesLayer) return;
      const hidden = visibility.current.layer?.layerRenderInfo?.isSkip;
      if (typeof hidden === 'boolean') visibility.current.hidden = hidden;
    };
    let map: LiveMap | undefined;
    let installed: LinkedTypologyLayer | null = null;
    let originalSkips: number[] | undefined;
    let frame = 0;
    let instance = 0;

    const setGridSkips = (view: LiveMap, next: LinkedTypologyLayer | null) => {
      const gridId = bridge.editMapLayerId(mapId, 'sidewalk_typology');
      const grid = view.layerManager.searchByLayerId(gridId);
      if (!grid) return;
      if (!next) {
        if (originalSkips === undefined) return;
        view.clearSkippedIds(gridId);
        if (originalSkips.length) view.setSkippedIds(gridId, originalSkips);
        originalSkips = undefined;
        return;
      }

      // The published tiles have GeoJSON IDs. Use the IDs Autark actually
      // drew, so a renderer's row order cannot change which tiles are shown.
      if (!grid.components.every(({featureId}) => typeof featureId === 'string' && /^\d+_\d+$/.test(featureId))) return;
      originalSkips ??= [...(grid.skippedIds ?? [])];
      const picked = new Set(next.data.features.map(({properties}) => properties.tile_id));
      const positions = new Set(originalSkips);
      grid.components.forEach(({featureId}, position) => {
        if (!picked.has(featureId)) positions.add(position);
      });
      view.clearSkippedIds(gridId);
      if (positions.size) view.setSkippedIds(gridId, [...positions]);
    };

    const draw = () => {
      frame = 0;
      const nextMap = bridge.editMap(mapId);
      const next = latest.current;
      if (nextMap !== map) {
        rememberVisibility();
        // A replaced native session can remain mounted briefly. Remove only
        // our overlay; this mode never filters the native tile grid.
        if (singleMatchingTilesLayer && map?.canvas.isConnected) {
          const ordered = captureLayerOrder(map);
          removeHighlights(map);
          restoreLayerOrder(map, ordered, bridge.editMapLayerId(mapId, polygonLayer), true);
          delete map.canvas.dataset.curioTileMatches;
          delete map.canvas.dataset.curioLiveMapInstance;
          map.requestRender();
        }
        map = nextMap;
        installed = null;
        originalSkips = undefined;
        if (map) map.canvas.dataset.curioLiveMapInstance = String(++instance);
      }
      if (!map?.canvas.isConnected) return;
      const present = map.layerManager.searchByLayerId('Matching tiles');
      if (installed === next && (!singleMatchingTilesLayer || !next?.data.features.length || present)) return;
      rememberVisibility();
      const view = map;
      const ordered = captureLayerOrder(view);
      removeHighlights(view);
      if (singleMatchingTilesLayer) visibility.current.layer = undefined;
      // The native eye must hide all matching-tile emphasis. Keep the base
      // tile grid intact in single-layer mode; chart filters still compose.
      if (!singleMatchingTilesLayer) setGridSkips(view, next);
      if (next?.data.features.length) {
        const layers = buildTileHighlightLayers(next, singleMatchingTilesLayer);
        layers.forEach(({data, layerType}, index) => {
          const {id, render} = STYLES[index];
          const features = data.features.map(feature => ({...feature, geometry: {
            ...feature.geometry,
            coordinates: projectCoordinates(feature.geometry.coordinates, bridge.toMercator),
          }}));
          view.loadCollection(id, {collection: {...data, type: 'FeatureCollection', features}, type: layerType});
          view.updateRenderInfo(id, {...(singleMatchingTilesLayer ? SINGLE_STYLE : render),
            isColorMap: false, isPick: false,
            ...(singleMatchingTilesLayer ? {isSkip: visibility.current.hidden} : {})});
          if (singleMatchingTilesLayer) visibility.current.layer = view.layerManager.searchByLayerId(id);
        });
      }
      restoreLayerOrder(view, ordered, bridge.editMapLayerId(mapId, polygonLayer), singleMatchingTilesLayer);
      installed = next;
      view.canvas.dataset.curioTileMatches = next ? String(next.data.features.length) : '';
      view.requestRender();
    };
    const schedule = () => {
      if (!frame) frame = window.requestAnimationFrame(draw);
    };
    refresh.current = schedule;
    const unsubscribe = bridge.onMapSession(mapId, schedule);
    schedule();
    return () => {
      unsubscribe();
      if (frame) window.cancelAnimationFrame(frame);
      refresh.current = () => {};
      rememberVisibility();
      if (map?.canvas.isConnected) {
        const ordered = captureLayerOrder(map);
        removeHighlights(map);
        restoreLayerOrder(map, ordered, bridge.editMapLayerId(mapId, polygonLayer), singleMatchingTilesLayer);
        if (!singleMatchingTilesLayer) setGridSkips(map, null);
        delete map.canvas.dataset.curioTileMatches;
        delete map.canvas.dataset.curioLiveMapInstance;
        map.requestRender();
      }
    };
  }, [bridge, mapId, polygonLayer, singleMatchingTilesLayer]);

  React.useEffect(() => { refresh.current(); }, [selection]);
}


/** Draw bounded catalog proposals on the current Autark session without reloading imagery. */
export function useLiveCatalogProposals(bridge: LiveMapBridge | undefined, mapId: string | undefined,
  collection: CoeditingCollection | null) {
  const latest = React.useRef(collection);
  latest.current = collection;
  const refresh = React.useRef<() => void>(() => {});
  React.useEffect(() => {
    if (!bridge || !mapId) return;
    const id = 'Model Studio proposals';
    let current: LiveMap | undefined;
    let drawn: CoeditingCollection | null = null;
    let frame = 0;
    const remove = (map: LiveMap) => {
      const original = map.layerManager.layers.filter(layer => layer.layerInfo.id !== id);
      const order = original.map(layer => layer.layerInfo.zIndex);
      if (map.layerManager.searchByLayerId(id)) map.removeLayer(id);
      original.forEach((layer, index) => {layer.layerInfo.zIndex = order[index];});
      delete map.canvas.dataset.curioCatalogProposals;
    };
    const draw = () => {
      frame = 0;
      const map = bridge.editMap(mapId);
      if (!map?.canvas.isConnected) return;
      const next = latest.current;
      if (map === current && drawn === next) return;
      if (map !== current && current?.canvas.isConnected) remove(current);
      current = map;
      drawn = next;
      remove(map);
      if (next?.features.length) {
        const native = map.layerManager.layers.map(layer => ({layer, z: layer.layerInfo.zIndex}));
        const features = next.features.map(feature => ({...feature, geometry: {...feature.geometry,
          coordinates: projectCoordinates(feature.geometry.coordinates, bridge.toMercator)}}));
        map.loadCollection(id, {collection: {type: 'FeatureCollection', features}, type: 'polygons'});
        map.updateRenderInfo(id, {color: {r: 249, g: 115, b: 22, alpha: 1}, opacity: .32,
          showBorders: true, isColorMap: false, isPick: false});
        const overlay = map.layerManager.searchByLayerId(id);
        for (const {layer, z} of native) layer.layerInfo.zIndex = z;
        if (overlay) {
          const layers = native.map(({layer}) => layer);
          // Legacy halos remain above proposals. The single filled+border
          // Matching tiles layer stays underneath proposals and edit geometry.
          const firstOutline = layers.findIndex(layer => layer.layerInfo.id === 'Matching tile border');
          const index = firstOutline < 0 ? layers.length : firstOutline;
          const below = layers[index - 1]?.layerInfo.zIndex ?? 0;
          const above = layers[index]?.layerInfo.zIndex ?? below + 1;
          overlay.layerInfo.zIndex = (below + above) / 2;
          layers.splice(index, 0, overlay);
          map.layerManager.layers.splice(0, map.layerManager.layers.length, ...layers);
          map.canvas.dataset.curioCatalogProposals = String(features.length);
        }
      }
      map.requestRender();
    };
    const schedule = () => {if (!frame) frame = window.requestAnimationFrame(draw);};
    refresh.current = schedule;
    const unsubscribe = bridge.onMapSession(mapId, schedule);
    schedule();
    return () => {
      unsubscribe();
      if (frame) window.cancelAnimationFrame(frame);
      refresh.current = () => {};
      if (current?.canvas.isConnected) {
        remove(current);
        current.requestRender();
      }
    };
  }, [bridge, mapId]);
  React.useEffect(() => {refresh.current();}, [collection]);
}
