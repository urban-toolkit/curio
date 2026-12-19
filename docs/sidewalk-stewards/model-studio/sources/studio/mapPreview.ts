import React from 'react';
import difference from '@turf/difference';
import {liveMapBridge} from './recife/liveTileHighlights';
import type {CoeditingCollection, CoeditingFeature} from './recife/coeditingGeometry';
import type {NativePredictionCandidate} from './recife/nativeLearningTypes';
import type {ProposalItem} from './ProposalReview';

type Point = [number, number];
type PreviewType = 'sidewalks' | 'added' | 'removed' | 'network' | 'buildings' | 'locatedArea' | 'locatedLine';

export type PreviewLayer = {
  type: PreviewType;
  features: CoeditingFeature[];
  emphasized?: boolean;
};

type Map = NonNullable<ReturnType<NonNullable<ReturnType<typeof liveMapBridge>>['editMap']>>;
type Color = {r: number; g: number; b: number; alpha: number};
type Appearance = {title: string; color: Color; outline: Color; geometry: 'polygons' | 'polylines'};

export const appearances: Record<PreviewType, Appearance> = {
  sidewalks: {title: 'Sidewalk proposals', color: {r: 32, g: 224, b: 174, alpha: 1},
    outline: {r: 0, g: 57, b: 48, alpha: 1}, geometry: 'polygons'},
  added: {title: 'Added sidewalk', color: {r: 32, g: 224, b: 174, alpha: 1},
    outline: {r: 0, g: 57, b: 48, alpha: 1}, geometry: 'polygons'},
  removed: {title: 'Removed sidewalk', color: {r: 250, g: 93, b: 117, alpha: 1},
    outline: {r: 90, g: 16, b: 34, alpha: 1}, geometry: 'polygons'},
  network: {title: 'Proposed network', color: {r: 225, g: 186, b: 255, alpha: 1},
    outline: {r: 56, g: 32, b: 94, alpha: 1}, geometry: 'polylines'},
  buildings: {title: 'Proposed buildings', color: {r: 87, g: 213, b: 255, alpha: 1},
    outline: {r: 11, g: 52, b: 82, alpha: 1}, geometry: 'polygons'},
  locatedArea: {title: 'Located proposal', color: {r: 183, g: 249, b: 241, alpha: 1},
    outline: {r: 255, g: 255, b: 255, alpha: 1}, geometry: 'polygons'},
  locatedLine: {title: 'Located network line', color: {r: 245, g: 223, b: 255, alpha: 1},
    outline: {r: 56, g: 32, b: 94, alpha: 1}, geometry: 'polylines'},
};

const ids = Object.values(appearances).map(({title}) => `Preview · ${title}`);

type Area = {type: 'Polygon' | 'MultiPolygon'; coordinates: any};

function polygonParts(shapes: Area[]) {
  return shapes.flatMap(shape => shape.type === 'Polygon' ? [shape.coordinates] : shape.coordinates);
}

function subtract(left: Area[], right: Area[]): CoeditingFeature[] {
  if (!left.length) return [];
  if (!right.length) return left.map(geometry => ({type: 'Feature', properties: {}, geometry}));
  const areas = (shapes: Area[]) => ({
    type: 'Feature' as const, properties: {},
    geometry: {type: 'MultiPolygon' as const, coordinates: polygonParts(shapes)},
  });
  const result = difference({type: 'FeatureCollection', features: [areas(left), areas(right)]});
  return result ? [result] : [];
}

/** Show changes relative to the exact Tile2Net mask supplied to the model. */
export function sidewalkChanges(original: Area[], candidates: NativePredictionCandidate[]): PreviewLayer[] {
  const polygons = candidates.filter(candidate => candidate.kind === 'polygon').map(candidate => candidate.feature.geometry as Area);
  return [
    {type: 'added', features: subtract(polygons, original)},
    {type: 'removed', features: subtract(original, polygons)},
  ];
}

/** Draw the same features that the list displays and passes to Map Editor. */
export function proposalPreview(items: ProposalItem[], selected: ReadonlySet<string>, selectedOnly: boolean,
  located?: ProposalItem): PreviewLayer[] {
  const visible = selectedOnly ? items.filter(item => selected.has(item.id)) : items;
  const others = visible.filter(item => item.id !== located?.id);
  return [
    {type: 'sidewalks', features: others.filter(item => item.kind === 'polygon').map(item => item.feature), emphasized: selectedOnly},
    {type: 'network', features: others.filter(item => item.kind === 'line').map(item => item.feature), emphasized: selectedOnly},
    {type: 'buildings', features: others.filter(item => item.kind === 'building').map(item => item.feature)},
    ...(located ? [{type: located.kind === 'line' ? 'locatedLine' as const : 'locatedArea' as const,
      features: [located.feature], emphasized: true}] : []),
  ];
}

function projectCoordinates(value: Point | unknown[], project: (point: Point) => Point): any {
  return typeof value[0] === 'number' ? project(value as Point)
    : (value as unknown[][]).map(part => projectCoordinates(part, project));
}

function replacePreview(map: Map, layers: PreviewLayer[], project: (point: Point) => Point) {
  const stack = map.layerManager.layers;
  const original = stack.filter(layer => !ids.includes(layer.layerInfo.id))
    .map(layer => ({layer, z: layer.layerInfo.zIndex}));
  for (const id of ids) if (map.layerManager.searchByLayerId(id)) map.removeLayer(id);
  const added = [];
  let z = Math.max(0, ...original.map(entry => entry.z));
  for (const {type, features, emphasized} of layers) {
    if (!features.length) continue;
    const {title, color, outline, geometry} = appearances[type];
    const id = `Preview · ${title}`;
    const collection: CoeditingCollection = {type: 'FeatureCollection', features: features.map(feature => ({
      ...feature, geometry: {...feature.geometry, coordinates: projectCoordinates(feature.geometry.coordinates, project)},
    }))};
    map.loadCollection(id, {collection, type: geometry});
    map.updateRenderInfo(id, {
      color, strokeColor: outline,
      opacity: type === 'sidewalks' ? (emphasized ? .7 : .45) : geometry === 'polygons' ? .72 : 1,
      polylinesWidth: emphasized ? 1.3 : .8, showBorders: true, isColorMap: false, isPick: false,
    });
    const layer = map.layerManager.searchByLayerId(id);
    if (layer) {
      layer.layerInfo.zIndex = ++z;
      added.push(layer);
    }
  }
  for (const {layer, z: previous} of original) layer.layerInfo.zIndex = previous;
  map.layerManager.layers.splice(0, map.layerManager.layers.length, ...original.map(entry => entry.layer), ...added);
  if (added.length) map.canvas.dataset.curioModelPreview = added.map(layer => layer.layerInfo.id).join(' | ');
  else delete map.canvas.dataset.curioModelPreview;
  map.requestRender();
}

/** Lifetimes belong to this package; saved geometry and native map settings stay separate. */
export function useMapPredictionPreview(mapId: string | undefined, layers: PreviewLayer[]) {
  const bridge = liveMapBridge(true);
  const latest = React.useRef(layers);
  latest.current = layers;
  const scheduleRef = React.useRef<() => void>(() => {});
  const [error, setError] = React.useState('');

  React.useEffect(() => {
    if (!bridge || !mapId) return;
    let previous: Map | undefined;
    let drawn: PreviewLayer[] | undefined;
    let frame = 0;
    function draw() {
      frame = 0;
      const map = bridge!.editMap(mapId!);
      const next = latest.current;
      if (map !== previous) {
        if (previous?.canvas.isConnected && drawn?.some(layer => layer.features.length)) {
          replacePreview(previous, [], bridge!.toMercator);
        }
        previous = map;
        drawn = undefined;
      }
      if (!map?.canvas.isConnected || drawn === next) return;
      try {
        if (drawn?.some(layer => layer.features.length) || next.some(layer => layer.features.length)) {
          replacePreview(map, next, bridge!.toMercator);
        }
        drawn = next;
        setError('');
      } catch (problem) {
        replacePreview(map, [], bridge!.toMercator);
        drawn = next;
        setError(problem instanceof Error ? problem.message : 'Could not draw the map preview.');
      }
    }
    function schedule() {
      if (!frame) frame = requestAnimationFrame(draw);
    }
    scheduleRef.current = schedule;
    const unsubscribe = bridge.onMapSession(mapId, schedule);
    schedule();
    return () => {
      unsubscribe();
      if (frame) cancelAnimationFrame(frame);
      scheduleRef.current = () => {};
      if (previous?.canvas.isConnected && drawn?.some(layer => layer.features.length)) replacePreview(previous, [], bridge.toMercator);
    };
  }, [bridge, mapId]);

  React.useEffect(() => {scheduleRef.current();}, [layers]);
  return error || (!bridge && layers.some(layer => layer.features.length) ? 'The Autark preview is unavailable in this map session.' : '');
}
