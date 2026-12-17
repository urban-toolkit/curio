import React from 'react';
import { projectionOf, type Projection, type XY } from '@curio/utils/editFeatures/mapEditGeometry';
import { validPoint } from './panoramaContract';

interface LinkedMap {
  canvas: HTMLCanvasElement;
  camera: {
    getEye(): number[];
    getWorldRayDirection(x: number, y: number): number[];
    getViewProjectionMatrix(): ArrayLike<number>;
  };
}

interface StreetViewMapBridge {
  editMap(mapId: string): LinkedMap | undefined;
  onMapSession(mapId: string, callback: () => void): () => void;
}

interface MapMarker {
  location: XY;
  headingDegrees?: number;
}

const TAP_SLOP = 6;
const SVG = 'http://www.w3.org/2000/svg';

interface MapPickerConfig {
  mapId?: string;
  markerStyle?: 'stewards';
}

export function mapPickerConfig(code: unknown): MapPickerConfig {
  if (typeof code !== 'string' || !code.trim()) return {};
  try {
    const config = JSON.parse(code);
    const id = config?.mapNodeId;
    return {
      mapId: typeof id === 'string' && id.trim() ? id.trim() : undefined,
      markerStyle: config?.mapMarkerStyle === 'stewards' ? 'stewards' : undefined,
    };
  } catch { return {}; }
}

export function mapPointAt(map: LinkedMap, clientX: number, clientY: number): XY | null {
  const rect = map.canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;
  const x = (clientX - rect.left) / rect.width;
  const y = (clientY - rect.top) / rect.height;
  if (x < 0 || x > 1 || y < 0 || y > 1) return null;
  const projection = projectionOf(map, true);
  if (!projection || map.camera.getWorldRayDirection(x, 1 - y)[2] >= 0) return null;
  const point = projection.toData(x * projection.width, y * projection.height);
  return validPoint(point) ? point : null;
}

/** Project a short step in the camera's direction so the arrow also follows map rotation. */
function screenHeading(projection: Projection, [lon, lat]: XY, [x, y]: XY, degrees: number): number | null {
  const radians = Math.PI / 180;
  const bearing = degrees * radians;
  const step = .0001;
  const [forwardX, forwardY] = projection.toScreen([
    lon + step * Math.sin(bearing) / Math.max(.001, Math.cos(lat * radians)),
    lat + step * Math.cos(bearing),
  ]);
  const dx = forwardX - x;
  const dy = forwardY - y;
  return Number.isFinite(dx) && Number.isFinite(dy) && Math.hypot(dx, dy) > 1e-6
    ? Math.atan2(dx, -dy) / radians : null;
}

/** The centered lens and directional arc used in Sidewalk Stewards. */
function stewardsSymbol(confirmed: boolean) {
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('viewBox', '0 0 36 36');
  svg.setAttribute('aria-hidden', 'true');
  svg.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;';
  const heading = document.createElementNS(SVG, 'g');
  heading.style.cssText = 'transform-box:view-box;transform-origin:50% 50%;transition:transform 0.1s ease;';
  const color = confirmed ? '#ef4444' : 'var(--curio-text-secondary, #626774)';
  const accent = confirmed ? '#dc2626' : 'var(--curio-text-muted, #737782)';
  const arc = document.createElementNS(SVG, 'path');
  arc.setAttribute('d', 'M 4.48 14.38 A 14 14 0 0 1 31.52 14.38');
  arc.setAttribute('fill', 'none');
  arc.setAttribute('stroke', color);
  arc.setAttribute('stroke-width', '7');
  arc.setAttribute('stroke-linecap', 'round');
  arc.setAttribute('opacity', '0.82');
  heading.append(arc);
  for (const [radius, fill, opacity] of [['6', color, '1'], ['3.5', accent, '0.5']]) {
    const lens = document.createElementNS(SVG, 'circle');
    lens.setAttribute('cx', '18');
    lens.setAttribute('cy', '18');
    lens.setAttribute('r', radius);
    lens.setAttribute('fill', fill);
    lens.setAttribute('opacity', opacity);
    heading.append(lens);
  }
  svg.append(heading);
  if (confirmed) svg.style.filter = 'drop-shadow(0 2px 6px rgba(0,0,0,0.3))';
  return {svg, heading};
}

function createMarker(markerStyle: MapPickerConfig['markerStyle']) {
  const pin = document.createElement('div');
  pin.setAttribute('role', 'img');
  pin.style.cssText = 'position:absolute;display:none;transform:translate(-50%,-50%);';
  if (markerStyle === 'stewards') {
    pin.style.width = pin.style.height = '40px';
    const requested = stewardsSymbol(false).svg;
    const {svg: camera, heading: arrow} = stewardsSymbol(true);
    pin.append(requested, camera);
    return {pin, requested, camera, arrow};
  }
  pin.style.width = pin.style.height = '32px';
  const requested = document.createElement('div');
  requested.style.cssText = 'position:absolute;left:50%;top:50%;width:17px;height:17px;box-sizing:border-box;'
    + 'background:#c81e35;border:3px solid white;border-radius:50% 50% 50% 0;'
    + 'transform:translate(-50%,-100%) rotate(-45deg);box-shadow:0 1px 4px #0009;';
  const camera = document.createElementNS(SVG, 'svg');
  camera.setAttribute('viewBox', '0 0 32 32');
  camera.setAttribute('aria-hidden', 'true');
  camera.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;filter:drop-shadow(0 1px 2px #0009);';
  const arrow = document.createElementNS(SVG, 'path');
  arrow.setAttribute('d', 'M16 1 L24 13 L16 10 L8 13 Z');
  arrow.setAttribute('fill', '#c81e35');
  arrow.setAttribute('stroke', 'white');
  arrow.setAttribute('stroke-width', '2');
  arrow.setAttribute('stroke-linejoin', 'round');
  arrow.style.cssText = 'transform-box:view-box;transform-origin:50% 50%;transition:transform 100ms linear;';
  const center = document.createElementNS(SVG, 'circle');
  center.setAttribute('cx', '16');
  center.setAttribute('cy', '16');
  center.setAttribute('r', '5');
  center.setAttribute('fill', '#c81e35');
  center.setAttribute('stroke', 'white');
  center.setAttribute('stroke-width', '2');
  camera.append(arrow, center);
  pin.append(requested, camera);
  return {pin, requested, camera, arrow};
}

/** The working copy's existing bridge supplies the native map. The overlay holds only session state. */
export function useStreetViewMapPicker(mapId: string | undefined, marker: MapMarker | null, onPick: (point: XY) => void,
  markerStyle?: MapPickerConfig['markerStyle']) {
  const bridge = typeof window === 'undefined' ? undefined
    : (window as Window & {curioRecifeLiveMap?: StreetViewMapBridge}).curioRecifeLiveMap;
  const [map, setMap] = React.useState<LinkedMap>();
  const [picking, setPicking] = React.useState(false);
  const latestPick = React.useRef(onPick);
  latestPick.current = onPick;
  const latestMarker = React.useRef(marker);
  latestMarker.current = marker;
  const hasMarker = marker !== null;

  React.useEffect(() => {
    if (!bridge || !mapId) { setMap(undefined); return; }
    const followMap = () => {
      const next = bridge.editMap(mapId);
      setMap(next?.canvas.isConnected ? next : undefined);
    };
    const unsubscribe = bridge.onMapSession(mapId, followMap);
    followMap();
    return unsubscribe;
  }, [bridge, mapId]);

  const mapReady = !!mapId && !!map?.canvas.isConnected;
  React.useEffect(() => {
    if (!mapReady) setPicking(false);
  }, [mapReady]);

  React.useEffect(() => {
    const host = map?.canvas.parentElement;
    if (!mapReady || !map || !host || (!hasMarker && !picking)) return;

    const overlay = document.createElement('div');
    overlay.className = 'nodrag nopan nowheel';
    overlay.dataset.streetViewMapOverlay = picking ? 'picking' : 'preview';
    // The native Map Editor recognizes this attribute as a UI control and
    // leaves its pointer gestures alone.
    overlay.dataset.mapEditUi = '';
    overlay.style.cssText = 'position:absolute;inset:0;z-index:30;overflow:hidden;pointer-events:none;';
    if (picking) overlay.style.cssText += 'pointer-events:auto;cursor:crosshair;touch-action:none;';
    host.appendChild(overlay);

    const mapMarker = hasMarker ? createMarker(markerStyle) : null;
    if (mapMarker) overlay.appendChild(mapMarker.pin);
    let frame = 0;
    let displayHeading: number | null = null;
    const placePin = () => {
      const current = latestMarker.current;
      if (!mapMarker || !current || !overlay.isConnected) return;
      const {pin, requested, camera, arrow} = mapMarker;
      const projection = projectionOf(map, true);
      const position = projection?.toScreen(current.location);
      const shown = position?.every(Number.isFinite) ? 'block' : 'none';
      if (pin.style.display !== shown) pin.style.display = shown;
      if (projection && position && shown === 'block') {
        const left = `${position[0].toFixed(2)}px`;
        const top = `${position[1].toFixed(2)}px`;
        if (pin.style.left !== left) pin.style.left = left;
        if (pin.style.top !== top) pin.style.top = top;
        const heading = current.headingDegrees;
        const mode = heading === undefined ? 'requested' : 'camera';
        if (pin.dataset.streetViewMarker !== mode) {
          pin.dataset.streetViewMarker = mode;
          pin.setAttribute('aria-label', mode === 'camera' ? 'Street View camera' : 'Street View location preview');
          requested.style.display = mode === 'camera' ? 'none' : 'block';
          camera.style.display = mode === 'camera' ? 'block' : 'none';
        }
        const angle = heading === undefined ? null : screenHeading(projection, current.location, position, heading);
        if (angle === null) {
          displayHeading = null;
          arrow.style.visibility = 'hidden';
        } else {
          // Keep turns across north short, even when the heading wraps at 360°.
          displayHeading = displayHeading === null ? angle : displayHeading + (((angle - displayHeading) % 360 + 540) % 360 - 180);
          const turn = `rotate(${displayHeading.toFixed(2)}deg)`;
          if (arrow.style.transform !== turn) arrow.style.transform = turn;
          if (arrow.style.visibility !== 'visible') arrow.style.visibility = 'visible';
        }
      }
      frame = window.requestAnimationFrame(placePin);
    };
    placePin();

    let press: {id: number; x: number; y: number} | null = null;
    const start = (event: PointerEvent) => {
      if (event.button !== 0 || !event.isPrimary) return;
      event.preventDefault();
      press = {id: event.pointerId, x: event.clientX, y: event.clientY};
      overlay.setPointerCapture?.(event.pointerId);
    };
    const release = (event: PointerEvent) => {
      if (!press || event.pointerId !== press.id) return;
      const moved = Math.hypot(event.clientX - press.x, event.clientY - press.y);
      press = null;
      if (moved > TAP_SLOP) return;
      const picked = mapPointAt(map, event.clientX, event.clientY);
      if (!picked) return;
      event.preventDefault();
      setPicking(false);
      latestPick.current(picked);
    };
    const cancelGesture = () => { press = null; };
    const move = (event: PointerEvent) => {
      if (press?.id === event.pointerId && Math.hypot(event.clientX - press.x, event.clientY - press.y) > TAP_SLOP) {
        cancelGesture();
      }
    };
    const cancelPick = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        event.preventDefault();
        setPicking(false);
      }
    };
    if (picking) {
      overlay.addEventListener('pointerdown', start);
      overlay.addEventListener('pointermove', move);
      overlay.addEventListener('pointerup', release);
      overlay.addEventListener('pointercancel', cancelGesture);
      window.addEventListener('keydown', cancelPick);
    }
    return () => {
      overlay.remove();
      window.cancelAnimationFrame(frame);
      window.removeEventListener('keydown', cancelPick);
    };
  }, [map, mapReady, picking, hasMarker, markerStyle]);

  return { hasBridge: !!bridge, mapReady, picking, setPicking };
}
