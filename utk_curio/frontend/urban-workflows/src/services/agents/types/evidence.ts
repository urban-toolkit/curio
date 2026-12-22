/**
 * Grounding and validation evidence: dataset candidate rows, source refs, remedies, the user's dataset selection, and one validation attempt.
 *
 * Split out of `api/agentsApi.ts` (memo dev/142, F1); every shape keeps its name.
 */

/** One dev/50 candidate row (docs/06 row contract) — informational metadata,
 * bounded and scheme-allowlisted server-side, sanitized again at render. */
export interface AgentDatasetCandidateRow {
  name: string;
  sourceType: "api" | "endpoint" | "portal" | "catalog" | "document" | "database" | "discovery";
  url?: string;
  provider?: string;
  format?: string;
  coverage?: string;
  requirement?: string;
  fit?: { score: number; rationale: string };
  /** Catalog lane only: the id dataset.install proposals reference. */
  datasetId?: string;
  installed?: boolean;
  /** dev/132: what can be DONE with this row, read from the probe's own
   * observation (never the model's prose) — code can fetch it, a person must
   * download it from the portal, or the runtime could not tell. */
  access?: "fetchable" | "manual-download" | "unknown" | string;
  /** The one-line reason for `access` — the content type, status or page title
   * the probe actually saw. */
  accessWhy?: string;
  /** Manual rows only: the portal's own download steps, as observed. */
  downloadSteps?: string[];
  /** dev/132: a catalog row the user imported themselves after the card was
   * minted — its file is here, so nothing needs installing first. */
  imported?: boolean;
  /** External lane only: the portal coordinate a discovery.acquire proposal
   *  references. Both or neither - half a coordinate is dropped server-side. */
  sourceId?: string;
  resourceId?: string;
  /** Whether Curio can actually download this row. **Set by the runtime**
   *  against the real source roster and the probe, never by the model: it may
   *  name a source, it may not claim the run can act on one. A row Curio
   *  downloads offers only that, never the portal steps. */
  acquirable?: boolean;
  /** An endpoint's row alone, both set by the runtime: what its request
   *  answers with, such as `tiles`, and where it lies, `[west, south, east,
   *  north]` in degrees. An endpoint is added, and adding it downloads
   *  nothing. */
  returns?: string;
  bounds?: [number, number, number, number];
  /** A confirmed pick Curio downloaded, or is downloading: where it came from. */
  discoverySource?: { sourceId?: string; resourceId?: string };
  /** A confirmed pick whose download is still running. */
  acquiring?: { jobId: string };
  /** Why a confirmed row's download failed, or an endpoint's add. */
  acquireError?: string;
  /** dev/67-4 (DEC-053): the deterministic verification verdict — external
   * rows only; runtime-probed through the egress policy, never model-claimed. */
  verification?: {
    /** `http-error`: the link answered with an error status, `httpStatus`;
     * `unreachable`: no answer came. */
    status: "verified" | "http-error" | "unreachable" | "refused" | "unverified" | string;
    detail?: string;
    httpStatus?: number;
    /** The link answered a web page: it answered, but it is no data. */
    webPage?: boolean;
    contentType?: string;
    provider?: string;
    datasetId?: string;
    datasetName?: string;
    columns?: string[];
    checkedAt?: string;
  };
}

/** dev/114: one grounded source reference on a proposal. */
export interface AgentSourceRef {
  kind: "catalog" | "external" | "user-path" | "user-values" | "synthetic" | "secret" | string;
  /** The literal the code uses: a path, a curio_data_path("<id>") call, or a
   * URL; for "user-values", the values the code added that the user typed;
   * for "synthetic" beside another source, the calls that made values up. */
  value?: string;
  datasetId?: string;
  title?: string;
  format?: string;
  /** external only: the DEC-053 probe verdict the runtime recorded. */
  verification?: AgentDatasetCandidateRow["verification"];
  /** external only: "credential-gated" when the endpoint answered 401/403. */
  requirement?: string;
  /** external only (dev/116): a saved connection key is bound to this host. */
  hint?: string;
  /** secret only (dev/116): the connection key the code reaches by name. */
  name?: string;
  host?: string;
  delivery?: string;
}

/** dev/116: what a `source-missing` failure asks the user for.
 *  dev/126 adds `dataset-selection`: the node's source is with the user —
 *  its Dataset Finder holds candidates awaiting a selection.
 *  `dashboard-tile`: a pinned tile whose spec loads its own data waits for the
 *  user, who loads the data in a node upstream or unpins it. It has no action:
 *  the node's failure says what to do. */
export interface AgentRemedy {
  kind: "connection-key" | "use-connection-key" | "dataset-selection" | "llm-config" | "dashboard-tile" | string;
  /** llm-config: the agent no LLM configuration answers. */
  agentId?: string | null;
  host?: string;
  /** connection-key: a name the settings form can suggest. */
  suggestedName?: string;
  /** use-connection-key: the saved key the builder did not use. */
  name?: string;
  /** dataset-selection (dev/126): the chat to open, and the node it resolves. */
  attachmentId?: string;
  nodeId?: string;
  /** dataset-selection: what the node's source waits for, a pick on the
   *  Finder's card, or, when the Finder found no usable source, the person's
   *  ask in its chat for another search (`search`). */
  sourceWait?: string;
}

/** dev/126: one confirmed candidate — identifiers ONLY. The server resolves
 *  the key against the rows it proposed itself, so a client can never
 *  introduce a source the runtime did not verify. */
export interface AgentDatasetPick {
  lane: "catalog" | "external";
  key: string;
}

/** A node's source as its Dataset Finder records it: candidates awaiting a
 * pick, the pick, or why discovery was skipped, the card it offers now and
 * the card the pick was made on, the chats that asked for the candidates, and
 * what comes next after the pick. */
export interface AgentDatasetSourceRecord {
  status: "candidates-pending" | "resolved" | "awaiting-install" | "not-needed" | string;
  /** How many candidates the Finder's card holds. */
  candidates?: number;
  proposedAt?: string;
  picks?: AgentDatasetCandidateRow[];
  recordedAt?: string;
  /** The literal that already grounds the node, when discovery was skipped. */
  skippedBecause?: string;
  /** The first chat that asked for the candidates (`askers[0]`). */
  askedBy?: string;
  /** Every chat besides the Finder's that holds the card on offer now, in the
   * order they asked. */
  askers?: string[];
  /** The id of the candidates card the record offers now: the newest card
   * the node's Finder minted, in its own chat and in each asker's. */
  discoveryId?: string;
  /** The id of the card the recorded pick was made on. */
  pickedFrom?: string;
  /** What the server said comes next of the pick, one sentence, which ends
   * the Source recorded turn the agents read in every chat that holds the
   * card. The card says it in every tab: a Recorded card after its pick, and
   * a card the pick left open (a portal file to import, another row to pick)
   * under its Use this source. */
  next?: string;
}

/** dev/126: the recorded selection for a node. */
export interface AgentDatasetSelection {
  attachmentId: string;
  nodeId?: string;
  status: "resolved" | "awaiting-install" | "candidates-pending" | string;
  picks: AgentDatasetCandidateRow[];
  /** When the Finder's record holds this pick (its `recordedAt`): once the
   * record says something newer, such as a download that failed after the
   * pick's wait, the card says what the record says. */
  recordedAt?: string;
  /** dev/132: what the runtime did with the confirmation — a fetchable source
   * is handed to the node's own builder automatically (no prompt to compose);
   * a portal row waits for the download and the Import button. */
  delegated?: {
    /** `plan-waiting`: a plan's Build & validate or its row's Solve waits for
     * this node; `attachmentId` is the plan's agent, which goes on with it. */
    status:
      | "delegating"
      | "session-running"
      | "plan-waiting"
      | "manual-download"
      | "no-builder"
      | "skipped"
      | "acquiring"
      | "acquire-failed"
      | string;
    reason?: string;
    attachmentId?: string;
    nodeId?: string;
    /** `delegating`: the builder that writes the loader, as its manifest names it. */
    name?: string;
    executionId?: string;
    sources?: string[];
    jobIds?: string[];
    /** `plan-waiting`: the node's ref in the plan. */
    ref?: string | null;
    /** `plan-waiting`: the Build & validate running on the plan now, which
     * builds the node itself; null when none runs. */
    running?: "step" | "auto" | null;
    /** `plan-waiting`: how the plan's agent goes on, from the tab that picked,
     * as the user was going: its Build & validate (`build`) after a Build &
     * validate, one Step (`step`) after a Step, or the plan row's Solve
     * (`node`) that left the node waiting; null while a build runs. */
    continueWith?: "build" | "step" | "node" | null;
  };
  /** The first chat that asked for the candidates. */
  askedBy?: string;
  /** Every chat that asked for the candidates and holds the same card, each
   * of which says the source is recorded too. */
  askers?: string[];
  /** The Discovery Catalog downloads and adds the confirmation started, one per
   * acquirable row; an endpoint's says so as its row does (`returns`). */
  acquisitions?: {
    name?: string;
    sourceId: string;
    resourceId: string;
    returns?: string;
    bounds?: [number, number, number, number];
    status: "acquired" | "acquiring" | "failed" | string;
    datasetId?: string;
    jobId?: string;
    error?: string;
    alreadyPresent?: boolean;
  }[];
}

/** dev/115: one round of the verified-content loop, as the cards render it. */
export interface AgentValidationAttempt {
  round: number;
  verdict: "pass" | "fail" | "infrastructure" | string;
  kind?: string;
  detail?: string;
  stderrTail?: string;
  outputDataType?: string;
  durationMs?: number;
  contentSha256?: string;
  /** "current content" (round 0 ran the node as it was) or "generated". */
  source?: string;
  /** dev/115 field fix: what the fetched endpoint actually answered when the round failed. */
  endpointEvidence?: string;
  /** dev/116: a credential decline's concrete remedy. */
  remedy?: AgentRemedy;
  /** dev/127: the candidate this round ran (failed rounds only). */
  code?: string;
  codeTruncated?: boolean;
  codeIsProse?: boolean;
  /** dev/118: ancestors whose earlier output stood in for a re-run. */
  reusedNodes?: string[];
  /** dev/118: a vanished reused artifact made the slice run whole once (not a round). */
  reuseRetried?: boolean;
}
