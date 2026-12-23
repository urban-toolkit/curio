import React, { useCallback, useEffect, useRef, useState } from "react";

import {
  collectionKindLabel,
  isPhotoOfTiles,
  type DatasetCatalogItem,
  type DatasetCollection,
} from "../../../services/datasetCatalog";
import {
  discoveryCatalogApi,
  isTerminal,
  jobProgressLabel,
  type DiscoveryAcquireJob,
  type DiscoveryCollectionStatus,
} from "../../../services/discoveryCatalog";
import { collectionMediaPath } from "../../../utils/collectionMedia";
import { useAuthedObjectUrl } from "../../../utils/useAuthedObjectUrl";
import { CopyButton } from "../../CopyButton";
import { DetailLink } from "./DetailLink";
import { absoluteDate, formatBytes } from "./datasetDetailHelpers";
import styles from "./DatasetDetailPanel.module.css";
import stripStyles from "./DatasetCollectionPanel.module.css";

/**
 * What a `collection` dataset's details add: a strip of its files above the
 * index preview, and a Collection section saying where the files are and what
 * they are.
 *
 * The index is the dataset; the files stay where the source keeps them.
 * A bucket's files are read once cached, so the section offers Cache files,
 * unless this deployment mounts the bucket: its files are read in place
 * then, and the section says from where, or why the bucket cannot be read.
 *
 * A photo of map tiles has an Endpoint section in its place: which tiles its
 * service gives, and how many of them nodes brought here. The address a map
 * asks that service at has a section of its own after it.
 */

const COUNT_NOUN: Record<string, [string, string]> = {
  image: ["image", "images"],
  video: ["video", "videos"],
  frame: ["frame", "frames"],
  audio: ["recording", "recordings"],
  raster: ["raster", "rasters"],
  file: ["file", "files"],
};

function countsLabel(counts: Record<string, number>): string {
  return Object.entries(counts)
    .map(([kind, n]) => {
      const [one, many] = COUNT_NOUN[kind] ?? [kind, kind];
      return `${n.toLocaleString()} ${n === 1 ? one : many}`;
    })
    .join(", ");
}

function durationLabel(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  if (seconds < 3600) return `${(seconds / 60).toFixed(1)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

/** What each path field covers: its values, or its range when it has many. */
function fieldsLabel(block: DatasetCollection): string {
  if (!block.fieldValues?.length) return block.fields.join(", ");
  return block.fieldValues
    .map((field) => {
      if (field.values) {
        const shown = field.values.slice(0, 4).join(", ");
        return `${field.name} ${shown}${field.values.length > 4 ? " and more" : ""}`;
      }
      return `${field.name} ${field.min} to ${field.max}`;
    })
    .join(" · ");
}

function boundsLabel([west, south, east, north]: [number, number, number, number]): string {
  const at = (lat: number, lon: number) => `${lat.toFixed(4)}, ${lon.toFixed(4)}`;
  return `${at(south, west)} to ${at(north, east)}`;
}

/** A day with its year, such as "Mar 5, 2026". */
function dayLabel(iso: string): string {
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

function narrowedLabel(block: DatasetCollection): string | null {
  const parts = Object.entries(block.narrowedBy ?? {}).map(([name, kept]) =>
    Array.isArray(kept) ? `${name} ${kept.join(", ")}` : `${name} ${kept.min} to ${kept.max}`,
  );
  const picked = block.chosenFiles;
  if (picked != null) parts.push(`${picked.toLocaleString()} picked file${picked === 1 ? "" : "s"}`);
  return parts.length ? parts.join("; ") : null;
}

const POLL_MS = 1000;

/** The collection's status, and a Cache files job that refreshes it. With
 *  *dataflowId*, the status is read through that dataflow; Cache files never
 *  is, since it writes into the store that holds the collection. */
export function useCollectionStatus(datasetId: string | undefined, dataflowId: string | null = null) {
  const [status, setStatus] = useState<DiscoveryCollectionStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<DiscoveryAcquireJob | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // The collection this panel shows now. An answer for another one, or for a
  // closed panel, is dropped, and never schedules another poll.
  const current = useRef<string | undefined>(datasetId);

  const load = useCallback(() => {
    if (!datasetId) return;
    discoveryCatalogApi
      .getCollection(datasetId, dataflowId)
      .then((s) => {
        if (current.current !== datasetId) return;
        setStatus(s);
        setError(null);
      })
      .catch((err: Error) => {
        if (current.current === datasetId) setError(err.message || "Could not read this collection.");
      });
  }, [datasetId, dataflowId]);

  useEffect(() => {
    current.current = datasetId;
    setStatus(null);
    setJob(null);
    load();
    return () => {
      current.current = undefined;
      clearTimeout(timer.current);
    };
  }, [datasetId, load]);

  const follow = useCallback(
    (jobId: string) => {
      timer.current = setTimeout(() => {
        discoveryCatalogApi
          .getJob(jobId)
          .then((next) => {
            if (current.current !== datasetId) return;
            setJob(next);
            if (isTerminal(next.status)) load();
            else follow(jobId);
          })
          .catch((err: Error) => {
            if (current.current === datasetId) setError(err.message || "Lost track of that job.");
          });
      }, POLL_MS);
    },
    [datasetId, load],
  );

  // A cache that runs while this panel opens (after a reload, or from another
  // tab) is followed, so the panel shows it and offers no second one.
  useEffect(() => {
    const running = status?.cacheJob;
    if (!running || isTerminal(running.status)) return;
    if (job && (job.jobId === running.jobId || !isTerminal(job.status))) return;
    setJob(running);
    follow(running.jobId);
  }, [status, job, follow]);

  const cacheFiles = useCallback(() => {
    if (!datasetId) return;
    discoveryCatalogApi
      .cacheCollection(datasetId)
      .then((started) => {
        if (current.current !== datasetId) return;
        setJob(started);
        follow(started.jobId);
      })
      .catch((err: Error) => {
        if (current.current === datasetId) setError(err.message || "Could not cache these files.");
      });
  }, [datasetId, follow]);

  return { status, error, job, cacheFiles };
}

const StripThumb: React.FC<{ datasetId: string; fileId: string; name: string; dataflowId: string | null }> = ({
  datasetId,
  fileId,
  name,
  dataflowId,
}) => {
  const { url, failed } = useAuthedObjectUrl(
    collectionMediaPath(
      `/api/datasets/${encodeURIComponent(datasetId)}/media/${encodeURIComponent(fileId)}?variant=thumb`,
      dataflowId,
    ),
  );
  return url ? (
    <img className={stripStyles.thumb} src={url} alt={name} data-tooltip={name} />
  ) : (
    // An empty thumbnail stands in for the image, named as its tooltip says.
    <span
      className={`${stripStyles.thumb} ${failed ? stripStyles.thumbFailed : ""}`}
      role="img"
      aria-label={failed ? `${name} has no preview` : name}
      data-tooltip={failed ? `${name} has no preview` : name}
    />
  );
};

/** The first files of the collection *block* describes, above its index
 *  preview, or one tile of a photo of map tiles, read through *dataflowId* as
 *  its status was. */
export const CollectionStrip: React.FC<{
  block: DatasetCollection;
  status: DiscoveryCollectionStatus | null;
  dataflowId?: string | null;
}> = ({ block, status, dataflowId = null }) => {
  if (!status || status.samples.length === 0) return null;
  return (
    <div
      className={stripStyles.strip}
      role="group"
      aria-label={isPhotoOfTiles(block) ? "Map tiles" : "Files in this collection"}
    >
      {status.samples.map((sample) => (
        <StripThumb
          key={sample.fileId}
          datasetId={status.datasetId}
          fileId={sample.fileId}
          name={sample.name}
          dataflowId={dataflowId}
        />
      ))}
    </div>
  );
};

/** The Collection section of the info column, or, of a photo of map tiles, the
 *  Endpoint section and its address for maps. */
export const CollectionInfoSection: React.FC<{
  dataset: DatasetCatalogItem;
  status: DiscoveryCollectionStatus | null;
  error: string | null;
  job: DiscoveryAcquireJob | null;
  onCacheFiles: () => void;
  onFollowLink?: (to: string) => void;
}> = ({ dataset, status, error, job, onCacheFiles, onFollowLink }) => {
  const block = dataset.collection;
  if (!block) return null;
  const from = (
    <>
      <DetailLink to={`/catalog/discovery/${encodeURIComponent(block.sourceId)}`} onFollow={onFollowLink}>
        {block.sourceName}
      </DetailLink>{" "}
      · {block.resourceName || block.resource}
    </>
  );
  const statusError = error ? (
    <p className={styles.error} role="alert">
      {error}
    </p>
  ) : null;

  if (isPhotoOfTiles(block)) {
    const { size, zoom, minZoom, maxZoom } = block.tiles;
    const here = status?.tilesHere;
    const bytes = here?.count ? ` (${formatBytes(here.bytes)})` : "";
    const rows: [string, React.ReactNode][] = [
      ["Answers with", collectionKindLabel(block)],
      ["From", from],
      ["Tiles downloaded", here ? `${here.count.toLocaleString("en-US")}${bytes}` : null],
      ["Zooms", `${minZoom} to ${maxZoom}, nodes read ${zoom}`],
      ["Tile size", `${size} pixels`],
      ["CRS", block.crs?.join(", ")],
      ["Coverage", block.bounds ? boundsLabel(block.bounds) : null],
      ["Added", dayLabel(dataset.createdAt ?? dataset.updatedAt)],
    ];
    return (
      <>
        <div className={styles.infoSection}>
          <p className={styles.infoSectionLabel}>Endpoint</p>
          <dl className={styles.infoRows}>
            {rows.map(([name, value]) =>
              value ? (
                <div key={name}>
                  <dt>{name}</dt>
                  <dd>{value}</dd>
                </div>
              ) : null,
            )}
          </dl>
          <p className={stripStyles.inPlaceNote}>
            {here
              ? "A node downloads the tiles it reads, and they stay here for its next runs."
              : "A node downloads the tiles it reads."}
          </p>
          {statusError}
        </div>
        {status?.mapAddress ? (
          <div className={styles.infoSection}>
            <div className={stripStyles.addressHead}>
              <p className={styles.infoSectionLabel}>Address for maps</p>
              <CopyButton value={status.mapAddress} label="Copy address for maps" variant="labelled" text="Copy" />
            </div>
            <code className={styles.addressCode}>{status.mapAddress}</code>
            <p className={stripStyles.inPlaceNote}>Maps stream it straight from its service.</p>
          </div>
        ) : null}
      </>
    );
  }

  const running = job != null && !isTerminal(job.status);
  // A bucket read in place has nothing to cache, also while its mount is down.
  const inPlace = status != null && (status.readInPlace === true || status.mountProblem != null);
  const caches = status != null && !status.local && !inPlace;
  const narrowed = narrowedLabel(block);
  const split = Object.entries(block.split ?? {})
    .map(([name, value]) => `${name} ${value}`)
    .join(", ");

  return (
    <div className={styles.infoSection}>
      <p className={styles.infoSectionLabel}>Collection</p>
      <dl className={styles.infoRows}>
        <div>
          <dt>Kind</dt>
          <dd>{collectionKindLabel(block)}</dd>
        </div>
        <div>
          <dt>Indexed from</dt>
          <dd>{from}</dd>
        </div>
        {split ? (
          <div>
            <dt>Split</dt>
            <dd>{split}</dd>
          </div>
        ) : null}
        {narrowed ? (
          <div>
            <dt>Narrowed to</dt>
            <dd>{narrowed}</dd>
          </div>
        ) : null}
        <div>
          <dt>Files</dt>
          <dd>{countsLabel(block.counts) || block.fileCount.toLocaleString()}</dd>
        </div>
        <div>
          <dt>Total size</dt>
          <dd>{formatBytes(block.totalBytes) ?? "Unknown"}</dd>
        </div>
        {block.fields.length > 0 ? (
          <div>
            <dt>Path fields</dt>
            <dd>{fieldsLabel(block)}</dd>
          </div>
        ) : null}
        {block.sequences != null ? (
          <div>
            <dt>Sequences</dt>
            <dd>{block.sequences.toLocaleString()}</dd>
          </div>
        ) : null}
        {block.fps != null ? (
          <div>
            <dt>Frame rate</dt>
            <dd>{block.fps} fps</dd>
          </div>
        ) : null}
        {block.totalSeconds != null ? (
          <div>
            <dt>Total duration</dt>
            <dd>{durationLabel(block.totalSeconds)}</dd>
          </div>
        ) : null}
        {dataset.schema?.crs ? (
          <div>
            <dt>Footprints</dt>
            <dd>{dataset.schema.crs}</dd>
          </div>
        ) : null}
        {block.crs?.length ? (
          <div>
            <dt>Raster CRS</dt>
            <dd>{block.crs.join(", ")}</dd>
          </div>
        ) : null}
        {block.bounds ? (
          <div>
            <dt>Coverage</dt>
            <dd>{boundsLabel(block.bounds)}</dd>
          </div>
        ) : null}
        <div>
          <dt>Positions</dt>
          <dd>{block.hasGps ? "Yes" : "No"}</dd>
        </div>
        {block.probeErrors > 0 ? (
          <div>
            <dt>Unreadable files</dt>
            <dd>{block.probeErrors.toLocaleString()}</dd>
          </div>
        ) : null}
        <div>
          <dt>Indexed</dt>
          <dd>{absoluteDate(block.indexedAt)}</dd>
        </div>
        {status && caches ? (
          <div>
            <dt>On this machine</dt>
            <dd>
              {status.cachedFiles.toLocaleString()} of {status.fileCount.toLocaleString()} files
            </dd>
          </div>
        ) : null}
      </dl>
      {status?.readInPlace ? (
        <p className={stripStyles.inPlaceNote}>Read in place from {status.bucketHost ?? "its bucket"}</p>
      ) : null}
      {status?.mountProblem ? (
        <p className={styles.error} role="alert">
          {status.bucketHost ?? "Its bucket"} cannot be read now: {status.mountProblem}
        </p>
      ) : null}
      {status && caches && status.cachedFiles < status.fileCount ? (
        <div className={stripStyles.cacheRow}>
          <button
            type="button"
            className={stripStyles.cacheButton}
            disabled={running}
            onClick={onCacheFiles}
          >
            {running ? "Caching…" : "Cache files"}
          </button>
          <span className={stripStyles.cacheNote}>
            {running && job
              ? jobProgressLabel(job)
              : "Nodes read a bucket's files once they are on this machine."}
          </span>
        </div>
      ) : null}
      {job && (job.status === "failed" || job.status === "refused") ? (
        <p className={styles.error} role="alert">
          {job.error || "Those files could not be cached."}
        </p>
      ) : null}
      {statusError}
    </div>
  );
};
