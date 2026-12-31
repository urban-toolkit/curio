import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import clsx from "clsx";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import type { IconDefinition } from "@fortawesome/fontawesome-svg-core";
import { answerEscape } from "../ModalShell";
import menuStyles from "../menus/darkMenu.module.css";

/** Space kept between a menu and the window's edges. */
export const WINDOW_MARGIN = 8;

/** Whether what a person did last was at the keyboard: a menu they open then
 *  starts on its first row, and one the mouse opens on none, whose ring would
 *  read as a choice. */
let atTheKeyboard = false;
window.addEventListener("keydown", () => void (atTheKeyboard = true), true);
window.addEventListener("pointerdown", () => void (atTheKeyboard = false), true);

/** *start* moved back just enough for *size* to end inside *limit*, but
 *  never past the margin at its start. */
export function fitInside(start: number, size: number, limit: number): number {
  if (start + size <= limit - WINDOW_MARGIN) return start;
  return Math.max(WINDOW_MARGIN, limit - WINDOW_MARGIN - size);
}

/**
 * The pop-up menu a right-click opens, in one place: a browse card's, and a
 * canvas node's (NodeMenu).
 *
 * Every browse grid in the app is the same object: a card you select, with a
 * detail drawer on the right offering what can be done to it. Only the projects
 * page answered a right-click, though - the Node, Data and Agent Catalogs let
 * the event through to the browser, so the same gesture on the same-shaped card
 * produced an app menu on one page and Back/Reload/View Page Source on the
 * other three (#285).
 *
 * The projects page's menu was written inline, which is why nothing else could
 * have one without copying it. It lives here now, and all four grids render it.
 * Keep it that way: a fifth grid should import this rather than grow its own.
 *
 * How it closes and how the keyboard moves in it are the component's, not the
 * caller's, so a new surface cannot forget either: a press anywhere else, the
 * wheel, which moves what the menu was opened on, and Escape close it; it takes
 * the focus as it opens, the arrows, Home and End move it, and it goes back
 * where it was as the menu closes.
 */

export interface CardContextMenuItem {
  /** Returned to `onSelect`. The caller's own action id. */
  id: string;
  label: string;
  /**
   * Red, and phrased as a way out. Reserve it for actions that destroy
   * something: the catalogs' "Remove from all projects" detaches an item and
   * leaves it in the catalog, and the drawer paints that in the light
   * way-out style rather than in danger red - so the menu does too.
   */
  destructive?: boolean;
  disabled?: boolean;
  icon?: IconDefinition;
  /** A row that turns a setting on or off: whether it is on. */
  checked?: boolean;
  /** A line above the row sets it apart from the others. */
  apart?: boolean;
}

export interface CardContextMenuProps {
  /** Viewport coordinates, straight from the contextmenu event. */
  x: number;
  y: number;
  /** Where the menu goes, from its size, when that is not at *x* and *y*. */
  place?: (size: { width: number; height: number }) => { left: number; top: number };
  items: CardContextMenuItem[];
  onSelect: (id: string) => void;
  onDismiss: () => void;
  /** Names the menu for assistive tech, e.g. "Dataset actions". */
  ariaLabel: string;
  /** "overlay": over the canvas's catalog drawers (--curio-z-modal, as
   *  ModalShell's overlay layer), for a menu a card dropped from a drawer opens. */
  layer?: "default" | "overlay";
  /** The button that opened the menu, whose press its owner answers by
   *  closing it. */
  opener?: HTMLElement | null;
}

export const CardContextMenu: React.FC<CardContextMenuProps> = ({
  x,
  y,
  place,
  items,
  onSelect,
  onDismiss,
  ariaLabel,
  layer = "default",
  opener = null,
}) => {
  // Opened near the window's right or bottom edge, the menu moves back inside
  // it, and a menu taller than the window scrolls: a package's nodes can be
  // many, and rows past the edge were out of reach.
  const panelRef = useRef<HTMLDivElement | null>(null);
  const [size, setSize] = useState<{ width: number; height: number } | null>(null);
  useLayoutEffect(() => {
    const panel = panelRef.current;
    if (!panel) return;
    const { width, height } = panel.getBoundingClientRect();
    setSize((prev) => (prev && prev.width === width && prev.height === height ? prev : { width, height }));
  }, [items]);

  // A press elsewhere says where the focus goes.
  const pressedElsewhere = useRef(false);

  useEffect(() => {
    const inside = (e: Event) =>
      e.target instanceof Node && !!(panelRef.current?.contains(e.target) || opener?.contains(e.target));
    const dismiss = (e: Event) => {
      if (!inside(e)) onDismiss();
    };
    const onPointerDown = (e: Event) => {
      if (inside(e)) return;
      pressedElsewhere.current = true;
      onDismiss();
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      answerEscape(e);
      onDismiss();
    };
    document.addEventListener("click", dismiss);
    // On the way down: React Flow's pane stops presses and wheels from bubbling.
    document.addEventListener("pointerdown", onPointerDown, true);
    document.addEventListener("wheel", dismiss, { capture: true, passive: true });
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("click", dismiss);
      document.removeEventListener("pointerdown", onPointerDown, true);
      document.removeEventListener("wheel", dismiss, true);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [onDismiss, opener]);

  const rows = () =>
    Array.from(panelRef.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []);

  useLayoutEffect(() => {
    const before = document.activeElement;
    ((atTheKeyboard && rows()[0]) || panelRef.current)?.focus({ preventScroll: true });
    return () => {
      if (pressedElsewhere.current) return;
      // Once the menu is gone, unless what was chosen took the focus, as the
      // field that renames a node does.
      queueMicrotask(() => {
        if (document.activeElement !== null && document.activeElement !== document.body) return;
        if (before instanceof HTMLElement && before.isConnected) before.focus({ preventScroll: true });
      });
    };
  }, []);

  const onKeyDown = (e: React.KeyboardEvent) => {
    const all = rows();
    const at = all.findIndex((row) => row === document.activeElement);
    const to = {
      ArrowDown: (at + 1) % all.length,
      ArrowUp: (at <= 0 ? all.length : at) - 1,
      Home: 0,
      End: all.length - 1,
    }[e.key];
    if (to !== undefined) {
      e.preventDefault();
      all[to]?.focus({ preventScroll: false });
    } else if (e.key === "Tab" || e.key === "Escape") {
      e.preventDefault();
      // The menu's alone: a drawer under it stays open.
      if (e.key === "Escape") answerEscape(e.nativeEvent);
      onDismiss();
    }
  };

  if (items.length === 0) return null;

  const at = size && place
    ? place(size)
    : {
        left: size ? fitInside(x, size.width, window.innerWidth) : x,
        top: size ? fitInside(y, size.height, window.innerHeight) : y,
      };

  return (
    <div
      ref={panelRef}
      role="menu"
      aria-label={ariaLabel}
      tabIndex={-1}
      data-curio-card-context-menu="true"
      className={menuStyles.panel}
      onKeyDown={onKeyDown}
      // At the pointer, over everything on the page.
      style={{
        position: "fixed",
        ...at,
        zIndex: layer === "overlay" ? "var(--curio-z-modal)" : 9999,
        maxHeight: window.innerHeight - 2 * WINDOW_MARGIN,
        overflowY: "auto",
      }}
    >
      {items.map((item) => (
        <React.Fragment key={item.id}>
          {item.apart ? <div className={menuStyles.divider} role="separator" /> : null}
          <button
            type="button"
            role={item.checked === undefined ? "menuitem" : "menuitemcheckbox"}
            aria-checked={item.checked}
            disabled={item.disabled}
            className={clsx(menuStyles.item, item.destructive && menuStyles.itemDestructive)}
            // Inline as well as in the class: the colour is the row's meaning,
            // and a test without the stylesheet still has to see it.
            style={item.destructive ? { color: "var(--curio-danger)" } : undefined}
            onClick={() => {
              onSelect(item.id);
              onDismiss();
            }}
          >
            {item.icon ? <FontAwesomeIcon className={menuStyles.itemIcon} icon={item.icon} aria-hidden /> : null}
            {item.icon ? <span>{item.label}</span> : item.label}
            {/* Shown, not read: aria-checked already says it, and the row keeps its name. */}
            {item.checked !== undefined ? (
              <span className={menuStyles.itemState} aria-hidden="true">
                {item.checked ? "On" : "Off"}
              </span>
            ) : null}
          </button>
        </React.Fragment>
      ))}
    </div>
  );
};

export default CardContextMenu;
