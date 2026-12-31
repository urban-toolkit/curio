/**
 * Whether the canvas is zoomed out so far that its nodes show a summary: `far`.
 *
 * One answer for the whole canvas, kept outside React's state, so a step of a
 * zoom renders no node. The canvas follows its view here (`useFollowedLevel`).
 * As it changes, FAR_ATTR on React Flow's own element has the styles hide what a
 * summary replaces (Node.css), and only what shows in its place listens
 * (`useFar`). Where nothing follows a view, on a dashboard, nodes are whole.
 */
import { createContext, useCallback, useContext, useLayoutEffect, useMemo, useSyncExternalStore, type RefObject } from "react";
import { useStoreApi, type Viewport } from "reactflow";

/** Under this zoom a node shows its summary. */
export const SUMMARY_BELOW = 0.5;

/** Under this zoom a zoomed-out canvas leaves out a scenario's header, whose
 *  letters would be under 3 px on screen. */
export const HEADERS_FROM = 0.25;

/** How far past that line a wheel or a pinch goes before the nodes change, so
 *  that one which rests there does not make them flicker. */
export const GESTURE_MARGIN = 0.02;

/** How far off its size on screen, as a share of it, a summary may be while the
 *  view moves, and how long after its last step it takes its size. */
export const SIZE_SLACK = 1.25;
export const SIZE_SETTLE_MS = 120;

/** On React Flow's own element while its nodes show their summaries. */
export const FAR_ATTR = "data-curio-far";

/** A zoom this near the line is on it: one set to 50% can come back a hair under. */
const ON_THE_LINE = 1e-4;

/** Whether a canvas at *zoom* shows summaries, when it showed them (*was*) or
 *  not. Only a move made by hand waits for the margin: a fit or a button lands
 *  on one zoom, and a dataflow opens the same way each time. */
export function farAt(zoom: number, was: boolean, byHand: boolean): boolean {
  const margin = byHand ? GESTURE_MARGIN : 0;
  return zoom < SUMMARY_BELOW + (was ? margin : -margin) - ON_THE_LINE;
}

export interface CanvasLevel {
  far: () => boolean;
  /** Calls *listener* when `far` changes. */
  subscribe: (listener: () => void) => () => void;
  /** Keeps the canvas's zoom in *element*'s own `--curio-zoom`, by which what
   *  keeps one size on screen divides its sizes, until the returned call. While
   *  the view moves, it follows by steps (`SIZE_SLACK`). */
  size: (element: HTMLElement) => () => void;
}

export interface FollowedLevel extends CanvasLevel {
  /** The view moved to *zoom*, by a hand's gesture or not. */
  moved: (zoom: number, byHand: boolean) => void;
  /** The canvas is drawn at *zoom*. */
  drawnAt: (zoom: number) => void;
}

export function createCanvasLevel(): FollowedLevel {
  let far = false;
  // The zoom the sized elements are drawn for, and the canvas's own.
  let zoom = 1;
  let atZoom = 1;
  let settling: ReturnType<typeof setTimeout> | undefined;
  const listeners = new Set<() => void>();
  const sized = new Set<HTMLElement>();
  const write = (element: HTMLElement) => element.style.setProperty("--curio-zoom", String(zoom));
  const writeAll = () => {
    clearTimeout(settling);
    if (zoom === atZoom) return;
    zoom = atZoom;
    sized.forEach(write);
  };
  return {
    far: () => far,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    // Each element for itself: on the canvas, every element of every editor
    // would inherit it, and a step of a zoom would style them all again.
    size: (element) => {
      sized.add(element);
      write(element);
      return () => void sized.delete(element);
    },
    moved: (to, byHand) => {
      const next = farAt(to, far, byHand);
      if (next === far) return;
      far = next;
      listeners.forEach((listener) => listener());
    },
    // While a gesture moves the view, Chrome scales a picture of it, which each
    // new size would have it paint again: the sizes go with the view until they
    // are off by the slack, and are made exact once it rests.
    drawnAt: (to) => {
      if (to === atZoom) return;
      atZoom = to;
      if (Math.max(to / zoom, zoom / to) >= SIZE_SLACK) return writeAll();
      clearTimeout(settling);
      settling = setTimeout(writeAll, SIZE_SETTLE_MS);
    },
  };
}

const ALWAYS_WHOLE: CanvasLevel = { far: () => false, subscribe: () => () => {}, size: () => () => {} };

export const CanvasLevelContext = createContext<CanvasLevel>(ALWAYS_WHOLE);

/** Whether nodes show their summaries: a component that asks renders as that changes. */
export function useFar(): boolean {
  const level = useContext(CanvasLevelContext);
  return useSyncExternalStore(level.subscribe, level.far);
}

/** Keeps the canvas's zoom on the element of *ref* while it is drawn (`CanvasLevel.size`). */
export function useSized(ref: RefObject<HTMLElement | null>): void {
  const level = useContext(CanvasLevelContext);
  useLayoutEffect(() => (ref.current ? level.size(ref.current) : undefined), [level, ref]);
}

type Moved = (event: MouseEvent | TouchEvent | null, view: Viewport) => void;

/**
 * The level of the canvas this is called in, inside its flow's provider, and
 * what follows its moves: pass `onMove` to its `<ReactFlow>`, which calls *also*
 * first. React Flow gives that call the event of a gesture, and none for a fit,
 * a button or a step of an animated focus. Its first view reaches no `onMove`,
 * so it is read here.
 */
export function useFollowedLevel(also?: Moved): { level: CanvasLevel; onMove: Moved } {
  const store = useStoreApi();
  const level = useMemo(createCanvasLevel, []);

  useLayoutEffect(() => {
    const mark = () => store.getState().domNode?.toggleAttribute(FAR_ATTR, level.far());
    const first = store.getState().transform[2];
    level.drawnAt(first);
    level.moved(first, false);
    mark();
    const stops = [
      level.subscribe(mark),
      store.subscribe((state, before) => {
        level.drawnAt(state.transform[2]);
        // React Flow's element is there once it has mounted.
        if (state.domNode !== before.domNode) mark();
      }),
    ];
    return () => stops.forEach((stop) => stop());
  }, [store, level]);

  const onMove = useCallback<Moved>((event, view) => {
    also?.(event, view);
    level.moved(view.zoom, event !== null);
  }, [level, also]);
  return useMemo(() => ({ level, onMove }), [level, onMove]);
}
