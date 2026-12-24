/**
 * A dashboard's page after another tab of the browser signs in or out.
 *
 * A page is made for whoever asked for it: a hosted guest's page of an example
 * names the guest's own copy, any other the dataflow itself. The browser's
 * sign-in can be another's by the time the page asks for a run, and the server
 * then refuses the start (`runs/viewer_routes.py`). A hosted guest's own page
 * goes on with the guest's sign-in (`utils/authApi.ts`, `getToken`), which can
 * be over by the time the guest comes back to it. In both cases the page loads
 * again, for whoever is signed in now.
 */
import dashboardRuns from "../contracts/dashboardRuns.json";
import { letPageClose } from "../providers/flow/useSaveState";
import { authApi, browsersToken, getToken, isUnauthorized } from "../utils/authApi";
import { reloadPage } from "../utils/pageLoad";
import { getEmbeddedDashboard } from "./dashboardPayload";

/** Session storage key prefix; the dashboard's id is appended. Set while the
 *  tab has loaded a dashboard again for a refusal and no start was taken since. */
const LOADED_AGAIN_PREFIX = "curio.dashboardLoadedAgain:";

/** Loads the page's address again. The browser asks nothing about what the page holds. */
export function loadAgain(): void {
  letPageClose();
  reloadPage();
}

/**
 * Whether the page loads again for *refused*, what a start of the dashboard
 * *projectId* failed with: the server said the page was opened under another
 * sign-in. It does so once. A page refused so again before the server took a
 * start of it says the server's words, as after any other refusal, and so does
 * a page whose browser cannot keep that it was loaded again.
 */
export function loadsAgainFor(refused: unknown, projectId: string): boolean {
  const code = (refused as { body?: { code?: unknown } } | null)?.body?.code;
  if (code !== dashboardRuns.openedAsAnother) return false;
  try {
    if (window.sessionStorage.getItem(LOADED_AGAIN_PREFIX + projectId)) return false;
    window.sessionStorage.setItem(LOADED_AGAIN_PREFIX + projectId, "1");
  } catch {
    return false;
  }
  loadAgain();
  return true;
}

/** The server took a start of the dashboard *projectId*, so a later refusal loads its page again. */
export function startTaken(projectId: string): void {
  try {
    window.sessionStorage.removeItem(LOADED_AGAIN_PREFIX + projectId);
  } catch {
    // A browser that keeps nothing has nothing to remove.
  }
}

/**
 * On a hosted guest's own dashboard, asks the server whether the guest's
 * sign-in still stands each time the guest comes back to the page and the
 * browser holds another one, once for each it holds. A sign-in that is over
 * loads the page again; any other answer, or none, changes nothing. A guest's
 * page of an account's dataflow runs with any sign-in, so it asks nothing and
 * keeps the controls as they were set. Returns what ends the watch.
 */
export function watchTheGuestsSignIn(): () => void {
  if (!getEmbeddedDashboard()?.hosted_guest) return () => undefined;
  const asked = new Set<string | undefined>();
  const onComingBack = (): void => {
    const browsers = browsersToken();
    if (document.visibilityState !== "visible" || browsers === getToken() || asked.has(browsers)) return;
    asked.add(browsers);
    authApi.getMe().catch((error: unknown) => {
      if (isUnauthorized(error)) loadAgain();
    });
  };
  document.addEventListener("visibilitychange", onComingBack);
  window.addEventListener("focus", onComingBack);
  return () => {
    document.removeEventListener("visibilitychange", onComingBack);
    window.removeEventListener("focus", onComingBack);
  };
}
