import type {NativePredictionCandidate, NativePredictionReference} from './nativeLearningTypes';
import type {Tile} from './learning/types';
import {imageDataUrl} from './learning/TileImage';

export const NATIVE_PREDICTION_GALLERY_SCHEMA = 'sidewalk-learning.prediction-gallery/v1';
const COLUMNS = ['proposal', 'kind', 'tile', 'model', 'id', 'image_url', 'overlay_url', 'interacted'] as const;
const MAX_CANDIDATES = 256;
const MAX_IMAGE_CHARS = 8_000_000;
const SIDE = 160;
const THUMBNAIL_HEIGHT = 90;
// Native Simple View uses object-fit: cover: two images share a 160 px
// card, while an overlay-only card gives one image the whole width.
const SAFE_WIDTH = 76;
const SAFE_HEIGHT = 86;
type PixelPoint = [number, number];
type PixelGeometry = {type: 'Polygon' | 'MultiPolygon' | 'LineString'; coordinates: any};
export interface NativePredictionPreviewPlan {
  id: string;
  kind: NativePredictionCandidate['kind'];
  geometry: PixelGeometry;
  crop: {x: number; y: number; width: number; height: number};
  focus: {x: number; y: number};
  sourceWidth: number;
  sourceHeight: number;
  thumbnailSize: number;
  vertexCount: number;
}
export interface NativePredictionGalleryFrame {
  dataType: 'dataframe';
  data: PredictionReviewRows;
  sidewalkPredictionGallery: {schema: string; reference: NativePredictionReference | null};
}
export type PredictionReviewRows = Record<typeof COLUMNS[number], string[]>;
export type PredictionImageGrid = Pick<Tile['grid'], 'bounds' | 'width' | 'height' | 'crs'>;

export type NativePredictionPreviewRenderer = (plan: NativePredictionPreviewPlan) => Promise<{imageUrl: string; overlayUrl: string}>;

function referenceIdentity(reference: NativePredictionReference): unknown[] {
  const keys = ['runId', 'tileId', 'datasetVersion', 'sourceHash', 'modelVersion', 'editorCodeHash', 'polygonSignature'] as const;
  if (!reference || keys.some(key => typeof reference[key] !== 'string' || !reference[key] || reference[key].length > 512)) {
    throw Error('Prediction preview is missing its immutable request identity.');
  }
  if (reference.requestHash !== undefined && (typeof reference.requestHash !== 'string' || !reference.requestHash || reference.requestHash.length > 512)) {
    throw Error('Prediction preview has an invalid request identity.');
  }
  return [...keys.map(key => reference[key]), reference.requestHash ?? null];
}

/** Includes every field used to validate the saved prediction, not its row position. */
export function nativePredictionRowId(reference: NativePredictionReference, candidateId: string): string {
  if (typeof candidateId !== 'string' || !candidateId || candidateId.length > 2048) throw Error('Prediction proposal has no stable identifier.');
  return JSON.stringify([NATIVE_PREDICTION_GALLERY_SCHEMA, ...referenceIdentity(reference), candidateId]);
}

export function emptyNativePredictionGallery(): NativePredictionGalleryFrame {
  return {dataType: 'dataframe', data: Object.fromEntries(COLUMNS.map(name => [name, []])) as unknown as PredictionReviewRows,
    sidewalkPredictionGallery: {schema: NATIVE_PREDICTION_GALLERY_SCHEMA, reference: null}};
}

function validateTile(reference: NativePredictionReference, tile: Tile): void {
  referenceIdentity(reference);
  if (!tile || tile.tileId !== reference.tileId || tile.sourceHash !== reference.sourceHash) {
    throw Error('Prediction previews do not match the selected tile resources.');
  }
  const grid = tile.grid;
  if (!grid || !['EPSG:4326', 'EPSG:3857'].includes(grid.crs)
    || grid.mapping !== 'north-up-pixel-is-area'
    || !Array.isArray(grid.bounds) || grid.bounds.length !== 4 || !grid.bounds.every(Number.isFinite)
    || grid.bounds[2] <= grid.bounds[0] || grid.bounds[3] <= grid.bounds[1]
    || !Number.isSafeInteger(grid.width) || !Number.isSafeInteger(grid.height)
    || grid.width < 1 || grid.height < 1 || grid.width > 4096 || grid.height > 4096) {
    throw Error('Prediction previews require a bounded north-up tile grid.');
  }
}

function validateCandidate(candidate: NativePredictionCandidate, reference: NativePredictionReference): void {
  nativePredictionRowId(reference, candidate.id);
  const properties = candidate.feature?.properties;
  if (!properties || properties.tile_id !== reference.tileId || properties.prediction_run_id !== reference.runId
    || properties.prediction_model_version !== reference.modelVersion) {
    throw Error('A prediction proposal belongs to different tile or model resources.');
  }
  if (candidate.kind === 'polygon' ? !['Polygon', 'MultiPolygon'].includes(candidate.feature?.geometry?.type)
    : candidate.kind !== 'line' || candidate.feature?.geometry?.type !== 'LineString') {
    throw Error('Prediction previews only support polygons and network lines.');
  }
}

/** Project display-CRS geometry into the original image grid and keep the crop inside it. */
export function nativePredictionPreviewPlan(candidate: NativePredictionCandidate, reference: NativePredictionReference, tile: Tile): NativePredictionPreviewPlan {
  validateTile(reference, tile);
  validateCandidate(candidate, reference);
  return predictionImagePreviewPlan(candidate.id, candidate.kind, candidate.feature.geometry, tile.grid);
}

export function predictionImagePreviewPlan(id: string, kind: NativePredictionCandidate['kind'], input: PixelGeometry,
  grid: PredictionImageGrid): NativePredictionPreviewPlan {
  const {bounds, width, height, crs} = grid;
  const points: PixelPoint[] = [];
  const point = (coordinate: any): PixelPoint => {
    if (!Array.isArray(coordinate) || coordinate.length < 2 || !coordinate.every(Number.isFinite)
      || Math.abs(coordinate[0]) > 180 || Math.abs(coordinate[1]) > 85.05112878) {
      throw Error('A prediction preview contains invalid display coordinates.');
    }
    const lon = coordinate[0], lat = coordinate[1];
    const x = crs === 'EPSG:3857' ? lon * Math.PI / 180 * 6378137 : lon;
    const y = crs === 'EPSG:3857' ? Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360)) * 6378137 : lat;
    const pixel: PixelPoint = [(x - bounds[0]) / (bounds[2] - bounds[0]) * width,
      (bounds[3] - y) / (bounds[3] - bounds[1]) * height];
    const tolerance = Math.max(width, height) * 1e-6;
    if (pixel[0] < -tolerance || pixel[0] > width + tolerance || pixel[1] < -tolerance || pixel[1] > height + tolerance) {
      throw Error('A prediction preview lies outside its original image grid.');
    }
    pixel[0] = Math.max(0, Math.min(width, pixel[0]));
    pixel[1] = Math.max(0, Math.min(height, pixel[1]));
    points.push(pixel);
    if (points.length > 20000) throw Error('Prediction preview geometry is too large.');
    return pixel;
  };
  const line = (coordinates: any, ring = false): PixelPoint[] => {
    if (!Array.isArray(coordinates) || coordinates.length < (ring ? 4 : 2)) throw Error('A prediction preview has incomplete geometry.');
    const pixels = coordinates.map(point);
    if (ring && (pixels[0][0] !== pixels[pixels.length - 1][0] || pixels[0][1] !== pixels[pixels.length - 1][1])) {
      throw Error('A prediction preview polygon has an open ring.');
    }
    return pixels;
  };
  const polygon = (coordinates: any): PixelPoint[][] => {
    if (!Array.isArray(coordinates) || !coordinates.length) throw Error('A prediction preview polygon is empty.');
    return coordinates.map((ring: any) => line(ring, true));
  };
  const coordinates = input.type === 'LineString' ? line(input.coordinates)
    : input.type === 'Polygon' ? polygon(input.coordinates)
    : Array.isArray(input.coordinates) && input.coordinates.length ? input.coordinates.map(polygon)
    : (() => {throw Error('A prediction preview polygon is empty.');})();
  const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const focus = {x: (minX + maxX) / 2, y: (minY + maxY) / 2};
  const side = Math.max(Math.min(24, width, height), (maxX - minX) * 1.4 + 12, (maxY - minY) * 1.4 + 12);
  const cropWidth = Math.min(width, Math.ceil(side)), cropHeight = Math.min(height, Math.ceil(side));
  const crop = {x: Math.max(0, Math.min(width - cropWidth, Math.floor((minX + maxX - cropWidth) / 2))),
    y: Math.max(0, Math.min(height - cropHeight, Math.floor((minY + maxY - cropHeight) / 2))), width: cropWidth, height: cropHeight};
  return {id, kind, geometry: {type: input.type, coordinates}, crop, focus,
    sourceWidth: width, sourceHeight: height, thumbnailSize: SIDE, vertexCount: points.length};
}

export async function createPredictionImageRenderer(source: string, grid: PredictionImageGrid,
  palette = {stroke: '#8650c5', fill: '#9561d755'}): Promise<NativePredictionPreviewRenderer> {
  if (typeof document === 'undefined' || typeof Image === 'undefined') throw Error('Prediction thumbnails require an image-capable browser.');
  if (typeof source !== 'string' || !/^data:image\/(png|jpeg|webp);base64,/.test(source) || source.length > MAX_IMAGE_CHARS) {
    throw Error('Prediction previews require a bounded local tile image.');
  }
  // Decode exactly once; every card uses this same original image.
  const image = await new Promise<HTMLImageElement>((resolve, reject) => {
    const img = new Image();
    const timer = setTimeout(() => reject(Error('The prediction preview image could not be decoded.')), 10000);
    img.onload = () => {clearTimeout(timer);resolve(img);};
    img.onerror = () => {clearTimeout(timer);reject(Error('The prediction preview image could not be decoded.'));};
    img.src = source;
  });
  if (image.naturalWidth !== grid.width || image.naturalHeight !== grid.height) {
    throw Error('Prediction previews do not match the original image dimensions.');
  }
  return async plan => {
    const draw = (overlay: boolean) => {
      const canvas = document.createElement('canvas');canvas.width = SIDE;canvas.height = THUMBNAIL_HEIGHT;
      const ctx = canvas.getContext('2d');if (!ctx) throw Error('Prediction thumbnail drawing is unavailable.');
      ctx.fillStyle = '#e8e9ec';ctx.fillRect(0, 0, SIDE, THUMBNAIL_HEIGHT);
      const crop = plan.crop, scale = Math.min(SAFE_WIDTH / crop.width, SAFE_HEIGHT / crop.height);
      const dw = crop.width * scale, dh = crop.height * scale;
      // Focus stays at the bitmap centre even when the honest source crop
      // touches a tile edge. Neutral padding fills the unavailable context.
      const dx = SIDE / 2 - (plan.focus.x - crop.x) * scale;
      const dy = THUMBNAIL_HEIGHT / 2 - (plan.focus.y - crop.y) * scale;
      ctx.drawImage(image, crop.x, crop.y, crop.width, crop.height, dx, dy, dw, dh);
      if (overlay) {
        ctx.save();ctx.beginPath();ctx.rect(dx, dy, dw, dh);ctx.clip();
        ctx.translate(dx, dy);ctx.scale(scale, scale);ctx.translate(-crop.x, -crop.y);
        ctx.strokeStyle = palette.stroke;ctx.fillStyle = palette.fill;ctx.lineWidth = (plan.kind === 'polygon' ? 2 : 3) / scale;
        ctx.lineJoin = 'round';ctx.lineCap = 'round';ctx.beginPath();
        const drawLine = (points: PixelPoint[], closed: boolean) => {
          ctx.moveTo(points[0][0], points[0][1]);points.slice(1).forEach(p => ctx.lineTo(p[0], p[1]));if (closed) ctx.closePath();
        };
        if (plan.geometry.type === 'LineString') drawLine(plan.geometry.coordinates, false);
        else {
          const polygons = plan.geometry.type === 'Polygon' ? [plan.geometry.coordinates] : plan.geometry.coordinates;
          polygons.forEach((rings: PixelPoint[][]) => rings.forEach(ring => drawLine(ring, true)));
          ctx.fill('evenodd');
        }
        ctx.stroke();ctx.restore();
      }
      return canvas.toDataURL('image/jpeg', .86);
    };
    return {imageUrl: draw(false), overlayUrl: draw(true)};
  };
}

/** Produce ordinary native Simple View rows, without changing any editor geometry. */
export async function buildNativePredictionGallery(
  candidates: NativePredictionCandidate[], reference: NativePredictionReference, tile: Tile,
  options: {renderPreview?: NativePredictionPreviewRenderer} = {},
): Promise<NativePredictionGalleryFrame> {
  validateTile(reference, tile);
  if (!Array.isArray(candidates) || candidates.length > MAX_CANDIDATES || new Set(candidates.map(c => c.id)).size !== candidates.length) {
    throw Error('Prediction previews contain too many proposals or duplicate identifiers.');
  }
  const plans: NativePredictionPreviewPlan[] = [];let vertices = 0;
  for (const candidate of candidates) {
    const plan = nativePredictionPreviewPlan(candidate, reference, tile);vertices += plan.vertexCount;
    if (vertices > 20000) throw Error('Prediction preview geometry is too large.');
    plans.push(plan);
  }
  const frame = emptyNativePredictionGallery();frame.sidewalkPredictionGallery.reference = {...reference};
  if (!candidates.length) return frame;
  const render = options.renderPreview ?? await createPredictionImageRenderer(imageDataUrl(tile), tile.grid);
  let imageChars = 0;
  for (let index = 0; index < candidates.length; index++) {
    const candidate = candidates[index], images = await render(plans[index]);
    if (![images.imageUrl, images.overlayUrl].every(url => typeof url === 'string' && /^data:image\/(png|jpeg|webp);base64,/.test(url))) {
      throw Error('Prediction preview renderer returned an invalid thumbnail.');
    }
    imageChars += images.imageUrl.length + images.overlayUrl.length;
    if (imageChars > MAX_IMAGE_CHARS) throw Error('Prediction thumbnails exceed the preview size limit.');
    const row = {proposal: `${candidate.kind === 'polygon' ? 'Polygon' : 'Line'} ${index + 1}`, kind: candidate.kind,
      tile: tile.tileId, model: reference.modelVersion.slice(0, 12), id: nativePredictionRowId(reference, candidate.id),
      image_url: images.imageUrl, overlay_url: images.overlayUrl, interacted: '0'};
    for (const name of COLUMNS) frame.data[name].push(row[name]);
  }
  return frame;
}

/** Every shared output table is spatially readable; the native helper removes
 * geometry again before handing ordinary image rows to Simple View. */
export function nativePredictionGalleryLayer(
  frame: NativePredictionGalleryFrame, candidates: NativePredictionCandidate[] = [], reference?: NativePredictionReference,
) {
  const ids = frame?.data?.id;
  if (!Array.isArray(ids) || COLUMNS.some(name => !Array.isArray(frame.data[name]) || frame.data[name].length !== ids.length)) {
    throw Error('Prediction preview columns do not describe the same rows.');
  }
  const features = ids.map((_id, index) => {
    if (!reference) throw Error('Prediction preview geometry needs its current request identity.');
    const candidate = resolveNativePredictionRow(frame, index, reference, candidates);
    if (!candidate) throw Error('Prediction preview geometry does not match the current proposal rows.');
    return {type: 'Feature', geometry: JSON.parse(JSON.stringify(candidate.feature.geometry)),
      properties: Object.fromEntries(COLUMNS.map(name => [name, frame.data[name][index]]))};
  });
  return {dataType: 'geodataframe' as const, layerName: 'sidewalk_prediction_previews', data: {
    type: 'FeatureCollection', features, crs: {type: 'name', properties: {name: 'urn:ogc:def:crs:EPSG::4326'}},
  }};
}

/** Resolve only rows from the current immutable request; never index into the candidate list. */
export function resolveNativePredictionRow(
  frame: unknown, index: unknown, reference: NativePredictionReference, candidates: NativePredictionCandidate[],
): NativePredictionCandidate | undefined {
  try {
    const value = frame as NativePredictionGalleryFrame;
    if (!value || value.dataType !== 'dataframe' || !Number.isSafeInteger(index) || (index as number) < 0) return;
    // pandas preserves the columns, not package-only sidecars. The row ID is
    // the complete authority; when a sidecar survived it must agree as well.
    const sidecar = value.sidewalkPredictionGallery;
    if (sidecar && (sidecar.schema !== NATIVE_PREDICTION_GALLERY_SCHEMA || !sidecar.reference
      || JSON.stringify(referenceIdentity(sidecar.reference)) !== JSON.stringify(referenceIdentity(reference)))) return;
    const data = value.data, at = index as number;
    const column = (name: string): unknown[] | undefined => {
      const raw = (data as any)?.[name];
      if (Array.isArray(raw)) return raw;
      if (!raw || typeof raw !== 'object') return;
      const length = Object.keys(raw).length;
      if (Array.from({length}, (_, i) => i).some(i => !Object.prototype.hasOwnProperty.call(raw, String(i)))) return;
      return Array.from({length}, (_, i) => raw[String(i)]);
    };
    const ids = column('id'), kinds = column('kind'), tiles = column('tile'), models = column('model');
    if (!ids || at >= ids.length || !kinds || !tiles || !models
      || [kinds, tiles, models].some(values => values.length !== ids.length)) return;
    const id = ids[at];
    const candidate = candidates.find(item => nativePredictionRowId(reference, item.id) === id);
    if (!candidate || tiles[at] !== reference.tileId || kinds[at] !== candidate.kind
      || models[at] !== reference.modelVersion.slice(0, 12)) return;
    validateCandidate(candidate, reference);
    return candidate;
  } catch {return;}
}
