import {shapeProblem} from '../../../utk_curio/frontend/urban-workflows/src/utils/editFeatures/areaCheck';
import {coeditingNames, type CoeditingOptions, type CoeditingFeature} from './coeditingGeometry';
import {clipNetworkToBounds} from './sidewalkEditOperations';
import type {Dataset} from './learning/types';
import type {NativePredictionCandidate, NativePredictionReference} from './nativeLearningTypes';

export function displayGeometry(geometry: any, crs: string): any {
  const point = (value: any): number[] => {
    if (!Array.isArray(value) || value.length < 2 || !value.every(Number.isFinite)) {
      throw Error('A model prediction contains invalid coordinates.');
    }
    const [x, y] = crs === 'EPSG:3857'
      ? [value[0] / 6378137 * 180 / Math.PI, (2 * Math.atan(Math.exp(value[1] / 6378137)) - Math.PI / 2) * 180 / Math.PI]
      : value;
    if (Math.abs(x) > 180 || Math.abs(y) >= 85.06) throw Error('A model prediction is outside supported map coordinates.');
    return [x, y];
  };
  const walk = (value: any): any => {
    if (!Array.isArray(value)) throw Error('A model prediction has no usable coordinates.');
    return typeof value[0] === 'number' ? point(value) : value.map(walk);
  };
  return {type: geometry.type, coordinates: walk(geometry.coordinates)};
}

/** Convert immutable job results to preview layers; saved native geometry is separate. */
export function predictionLayers(
  job: any,
  reference: NativePredictionReference,
  dataset: Dataset,
  options: CoeditingOptions = {},
): {layers: any[]; candidates: NativePredictionCandidate[]; note?: string} {
  if (job.result && (job.status !== 'done' || job.kind !== 'predict' || job.runId !== reference.runId
    || job.datasetVersion !== reference.datasetVersion || (reference.requestHash && job.requestHash !== reference.requestHash))) {
    throw Error('The saved prediction job does not match this request.');
  }
  const result = job.result ?? job;
  const tile = dataset.tiles.find(value => value.tileId === reference.tileId);
  const predicted = result.tiles?.find((value: any) => value.tileId === reference.tileId);
  if (!tile || !predicted || result.datasetId !== dataset.datasetId || result.predictionId !== reference.runId
    || tile.sourceHash !== reference.sourceHash || predicted.sourceHash !== reference.sourceHash
    || ['crs','bounds','width','height','zoom','mapping'].some(key =>
      JSON.stringify(predicted.grid?.[key]) !== JSON.stringify((tile.grid as any)[key]))) {
    throw Error('The prediction does not match the selected tile and its original resources.');
  }
  if (!['EPSG:3857', 'EPSG:4326'].includes(tile.grid.crs)) throw Error('The prediction uses an unsupported coordinate system.');
  const {idKey} = coeditingNames(options);
  const candidates: NativePredictionCandidate[] = [];
  let vertexCount = 0;
  const append = (geometry: any, kind: 'polygon' | 'line') => {
    const id = `prediction:${reference.runId}:${kind}:${candidates.length}`;
    const count = (value: any): number => typeof value?.[0] === 'number' ? 1
      : Array.isArray(value) ? value.reduce((sum: number, part: any) => sum + count(part), 0) : 0;
    vertexCount += count(geometry.coordinates);
    if (candidates.length >= 1000 || vertexCount > 20000) {
      throw Error('This prediction exceeds the native workspace geometry limits. Review a smaller result before adding it.');
    }
    if (kind === 'polygon') {
      const [west,south,east,north] = tile.grid.bounds;
      const tolerance = Math.max(tile.grid.crs === 'EPSG:3857' ? 1e-8 : 1e-12,
        Math.max(...tile.grid.bounds.map(Math.abs)) * Number.EPSILON * 32);
      const outside = (value: any): boolean => typeof value?.[0] === 'number'
        ? value[0] < west-tolerance || value[0] > east+tolerance || value[1] < south-tolerance || value[1] > north+tolerance
        : Array.isArray(value) && value.some(outside);
      if (outside(geometry.coordinates)) throw Error('A predicted polygon is outside the selected tile.');
    }
    const feature: CoeditingFeature = {type: 'Feature', geometry: displayGeometry(geometry, tile.grid.crs), properties: {
      [idKey]: id, tile_id: reference.tileId, layer_role: kind === 'polygon' ? 'coverage' : 'network',
      origin: 'model-prediction', display_value: 1, prediction_run_id: reference.runId,
      prediction_model_version: reference.modelVersion,
      ...(kind === 'polygon' ? {label: 'Sidewalk', review_state: 'pending', annotation_id: id} : {}),
    }};
    if (kind === 'polygon' && shapeProblem(feature.geometry)) throw Error('The model produced an invalid polygon.');
    candidates.push({id, kind, feature});
  };
  for (const feature of predicted.polygons?.features ?? []) {
    if (!['Polygon', 'MultiPolygon'].includes(feature.geometry?.type)) throw Error('The model produced unsupported polygon geometry.');
    append(feature.geometry, 'polygon');
  }
  const rawNetwork = predicted.networkCandidate ?? predicted.network;
  const usableNetwork = predicted.networkMethod && !['not-requested', 'no-network-produced', 'error', 'failed', 'no-centerlines'].includes(predicted.networkStatus);
  if (usableNetwork && rawNetwork?.type === 'FeatureCollection') {
    const lines = rawNetwork.features.flatMap((feature: any) => {
      const geometry = feature.geometry;
      if (geometry?.type === 'LineString') return [feature];
      if (geometry?.type === 'MultiLineString') return geometry.coordinates.map((coordinates: any) =>
        ({...feature, geometry: {type: 'LineString', coordinates}}));
      throw Error('The model produced unsupported network geometry.');
    });
    if (lines.some((feature:any)=>!Array.isArray(feature.geometry.coordinates)||feature.geometry.coordinates.length<2
      ||feature.geometry.coordinates.some((point:any)=>!Array.isArray(point)||point.length<2||!point.every(Number.isFinite)))) {
      throw Error('The predicted network contains invalid coordinates.');
    }
    for (const feature of clipNetworkToBounds({type: 'FeatureCollection', features: lines}, tile.grid.bounds).features) {
      append(feature.geometry, 'line');
    }
  }
  const collection = (kind: NativePredictionCandidate['kind']) => ({type: 'FeatureCollection',
    features: candidates.filter(candidate => candidate.kind === kind).map(candidate => candidate.feature)});
  return {
    layers: [
      {dataType: 'geodataframe', layerName: 'model_polygons', layerType: 'polygons', data: collection('polygon')},
      {dataType: 'geodataframe', layerName: 'model_network', layerType: 'polylines', data: collection('line')},
    ],
    candidates,
    ...(!candidates.some(candidate=>candidate.kind==='line') ? {note: candidates.length
      ? 'Polygon predictions are available. This run produced no usable network lines.'
      : 'This run produced no sidewalk polygons or usable network lines.'} : {}),
  };
}
