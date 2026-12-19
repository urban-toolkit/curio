interface Layer {
  layerInfo: {id: string; typeLayer?: string; zIndex: number};
}

interface MapWithLayers {
  layerManager: {layers: Layer[]};
  requestRender(): void;
}

/** Native vertex handles get new layers while dragging. The new layers can
 * re-sort the XYZ raster by insertion order, covering the network. */
export function keepDetailedImageryBelowVectors(map: MapWithLayers): void {
  const {layers} = map.layerManager;
  const firstVectorIndex = layers.findIndex(layer => layer.layerInfo.typeLayer !== 'raster');
  if (firstVectorIndex === -1) return;
  const detailIndex = layers.findIndex(({layerInfo}) =>
    layerInfo.typeLayer === 'raster' && /^Detailed imagery(?: \d+)?$/.test(layerInfo.id));
  if (detailIndex === -1) return;

  const detail = layers[detailIndex];
  const firstVector = layers[firstVectorIndex];
  const needsMoving = detailIndex > firstVectorIndex;
  if (!needsMoving && detail.layerInfo.zIndex < firstVector.layerInfo.zIndex) return;
  detail.layerInfo.zIndex = firstVector.layerInfo.zIndex - 0.25;
  if (needsMoving) {
    layers.splice(detailIndex, 1);
    layers.splice(firstVectorIndex, 0, detail);
  }
  map.requestRender();
}
