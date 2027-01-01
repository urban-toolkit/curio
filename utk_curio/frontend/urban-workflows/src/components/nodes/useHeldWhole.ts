import { useContext, useMemo, useSyncExternalStore, type RefObject } from "react";
import { CanvasLevelContext, type CanvasLevel } from "../../providers/flow/canvasLevel";

/** On a node's summary, and on its name over a chart or a map: what stands for
 *  the node while the canvas is zoomed out, and is not the node itself. */
export const SUMMARY_ATTR = "data-curio-node-summary";

/** Whether *at* is in the node itself, in *card* and not in its summary. */
const inNode = (card: HTMLElement | null, at: EventTarget | null) =>
  !!card && at instanceof Element && card.contains(at) && !at.closest(`[${SUMMARY_ATTR}]`);

/** Whether somebody is at work in the node of *card*, on a canvas at *level*. */
function holdOf(card: RefObject<HTMLElement | null>, level: CanvasLevel) {
  // The last press was in the node while it was held. A press on what takes no
  // focus, such as Play or an output's text, gives it to React Flow's element
  // around the card: the node is still being used, and the press has to end on
  // what it began on.
  let pressed = false;
  const held = () => {
    if (!level.far()) return false;
    const at = document.activeElement;
    return inNode(card.current, at) || (pressed && !!at && at === card.current?.closest(".react-flow__node"));
  };
  const subscribe = (changed: () => void) => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    // The focus is somewhere else once the event is over. A field that closes
    // takes it away with no event at all, which the next press shows.
    const soon = () => {
      clearTimeout(timer);
      timer = setTimeout(changed);
    };
    const press = (event: PointerEvent) => {
      pressed = held() && inNode(card.current, event.target);
      soon();
    };
    const stop = level.subscribe(changed);
    document.addEventListener("focusin", changed);
    document.addEventListener("focusout", soon);
    document.addEventListener("pointerdown", press, true);
    return () => {
      stop();
      clearTimeout(timer);
      document.removeEventListener("focusin", changed);
      document.removeEventListener("focusout", soon);
      document.removeEventListener("pointerdown", press, true);
    };
  };
  return { held, subscribe };
}

/**
 * Whether the node drawn in *card* stays whole though the canvas is zoomed out:
 * somebody is at work in it. A hidden editor would lose the focus, and the next
 * Backspace would delete the selected node.
 *
 * It goes by `document.activeElement`, never by `:focus`: a window that loses
 * the focus keeps the first, so looking at another window hides no editor. It
 * is read as the level is (`useFar`), so both change in one render: an editor
 * hidden for one frame has lost its focus.
 */
export function useHeldWhole(card: RefObject<HTMLElement | null>): boolean {
  const level = useContext(CanvasLevelContext);
  const { held, subscribe } = useMemo(() => holdOf(card, level), [card, level]);
  return useSyncExternalStore(subscribe, held);
}
