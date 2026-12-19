import React from 'react';
import type {CoeditingFeature} from './coeditingGeometry';
import type {LinkedTypologyLayer} from './coeditingTypology';

export const BUILDING_METRICS_LAYER = 'geoai_building_tile_metrics';

interface TileFilters {
  typology?: ReadonlySet<string>;
  buildings?: ReadonlySet<string>;
}

const EMPTY_FILTERS: TileFilters = {};

function hasVisibleBrush(nodeId: string): boolean {
  if (typeof document === 'undefined') return false;
  const plot = document.getElementById(`autk-grammar-plot-${nodeId}`);
  // Autark sends the same empty event for an empty range and a cleared brush.
  // The native plot's brush rectangle distinguishes them without changing it.
  const ranges = plot?.querySelectorAll<SVGRectElement>('.autkBrush rect.selection');
  return Array.from(ranges ?? []).some(range => range.style.display !== 'none'
    && Number(range.getAttribute('width')) > 0 && Number(range.getAttribute('height')) > 0);
}

export function updateTileFilters(previous: TileFilters, interactions: unknown, typologyId: string,
  buildingsId: string, hasBrush = hasVisibleBrush): TileFilters {
  if (!Array.isArray(interactions)) return previous;
  let filters = previous;
  for (const entry of interactions) {
    const source = entry?.nodeId === typologyId ? 'typology' : entry?.nodeId === buildingsId ? 'buildings' : undefined;
    if (!source || entry.priority !== 1) continue;
    const detail = entry.details?.autk_selection;
    const layer = source === 'typology' ? 'sidewalk_typology' : BUILDING_METRICS_LAYER;
    if (!detail || detail.layerRef !== layer || !Array.isArray(detail.data)) continue;
    let next: Set<string> | undefined;
    if (detail.type === 'POINT' && detail.data.length) {
      const ids: unknown[] = detail.data.map((row: {tile_id?: unknown} | null) => row?.tile_id);
      if (!ids.every((id): id is string => typeof id === 'string' && id.length > 0)) continue;
      next = new Set(ids);
    } else if (detail.type === 'UNDETERMINED') {
      if (hasBrush(entry.nodeId)) next = new Set();
    } else {
      continue;
    }
    const current = filters[source];
    if (current === undefined && next === undefined) continue;
    if (current && next && current.size === next.size && [...next].every(id => current.has(id))) continue;
    filters = {...filters, [source]: next};
  }
  return filters;
}

export function filterTileLayer(layer: LinkedTypologyLayer, {typology, buildings}: TileFilters): LinkedTypologyLayer {
  if (!typology && !buildings) return layer;
  const features = layer.data.features.filter(({properties: {tile_id}}) =>
    (!typology || typology.has(String(tile_id))) && (!buildings || buildings.has(String(tile_id))));
  const rowCount = features.length;
  return {...layer, data: {...layer.data, features, metadata: {...layer.data.metadata, rowCount}},
    metadata: {...layer.metadata, rowCount}};
}

/** Publish non-pickable styling geometry only for tiles matching an active brush. */
export function buildTileHighlightLayers(layer: LinkedTypologyLayer | null, singleLayer = false) {
  const areas: CoeditingFeature[] = [];
  const outlines: CoeditingFeature[] = [];
  for (const {geometry, properties: {tile_id}} of layer?.data.features ?? []) {
    if (!geometry) continue;
    areas.push({type: 'Feature', geometry, properties: {tile_id}});
    if (!singleLayer) {
      const exteriors = geometry.type === 'Polygon'
        ? [geometry.coordinates[0]] : geometry.coordinates.map((polygon: unknown[]) => polygon[0]);
      outlines.push({type: 'Feature', geometry: {type: 'MultiLineString', coordinates: exteriors}, properties: {tile_id}});
    }
  }
  const fill = {dataType: 'geodataframe', layerName: 'tile_filter_fill', layerType: 'polygons',
    data: {type: 'FeatureCollection', features: areas}};
  // One native polygon layer renders both its fill and border. Keep the
  // established dataRef for workflows that do not have the live map bridge.
  if (singleLayer) return [fill];
  const outlineData = {type: 'FeatureCollection', features: outlines};
  return [fill,
    {dataType: 'geodataframe', layerName: 'tile_filter_halo', layerType: 'polylines', data: outlineData},
    {dataType: 'geodataframe', layerName: 'tile_filter_outline', layerType: 'polylines', data: outlineData},
  ];
}

export function usePcpTileFilters(interactions: unknown, typologyId?: string, buildingsId?: string): TileFilters {
  const scope = typologyId && buildingsId ? JSON.stringify([typologyId, buildingsId]) : '';
  const [latest, setLatest] = React.useState<{scope: string; filters: TileFilters}>();
  const [applied, setApplied] = React.useState(latest);

  React.useEffect(() => {
    if (!typologyId || !buildingsId) return;
    // Each linked chart delivers its own latest event. Keep the other chart's
    // brush until that chart explicitly changes or clears it.
    setLatest(previous => {
      const existing = previous?.scope === scope ? previous.filters : EMPTY_FILTERS;
      const filters = updateTileFilters(existing, interactions, typologyId, buildingsId);
      return existing === filters && previous?.scope === scope ? previous : {scope, filters};
    });
  }, [scope, typologyId, buildingsId, interactions]);

  React.useEffect(() => {
    if (!latest) return;
    // A native brush emits throughout a drag. Give the map one updated layer
    // when the brush settles, without feeding it back into either chart.
    const timeout = setTimeout(() => setApplied(latest), 200);
    return () => clearTimeout(timeout);
  }, [latest]);

  return applied?.scope === scope ? applied.filters : EMPTY_FILTERS;
}
