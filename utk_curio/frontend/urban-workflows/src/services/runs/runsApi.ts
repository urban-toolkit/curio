/**
 * Dataflow runs on the server (`utk_curio/backend/app/runs/routes.py`): start
 * one, follow it, stop it, and report a node only the browser can run.
 */
import type { DatasetInstallWarning } from "../../api/projectsApi";
import type { MissingModuleNotice } from "../../types/nodeTypes";
import { apiFetch } from "../../utils/authApi";
import { postSseStream } from "../../utils/sseStream";

export type RunStatus =
  | "queued" | "running" | "succeeded" | "failed" | "needs_canvas" | "cancelled" | "interrupted";

/**
 * What a run does with a node: execute it, pass its input on, leave it to a
 * tab, or fail it because no installed package provides its type.
 */
export type StepRole = "run" | "forward" | "browser" | "missing";

export type StepStatus =
  | "pending" | "running" | "ok" | "error" | "skipped" | "cancelled" | "interrupted"
  | "forwarded" | "browser" | "waiting";

export interface RunStep {
  nodeId: string;
  label: string | null;
  nodeType: string | null;
  level: number | null;
  role: StepRole;
  status: StepStatus;
  startedAt: string | null;
  finishedAt: string | null;
  durationMs: number | null;
  outputPath: string | null;
  outputType: string | null;
  installedDatasetId: string | null;
  codeSha256: string | null;
  stdoutTail: string | null;
  stderrTail: string | null;
  skipReason: string | null;
  /** The library the step's code could not import, as a run's reply names it. */
  missingModule?: MissingModuleNotice | null;
  /** The outputs the run could not install in the Data Catalog, as a save reports them. */
  installWarnings?: DatasetInstallWarning[];
  /** Read by `getRun`: whether the node still holds the code this step ran. */
  codeCurrent?: boolean;
  /**
   * When the output this step reused was made: its key held what its maker's
   * runs kept, so it ran nothing, as a dashboard visitor's step. Null for a
   * step that ran.
   */
  reusedMadeAt?: string | null;
}

export interface Run {
  id: string;
  projectId: string;
  projectName: string | null;
  /** Who started it: the dataflow's owner lists every account's runs of it. */
  startedBy?: { username: string; name: string } | null;
  /** `auto`: a widget change ran the nodes it touched (#845). */
  trigger: "all" | "node" | "rerun" | "auto";
  targetNodeId: string | null;
  /** The nodes a run of several nodes ran. */
  targetNodeIds?: string[];
  wholeDataflow: boolean;
  rerunOf: string | null;
  specRevision: number | null;
  status: RunStatus;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  counts: { ok: number; failed: number; skipped: number; waiting: number };
  error: string | null;
  live: boolean;
  steps?: RunStep[];
}

/** A run that has not ended. */
export const ACTIVE_RUN_STATUSES: ReadonlySet<RunStatus> = new Set(["queued", "running"]);

/** The room's word that a program started a run (`runs/routes.py`): `{projectId, runId, userId}`. */
export const RUN_STARTED_EVENT = "run_started";

/** The stream's events (`run_engine.run_events`, after the leading `run`). */
export type RunEvent =
  | { kind: "run"; run: Run }
  | { kind: "run_started"; nodeIds: string[] }
  | { kind: "step_started"; nodeId: string; startedAt: number }
  | {
      kind: "step_progress";
      nodeId: string;
      /**
       * What the running node does, such as how far what it reads has
       * downloaded on its first use; empty once that is over and it runs.
       */
      message: string;
      done?: number;
      total?: number | null;
    }
  | {
      kind: "step_finished";
      nodeId: string;
      status: StepStatus;
      output?: { path?: string; dataType?: string; dataset?: string };
      stdoutTail?: string;
      stderrTail?: string;
      skipReason?: string;
      /** The reply Play would have had, stdout and stderr cut to their tails. */
      reply?: Record<string, unknown>;
      /** The outputs the run could not install, as a save's `dataset_install_warnings`. */
      installWarnings?: DatasetInstallWarning[];
      /** When the output a step that reused one was made, in a run rebuilt from its record. */
      reusedMadeAt?: string;
      startedAt?: number;
      finishedAt?: number;
      durationMs?: number;
    }
  | { kind: "run_finished"; status: RunStatus; ok: number; failed: number; skipped: number; waiting: number };

export const runsApi = {
  /**
   * Run the dataflow as its doc holds it, one node of it (`target`), or
   * several (`targets`), which compute again though nothing changed with
   * `fresh`. With `send: false` no server takes new runs for it, which a
   * person's run may have (`node_exec.sends_runs`). A 409 carries `runId` when
   * the dataflow already runs.
   * The request names that dataflow, which may not be the page's: a scenario
   * drop runs its context in the scenario's own project.
   */
  start(
    projectId: string,
    body: {
      target?: string;
      targets?: string[];
      reuse?: Record<string, unknown>;
      fresh?: boolean;
      send?: false;
    },
  ): Promise<Run> {
    return apiFetch<Run>(`/api/projects/${projectId}/runs`, {
      method: "POST",
      body: JSON.stringify(body),
    }, projectId);
  },

  /**
   * The dataflow's runs, newest first: every account's for its owner, an
   * editor's own for him. `mine` keeps the caller's own.
   */
  async listForProject(projectId: string, { limit = 1, mine = false } = {}): Promise<Run[]> {
    const body = await apiFetch<{ runs: Run[] }>(
      `/api/projects/${projectId}/runs?limit=${limit}${mine ? "&mine=1" : ""}`,
      {},
      projectId,
    );
    return body.runs ?? [];
  },

  /** One run with its steps. */
  get(runId: string): Promise<Run> {
    return apiFetch<Run>(`/api/runs/${runId}`);
  },

  cancel(runId: string): Promise<Run> {
    return apiFetch<Run>(`/api/runs/${runId}/cancel`, { method: "POST" });
  },

  /** How a node only the browser runs went. */
  reportStep(runId: string, nodeId: string, body: { status: "ok" | "error"; message?: string }): Promise<Run> {
    return apiFetch<Run>(`/api/runs/${runId}/steps/${encodeURIComponent(nodeId)}`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  /**
   * Follow a run: its state, then its events replayed and live. Resolves when
   * the stream ends. *dataflow* is the run's, when it is not the page's.
   */
  follow(
    runId: string,
    onEvent: (event: RunEvent) => void,
    signal?: AbortSignal,
    dataflow?: string | null,
  ): Promise<void> {
    return postSseStream(
      `/api/runs/${runId}/stream`,
      undefined,
      (event, payload) => {
        if (event === "run") onEvent({ kind: "run", run: payload as unknown as Run });
        else onEvent({ kind: event, ...payload } as RunEvent);
      },
      signal,
      "GET",
      {},
      dataflow,
    );
  },
};
