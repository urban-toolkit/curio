import React from 'react';
import type {ProposalItem} from './ProposalReview';
import type {SidewalkBehaviorData} from './recife/runtimeTypes';
import {
  createPredictionImageRenderer, emptyNativePredictionGallery, NATIVE_PREDICTION_GALLERY_SCHEMA,
  predictionImagePreviewPlan, type PredictionImageGrid, type PredictionReviewRows,
} from './recife/nativePredictionGallery';
import {NativeLivePredictionReviewPublisher, NativePredictionSelection} from './recife/nativePredictionReview';
import {assetUrl} from './recife/resourceResolver';
import binding from './binding.json';

export const galleryNodes = {
  adapterNodeId: 'west-loop-prediction-rows',
  nodeId: 'west-loop-prediction-review',
};

type Model = 'geoai' | 'sidewalk';
const modelNames = {geoai: 'GeoAI buildings', sidewalk: 'Sidewalk Stewards'};
const covered = new Set(binding.coveredTiles);
const EMPTY_ROWS = emptyNativePredictionGallery().data;
const MAX_IMAGE_CHARS = 8_000_000;
const TILE_PIXELS = 256;
const WORLD_HALF_WIDTH = Math.PI * 6378137;
const TILE_SPAN = 2 * WORLD_HALF_WIDTH / (2 ** 19);

/** Reconstruct the original inference grid from the same local orthophoto as Autark. */
async function inferenceImage(tileId: string, model: Model, signal: AbortSignal) {
  if (!covered.has(tileId)) throw Error('No imagery for this tile.');
  const [column, row] = tileId.split('_').map(Number);
  // GeoAI uses the 512 px window centered on the tile, including adjacent half tiles.
  const halfTile = model === 'geoai' ? 0.5 : 0;
  const tileCount = 1 + halfTile * 2;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = TILE_PIXELS * tileCount;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw Error('Prediction thumbnail drawing is unavailable.');
  ctx.fillStyle = '#e8e9ec';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const offsets = model === 'geoai' ? [-1, 0, 1] : [0];
  await Promise.all(offsets.flatMap(dy => offsets.map(async dx => {
    const x = column + dx, y = row + dy;
    if (!covered.has(`${x}_${y}`)) return;
    const response = await fetch(assetUrl(`${binding.imageryPath}/19/${x}/${y}.png`), {signal});
    if (!response.ok) throw Error('The prediction imagery could not be read.');
    const image = await createImageBitmap(await response.blob());
    try {
      signal.throwIfAborted();
      if (image.width !== TILE_PIXELS || image.height !== TILE_PIXELS) {
        throw Error('The prediction imagery does not match the tile grid.');
      }
      ctx.drawImage(image, (dx + halfTile) * TILE_PIXELS, (dy + halfTile) * TILE_PIXELS);
    } finally {
      image.close();
    }
  })));
  const west = (column - halfTile) * TILE_SPAN - WORLD_HALF_WIDTH;
  const north = WORLD_HALF_WIDTH - (row - halfTile) * TILE_SPAN;
  const grid: PredictionImageGrid = {
    crs: 'EPSG:3857', width: canvas.width, height: canvas.height,
    bounds: [west, north - tileCount * TILE_SPAN, west + tileCount * TILE_SPAN, north],
  };
  return {source: canvas.toDataURL('image/png'), grid};
}

export async function buildPredictionRows(tileId: string, model: Model, runId: string,
  items: ProposalItem[], signal: AbortSignal): Promise<PredictionReviewRows> {
  const rows = emptyNativePredictionGallery().data;
  if (!items.length) return rows;
  const {source, grid} = await inferenceImage(tileId, model, signal);
  const render = await createPredictionImageRenderer(source, grid, model === 'geoai'
    ? {stroke: '#0b6889', fill: '#57d5ff55'} : {stroke: '#8650c5', fill: '#9561d755'});
  let imageChars = 0;
  for (const item of items) {
    signal.throwIfAborted();
    const plan = predictionImagePreviewPlan(item.id, item.kind === 'building' ? 'polygon' : item.kind,
      item.feature.geometry, grid);
    const {imageUrl, overlayUrl} = await render(plan);
    imageChars += imageUrl.length + overlayUrl.length;
    if (imageChars > MAX_IMAGE_CHARS) throw Error('These proposals exceed the image gallery’s size limit. Review their full list in Model Studio.');
    rows.id.push(JSON.stringify([NATIVE_PREDICTION_GALLERY_SCHEMA, runId, model, tileId, item.id]));
    rows.proposal.push(item.label);
    rows.kind.push(item.kind === 'building' ? 'Building footprint' : item.kind === 'line' ? 'Network line' : 'Sidewalk polygon');
    rows.tile.push(tileId);
    rows.model.push(modelNames[model]);
    rows.image_url.push(imageUrl);
    rows.overlay_url.push(overlayUrl);
    rows.interacted.push('0');
  }
  return rows;
}

export function readRenderedProposal(frame: any, index: unknown, currentRows: PredictionReviewRows): string | undefined {
  if (frame?.dataType !== 'dataframe' || typeof index !== 'number' || !Number.isSafeInteger(index)
      || index < 0 || index >= currentRows.id.length) return;
  if (frame.data?.id?.[index] !== currentRows.id[index]
      || frame.data?.tile?.[index] !== currentRows.tile[index] || frame.data?.model?.[index] !== currentRows.model[index]) return;
  return JSON.parse(currentRows.id[index])[4];
}

export function PredictionGallery({data, tileId, model, runId, items, pending, onLocate}: {
  data: SidewalkBehaviorData; tileId: string | null; model: Model; runId: string; items: ProposalItem[];
  pending: boolean; onLocate: (id: string) => void;
}) {
  const key = tileId && runId && items.length && !pending ? JSON.stringify([tileId, model, runId]) : '';
  const [result, setResult] = React.useState<{key: string; rows?: PredictionReviewRows; error?: string}>();
  React.useEffect(() => {
    if (!key || !tileId) return;
    const controller = new AbortController();
    void buildPredictionRows(tileId, model, runId, items, controller.signal).then(rows => {
      if (!controller.signal.aborted) setResult({key, rows});
    }).catch(error => {
      if (!controller.signal.aborted) setResult({key, error: error instanceof Error ? error.message : String(error)});
    });
    return () => controller.abort();
  }, [key, items, model, runId, tileId]);
  const current = key && result?.key === key ? result : undefined;
  const rows = current?.rows ?? EMPTY_ROWS;
  const tileLabel = tileId ? `${modelNames[model]} · ${tileId}` : modelNames[model];
  const status = !tileId ? 'Zoom into a tile on Autark to see predictions.'
    : !covered.has(tileId) ? 'This tile is outside coverage.'
    : pending ? `Applying model · ${tileLabel}…`
    : !runId ? `Apply model in Model Studio to see ${tileLabel}.`
    : !items.length ? `No proposals · ${tileLabel}`
    : current?.error ?? 'Preparing prediction cards…';
  return <>
    <NativeLivePredictionReviewPublisher data={data} config={galleryNodes} rows={rows} emptyStatus={status}/>
    <NativePredictionSelection data={data} config={galleryNodes} frame={{data: rows}}
      resolveRow={(frame, index) => {
        const id = readRenderedProposal(frame, index, rows);
        return id ? {id} : undefined;
      }}
      onCardClick={onLocate}/>
  </>;
}
