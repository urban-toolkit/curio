/**
 * What a node is, read off its registered descriptor: the behavior its
 * template declares (its manifest's `behavior`), and whether it declares
 * `loadsDataset`. A package template that declares a built-in's behavior is
 * that built-in node to every rule that asks here, and a template only named
 * like a built-in is not. A type no descriptor is registered for, or whose
 * template declares no behavior, is a built-in node by its id, the fallback
 * each rule names; for `loadsData`, a registered template's flag decides.
 *
 * The backend reads the same declarations off the package manifests
 * (`declares_behavior` in `projects/template_grammars.py`, `loads_data` in
 * `datasets/application/export.py`), and `declaredNodes.cases.json` beside
 * this module holds the cases both sides run.
 *
 * Pure, with no React and no provider.
 */
import { NodeType } from '../constants';
import type { CanvasRole } from '../providers/collab/participants';
import { circlesThatMayStayEmpty } from '../utils/inputSlots';
import { getBehavior, isCuriosBehavior } from './behaviorRegistry';
import { tryGetNodeDescriptor } from './nodeRegistry';
import type { ByTabs, DocumentRun } from './types';

/** The name a dataflow saved before node packages gives the Data Loading node. */
const LEGACY_DATA_LOADING = 'DATA_LOADING';

/** A trailing `@<major>`, as the backend's `unversioned_node_type` strips it. */
const MAJOR_SUFFIX = /@(?:0|[1-9][0-9]{0,3})$/;

/** *nodeType* without its `@<major>`. */
function withoutMajor(nodeType: string): string {
  return nodeType.replace(MAJOR_SUFFIX, '');
}

/** The behavior the registered template of *nodeType* declares, or undefined. */
export function declaredBehavior(nodeType: string | null | undefined): string | undefined {
  if (!nodeType) return undefined;
  const behavior = tryGetNodeDescriptor(nodeType)?.behavior;
  return typeof behavior === 'string' && behavior ? behavior : undefined;
}

/**
 * Whether a node of *nodeType* behaves as one of *behaviors*: the behavior its
 * template declares decides. A type whose template declares none, or that no
 * descriptor is registered for, is one of the built-in nodes *builtinTypes*
 * names (unversioned ids) or none.
 */
export function declaresBehavior(
  nodeType: string | null | undefined,
  behaviors: ReadonlySet<string>,
  builtinTypes: ReadonlySet<string>,
): boolean {
  if (!nodeType) return false;
  const behavior = declaredBehavior(nodeType);
  if (behavior !== undefined) return behaviors.has(behavior);
  return builtinTypes.has(withoutMajor(nodeType));
}

const AUTK_GRAMMAR_BEHAVIORS: ReadonlySet<string> = new Set(['autk-grammar']);
const AUTK_GRAMMAR_NODE_TYPES: ReadonlySet<string> = new Set([NodeType.AUTK_GRAMMAR]);

/** Whether a node of *nodeType* is the Autark node, or a package's that behaves as it. */
export function isAutarkNodeType(nodeType: string | null | undefined): boolean {
  return declaresBehavior(nodeType, AUTK_GRAMMAR_BEHAVIORS, AUTK_GRAMMAR_NODE_TYPES);
}

/**
 * The circles of an Autark node that may stay empty (utils/inputSlots
 * `circlesThatMayStayEmpty`), of which its document can ask for a layer that
 * is not there. None for any other node, whose code or spec reads each input
 * it names. The backend reads them off the roster (`_may_stay_empty` in
 * `execution/workflow_spec.py`).
 */
export function autkCirclesThatMayStayEmpty(nodeType: string | null | undefined): number[] {
  return nodeType && isAutarkNodeType(nodeType) ? circlesThatMayStayEmpty(tryGetNodeDescriptor(nodeType)?.inputPorts) : [];
}

const SIMPLE_VIEW_BEHAVIORS: ReadonlySet<string> = new Set(['simple-vis']);
const SIMPLE_VIEW_NODE_TYPES: ReadonlySet<string> = new Set([NodeType.VIS_SIMPLE]);

/** Whether a node of *nodeType* is the Simple View, or a package's that behaves as it. */
export function isSimpleViewNodeType(nodeType: string | null | undefined): boolean {
  return declaresBehavior(nodeType, SIMPLE_VIEW_BEHAVIORS, SIMPLE_VIEW_NODE_TYPES);
}

const DATA_POOL_BEHAVIORS: ReadonlySet<string> = new Set(['data-pool']);
const DATA_POOL_NODE_TYPES: ReadonlySet<string> = new Set([NodeType.DATA_POOL]);

/** Whether a node of *nodeType* is the Data Pool, or a package's that behaves as it. */
export function isDataPoolNodeType(nodeType: string | null | undefined): boolean {
  return declaresBehavior(nodeType, DATA_POOL_BEHAVIORS, DATA_POOL_NODE_TYPES);
}

const MAP_EDITOR_BEHAVIORS: ReadonlySet<string> = new Set(['edit-features']);
const MAP_EDITOR_NODE_TYPES: ReadonlySet<string> = new Set([NodeType.EDIT_FEATURES]);

/** Whether a node of *nodeType* is the Map Editor, or a package's that behaves as it. */
export function isMapEditorNodeType(nodeType: string | null | undefined): boolean {
  return declaresBehavior(nodeType, MAP_EDITOR_BEHAVIORS, MAP_EDITOR_NODE_TYPES);
}

/**
 * How a node of *nodeType* goes by the tables, layers or tabs its input holds,
 * as its behavior's own file says (`NodeBehaviorHook.byTabs`), or null for one
 * that reads its input whole: its run is sent the tabs of a Data Pool
 * (utils/flowOutputRef `tabsAlone`), and any other node's the inputs
 * themselves (`executionInputRef`).
 */
export function goesByTabs(nodeType: string | null | undefined): ByTabs | null {
  return getBehavior(declaredBehavior(nodeType) ?? '')?.byTabs ?? null;
}

/** Curio's behaviors that draw a node, or hand its input on, in the page. */
const DRAWN_IN_THE_PAGE: ReadonlySet<string> = new Set(['vega', 'autk-grammar', 'simple-vis', 'data-pool']);

/**
 * Whether a node of *nodeType* runs with nothing of its package: Curio's own
 * behavior draws it, or hands its input on, in the page, from what the
 * dataflow holds. A node of any other behavior runs code its package may add
 * modules, libraries or a backend to. The server tells the two apart alike
 * (`DRAWN_IN_THE_PAGE` in `execution/link_package_nodes.py`).
 */
export function runsWithoutItsPackage(nodeType: string | null | undefined): boolean {
  const behavior = declaredBehavior(nodeType);
  return behavior !== undefined && DRAWN_IN_THE_PAGE.has(behavior) && isCuriosBehavior(behavior);
}

/**
 * Whether the code of a node of *nodeType* never runs for a tab that is *role*
 * on the open dataflow: the tab watches, and the node needs a package only the
 * dataflow's owner has. Its Play shows the node's stored result, or says which
 * package it needs.
 */
export function storedResultOnly(nodeType: string | null | undefined, role: CanvasRole): boolean {
  return role === 'watcher' && !!nodeType
    && tryGetNodeDescriptor(nodeType)?.package?.ownersCopy === true
    && !runsWithoutItsPackage(nodeType);
}

/**
 * Whether the code of a node of *nodeType* is JavaScript: its template's
 * `engine` says so, as it does on the server. A type no descriptor is
 * registered for is JavaScript when it is the built-in node by its id.
 */
export function runsJavaScript(nodeType: string | null | undefined): boolean {
  if (!nodeType) return false;
  const engine = tryGetNodeDescriptor(nodeType)?.engine;
  return engine === undefined ? withoutMajor(nodeType) === NodeType.JS_COMPUTATION : engine === 'javascript';
}

/**
 * How the document a node of *nodeType* holds runs, or null for a node that
 * holds none of its package's grammars: one that runs code, and a chart or a
 * map, whose document the page draws. The server tells it by the same
 * manifest (`document_run_of` in `execution/workflow_spec.py`).
 */
export function documentRunOf(nodeType: string | null | undefined): DocumentRun | null {
  return (nodeType && tryGetNodeDescriptor(nodeType)?.document) || null;
}

/**
 * Whether a node of *nodeType* brings the dataset it names into its dataflow,
 * as the Data Loading node does: its template declares `loadsDataset`, the
 * flag the agents read too. A template named like Data Loading is not one,
 * and a template that declares nothing is not, whatever its category and
 * ports. A type no descriptor is registered for loads data when it is the
 * built-in Data Loading node, by its id or its name before node packages.
 */
export function loadsData(nodeType: string | null | undefined): boolean {
  if (!nodeType) return false;
  if (nodeType === LEGACY_DATA_LOADING) return true;
  const descriptor = tryGetNodeDescriptor(nodeType);
  if (descriptor) return descriptor.loadsDataset === true;
  return withoutMajor(nodeType) === NodeType.DATA_LOADING;
}
