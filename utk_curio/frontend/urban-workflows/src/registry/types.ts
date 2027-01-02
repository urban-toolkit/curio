import { NodeType, SupportedType } from '../constants';
import { IconDefinition } from '@fortawesome/fontawesome-svg-core';
import { Position, Edge } from 'reactflow';
import React from 'react';
import { INodeData, ICodeData } from '../types';
import { IPropagation } from '../providers/FlowProvider';
import type { OutputOptions } from '../providers/flow/flowTypes';
import type { NeededPackage } from '../services/packages/types';
import type { Rules } from '../utils/references/documentWords';
import type { WidgetDef } from '../utils/widgets/widgetModel';
import type { ScenarioLabel } from '../utils/scenarios/scenarioColors';

/**
 * Identifier used as the dispatch key for a node kind.
 *
 * - **Built-ins** keep using `NodeType` enum members (e.g. `NodeType.DATA_LOADING`)
 *   so existing call sites continue to type-check unchanged.
 * - **Package kinds** use a canonical string of the form `<packageId>/<templateId>@<major>`
 *   (e.g. `"curio.weather/utci-compute@1"`). This is the string the frontend
 *   registry, saved Trill graphs, and `/processPythonCode` all dispatch on.
 *
 * See ``docs/NODE-CATALOG.md`` for the user-facing overview and
 * ``docs/schemas/node-package.v4.json`` for the manifest schema.
 */
export type NodeTemplateId = NodeType | string;

/**
 * Where a registered descriptor came from. Drives palette sectioning and any
 * future "remove package" affordance — built-ins must never be removed at runtime.
 */
export type NodeSource = 'core' | 'package';

/** Fork provenance when `source === 'package'` (from manifest `lineage`). */
export interface NodePackageLineageCoord {
  packageId: string;
  major: number;
}

export interface NodePackageLineage {
  forkedFrom: NodePackageLineageCoord;
  root: NodePackageLineageCoord;
}

/** Package-provenance metadata attached to descriptors whose `source === 'package'`. */
export interface NodePackageMeta {
  packageId: string;
  major: number;
  version: string;
  /** From manifest `name` — human-readable package title for palette / hub UI. */
  name?: string;
  publisher?: string;
  /** Package-relative path to the optional starter source file (any extension). */
  source?: string;
  /** For a model package's template without `source`: the name of the starter
   *  the backend writes for it (its template id), the default cell of its
   *  model's type. */
  defaultCellStarter?: string;
  /** `model` for a model package's node: the Model Catalog lists it, and the
   *  Node Catalog palette does not. */
  kind?: 'model';
  /** A model package's model type (its manifest's `model.type`). */
  modelType?: string;
  lineage?: NodePackageLineage;
  /** When true, the package rejects factory-install / Save-As writes (manifest `readOnly`). */
  readOnly?: boolean;
  /** When true, the package is not this account's: the canvas of another
   *  account's dataflow, opened from its link, draws its nodes from the
   *  owner's copy (`GET /api/packages/dataflows/<id>`). An invited editor's
   *  runs use that copy; a watcher's never do (`storedResultOnly`). */
  ownersCopy?: boolean;
  /** On such a package: whether the shared catalog has it at this major. */
  inCatalog?: boolean;
  /** On such a package: every module a node of it can import, by name, with
   *  the package that ships it. A copy of the node needs those its code calls. */
  importableModules?: Record<string, NeededPackage>;
  /** Canonical creation instant from manifest `createdAt`. */
  createdAt?: string;
  /** Parsed ``createdAt`` for ordering (palette + Nodes Hub). */
  createdAtMs?: number;
  /** From API: filesystem mtime of ``manifest.json`` (informational only). */
  installUpdatedAtMs?: number;
}

export interface PortDef {
  types: SupportedType[];
  /** `1`, `2`, `n`, `[1,n]`, `[0,1]`, `[1,2]` ... (node-package.v4.json). */
  cardinality?: string;
}

export type EditorType = 'code' | 'widgets' | 'grammar' | 'none';
export type NodeCategory = 'data' | 'computation' | 'vis_grammar' | 'vis_simple' | 'flow';

/* ── Handle configuration ──────────────────────────────────────────── */

export type TIconCardinality = "1" | "2" | "N";

export interface HandleDef {
  id: string;
  type: 'source' | 'target';
  position: Position;
  style?: React.CSSProperties;
  /** Compute handle style at render time. */
  dynamicStyle?: (data: any, edges: Edge[]) => React.CSSProperties;
  /** Override default connectable logic per-handle. */
  isConnectableOverride?: (data: any, isConnectable: boolean, edges: Edge[]) => boolean;
  /** What the handle says on hover, through Curio's one tooltip, and to a screen reader. */
  tooltip?: string;
  /**
   * The id of the view of the node the handle is the dot of (an Autark node's
   * `in/out@<id>`): a hover of it rings that view's pane (`data-view-id`).
   */
  view?: string;
}

/* ── NodeEditor configuration ──────────────────────────────────────── */

export interface EditorConfig {
  code: boolean;
  grammar: boolean;
  widgets: boolean;
  provenance?: boolean;
  disableWidgets?: boolean;
  /** DOM id for the editor output container (e.g. "vega" + nodeId). */
  outputId?: (nodeId: string) => string;
}

/* ── NodeContainer overrides ───────────────────────────────────────── */

export interface ContainerConfig {
  handleType?: 'in' | 'out' | 'in/out';
  disablePlay?: boolean;
  noContent?: boolean;
  nodeWidth?: number;
  nodeHeight?: number;
  styles?: React.CSSProperties;
}

/* ── Node Behavior Contract ───────────────────────────────────────── */

export type UseNodeStateReturn = ReturnType<typeof import('../hook/useNodeState').useNodeState>;

/**
 * Runtime data passed to every behavior hook by UniversalNode.
 *
 * Extends the persisted `INodeData` with FlowProvider runtime callbacks
 * that are injected when the node is mounted on the canvas.
 */
export interface NodeBehaviorData extends INodeData {
  /** FlowProvider callback — push this node's output to downstream nodes. */
  outputCallback: (nodeId: string, output: any, options?: OutputOptions) => void;
  /** FlowProvider callback — propagate interaction resolution data. */
  propagationCallback: (propagation: IPropagation) => void;
  /** FlowProvider callback — push interactions to connected interaction nodes. */
  interactionsCallback: (interactions: any, nodeId: string) => void;
  /** Current propagation counter (triggers re-processing in DataPool). */
  newPropagation?: number;
  /** AI suggestion marker — `"none"` or `undefined` means not a suggestion. */
  suggestionType?: string;
}

/**
 * The return value of a behavior hook.
 *
 * Every field is optional. UniversalNode applies defaults from `useNodeState`
 * for any field the behavior does not override. A no-op behavior may
 * return `{}`.
 */
/**
 * A grammar spec written again for new scenario labels: its chips resolved as
 * the run that drew it resolved them, but with *labels*, each wired circle's
 * (utils/scenarios/inputScenarios). Null when they no longer resolve. The
 * node's editor hands it over with the spec it resolved (NodeEditor), so a
 * chart is drawn again, outside a run, when a box is renamed or recolored.
 */
export type GrammarRedraw = (labels: ReadonlyMap<number, ScenarioLabel>) => string | null;

export interface NodeBehaviorResult {
  /** Compile a grammar spec and render the result (grammar-viz boxes), and
   * how to write it again for new scenario labels, when the editor knows. */
  applyGrammar?: (spec: string, redraw?: GrammarRedraw) => Promise<void>;
  /** Populate the widgets panel with custom DOM controls. */
  customWidgetsCallback?: (div: HTMLElement) => void;
  /** Override the initial code/grammar editor value. */
  defaultValueOverride?: string;
  /**
   * `defaultValueOverride` is a starter the node chose in this tab from its
   * input (hook/useStarterSpec): its editor shows it, and it is not the
   * node's code until someone edits it, so the dataflow's doc does not take
   * it (useYMonacoBinding) and an agent's write still lands. Not set for a
   * template's own starter, which is the node's code.
   */
  defaultValueIsStarter?: boolean;
  /**
   * The node is choosing the starter of its empty editor from an input that
   * has landed (hook/useStarterSpec). A run that reaches it meanwhile waits
   * for that starter and draws it (NodeEditor).
   */
  choosingStarter?: boolean;
  /** Replace the default "play" action with a custom send-code routine. */
  sendCodeOverride?: any;
  /** Replace the `setSendCodeCallback` wiring between NodeEditor and the play button. */
  setSendCodeCallbackOverride?: any;
  /**
   * For a node with no Play that hands its input on once it has read it (a
   * Simple View): settles once no read is left, which a run waits for before
   * it counts the node done.
   */
  untilHandedOn?: () => Promise<void>;
  /** When `true`, NodeContainer shows a loading spinner instead of the play button. */
  showLoading?: boolean;
  /** Custom React subtree rendered inside the NodeEditor content area. */
  contentComponent?: React.ReactNode;
  /**
   * The rows of panes an Autark node's views are arranged in (autk-grammar's
   * `arrangeViews`): a notebook cell gives each row a map's height
   * (utils/notebookLayout `notebookOutputBox`).
   */
  viewRows?: number;
  /**
   * An Autark node's document draws a map of its basemap alone, with no input:
   * unwired, it draws by itself as its dataflow opens with results
   * (UniversalNode).
   */
  drawsAlone?: boolean;
  /**
   * Controls of the node's own, with its widgets' controls: under their rows
   * on its Widgets tab, and under its dashboard tile's controls. Data Export's
   * Download button.
   */
  controlsComponent?: React.ReactNode;
  /**
   * Widgets whose control `controlsComponent` draws itself, which get no row
   * of their own among the widgets' controls: Data Export's Part dropdown.
   */
  ownWidgets?: readonly string[];
  /** Replace `nodeState.setOutput`, used when output state is managed locally (DataPool). */
  setOutputCallbackOverride?: any;
  outputOverride?: ICodeData;
  /** Extra handles appended to `adapter.handles` at render time. */
  dynamicHandles?: HandleDef[];
  /**
   * Fully replaces `adapter.handles` at render time. Used by behaviors that
   * want exact control over handle ids / positions (a template's several
   * input ports already get one fixed circle each, `in`, `in_1`, ..., from
   * `buildDescriptor`).
   * When set, both `adapter.handles` AND `dynamicHandles` are ignored.
   */
  handlesOverride?: HandleDef[];
  /** When `true`, the play button is disabled. */
  disablePlay?: boolean;
  /**
   * DOM id for the editor's output container, computed at behavior time.
   * Replaces the static `adapter.editor.outputId(nodeId)` form so a manifest
   * can declare a grammar-mode kind without carrying executable JS — the
   * behavior hook owns the convention (e.g. Vega uses `"vega" + nodeId`).
   */
  outputIdOverride?: string;
}

/**
 * Contract type for node behavior hooks.
 *
 * Every behavior implementation **must** satisfy this signature.
 * The hook is called by `UniversalNode` on every render — it receives
 * the node's runtime `data` and the shared `nodeState` from `useNodeState`,
 * and returns a `NodeBehaviorResult` whose fields selectively override
 * defaults.
 *
 * **Rules:**
 * 1. Must be a valid React custom hook (may call `useState`, `useEffect`, etc.).
 * 2. Must be deterministic in its hook call order (React rules of hooks).
 * 3. Must return a `NodeBehaviorResult` — omit fields to accept defaults.
 * 4. Must not call `nodeState.setSendCodeCallback` directly — return
 *    `setSendCodeCallbackOverride` instead so UniversalNode can wire it.
 */
export type NodeBehaviorHook = {
  (data: NodeBehaviorData, nodeState: UseNodeStateReturn): NodeBehaviorResult;
  /** How the node goes by the tables, layers or tabs its input holds, when it
   *  does not read the input's value whole (registry/declaredNodes `goesByTabs`). */
  byTabs?: ByTabs;
};

/**
 * How a node reads the tabs of a Data Pool (`run_plan.goes_by_tabs` on the
 * server): in a list, by their places in it (`counted`), each as an input of
 * its own (`each`), or the one the pool shows alone (`one`).
 */
export type ByTabs = 'counted' | 'each' | 'one';

/* ── Full adapter for a node type ──────────────────────────────────── */

export interface NodeAdapter {
  handles: HandleDef[];
  editor: EditorConfig | null;
  container: ContainerConfig;
  inputIconType?: string;
  outputIconType?: string;
  useNodeBehavior: NodeBehaviorHook;
}

/* ── Descriptor ────────────────────────────────────────────────────── */

/** The view a template's node draws for the agents (its manifest's `view`):
 *  the paths into the node's document where a selection of it names the fields
 *  it is keyed by. */
export interface TemplateView {
  keyFields?: string[];
}

/** How a node that holds a document of a grammar its package brings (the
 *  manifest's `grammars`) runs: one function of the package takes it. */
export interface DocumentRun {
  /** That function: `<module>:<name>`. */
  run: string;
  /** The grammar's rules, a JSON Schema, by which the node's editor suggests
   *  and checks. */
  rules?: Rules;
}

export interface NodeDescriptor {
  /**
   * Dispatch key. Either a built-in `NodeType` enum value (default) or a
   * package canonical id `<packageId>/<templateId>@<major>` for package-registered kinds.
   */
  id: NodeTemplateId;
  category: NodeCategory;
  /** The language of the node's code, which its template declares
   *  (`runsJavaScript` in `registry/declaredNodes`). */
  engine?: 'python' | 'javascript';
  label: string;
  icon: IconDefinition;
  /** The icon's name in the template's manifest, which a copy of its node names too. */
  iconRef?: string;
  inputPorts: PortDef[];
  outputPorts: PortDef[];
  editor: EditorType;
  grammarId?: string;
  /** How the node's document runs, when its `grammarId` is one of its
   *  package's own (`documentRunOf` in `registry/declaredNodes`). */
  document?: DocumentRun;
  /** The behavior key the template declares (its manifest's `behavior`):
   *  what the node is to every rule that asks `registry/declaredNodes`. */
  behavior?: string;
  /** True when the template declares `loadsDataset`: a node of it loads the
   *  dataset it names (`loadsData` in `registry/declaredNodes`). */
  loadsDataset?: boolean;
  /** The icon of each type of data such a node can load, by the names its
   *  manifest gives them: the badge on the node's icon (NodeIconTile). */
  dataIconRefs?: Record<string, string>;
  /** What a node of this template does, in a few words: zoomed out, it says so in
   *  the place of its settings (NodeSummary). */
  summary?: string;
  /** True when the template declares `opensOnControls`: a node of it shows
   *  only its controls on its Widgets tab, and opens there while its code or
   *  spec reads one of its widgets (NodeEditor). */
  opensOnControls?: boolean;
  /** True when the template declares `starterIsContent`: its starter is a
   *  node's whole content. */
  starterIsContent?: boolean;
  /** The view the template declares, when its node draws one. */
  view?: TemplateView;
  inPalette: boolean;
  paletteOrder?: number;
  /** Optional small label rendered as a badge over the icon in ToolsMenu (e.g. "AUTK", "Vega-Lite"). */
  badge?: string;
  description: string;
  hasCode: boolean;
  hasWidgets: boolean;
  hasGrammar: boolean;
  hasProvenance?: boolean;
  adapter: NodeAdapter;
  /** dev/91: name of the declared package backend handler this template's
   * Run invokes through the sandbox route (absent = ordinary execution). */
  backendHandler?: string;
  /** #662: the widgets a freshly dropped node of this template starts with. */
  widgets?: WidgetDef[];
  /**
   * Origin of the descriptor. Omitted = `'core'` for backwards compatibility
   * with the built-in registrations in `registry/descriptors.ts`.
   */
  source?: NodeSource;
  /** Set when `source === 'package'`; metadata threaded through from the package manifest. */
  package?: NodePackageMeta;
}
