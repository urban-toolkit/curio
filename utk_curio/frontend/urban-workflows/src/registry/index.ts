import './builtinBehaviors';
import './iconRegistry';
import '../adapters/vegaLiteAdapter';
import '../adapters/autkGrammarAdapter';

// ── Dynamic-package globals ────────────────────────────────────────────
//
// Packages declaring `manifest.behaviorScript` ship a pre-built
// `behaviors.js` that gets loaded via <script> injection at boot
// (see `packageRegistryBootstrap.loadPackageBehaviorScripts`). That
// bundle externalises React, ReactFlow, and a `registerBehavior`
// function — we expose them on `window` so the package bundle's
// `const React = window.React` (etc.) replaces resolve at runtime,
// distinct bundles share Curio's React instance (essential for
// rules-of-hooks), and the bundle's side-effect can register against
// the same behavior registry the built-ins use. A package's node reads an
// output with `window.curio.fetchData`, the reader the canvas uses.
//
// Pending registrations: if a package's <script> loads before this
// module runs (race during first paint), it pushes a callback into
// `__curioPendingPackages__`. We drain those here so registration
// completes deterministically.
import * as ReactNS from 'react';
import * as ReactFlowNS from 'reactflow';
import { fetchData, storeOutput } from '../services/api';
import { pictureOfTheMountedView, pictureWithinBounds, providePicture, svgPicture } from '../utils/viewPictures';
import {
  AGENT_CHANGE,
  agentSelectionEntries,
  onShowAgentSelection,
  rowsOfAgentSelection,
  selectionInTheMountedView,
  setAgentSelectionStatus,
} from '../utils/references/agentSelections';
import { registerBehavior } from './behaviorRegistry';
// What every page has on `window.curio`: `backendUrl`, `getAuthToken`,
// `requestHeaders` and `refreshPackageRegistry`.
import './pageGlobals';

if (typeof window !== 'undefined') {
  const w = window as any;
  w.React = ReactNS;
  w.ReactFlow = ReactFlowNS;
  // Added to the object, not spread into another: `backendUrl` is a getter.
  Object.assign(w.curio, {
    registerBehavior,
    // The canvas's own reader of an output, so a package's node reads one as
    // a built-in node does: from what a dashboard page carries or a viewer's
    // run made, else on the open dataflow's route (services/dataflowReads.ts),
    // which reads an output the dataflow saved under any sign-in, else `/get`.
    fetchData,
    // How a package's node hands on rows it made, as a built-in node does:
    // stored as an output, whose reference goes downstream, so Python and
    // JavaScript nodes can read them and a save records them.
    storeOutput,
    // How a package's behavior draws an agent's picture of a view its
    // template declares, as the built-in ones do (utils/viewPictures): its
    // hook hands over a drawer per node (`providePicture`), and it registers
    // `pictureOfTheMountedView` as its `picture` (`registerBehavior`'s third
    // argument); a drawer draws a canvas or an inline SVG within the bounds.
    providePicture,
    pictureOfTheMountedView,
    pictureWithinBounds,
    svgPicture,
    // How a package's behavior puts an agent's selection back in a view its
    // template declares, as the built-in ones do (utils/references/
    // agentSelections): its hook reads the entries its node's
    // `sharedSelections` holds by view (`agentSelectionEntries`), puts each in
    // over the rows holding its values (`rowsOfAgentSelection`), reports the
    // view's select marked as the agent's (`AGENT_CHANGE`), tells the badge
    // what the view shows (`setAgentSelectionStatus`) and hands over how it
    // shows it again (`onShowAgentSelection`); it registers
    // `selectionInTheMountedView` as its `select`.
    AGENT_CHANGE,
    agentSelectionEntries,
    rowsOfAgentSelection,
    setAgentSelectionStatus,
    onShowAgentSelection,
    selectionInTheMountedView,
  });
  const pending: Array<(c: { registerBehavior: typeof registerBehavior }) => void> =
    Array.isArray(w.__curioPendingPackages__) ? w.__curioPendingPackages__ : [];
  for (const fn of pending) {
    try {
      fn(w.curio);
    } catch (e) {
      // One bad package shouldn't take the whole boot down.
      console.error('[curio] pending package registration failed:', e);
    }
  }
  w.__curioPendingPackages__ = [];
}

export {
  registerNode,
  getNodeDescriptor,
  tryGetNodeDescriptor,
  getAllNodeTypes,
  getPaletteNodeTypes,
  modelTypeOfPackage,
  subscribeToRegistry,
} from './nodeRegistry';

export type { NodeTemplateId, NodeSource, NodePackageMeta } from './types';

export {
  registerGrammarAdapter,
  getGrammarAdapter,
  getAllGrammarAdapters,
} from './grammarAdapter';

export {
  registerBehavior,
  getBehavior,
  behaviorPicture,
  behaviorSelection,
} from './behaviorRegistry';

export type { BehaviorWays } from './behaviorRegistry';

export type {
  NodeDescriptor,
  PortDef,
  EditorType,
  NodeCategory,
  HandleDef,
  EditorConfig,
  ContainerConfig,
  NodeAdapter,
  NodeBehaviorHook,
  NodeBehaviorData,
  NodeBehaviorResult,
  UseNodeStateReturn,
} from './types';

export type {
  GrammarAdapter,
} from './grammarAdapter';
