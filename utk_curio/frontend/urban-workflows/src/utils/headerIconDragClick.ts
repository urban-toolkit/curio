import { useCallback, useRef } from "react";

/** Max pointer movement (px) still treated as a click, not a canvas drag. */
const CLICK_DRAG_THRESHOLD_PX = 6;

export type HeaderIconDragClickHandlers = {
  onPointerDown: (e: React.PointerEvent) => void;
  onPointerUp: (e: React.PointerEvent) => void;
  /** Swallow a press's native click, so drag-release does not double-fire
   *  actions, and take the keyboard's, which no press comes before. */
  onClick: (e: React.MouseEvent) => void;
  /** A press that asks for a menu (Ctrl and a click, on a Mac) presses nothing. */
  onContextMenu: () => void;
};

/**
 * Handlers for a button on a React Flow node: a short press of the main button
 * activates the action, and so do Enter and Space, which a button answers with
 * a click of its own; press-and-drag lets the parent node move (do not use
 * `nodrag`). A press of another button, such as the one that opens the node's
 * menu, activates nothing.
 */
export function useHeaderIconDragClick(onActivate: () => void): HeaderIconDragClickHandlers {
  const downRef = useRef<{ x: number; y: number } | null>(null);

  const onPointerDown = useCallback((e: React.PointerEvent) => {
    downRef.current = e.button ? null : { x: e.clientX, y: e.clientY };
  }, []);

  const onPointerUp = useCallback(
    (e: React.PointerEvent) => {
      const down = downRef.current;
      downRef.current = null;
      if (!down) return;
      const dx = e.clientX - down.x;
      const dy = e.clientY - down.y;
      if (dx * dx + dy * dy > CLICK_DRAG_THRESHOLD_PX * CLICK_DRAG_THRESHOLD_PX) return;
      e.stopPropagation();
      onActivate();
    },
    [onActivate],
  );

  const onClick = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault();
      // `detail` counts the presses of a click: none for a key's.
      if (e.detail === 0) onActivate();
    },
    [onActivate],
  );

  const onContextMenu = useCallback(() => {
    downRef.current = null;
  }, []);

  return { onPointerDown, onPointerUp, onClick, onContextMenu };
}
