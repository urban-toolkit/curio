import { useLayoutEffect, useRef, useState } from "react";

/** The least a node's title shows in its header, about eight characters with
 *  its "…": below it, the header makes room. */
export const TITLE_FLOOR_PX = 64;

/** How a node header makes room for its title (`useHeaderFit`). */
export type HeaderFit = {
  /** The pills show compact: the category pill left out, and the PACKAGE,
   *  DATASET and OUTPUT pills as their icons alone, each still the button it
   *  is, with its name and its tooltip. */
  pillsCompact: boolean;
  /** The tools (the editor's tabs, Save output, the gear, the icons, Minimize
   *  and Delete node) step aside: hidden, they leave the header's row to the
   *  title (Node.css). Shown, they are back in the row, where the executed mark
   *  and the run status give way to them, the title gives way next, and then
   *  the tools are cut from their start (styles.tsx). */
  toolsAside: boolean;
};

/** The steps a header takes for its title, in order: its pills go compact,
 *  then its tools step aside. */
const STEPS = 2;

/**
 * How a node header makes room for its title, a step at a time, each taken
 * only while the title would show less than `TITLE_FLOOR_PX` (or less than
 * its whole, when shorter): first its pills go compact, then its tools, which
 * keep their room in the row while hidden, step aside. So a narrow node shows
 * its name, and a node that has room shows its pills whole and keeps its tools
 * in the row.
 *
 * The header and its title's box (`data-curio-node-title-box`) are watched
 * through a ResizeObserver, and the title is measured again whenever either
 * changes size: a resize, or something beside the title that took room from
 * it. A step is undone, the last first, only once the header is as wide as
 * when it was taken plus what the title lacked then, so the header never
 * flickers between two steps. *resetKey* names what beside the title can
 * change while neither box changes size, or can give room back: when it
 * changes, the header is measured anew from its first step, before the page
 * is drawn.
 */
export function useHeaderFit(header: HTMLElement | null, resetKey: string): HeaderFit {
  // How many steps the header takes: 0 none, 1 compact pills, 2 the tools aside too.
  const [step, setStep] = useState(0);
  // The header's width and the title's, as last read: a change measures again.
  const [seen, setSeen] = useState("");
  // For each step taken, the header width at which it is undone.
  const undoneAt = useRef<number[]>([]);
  // The resetKey the steps were taken for.
  const takenFor = useRef(resetKey);

  useLayoutEffect(() => {
    if (!header || typeof ResizeObserver === "undefined") return;
    const read = () => {
      const title = header.querySelector<HTMLElement>("[data-curio-node-title]");
      setSeen(`${header.clientWidth}:${title ? title.clientWidth : 0}`);
    };
    read();
    const observer = new ResizeObserver(read);
    observer.observe(header);
    // The box the title sits in, which stays while the title itself is
    // replaced by its field and back (EditableNodeHeaderLabel).
    const titleBox = header.querySelector<HTMLElement>("[data-curio-node-title-box]");
    if (titleBox) observer.observe(titleBox);
    return () => observer.disconnect();
  }, [header, resetKey]);

  useLayoutEffect(() => {
    if (!header) return;
    if (takenFor.current !== resetKey) {
      takenFor.current = resetKey;
      if (step !== 0) {
        setStep(0);
        return;
      }
    }
    if (step > 0 && header.clientWidth >= undoneAt.current[step - 1]) {
      setStep(step - 1);
      return;
    }
    if (step >= STEPS) return;
    const title = header.querySelector<HTMLElement>("[data-curio-node-title]");
    if (!title) return;
    const shown = title.clientWidth;
    const whole = title.scrollWidth;
    const floor = Math.min(TITLE_FLOOR_PX, whole);
    if (whole > shown + 1 && shown < floor) {
      undoneAt.current[step] = header.clientWidth + (floor - shown);
      setStep(step + 1);
    }
  }, [header, step, seen, resetKey]);

  return { pillsCompact: step >= 1, toolsAside: step >= 2 };
}
