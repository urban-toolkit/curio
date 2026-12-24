import React from "react";
import {
  PackagePayload,
  beginPackageCardDrag,
  endModelCardDrag,
  endPackageCardDrag,
  isModelPackage,
  packageCardNodes,
  packageInitial,
  primaryCategory,
  writeModelCardDrag,
  writePackageCardDragData,
} from "../../../services/packages";
import {
  CatalogKindIcon,
} from "../../catalog/CatalogKindVisuals";
import { modelMetaLine } from "../../models/catalog/modelFacts";
import { paletteItemAttrs } from "../../menus/nodes/toolsPaletteDismiss";
import styles from "./PackageCard.module.css";

/**
 * The icon tile is coloured by the package's node category, so it matches both
 * the chip you filtered with and the left border the canvas paints on a node of
 * that category. It used to be a character-sum hash of `dirName`, which meant
 * three `data` packages could render in three unrelated colours while a
 * `computation` package borrowed one of them.
 */
function iconVariantForCategory(category: string): string {
  return (styles as Record<string, string>)[`cardIcon_${category}`] ?? styles.cardIcon_package;
}


export interface PackageCardProps {
  pkg: PackagePayload;
  isInstalled: boolean;
  /** The dataflow lists the package and the account has no copy of it, as
   *  after an install that failed: Install brings the copy. */
  needsInstall?: boolean;
  /** Curio is installing the package by itself: the card says so where Install
   *  would stand. */
  installing?: boolean;
  hasUpdate: boolean;
  /** The catalog entry for this package, used to show the target update version. */
  catalogRow: PackagePayload | undefined;
  busy: boolean;
  /** When set, this card's secondary actions show a busy state. */
  cardActionDir?: string | null;
  onInstall: (pkg: PackagePayload) => void;
  /** Update: replace the store copy with the catalog row it is handed. */
  onUpdate: (pkg: PackagePayload) => void;
  onUninstall?: (pkg: PackagePayload) => void;
  /** False in a dataflow that has not been saved yet. Only wording now: the
   *  control stays enabled and its click saves the dataflow before removing,
   *  because a package the account defaults seeded into a new dataflow has to
   *  be removable from it (#220). */
  hasProject?: boolean;
  onOpenDetails?: (pkg: PackagePayload) => void;
}

export const PackageCard: React.FC<PackageCardProps> = ({
  pkg,
  isInstalled,
  needsInstall = false,
  installing = false,
  hasUpdate,
  catalogRow,
  busy,
  cardActionDir,
  onInstall,
  onUpdate,
  onUninstall,
  hasProject = true,
  onOpenDetails,
}) => {
  const cardBusy = busy || cardActionDir === pkg.dirName;
  // Author actions (Publish / Unpublish) are suppressed on read-only
  // packages (e.g. ``curio.builtin@1``, ``model.curio.ddrnet23-slim@1``): the
  // backend rejects modify/publish there anyway, so don't tempt users with
  // buttons that 4xx. The Published BADGE still renders (it's
  // informational, not destructive).
  // Uninstall is a project-lockfile operation, not a modification of the
  // package files, so `readOnly` doesn't gate it. Only ``curio.builtin@*``
  // is genuinely non-uninstallable (backend enforces; see
  // ``uninstall_from_project``).
  const isUninstallable = !pkg.dirName.startsWith("curio.builtin@");
  const showUninstall = isInstalled && onUninstall != null && isUninstallable;
  // Unpublish only makes sense for a package that IS in the shared catalog —
  // without the isPublished check it offered to unpublish packages that had
  // never been published.

  const cat = primaryCategory(pkg);
  // A model package is the Model Catalog's card: the model's kind tile, the
  // weights' license in its meta line, and the whole card a drag source. On a
  // node it swaps the node's model; on the canvas it is its package's card and
  // makes the package's node, as a Node Catalog card does.
  const model = isModelPackage(pkg) ? pkg : null;
  const modelDrag = model
    ? {
        draggable: true,
        "data-model-id": model.packageId,
        ...paletteItemAttrs("models", model.packageId),
        onDragStart: (event: React.DragEvent<HTMLElement>) => writeModelCardDrag(event.dataTransfer, model),
        onDragEnd: () => endModelCardDrag(),
      }
    : {};
  // A node package's card drags when the package has a node: dropped on the
  // canvas it becomes that node, or the one picked from a menu of the
  // package's nodes, after the package's Add when the dataflow has not added
  // it (`usePackageCardDrop`).
  const cardNodes = model ? [] : packageCardNodes(pkg);
  const nodeDraggable = cardNodes.length > 0;
  const nodeDrag = nodeDraggable
    ? {
        draggable: true,
        ...paletteItemAttrs("packages", cardNodes.map((node) => node.nodeType)),
        onDragStart: (event: React.DragEvent<HTMLElement>) => {
          const payload = beginPackageCardDrag(pkg);
          if (payload) writePackageCardDragData(event.dataTransfer, payload);
        },
        onDragEnd: () => endPackageCardDrag(),
      }
    : {};

  return (
    <article
      className={model || nodeDraggable ? `${styles.card} ${styles.cardDraggable}` : styles.card}
      /* Stable hook for e2e locators: the CSS module class is hashed, and
         keying on the display name couples tests to copy that has been
         renamed repeatedly. Mirrors data-pkg-palette-coords. */
      data-pkg-dir={pkg.dirName}
      {...modelDrag}
      {...nodeDrag}
    >
      {/* The square, and the way into the package's details beneath it - the
          same position on every drawer card. */}
      <div className={styles.cardAvatarCol}>
        {/* The square is the same affordance as the link beneath it, so it is
            a button too - on every drawer card. */}
        <button
          type="button"
          className={
            model
              ? `${styles.cardAvatar} ${styles.avatar_model} ${styles.cardAvatarButton}`
              : `${styles.cardIcon} ${styles.cardAvatarButton}`
          }
          /* Short: the name is in its accessible name. */
          data-tooltip={onOpenDetails ? "View details" : undefined}
          aria-label={`View ${pkg.name} details`}
          disabled={!onOpenDetails}
          onClick={() => onOpenDetails?.(pkg)}
        >
          {model ? (
            <CatalogKindIcon
              className={`${styles.cardIcon} ${styles.avatar_model}`}
              kind="model"
              size="md"
              title="Model package"
              tooltip={false}
            />
          ) : (
            <CatalogKindIcon
              className={`${styles.cardIcon} ${styles.cardIconPackage} ${iconVariantForCategory(cat)} `}
              kind="package"
              size="md"
              title="Node package"
              tooltip={false}
            >
              <span className={styles.cardIconText}>
                {packageInitial(pkg.name)}
              </span>
            </CatalogKindIcon>
          )}
        </button>
        {onOpenDetails ? (
          <button
            type="button"
            className={styles.avatarDetailsLink}
            onClick={() => onOpenDetails(pkg)}
          >
            View details
          </button>
        ) : null}
      </div>

      {/* The Agent drawer's card body, which is the baseline all three now
          share: a title and ONE meta line. This carried a `CatalogItemRowHeader`
          strip, a differently-classed `<p className={cardMeta}>`, and a
          four-chip tag row on top of that - three rows of chrome around one
          package name, where the Agent card next door had one.

          Nothing informative was dropped, only re-sited: the category, the node
          count and a non-stable channel all read perfectly well as meta text,
          and the update chip stays a chip because it is the one item here that
          is actionable state rather than description. */}
      <div className={styles.cardBody}>
        <h3 className={styles.cardTitle}>{pkg.name}</h3>
        <div className={styles.cardMetaRow}>
          <span className={styles.cardMetaText}>
            {(model
              ? [modelMetaLine(model)]
              : [
                  pkg.publisher || pkg.packageId,
                  `v${pkg.version}`,
                  cat,
                  `${pkg.templates.length} node${pkg.templates.length === 1 ? "" : "s"}`,
                  (pkg.channel ?? "stable") !== "stable" ? pkg.channel : null,
                ]
            )
              .filter(Boolean)
              .join(" · ")}
          </span>
          {hasUpdate && catalogRow ? (
            <span className={`${styles.tag} ${styles.tagUpdate}`}>
              Update to {catalogRow.version}
            </span>
          ) : null}
        </div>
        {/* A model's weights' license, on a line of its own so it reads in
            full: what the weights may be used for is the one fact a card
            cannot leave to its details. */}
        {model ? (
          <div className={styles.cardMetaRow}>
            <span
              className={`${styles.cardMetaText} ${styles.cardMetaWrap}`}
              data-curio-weights-license="true"
            >
              {model.model.license}
            </span>
          </div>
        ) : null}
      </div>

      {/* Actions */}
      <div className={styles.cardAction}>
        {!isInstalled ? (
          <button
            type="button"
            className={styles.btnInstall}
            disabled={cardBusy}
            data-tooltip={`Add ${pkg.name} to this project`}
            onClick={() => onInstall(pkg)}
          >
            Add to project
          </button>
        ) : installing ? (
          <button type="button" className={styles.btnInstall} disabled>
            Installing…
          </button>
        ) : needsInstall ? (
          <button
            type="button"
            className={styles.btnInstall}
            disabled={cardBusy}
            data-tooltip={`Install ${pkg.name} in your account`}
            onClick={() => onInstall(pkg)}
          >
            Install
          </button>
        ) : hasUpdate ? (
          <button
            type="button"
            className={`${styles.btnInstall} ${styles.btnInstallAccent}`}
            disabled={cardBusy}
            onClick={() => onUpdate(catalogRow ?? pkg)}
          >
            Update
          </button>
        ) : null}

        {/* Publishing is not a card action on any surface: it is an
            account-level decision about one package, and it lives in the Node
            Catalog page's detail drawer with the other decisions. */}
        {showUninstall ? (
          <div className={styles.cardSecondaryActions}>
            <button
              type="button"
              className={styles.btnSecondary}
              /* Not gated on `hasProject`, matching its two peers. This branch
                 IS reachable before the first save: `projectInstalledDirs`
                 falls back to the account defaults when there is no project, so
                 a default package renders Remove on an unsaved dataflow - and
                 the gate then left a disabled control and nothing else, the
                 same dead end as the Agent and Data cards (#190, #199).
                 `performUninstall` saves the dataflow on the click now. */
              disabled={cardBusy}
              data-tooltip={
                hasProject
                  ? `Remove ${pkg.name} from this project`
                  : `Remove ${pkg.name}; this saves the dataflow first`
              }
              onClick={() => onUninstall(pkg)}
            >
              Remove from project
            </button>
          </div>
        ) : null}
      </div>
    </article>
  );
};
