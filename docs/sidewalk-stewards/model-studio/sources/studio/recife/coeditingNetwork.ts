import {
  coeditingNames, EMPTY_COLLECTION, featureIndex,
  type CoeditingCollection, type CoeditingFeature, type CoeditingLayers,
  type CoeditingOptions, type CoeditingRelation,
} from './coeditingGeometry';
import {
  buildCoeditingSuggestions, polygonGeometryFingerprint, SOURCE_POLYGON_ID, SOURCE_POLYGON_GEOMETRY, SUGGESTION_LAYER,
  type CoeditingSuggestionReview,
} from './coeditingSuggestions';
import type {Tile} from './learning/types';
import type {NativeLearningOptions} from './nativeLearningTypes';
import {REGIONAL_TRAINING_LABEL} from './nativeTrainingLabels';
import {indexRegionalNativeLayers, tileMapBounds} from './regionalNativeGeometry';
import type {Bounds} from './sidewalkEditOperations';

export interface NetworkSuggestionSettings {
  tileId: string;
  editorNodeId?: string;
  baselinePolygons: CoeditingCollection;
  acceptedLines: CoeditingFeature[];
}

export const ACCEPTED_NETWORK_LAYER = 'accepted_network';
export const SAVED_NETWORK_LAYER = 'saved_sidewalk_network';

export function networkReviewLayers(
  layers: CoeditingLayers,
  settings: NetworkSuggestionSettings,
  options: CoeditingOptions,
) {
  const { idKey } = coeditingNames(options);
  if (!settings.tileId || !Array.isArray(settings.acceptedLines)) {
    throw new Error('Network suggestions need a tile and a saved line list.');
  }
  const tiles = new Set(
    [...layers.polygons.features, ...layers.network.features]
      .map(feature => feature.properties?.tile_id)
      .filter(value => value != null && value !== ''),
  );
  if (tiles.size !== 1 || !tiles.has(settings.tileId)) {
    throw new Error('Network suggestions belong to a different tile. Connect the configured tile before accepting lines.');
  }

  const original = featureIndex(layers.network, idKey);
  const accepted = featureIndex({ type: 'FeatureCollection', features: settings.acceptedLines }, idKey);
  const legacyLines: CoeditingFeature[] = [];
  const owners = new Set<string>();
  for (const [id, feature] of accepted) {
    const owner = feature.properties[SOURCE_POLYGON_ID];
    if (typeof owner !== 'string' || !owner || owners.has(owner)
      || typeof feature.properties[SOURCE_POLYGON_GEOMETRY] !== 'string'
      || feature.properties.tile_id !== settings.tileId || feature.geometry?.type !== 'LineString') {
      throw new Error('An accepted line has invalid or duplicate sidewalk provenance.');
    }
    const native = original.get(id);
    if (native && native.properties[SOURCE_POLYGON_ID] !== owner) {
      throw new Error('An accepted line conflicts with a manually edited line ID.');
    }
    if (!native) legacyLines.push(feature);
    owners.add(owner);
  }

  // Native edits are authoritative once a legacy line has been imported.
  const savedNetwork = { ...layers.network, features: [...original.values(), ...legacyLines] };
  const effective = { ...layers, network: savedNetwork };
  return {effective, savedNetwork, legacyLines};
}

export function networkReview(
  layers: CoeditingLayers,
  settings: NetworkSuggestionSettings,
  options: CoeditingOptions,
  relations: CoeditingRelation[],
) {
  const {idKey} = coeditingNames(options);
  const {effective, savedNetwork, legacyLines} = networkReviewLayers(layers, settings, options);
  const review = buildCoeditingSuggestions(settings.baselinePolygons, effective, options, relations);
  const suggestions = review.suggestions.filter(suggestion => {
    if (suggestion.action === 'add' || (suggestion.targetId &&
      effective.network.features.some(feature => String(feature.properties[idKey]) === suggestion.targetId &&
        feature.properties[SOURCE_POLYGON_ID] === suggestion.polygonId))) return true;
    review.needsReview.push({
      polygonId: suggestion.polygonId,
      reason: 'This existing line needs to be changed in Map Editor.',
    });
    return false;
  });
  const acceptedCount = savedNetwork.features.filter(feature =>
    typeof feature.properties[SOURCE_POLYGON_ID] === 'string').length;
  return { suggestions, needsReview: review.needsReview, savedNetwork, acceptedCount, legacyLines };
}

const overlaps = (a: Bounds, b: Bounds): boolean =>
  a[0] <= b[2] && a[1] <= b[3] && a[2] >= b[0] && a[3] >= b[1];
const within = (inner: Bounds, outer: Bounds): boolean => {
  // Allow sub-millimetre rounding from a GeoDataFrame round trip at tile edges.
  const epsilon = 1e-9;
  return inner[0] >= outer[0] - epsilon && inner[1] >= outer[1] - epsilon
    && inner[2] <= outer[2] + epsilon && inner[3] <= outer[3] + epsilon;
};

/** Scope the join to the active tile while retaining whole native lines for junction checks. */
export function buildRegionalNetworkScope(
  committed: CoeditingLayers,
  tile: Pick<Tile, 'tileId' | 'grid'>,
  options: NativeLearningOptions,
  indexed = indexRegionalNativeLayers(committed),
) {
  const regional = options.regionalLearning;
  if (!regional) throw Error('Configure the regional Map Editor layers before reviewing network lines.');
  const scopedOptions = {...options, polygonLayer: regional.polygonLayer, networkLayer: regional.networkLayer};
  const {idKey} = coeditingNames(scopedOptions);
  const {tileId} = tile;
  const bounds = tileMapBounds(tile.grid);
  const [west, south, east, north] = bounds;
  const tolerance = (options.toleranceMetres ?? 0.5) / (6378137 * Math.PI / 180);
  const longitudeTolerance = tolerance / Math.cos(Math.max(Math.abs(south), Math.abs(north)) * Math.PI / 180);
  const nearby: Bounds = [west - longitudeTolerance, south - tolerance, east + longitudeTolerance, north + tolerance];
  const settings: NetworkSuggestionSettings = {tileId, baselinePolygons: EMPTY_COLLECTION, acceptedLines: []};
  const eligiblePolygonIds = new Set<string>();
  const tilePolygons = new Map<string, CoeditingFeature>();
  const manualReviews = new Map<string, CoeditingSuggestionReview>();
  for (const {feature, bounds: area} of indexed.polygons) {
    const {properties} = feature;
    const label = properties[REGIONAL_TRAINING_LABEL]
      ?? (properties.origin === 'model-prediction' ? properties.label : undefined);
    if (label !== 'Sidewalk') continue;
    const id = String(properties[idKey]);
    eligiblePolygonIds.add(id);
    if (!overlaps(bounds, area)) continue;
    if (!within(area, bounds)) {
      manualReviews.set(id, {polygonId: id, reason: 'This polygon crosses the tile boundary. Review its line in Map Editor.'});
      continue;
    }
    if (tilePolygons.has(id)) throw Error(`Duplicate ${idKey} in one editable layer.`);
    tilePolygons.set(id, {...feature, properties: {...properties, label, tile_id: tileId}});
  }

  const lineIds = new Set(committed.network.features.map(feature => String(feature.properties[idKey])));
  const network = indexed.network.flatMap(({feature, bounds: area}) => {
    const owner = feature.properties[SOURCE_POLYGON_ID];
    const polygon = tilePolygons.get(owner);
    if (polygon && !within(area, bounds)
      && feature.properties[SOURCE_POLYGON_GEOMETRY] !== polygonGeometryFingerprint(polygon)) {
      manualReviews.set(owner, {polygonId: owner, reason: 'The saved line crosses the tile boundary. Review it in Map Editor.'});
    }
    return overlaps(nearby, area)
      ? [{...feature, properties: {...feature.properties, tile_id: tileId}}] : [];
  });
  const polygons = [...tilePolygons].filter(([id]) => !manualReviews.has(id)).map(([, feature]) => feature);
  const layers: CoeditingLayers = {
    polygons: {type: 'FeatureCollection', features: polygons},
    network: {type: 'FeatureCollection', features: network},
  };
  return {layers, settings, options: scopedOptions, eligiblePolygonIds, manualReviews, lineIds};
}

export function regionalNetworkReview(scope: ReturnType<typeof buildRegionalNetworkScope>, relations: CoeditingRelation[]) {
  const {layers, settings, options, eligiblePolygonIds, manualReviews, lineIds} = scope;
  const review = layers.polygons.features.length || layers.network.features.length
    ? networkReview(layers, settings, options, relations)
    : {suggestions: [], needsReview: [], savedNetwork: layers.network, acceptedCount: 0, legacyLines: []};
  const {idKey} = coeditingNames(options);
  const localPolygonIds = new Set(layers.polygons.features.map(feature => String(feature.properties[idKey])));
  const needsReview = [...manualReviews.values(), ...review.needsReview.filter(({polygonId}) =>
    localPolygonIds.has(polygonId) || !eligiblePolygonIds.has(polygonId))];
  const suggestions = review.suggestions.filter(suggestion => {
    if (suggestion.action === 'replace' || !lineIds.has(suggestion.id)) return true;
    needsReview.push({polygonId: suggestion.polygonId, reason: 'A saved line already uses this suggestion ID. Review it in Map Editor.'});
    return false;
  });
  return {...review, suggestions, needsReview};
}

/** Clear optional overlays without removing the native editable layers. */
export function emptyNetworkOutputLayers() {
  return [SUGGESTION_LAYER, ACCEPTED_NETWORK_LAYER, SAVED_NETWORK_LAYER].map(layerName => ({
    dataType:'geodataframe', layerName, layerType:'polylines',
    data:{type:'FeatureCollection',features:[]},
  }));
}

export function networkOutputLayers(review: ReturnType<typeof networkReview>, settings: NetworkSuggestionSettings) {
  const layer = (layerName: string, data: CoeditingCollection) => ({
    dataType: 'geodataframe', layerName, layerType: 'polylines', data,
  });
  return [
    layer(SUGGESTION_LAYER, { type: 'FeatureCollection', features: review.suggestions.map(item => item.feature) }),
    // Only unmigrated legacy lines need an overlay. Native accepted lines
    // stay in the editable network layer, with its normal picking and tools.
    layer(ACCEPTED_NETWORK_LAYER, { type: 'FeatureCollection', features: review.legacyLines }),
    layer(SAVED_NETWORK_LAYER, review.savedNetwork),
  ];
}
