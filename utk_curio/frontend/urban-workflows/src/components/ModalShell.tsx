import React, { useCallback, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "@mui/material/Unstable_TrapFocus";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faXmark } from "@fortawesome/free-solid-svg-icons";
import styles from "./ModalShell.module.css";

/** Every mounted ModalShell.
 *
 * Escape must reach exactly one overlay, and two things make that awkward. The
 * catalog drawers listen on `window` too, and a drawer that renders a modal
 * inside itself (the Agent Catalog holds API Settings and agent import) mounted
 * first — so its listener runs first and `stopPropagation` from the modal cannot
 * help. `isTopDrawer` lets those drawers stand down instead, and
 * `modalStackDepth` the other surfaces under them.
 *
 * Among modals, "which one is on top" is decided from the DOM rather than from
 * mount order: React commits child effects before parent ones, so the registry
 * order is inside-out and cannot be trusted for it.
 */
const modalStack = new Set<symbol>();
/** The layers of the stack the drawers hold (`holdDrawerLayer`), as against
 *  the modals, menus and reviews that open over a drawer. */
const drawerLayers = new Set<symbol>();

/** How many ModalShell dialogs, and drawers holding the stack, are open. */
export function modalStackDepth(): number {
  return modalStack.size;
}

/** Whether `self` is the dialog on top. Portals all land in document.body, so
 *  the last open shell in document order is the one painted above the rest. */
function isTopModal(self: HTMLElement | null): boolean {
  if (!self) return false;
  const open = document.querySelectorAll<HTMLElement>('[data-curio-modal-shell="true"]');
  return open[open.length - 1] === self;
}

/** Count a menu or a review opened over a drawer as one more layer, so every
 *  Escape listener below it stands down. Returns the release, for an effect's
 *  cleanup. */
export function holdModalStack(): () => void {
  const token = Symbol("curio-layer");
  modalStack.add(token);
  return () => {
    modalStack.delete(token);
  };
}

/** A header drawer's layer of the stack (API Settings, Monitor, provenance):
 *  while it is held every Escape listener under the drawers stands down, as
 *  for `holdModalStack`, and `isTopDrawer` counts it as a drawer's, not as a
 *  layer over the drawers. Returns the release. Define scenario, beside the
 *  canvas, holds none. */
export function holdDrawerLayer(): () => void {
  const token = Symbol("curio-drawer");
  modalStack.add(token);
  drawerLayers.add(token);
  return () => {
    modalStack.delete(token);
    drawerLayers.delete(token);
  };
}

/**
 * Whether the drawer whose panel is `self` is the top layer, the one an Escape
 * closes; each drawer marks its panel `data-curio-open-drawer` while it is
 * presented. A modal, a menu or a review open over the drawers holds a layer
 * of the stack no drawer holds, and takes Escape while it is open. Among the
 * open drawers the top one is the last in document order, as `isTopModal`
 * finds the top modal: portals all land in document.body, so a drawer opened
 * over another comes after it.
 */
export function isTopDrawer(self: HTMLElement | null): boolean {
  if (!self || modalStack.size > drawerLayers.size) return false;
  const open = document.querySelectorAll<HTMLElement>("[data-curio-open-drawer]");
  return open[open.length - 1] === self;
}

/**
 * Whether a drawer is open as a modal dialog over the page: a catalog drawer,
 * or a top bar's drawer over the canvas, unpinned, over its scrim (its panel
 * is marked `aria-modal` then, `pinnedDrawer`). It answers Escape itself while
 * it is the top layer, yet a catalog drawer holds no layer of the stack, so a
 * panel every drawer opens over, as the agents' chat is, stands down while one
 * is open: its own listener may run before the drawer's, which only then
 * answers the Escape. Pinned, or beside the canvas, a drawer is no modal, and
 * the panels beside it keep their keys.
 */
export function modalDrawerOpen(): boolean {
  return document.querySelector('[data-curio-open-drawer][aria-modal="true"]') !== null;
}

/** The Escapes a layer answered (`answerEscape`). */
const answeredEscapes = new WeakSet<Event>();

/**
 * Mark *ev* as the Escape a layer answers as it closes. One Escape reaches
 * every layer's `window` listener in turn, and a browser commits the close of
 * the layer that answered before the next listener runs: a drawer under it
 * whose listener runs later would find itself the top layer and close too.
 * So every drawer leaves an Escape already answered (`escapeAnswered`), and
 * one Escape closes one layer.
 */
export function answerEscape(ev: Event): void {
  answeredEscapes.add(ev);
}

/** Whether a layer over this one answered *ev* already (`answerEscape`). */
export function escapeAnswered(ev: Event): boolean {
  return answeredEscapes.has(ev);
}

/** What answers an Escape typed into it itself: a dialog (the agents' chat), a
 *  menu, and an open picker, its button and its list (the fork picker's). The
 *  tool rail's palette buttons, which leave Escape alone, are none of them. */
const ANSWERS_ITS_OWN_ESCAPE = [
  '[role="dialog"]',
  '[role="menu"]',
  '[aria-haspopup="listbox"][aria-expanded="true"]',
  '[aria-haspopup="listbox"][aria-expanded="true"] ~ [role="listbox"]',
].join(", ");

/**
 * Whether an Escape at `target` was typed into another panel than the drawer
 * whose panel is `self`, one that answers it itself. A drawer beside the
 * canvas holds no layer of the stack, so those panels keep their Escape while
 * it is open; it leaves them the Escape typed into them, and takes any other.
 */
export function typedIntoAnotherPanel(target: EventTarget | null, self: HTMLElement | null): boolean {
  if (!(target instanceof Element) || self?.contains(target)) return false;
  return target.closest(ANSWERS_ITS_OWN_ESCAPE) !== null;
}

interface ModalShellProps {
  onClose: () => void;
  children: React.ReactNode;
  size?: "default" | "wide" | "large" | "xlarge";
  /** Stack above canvas dock / catalog overlays (--curio-z-modal). */
  layer?: "default" | "overlay";
  /** Keep the packages palette dock open while this modal is interacted with. */
  preservePackagePaletteOpen?: boolean;
  /** id of the consumer's heading, wired to aria-labelledby - the same contract
   *  as DrawerHeader's titleId. Prefer this when the modal renders a heading. */
  titleId?: string;
  /** Accessible name for consumers with no usable heading (GenericDialog's
   *  children are arbitrary). Ignored when titleId is given. */
  label?: string;
}

export default function ModalShell({
  onClose,
  children,
  size = "default",
  layer = "default",
  preservePackagePaletteOpen = false,
  titleId,
  label,
}: ModalShellProps) {
  // Escape closes the dialog. Deliberately routed through the same `onClose`
  // the backdrop and the X use, so a consumer that passes `busy ? () => {} :
  // onClose` (NodeSaveAsModal, PackageMetadataModal) keeps Escape inert
  // mid-save without knowing this exists.
  //
  // Read through a ref so the listener is registered once per mount rather than
  // re-registered whenever the parent re-renders with a fresh closure.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const dialogRef = useRef<HTMLDivElement | null>(null);
  // Which dialog holds the keyboard: the one on top, the same rule as Escape.
  // Two dialogs that both held it would pull the focus back and forth.
  const isTop = useCallback(() => isTopModal(dialogRef.current), []);

  useEffect(() => {
    const token = Symbol("curio-modal");
    modalStack.add(token);
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      // Only the dialog on top responds, so a modal opened over another does
      // not close both.
      if (!isTopModal(dialogRef.current)) return;
      event.stopPropagation();
      // A drawer under it leaves the Escape it answered.
      answerEscape(event);
      onCloseRef.current();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      modalStack.delete(token);
    };
  }, []);

  const packagePaletteActionAttr = preservePackagePaletteOpen
    ? ({ "data-curio-package-palette-node-action": "true" } as const)
    : {};
  const shell = (
    <>
      <div
        className={`${styles.backdrop} nowheel nodrag nopan${
          layer === "overlay" ? ` ${styles.backdropOverlay}` : ""
        }`}
        onClick={onClose}
        {...packagePaletteActionAttr}
      />
      {/* The keyboard stays in the dialog (#921): Tab used to walk out of a
          dialog into the page behind it, so from a dialog over the canvas's
          Discovery Catalog drawer it reached the drawer, whose buttons opened
          a second dialog over the first. MUI's FocusTrap, as MUI's own Modal
          uses it: the dialog takes the focus when it opens, unless a control
          in it already has it (ConfirmDialog's autoFocus); Tab and Shift+Tab
          go round at either end; and a focus that leaves for the page comes
          back. Escape and the backdrop are untouched, and closing leaves the
          focus where it went before. */}
      <FocusTrap open isEnabled={isTop} disableRestoreFocus>
        {/* role="dialog" on the shell, so every modal is announced as one and
            is reachable by the same role queries the catalog drawers already
            answer. The drawers had this from the start; the modals never did,
            which left a screen reader with an unlabeled group and tests with
            nothing to target but headings. tabIndex -1 lets the trap focus
            the dialog itself when nothing in it can take the focus. */}
        <div
          ref={dialogRef}
          tabIndex={-1}
          data-curio-modal-shell="true"
          role="dialog"
          aria-modal="true"
          aria-labelledby={titleId}
          aria-label={titleId ? undefined : label}
          className={`${styles.modal} nowheel nodrag nopan${
            size === "wide" ? ` ${styles.wide}` : ""
          }${size === "large" ? ` ${styles.large}` : ""
          }${size === "xlarge" ? ` ${styles.xlarge}` : ""}${
            layer === "overlay" ? ` ${styles.modalOverlay}` : ""
          }${size === "xlarge" && layer === "overlay" ? ` ${styles.xlargeOverlay}` : ""}`}
          {...packagePaletteActionAttr}
        >
          <button className={styles.closeX} onClick={onClose} aria-label="Close" data-tooltip="Close">
            <FontAwesomeIcon icon={faXmark} />
          </button>
          {children}
        </div>
      </FocusTrap>
    </>
  );

  if (typeof document === "undefined") return shell;
  return createPortal(shell, document.body);
}
