import { useLayoutEffect, useRef, useState } from "react";

/** The least a node's title shows in its header, about eight characters with
 *  its "…": below it, the header makes room. */
export const TITLE_FLOOR_PX = 64;

/** The width from which a node's tabs are words. */
export const TAB_WORDS_FROM_PX = 500;

/** How a node header makes room for its title (`useHeaderFit`). */
export type HeaderFit = {
  /** The pills show as their icons alone, each still the button it is, with
   *  its name and its tooltip. */
  pillsCompact: boolean;
  /** The editor's tabs are icons, whatever the node's width. */
  tabIcons: boolean;
  /** The tabs and Minimize are in the node's menu alone. */
  tabsInMenu: boolean;
  /** So are Rename and Delete node, and the header says no status: the icon's
   *  check says Done, its Play that the node runs, and its body why it failed. */
  bare: boolean;
};

/** The steps a header takes for its title, in the order of `HeaderFit`. */
const STEPS = 4;

/** What a header is measured by: its own width, the room its title has while
 *  its tools show, the title's whole width, and which tabs it holds, shown or
 *  not. Null when there is nothing to measure: its title is being edited, its
 *  field in its place, or the header is not laid out (a minimized node). */
function measure(header: HTMLElement): { width: number; room: number; whole: number; tabs: string } | null {
  const title = header.querySelector<HTMLElement>("[data-curio-node-title]");
  const width = header.clientWidth;
  if (!title || width === 0) return null;
  const style = window.getComputedStyle(header);
  const px = (value: string) => parseFloat(value) || 0;
  const gap = px(style.columnGap);
  let room = width - px(style.paddingLeft) - px(style.paddingRight);
  for (const part of partsOf(header)) {
    if (part.contains(title)) continue;
    // The status word and the tools have one place, as wide as the wider.
    const taken = Math.max(...(isTheEnd(part) ? partsOf(part) : [part]).map((one) => one.offsetWidth));
    if (taken > 0) room -= taken + gap;
  }
  const tabs = Array.from(header.querySelectorAll("[data-rr-ui-event-key]"), (tab) => tab.getAttribute("data-rr-ui-event-key"));
  return { width, room, whole: title.scrollWidth, tabs: tabs.join() };
}

const partsOf = (box: HTMLElement) => Array.from(box.children) as HTMLElement[];
const isTheEnd = (part: HTMLElement) => part.hasAttribute("data-curio-header-end");

/**
 * How a node header makes room for its title, a step at a time, each taken
 * only while the title would show less than `TITLE_FLOOR_PX` (or less than
 * its whole, when shorter) beside the header's tools: first its pills go
 * compact, then its tabs are icons, then the tabs and Minimize are in the
 * node's menu alone, and last so are Rename and Delete node, and its status
 * goes. So a narrow node shows its name.
 *
 * The room is worked out from the other parts' widths, the tools' among them,
 * which they keep while hidden (Node.css): the title shows more of itself then,
 * and the steps are the same whether the pointer is over the node or not.
 *
 * The header and its parts are watched through a ResizeObserver, and measured
 * again whenever one changes size: a resize, a tab that arrives with the
 * editor, a font that loads. A step is undone, the last first, only once the
 * header is as wide as when it was taken plus what the title lacked then, so
 * the header never flickers between two steps. *resetKey* names what in the
 * header can change so that it has room again: when it or a tab changes, the
 * header is measured anew from its first step, before the page is drawn. While
 * the title is being edited or the header is not laid out, the steps stay as
 * they are, and a new key waits: the header is measured anew once the title is
 * back or the header is laid out, which may be a frame after it shows again.
 */
export function useHeaderFit(header: HTMLElement | null, resetKey: string): HeaderFit {
  // How many steps the header takes.
  const [step, setStep] = useState(0);
  // What it was last measured by: a change measures it again.
  const [seen, setSeen] = useState("");
  // For each step taken, the header width at which it is undone.
  const undoneAt = useRef<number[]>([]);
  // The resetKey and the tabs the steps were taken for.
  const takenFor = useRef("");

  useLayoutEffect(() => {
    if (!header || typeof ResizeObserver === "undefined") return;
    // A header with nothing to measure reads apart from any it can be
    // measured by, so its title's return measures it again.
    const read = () => setSeen(JSON.stringify(measure(header)));
    read();
    const observer = new ResizeObserver(read);
    observer.observe(header);
    // The tools change size apart from their box, which they leave at rest.
    for (const part of partsOf(header)) [part, ...(isTheEnd(part) ? partsOf(part) : [])].forEach((one) => observer.observe(one));
    // The title that gives way to its field (EditableNodeHeaderLabel), and a tab
    // that comes or goes while the tabs are in the menu, may change no size, so
    // they are watched too.
    const swaps = typeof MutationObserver === "undefined" ? null : new MutationObserver(read);
    swaps?.observe(header, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      swaps?.disconnect();
    };
  }, [header, resetKey, step]);

  useLayoutEffect(() => {
    const now = header && measure(header);
    if (!now) return;
    const key = `${resetKey}|${now.tabs}`;
    if (takenFor.current !== key) {
      takenFor.current = key;
      if (step !== 0) {
        setStep(0);
        return;
      }
    }
    if (step > 0 && now.width >= undoneAt.current[step - 1]) {
      setStep(step - 1);
      return;
    }
    if (step >= STEPS) return;
    const floor = Math.min(TITLE_FLOOR_PX, now.whole);
    if (now.room < floor) {
      undoneAt.current[step] = now.width + (floor - now.room);
      setStep(step + 1);
    }
  }, [header, step, seen, resetKey]);

  return { pillsCompact: step >= 1, tabIcons: step >= 2, tabsInMenu: step >= 3, bare: step >= 4 };
}
