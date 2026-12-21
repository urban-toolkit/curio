/**
 * A run's start when its dataflow runs already. The server refuses it (409),
 * naming the run going, and it is tried again once that run has ended: by the
 * canvas's play when that run is the one the tab just saw end
 * (`providers/flow/useServerRun.ts`), and by a scenario drop for whatever run
 * goes in the scenario's project (`components/scenarios/useScenarioDrop.ts`).
 */
import { ACTIVE_RUN_STATUSES, runsApi } from "./runsApi";
import type { Run } from "./runsApi";

/** How often a start is tried while the dataflow runs a run it waits out. */
export const MAX_START_ATTEMPTS = 3;
/** How long, in reads a quarter second apart, a start waits for the server to write a run's end. */
export const END_WAIT_READS = 40;

/** Wait until the server has written *runId*'s end; false when it has not in time. */
export async function serverWroteEnd(runId: string): Promise<boolean> {
  for (let read = 0; read < END_WAIT_READS; read++) {
    try {
      const record = await runsApi.get(runId);
      if (!ACTIVE_RUN_STATUSES.has(record.status)) return true;
    } catch {
      return false;
    }
    await new Promise((resolve) => window.setTimeout(resolve, 250));
  }
  return false;
}

/**
 * Start a run of *projectId* (`runsApi.start`), tried at most
 * {@link MAX_START_ATTEMPTS} times: a start refused for a run going (409,
 * naming it) is tried again once *waitOut* of that run resolves true, the run
 * having ended. Rejects with the last refusal, or with what failed the start.
 */
export async function startOnceItEnds(
  projectId: string,
  body: Parameters<typeof runsApi.start>[1],
  waitOut: (runningId: string) => Promise<boolean>,
): Promise<Run> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await runsApi.start(projectId, body);
    } catch (err: any) {
      const runningId = err?.status === 409 ? err?.body?.runId : null;
      if (!runningId || attempt >= MAX_START_ATTEMPTS || !(await waitOut(runningId))) throw err;
    }
  }
}
