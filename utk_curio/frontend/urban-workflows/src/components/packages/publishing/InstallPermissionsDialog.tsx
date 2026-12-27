import React, { useId } from "react";
import type { PackagePayload, ResolveConflict } from "../../../services/packages";
import { describePackagePermission } from "../../../utils/packagePermissions";
import ModalShell from "../../ModalShell";
import { ForAgentsInReview } from "./PackageForAgents";
import styles from "./InstallPermissionsDialog.module.css";

export interface InstallPermissionsDialogProps {
  pkg: PackagePayload;
  conflicts: ResolveConflict[];
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
  /**
   * Label for the confirm button. Defaults to the per-dataflow wording used by
   * the Node Catalog drawer; the /catalog/nodes page passes the all-projects
   * wording, since that surface writes the user's defaults rather than one
   * dataflow's lockfile.
   */
  confirmLabel?: string;
  /** The confirm button's label while the action runs. */
  busyLabel?: string;
  /**
   * The add waits for the dataflow's id: the Node Catalog drawer's Add while
   * the dataflow is still opening. The review says so and its confirm stays
   * off until the id comes; Cancel still works.
   */
  waitingForDataflow?: boolean;
}

/** The review over the page, on its own backdrop: the Node Catalog drawer's,
 *  the /catalog/nodes page's and an editor's request's. */
export const InstallPermissionsDialog: React.FC<InstallPermissionsDialogProps> = (props) => (
  <div className={styles.backdrop} role="dialog" aria-modal="true">
    <InstallPermissionsReview {...props} />
  </div>
);

/**
 * The same review through ModalShell, for a surface that slides on a transform
 * (the agent chat panel): ModalShell draws it on `document.body`, where a fixed
 * box covers the page rather than the panel, and holds the modal stack, so
 * Escape answers the review (as Cancel) and not the surface under it. A busy
 * review keeps Escape and the backdrop inert, as its Cancel is.
 */
export const InstallPermissionsModal: React.FC<
  InstallPermissionsDialogProps & { layer?: "default" | "overlay" }
> = ({ layer = "default", ...props }) => {
  const titleId = useId();
  return (
    <ModalShell onClose={props.busy ? () => undefined : props.onCancel} titleId={titleId} layer={layer}>
      <InstallPermissionsReview {...props} titleId={titleId} inShell />
    </ModalShell>
  );
};

const InstallPermissionsReview: React.FC<
  InstallPermissionsDialogProps & { titleId?: string; inShell?: boolean }
> = ({
  pkg,
  conflicts,
  busy,
  onCancel,
  onConfirm,
  confirmLabel = "Add to project",
  busyLabel = "Adding…",
  waitingForDataflow = false,
  titleId,
  inShell = false,
}) => {
  const hasConflicts = conflicts.length > 0;
  // The packages it names in `dependencies.packages` are added with it.
  const packageDeps = Object.entries(pkg.dependencies.packages ?? {});
  const pythonDeps = Object.entries(pkg.dependencies.python);
  const jsDeps = Object.entries(pkg.dependencies.js);

  return (
    // A stable hook for e2e captures: the module class is hashed. In a
    // ModalShell the shell is the card, so the review draws none of its own.
    <div className={inShell ? styles.inShell : styles.modal} data-curio-add-review="true">
        <h2 id={titleId} className={styles.title}>Add &quot;{pkg.name}&quot;</h2>
        <p className={styles.subtitle}>
          {pkg.publisher} · v{pkg.version}
        </p>

        {pkg.permissions.length > 0 && (
          <>
            <p className={styles.depsTitle}>Permissions requested</p>
            <ul className={styles.permList}>
              {pkg.permissions.map((perm) => {
                const meaning = describePackagePermission(perm);
                return (
                  <li key={perm} className={styles.permItem}>
                    <span className={styles.permIcon}>●</span>
                    {perm}
                    {meaning ? ` — ${meaning}` : ""}
                  </li>
                );
              })}
            </ul>
          </>
        )}

        <ForAgentsInReview pkg={pkg} />

        {(packageDeps.length > 0 || pythonDeps.length > 0 || jsDeps.length > 0) && (
          <div className={styles.depsBox}>
            <p className={styles.depsTitle}>Dependencies</p>
            {packageDeps.map(([name, range]) => (
              <div key={`package:${name}`} className={styles.depRow}>
                <code>package · {name}</code>
                <code>{range}</code>
              </div>
            ))}
            {pythonDeps.map(([pkg, range]) => (
              <div key={`py:${pkg}`} className={styles.depRow}>
                <code>python · {pkg}</code>
                <code>{range}</code>
              </div>
            ))}
            {jsDeps.map(([pkg, range]) => (
              <div key={`js:${pkg}`} className={styles.depRow}>
                <code>js · {pkg}</code>
                <code>{range}</code>
              </div>
            ))}
          </div>
        )}

        {hasConflicts && (
          <div className={styles.conflictsBox}>
            <p className={styles.conflictTitle}>Dependency conflicts with installed packages</p>
            {conflicts.map((c) => (
              <div key={c.package}>
                <p>
                  <strong>{c.package}</strong>
                </p>
                <ul style={{ margin: "4px 0", paddingLeft: 18 }}>
                  {c.ranges.map((r) => (
                    <li key={r.packageDir}>
                      <code>{r.packageDir}</code>: <code>{r.range}</code>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
            <p className={styles.conflictHint}>
              Remove one of the conflicting packages before adding this one.
            </p>
          </div>
        )}

        {busy && (
          <div className={styles.installProgress}>
            <div className={styles.installProgressBar}>
              <div className={styles.installProgressStripe} />
            </div>
            <div className={styles.installProgressHint}>
              Installing package + pip-installing its Python deps. Heavy
              ML packages (torch, transformers) can take several minutes
              on a cold env, so keep this window open.
            </div>
          </div>
        )}

        {waitingForDataflow && (
          <p className={styles.waitingNote}>Waiting for this dataflow to open.</p>
        )}

        <div className={styles.footer}>
          <button type="button" className={styles.ghostButton} onClick={onCancel} disabled={busy}>
            Cancel
          </button>
          <button
            type="button"
            className={styles.actionButton}
            onClick={onConfirm}
            disabled={busy || hasConflicts || waitingForDataflow}
          >
            {busy ? busyLabel : confirmLabel}
          </button>
        </div>
    </div>
  );
};
