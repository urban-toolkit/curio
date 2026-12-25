import React from "react";
import {
  DATASET_FORMAT_LABEL,
  DatasetCatalogItem,
  datasetDisplayTitle,
  datasetSource,
  datasetSubtitle,
  shownFormat,
} from "../../../services/datasetCatalog";
import {
  CatalogKindIcon,
} from "../../catalog/CatalogKindVisuals";
import {
  isSharedCatalogDataset,
} from "../../../services/datasetCatalog";
import {
  absoluteDate,
  datasetCountCompact as datasetCount,
  relativeTimeOrEmpty as relativeTime,
} from "./datasetDetailHelpers";
import { DatasetConnectionBadge } from "./DatasetConnectionBadge";
import { paletteItemAttrs } from "../../menus/nodes/toolsPaletteDismiss";
import styles from "../../packages/publishing/PackageCard.module.css";

// ── Version helper ───────────────────────────────────────────────────────────

/** Extract the ``@N`` major version from a dirName like ``computed.abc123@1``. */
function datasetVersion(dirName?: string | null): string | null {
  if (!dirName) return null;
  const m = dirName.match(/@(\d+)$/);
  return m ? `v${m[1]}` : null;
}

// ── Format helpers ───────────────────────────────────────────────────────────

function formatAvatarClass(dataset: DatasetCatalogItem): string {
  return styles[`avatar_${shownFormat(dataset)}` as keyof typeof styles] ?? "";
}

// ── Props ────────────────────────────────────────────────────────────────────

export interface DatasetCardProps {
  dataset: DatasetCatalogItem;
  isInstalled: boolean;
  busy: boolean;
  draggable?: boolean;
  onDragStart?: (event: React.DragEvent<HTMLElement>) => void;
  onDragEnd?: () => void;
  onInstall: (dataset: DatasetCatalogItem) => void;
  onUninstall?: (dataset: DatasetCatalogItem) => void;
  /** False in a dataflow that has not been saved yet: there is no project to
   *  remove from, so the control shows disabled rather than vanishing. */
  hasProject?: boolean;
  onDelete?: (dataset: DatasetCatalogItem) => void;
  onOpenDetails?: (dataset: DatasetCatalogItem) => void;
  /** Another card beside it reads the same (`datasetLookAlikes`): it says the
   *  day and the time, not how long ago. */
  exactTime?: boolean;
}

// ── Component ────────────────────────────────────────────────────────────────

export const DatasetCard: React.FC<DatasetCardProps> = ({
  dataset,
  isInstalled,
  busy,
  draggable = true,
  onDragStart,
  onDragEnd,
  onInstall,
  onUninstall,
  hasProject = true,
  onDelete,
  onOpenDetails,
  exactTime = false,
}) => {
  const cardBusy = busy;
  const showUninstall = isInstalled && onUninstall != null;
  // Delete permanently removes an account-level computed dataset from the Data
  // Catalog (distinct from Uninstall, which only detaches it from this project).
  const isComputedAsset = dataset.origin === "computed" || Boolean(dataset.producerNodeId);
  // Never offer Delete on something that came from the shared catalog: those
  // rows carry producerNodeId, so `isComputedAsset` alone would light up a
  // Delete button the backend (correctly) 403s.
  //
  // `origin !== "hub"` alone does not hold: INSTALLING a catalog dataset gives
  // its copy the origin "imported", in a store folder named after the dataset,
  // so a published-computed dataset the user merely installed would offer
  // Delete. `isSharedCatalogDataset` reads that folder too: one outside the
  // account's own (`imported.`, `computed.`) holds a catalog dataset.
  // A file the user uploaded is an account-level asset just as much as a node
  // output is, and the one they are most likely to want rid of on purpose. It
  // used to have no Delete at all: the only way to remove it was to remove it
  // from the last dataflow using it, which deleted it as a side effect of a
  // differently-named action.
  const isOwnUpload =
    String(dataset.dirName ?? "").startsWith("imported.") ||
    dataset.origin === "imported";
  const showDelete =
    onDelete != null &&
    (isComputedAsset || isOwnUpload) &&
    !isSharedCatalogDataset(dataset);

  const count = datasetCount(dataset);
  const time = exactTime ? absoluteDate(dataset.updatedAt) : relativeTime(dataset.updatedAt);
  const source = datasetSource(dataset);
  const version = datasetVersion(dataset.dirName);
  const metaParts = [count, time].filter(Boolean).join(" · ");

  const title = datasetDisplayTitle(dataset);
  const formatLabel = DATASET_FORMAT_LABEL[shownFormat(dataset)];
  const detailsLabel = `View ${title} (${formatLabel}) details`;


  return (
    <article
      className={styles.card}
      /* Same attribute the palette rows carry (DatasetPaletteRows), so a
         card and its palette row share one identifier across surfaces. */
      data-dataset-id={dataset.id}
      {...paletteItemAttrs("datasets", dataset.id)}
      draggable={draggable}
      onDragStart={onDragStart}
      onDragEnd={onDragEnd}
    >
      {/* Format avatar, and the way in directly beneath it. */}
      <div className={styles.cardAvatarCol}>
        <button
          type="button"
          className={`${styles.cardAvatar} ${formatAvatarClass(dataset)} ${styles.cardAvatarButton}`}
          /* Short: the name is in its accessible name. */
          data-tooltip="View details"
          aria-label={detailsLabel}
          onClick={() => onOpenDetails?.(dataset)}
        >
          <CatalogKindIcon
            className={`${styles.cardIcon} ${formatAvatarClass(dataset)} `}
            kind="dataset"
            size="md"
            title={detailsLabel}
            decorative
            tooltip={false}
          />
        </button>
        {onOpenDetails ? (
          <button
            type="button"
            className={styles.avatarDetailsLink}
            /* The avatar already carries `detailsLabel` as its accessible name;
               this one is hidden from the a11y tree so the card does not expose
               two controls with the same name for the same action. */
            aria-hidden
            tabIndex={-1}
            onClick={() => onOpenDetails(dataset)}
          >
            View details
          </button>
        ) : null}
      </div>

      {/* Body */}
      {/* The Agent drawer's card body, the baseline all three now share: a
          title and ONE meta line. This carried a `CatalogItemRowHeader` strip
          and a tag row on top of its meta row - three rows of chrome around one
          dataset name.

          Nothing informative was dropped, only re-sited: the format, the row
          count, the update time and the source all read as meta text. The
          connection badge stays a badge, because - like the package card's
          update chip - it is live state rather than description. A saved
          output says the dataflow it comes from on a line of its own, which
          wraps, in place of its store folder. */}
      <div className={styles.cardBody}>
        <h3 className={styles.cardTitle}>{title}</h3>

        <div className={styles.cardMetaRow}>
          <span className={styles.cardMetaText}>
            {[
              formatLabel,
              version,
              source ? null : datasetSubtitle(dataset),
              metaParts,
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
          <DatasetConnectionBadge dataset={dataset} className={styles.connBadge} />
        </div>
        {source ? <p className={styles.cardNote}>{source}</p> : null}
      </div>

      {/* Actions */}
      <div className={styles.cardAction}>
        {!isInstalled ? (
          <button
            type="button"
            className={styles.btnInstall}
            disabled={cardBusy}
            /* Its Remove twin has had a tooltip in both states since this pair
               was evened up; Add had none on either the Data or the Node card,
               while the Agent card had one. Three buttons, two conventions. */
            data-tooltip={`Add ${dataset.title} to this project`}
            onClick={() => onInstall(dataset)}
          >
            Add to project
          </button>
        ) : null}

        {/* Publishing is not a card action on any surface. It is an
            account-level decision about one item, and it belongs where the
            other decisions about that item are: the Data Catalog page's detail
            drawer. On a card it competed with the card's identity and put a
            deployment-wide write one click from a browse gesture. */}
        {(showUninstall || showDelete) && (
          // Order is the vocabulary made visible: actions first (dark), then
          // the destructive ones (light), with Delete last of all so the most
          // final thing on the card is the furthest from the first thing.
          <div className={styles.cardSecondaryActions}>
            {showUninstall ? (
              <button
                type="button"
                className={styles.btnSecondary}
                /* Not gated on `hasProject`. `isInThisDataflow` returns true for
                   an account default before the first save - that is the whole
                   point of it - so this branch renders on an unsaved dataflow
                   and gating here left the card showing a disabled control and
                   nothing else. `performUninstall` already awaits
                   `ensureProjectId`, so the click creates the dataflow the same
                   way Add does. Same defect as the Agent drawer's (#190, #199). */
                disabled={cardBusy}
                data-tooltip={
                  hasProject
                    ? `Remove ${dataset.title} from this project`
                    : `Remove ${dataset.title}; this saves the dataflow first`
                }
                onClick={() => onUninstall(dataset)}
              >
                Remove from project
              </button>
            ) : null}
            {showDelete ? (
              <button
                type="button"
                className={styles.btnSecondary}
                disabled={cardBusy}
                data-tooltip={`Permanently delete ${dataset.title} from your Data Catalog`}
                onClick={() => onDelete(dataset)}
              >
                Delete
              </button>
            ) : null}
          </div>
        )}
      </div>
    </article>
  );
};
