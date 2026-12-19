import intersect from '@turf/intersect';
import type {CoeditingCollection, CoeditingFeature, CoeditingLayers, CoeditingOptions} from './coeditingGeometry';
import {coeditingNames, featureIndex} from './coeditingGeometry';
import type {Tile} from './learning/types';
import {clipNetworkToBounds, featureBounds, type Bounds} from './sidewalkEditOperations';

interface IndexedFeature {
  feature: CoeditingFeature;
  bounds: Bounds;
}
interface RegionalNativeIndex {
  polygons: IndexedFeature[];
  network: IndexedFeature[];
}

const RADIUS = 6378137;
const RAD = Math.PI / 180;

function gridToMap([x, y]: number[]): [number, number] {
  return [x / RADIUS / RAD, (2 * Math.atan(Math.exp(y / RADIUS)) - Math.PI / 2) / RAD];
}

function mapToGrid([lon, lat]: number[]): [number, number] {
  return [RADIUS * lon * RAD, RADIUS * Math.log(Math.tan(Math.PI / 4 + lat * RAD / 2))];
}

export function tileMapBounds(grid: Tile['grid']): Bounds {
  const {bounds, crs} = grid;
  if (!bounds.every(Number.isFinite) || bounds[0] >= bounds[2] || bounds[1] >= bounds[3]) {
    throw Error('Training resources have invalid tile bounds.');
  }
  if (crs === 'EPSG:4326') return bounds;
  if (crs !== 'EPSG:3857') throw Error('Training resources use an unsupported tile grid.');
  return [...gridToMap(bounds.slice(0, 2)), ...gridToMap(bounds.slice(2))];
}

function indexFeatures(collection: CoeditingCollection): IndexedFeature[] {
  return collection.features.flatMap(feature => {
    const bounds = featureBounds(feature);
    return bounds?.every(Number.isFinite) ? [{feature, bounds}] : [];
  });
}

/** Build bounding boxes once per committed Map Editor artifact. */
export function indexRegionalNativeLayers(layers: CoeditingLayers): RegionalNativeIndex {
  return {polygons: indexFeatures(layers.polygons), network: indexFeatures(layers.network)};
}

const overlaps = (left: Bounds, right: Bounds): boolean =>
  left[0] <= right[2] && right[0] <= left[2] && left[1] <= right[3] && right[1] <= left[3];
const within = (inner: Bounds, outer: Bounds): boolean =>
  inner[0] >= outer[0] && inner[1] >= outer[1] && inner[2] <= outer[2] && inner[3] <= outer[3];

function transformPolygon(geometry: CoeditingFeature['geometry'], point: (value: number[]) => number[]) {
  const polygons = geometry.type === 'Polygon' ? [geometry.coordinates] : geometry.coordinates;
  const transformed = polygons.map((polygon: number[][][]) => polygon.map(ring => ring.map(point)));
  return {...geometry, coordinates: geometry.type === 'Polygon' ? transformed[0] : transformed};
}

function clipArea(feature: CoeditingFeature, grid: Tile['grid']): CoeditingFeature | null {
  const [west, south, east, north] = grid.bounds;
  const rectangle = {
    type: 'Feature' as const, properties: {},
    geometry: {type: 'Polygon' as const, coordinates: [[[west, south], [east, south], [east, north], [west, north], [west, south]]]},
  };
  const projected = grid.crs === 'EPSG:3857' ? {...feature, geometry: transformPolygon(feature.geometry, mapToGrid)} : feature;
  const clipped = intersect({type: 'FeatureCollection', features: [projected, rectangle]});
  if (!clipped) return null;
  const geometry = grid.crs === 'EPSG:3857' ? transformPolygon(clipped.geometry, gridToMap) : clipped.geometry;
  return {...feature, geometry};
}

function clipLine(feature: CoeditingFeature, bounds: Bounds): CoeditingFeature | null {
  const paths = feature.geometry.type === 'MultiLineString' ? feature.geometry.coordinates : [feature.geometry.coordinates];
  const lines = clipNetworkToBounds({type: 'FeatureCollection', features: paths.map((coordinates: number[][]) =>
    ({...feature, geometry: {type: 'LineString', coordinates}}))}, bounds).features
    .map(part => part.geometry).flatMap(geometry => geometry?.type === 'LineString' ? [geometry.coordinates] : []);
  if (lines.length === 0) return null;
  return {...feature, geometry: lines.length === 1
    ? {type: 'LineString', coordinates: lines[0]} : {type: 'MultiLineString', coordinates: lines}};
}

function scopeFeatures(entries: IndexedFeature[], bounds: Bounds, clip: (feature: CoeditingFeature) => CoeditingFeature | null): CoeditingCollection {
  const features = entries.filter(entry => overlaps(entry.bounds, bounds)).flatMap(entry => {
    const scoped = within(entry.bounds, bounds) ? entry.feature : clip(entry.feature);
    return scoped ? [scoped] : [];
  });
  return {type: 'FeatureCollection', features};
}

/** Inspect immutable tile-local copies. Never clip the actual Map Editor geometry or change its feature IDs. */
export function scopeRegionalNativeLayers(index: RegionalNativeIndex, tile: Tile, options: CoeditingOptions = {}): CoeditingLayers {
  const bounds = tileMapBounds(tile.grid);
  const polygons = scopeFeatures(index.polygons, bounds, feature => clipArea(feature, tile.grid));
  const network = scopeFeatures(index.network, bounds, feature => clipLine(feature, bounds));
  const {idKey} = coeditingNames(options);
  featureIndex(polygons, idKey);
  featureIndex(network, idKey);
  return {polygons, network};
}
