
interface Layer {
  layerInfo: {id: string; typeLayer: string};
  layerRenderInfo?: {isSkip?: boolean};
}
export interface ReviewMap {
  canvas: HTMLCanvasElement;
  layerManager: {origin: number[]; layers: Layer[]};
  camera: {
    getEye(): number[];
    getWorldRayDirection(x: number, y: number): number[];
    getViewProjectionMatrix(): ArrayLike<number>;
    getFovyRadians(): number;
    getNear(): number;
    getFar(): number;
    resetCamera(up: number[], lookAt: number[], eye: number[]): void;
    resize(width: number, height: number): void;
  };
  renderer: {pixelWidth: number; pixelHeight: number};
  updateRenderInfo(id: string, settings: {isSkip: boolean}): void;
  requestRender(): void;
}
interface ReviewMapBridge {
  editMap(id: string): ReviewMap | undefined;
  editMapLayerId(id: string, table: string): string;
}

function reviewBridge() {
  return typeof window === 'undefined' ? undefined
    : (window as Window & {curioRecifeLiveMap?: ReviewMapBridge}).curioRecifeLiveMap;
}

export function currentReviewMap(mapId: string): ReviewMap | undefined {
  const map = reviewBridge()?.editMap(mapId);
  return map?.canvas.isConnected ? map : undefined;
}

/** Native editing tools own map clicks while their overlay is open. */
export function mapEditToolIsActive(mapId: string) {
  return Boolean(document.getElementById(mapId + 'resizable')?.querySelector('[data-testid="map-edit-overlay"]'));
}

const predictionTables = [
  'sidewalk_polygons', 'crossing_polygons', 'pedestrian_network_map',
  'editable_sidewalk_polygons', 'editable_crosswalk_polygons', 'editable_pedestrian_network',
  'typology_mask', 'building_footprint_proposals', 'sidewalk_stewards_proposals',
];

/** Keep model-derived hints outside the review crop hidden in the blind aerial pass. */
export function hidePredictions(mapId: string, map: ReviewMap) {
  const bridge = reviewBridge();
  const ids = new Set(predictionTables.flatMap(table => [table, bridge?.editMapLayerId?.(mapId, table)]));
  const hidden = map.layerManager.layers.filter(layer => ids.has(layer.layerInfo.id) && !layer.layerRenderInfo?.isSkip);
  for (const layer of hidden) map.updateRenderInfo(layer.layerInfo.id, {isSkip: true});
  if (hidden.length) map.requestRender();
  return () => {
    if (!map.canvas.isConnected) return;
    for (const layer of hidden) {
      if (map.layerManager.layers.includes(layer)) map.updateRenderInfo(layer.layerInfo.id, {isSkip: false});
    }
    if (hidden.length) map.requestRender();
  };
}
