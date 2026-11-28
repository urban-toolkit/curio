import React, { useState } from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faCheck } from "@fortawesome/free-solid-svg-icons";
import type {
  AgentDatasetCandidateRow,
  AgentDatasetCandidatesPart,
  AgentDatasetPick,
  AgentDatasetSelection,
  AgentDatasetSourceRecord,
  SourceCardStanding,
} from "../../../services/agents";
import { useDatasetDetails } from "../../datasets/catalog/datasetDetailsContext";
import { sanitizeAgentUrl, sourceCardStanding } from "../../../services/agents";
import styles from "./AgentDatasetCandidatesCard.module.css";
import { VerificationChip } from "./verificationChip";
import {
  acquireKey,
  startDiscoveryAcquire,
  useDiscoveryAcquire,
} from "../../../services/discoveryCatalog/discoveryCatalogHooks";
import type { DiscoveryAcquireJob } from "../../../services/discoveryCatalog/discoveryCatalogTypes";
import { isTerminal, jobProgress } from "../../../services/discoveryCatalog/discoveryCatalogTypes";
import { notifyDatasetCatalogRefresh } from "../../../services/datasetCatalog/datasetCatalogApi";
import type { DatasetDiscoverySourceInput } from "../../../services/datasetCatalog/datasetCatalogTypes";

/** Where a file downloaded by hand from this row came from: its Discovery Catalog
 * coordinate when it has one, and its link. Exported for tests. */
export function rowProvenance(row: AgentDatasetCandidateRow): DatasetDiscoverySourceInput | undefined {
  const source: DatasetDiscoverySourceInput = {};
  if (row.sourceId && row.resourceId) {
    source.sourceId = row.sourceId;
    source.resourceId = row.resourceId;
  }
  if (row.url) source.resourceUrl = row.url;
  return Object.keys(source).length ? source : undefined;
}

const LANE_LABEL: Record<"external" | "catalog", string> = {
  external: "External sources",
  catalog: "From your Data Catalog",
};

/** The card's lanes in the order it draws them: the server's (`laneOrder`,
 * the lane that holds the best row first), then any lane it did not name, in
 * the order a card minted before cards were ranked drew them. */
function laneOrder(part: AgentDatasetCandidatesPart): ("external" | "catalog")[] {
  const lanes: ("external" | "catalog")[] = ["external", "catalog"];
  const ranked = (part.laneOrder ?? []).filter((lane) => lanes.includes(lane));
  return [...ranked, ...lanes.filter((lane) => !ranked.includes(lane))];
}

/** dev/114: whose chat the card lives in — the Dataset Finder's (the DEC-047
 * install / hand-off prompt) or the Node Builder's (the runtime minted the
 * candidates from a dataset.discover delegation; the confirmation asks the
 * builder to build from the selection). */
export type CandidatesVariant = "finder" | "builder";

/** Compose the docs/06 confirmation prompt from the current selection —
 * catalog picks route to the reviewed install, external picks to the
 * DEC-047 Node Builder handoff. In a Node Builder chat (dev/114) the same
 * selection reads as the build request instead. Exported for tests. */
export function composeConfirmationPrompt(
  catalogRows: AgentDatasetCandidateRow[],
  externalRows: AgentDatasetCandidateRow[],
  variant: CandidatesVariant = "finder",
  /** The agent the rest go to, by its manifest's name: the one the host
   * agent hands nodes to build to. */
  handoffName?: string | null,
): string {
  const bits: string[] = [];
  if (variant === "builder") {
    if (catalogRows.length) {
      bits.push(
        `load from the Data Catalog: ${catalogRows
          .map((r) => `${r.name} (${r.datasetId ?? "?"})`)
          .join(", ")}`,
      );
    }
    const fetched = externalRows.filter((r) => !r.acquirable);
    if (fetched.length) {
      bits.push(
        `fetch from: ${fetched
          .map((r) => (r.url ? `${r.name} (${r.url})` : r.name))
          .join(", ")}`,
      );
    }
    return bits.length ? `Build the data-loading node. ${sentence(bits)}` : "";
  }
  if (catalogRows.length) {
    bits.push(
      `install from the Data Catalog: ${catalogRows
        .map((r) => `${r.name} (${r.datasetId ?? "?"})`)
        .join(", ")}`,
    );
  }
  // A row Curio can download is downloaded by its own button on the card, not
  // asked for in the chat. The rest go to the agent that builds nodes, which
  // is the right answer for a source no provider covers.
  const handoff = externalRows.filter((r) => !r.acquirable);
  if (handoff.length) {
    bits.push(
      `hand off to ${(handoffName ?? "").trim() || "an agent that builds nodes"}: ${handoff.map((r) => r.name).join(", ")}`,
    );
  }
  return bits.length ? `Confirm my selection. ${sentence(bits)}` : "";
}

/** *bits*, the parts of a selection's message, as one sentence: joined with
 * semicolons, its first letter a capital, ending with a full stop. */
function sentence(bits: string[]): string {
  const text = bits.join("; ");
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}.`;
}

/** How a pick addresses a row, matching the server's `row_key`. Exported for tests. */
export function pickKey(
  lane: "external" | "catalog",
  row: AgentDatasetCandidateRow,
): string | undefined {
  if (lane === "catalog") return row.datasetId;
  if (row.url) return row.url;
  if (row.sourceId && row.resourceId) return `${row.sourceId}/${row.resourceId}`;
  return undefined;
}

/** Where a recorded pick comes from, as its row says: its provider, else the
 * Data Catalog for a row of the catalog. */
function pickOrigin(pick: AgentDatasetCandidateRow): string | null {
  if (pick.provider) return pick.provider;
  return pick.sourceType === "catalog" ? "Data Catalog" : null;
}

/** What the card says once its node's Dataset Finder recorded the pick: what
 * was picked and where it comes from, and no more, the same in every chat and
 * tab. What comes of the pick (the record's `next`) ends the Source recorded
 * turn the server writes below the card in every chat that holds it, so the
 * card leaves it to that turn and the chat says it once. Exported for tests. */
export function recordedLine(record: AgentDatasetSourceRecord): string {
  const names = (record.picks ?? [])
    .map((pick) => {
      const name = pick.name || pick.datasetId || pick.url || "";
      const origin = pickOrigin(pick);
      return origin ? `${name} (${origin})` : name;
    })
    .join(", ");
  return `Recorded: ${names}.`;
}

/** What a closed card says: why nothing is to pick on it any more. *node* is
 * the node's name, *record* its Finder's record. Exported for tests. */
export function closedLine(
  standing: Exclude<SourceCardStanding, { kind: "live" } | { kind: "recorded" }>,
  node: string,
  record: AgentDatasetSourceRecord | null,
): string {
  if (standing.kind === "superseded") return "Closed: newer candidates replaced these.";
  switch (standing.why) {
    case "finder-gone":
      return `Closed: its Dataset Finder was taken off ${node}.`;
    case "node-gone":
      return `Closed: ${node} is no longer on the canvas.`;
    case "skipped":
      return record?.skippedBecause
        ? `Closed: the source of ${node} is grounded already (${record.skippedBecause}), so no pick is needed.`
        : `Closed: the source of ${node} is grounded already, so no pick is needed.`;
    default:
      return "Closed: its Dataset Finder no longer holds these candidates.";
  }
}

/** The line that names the other chats holding the same card, *names* the
 * agents whose chats they are. */
function mirroredLine(names: string[]): string {
  if (names.length === 1) {
    return `The same card is in the ${names[0]}'s chat. A pick in either shows in both.`;
  }
  const chats = names.map((name) => `the ${name}'s`);
  return `The same card is in ${chats.slice(0, -1).join(", ")} and ${chats[chats.length - 1]} chats. A pick in any shows in all.`;
}

/** The portal page an external row may link to: only a URL the runtime
 *  vouched for (a source it can download from, or one its probe verified),
 *  and only over http(s). Anything else stays plain text (REQ-SEC-002). */
export function verifiedPortalUrl(row: AgentDatasetCandidateRow): string | null {
  if (!row.url) return null;
  if (!row.acquirable && row.verification?.status !== "verified") return null;
  const safe = sanitizeAgentUrl(row.url);
  return safe && /^https?:\/\//i.test(safe) ? safe : null;
}

/**
 * The dev/50 two-lane suggestions surface (docs/06): one grouped card, two
 * labeled lanes, keyboard-operable multi-select rows carrying safe metadata
 * only. Toggling a selection composes the editable confirmation prompt into
 * the chat input (the suggested-prompt vehicle); Apply/Dismiss stay exclusively
 * on review cards. The one row action is Download, on a row Curio can
 * download: the same download the Discovery Catalog page runs. A row may also
 * open what it names, read-only, the way the same dataset or portal row does
 * everywhere else: a catalog row's "View details", and a verified external
 * row's "View on the portal". Every text field arrives bounded +
 * scheme-allowlisted from the server and renders as plain text here
 * (REQ-SEC-002).
 *
 * The card of a node's candidates, in its Dataset Finder's chat and in the
 * chat that asked for them, is named for the node, and its Use this source
 * records the pick on the Finder, naming the card it was made on. It follows
 * the Finder's record (`sourceCardStanding`): its rows show only while the
 * record asks for its pick; the card the pick was made on says Recorded, with
 * the pick and where it comes from; a card a newer search replaced, or one
 * whose Finder, node or record is gone, or whose node needs no pick, is
 * closed and says why.
 */
export const AgentDatasetCandidatesCard: React.FC<{
  part: AgentDatasetCandidatesPart;
  tintClassName?: string;
  /** Prefill the chat input (a prefill never overwrites a user-typed draft). */
  onComposePrompt?: (prompt: string) => void;
  /** dev/114: the host agent's chat — decides the confirmation prompt's shape. */
  variant?: CandidatesVariant;
  /** The agent the host hands a source to, by its manifest's name: the
   * finder variant's hand-off names it. */
  handoffName?: string | null;
  /** dev/126: record the confirmed selection for the node this Dataset Finder
   * is attached to. Present only there; without it the card keeps its
   * dev/114 behavior exactly (select → prompt). */
  onRecordSelection?: (picks: AgentDatasetPick[]) => Promise<AgentDatasetSelection>;
  /** dev/132: the ONE catalog import (`useDatasetImport`), so a row that must
   * be downloaded from a portal can be brought in from the card that taught
   * the download. Resolves to the imported dataset's id, or null when the
   * import failed (the hook has already shown its own toast). */
  onImportDataset?: (file: File, discoverySource?: DatasetDiscoverySourceInput) => Promise<string | null>;
  /** The node these are candidates for, by the name its header shows: the
   * card is named for it. */
  nodeLabel?: string | null;
  /** The node's id, which whatever points at the card finds it by. */
  nodeId?: string | null;
  /** The node's source as its Dataset Finder records it (the listing's
   * `sourceRecord`), which the card follows. */
  record?: AgentDatasetSourceRecord | null;
  /** Whether the node still waits for the user's pick: its Finder's
   * `waitsForYou` names it. */
  waitsForPick?: boolean;
  /** The id of the search that minted these candidates (`discoveryId`). */
  discoveryId?: string | null;
  /** Whether the node's Dataset Finder is still on the dataflow, and the node
   * on the canvas. */
  finderPresent?: boolean;
  nodePresent?: boolean;
  /** Brings the card the record offers now into view, for a card a newer
   * search replaced. */
  onShowNewest?: (() => void) | null;
  /** The chat of the node's Dataset Finder, for a card in another chat. */
  finderChat?: { name: string; onOpen: () => void } | null;
  /** The agents whose chats asked for these candidates and hold the same
   * card. */
  mirroredIn?: string[] | null;
}> = ({
  part,
  tintClassName,
  onComposePrompt,
  variant = "finder",
  handoffName,
  onRecordSelection,
  onImportDataset,
  nodeLabel = null,
  nodeId = null,
  record = null,
  waitsForPick = false,
  discoveryId = null,
  finderPresent = true,
  nodePresent = true,
  onShowNewest = null,
  finderChat = null,
  mirroredIn = null,
}) => {
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const { openDatasetDetails } = useDatasetDetails();
  const [recording, setRecording] = useState(false);
  const [recorded, setRecorded] = useState<AgentDatasetSelection | null>(null);
  const [recordError, setRecordError] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [downloaded, setDownloaded] = useState<string | null>(null);
  const { jobs } = useDiscoveryAcquire();

  const rowKey = (lane: string, index: number) => `${lane}:${index}`;

  /** The server addresses rows by identifier: a catalog row's datasetId, an
   * external row's url, or its Discovery Catalog coordinate when it has no url. A row
   * with none of these cannot be confirmed. */
  const picksFor = (keys: Set<string>): AgentDatasetPick[] => {
    const out: AgentDatasetPick[] = [];
    (["catalog", "external"] as const).forEach((lane) => {
      (part.lanes[lane] ?? []).forEach((row, i) => {
        if (!keys.has(rowKey(lane, i))) return;
        const key = pickKey(lane, row);
        if (key) out.push({ lane, key });
      });
    });
    return out;
  };

  const confirm = async () => {
    if (!onRecordSelection || recording) return;
    const picks = picksFor(selected);
    if (!picks.length) return;
    setRecording(true);
    setRecordError(null);
    try {
      setRecorded(await onRecordSelection(picks));
    } catch (e) {
      setRecordError(e instanceof Error ? e.message : "the selection could not be recorded");
    } finally {
      setRecording(false);
    }
  };

  /** dev/132: the download's other half — the file the user just fetched from
   * the portal is imported through the SAME catalog pathway as everywhere
   * else, and its id is then confirmed as this node's source, so solving
   * continues from it without the user explaining anything further. */
  const importAndConfirm = async (file: File, row: AgentDatasetCandidateRow) => {
    if (!onImportDataset || importing) return;
    setImporting(true);
    setRecordError(null);
    try {
      const datasetId = await onImportDataset(file, rowProvenance(row));
      if (!datasetId) return; // the import hook reported its own failure
      if (onRecordSelection) {
        setRecorded(await onRecordSelection([{ lane: "catalog", key: datasetId }]));
      }
    } catch (e) {
      setRecordError(
        e instanceof Error ? e.message : "the imported dataset could not be recorded",
      );
    } finally {
      setImporting(false);
    }
  };

  /** The Discovery Catalog page's own download: the same endpoint and the same job,
   * followed after this card unmounts. The dataset it lands is this node's
   * source, confirmed by id like an import. */
  const download = async (row: AgentDatasetCandidateRow) => {
    if (!row.sourceId || !row.resourceId) return;
    setRecordError(null);
    try {
      await startDiscoveryAcquire(row.sourceId, row.resourceId, {}, (job) => {
        void landed(row, job);
      });
    } catch (e) {
      setRecordError(e instanceof Error ? e.message : "the download could not start");
    }
  };

  const landed = async (row: AgentDatasetCandidateRow, job: DiscoveryAcquireJob) => {
    if (job.status !== "completed" || !job.datasetId) {
      setRecordError(job.error || `The download of ${row.name} was ${job.status}.`);
      return;
    }
    notifyDatasetCatalogRefresh();
    if (!onRecordSelection) {
      setDownloaded(`${row.name} is in your Data Catalog.`);
      return;
    }
    try {
      setRecorded(await onRecordSelection([{ lane: "catalog", key: job.datasetId }]));
    } catch (e) {
      setRecordError(
        e instanceof Error ? e.message : "the downloaded dataset could not be recorded",
      );
    }
  };

  const downloadControl = (row: AgentDatasetCandidateRow) => {
    const job = row.sourceId && row.resourceId
      ? jobs[acquireKey(row.sourceId, row.resourceId)]
      : undefined;
    const running = !!job && !isTerminal(job.status);
    const progress = job && running ? jobProgress(job) : null;
    const label = running
      ? `Downloading…${progress !== null ? ` ${Math.round(progress * 100)}%` : ""}`
      : job?.status === "completed"
        ? "Downloaded"
        : job
          ? "Retry download"
          : "Download";
    return (
      <button
        type="button"
        className={styles.importButton}
        disabled={running || job?.status === "completed"}
        onClick={(e) => {
          e.preventDefault();
          void download(row);
        }}
      >
        {label}
      </button>
    );
  };

  const recordedNote = (selection: AgentDatasetSelection): string => {
    // The node the pick is for, named as the Source recorded turns name it.
    const recordedFor = nodeLabel ? `Source recorded for ${nodeLabel}` : "Source recorded";
    // dev/132: when the runtime handed the fetch to the node's own builder,
    // say THAT: the user has nothing left to compose or press.
    const delegated = selection.delegated;
    if (delegated?.status === "delegating") {
      return `${recordedFor}: its ${delegated.name || "builder"} is writing the loader from it now.`;
    }
    if (delegated?.status === "session-running") {
      return `${recordedFor}: the running Solve session builds its loader on its next pass.`;
    }
    if (delegated?.reason) {
      const reason = delegated.reason.trim().replace(/\.$/, "");
      return `${recordedFor}. ${reason.charAt(0).toUpperCase()}${reason.slice(1)}.`;
    }
    if (selection.status === "resolved") {
      return `${recordedFor}: Solve it to build its loader from this source.`;
    }
    if (selection.status === "awaiting-install") {
      return `${recordedFor}: install the dataset from the Data Catalog, then Solve it.`;
    }
    return "Nothing selectable was confirmed: its link answered with an error, or not at all. Pick another row.";
  };

  const toggle = (lane: "external" | "catalog", index: number) => {
    const key = rowKey(lane, index);
    const next = new Set(selected);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    setSelected(next);
    const pick = (l: "external" | "catalog") =>
      (part.lanes[l] ?? []).filter((_, i) => next.has(rowKey(l, i)));
    onComposePrompt?.(composeConfirmationPrompt(pick("catalog"), pick("external"), variant, handoffName));
  };

  const renderRow = (lane: "external" | "catalog", row: AgentDatasetCandidateRow, i: number) => {
    const key = rowKey(lane, i);
    const meta = [row.provider, row.format, row.coverage].filter(Boolean).join(" · ");
    const portalUrl = lane === "external" ? verifiedPortalUrl(row) : null;
    const datasetId = lane === "catalog" ? row.datasetId : undefined;
    return (
      <li key={key} className={styles.row}>
        <label className={styles.rowLabel}>
          <input
            type="checkbox"
            checked={selected.has(key)}
            onChange={() => toggle(lane, i)}
            aria-label={`Select ${row.name}`}
          />
          <span className={styles.rowBody}>
            <span className={styles.rowHead}>
              <span className={styles.name}>{row.name}</span>
              <span className={styles.badge}>{row.sourceType}</span>
              {lane === "catalog" ? (
                <span className={row.installed ? styles.installedChip : styles.notInstalledChip}>
                  {row.installed ? "Installed" : "Not installed"}
                </span>
              ) : null}
              {lane === "external" && row.acquirable ? (
                // Set by the runtime against the real source roster, never by
                // the model. It is the difference between a row Curio can
                // download and one it can only hand to Node Builder.
                <span className={styles.installedChip} data-tooltip="Curio can download this for you">
                  Downloadable
                </span>
              ) : null}
              {lane === "external" && row.acquirable ? downloadControl(row) : null}
              {lane === "external" && row.verification ? (
                // dev/67-4 (DEC-053): the runtime's verdict, never the
                // model's claim — verified ✓ or a loud warning (the ONE
                // label table, shared with the review card — dev/114).
                <VerificationChip verification={row.verification} />
              ) : null}
            </span>
            {meta ? <span className={styles.meta}>{meta}</span> : null}
            {row.url && !portalUrl ? <span className={styles.url}>{row.url}</span> : null}
            {row.fit ? (
              <span className={styles.fit}>
                Fit {row.fit.score}/100{row.fit.rationale ? ": " : ""}{row.fit.rationale}
              </span>
            ) : null}
            {row.requirement ? (
              <span className={styles.requirement}>{row.requirement}</span>
            ) : null}
            {row.access === "manual-download" && !row.acquirable ? (
              // dev/132: this source is a portal download, and the card is
              // where the user learns how — the steps are the portal's own
              // (or what the probe observed), never invented here.
              <span className={styles.download}>
                <span className={styles.downloadHead}>
                  Download it from the portal
                  {row.accessWhy ? `: ${row.accessWhy}` : ""}
                </span>
                {row.downloadSteps?.length ? (
                  <ol className={styles.steps}>
                    {row.downloadSteps.map((step, si) => (
                      <li key={si}>{step}</li>
                    ))}
                  </ol>
                ) : null}
                {onImportDataset ? (
                  <label className={styles.importControl}>
                    <input
                      type="file"
                      className={styles.importInput}
                      disabled={importing}
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        e.target.value = "";
                        if (file) void importAndConfirm(file, row);
                      }}
                    />
                    <span
                      className={styles.importButton}
                      aria-disabled={importing || undefined}
                    >
                      {importing ? "Importing…" : "Import dataset"}
                    </span>
                  </label>
                ) : null}
              </span>
            ) : null}
          </span>
        </label>
        {datasetId || portalUrl ? (
          // Outside the label, so opening what the row names never toggles
          // the selection.
          <div className={styles.rowActions}>
            {datasetId ? (
              <button
                type="button"
                className={styles.rowLink}
                onClick={() => openDatasetDetails(datasetId)}
              >
                View details
              </button>
            ) : null}
            {portalUrl ? (
              <a
                className={styles.rowLink}
                href={portalUrl}
                target="_blank"
                rel="noopener noreferrer"
              >
                View on the portal ↗
              </a>
            ) : null}
          </div>
        ) : null}
      </li>
    );
  };

  // The lanes best first, as the server ranked them; a card minted before
  // cards were ranked draws the external lane first.
  const lanes = laneOrder(part).filter((lane) => (part.lanes[lane] ?? []).length > 0);
  // The card's own name: the node its candidates are for, when it knows it.
  const title = nodeLabel ? `Sources for ${nodeLabel}` : "Dataset candidates";
  // Where the card stands by its node's Finder's record: a card with no pick
  // of its own (a selection composes a message) is always open.
  const standing: SourceCardStanding = onRecordSelection
    ? sourceCardStanding({ discoveryId, record, waitsForPick, finderPresent, nodePresent })
    : { kind: "live" };
  const live = standing.kind === "live";
  // What the server said comes next of a pick made on this card that still
  // asks something of the user (a portal file to import, another row to
  // pick), in every tab, when this tab has no answer of its own to show.
  const serverNote =
    live && record?.next && (record.picks ?? []).length > 0 && (!discoveryId || record.pickedFrom === discoveryId)
      ? record.next
      : null;

  return (
    <div
      className={styles.card}
      role="group"
      aria-label={title}
      data-curio-source-pick={nodeId ?? undefined}
      data-curio-discovery={discoveryId ?? undefined}
    >
      <div className={`${styles.header} ${tintClassName ?? ""}`}>
        <span className={styles.accentDot} aria-hidden="true" />
        <span>{title}</span>
        {/* Without a pick of its own, a selection composes a message. */}
        {onRecordSelection ? null : <span className={styles.kind}>select &amp; confirm in chat</span>}
      </div>
      {standing.kind === "recorded" && record ? (
        <div className={styles.done} role="status">
          <span className={styles.doneIcon} aria-hidden="true">
            <FontAwesomeIcon icon={faCheck} />
          </span>
          <span>{recordedLine(record)}</span>
        </div>
      ) : null}
      {standing.kind === "superseded" || standing.kind === "closed" ? (
        <div className={styles.closed}>
          <span role="status">{closedLine(standing, nodeLabel ?? "this node", record)}</span>
          {standing.kind === "superseded" && onShowNewest ? (
            <button type="button" className={styles.rowLink} onClick={onShowNewest}>
              Show the newest
            </button>
          ) : null}
        </div>
      ) : null}
      {live
        ? lanes.map((lane) => (
            <div key={lane} role="group" aria-label={LANE_LABEL[lane]} className={styles.lane}>
              <div className={styles.laneLabel}>{LANE_LABEL[lane]}</div>
              <ul className={styles.rows}>
                {part.lanes[lane].map((row, i) => renderRow(lane, row, i))}
              </ul>
            </div>
          ))
        : null}
      {onRecordSelection && live ? (
        <div className={styles.confirmRow}>
          <button
            type="button"
            className={styles.confirm}
            disabled={recording || picksFor(selected).length === 0}
            data-tooltip="Records this source for the node: its loader is built from exactly this source, and from nothing else."
            onClick={() => void confirm()}
          >
            {recording ? "Recording…" : "Use this source"}
          </button>
          {finderChat ? (
            <button type="button" className={`${styles.rowLink} ${styles.finderLink}`} onClick={finderChat.onOpen}>
              Its {finderChat.name}&apos;s chat
            </button>
          ) : null}
          {recorded || serverNote ? (
            <span className={styles.recorded} role="status">
              {recorded ? recordedNote(recorded) : serverNote}
            </span>
          ) : null}
          {recordError ? (
            <span className={styles.recordError} role="alert">{recordError}</span>
          ) : null}
        </div>
      ) : null}
      {mirroredIn && mirroredIn.length > 0 && live ? (
        <div className={styles.mirrored}>{mirroredLine(mirroredIn)}</div>
      ) : null}
      {!onRecordSelection && (downloaded || recordError) ? (
        // A chat with no node to confirm for: the download still lands in the
        // Data Catalog, and the card says so, or says why it did not.
        <div className={styles.confirmRow}>
          {downloaded ? (
            <span className={styles.recorded} role="status">{downloaded}</span>
          ) : null}
          {recordError ? (
            <span className={styles.recordError} role="alert">{recordError}</span>
          ) : null}
        </div>
      ) : null}
    </div>
  );
};
