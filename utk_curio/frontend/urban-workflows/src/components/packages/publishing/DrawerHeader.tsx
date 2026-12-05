import React from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faThumbtack, faXmark } from "@fortawesome/free-solid-svg-icons";
import { CatalogKindIcon } from "../../catalog/CatalogKindVisuals";
import type { CatalogItemKind } from "../../catalog/CatalogKindVisuals";
import styles from "./DrawerHeader.module.css";

export interface DrawerHeaderProps {
  pinned?: boolean;
  /** Renders the pin button. The catalog drawers pin; API Settings and
   *  Monitor do not. */
  onPinToggle?: () => void;
  onClose: () => void;
  /** Catalog item kind shown as the type icon. Defaults to the Node Catalog;
   *  null shows no icon. */
  kind?: CatalogItemKind | null;
  title?: string;
  titleId?: string;
  /** null shows no subtitle block. */
  subtitle?: string | null;
  closeAriaLabel?: string;
  /** Extra controls between the title and the close button. Rendered only
   *  when given, so the Node and Data drawers are unchanged. */
  actions?: React.ReactNode;
}

/**
 * Top bar + subtitle block shared by the canvas drawers. Renders the pin/close
 * controls, the drawer title with its kind icon, and a one-line subtitle.
 */
export const DrawerHeader: React.FC<DrawerHeaderProps> = ({
  pinned = false,
  onPinToggle,
  onClose,
  kind = "package",
  title = "Node Catalog",
  titleId = "node-catalog-drawer-title",
  subtitle = "Node packages available in this project.",
  closeAriaLabel = "Close Node Catalog drawer",
  actions,
}) => (
  <>
    <header className={styles.topBar}>
      {onPinToggle ? (
        <button
          type="button"
          className={`${styles.iconBtn} ${pinned ? styles.iconBtnActive : ""}`}
          aria-label={pinned ? "Unpin drawer" : "Pin drawer open"}
          aria-pressed={pinned}
          data-tooltip={pinned ? "Unpin drawer" : "Keep open while you use the canvas"}
          onClick={onPinToggle}
        >
          <FontAwesomeIcon icon={faThumbtack} aria-hidden />
        </button>
      ) : null}

      <div className={styles.drawerTitleRow}>
        {kind ? <CatalogKindIcon kind={kind} size="sm" /> : null}
        <h2 id={titleId} className={styles.drawerTitle}>
          {title}
        </h2>
      </div>

      {actions}

      {/* Its tooltip says its name, below it: a drawer under the top bar
          (Define scenario) would put one above it over the bar's Sign out,
          and a tooltip takes the pointer. Over the bar, a drawer has no room
          above it anyway. */}
      <button
        type="button"
        className={styles.iconBtn}
        aria-label={closeAriaLabel}
        data-tooltip={closeAriaLabel}
        data-tooltip-side="bottom"
        onClick={onClose}
      >
        <FontAwesomeIcon icon={faXmark} aria-hidden />
      </button>
    </header>

    {subtitle ? (
      <div className={styles.subtitleBlock}>
        <p className={styles.subtitle}>{subtitle}</p>
      </div>
    ) : null}
  </>
);
