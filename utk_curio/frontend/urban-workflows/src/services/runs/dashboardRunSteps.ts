/**
 * The steps a dashboard viewer's run leaves to the page (#1117): nodes only a
 * browser runs, such as an Autark compute node. While the
 * page runs one for the run, the node's result goes to the run, which keeps it
 * for this page alone (`runs/viewer.py`), and not where a signed-in canvas
 * saves it: a viewer has no session to save it with.
 */
import { dashboardRunsApi } from "./dashboardRunsApi";
import { rememberDashboardRunFiles } from "./dashboardRunFiles";

interface Asked {
  projectId: string;
  runId: string;
  token: string;
  nodeIds: Set<string>;
  /** The run says nothing when a step fails, so neither does the step (`askedQuietly`). */
  quiet: boolean;
  /**
   * The steps that ran here but whose result the run could not keep, each
   * with the words its answer said why in, or null when it said none.
   */
  notKept: Map<string, string | null>;
}

let asked: Asked | null = null;

/** The run *runId* leaves *nodeIds* to this page, with *quiet* saying nothing of one that fails. */
export function askPage(
  projectId: string, runId: string, token: string, nodeIds: Iterable<string>, quiet = false,
): void {
  asked = { projectId, runId, token, nodeIds: new Set(nodeIds), quiet, notKept: new Map() };
}

/** No step is this page's to run for a viewer's run any more. */
export function forgetPageSteps(): void {
  asked = null;
}

/** Whether a viewer's run asked this page to run *nodeId*. */
export function askedOfPage(nodeId: string): boolean {
  return !!asked && asked.nodeIds.has(nodeId);
}

/**
 * Whether *nodeId* runs here for a run the page asked for by itself, to have a
 * raster made again: one that fails raises no toast and leaves no mark, so
 * the tiles stay as they were (useDashboardRun).
 */
export function askedQuietly(nodeId: string): boolean {
  return askedOfPage(nodeId) && !!asked?.quiet;
}

/** Whether *nodeId* ran here and the run could not keep what it made. */
export function pageResultNotKept(nodeId: string): boolean {
  return !!asked && asked.notKept.has(nodeId);
}

/**
 * The words the run's answer said it could not keep what *nodeId* made here
 * in, its `error`: null when the run kept it, or when its answer carried no
 * `error`, as when no answer came.
 */
export function whyNotKept(nodeId: string): string | null {
  return asked?.notKept.get(nodeId) ?? null;
}

/**
 * Send what the page made of *nodeId* to the run that asked for it. The
 * output it answers is read, as the run's other outputs are, on the
 * dashboard's own routes with the run's token.
 */
export async function keepPageResult(nodeId: string, value: unknown): Promise<{ path: string; dataType: string }> {
  const run = asked;
  if (!run || !run.nodeIds.has(nodeId)) {
    throw new Error("No run of this dashboard asked the page for this node.");
  }
  const kept = await dashboardRunsApi.keepStep(run.projectId, run.runId, run.token, nodeId, value).catch((error) => {
    // A refusal holds the answer it read (apiFetch): its words, when it said why.
    const said = error?.body?.error;
    run.notKept.set(nodeId, typeof said === "string" && said ? said : null);
    throw error;
  });
  rememberDashboardRunFiles(run.projectId, run.token, [kept.output.path, ...(kept.artifactIds ?? [])]);
  return kept.output;
}
