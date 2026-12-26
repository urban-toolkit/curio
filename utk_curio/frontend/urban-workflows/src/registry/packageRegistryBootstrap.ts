/**
 * Package discovery. Keeps logic out of ``index.tsx`` so
 * ``packagesApi.refreshPackageRegistry`` (and providers) never depend on
 * ``window.curio`` — that hook could be absent if bundles split or evaluate
 * in an unexpected order, which left the palette empty despite a signed-in session.
 *
 * Every page can ask for a refresh, and this module brings no kind of node to
 * those that draw none (``registryFiller.ts``).
 */

import { getToken } from '../utils/authApi';
import { isStandaloneDashboard } from '../standalone/dashboardPayload';
import { forgetNodeFunctions } from '../services/packages/nodeFunctions';
import { markOpenedFromLink } from './projectPackagesStore';
import { registryFiller } from './registryFiller';
import { registryLoadSettled, registryLoadStarted } from './registryReadiness';
import { forgetTemplateLabels, readTemplateLabels } from './templateLabels';
import type { NodeDescriptor } from './types';

/** The packages the registry holds, each template by its id, its package's
 * version and when its copy last changed: what a node's code can call
 * follows them. */
function packagesHeld(descriptors: NodeDescriptor[]): string {
  return descriptors
    .map((d) => `${d.id} ${d.package?.version ?? ''} ${d.package?.installUpdatedAtMs ?? ''}`)
    .sort()
    .join('\n');
}

function notifyTemplatesAfterPackageRefresh(): void {
  const w = window as unknown as { curio?: { fetchStarters?: () => void | Promise<void> } };
  const fn = w.curio?.fetchStarters;
  if (typeof fn === 'function') {
    void Promise.resolve(fn()).catch(() => {});
  }
}

/**
 * Fetch installed packages, register descriptors, then reload ``/starters`` so
 * package default bodies appear in ``StarterProvider`` (required for
 * {@link usePackageNodeBehavior} injection on new kinds). A page that holds no
 * registry reads what the packages call their nodes, and nothing else.
 *
 * Registers every installed package. The per-dataflow scope is applied when the
 * palette is read (``getPaletteNodeTypes``), so this does not need re-running
 * when the open dataflow changes -- only when the INSTALLED set does.
 *
 * *openedFromLink* names the open dataflow when the canvas opened it from its
 * link, another account's (``ProjectLoader``): from then on, while it is open,
 * every refresh also registers the packages it uses that this account does
 * not hold, from its owner's copies (``loadInstalledPackages``).
 */
export function refreshPackageRegistry(opts?: { openedFromLink?: string }): Promise<void> {
  if (opts?.openedFromLink) markOpenedFromLink(opts.openedFromLink);
  // Nothing to fetch without a session. ``/api/packages`` is ``@require_auth``
  // and its response is per-user, so an anonymous call could only ever 401 —
  // and although ``loadInstalledPackages`` suppresses its own warning for that
  // status, the browser still logs "Failed to load resource: 401" on the
  // sign-up page, the first screen a new user sees. Callers that matter run
  // after sign-in anyway: ``UserProvider.applyUser`` refreshes as soon as a
  // user resolves, and ``ToolsMenu`` refreshes again when ``user.id`` appears.
  //
  // A standalone dashboard is the exception: it has no session and never will,
  // but it was served with the descriptors inside it, so there IS a real load
  // to do. Returning early here would leave the registry never ready
  // (`registryReadiness`), and `UnresolvedNode` would show "Loading node..." on
  // every tile forever rather than render the page the viewer was sent.
  if (!getToken() && !isStandaloneDashboard()) return Promise.resolve();
  // No load of the registry, so none is marked (`registryReadiness`): a canvas
  // opened from here would take its registry, still empty, for a filled one.
  if (!registryFiller.fill) return isStandaloneDashboard() ? Promise.resolve() : readTemplateLabels();
  registryLoadStarted();
  return registryFiller.fill()
    .then((descriptors) => {
      notifyTemplatesAfterPackageRefresh();
      // What a node's code can call follows its packages: when they change,
      // the headers read it again. A load that failed, or that a later one
      // superseded, registers nothing and says nothing of them.
      if (Array.isArray(descriptors) && descriptors.length > 0) {
        forgetNodeFunctions(packagesHeld(descriptors));
        forgetTemplateLabels();
      }
    })
    .finally(registryLoadSettled);
}
