import React from 'react';
import {cameraKey, projectionOf, showView, type Projection, type XY} from '../../../../utk_curio/frontend/urban-workflows/src/utils/editFeatures/mapEditGeometry';
import {liveMapBridge} from './recife/liveTileHighlights';
import {keepDetailedImageryBelowVectors} from './mapImageryOrder';
import {regionalTileSelection} from './recife/useRegionalTileSelection';
import {focusedTileOutline, imageryTileAt, imageryTileCenter, imageryTileGrid} from './tileBoundaries';

const svgNamespace = 'http://www.w3.org/2000/svg';
const imageryTileWidthMetres = 40075016.68557849 / 2 ** 19;
type ProposalMarker = {tileId: string; label: string; point: XY};
type TilePicker = {tiles: ReadonlySet<string>; onPick: (tile: string, extend: boolean) => void; onMiss: () => void};
type Map = NonNullable<ReturnType<NonNullable<ReturnType<typeof liveMapBridge>>['editMap']>>;
type Camera = {
  getWorldRayDirection(x: number, y: number): ArrayLike<number>;
  getFovyRadians(): number;
  getNear(): number;
  getFar(): number;
};

/** Frame a z19 tile at the same scale as Typology Review's native map focus. */
export function focusAutarkTile(mapId: string, tileId: string): boolean {
  const bridge = liveMapBridge(true);
  const map = bridge?.editMap(mapId) as (Map & {camera?: Camera; layerManager: {origin?: number[]}}) | undefined;
  const camera = map?.camera;
  const origin = map?.layerManager.origin;
  if (!bridge || !map?.canvas.isConnected || !camera || !origin?.length || !map.canvas.offsetHeight) return false;
  const [mx, my] = bridge.toMercator(imageryTileCenter(tileId));
  const [x, y] = [mx - origin[0], my - origin[1]];
  const metresPerPixel = imageryTileWidthMetres / 256;
  const desired = map.canvas.offsetHeight * metresPerPixel / (2 * Math.tan(camera.getFovyRadians() / 2));
  const distance = Math.max(camera.getNear() * 2, Math.min(desired, camera.getFar() / 3));
  if (![x, y, distance].every(Number.isFinite) || distance <= 0) return false;
  showView(map, {up: [0, 1, 0], lookAt: [x, y, 0], eye: [x, y, distance]});
  return true;
}

function path(attributes: Record<string, string>): SVGPathElement {
  const element = document.createElementNS(svgNamespace, 'path');
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  return element;
}

function screenPath(points: XY[], project: Projection['toScreen']): string {
  const coordinates = points.map(project);
  if (coordinates.some(point => !point.every(Number.isFinite))) return '';
  return `M${coordinates.map(point => point.map(value => value.toFixed(1)).join(',')).join('L')}`;
}

/** Keep the tile grid quiet at wider map zooms and legible as the Curio canvas scales. */
export function useTileSpotlight(mapId: string | undefined, coveredTiles: ReadonlySet<string>, showGrid: boolean,
  activeTile: string | undefined, marker: ProposalMarker | undefined, pickedTiles: readonly string[], picker?: TilePicker) {
  const bridge = liveMapBridge(true);
  const grid = React.useMemo(() => imageryTileGrid(coveredTiles), [coveredTiles]);
  const display = React.useRef({showGrid, activeTile, marker, picker, pickedTiles});
  display.current = {showGrid, activeTile, marker, picker, pickedTiles};
  React.useEffect(() => {
    if (!mapId || !bridge) return;
    const svg = document.createElementNS(svgNamespace, 'svg');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('data-curio-tile-spotlight', '');
    svg.setAttribute('data-map-edit-ui', 'true');
    svg.classList.add('nodrag', 'nopan', 'nowheel');
    svg.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:1;';
    const pickSurface = document.createElementNS(svgNamespace, 'rect');
    pickSurface.setAttribute('width', '100%');
    pickSurface.setAttribute('height', '100%');
    pickSurface.setAttribute('fill', 'transparent');
    pickSurface.style.pointerEvents = 'none';
    const shade = path({fill: '#17232e', 'fill-opacity': '.32', 'fill-rule': 'evenodd'});
    const gridStyle = {fill: 'none', 'vector-effect': 'non-scaling-stroke'};
    const gridEdge = path({...gridStyle, stroke: '#111827'});
    const gridLine = path({...gridStyle, stroke: '#ffffff'});
    const focus = document.createElementNS(svgNamespace, 'svg');
    focus.setAttribute('aria-hidden', 'true');
    focus.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:34;';
    const focusEdge = path({fill: 'none', stroke: '#173453', 'stroke-opacity': '.8', 'vector-effect': 'non-scaling-stroke'});
    const tileLine = path({fill: 'none', stroke: '#f4faff',
      'vector-effect': 'non-scaling-stroke', 'data-model-tile-outline': ''});
    focus.append(focusEdge, tileLine);
    const hoveredTile = path({fill: '#5ce3f0', 'fill-opacity': '.15', stroke: '#97efff', 'stroke-width': '2',
      'vector-effect': 'non-scaling-stroke', 'data-model-pick-hover': ''});
    const picked = path({fill: '#4fc8f0', 'fill-opacity': '.10', stroke: '#8ce6ff', 'stroke-width': '1.8',
      'vector-effect': 'non-scaling-stroke', 'data-model-picked-tiles': ''});
    const located = document.createElementNS(svgNamespace, 'text');
    located.setAttribute('fill', '#f8fcff');
    located.setAttribute('stroke', '#17232e');
    located.setAttribute('stroke-width', '2.5');
    located.setAttribute('stroke-linejoin', 'round');
    located.setAttribute('paint-order', 'stroke');
    located.setAttribute('font-family', 'system-ui, sans-serif');
    located.setAttribute('font-weight', '600');
    located.setAttribute('data-model-located-proposal', '');
    svg.append(pickSurface, shade, gridEdge, gridLine, picked, hoveredTile, located);

    let frame = 0;
    let previous = '';
    let pointer: XY | undefined;
    let pressed: XY | undefined;

    function pointedTile(projection: Projection, [clientX, clientY]: XY) {
      const bounds = svg.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      return imageryTileAt(projection.toData(
        (clientX - bounds.left) * projection.width / bounds.width,
        (clientY - bounds.top) * projection.height / bounds.height));
    }

    svg.addEventListener('pointermove', event => {pointer = [event.clientX, event.clientY];});
    svg.addEventListener('pointerleave', () => {pointer = undefined;});
    svg.addEventListener('pointerdown', event => {
      pressed = event.button === 0 ? [event.clientX, event.clientY] : undefined;
    });
    svg.addEventListener('click', event => {
      const {picker} = display.current;
      if (!picker || !pressed || Math.hypot(event.clientX - pressed[0], event.clientY - pressed[1]) > 6) return;
      pressed = undefined;
      const projection = projectionOf(bridge.editMap(mapId), true);
      const tile = projection && pointedTile(projection, [event.clientX, event.clientY]);
      if (tile && picker.tiles.has(tile)) picker.onPick(tile, event.shiftKey);
      else picker.onMiss();
    });

    function draw() {
      frame = requestAnimationFrame(draw);
      const map = bridge!.editMap(mapId!);
      const canvas = map?.canvas;
      const host = canvas?.parentElement;
      if (!map || !canvas?.isConnected || !host) {
        svg.remove();
        focus.remove();
        previous = '';
        return;
      }
      keepDetailedImageryBelowVectors(map);
      const {showGrid, activeTile, marker, picker, pickedTiles} = display.current;
      if (!showGrid && !activeTile && !marker && !picker && !pickedTiles.length) {
        svg.remove();
        focus.remove();
        previous = '';
        return;
      }
      const key = cameraKey(map);
      const tile = regionalTileSelection(mapId);
      const activeMarker = marker?.tileId === tile ? marker : undefined;
      const displayWidth = canvas.getBoundingClientRect().width;
      const current = `${key}:${tile}:${activeTile}:${displayWidth}:${showGrid}:${!!picker}:${picker ? pointer : ''}:${pickedTiles.join(',')}:${activeMarker?.label}:${activeMarker?.point.join(',')}`;
      if (svg.parentElement !== host) {
        host.append(svg);
        previous = '';
      }
      if (previous === current) return;
      previous = current;
      svg.style.pointerEvents = picker ? 'auto' : 'none';
      pickSurface.style.pointerEvents = picker ? 'all' : 'none';
      svg.style.cursor = picker ? 'crosshair' : '';
      svg.style.zIndex = picker ? '15' : '1';
      if (picker) svg.setAttribute('data-curio-tile-picker', 'active');
      else svg.removeAttribute('data-curio-tile-picker');
      const projection = projectionOf(map, true);
      const camera = (map as {camera?: {getWorldRayDirection(x: number, y: number): ArrayLike<number>}}).camera;
      const skyVisible = camera && [[0, 0], [1, 0], [1, 1], [0, 1]]
        .some(([x, y]) => camera.getWorldRayDirection(x, y)[2] >= -1e-5);
      svg.style.display = projection && !skyVisible ? '' : 'none';
      focus.style.display = svg.style.display;
      if (!projection || skyVisible) return;
      const {width, height, toScreen} = projection;
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
      const lines = showGrid ? grid.map(line => screenPath(line, toScreen)).join('') : '';
      // The Curio canvas scales the entire map, including the SVG's non-scaling strokes.
      const screenPixel = width / (displayWidth || width);
      const center = projection.toData(width / 2, height / 2);
      const tileShare = projection.pixels(center, imageryTileWidthMetres) / height;
      // Use the fine white style at four tiles per view height and soften it by ten.
      const detail = Number.isFinite(tileShare) ? Math.max(0, Math.min(1, (tileShare - .1) / .15)) : 0;
      const dashPattern = `${(5.5 + 4.5 * detail) * screenPixel} ${7 * screenPixel}`;
      gridEdge.setAttribute('stroke-dasharray', dashPattern);
      gridLine.setAttribute('stroke-dasharray', dashPattern);
      gridEdge.setAttribute('stroke-width', String((1.5 + .55 * detail) * screenPixel));
      gridLine.setAttribute('stroke-width', String((.75 + .30 * detail) * screenPixel));
      gridEdge.setAttribute('stroke-opacity', String(.52 + .24 * detail));
      gridLine.setAttribute('stroke-opacity', String(.74 + .22 * detail));
      gridEdge.setAttribute('d', lines);
      gridLine.setAttribute('d', lines);
      const corners = activeTile && coveredTiles.has(activeTile) ? focusedTileOutline(activeTile).map(toScreen) : [];
      const inView = corners.length > 0 && corners.every(point => point.every(Number.isFinite))
        && !corners.every(([x]) => x < 0) && !corners.every(([x]) => x > width)
        && !corners.every(([, y]) => y < 0) && !corners.every(([, y]) => y > height);
      const outline = inView ? screenPath(corners, point => point) : '';
      const outlinePath = outline ? `${outline}Z` : '';
      if (showGrid || outline) svg.setAttribute('data-curio-tile-spotlight', outline ? activeTile! : 'grid');
      else svg.removeAttribute('data-curio-tile-spotlight');
      if (activeTile) {
        if (focus.parentElement !== host) host.append(focus);
        focus.setAttribute('data-west-loop-active-tile', activeTile!);
        focus.setAttribute('viewBox', `0 0 ${width} ${height}`);
      } else focus.remove();
      focusEdge.setAttribute('d', outlinePath);
      focusEdge.setAttribute('stroke-width', String(3.4 * screenPixel));
      tileLine.setAttribute('d', outlinePath);
      tileLine.setAttribute('stroke-width', String(1.55 * screenPixel));
      shade.setAttribute('d', outline ? `M0,0H${width}V${height}H0Z${outlinePath}` : '');
      picked.setAttribute('d', pickedTiles.map(id => screenPath(focusedTileOutline(id), toScreen)).filter(Boolean).map(value => `${value}Z`).join(''));
      picked.setAttribute('data-model-picked-tiles', pickedTiles.join(' '));
      const hover = picker && pointer ? pointedTile(projection, pointer) : undefined;
      hoveredTile.setAttribute('d', hover && picker?.tiles.has(hover) ? `${screenPath(focusedTileOutline(hover), toScreen)}Z` : '');
      located.textContent = '';
      if (activeMarker) {
        const [x, y] = toScreen(activeMarker.point);
        if (x >= 0 && x <= width && y >= 0 && y <= height) {
          const left = x > width * .65;
          const fontSize = Math.min(36, Math.max(12, 12 * width / Math.max(1, displayWidth)));
          located.setAttribute('x', String(x + (left ? -5 : 5)));
          located.setAttribute('y', String(y < fontSize ? y + fontSize : y - 4));
          located.setAttribute('font-size', String(fontSize));
          located.setAttribute('text-anchor', left ? 'end' : 'start');
          located.textContent = activeMarker.label;
        }
      }
    }

    frame = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(frame);
      svg.remove();
      focus.remove();
    };
  }, [mapId, bridge, grid, coveredTiles]);
}
