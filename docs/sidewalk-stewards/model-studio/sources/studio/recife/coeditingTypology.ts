import type {CoeditingCollection, CoeditingLayers} from './coeditingGeometry';

export const TYPOLOGY_FIELDS = [
  'Plaza', 'Walkway', 'Meander', 'Fragmented', 'Roadway', 'Vegetation', 'Road Mark', 'Uncertain',
] as const;

export interface LinkedTypologyLayer {
  dataType: 'geodataframe';
  layerName: 'sidewalk_typology';
  layerType: 'polygons';
  data: CoeditingCollection;
  metadata: Record<string, any> & {
    activeTileGeometryOnly: boolean;
    activeTileId?: string;
    measurementFields: readonly string[];
    rowCount: number;
  };
}

export interface TypologyTileSelection {
  selectedTileIds: string[];
  includesActiveTile: boolean;
  source: 'map' | 'pcp';
}

function tileKey(value: unknown): string | null {
  if (typeof value === 'string' && value.trim()) return value;
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return null;
}

function validateTileGeometry(geometry: any, subject: string): void {
  if (geometry?.type !== 'Polygon' && geometry?.type !== 'MultiPolygon') {
    throw Error(`${subject} needs its original Polygon or MultiPolygon geometry.`);
  }
  const parts = geometry.type === 'Polygon' ? [geometry.coordinates] : geometry.coordinates;
  if (!Array.isArray(parts) || !parts.length) throw Error(`${subject} has no polygon outline.`);
  for (const part of parts) {
    if (!Array.isArray(part) || !part.length) throw Error(`${subject} has no polygon outline.`);
    for (const ring of part) {
      if (!Array.isArray(ring) || ring.length < 4 || !ring.every((point: any) =>
        Array.isArray(point) && point.length >= 2 && point.every(Number.isFinite)
        && Math.abs(point[0]) <= 180 && Math.abs(point[1]) < 85.06)) {
        throw Error(`${subject} needs finite longitude/latitude polygon geometry.`);
      }
      const first = ring[0], last = ring[ring.length - 1];
      if (first[0] !== last[0] || first[1] !== last[1]
        || new Set(ring.slice(0, -1).map((point: number[]) => `${point[0]},${point[1]}`)).size < 3) {
        throw Error(`${subject} needs a closed polygon ring with three distinct corners.`);
      }
    }
  }
}

/** Keep every measured row and the outlines in the workflow's map scope. */
export function buildLinkedTypology(
  layers: CoeditingLayers,
  activeTileId: string | number | undefined,
  geometryScope: 'active-tile-only' | 'measured-tiles' = 'active-tile-only',
): LinkedTypologyLayer | null {
  const source = layers.typology;
  if (!source) return null;
  if (source.type !== 'FeatureCollection' || !Array.isArray(source.features)
    || !source.features.length || source.features.length > 50000) {
    throw Error('Sidewalk typology needs a nonempty measured FeatureCollection with at most 50,000 tiles.');
  }
  const activeOnly = geometryScope === 'active-tile-only';
  const activeKey = activeOnly ? tileKey(activeTileId) : null;
  if (activeOnly && activeKey === null) throw Error('Choose an active editing tile before linking typology measurements.');
  const ids = new Set<string>();
  let activeFeature: typeof source.features[number] | undefined;
  for (const feature of source.features) {
    const id = tileKey(feature?.properties?.tile_id);
    if (feature?.type !== 'Feature' || id === null || ids.has(id)) {
      throw Error('Each typology row needs a unique string or numeric tile_id.');
    }
    ids.add(id);
    for (const field of TYPOLOGY_FIELDS) {
      if (typeof feature.properties[field] !== 'number' || !Number.isFinite(feature.properties[field])) {
        throw Error(`Typology tile ${id} needs a finite measured value for ${field}.`);
      }
    }
    if (!activeOnly) validateTileGeometry(feature.geometry, `Typology tile ${id}`);
    if (id === activeKey) activeFeature = feature;
  }
  if (activeOnly) {
    if (!activeFeature) throw Error(`The active editing tile ${activeKey} has no measured typology row.`);
    validateTileGeometry(activeFeature.geometry, 'The active typology tile');
  }
  const policy = {activeTileGeometryOnly: activeOnly, ...(activeKey !== null ? {activeTileId: activeKey} : {}),
    measurementFields: TYPOLOGY_FIELDS, rowCount: source.features.length};
  // Frame the actual display geometry instead of trusting a source bbox.
  const {bbox: _sourceBbox, ...displaySource} = source;
  const data: CoeditingCollection = {
    ...displaySource,
    features: source.features.map(feature => {
      if (!activeOnly || feature === activeFeature) return {...feature};
      const {bbox: _featureBbox, ...displayFeature} = feature;
      return {...displayFeature, geometry: null};
    }),
    metadata: {...source.metadata, ...policy},
  };
  return {dataType: 'geodataframe', layerName: 'sidewalk_typology', layerType: 'polygons', data,
    metadata: {...layers.typologyMetadata, ...policy}};
}

/** Consume keyed native selections without emitting or changing editing state. */
export function pcpTileSelection(
  interactions: unknown,
  mapNodeId: string | undefined,
  pcpNodeId: string | undefined,
  activeTileId: string | number | undefined,
): TypologyTileSelection | null {
  if (!Array.isArray(interactions)) return null;
  let latest: TypologyTileSelection | null = null;
  for (const entry of interactions) {
    const source = pcpNodeId && entry?.nodeId === pcpNodeId ? 'pcp'
      : mapNodeId && entry?.nodeId === mapNodeId ? 'map' : null;
    const detail = entry?.details?.autk_selection;
    if (!source || !detail || detail.layerRef !== 'sidewalk_typology'
      || (entry.priority ?? detail.priority) !== 1
      || (detail.priority !== undefined && detail.priority !== 1)) continue;
    const expectedOrigin = source === 'pcp' ? 'plot-brush' : 'map-pick';
    if (detail.selectionOrigin !== undefined
      && (detail.selectionOrigin?.version !== 1 || detail.selectionOrigin?.kind !== expectedOrigin)) continue;
    if (detail.channel !== undefined && detail.channel !== expectedOrigin) continue;
    if (detail.type === 'UNDETERMINED') {
      latest = {selectedTileIds: [], includesActiveTile: false, source};
      continue;
    }
    if (detail.type !== 'POINT' || !Array.isArray(detail.data)) continue;
    const ids = detail.data.map((row: any) => row && typeof row === 'object' && !Array.isArray(row)
      && Object.prototype.hasOwnProperty.call(row, 'tile_id') ? tileKey(row.tile_id) : null);
    if (ids.some((id: string | null) => id === null)) continue;
    const selectedTileIds = [...new Set<string>(ids as string[])];
    const activeKey = tileKey(activeTileId);
    latest = {selectedTileIds, includesActiveTile: activeKey !== null && selectedTileIds.includes(activeKey), source};
  }
  return latest;
}
