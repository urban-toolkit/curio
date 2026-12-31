import { useContext, useEffect, useState, type RefObject } from "react";
import { CanvasLevelContext } from "../../providers/flow/canvasLevel";

/** On a node's summary, and on its name over a chart or a map: what stands for
 *  the node while the canvas is zoomed out, and is not the node itself. */
export const SUMMARY_ATTR = "data-curio-node-summary";

/** Whether the focus is in the node itself, in *card* and not in its summary. */
function holdsFocus(card: HTMLElement | null): boolean {
  const at = document.activeElement;
  return !!card && !!at && card.contains(at) && !at.closest(`[${SUMMARY_ATTR}]`);
}

/**
 * Whether the node drawn in *card* stays whole though the canvas is zoomed out:
 * somebody is at work in it. A hidden editor would lose the focus, and the next
 * Backspace would delete the selected node.
 *
 * It goes by `document.activeElement`, never by `:focus`: a window that loses
 * the focus keeps the first, so looking at another window hides no editor.
 */
export function useHeldWhole(card: RefObject<HTMLElement | null>): boolean {
  const level = useContext(CanvasLevelContext);
  const [held, setHeld] = useState(false);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const look = () => setHeld(level.far() && holdsFocus(card.current));
    // The focus is somewhere else once the event is over. A field that closes
    // takes it away with no event at all, which the next press shows.
    const lookSoon = () => {
      clearTimeout(timer);
      timer = setTimeout(look);
    };
    const stop = level.subscribe(look);
    document.addEventListener("focusin", look);
    document.addEventListener("focusout", lookSoon);
    document.addEventListener("pointerdown", lookSoon, true);
    return () => {
      stop();
      clearTimeout(timer);
      document.removeEventListener("focusin", look);
      document.removeEventListener("focusout", lookSoon);
      document.removeEventListener("pointerdown", lookSoon, true);
    };
  }, [level, card]);
  return held;
}
