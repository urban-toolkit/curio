import {shapeProblem} from '../../../utk_curio/frontend/urban-workflows/src/utils/editFeatures/areaCheck';
import {coeditingNames, featureIndex, type CoeditingLayers, type CoeditingOptions} from './coeditingGeometry';
import {geometryIssue} from './learning/polygonEditing';
import type {Annotation, Dataset, Geometry, Tile} from './learning/types';
import {pointInPolygon} from './streetViewImages';
import {geometryHash} from './provenance';

export interface NativeTrainingLabelPlan {
  dataset: Dataset;
  tile: Tile;
  reviews: Record<string, Tile['review']>;
  annotationIds: Record<string, string>;
}

const LABEL_CLASSES = new Map<string, Annotation['classId']>([
  ['Sidewalk', 1], ['Not sidewalk', 0], ['Ignore', 255],
]);

/** A separate native column records explicit labels on the regional edit layer. */
export const REGIONAL_TRAINING_LABEL = 'training_label';

function labelFeatures(layers: CoeditingLayers, idKey: string, explicitOnly: boolean) {
  return [...featureIndex(layers.polygons, idKey)].filter(([, feature]) =>
    !explicitOnly || feature.properties[REGIONAL_TRAINING_LABEL] != null);
}

/** Small UI freshness marker; source resources and native code use their own checksums. */
export function nativePolygonSignature(layers: CoeditingLayers, tileId: string, options: CoeditingOptions = {}, explicitOnly = false): string {
  const {idKey} = coeditingNames(options);
  const features = labelFeatures(layers, idKey, explicitOnly).sort(([a], [b]) => a.localeCompare(b)).map(([id, feature]) => ({
    type: 'Feature' as const, geometry: feature.geometry,
    properties: {id, tileId, tile_id: explicitOnly ? tileId : feature.properties.tile_id,
      label: feature.properties[explicitOnly ? REGIONAL_TRAINING_LABEL : 'label'],
      annotation_id: feature.properties.annotation_id ?? null},
  }));
  return geometryHash({type: 'FeatureCollection', features, tileId});
}

function trainingGeometry(raw: any, tile: Tile): Geometry {
  if (raw?.type !== 'Polygon' && raw?.type !== 'MultiPolygon') {
    throw Error('Training labels need Polygon or MultiPolygon geometry.');
  }
  const parts = raw.type === 'Polygon' ? [raw.coordinates] : raw.coordinates;
  if (!Array.isArray(parts) || !parts.length) throw Error('A training polygon needs an outline.');
  const {bounds, crs} = tile.grid;
  const tolerance = Math.max(crs === 'EPSG:3857' ? 1e-8 : 1e-12,
    Math.max(1, ...bounds.map(Math.abs)) * Number.EPSILON * 32);
  const converted = parts.map((part: any) => {
    if (!Array.isArray(part) || !part.length) throw Error('A training polygon needs an outline.');
    return part.map((ring: any) => {
      if (!Array.isArray(ring) || ring.length < 4) throw Error('A polygon ring needs at least four positions.');
      return ring.map((position: any) => {
        if (!Array.isArray(position) || position.length < 2 || !position.every(Number.isFinite)
          || Math.abs(position[0]) > 180 || Math.abs(position[1]) >= 85.06) {
          throw Error('Native training polygons need finite longitude/latitude coordinates.');
        }
        let [x, y] = position;
        if (crs === 'EPSG:3857') {
          x = 6378137 * x * Math.PI / 180;
          y = 6378137 * Math.log(Math.tan(Math.PI / 4 + y * Math.PI / 360));
        }
        // Forward/inverse projection of a boundary can differ by a few
        // floating-point units. Preserve true out-of-tile geometry as an error.
        if (Math.abs(x - bounds[0]) <= tolerance) x = bounds[0];
        if (Math.abs(x - bounds[2]) <= tolerance) x = bounds[2];
        if (Math.abs(y - bounds[1]) <= tolerance) y = bounds[1];
        if (Math.abs(y - bounds[3]) <= tolerance) y = bounds[3];
        return [x, y, ...position.slice(2)];
      });
    });
  });
  const geometry: Geometry = {type: raw.type, coordinates: raw.type === 'Polygon' ? converted[0] : converted};
  if (shapeProblem(geometry)) throw Error('A training polygon has an invalid outline, hole, or overlapping part.');
  return geometry;
}

function contains(geometry: Geometry, point: [number, number]): boolean {
  const parts = geometry.type === 'Polygon' ? [geometry.coordinates] : geometry.coordinates;
  return parts.some((coordinates: any) => pointInPolygon(point, {type: 'Polygon', coordinates}));
}

/** Match class conflicts on the tile's sampling grid before the server saves it. */
function checkClassConflicts(tile: Tile): void {
  const [west, south, east, north] = tile.grid.bounds;
  const {width, height} = tile.grid;
  const occupied = new Int8Array(width * height).fill(-1);
  let work = 0;
  for (const annotation of tile.review.annotations) {
    if (annotation.classId === 255) continue;
    const parts = annotation.geometry.type === 'Polygon' ? [annotation.geometry.coordinates] : annotation.geometry.coordinates;
    const points = parts.flat(2) as number[][];
    const minX = Math.min(...points.map(point => point[0]));
    const maxX = Math.max(...points.map(point => point[0]));
    const minY = Math.min(...points.map(point => point[1]));
    const maxY = Math.max(...points.map(point => point[1]));
    const firstColumn = Math.max(0, Math.floor((minX - west) / (east - west) * width));
    const lastColumn = Math.min(width - 1, Math.floor((maxX - west) / (east - west) * width));
    const firstRow = Math.max(0, Math.floor((north - maxY) / (north - south) * height));
    const lastRow = Math.min(height - 1, Math.floor((north - minY) / (north - south) * height));
    work += (lastColumn - firstColumn + 1) * (lastRow - firstRow + 1) * points.length;
    if (work > 20000000) throw Error('The labels are too complex to validate in this view. Reduce their vertices before saving.');
    for (let row = firstRow; row <= lastRow; row++) {
      for (let column = firstColumn; column <= lastColumn; column++) {
        const point: [number, number] = [west + (column + .5) / width * (east - west), north - (row + .5) / height * (north - south)];
        if (!contains(annotation.geometry, point)) continue;
        const pixel = row * width + column;
        if (occupied[pixel] >= 0 && occupied[pixel] !== annotation.classId) {
          throw Error('Sidewalk and Not sidewalk polygons assign conflicting labels to the same training pixels.');
        }
        occupied[pixel] = annotation.classId;
      }
    }
  }
}

/** Build one complete tile review from committed native geometry; save acknowledges it. */
export function nativeTrainingLabels(
  layers: CoeditingLayers,
  dataset: Dataset,
  tileId: string,
  options: CoeditingOptions = {},
  explicitOnly = false,
): NativeTrainingLabelPlan {
  if (!['sidewalk-learning.dataset/v1','sidewalk-learning.workspace-view/v1'].includes(dataset?.schema)
    || !dataset.datasetId || !Array.isArray(dataset.tiles)) {
    throw Error('Load an authoritative Sidewalk training dataset before saving labels.');
  }
  if (dataset.classes?.['0'] !== 'background' || dataset.classes?.['1'] !== 'sidewalk'
    || dataset.classes?.['255'] !== 'ignore' || Object.keys(dataset.classes).length !== 3) {
    throw Error('The training dataset needs the explicit Sidewalk binary label classes.');
  }
  const tiles = dataset.tiles.filter(tile => tile.tileId === tileId);
  if (!tileId || tiles.length !== 1) throw Error('The training tile is missing or duplicated in this dataset.');
  const original = tiles[0];
  const context = layers.metadata;
  if (context && (context.datasetId !== dataset.datasetId || context.tileId !== tileId
    || context.sourceHash !== original.sourceHash || context.displayCRS !== 'EPSG:4326')) {
    throw Error('The native geometry and the training dataset belong to different source resources.');
  }
  const grid = original.grid;
  if (!grid || !['EPSG:4326', 'EPSG:3857'].includes(grid.crs)
    || grid.mapping !== 'north-up-pixel-is-area' || !Array.isArray(grid.bounds) || grid.bounds.length !== 4
    || !grid.bounds.every(Number.isFinite) || grid.bounds[0] >= grid.bounds[2] || grid.bounds[1] >= grid.bounds[3]
    || !Number.isInteger(grid.width) || !Number.isInteger(grid.height)
    || grid.width < 8 || grid.height < 8 || grid.width > 256 || grid.height > 256
    || typeof original.sourceHash !== 'string' || !original.sourceHash
    || !original.resources?.image || !original.resources?.mask || !original.resources?.confidence) {
    throw Error('The training tile needs its original aligned resources and a supported coordinate grid.');
  }
  const {idKey} = coeditingNames(options);
  const features = labelFeatures(layers, idKey, explicitOnly);
  const annotationIds: Record<string, string> = Object.create(null);
  const knownIds = new Set<string>();
  const annotations: Annotation[] = [];
  for (const [nativeId, feature] of features) {
    if (!explicitOnly && feature.properties.tile_id !== tileId) throw Error('A native polygon belongs to a different tile. Save matching tile geometry only.');
    const classId = LABEL_CLASSES.get(feature.properties[explicitOnly ? REGIONAL_TRAINING_LABEL : 'label']);
    if (classId === undefined) throw Error('Each training polygon needs a Sidewalk, Not sidewalk, or Ignore label.');
    const savedId = feature.properties.annotation_id;
    if (savedId != null && typeof savedId !== 'string') {
      throw Error('A saved annotation ID must be a nonempty text value.');
    }
    const annotationId = typeof savedId === 'string' && savedId.trim() ? savedId : `native:${tileId}:${nativeId}`;
    if (knownIds.has(annotationId)) throw Error('Two native polygons use the same training annotation ID.');
    knownIds.add(annotationId);
    annotationIds[nativeId] = annotationId;
    annotations.push({annotationId, classId, geometry: trainingGeometry(feature.geometry, original)});
  }
  annotations.sort((a, b) => a.annotationId.localeCompare(b.annotationId));
  const selected = annotations.some(annotation => annotation.classId !== 255);
  const tile: Tile = {...original, review: {...original.review, annotations,
    selected, decision: selected ? 'corrected' : 'pending', labelRule: 'positive-only'}};
  const issue = geometryIssue(tile);
  if (issue) throw Error(issue);
  checkClassConflicts(tile);
  return {
    dataset: {...dataset, tiles: dataset.tiles.map(value => value === original ? tile : value)},
    tile,
    reviews: {[tileId]: tile.review},
    annotationIds,
  };
}
