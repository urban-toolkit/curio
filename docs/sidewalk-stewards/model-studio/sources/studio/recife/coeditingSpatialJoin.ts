import {authHeaders, backend} from './learning/api';
import {
  buildCoeditingProximityRelations, coeditingNames, featureIndex, validateCoeditingGeometry,
  type CoeditingLayers, type CoeditingOptions, type CoeditingRelation,
} from './coeditingGeometry';

const POLYGON_ID = '__sidewalk_polygon_id';
const NETWORK_ID = '__sidewalk_network_id';
const WGS84 = {type: 'name', properties: {name: 'EPSG:4326'}};

function assertCurrent(signal?: AbortSignal): void {
  if (signal?.aborted) throw new DOMException('Spatial association was canceled.', 'AbortError');
}

function exactRelations(response: any, polygons: Map<string, any>, network: Map<string, any>): CoeditingRelation[] {
  const metadata = response?.metadata;
  if (response?.type !== 'FeatureCollection' || !Array.isArray(response.features)
    || response.features.length > 1000000 || metadata?.name !== 'spatial_join_result'
    || metadata.output !== 'pairs' || metadata.predicate !== 'intersects'
    || metadata.left_rows !== polygons.size || metadata.right_rows !== network.size
    || metadata.pairs !== response.features.length) {
    throw Error('Curio Spatial Join returned an unexpected result. Refresh the committed geometry and try again.');
  }
  const pairs = new Map<string, CoeditingRelation>();
  const left = new Set<string>(), right = new Set<string>();
  for (const feature of response.features) {
    const polygonId = feature?.properties?.[POLYGON_ID];
    const networkId = feature?.properties?.[NETWORK_ID];
    const polygon = polygons.get(polygonId);
    if (feature?.type !== 'Feature' || typeof polygonId !== 'string' || typeof networkId !== 'string'
      || !polygon || !network.has(networkId)
      || feature.geometry?.type !== polygon.geometry.type
      || JSON.stringify(feature.geometry?.coordinates) !== JSON.stringify(polygon.geometry.coordinates)) {
      throw Error('Curio Spatial Join returned a pair outside the submitted polygon and network layers.');
    }
    left.add(polygonId); right.add(networkId);
    pairs.set(JSON.stringify([polygonId, networkId]), {polygonId, networkId, method: 'intersects', distanceMetres: 0});
  }
  if (!Number.isInteger(metadata.matched_left) || !Number.isInteger(metadata.matched_right)
    || metadata.matched_left !== left.size || metadata.matched_right !== right.size) {
    throw Error('Curio Spatial Join returned inconsistent matching-row counts.');
  }
  return [...pairs.values()];
}

/** Use Curio's existing Spatial Join for exact pairs, then add nearby pairs. */
export async function joinCoeditingRelations(
  layers: CoeditingLayers,
  options: CoeditingOptions = {},
  signal?: AbortSignal,
): Promise<CoeditingRelation[]> {
  assertCurrent(signal);
  validateCoeditingGeometry(layers, options);
  const {idKey} = coeditingNames(options);
  const polygons = new Map([...featureIndex(layers.polygons, idKey)]
    .filter(([, feature]) => feature.properties.label === 'Sidewalk'));
  const network = featureIndex(layers.network, idKey);
  if (!polygons.size || !network.size) return [];
  const collection = (features: Map<string, any>, property: string) => ({
    type: 'FeatureCollection', crs: WGS84,
    features: [...features].map(([id, feature]) => ({
      type: 'Feature', geometry: feature.geometry, properties: {[property]: id},
    })),
  });
  let response: Response;
  try {
    response = await fetch(`${backend()}/spatial_join`, {
      method: 'POST', headers: authHeaders(), signal,
      body: JSON.stringify({left: collection(polygons, POLYGON_ID), right: collection(network, NETWORK_ID),
        predicate: 'intersects', output: 'pairs'}),
    });
  } catch (error) {
    assertCurrent(signal);
    if (error instanceof Error && error.name === 'AbortError') throw error;
    throw Error(`Curio Spatial Join is unavailable: ${error instanceof Error ? error.message : String(error)}`);
  }
  assertCurrent(signal);
  let result: any;
  try { result = await response.json(); }
  catch {
    assertCurrent(signal);
    throw Error(`Curio Spatial Join returned an unreadable response (HTTP ${response.status}).`);
  }
  assertCurrent(signal);
  if (!response.ok) {
    throw Error(`Curio Spatial Join failed (HTTP ${response.status}): ${result?.error || 'The association could not be completed.'}`);
  }
  return buildCoeditingProximityRelations(layers, options, exactRelations(result, polygons, network));
}
