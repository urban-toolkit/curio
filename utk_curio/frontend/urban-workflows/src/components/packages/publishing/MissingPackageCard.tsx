import React from "react";
import { packageInitial } from "../../../services/packages";
import type { PackagePayload } from "../../../services/packages";
import { CatalogKindIcon } from "../../catalog/CatalogKindVisuals";
import styles from "./PackageCard.module.css";

export interface MissingPackageCardProps {
  pkg: PackagePayload;
  /** Someone else's dataflow, whose nodes draw from its owner's copies: the
   *  card says that the owner has none. */
  someoneElses: boolean;
  busy: boolean;
  /** The package whose own action is under way, as on the cards beside it. */
  cardActionDir?: string | null;
  onUninstall?: (pkg: PackagePayload) => void;
  /** False in a dataflow that has not been saved yet, which the click saves. */
  hasProject?: boolean;
}

/**
 * The row of a package the dataflow lists and nobody has: neither the account,
 * or the dataflow's owner, nor the catalog. It looks like the package cards
 * beside it, with no details, no Install and no drag, since there is nothing
 * to open, to install or to drop.
 */
export const MissingPackageCard: React.FC<MissingPackageCardProps> = ({
  pkg,
  someoneElses,
  busy,
  cardActionDir,
  onUninstall,
  hasProject = true,
}) => (
  <article className={styles.card} data-pkg-dir={pkg.dirName}>
    <div className={styles.cardAvatarCol}>
      <CatalogKindIcon
        className={`${styles.cardIcon} ${styles.cardIcon_package}`}
        kind="package"
        size="md"
        tooltip={false}
      >
        <span className={styles.cardIconText}>{packageInitial(pkg.name)}</span>
      </CatalogKindIcon>
    </div>
    <div className={styles.cardBody}>
      <h3 className={styles.cardTitle}>{pkg.name}</h3>
      <div className={styles.cardMetaRow}>
        <span className={styles.cardMetaText}>{`${pkg.packageId} · v${pkg.major}`}</span>
      </div>
      <p className={styles.cardNote}>
        {someoneElses
          ? "Neither the dataflow's owner nor the catalog has this package."
          : "Neither your account nor the catalog has this package."}
      </p>
    </div>
    <div className={styles.cardAction}>
      {onUninstall ? (
        <div className={styles.cardSecondaryActions}>
          <button
            type="button"
            className={styles.btnSecondary}
            disabled={busy || cardActionDir === pkg.dirName}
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
