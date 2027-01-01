import React from "react";
import clsx from "clsx";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import type { IconDefinition } from "@fortawesome/fontawesome-svg-core";
import { useHeaderIconDragClick } from "../utils/headerIconDragClick";

/**
 * A button of a node's header: rename, minimize, the node's menu, delete.
 *
 * A real ``<button>`` rather than a ``role="button"`` SVG. The previous shape
 * put ``role``, ``tabIndex`` and a hand-rolled ``onKeyDown`` on the icon itself
 * and passed ``title`` to ``FontAwesomeIcon`` — but ``title`` is in that
 * component's ``DEFAULT_PROP_KEYS``, so it was consumed instead of reaching the
 * DOM, and FontAwesome additionally stamps ``aria-hidden="true"`` on any icon
 * with no ``aria-label``. The result was a control that was in the tab order
 * and invisible to assistive technology at the same time, with no hover tooltip
 * either.
 *
 * The button carries the name and the tooltip, the icon is decorative.
 * ``useHeaderIconDragClick`` is what makes it press: a press that drags moves
 * the node. Every one has the same box, 26 px, with a background under the
 * pointer (`.curio-node-button` in Node.css).
 */
export const HeaderIconButton = React.forwardRef<
  HTMLButtonElement,
  {
    icon: IconDefinition;
    /** Its tooltip, and its name when *name* gives none. */
    title: string;
    name?: string;
    className?: string;
    onActivate: () => void;
  } & Pick<React.AriaAttributes, "aria-haspopup" | "aria-expanded">
>(function HeaderIconButton({ icon, title, name = title, className, onActivate, ...aria }, ref) {
  const handlers = useHeaderIconDragClick(onActivate);
  return (
    <button
      ref={ref}
      type="button"
      className={clsx("curio-node-button", className)}
      aria-label={name}
      data-tooltip={title}
      {...aria}
      {...handlers}
    >
      <FontAwesomeIcon icon={icon} aria-hidden />
    </button>
  );
});
