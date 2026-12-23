import React from "react";

import { CatalogFormatBadge } from "../../components/catalog/CatalogKindVisuals";
import {
  DISCOVERY_RESOURCE_KIND_LABEL,
  jobProgress,
  jobProgressLabel,
  discoveryThumbnailPath,
  type DiscoveryAcquireBody,
  type DiscoveryAcquireJob,
  type DiscoveryDeclaredResource,
  type DiscoveryResource as Row,
} from "../../services/discoveryCatalog";
import { useAuthedObjectUrl } from "../../utils/useAuthedObjectUrl";
import { DiscoveryAddDialog, narrowableFields } from "./DiscoveryAddDialog";
import { DiscoveryFilesPanel } from "./DiscoveryFilesPanel";
import { DiscoverySourceIcon } from "./DiscoverySourceIcon";
import styles from "./DiscoveryResourceRow.module.css";

/** Sample thumbnails a collection row shows. */
const ROW_SAMPLES = 4;

/** What a row of a storage source needs beyond a portal's. */
export interface StorageRowContext {
  dirName: string;
  /** What the manifest declares about the row's resource. */
  declared?: DiscoveryDeclaredResource;
  /** Adds the row, all of it or narrowed. */
  onAdd: (resource: Row, body: DiscoveryAcquireBody) => void;
}

export interface DiscoveryResourceRowProps {
  resource: Row;
  /** Shown on a federated result, where a row's portal is not implied by the
   *  page. Omitted on a single-source page, where it would repeat. */
  showSource?: boolean;
  iconUrl?: string | null;
  /** *parameters* are the answers to what the row asks, when it was narrowed
   *  before its download (an area, say). */
  onDownload?: (resource: Row, format: string, parameters?: Record<string, unknown>, title?: string) => void;
  /** The download in flight or just finished for this row, if any. */
  job?: DiscoveryAcquireJob;
  onCancel?: (resource: Row) => void;
  onDismiss?: (resource: Row) => void;
  /** Opens the dataset a finished (or earlier) download landed as. The page
   *  shows it in the Data Catalog's details modal, the one every other
   *  catalog opens, so reaching it never leaves the Discovery Catalog page. */
  onViewDataset?: (datasetId: string) => void;
  /** Present on a storage source's rows, which are added rather than
   *  downloaded, and can be narrowed or opened file by file. */
  storage?: StorageRowContext;
  /** A service source's row: downloaded once its questions are answered, and
   *  named after the place unless the person names it. */
  service?: boolean;
  /** An endpoint source's row: added in one click, with nothing downloaded. */
  endpoint?: boolean;
  /** Opens a model a model source's row was added as, in the Model Catalog. */
  onViewModel?: (modelId: string) => void;
}

const SampleThumb: React.FC<{ path: string; name: string }> = ({ path, name }) => {
  const { url } = useAuthedObjectUrl(path);
  return url ? (
    <img className={styles.sample} src={url} alt={name} data-tooltip={name} />
  ) : (
    // An empty thumbnail stands in for the image, named as its tooltip says.
    <span className={styles.sample} role="img" aria-label={name} data-tooltip={name} />
  );
};

/**
 * One dataset on a portal.
 *
 * A row rather than a card: a portal answers with tens of these, and the
 * tiles on `/catalog/discovery` are for the handful of sources you choose between.
 * Formats use the shared `CatalogFormatBadge`, so a CSV here is the same
 * colour as a CSV in the Data Catalog.
 */
export function DiscoveryResourceRow({
  resource,
  showSource = false,
  iconUrl = null,
  onDownload,
  job,
  onCancel,
  onDismiss,
  onViewDataset,
  storage,
  service = false,
  endpoint = false,
  onViewModel,
}: DiscoveryResourceRowProps) {
  const [format, setFormat] = React.useState<string>(resource.formats[0] ?? "");
  const [adding, setAdding] = React.useState(false);
  // A portal row that asks something optional (an area) downloads whole in one
  // click, and is narrowed first from its own dialog.
  const [narrowing, setNarrowing] = React.useState(false);
  const parameters = resource.parameters ?? [];
  const asksSomething = parameters.length > 0;
  const mustAsk = parameters.some((p) => p.required);
  // A storage row that takes an Area is named after the place it covers.
  const asksArea = parameters.some((p) => p.type === "area");
  const [filesOpen, setFilesOpen] = React.useState(false);
  // A portal row is held one format at a time: holding the CSV is not holding
  // the GeoJSON, so the row offers the format picked and not yet held. A
  // storage row has one format, and is held as a whole.
  // A model row is added whole, to the Model Catalog.
  const modelRow = resource.kind === "model";
  const heldFormats = resource.heldFormats ?? {};
  const heldId = modelRow
    ? resource.alreadyHeldModelId ?? null
    : storage ? resource.alreadyHeldDatasetId : heldFormats[format] ?? null;
  const held = Boolean(heldId);
  const heldList = storage || modelRow
    ? []
    : resource.formats.filter((f) => heldFormats[f]).map((f) => f.toUpperCase());
  const running = job != null && (job.status === "queued" || job.status === "running");
  // Part of a row, added from the Add dialog or the Files list, downloaded
  // for an area or dates, or a file whose import left layers out, is not the
  // row: the row stays offered whole, as the listing offers it once it reloads
  // (`user_store._whole`; "an add that left layers out leaves the whole row to
  // add" in `storageRows.test.tsx`).
  const jobSource = (
    job?.dataset as
      | { discoverySource?: { narrowed?: boolean; parametersHash?: string; layersLeftOut?: number } }
      | null
      | undefined
  )?.discoverySource;
  const jobNotWhole = Boolean(jobSource?.narrowed || jobSource?.parametersHash || jobSource?.layersLeftOut);
  // What a download for an area or dates landed as: offered beside the row's
  // Download and Narrow…, which fetch another part of it, or all of it.
  const partLanded =
    job?.status === "completed" && jobSource?.parametersHash && !storage && !modelRow ? job.datasetId : null;
  // A finished download counts for the format it fetched only. A row with no
  // format of its own (a pasted link) is whatever its file turned out to be.
  const jobFormat = (job?.dataset as { format?: string } | null | undefined)?.format;
  // A pasted link's row downloads nothing more, so it stands for what its job
  // landed as, all of the file or the part in an area.
  const linkRow = !storage && !modelRow && !onDownload;
  const finished =
    job?.status === "completed" &&
    (!jobNotWhole || linkRow) &&
    (Boolean(storage) || !jobFormat || !format || jobFormat === format);
  const failed = job != null && (job.status === "failed" || job.status === "refused");
  const landedAt = (finished ? (modelRow ? job?.model?.id : job?.datasetId) : null) ?? heldId;
  // The row offers its Add or Download, rather than the dataset or model it landed as.
  const offersAction = !running && !((finished || held) && landedAt && (modelRow ? onViewModel : onViewDataset));
  // Why that Add or Download is off: on the button, and in the row.
  const unavailable = offersAction && !resource.acquirable ? resource.unavailableReason || null : null;
  const kind = resource.kind ?? null;
  const description = [
    resource.description,
    endpoint &&
      "Adding it downloads nothing: maps stream it straight from its service, and a node downloads only the tiles it reads.",
  ].filter(Boolean).join(" ");
  const splitBy = storage?.declared?.splitBy ?? [];
  const perFile = storage?.declared?.datasets === "per-file";
  const samples =
    storage && kind && kind !== "table" ? (resource.samples ?? []).slice(0, ROW_SAMPLES) : [];

  const add = () => {
    if (!storage) return;
    if (narrowableFields(resource, splitBy).length > 0 || asksSomething) setAdding(true);
    else storage.onAdd(resource, { title: resource.name });
  };

  // Beside Download, and beside View dataset: holding all of a portal row is
  // not holding an area of it.
  const narrow =
    !storage && asksSomething && onDownload && resource.acquirable ? (
      <button
        type="button"
        className={styles.filesToggle}
        data-tooltip="Download only part of it, such as the rows inside an area"
        onClick={() => setNarrowing(true)}
      >
        Narrow…
      </button>
    ) : null;
  const viewDataset = (datasetId: string) =>
    onViewDataset ? (
      <button type="button" className={styles.viewDataset} onClick={() => onViewDataset(datasetId)}>
        {endpoint ? "View endpoint" : "View dataset"}
      </button>
    ) : null;

  // A job on the row closes its Files list: the list's own Add would start a
  // second one.
  React.useEffect(() => {
    if (running) setFilesOpen(false);
  }, [running]);

  return (
    <article className={styles.row} data-discovery-resource={resource.resourceId}>
      <div className={styles.body}>
        <h3 className={styles.title}>{resource.name}</h3>
        <p className={styles.meta}>
          {[resource.publisher, resource.updatedAt ? `updated ${resource.updatedAt.slice(0, 10)}` : null]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {description ? <p className={styles.description}>{description}</p> : null}
        <div className={styles.badges}>
          {showSource ? (
            <span className={styles.sourceTag} data-tooltip={resource.sourceName}>
              <DiscoverySourceIcon iconUrl={iconUrl} name={resource.sourceName} size="sm" />
              {resource.sourceName}
            </span>
          ) : null}
          {kind ? (
            <span className={styles.kind}>
              {endpoint ? "Map tiles" : DISCOVERY_RESOURCE_KIND_LABEL[kind] ?? kind}
            </span>
          ) : null}
          {modelRow
            ? null
            : (endpoint ? ["endpoint"] : resource.formats).map((f) => (
                <CatalogFormatBadge key={f} label={f.toUpperCase()} formatKey={f} />
              ))}
          {modelRow ? (
            held ? <span className={styles.held}>In your Model Catalog</span> : null
          ) : storage || endpoint ? (
            held || (endpoint && finished) ? <span className={styles.held}>In your Data Catalog</span> : null
          ) : heldList.length > 0 ? (
            <span className={styles.held}>In your Data Catalog as {heldList.join(", ")}</span>
          ) : null}
          {resource.landingUrl ? (
            <a
              className={styles.landing}
              href={resource.landingUrl}
              target="_blank"
              rel="noreferrer noopener"
            >
              {modelRow ? "View the model's page ↗" : "View on the portal ↗"}
            </a>
          ) : null}
        </div>
        {unavailable ? (
          <p className={styles.unavailable} role="note">
            {unavailable}
          </p>
        ) : null}
        {samples.length > 0 && storage ? (
          <div className={styles.samples} role="group" aria-label={`Files in ${resource.name}`}>
            {samples.map((relpath, index) => (
              <SampleThumb
                key={relpath}
                name={relpath}
                path={discoveryThumbnailPath(storage.dirName, resource.resourceId, index)}
              />
            ))}
          </div>
        ) : null}
      </div>

      <div className={styles.actions}>
        {running && !endpoint ? (
          <ProgressPanel job={job!} onCancel={() => onCancel?.(resource)} />
        ) : (
          <>
            {storage && !perFile ? (
              <button
                type="button"
                className={styles.filesToggle}
                aria-expanded={filesOpen}
                onClick={() => setFilesOpen((open) => !open)}
              >
                {filesOpen ? "Hide files" : "Files"}
              </button>
            ) : null}
            {!storage && resource.formats.length > 1 ? (
              <select
                className={styles.formatSelect}
                value={format}
                aria-label={`Download format for ${resource.name}`}
                onChange={(e) => setFormat(e.target.value)}
              >
                {resource.formats.map((f) => (
                  <option key={f} value={f}>
                    {f.toUpperCase()}
                  </option>
                ))}
              </select>
            ) : null}
            {modelRow && (finished || held) && landedAt && onViewModel ? (
              <button
                type="button"
                className={styles.viewDataset}
                onClick={() => onViewModel(landedAt)}
              >
                View model
              </button>
            ) : (finished || held) && landedAt && onViewDataset && !modelRow ? (
              <>
                {storage ? (
                  <button
                    type="button"
                    className={styles.filesToggle}
                    data-tooltip="Add the row again, as its files are now"
                    onClick={() => storage.onAdd(resource, { title: resource.name, refresh: true })}
                  >
                    Add again
                  </button>
                ) : narrow}
                {viewDataset(landedAt)}
              </>
            ) : storage ? (
              <button
                type="button"
                className={styles.download}
                disabled={!resource.acquirable}
                data-tooltip={unavailable ?? undefined}
                onClick={add}
              >
                Add to Data Catalog
              </button>
            ) : (
              <>
                {narrow}
                {/* An endpoint's add is done at once, so its button waits in
                    place rather than giving way to the progress. */}
                <button
                  type="button"
                  className={styles.download}
                  disabled={running || !onDownload || !resource.acquirable}
                  data-tooltip={onDownload ? unavailable ?? undefined : "Downloading is not available here"}
                  onClick={() => (mustAsk ? setNarrowing(true) : onDownload?.(resource, format))}
                >
                  {modelRow ? "Add to Model Catalog" : endpoint ? "Add to Data Catalog" : "Download"}
                </button>
                {partLanded ? viewDataset(partLanded) : null}
              </>
            )}
          </>
        )}
      </div>

      {filesOpen && storage ? (
        <DiscoveryFilesPanel
          dirName={storage.dirName}
          resourceId={resource.resourceId}
          onAddFiles={(files) => {
            setFilesOpen(false);
            storage.onAdd(resource, {
              title: `${resource.name} (${files.length.toLocaleString()} ${files.length === 1 ? "file" : "files"})`,
              files,
            });
          }}
        />
      ) : null}

      {adding && storage ? (
        <DiscoveryAddDialog
          resource={resource}
          splitBy={splitBy}
          titleFromPlace={asksArea}
          onCancel={() => setAdding(false)}
          onAdd={(body) => {
            setAdding(false);
            storage.onAdd(resource, body);
          }}
        />
      ) : null}

      {narrowing && !storage ? (
        <DiscoveryAddDialog
          resource={resource}
          splitBy={[]}
          verb="download"
          titleFromPlace={service}
          onCancel={() => setNarrowing(false)}
          onAdd={(body) => {
            setNarrowing(false);
            onDownload?.(resource, format, body.parameters, body.title);
          }}
        />
      ) : null}

      {failed ? (
        /* The server's own words. It knows whether the file was too large, an
           archive, or a portal that refused - and any of those is more use
           than "download failed". */
        <p className={styles.failure} role="alert">
          {job?.error || "That download did not finish."}
          {onDismiss ? (
            <button
              type="button"
              className={styles.dismiss}
              aria-label="Dismiss"
              data-tooltip="Dismiss"
              onClick={() => onDismiss(resource)}
            >
              ×
            </button>
          ) : null}
        </p>
      ) : null}
    </article>
  );
}

/**
 * A download in flight.
 *
 * Determinate when the portal sent a Content-Length, indeterminate with the
 * stage message when it did not - plenty of portals stream without declaring
 * one, and a bar stuck at 0% reads as broken.
 */
const ProgressPanel: React.FC<{ job: DiscoveryAcquireJob; onCancel: () => void }> = ({
  job,
  onCancel,
}) => {
  const fraction = jobProgress(job);
  return (
    <div className={styles.progress}>
      <div
        className={styles.progressTrack}
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={fraction == null ? undefined : 100}
        aria-valuenow={fraction == null ? undefined : Math.round(fraction * 100)}
        aria-label={job.stageMessage}
      >
        <span
          className={[
            styles.progressFill,
            fraction == null ? styles.progressIndeterminate : "",
          ]
            .filter(Boolean)
            .join(" ")}
          style={fraction == null ? undefined : { width: `${fraction * 100}%` }}
        />
      </div>
      <span className={styles.progressLabel}>{jobProgressLabel(job)}</span>
      <button type="button" className={styles.cancel} onClick={onCancel}>
        Cancel
      </button>
    </div>
  );
};

export default DiscoveryResourceRow;
