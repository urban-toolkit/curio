/**
 * Registers the built-in behavior hooks at app startup.
 *
 * The pre-installed `curio.builtin@1` package, plus any package authored
 * against the same behavior keys
 * (e.g. `"code"`, `"vega"`), resolve their `manifest.behavior` field
 * through `getBehavior`.
 *
 * Side-effect import: just importing this module triggers all
 * registrations. Loaded from `registry/index.ts`.
 */

import {
  useCodeNodeBehavior,
  useDataExportBehavior,
  useVegaBehavior,
  useSimpleVisBehavior,
  useDataPoolBehavior,
  useDataSummaryBehavior,
  useAutkViewBehavior,
  useEditFeaturesBehavior,
  useNoteBehavior,
} from '../adapters/node';
import { selectionInTheMountedView } from '../utils/references/agentSelections';
import { pictureOfTheMountedView } from '../utils/viewPictures';
import { registerBehavior, sealCuriosBehaviors } from './behaviorRegistry';

registerBehavior('code', useCodeNodeBehavior);
registerBehavior('data-export', useDataExportBehavior);
registerBehavior('data-pool', useDataPoolBehavior);
registerBehavior('data-summary', useDataSummaryBehavior);
// The views their templates declare draw an agent's picture by the drawer
// each mounted view hands over (utils/viewPictures), and put an agent's
// selection back by what it hands over (utils/references/agentSelections).
const viewWays = { picture: pictureOfTheMountedView, select: selectionInTheMountedView };
registerBehavior('vega', useVegaBehavior, viewWays);
registerBehavior('simple-vis', useSimpleVisBehavior);
// The Autark node, whose selection tags are emptied each time it draws (#884).
registerBehavior('autk-grammar', useAutkViewBehavior, viewWays);
// curio.builtin@1 edit-features node: features picked on its map, removed,
// given a value or restored, as a list its code applies by id (#662).
registerBehavior('edit-features', useEditFeaturesBehavior);
// curio.builtin@1 note node: a title and simple markdown on a color, written
// by a person or by the Researcher; no port, nothing to run.
registerBehavior('note', useNoteBehavior);
// These are Curio's own (`isCuriosBehavior`).
sealCuriosBehaviors();
//
// A package's own behaviors are NOT registered here: they ship as a
// pre-built `behaviors.js` bundle inside the package directory and
// self-register via the dynamic loader at `loadPackageBehaviorScripts` in
// packagesClient. See docs/EXTENDING.md §5 for the contract.
