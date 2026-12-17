import React from 'react';
import {useStore} from 'reactflow';
import {liveMapBridge} from './recife/liveTileHighlights';

interface VisibleMap {
  canvas: HTMLCanvasElement;
  requestRender(): void;
}

const CAPTURE_WINDOW_MS = 2000;
const MAX_HOLD_MS = 8000;
const MAX_SNAPSHOT_EDGE = 1100;
const imageryReady = (canvas: HTMLCanvasElement) => /^\d+$/.test(canvas.dataset.curioImageryZoom ?? '');

interface Snapshot {
  source: HTMLCanvasElement;
  wrapper: HTMLElement;
  image: HTMLCanvasElement;
  detailed: boolean;
  waitUntil: number;
  shown: boolean;
}

/** Keep a rendered frame across the native editor's asynchronous canvas swap. */
export function createMapEditContinuity(getMap: () => VisibleMap | undefined) {
  let captureFrame = 0;
  let watchFrame = 0;
  let snapshot: Snapshot | undefined;
  let requestedCanvas: HTMLCanvasElement | undefined;
  const probe = document.createElement('canvas');
  probe.width = probe.height = 8;
  const pixels = probe.getContext('2d', {willReadFrequently: true});
  const observer = new MutationObserver(() => showPending());

  function painted(canvas: HTMLCanvasElement) {
    if (!pixels || !canvas.width || !canvas.height) return false;
    try {
      pixels.clearRect(0, 0, probe.width, probe.height);
      pixels.drawImage(canvas, 0, 0, probe.width, probe.height);
      const values = pixels.getImageData(0, 0, probe.width, probe.height).data;
      // A WebGPU canvas with no rendered frame can read as transparent or black.
      return values.some((value, index) => index % 4 === 3 && value > 128
        && Math.max(values[index - 1], values[index - 2], values[index - 3]) > 32);
    } catch {
      return false;
    }
  }

  function clear() {
    observer.disconnect();
    cancelAnimationFrame(watchFrame);
    watchFrame = 0;
    snapshot?.image.remove();
    snapshot = undefined;
    requestedCanvas = undefined;
  }

  function showPending() {
    const old = snapshot;
    if (!old || old.shown || old.source.isConnected || !old.wrapper.isConnected) return;
    // Curio clears the wrapper's children. The native toolbar is its next sibling.
    old.wrapper.after(old.image);
    old.shown = true;
    old.waitUntil = performance.now() + MAX_HOLD_MS;
  }

  function watch() {
    watchFrame = 0;
    const old = snapshot;
    if (!old) return;
    if (!old.wrapper.isConnected || performance.now() >= old.waitUntil) {
      clear();
      return;
    }
    showPending();
    if (old.shown) {
      const map = getMap(), next = map?.canvas;
      if (map && next && next !== old.source && next.isConnected && next.parentElement === old.wrapper
          && (!old.detailed || imageryReady(next))) {
        if (requestedCanvas === next && painted(next)) {
          clear();
          return;
        }
        map.requestRender();
        requestedCanvas = next;
      }
    }
    watchFrame = requestAnimationFrame(watch);
  }

  function capture() {
    const map = getMap(), source = map?.canvas, wrapper = source?.parentElement;
    if (!map || !source?.isConnected || !wrapper?.parentElement || !source.offsetWidth
        || !source.offsetHeight || document.hidden || captureFrame || snapshot?.shown) return;
    map.requestRender();
    // Chrome can return a blank WebGPU buffer when read outside its drawing frame.
    captureFrame = requestAnimationFrame(() => {
      captureFrame = 0;
      if (!source.isConnected || source.parentElement !== wrapper || !source.width || !source.height) return;
      const image = document.createElement('canvas');
      const scale = Math.min(1, MAX_SNAPSHOT_EDGE / Math.max(source.width, source.height));
      image.width = Math.max(1, Math.round(source.width * scale));
      image.height = Math.max(1, Math.round(source.height * scale));
      const context = image.getContext('2d');
      if (!context) return;
      try {
        context.drawImage(source, 0, 0, image.width, image.height);
      } catch {
        return;
      }
      if (!painted(image)) return;
      image.dataset.curioMapHold = 'redrawing';
      image.setAttribute('aria-hidden', 'true');
      image.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;display:block;pointer-events:none;';
      clear();
      snapshot = {
        source, wrapper, image, detailed: imageryReady(source),
        shown: false, waitUntil: performance.now() + CAPTURE_WINDOW_MS,
      };
      observer.observe(wrapper, {childList: true});
      watchFrame = requestAnimationFrame(watch);
    });
  }

  return {
    capture,
    dispose() {
      cancelAnimationFrame(captureFrame);
      captureFrame = 0;
      clear();
    },
  };
}

export function useMapEditContinuity(mapId: string | undefined, editorId: string) {
  const bridge = liveMapBridge(true);
  const code = useStore(state => {
    const node = mapId && state.nodeInternals.get(editorId)?.data;
    return node ? node.code || node.defaultCode : undefined;
  });
  const previousCode = React.useRef<unknown>();
  const controller = React.useRef<ReturnType<typeof createMapEditContinuity>>();
  React.useLayoutEffect(() => {
    if (!bridge || !mapId) return;
    const next = createMapEditContinuity(() => bridge.editMap(mapId));
    controller.current = next;
    const insideEditor = (event: Event) =>
      event.target instanceof Element && document.getElementById(editorId + 'resizable')?.contains(event.target);
    const beforeHistoryButton = (event: MouseEvent) => {
      if (insideEditor(event) && (event.target as Element).closest('[data-testid="interaction-undo"], [data-testid="interaction-redo"]')) {
        next.capture();
      }
    };
    const beforeHistoryShortcut = (event: KeyboardEvent) => {
      if (insideEditor(event) && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'z') {
        next.capture();
      }
    };
    // Native Undo/Redo goes through server history. Arm before asking for it
    // so the old frame is already captured when the shared edit arrives.
    window.addEventListener('click', beforeHistoryButton, true);
    window.addEventListener('keydown', beforeHistoryShortcut, true);
    return () => {
      window.removeEventListener('click', beforeHistoryButton, true);
      window.removeEventListener('keydown', beforeHistoryShortcut, true);
      next.dispose();
      controller.current = undefined;
    };
  }, [mapId, editorId, bridge]);

  React.useLayoutEffect(() => {
    if (previousCode.current !== undefined && code !== undefined && code !== previousCode.current) {
      controller.current?.capture();
    }
    previousCode.current = code;
  }, [code]);
}
