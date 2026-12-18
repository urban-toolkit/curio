import {useLayoutEffect, useRef, useState} from 'react';
import {currentReviewMap, hidePredictions, mapEditToolIsActive, type ReviewMap} from './typologyReviewMap';
import {cropOf, cropPixels, tilePixels, type ReviewCrop} from './reviewCrop';
import {MAX_OUTLINE_POINTS, usableOutline, type ReviewMark} from './typologySwipeRecords';

type Coordinate = [number, number];
type MarkMode = ReviewMark['kind'];
type AreaLocation = Extract<ReviewMark, {kind: 'area'}>;

interface GestureStart {
  id: number;
  start: Coordinate;
  clientX: number;
  clientY: number;
}
type MarkGesture = GestureStart & (
  | {mode: 'point'}
  | {mode: 'area'; end: Coordinate}
  | {mode: 'outline'; points: Coordinate[]; spacing: number}
);

interface Options {
  mapId: string;
  caseId: string;
  tileId?: string;
  imageUrl?: string;
  anchorPixel?: Coordinate;
  view?: 'aerial' | 'combined' | 'mask' | 'network';
  active: boolean;
  markMode?: MarkMode;
  marks?: readonly ReviewMark[];
  onLocate?: (mark: ReviewMark) => void;
}

const tapSlop = 5;
const svgNamespace = 'http://www.w3.org/2000/svg';
const noMarks: readonly ReviewMark[] = [];
const reviewInset = (cropPixels - tilePixels) / 2;
const reviewFarEdge = reviewInset + tilePixels;
const reviewCorners: readonly Coordinate[] = [
  [reviewInset, reviewInset], [reviewFarEdge, reviewInset],
  [reviewFarEdge, reviewFarEdge], [reviewInset, reviewFarEdge],
];

/** Fit a case when the reviewer deliberately navigates to it. */
export function centerReviewCase(mapId: string, tileId: string) {
  const crop = cropOf(tileId);
  if (!crop) return false;
  selectActiveTile(mapId, tileId);
  const map = currentReviewMap(mapId);
  return Boolean(map && frameCropCenter(map, crop, cropPixels + 36));
}

function selectActiveTile(mapId: string, tileId: string) {
  const canonical = tileId.replace(/^(\d+)_(\d+)$/, '19/$1/$2');
  window.dispatchEvent(new window.CustomEvent('west-loop-active-tile', {detail: {mapId, tileId: canonical}}));
}

function frameCropCenter(map: ReviewMap, crop: ReviewCrop, span: number) {
  const width = map.canvas.offsetWidth, height = map.canvas.offsetHeight;
  if (width <= 0 || height <= 0) return false;
  const {left, top, pixelWidth, pixelHeight} = crop;
  const {camera, renderer} = map;
  const [ox, oy] = map.layerManager.origin;
  const x = left + cropPixels * pixelWidth / 2 - ox;
  const y = top - cropPixels * pixelHeight / 2 - oy;
  const halfFovy = camera.getFovyRadians() / 2;
  const metresPerScreenPixel = Math.max(pixelWidth * span / width, pixelHeight * span / height);
  const desired = height * metresPerScreenPixel / (2 * Math.tan(halfFovy));
  const distance = Math.max(camera.getNear() * 2, Math.min(desired, camera.getFar() / 3));
  if (![x, y, distance].every(Number.isFinite) || distance <= 0) return false;
  camera.resetCamera([0, 1, 0], [x, y, 0], [x, y, distance]);
  if (renderer.pixelWidth > 0 && renderer.pixelHeight > 0) camera.resize(renderer.pixelWidth, renderer.pixelHeight);
  map.requestRender();
  return true;
}

/** Project image pixels through the same ground-plane camera transform as the canvas. */
function imageTransform(map: ReviewMap, {left, top, pixelWidth, pixelHeight}: ReviewCrop, width: number, height: number,
  anchor: Coordinate) {
  const [ox, oy] = map.layerManager.origin;
  const x = left - ox, y = top - oy;
  const m = map.camera.getViewProjectionMatrix();

  const clipX = [m[0] * pixelWidth, -m[4] * pixelHeight, m[0] * x + m[4] * y + m[12]];
  const clipY = [m[1] * pixelWidth, -m[5] * pixelHeight, m[1] * x + m[5] * y + m[13]];
  const clipW = [m[3] * pixelWidth, -m[7] * pixelHeight, m[3] * x + m[7] * y + m[15]];
  const [wx, wy, w] = clipW;
  if (Math.min(w, w + wx * cropPixels, w + wy * cropPixels, w + (wx + wy) * cropPixels) <= 0) return;

  const screenX = clipX.map((value, index) => (value + clipW[index]) * width / 2);
  const screenY = clipY.map((value, index) => (clipW[index] - value) * height / 2);
  const transform = [
    screenX[0], screenY[0], 0, wx, screenX[1], screenY[1], 0, wy,
    0, 0, 1, 0, screenX[2], screenY[2], 0, w,
  ];
  if (!transform.every(Number.isFinite)) return;
  function inViewport([pixelX, pixelY]: Coordinate) {
    const pointW = wx * pixelX + wy * pixelY + w;
    const xInClip = clipX[0] * pixelX + clipX[1] * pixelY + clipX[2];
    const yInClip = clipY[0] * pixelX + clipY[1] * pixelY + clipY[2];
    return Math.abs(xInClip) <= pointW && Math.abs(yInClip) <= pointW;
  }
  const boundary = `M${reviewCorners.map(([pixelX, pixelY]) => {
    const pointW = wx * pixelX + wy * pixelY + w;
    const xOnScreen = (screenX[0] * pixelX + screenX[1] * pixelY + screenX[2]) / pointW;
    const yOnScreen = (screenY[0] * pixelX + screenY[1] * pixelY + screenY[2]) / pointW;
    return `${xOnScreen},${yOnScreen}`;
  }).join('L')}Z`;
  return {
    css: `matrix3d(${transform.join(',')})`,
    boundary,
    spotlight: `M0,0H${width}V${height}H0Z${boundary}`,
    anchorVisible: inViewport(anchor),
    boundaryVisible: reviewCorners.every(inViewport),
  };
}

/** Paint PCP matches over the native map without moving its camera or catching pointer events. */
export function useReviewTileHighlights(mapId: string, tileIds: readonly string[]) {
  useLayoutEffect(() => {
    if (tileIds.length === 0) return;
    const crops = tileIds.map(cropOf).filter((crop): crop is ReviewCrop => crop !== undefined);
    if (!crops.length) return;
    // Keep thousands of tile outlines in local metres. A north-up or rotated
    // plan view can pan and zoom by updating a single SVG transform.
    const {left, top} = crops[0];
    const footprints = crops.map(crop => {
      const x = crop.left - left + reviewInset * crop.pixelWidth;
      const y = crop.top - top - reviewInset * crop.pixelHeight;
      const span = tilePixels * crop.pixelWidth;
      return `M${x},${y}h${span}v${-tilePixels * crop.pixelHeight}h${-span}Z`;
    }).join('');
    const overlay = document.createElementNS(svgNamespace, 'svg');
    overlay.setAttribute('aria-hidden', 'true');
    overlay.setAttribute('data-typology-pcp-matches', tileIds.join(' '));
    overlay.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;z-index:31;pointer-events:none;';
    const outline = document.createElementNS(svgNamespace, 'path');
    outline.setAttribute('fill', '#22d3ee');
    outline.setAttribute('fill-opacity', '.15');
    outline.setAttribute('stroke', '#22d3ee');
    outline.setAttribute('vector-effect', 'non-scaling-stroke');
    if (crops.length < 100) outline.style.filter = 'drop-shadow(0 0 1px #111827)';
    overlay.append(outline);
    let frame = 0;
    let previous = '';

    function draw() {
      frame = window.requestAnimationFrame(draw);
      const map = currentReviewMap(mapId);
      const canvas = map?.canvas;
      const host = canvas?.parentElement;
      if (!map || !canvas || !host) {overlay.remove(); return;}
      const width = canvas.offsetWidth, height = canvas.offsetHeight;
      const scale = canvas.getBoundingClientRect().width / width;
      if (!(width > 0 && height > 0 && scale > 0)) return;
      if (overlay.parentElement !== host) host.append(overlay);
      const [ox, oy] = map.layerManager.origin;
      const m = map.camera.getViewProjectionMatrix();
      const key = `${width}:${height}:${scale}:${ox}:${oy}:${Array.from(m)}`;
      if (key === previous) return;
      previous = key;
      overlay.setAttribute('viewBox', `0 0 ${width} ${height}`);
      if (m[3] === 0 && m[7] === 0 && m[15] > 0) {
        const sx = width / (2 * m[15]), sy = -height / (2 * m[15]);
        const dx = width / 2 + sx * (m[0] * (left - ox) + m[4] * (top - oy) + m[12]);
        const dy = height / 2 + sy * (m[1] * (left - ox) + m[5] * (top - oy) + m[13]);
        if (!outline.hasAttribute('transform')) outline.setAttribute('d', footprints);
        outline.setAttribute('transform', `matrix(${m[0]*sx} ${m[1]*sy} ${m[4]*sx} ${m[5]*sy} ${dx} ${dy})`);
      } else {
        // In a tilted view perspective division varies with each corner.
        outline.removeAttribute('transform');
        outline.setAttribute('d', crops.map(crop => imageTransform(map, crop, width, height, [0, 0])?.boundary ?? '').join(''));
      }
      outline.setAttribute('stroke-width', String((crops.length < 100 ? 2 : 1) / scale));
    }

    frame = window.requestAnimationFrame(draw);
    return () => {window.cancelAnimationFrame(frame); overlay.remove();};
  }, [mapId, tileIds]);
}

/** Intersect the camera's ray with the ground in the map's coordinate system. */
function groundPoint(map: ReviewMap, event: MouseEvent): Coordinate | undefined {
  const rect = map.canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  const screenX = (event.clientX - rect.left) / rect.width;
  const screenY = 1 - (event.clientY - rect.top) / rect.height;
  const ray = map.camera.getWorldRayDirection(screenX, screenY);
  const eye = map.camera.getEye();
  const [ox, oy] = map.layerManager.origin;
  if (ray[2] >= 0 || eye[2] <= 0) return;
  const t = -eye[2] / ray[2];
  const x = eye[0] + t * ray[0] + ox;
  const y = eye[1] + t * ray[1] + oy;
  if (Number.isFinite(x) && Number.isFinite(y)) return [x, y];
}

/** Normalize the marked position against the full crop. */
function cropPoint(map: ReviewMap, crop: ReviewCrop, event: PointerEvent,
  constrain: boolean): Coordinate | undefined {
  const position = groundPoint(map, event);
  if (!position) return;
  const [x, y] = position;
  const u = (x - crop.left) / (cropPixels * crop.pixelWidth);
  const v = (crop.top - y) / (cropPixels * crop.pixelHeight);
  if (!Number.isFinite(u) || !Number.isFinite(v)) return;
  if (!constrain && (u < -1e-8 || v < -1e-8 || u > 1 + 1e-8 || v > 1 + 1e-8)) return;
  return [Math.max(0, Math.min(1, u)), Math.max(0, Math.min(1, v))];
}

function plainPrimaryClick(event: MouseEvent) {
  return event.button === 0 && !event.shiftKey && !event.altKey && !event.metaKey && !event.ctrlKey;
}

/** Navigate to a PCP match while the native editing and review marking tools are idle. */
export function usePcpTileFocus(mapId: string, tileIds: readonly string[]) {
  useLayoutEffect(() => {
    if (!tileIds.length) return;
    const crops = tileIds.flatMap(tileId => {
      const crop = cropOf(tileId);
      return crop ? [{tileId, crop}] : [];
    });
    let press: {id: number; canvas: HTMLCanvasElement; x: number; y: number} | undefined;
    let frame = 0;

    const idleMap = (event: MouseEvent) => {
      const map = currentReviewMap(mapId);
      if (!map || event.target !== map.canvas || mapEditToolIsActive(mapId)) return;
      return map;
    };
    const start = (event: PointerEvent) => {
      const map = event.isPrimary && plainPrimaryClick(event) ? idleMap(event) : undefined;
      press = map ? {id: event.pointerId, canvas: map.canvas, x: event.clientX, y: event.clientY} : undefined;
    };
    const move = (event: PointerEvent) => {
      if (press?.id !== event.pointerId) return;
      if (event.target !== press.canvas || Math.hypot(event.clientX - press.x, event.clientY - press.y) > tapSlop) {
        press = undefined;
      }
    };
    const cancel = () => { press = undefined; };
    const focus = (event: MouseEvent) => {
      const pressedCanvas = press?.canvas;
      cancel();
      const map = pressedCanvas && plainPrimaryClick(event) ? idleMap(event) : undefined;
      if (!map || map.canvas !== pressedCanvas) return;
      const position = groundPoint(map, event);
      if (!position) return;
      const [x, y] = position;
      const tile = crops.find(({crop}) => {
        const u = (x - crop.left) / crop.pixelWidth;
        const v = (crop.top - y) / crop.pixelHeight;
        return u >= reviewInset && u < reviewFarEdge && v >= reviewInset && v < reviewFarEdge;
      });
      if (!tile) return;
      selectActiveTile(mapId, tile.tileId);
      // Let other click handlers read the ground point against the original camera.
      window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(() => {
        if (currentReviewMap(mapId) === map && !mapEditToolIsActive(mapId)) {
          frameCropCenter(map, tile.crop, tilePixels + 36);
        }
      });
    };

    // Autark handles pointer gestures on the document. Observe them before
    // those handlers and leave the events available to the native map.
    window.addEventListener('pointerdown', start, true);
    window.addEventListener('pointermove', move, true);
    window.addEventListener('pointercancel', cancel, true);
    window.addEventListener('click', focus, true);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener('pointerdown', start, true);
      window.removeEventListener('pointermove', move, true);
      window.removeEventListener('pointercancel', cancel, true);
      window.removeEventListener('click', focus, true);
    };
  }, [mapId, tileIds]);
}

function areaBetween([x0, y0]: Coordinate, [x1, y1]: Coordinate): AreaLocation {
  return {kind: 'area', bounds: [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)]};
}

/** Keep an outline within the persisted vertex bound without stopping a long gesture. */
function extendOutline(gesture: Extract<MarkGesture, {mode: 'outline'}>, point: Coordinate) {
  const [x, y] = gesture.points[gesture.points.length - 1];
  if (Math.hypot(point[0] - x, point[1] - y) < gesture.spacing) return false;
  if (gesture.points.length >= MAX_OUTLINE_POINTS) {
    gesture.points = gesture.points.filter((_, index) => index % 2 === 0);
    gesture.spacing *= 2;
  }
  gesture.points.push(point);
  return true;
}

function shapeElement(mark: ReviewMark, preview = false) {
  if (mark.kind === 'point') {
    const point = document.createElementNS(svgNamespace, 'circle');
    point.setAttribute('cx', String(mark.x * cropPixels));
    point.setAttribute('cy', String(mark.y * cropPixels));
    point.setAttribute('r', '6');
    point.setAttribute('fill', '#176ccb');
    point.setAttribute('stroke', 'white');
    point.setAttribute('stroke-width', '2');
    point.setAttribute('data-review-issue-mark', '');
    return point;
  }
  let shape: SVGRectElement | SVGPolygonElement;
  if (mark.kind === 'area') {
    const [left, top, right, bottom] = mark.bounds;
    shape = document.createElementNS(svgNamespace, 'rect');
    shape.setAttribute('x', String(left * cropPixels));
    shape.setAttribute('y', String(top * cropPixels));
    shape.setAttribute('width', String((right - left) * cropPixels));
    shape.setAttribute('height', String((bottom - top) * cropPixels));
  } else {
    shape = document.createElementNS(svgNamespace, 'polygon');
    shape.setAttribute('points', mark.points.map(([x, y]) => `${x * cropPixels},${y * cropPixels}`).join(' '));
    shape.setAttribute('fill-rule', 'evenodd');
  }
  shape.setAttribute('fill', '#3989eb');
  shape.setAttribute('fill-opacity', '.23');
  shape.setAttribute('stroke', '#176ccb');
  shape.setAttribute('stroke-width', '2.5');
  shape.setAttribute('stroke-linejoin', 'round');
  shape.setAttribute('data-review-issue-mark', '');
  if (preview) shape.setAttribute('stroke-dasharray', '6 4');
  return shape;
}

function makeMarks(anchor?: Coordinate) {
  const svg = document.createElementNS(svgNamespace, 'svg');
  svg.setAttribute('viewBox', `0 0 ${cropPixels} ${cropPixels}`);
  svg.setAttribute('aria-hidden', 'true');
  svg.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;overflow:visible;pointer-events:none;';
  const boundary = document.createElementNS(svgNamespace, 'rect');
  boundary.setAttribute('x', String(reviewInset));
  boundary.setAttribute('y', String(reviewInset));
  boundary.setAttribute('width', String(tilePixels));
  boundary.setAttribute('height', String(tilePixels));
  boundary.setAttribute('fill', 'none');
  boundary.setAttribute('stroke', '#71e6bc');
  boundary.setAttribute('stroke-width', '1.6');
  boundary.setAttribute('data-review-boundary', '');
  svg.append(boundary);
  if (anchor?.length === 2 && anchor.every(n => Number.isFinite(n) && n >= 0 && n < cropPixels)) {
    const [x, y] = anchor;
    const cross = document.createElementNS(svgNamespace, 'path');
    cross.setAttribute('d', `M ${x - 7} ${y} h 14 M ${x} ${y - 7} v 14`);
    cross.setAttribute('stroke', '#ffd559');
    cross.setAttribute('stroke-width', '2');
    cross.style.filter = 'drop-shadow(0 0 1px black)';
    svg.append(cross);
  }
  const areas = document.createElementNS(svgNamespace, 'g');
  const points = document.createElementNS(svgNamespace, 'g');
  const draft = document.createElementNS(svgNamespace, 'g');
  svg.append(areas, draft, points);
  let previous: readonly ReviewMark[] = noMarks;
  return {
    svg,
    paint(marks: readonly ReviewMark[]) {
      if (marks === previous) return;
      previous = marks;
      areas.replaceChildren(...marks.filter(mark => mark.kind !== 'point').map(mark => shapeElement(mark)));
      points.replaceChildren(...marks.filter(mark => mark.kind === 'point').map(mark => shapeElement(mark)));
    },
    preview(mark?: ReviewMark) {
      draft.replaceChildren(...(mark ? [shapeElement(mark, true)] : []));
    },
  };
}

export function useMapEvidence({mapId, imageUrl, caseId, tileId, anchorPixel, view, active, markMode,
  marks: savedMarks = noMarks, onLocate}: Options) {
  const [status, setStatus] = useState<{
    caseId: string; url?: string; ready?: boolean; anchorVisible?: boolean; boundaryVisible?: boolean; error?: string;
  }>();
  const marking = useRef({markMode, savedMarks, onLocate});
  marking.current = {markMode, savedMarks, onLocate};

  useLayoutEffect(() => {
    if (!active) {
      setStatus(undefined);
      return;
    }
    const crop = cropOf(tileId);
    if (!crop) {
      setStatus({caseId, url: imageUrl, error: 'The review tile has no valid map coordinates.'});
      return;
    }

    const overlay = document.createElement('div');
    overlay.dataset.typologyMapEvidence = caseId;
    overlay.style.cssText = 'position:absolute;overflow:hidden;pointer-events:none;';
    overlay.className = 'nodrag nopan nowheel';
    overlay.dataset.mapEditUi = '';
    const artwork = document.createElement('div');
    artwork.style.cssText = `display:none;position:absolute;left:0;top:0;width:${cropPixels}px;height:${cropPixels}px;transform-origin:0 0;pointer-events:none;z-index:30;`;
    const marksPlane = artwork.cloneNode(false) as HTMLDivElement;
    marksPlane.style.zIndex = '32';
    const image = document.createElement('img');
    image.alt = `${caseId} review evidence on Autark`;
    image.draggable = false;
    image.style.cssText = 'display:block;max-width:none;width:100%;height:100%;';
    const spotlight = document.createElementNS(svgNamespace, 'svg');
    spotlight.setAttribute('aria-hidden', 'true');
    spotlight.setAttribute('data-review-spotlight', '');
    spotlight.style.cssText = 'display:none;position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:30;';
    const shade = document.createElementNS(svgNamespace, 'path');
    shade.setAttribute('fill', '#17232e');
    shade.setAttribute('fill-opacity', '.32');
    shade.setAttribute('fill-rule', 'evenodd');
    spotlight.append(shade);
    const marks = makeMarks(anchorPixel);
    const markSurface = document.createElement('div');
    markSurface.style.cssText = 'position:absolute;inset:0;pointer-events:none;z-index:33;';
    artwork.append(image);
    marksPlane.append(marks.svg);
    overlay.append(artwork, spotlight, marksPlane, markSurface);

    let loaded = false;
    let failed = false;
    let visible = false;
    let anchorInView = false;
    let boundaryInView = false;
    let transform: string | undefined;
    let viewport = '';
    let frame = 0;
    let missingSince = 0;
    let missingReported = false;
    let restoreLayers: (() => void) | undefined;
    let currentMap: ReviewMap | undefined;
    let gesture: MarkGesture | undefined;
    let interactive = false;
    let previewDirty = false;

    const cancelMark = () => {
      const id = gesture?.id;
      if (id === undefined) return;
      gesture = undefined;
      previewDirty = true;
      if (overlay.hasPointerCapture?.(id)) overlay.releasePointerCapture(id);
    };
    const updateInteraction = (enabled: boolean) => {
      if (enabled === interactive) return;
      interactive = enabled;
      markSurface.style.pointerEvents = enabled ? 'auto' : 'none';
      markSurface.style.touchAction = enabled ? 'none' : '';
      markSurface.style.cursor = enabled ? 'crosshair' : '';
      if (!enabled) cancelMark();
    };
    const startMark = (event: PointerEvent) => {
      const mode = marking.current.markMode;
      if (!interactive || !mode || !currentMap || !event.isPrimary || event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();
      const start = cropPoint(currentMap, crop, event, false);
      if (!start) return;
      const origin = {id: event.pointerId, start, clientX: event.clientX, clientY: event.clientY};
      if (mode === 'area') gesture = {...origin, mode, end: start};
      else if (mode === 'outline') gesture = {...origin, mode, points: [start], spacing: 2 / cropPixels};
      else gesture = {...origin, mode};
      previewDirty = true;
      overlay.setPointerCapture?.(event.pointerId);
    };
    const moveMark = (event: PointerEvent) => {
      if (gesture?.id !== event.pointerId || !currentMap) return;
      event.stopPropagation();
      if (gesture.mode === 'point') return;
      const end = cropPoint(currentMap, crop, event, true);
      if (!end) return;
      if (gesture.mode === 'area') {
        gesture.end = end;
        previewDirty = true;
      } else if (extendOutline(gesture, end)) previewDirty = true;
    };
    const finishMark = (event: PointerEvent) => {
      const drag = gesture;
      if (drag?.id !== event.pointerId || !currentMap) return;
      event.preventDefault();
      event.stopPropagation();
      cancelMark();
      if (drag.mode !== marking.current.markMode) return;
      const end = cropPoint(currentMap, crop, event, drag.mode !== 'point');
      if (!end) return;
      if (drag.mode === 'outline') {
        extendOutline(drag, end);
        const [firstX, firstY] = drag.points[0];
        const [lastX, lastY] = drag.points[drag.points.length - 1];
        if (drag.points.length > 1 && Math.hypot(firstX - lastX, firstY - lastY) < 1 / cropPixels) drag.points.pop();
        if (usableOutline(drag.points)) marking.current.onLocate?.({kind: 'outline', points: drag.points});
        return;
      }
      const distance = Math.hypot(event.clientX - drag.clientX, event.clientY - drag.clientY);
      if (drag.mode === 'point') {
        if (distance <= tapSlop) marking.current.onLocate?.({kind: 'point', x: end[0], y: end[1]});
        return;
      }
      const area = areaBetween(drag.start, end);
      const [left, top, right, bottom] = area.bounds;
      if (distance > tapSlop && right - left >= 1 / cropPixels && bottom - top >= 1 / cropPixels) {
        marking.current.onLocate?.(area);
      }
    };
    overlay.addEventListener('pointerdown', startMark);
    overlay.addEventListener('pointermove', moveMark);
    overlay.addEventListener('pointerup', finishMark);
    const cancelPointer = (event: PointerEvent) => {
      if (gesture?.id === event.pointerId) cancelMark();
    };
    overlay.addEventListener('pointercancel', cancelPointer);
    overlay.addEventListener('lostpointercapture', cancelPointer);
    overlay.addEventListener('click', event => event.stopPropagation());
    const cancelWithEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || !gesture) return;
      event.preventDefault();
      event.stopPropagation();
      cancelMark();
    };
    window.addEventListener('keydown', cancelWithEscape, true);

    const visibility = (shown: boolean, anchorVisible = false, boundaryVisible = false) => {
      if (shown === visible && anchorVisible === anchorInView && boundaryVisible === boundaryInView) return;
      visible = shown;
      anchorInView = anchorVisible;
      boundaryInView = boundaryVisible;
      overlay.toggleAttribute('data-review-spotlight-active', shown);
      artwork.style.display = spotlight.style.display = marksPlane.style.display = shown ? 'block' : 'none';
      if (!failed) setStatus({caseId, url: imageUrl, ready: shown, anchorVisible, boundaryVisible});
    };
    image.onload = () => {
      loaded = image.naturalWidth === cropPixels && image.naturalHeight === cropPixels;
      if (!loaded) image.onerror?.(new Event('error'));
    };
    image.onerror = () => {
      failed = true;
      visibility(false);
      setStatus({caseId, url: imageUrl, error: 'Could not display the saved review image on Autark.'});
    };
    if (imageUrl) image.src = imageUrl;

    const draw = () => {
      frame = window.requestAnimationFrame(draw);
      const map = currentReviewMap(mapId);
      const canvas = map?.canvas;
      const host = canvas?.parentElement;
      const width = canvas?.offsetWidth ?? 0, height = canvas?.offsetHeight ?? 0;
      if (!map || !canvas?.isConnected || !host || width <= 0 || height <= 0) {
        updateInteraction(false);
        overlay.remove();
        visibility(false);
        restoreLayers?.();
        restoreLayers = undefined;
        currentMap = undefined;
        if (!missingSince) missingSince = performance.now();
        if (!missingReported && performance.now() - missingSince > 4500) {
          missingReported = true;
          setStatus({caseId, url: imageUrl, error: 'Waiting for the native Autark map. Run its Map Editor input and the map.'});
        }
        return;
      }
      missingSince = 0;
      missingReported = false;
      if (currentMap !== map || overlay.parentElement !== host) {
        cancelMark();
        restoreLayers?.();
        restoreLayers = view === 'aerial' ? hidePredictions(mapId, map) : undefined;
        host.append(overlay);
        currentMap = map;
      }
      if (!loaded) return;

      const x = canvas.offsetLeft, y = canvas.offsetTop;
      const size = `${x},${y},${width},${height}`;
      if (size !== viewport) {
        viewport = size;
        overlay.style.left = `${x}px`;
        overlay.style.top = `${y}px`;
        overlay.style.width = `${width}px`;
        overlay.style.height = `${height}px`;
        spotlight.setAttribute('viewBox', `0 0 ${width} ${height}`);
        transform = undefined;
      }
      const projection = imageTransform(map, crop, width, height, anchorPixel ?? [cropPixels / 2, cropPixels / 2]);
      if (projection && projection.css !== transform) {
        artwork.style.transform = marksPlane.style.transform = projection.css;
        shade.setAttribute('d', projection.spotlight);
        transform = projection.css;
      }
      visibility(Boolean(projection), projection?.anchorVisible, projection?.boundaryVisible);
      const hasSharedSpotlight = Boolean(host.querySelector('[data-west-loop-active-tile]'));
      // Keep the case evidence available while the shared spotlight follows
      // a tile selected elsewhere in the workflow.
      const shadeDisplay = projection?.anchorVisible && !hasSharedSpotlight ? 'block' : 'none';
      if (spotlight.style.display !== shadeDisplay) spotlight.style.display = shadeDisplay;
      const mode = marking.current.markMode;
      updateInteraction(anchorInView && Boolean(mode && marking.current.onLocate));
      if (gesture && gesture.mode !== mode) cancelMark();
      marks.paint(marking.current.savedMarks);
      if (previewDirty) {
        previewDirty = false;
        if (gesture?.mode === 'area') marks.preview(areaBetween(gesture.start, gesture.end));
        else if (gesture?.mode === 'outline') marks.preview({kind: 'outline', points: gesture.points});
        else marks.preview();
      }
    };
    setStatus({caseId, url: imageUrl});
    draw();
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener('keydown', cancelWithEscape, true);
      cancelMark();
      restoreLayers?.();
      image.onload = image.onerror = null;
      overlay.remove();
    };
  }, [mapId, imageUrl, caseId, tileId, view, active, anchorPixel?.[0], anchorPixel?.[1]]);

  const current = active && status?.caseId === caseId && status.url === imageUrl ? status : undefined;
  return {
    ready: Boolean(current?.ready), anchorVisible: Boolean(current?.anchorVisible),
    boundaryVisible: Boolean(current?.boundaryVisible), error: current?.error,
  };
}
