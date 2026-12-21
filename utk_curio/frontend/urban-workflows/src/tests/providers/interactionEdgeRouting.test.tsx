/**
 * Where a selection made in a view goes, through the REAL FlowProvider
 * routing (providers/flow/useInteractions.ts).
 *
 * Every view's selection is recorded, whatever its edges, and
 * applyNewInteractions sends it along each interaction edge: to a Data Pool,
 * or to the view at the other end, and from that view on along a chain of
 * views, never through a pool, nor on from a Simple View, which shows no
 * selection it receives. Two other paths reach views with no
 * interaction edge, by design: a Data Pool echoes the rows a selection flags
 * to every node it feeds on data edges, and a selection tag reads any view.
 *
 * A view lights the newest selection that reaches it. A selection made or
 * cleared replaces what the views linked straight to its view lit, view by
 * view; further along a chain, a cleared selection or a chart drawn again
 * takes back only its own, and the view lights the newest selection that
 * still reaches it. A pick or a clear a person makes is a new selection, made
 * again or not; a chart drawn again with no selection of its own, a selection
 * put back after a run, and a view's selection sent again beside another
 * view's pick are not. A view an Autark node's redraw forgot keeps what it
 * last held.
 *
 * A selection follows its edges as they change: removing an interaction edge,
 * or the node at one end, takes back what it delivered, a Data Pool's echo
 * included, and a new edge delivers the selection already made. An edge that
 * carries nothing, between two views that show no selection they receive, is
 * refused, and a data edge from a pool back into a chart linked to it is no
 * cycle, drawn or loaded: an interaction edge carries selections, never data.
 *
 * Harness as in growingInputPropagation.test.tsx. <ReactFlow> is wired as
 * MainCanvas wires it, so a delete takes the Delete key's path
 * (deleteElements). The templates are registered with the ports the shipped
 * manifest declares, so onConnect checks an edge as it does on the canvas.
 */
import fs from 'fs';
import path from 'path';
import React, { useCallback } from 'react';
import { render, act, waitFor } from '@testing-library/react';
import { Position, ReactFlow, ReactFlowProvider, useReactFlow } from 'reactflow';
import type { Connection, Edge, Node, NodeChange, ReactFlowInstance } from 'reactflow';
import { faCircle } from '@fortawesome/free-solid-svg-icons';

// jsdom polyfills ReactFlow needs.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(global as any).ResizeObserver = ResizeObserverStub;
if (!(global as any).DOMMatrixReadOnly) {
  (global as any).DOMMatrixReadOnly = class { m22 = 1; constructor() {} };
}

// Mocks: replace the heavy and IO collaborators, keep reactflow REAL.
jest.mock('../../hook/useWorkflowOperations', () => ({
  useWorkflowOperations: () => ({
    markNodeExecuted: jest.fn(),
    markNodeStale: jest.fn(),
    markDirty: jest.fn(),
    recordOutputs: jest.fn().mockResolvedValue(undefined),
    beginPendingInstall: jest.fn(),
    endPendingInstall: jest.fn(),
    applyRemoveChanges: jest.fn(),
    allMinimized: false,
    setAllMinimized: jest.fn(),
    expandStatus: {},
    setExpandStatus: jest.fn(),
    updateDataNode: jest.fn(),
    updateDefaultCode: jest.fn(),
    workflowGoal: '',
    acceptSuggestion: jest.fn(),
  }),
}));

// onConnect says why it refuses an edge in a toast: each test checks for none.
const mockShowToast = jest.fn();
jest.mock('../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));

jest.mock('../../providers/CollaborationProvider', () => ({
  useCollab: () => ({
    onRemote: jest.fn(),
  }),
}));

jest.mock('../../hook/useCode', () => ({
  pythonInterpreter: {},
  jsInterpreter: {},
}));

jest.mock('../../hook/useVega', () => ({
  useVega: () => ({ handleCompileGrammar: jest.fn().mockResolvedValue(undefined) }),
}));
jest.mock('vega', () => ({}), { virtual: true });
jest.mock('vega-lite', () => ({}), { virtual: true });

import FlowProvider, { useFlowContext } from '../../providers/FlowProvider';
import type { IInteraction, IPropagation } from '../../providers/flow/flowTypes';
import {
  chainedDeliveries,
  interactionRoutes,
  routeKey,
  sameDelivery,
  type InteractionRoute,
} from '../../providers/flow/interactionRoutes';
import { CURIO_UNIVERSAL_NODE_TYPE, NodeType, VisInteractionType } from '../../constants';
import { registerNode } from '../../registry/nodeRegistry';
import type {
  NodeBehaviorData,
  NodeBehaviorResult,
  NodeDescriptor,
  UseNodeStateReturn,
} from '../../registry/types';
import { useDataPoolBehavior } from '../../adapters/node/dataPoolBehavior';
import { selectionViewsOf } from '../../hook/useSelectionViews';
import { isSelectionEcho, selectionEchoSource, type SelectionEchoOptions } from '../../utils/selectionEcho';
import {
  isActiveSelect,
  matchSelections,
  objectRows,
  type IncomingSelection,
  type SelectDetail,
} from '../../utils/selectionMatch';
import { receivedByView, type ViewPanes } from '../../adapters/node/autkViews';
import { documentViews } from '../../utils/autkDocumentViews';
import { editSelection } from '../../utils/editFeatures/mapEditSelection';
import {
  SWEEP_DOCUMENT,
  SWEEP_TARGETS,
  SelectionOracle,
  SweepSenders,
  litText,
  mulberry32,
  nextStep,
  sweepDataflow,
  type SweepDetails,
  type SweepKind,
} from '../_support/selectionSweep';
import { PLAYER_SELECT, latestSelect, playedRange, playerSelect } from '../../utils/playerSelection';
import {
  latestViewSelection,
  provideViewRows,
  resetViewSelections,
} from '../../utils/references/viewSelections';

const LOADER = 'curio.builtin/data-loading@1';
const POOL = 'curio.builtin/data-pool@1';
const VEGA = 'curio.builtin/vis-vega@1';
const SIMPLE = 'curio.builtin/vis-simple@1';
const AUTARK = 'curio.builtin/autk-grammar@1';
const PYTHON = 'curio.builtin/python-computation@1';
const EDITOR = 'curio.builtin/edit-features@1';

/** The built-in templates as packages/curio.builtin@1/manifest.json declares them. */
const SHIPPED_TEMPLATES: any[] = JSON.parse(
  fs.readFileSync(
    path.resolve(__dirname, '../../../../../../packages/curio.builtin@1/manifest.json'),
    'utf8',
  ),
).templates;

/** A built-in template with its shipped ports: onConnect checks an edge by
 * them, and a `[1,n]` input grows a circle per edge, as on the canvas. */
function shippedDescriptor(templateId: string): NodeDescriptor {
  const template = SHIPPED_TEMPLATES.find((t) => t.id === templateId);
  return {
    id: `curio.builtin/${templateId}@1`,
    category: template.category,
    label: template.label,
    icon: faCircle,
    inputPorts: template.inputPorts,
    outputPorts: template.outputPorts,
    editor: template.editor,
    behavior: template.behavior,
    inPalette: true,
    description: '',
    hasCode: template.hasCode,
    hasWidgets: template.hasWidgets,
    hasGrammar: template.hasGrammar,
    adapter: {
      handles: [
        { id: 'in', type: 'target', position: Position.Left },
        { id: 'out', type: 'source', position: Position.Right },
      ],
      editor: null,
      container: {},
      useNodeBehavior: () => ({}),
    },
  };
}

beforeAll(() => {
  for (const templateId of ['data-loading', 'data-pool', 'vis-vega', 'vis-simple', 'autk-grammar', 'edit-features']) {
    registerNode(shippedDescriptor(templateId));
  }
});

type FlowApi = ReturnType<typeof useFlowContext>;
let api: FlowApi;
let canvas: ReactFlowInstance;

/** What each Data Pool's behavior returned last, by node id. */
const poolBehaviors: Record<string, NodeBehaviorResult> = {};

/** A Data Pool's real behavior, run on its node's data as UniversalNode runs
 * it (components/UniversalNode.tsx:130). It reads no node state. */
const PoolBehavior: React.FC<{ nodeId: string }> = ({ nodeId }) => {
  const { nodes } = useFlowContext();
  const pool = nodes.find((n) => n.id === nodeId) as Node;
  poolBehaviors[nodeId] = useDataPoolBehavior(pool.data as NodeBehaviorData, {} as UseNodeStateReturn);
  return null;
};

/** The canvas, wired as MainCanvas wires it (MainCanvas.tsx:584-606,
 * 620-623, 719-724): a node change goes to onNodesDelete and then to
 * onNodesChange, and the edges a delete takes go to onEdgesDelete. */
const Bridge: React.FC = () => {
  const ctx = useFlowContext();
  api = ctx;
  canvas = useReactFlow();
  const { onNodesDelete, onNodesChange } = ctx;
  const handleNodesChange = useCallback((changes: NodeChange[]) => {
    onNodesDelete(changes);
    onNodesChange(changes);
  }, [onNodesDelete, onNodesChange]);
  return (
    <div style={{ width: 800, height: 600 }}>
      <ReactFlow
        nodes={ctx.nodes}
        edges={ctx.edges}
        onNodesChange={handleNodesChange}
        onEdgesChange={ctx.onEdgesChange}
        onEdgesDelete={ctx.onEdgesDelete}
      />
      {ctx.nodes
        .filter((n) => n.data?.nodeType === POOL)
        .map((n) => <PoolBehavior key={n.id} nodeId={n.id} />)}
    </div>
  );
};

async function flush() {
  await act(async () => {
    await Promise.resolve();
  });
}

async function renderFlow() {
  render(
    <ReactFlowProvider>
      <FlowProvider>
        <Bridge />
      </FlowProvider>
    </ReactFlowProvider>,
  );
  await flush();
}

const dataOf = (id: string): any => api.nodes.find((n) => n.id === id)?.data;

/** A node as a palette drop builds one (hook/useCode.ts:496-498): the
 * universal React Flow type, the versioned template id, and the provider's
 * callbacks. */
function makeNode(id: string, nodeType: string, data: Record<string, unknown> = {}): Node {
  return {
    id,
    type: CURIO_UNIVERSAL_NODE_TYPE,
    position: { x: 0, y: 0 },
    data: {
      nodeId: id,
      nodeType,
      input: '',
      inputTypes: [],
      outputCallback: (nodeId: string, output: unknown, options?: SelectionEchoOptions) =>
        api.applyNewOutput({ nodeId, output, ...options }),
      interactionsCallback: (details: unknown, nodeId: string) => api.interactionsCallback(details, nodeId),
      propagationCallback: (propagation: IPropagation) => api.applyNewPropagation(propagation),
      ...data,
    },
  };
}

async function addNodes(...nodes: Node[]) {
  await act(async () => {
    nodes.forEach((n) => api.addNode(n, undefined, false));
  });
  await flush();
}

/** Draw an edge as on the canvas, where MainCanvas hands the connection to
 * onConnect (MainCanvas.tsx:610-613). A data edge goes from `out` to `in`; an
 * interaction edge joins the two `in/out` handles. */
async function draw(source: string, target: string, kind: 'data' | 'interaction') {
  const handles = kind === 'data'
    ? { sourceHandle: 'out', targetHandle: 'in' }
    : { sourceHandle: 'in/out', targetHandle: 'in/out' };
  await act(async () => {
    api.onConnect({ source, target, ...handles } as Connection);
  });
  await flush();
}

/** The edges on the canvas, as [source, target, kind]. */
const drawn = () =>
  api.edges.map((e) => [
    e.source,
    e.target,
    e.sourceHandle === 'in/out' && e.targetHandle === 'in/out' ? 'interaction' : 'data',
  ]);

/** The canvas holds exactly *edges*, and onConnect refused none. */
function expectDrawn(edges: string[][]) {
  expect(drawn()).toEqual(edges);
  expect(mockShowToast).not.toHaveBeenCalled();
}

/** A view reports a selection as a chart does (hook/useVega.ts:419), through
 * the callback its node data carries. */
async function select(viewId: string, details: Record<string, unknown>) {
  await act(async () => {
    dataOf(viewId).interactionsCallback(details, viewId);
  });
  await flush();
}

/** A Vega-Lite chart's click on *rows* (hook/useVega.ts:763-770). */
const pick = (rows: number[]) => ({
  pick: { type: VisInteractionType.POINT, data: rows, priority: 1, source: NodeType.VIS_VEGA },
});

/** An Autark view's pick on *rows* of its table (adapters/node/autkGrammarBehavior, utils/autkSelects). */
const autkPick = (rows: number[], priority: number) => ({
  type: VisInteractionType.POINT, data: rows, priority, source: NodeType.AUTK_GRAMMAR, layerRef: 'input_0',
});

/** A Simple View's click on a card (adapters/node/simpleVisBehavior.tsx, `clickRow`). */
const cardClick = (row: number) => ({
  images_click: { type: VisInteractionType.POINT, data: [row], priority: 1, source: NodeType.VIS_SIMPLE },
});

/** The rows the selections *nodeId* holds from the view *viewId* pick: what
 * *nodeId* shows of that view's selection. None when it holds no selection
 * from that view, or only an empty one. */
function picksFrom(nodeId: string, viewId: string): number[] {
  const held: any[] = dataOf(nodeId)?.interactions ?? [];
  return held
    .filter((entry) => entry?.nodeId === viewId)
    .flatMap((entry) => Object.values(entry.details ?? {}) as SelectDetail[])
    .filter((detail) => isActiveSelect(detail))
    .flatMap((detail) => detail.data as number[]);
}

/** Every selection *nodeId* holds, from any view. */
const heldBy = (nodeId: string): unknown[] => dataOf(nodeId)?.interactions ?? [];

/** Three rows, as a node hands a dataframe on inline. */
const frame = () => ({
  dataType: 'dataframe',
  data: { osm_id: [101, 102, 103], height: [10, 30, 50] },
});

/** The `interacted` flag of each row of a node's input, as a Data Pool sets them. */
const flags = (nodeId: string) => Object.values(dataOf(nodeId)?.input?.data?.interacted ?? {});

/** What onConnect says when it refuses an interaction edge between two nodes
 * that show no selection they receive, such as two Simple Views. */
const CARRIES_NOTHING =
  'Neither node shows the selections it receives, so this interaction edge would carry nothing. ' +
  'Link one to a Data Pool and feed the other from the pool.';

/** An edge as a saved dataflow holds it. */
const saved = (id: string, source: string, target: string, kind: 'data' | 'interaction') =>
  kind === 'data'
    ? { id, source, target, sourceHandle: 'out', targetHandle: 'in' }
    : { id, source, target, sourceHandle: 'in/out', targetHandle: 'in/out', type: 'Interaction' };

/** Open a dataflow's edges as loadParsedTrill does (hook/useWorkflowOperations.ts:524-545):
 * each saved edge goes through onConnect, handed the edges replayed before it
 * and skipValidation, and then the selections the flow held are reset. */
async function load(edges: ReturnType<typeof saved>[]) {
  await act(async () => {
    const soFar: unknown[] = [];
    for (const edge of edges) {
      api.onConnect(edge as unknown as Connection, api.nodes, soFar, 'flow', false, true, true);
      soFar.push(edge);
    }
    api.setInteractions(() => []);
  });
  await flush();
}

/** Rows arrive at *loader*, and the Data Pool *pool* hands them on unflagged
 * before anyone selects: it takes a selection in only once it holds its rows
 * (dataPoolBehavior.tsx:153). */
async function rowsReachThePool(loader: string, pool: string, fedByPool: string) {
  await act(async () => {
    api.applyNewOutput({ nodeId: loader, output: frame() });
  });
  await waitFor(() => expect(poolBehaviors[pool]?.outputOverride?.content).toBeTruthy());
  await waitFor(() => expect(flags(fedByPool)).toEqual(['0', '0', '0']));
}

afterEach(() => {
  resetViewSelections();
  for (const id of Object.keys(poolBehaviors)) delete poolBehaviors[id];
  jest.clearAllMocks();
});

describe('a selection goes along interaction edges', () => {
  test('a selection in view A reaches view B, linked to A by an interaction edge', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);

    await select('A', pick([1]));

    expect(picksFrom('B', 'A')).toEqual([1]);
  });

  test('a view with no interaction edge to A gets nothing', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);

    await select('A', pick([1]));

    expect(picksFrom('B', 'A')).toEqual([1]);
    expect(heldBy('C')).toEqual([]);
  });

  test('a view fed by A on a data edge alone gets nothing', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('D', VEGA));
    await draw('A', 'D', 'data');
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'D', 'data'], ['A', 'B', 'interaction']]);

    await select('A', pick([1]));

    expect(picksFrom('B', 'A')).toEqual([1]);
    expect(heldBy('D')).toEqual([]);
    // Nor rows: a chart hands its input on when it draws (hook/useVega.ts:847), not when it selects.
    expect(dataOf('D').input).toBe('');
  });

  // Issue #1329, case 4: on main the selection stopped at B, one hop.
  test("with A linked to B and B linked to C, A's selection reaches B and goes on to C, as A's", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    expectDrawn([['A', 'B', 'interaction'], ['B', 'C', 'interaction']]);

    await select('A', pick([1]));

    expect(heldBy('B')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1 }]);
    expect(heldBy('C')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1 }]);
    expect(heldBy('A')).toEqual([]);
  });
});

describe('by design, a selection also reaches views with no interaction edge', () => {
  test("a view fed by a Data Pool on a data edge, with no interaction edge of its own, gets the pool's rows with A's picks flagged", async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA), makeNode('C', VEGA));
    await draw('rows', 'pool', 'data');
    await draw('pool', 'A', 'data');
    await draw('pool', 'C', 'data');
    await draw('A', 'pool', 'interaction');
    expectDrawn([
      ['rows', 'pool', 'data'],
      ['pool', 'A', 'data'],
      ['pool', 'C', 'data'],
      ['A', 'pool', 'interaction'],
    ]);

    // The rows arrive, and the pool hands them on unflagged before anyone selects:
    // it takes a selection in only once it holds its rows (dataPoolBehavior.tsx:153).
    await act(async () => {
      api.applyNewOutput({ nodeId: 'rows', output: frame() });
    });
    await waitFor(() => expect(poolBehaviors.pool?.outputOverride?.content).toBeTruthy());
    await waitFor(() => expect(flags('C')).toEqual(['0', '0', '0']));

    await select('A', pick([1]));

    // The pool echoes the rows A picked to every node it feeds on a data edge
    // (adapters/node/dataPoolBehavior.tsx:346, providers/flow/useGraphEdits.ts:122).
    await waitFor(() => expect(flags('C')).toEqual(['0', '1', '0']));
    expect(isSelectionEcho(dataOf('C').input)).toBe(true);
    expect(selectionEchoSource(dataOf('C').input)).toBe('A');
    // Routing gave C nothing: the flags are all it has.
    expect(heldBy('C')).toEqual([]);
  });

  test("a selection tag reads A's selection with no edge between them", async () => {
    await renderFlow();
    provideViewRows('A', () => ({
      rows: objectRows([{ osm_id: 101 }, { osm_id: 102 }, { osm_id: 103 }]),
      columns: ['osm_id'],
    }));
    await addNodes(
      makeNode('A', VEGA),
      makeNode('T', PYTHON, { selections: [{ name: 'picked', node: 'A', column: 'osm_id', ids: [] }] }),
    );
    expectDrawn([]);
    // The tag's picker offers every view, linked or not (hook/useSelectionViews.ts:30-33).
    expect(selectionViewsOf(api.nodes, 'T').map((view) => view.id)).toEqual(['A']);

    await select('A', pick([1]));

    // providers/flow/useSelectionTags.ts:91-122 writes the ids into every tag on A.
    await waitFor(() => expect(dataOf('T').selections[0].ids).toEqual([102]));
    expect(heldBy('T')).toEqual([]);
  });
});

// Removing an edge or a node takes back what the edge delivered, and a new
// edge delivers the selection its ends already hold. On main, a delete left
// the other node's data.interactions as they were
// (providers/flow/useGraphEdits.ts:291-373), and routing ran only when a
// selection changed (providers/flow/useInteractions.ts:205-207).
describe('a selection follows its edges as they change', () => {
  test("removing the interaction edge between A and B clears B's selection", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);
    await select('A', pick([1]));
    expect(picksFrom('B', 'A')).toEqual([1]);

    const edgeId = api.edges[0].id;
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: edgeId }] });
    });
    await flush();
    expect(drawn()).toEqual([]);

    expect(picksFrom('B', 'A')).toEqual([]);
  });

  test("deleting A clears B's selection", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);
    await select('A', pick([1]));
    expect(picksFrom('B', 'A')).toEqual([1]);

    await act(async () => {
      canvas.deleteElements({ nodes: [{ id: 'A' }] });
    });
    await flush();
    expect(api.nodes.map((n) => n.id)).toEqual(['B']);
    expect(drawn()).toEqual([]);

    expect(picksFrom('B', 'A')).toEqual([]);
  });

  test('drawing an interaction edge from A to B after A selected gives B the current selection', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await select('A', pick([1]));
    // The flow holds A's selection when the edge is drawn.
    expect(latestViewSelection('A')).toEqual(pick([1]));
    expect(picksFrom('B', 'A')).toEqual([]);

    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);

    expect(picksFrom('B', 'A')).toEqual([1]);
  });

  test("drawing an interaction edge from A to B after B selected gives A B's selection", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await select('B', pick([2]));
    expect(picksFrom('A', 'B')).toEqual([]);

    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);

    expect(picksFrom('A', 'B')).toEqual([2]);
  });

  test("an edge drawn from A after A, then C, selected gives B A's selection", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await select('A', pick([1]));
    // C selected last, so A's is no longer the newest selection the flow holds.
    await select('C', pick([2]));

    await draw('A', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction']]);

    expect(picksFrom('B', 'A')).toEqual([1]);
    expect(picksFrom('B', 'C')).toEqual([]);
  });

  test('guard: a dataflow opened after a selection was made gets nothing from it', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await select('A', pick([1]));

    await load([saved('link', 'A', 'B', 'interaction')]);
    expectDrawn([['A', 'B', 'interaction']]);

    expect(picksFrom('B', 'A')).toEqual([]);
  });

  test("removing the interaction edge between a chart and a Data Pool takes the chart's picks out of the rows the pool feeds", async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA), makeNode('C', VEGA));
    await draw('rows', 'pool', 'data');
    await draw('pool', 'A', 'data');
    await draw('pool', 'C', 'data');
    await draw('A', 'pool', 'interaction');
    await rowsReachThePool('rows', 'pool', 'C');
    await select('A', pick([1]));
    await waitFor(() => expect(flags('C')).toEqual(['0', '1', '0']));

    const link = api.edges.find((e) => e.sourceHandle === 'in/out')!.id;
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: link }] });
    });
    await flush();
    expect(drawn()).toEqual([['rows', 'pool', 'data'], ['pool', 'A', 'data'], ['pool', 'C', 'data']]);

    await waitFor(() => expect(flags('C')).toEqual(['0', '0', '0']));
  });
});

// Issue #1329, case 4: along a chain of views the selection follows the
// chain's edges as they change, as it follows one edge's.
describe('a selection along a chain of views follows its edges as they change', () => {
  test("deleting the edge from A to B takes A's selection back from C too", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    expectDrawn([['A', 'B', 'interaction'], ['B', 'C', 'interaction']]);
    await select('A', pick([1]));
    expect(picksFrom('C', 'A')).toEqual([1]);

    const ab = api.edges.find((e) => e.source === 'A')!.id;
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: ab }] });
    });
    await flush();
    expect(drawn()).toEqual([['B', 'C', 'interaction']]);

    expect(picksFrom('B', 'A')).toEqual([]);
    expect(picksFrom('C', 'A')).toEqual([]);
  });

  test("drawing the edge from B to C after A selected hands C A's selection", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await draw('A', 'B', 'interaction');
    await select('A', pick([1]));
    expect(picksFrom('B', 'A')).toEqual([1]);
    expect(heldBy('C')).toEqual([]);

    await draw('B', 'C', 'interaction');
    expectDrawn([['A', 'B', 'interaction'], ['B', 'C', 'interaction']]);

    expect(heldBy('C')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1 }]);
    expect(picksFrom('B', 'A')).toEqual([1]);
  });

  test('guard: a Data Pool between A and C takes A\'s selection and passes none of it on to C', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('pool', POOL), makeNode('C', VEGA));
    await draw('A', 'pool', 'interaction');
    await draw('pool', 'C', 'interaction');
    expectDrawn([['A', 'pool', 'interaction'], ['pool', 'C', 'interaction']]);

    await select('A', pick([1]));

    expect(heldBy('pool')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1 }]);
    expect(heldBy('C')).toEqual([]);
  });
});

describe('Simple Views', () => {
  // A Simple View marks only the rows whose `interacted` flag a Data Pool set
  // (adapters/node/simpleVisBehavior.tsx, `interacted`); it never reads data.interactions.
  test("a Simple View linked to a chart sends its clicks to the chart, and none of the Simple View's rows is flagged", async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('S', SIMPLE), makeNode('A', VEGA));
    await draw('rows', 'S', 'data');
    await draw('rows', 'A', 'data');
    await draw('S', 'A', 'interaction');
    expectDrawn([['rows', 'S', 'data'], ['rows', 'A', 'data'], ['S', 'A', 'interaction']]);
    await act(async () => {
      api.applyNewOutput({ nodeId: 'rows', output: frame() });
    });
    await flush();
    expect(dataOf('S').input).toEqual(frame());

    await select('S', cardClick(1));
    expect(picksFrom('A', 'S')).toEqual([1]);

    await select('A', pick([2]));
    expect(dataOf('S').input).toEqual(frame());
  });

  // What a Simple View's player has played is a select of the view
  // (utils/playerSelection), sent over the edges drawn from it as an
  // interaction edge is drawn from any view.
  test("a Simple View's player reaches the chart and the map it is linked to as the range it has played", async () => {
    await renderFlow();
    await addNodes(makeNode('S', SIMPLE), makeNode('A', VEGA), makeNode('M', AUTARK));
    await draw('S', 'A', 'interaction');
    await draw('S', 'M', 'interaction');
    expectDrawn([['S', 'A', 'interaction'], ['S', 'M', 'interaction']]);

    const played = latestSelect(cardClick(0), PLAYER_SELECT, playerSelect(playedRange({}, 4.5)));
    await select('S', played);

    expect(heldBy('A')).toEqual([{ nodeId: 'S', details: played, priority: 1 }]);
    expect(heldBy('M')).toEqual([{ nodeId: 'S', details: played, priority: 1 }]);
    expect((played as any)[PLAYER_SELECT].data).toEqual({ t_s: [0, 4.5] });
  });

  // Example 31 (docs/examples/31-sideseeing-objects-along-a-walk.json) links
  // its Simple View to its map and to its swimlane. A Simple View shows no
  // selection it receives, so a chain stops there (registry/interactionRoles
  // `showsReceivedSelections`): a pick in one view, or the other's empty
  // report when it draws again, reaches the Simple View and goes no further.
  test("a chain stops at a Simple View: a chart's pick reaches it and not the chart beyond it, and that chart's empty report leaves the first chart the range played", async () => {
    await renderFlow();
    await addNodes(makeNode('S', SIMPLE), makeNode('M', VEGA), makeNode('W', VEGA));
    await draw('S', 'M', 'interaction');
    await draw('S', 'W', 'interaction');
    expectDrawn([['S', 'M', 'interaction'], ['S', 'W', 'interaction']]);
    const played = latestSelect(cardClick(0), PLAYER_SELECT, playerSelect(playedRange({}, 4.5)));
    await select('S', played);
    expect(heldBy('M')).toEqual([{ nodeId: 'S', details: played, priority: 1 }]);
    expect(heldBy('W')).toEqual([{ nodeId: 'S', details: played, priority: 1 }]);

    await select('M', pick([1]));

    expect(heldBy('S')).toEqual([{ nodeId: 'M', details: pick([1]), priority: 1 }]);
    expect(heldBy('W')).toEqual([{ nodeId: 'S', details: played, priority: 1 }]);

    // W draws again, and reports its select empty (hook/useVega.ts:1133-1140).
    const drawnAgain = { pick: { type: VisInteractionType.UNDETERMINED, data: [], source: NodeType.VIS_VEGA } };
    await select('W', drawnAgain);

    expect(heldBy('S')).toEqual([{ nodeId: 'W', details: drawnAgain, priority: 1 }]);
    expect(heldBy('M')).toEqual([{ nodeId: 'S', details: played, priority: 1 }]);
  });

  test('an interaction edge between two Simple Views is refused, saying why', async () => {
    await renderFlow();
    await addNodes(makeNode('S1', SIMPLE), makeNode('S2', SIMPLE));

    await draw('S1', 'S2', 'interaction');

    expect(drawn()).toEqual([]);
    expect(mockShowToast).toHaveBeenCalledWith(CARRIES_NOTHING, 'warning');
  });

  test('guard: a saved interaction edge between two Simple Views still opens, with no message', async () => {
    await renderFlow();
    await addNodes(makeNode('S1', SIMPLE), makeNode('S2', SIMPLE));

    await load([saved('link', 'S1', 'S2', 'interaction')]);

    expectDrawn([['S1', 'S2', 'interaction']]);
  });
});

// A data edge from a Data Pool into a chart linked to it is no cycle: an
// interaction edge carries selections, never data. On main the cycle check
// followed interaction edges too (providers/flow/useConnect.ts:86-88).
describe('a data edge from a pool into a chart linked to it', () => {
  test('a chart linked to a pool, then fed by it, keeps both edges', async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA));
    await draw('rows', 'pool', 'data');
    await draw('A', 'pool', 'interaction');

    await draw('pool', 'A', 'data');

    expectDrawn([['rows', 'pool', 'data'], ['A', 'pool', 'interaction'], ['pool', 'A', 'data']]);
  });

  test('guard: so does a chart whose interaction edge was drawn from the pool', async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA));
    await draw('rows', 'pool', 'data');
    await draw('pool', 'A', 'interaction');

    await draw('pool', 'A', 'data');

    expectDrawn([['rows', 'pool', 'data'], ['pool', 'A', 'interaction'], ['pool', 'A', 'data']]);
  });

  test('a saved dataflow that lists the interaction edge first keeps its data edge when it is opened', async () => {
    await renderFlow();
    await addNodes(makeNode('rows', LOADER), makeNode('pool', POOL), makeNode('A', VEGA));

    await load([
      saved('link', 'A', 'pool', 'interaction'),
      saved('feed', 'rows', 'pool', 'data'),
      saved('back', 'pool', 'A', 'data'),
    ]);

    expectDrawn([['A', 'pool', 'interaction'], ['rows', 'pool', 'data'], ['pool', 'A', 'data']]);
  });

  test('guard: a data edge that closes a loop of data edges is still refused', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'B', 'data');

    await draw('B', 'A', 'data');

    expect(drawn()).toEqual([['A', 'B', 'data']]);
    expect(mockShowToast).toHaveBeenCalledWith('Cycles are not allowed in the dataflow', 'warning');
  });
});

/**
 * A view of an Autark node has an interaction handle of its own,
 * `in/out@<id>`, beside the node's `in/out` (contracts/interactionEdges.ts).
 * An edge from it is an interaction edge, opened from a saved dataflow or
 * drawn, and two interaction edges between the same two nodes are two edges:
 * removing one leaves the selection the other still carries.
 */
describe('interaction edges that name a view', () => {
  /** The edge from the view *view* of *source* to *target*'s own handle, as a dataflow saves it. */
  const fromView = (id: string, source: string, view: string, target: string) => ({
    id, source, target, sourceHandle: `in/out@${view}`, targetHandle: 'in/out', type: 'Interaction',
  });

  test('a saved edge from a view opens as an interaction edge on the handles it names, and carries a selection', async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));

    await load([fromView('link', 'M', 'heights', 'B')]);

    expect(api.edges.map((e) => [e.id, e.sourceHandle, e.targetHandle, e.type])).toEqual([
      ['link', 'in/out@heights', 'in/out', 'BIDIRECTIONAL_EDGE'],
    ]);
    expect(mockShowToast).not.toHaveBeenCalled();
    // The view's own select, which its edge carries.
    await select('M', { 'autk_selection@heights': autkPick([1], 1) });
    expect(picksFrom('B', 'M')).toEqual([1]);
  });

  test('drawn from a view, an edge to a chart is an interaction edge, not a data edge into an input', async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));

    await act(async () => {
      api.onConnect({ source: 'M', target: 'B', sourceHandle: 'in/out@heights', targetHandle: 'in/out' } as Connection);
    });
    await flush();

    expect(api.edges.map((e) => [e.sourceHandle, e.targetHandle, e.type])).toEqual([
      ['in/out@heights', 'in/out', 'BIDIRECTIONAL_EDGE'],
    ]);
    expect(mockShowToast).not.toHaveBeenCalled();
  });

  // Both edges carry the view heights' select: the node's own handle sends
  // every view's, and the view's handle sends that view's alone.
  test('two interaction edges between the same two nodes carry one selection, and removing one takes nothing back', async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([saved('own', 'M', 'B', 'interaction'), fromView('view', 'M', 'heights', 'B')]);

    await select('M', { 'autk_selection@heights': autkPick([1], 1) });
    expect(heldBy('B')).toHaveLength(1);
    expect(picksFrom('B', 'M')).toEqual([1]);

    // The view's edge still links the two nodes.
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: 'own' }] });
    });
    await flush();
    expect(api.edges.map((e) => e.id)).toEqual(['view']);
    expect(picksFrom('B', 'M')).toEqual([1]);

    // With no edge left between them, the selection goes.
    await act(async () => {
      canvas.deleteElements({ edges: [{ id: 'view' }] });
    });
    await flush();
    expect(api.edges).toEqual([]);
    expect(picksFrom('B', 'M')).toEqual([]);
  });
});

/**
 * An edge on a view's dot routes that view's selection alone
 * (providers/flow/interactionRoutes): out of the view, only its select goes,
 * at priority 1; into it, the selection is delivered to that view, which the
 * delivery names (`toView`). A node's own dot carries every view's selects,
 * out and in, so an edge between two nodes' own dots works as before.
 */
describe('routing per view', () => {
  /** An interaction edge as a saved dataflow holds it, a view's handle at an end that names one. */
  const link = (id: string, source: string, sourceView: string | null, target: string, targetView: string | null) => ({
    id,
    source,
    target,
    sourceHandle: sourceView === null ? 'in/out' : `in/out@${sourceView}`,
    targetHandle: targetView === null ? 'in/out' : `in/out@${targetView}`,
    type: 'Interaction',
  });
  /** What a node of a map `city` and a plot `heights` sends: a pick on the map, then a brush on the plot. */
  const BOTH = { 'autk_selection@city': autkPick([2], 0), 'autk_selection@heights': autkPick([0, 1], 1) };
  const CITY = { nodeId: 'M', details: { 'autk_selection@city': autkPick([2], 1) }, priority: 1, fromView: 'city' };
  const HEIGHTS = { nodeId: 'M', details: { 'autk_selection@heights': autkPick([0, 1], 1) }, priority: 1, fromView: 'heights' };

  test("an edge from a view's dot sends that view's select alone, at priority 1 though another view's is newer", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([link('link', 'M', 'city', 'B', null)]);

    await select('M', BOTH);

    expect(heldBy('B')).toEqual([CITY]);
    expect(mockShowToast).not.toHaveBeenCalled();
  });

  test("an edge from a view's dot sends nothing while that view holds no select", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([link('link', 'M', 'city', 'B', null)]);

    await select('M', { 'autk_selection@heights': autkPick([0, 1], 1) });

    expect(heldBy('B')).toEqual([]);
  });

  test("an edge into a view's dot delivers to that view alone, which the delivery names", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('M', AUTARK));
    await load([link('link', 'A', null, 'M', 'heights')]);

    await select('A', pick([1]));

    expect(heldBy('M')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1, toView: 'heights' }]);
  });

  test("an edge between two nodes' own dots carries every view's selects to the whole node, as before", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([saved('link', 'M', 'B', 'interaction')]);

    await select('M', BOTH);

    expect(heldBy('B')).toEqual([{ nodeId: 'M', details: BOTH, priority: 1 }]);
  });

  // B, a chart, lights the newest selection that reaches it: the view
  // heights' brush, made after the map's pick.
  test("two edges from two views of one node each carry their own view's select, the chart lights the newer, and removing the other's edge leaves it", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([link('city', 'M', 'city', 'B', null), link('heights', 'M', 'heights', 'B', null)]);
    await select('M', BOTH);
    expect(heldBy('B')).toEqual([HEIGHTS]);
    expect(lit('B')).toBe('[0,1]');

    await act(async () => {
      canvas.deleteElements({ edges: [{ id: 'city' }] });
    });
    await flush();

    expect(api.edges.map((e) => e.id)).toEqual(['heights']);
    expect(heldBy('B')).toEqual([HEIGHTS]);
    expect(lit('B')).toBe('[0,1]');
  });

  test("two edges from two views of one node: removing the newer view's edge lights the older view's select, which its edge still carries", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([link('city', 'M', 'city', 'B', null), link('heights', 'M', 'heights', 'B', null)]);
    await select('M', BOTH);
    expect(heldBy('B')).toEqual([HEIGHTS]);

    await act(async () => {
      canvas.deleteElements({ edges: [{ id: 'heights' }] });
    });
    await flush();

    expect(api.edges.map((e) => e.id)).toEqual(['city']);
    expect(heldBy('B')).toEqual([CITY]);
    expect(lit('B')).toBe('[2]');
  });

  test("an edge drawn into a view's dot after a selection hands that view the selection already made", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('M', AUTARK));
    await select('A', pick([1]));

    await act(async () => {
      api.onConnect({ source: 'A', target: 'M', sourceHandle: 'in/out', targetHandle: 'in/out@heights' } as Connection);
    });
    await flush();

    expect(api.edges.map((e) => [e.sourceHandle, e.targetHandle])).toEqual([['in/out', 'in/out@heights']]);
    expect(mockShowToast).not.toHaveBeenCalled();
    expect(heldBy('M')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1, toView: 'heights' }]);
  });

  test("an edge drawn into a second view of a node already linked hands that view the selection too", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('M', AUTARK));
    await load([link('city', 'A', null, 'M', 'city')]);
    await select('A', pick([1]));
    expect(heldBy('M')).toEqual([{ nodeId: 'A', details: pick([1]), priority: 1, toView: 'city' }]);

    await act(async () => {
      api.onConnect({ source: 'A', target: 'M', sourceHandle: 'in/out', targetHandle: 'in/out@heights' } as Connection);
    });
    await flush();

    expect(heldBy('M')).toEqual([
      { nodeId: 'A', details: pick([1]), priority: 1, toView: 'city' },
      { nodeId: 'A', details: pick([1]), priority: 1, toView: 'heights' },
    ]);
  });
});

/** A Vega-Lite chart's select reported empty, as every compile of a chart but a relabel reports it (hook/useVega.ts:1131-1140). */
const emptied = () => ({
  pick: { type: VisInteractionType.UNDETERMINED, data: [], source: NodeType.VIS_VEGA },
});

/** The selection *details* made in the node *nodeId*, as a node linked to it on its own dot holds it. */
const delivered = (nodeId: string, details: Record<string, unknown>) => ({ nodeId, details, priority: 1 });

/** Each node *held* names holds exactly the selections it names, in that order. */
function expectHeld(held: Record<string, unknown[]>) {
  expect(Object.fromEntries(Object.keys(held).map((id) => [id, heldBy(id)]))).toEqual(held);
}

/** The charts *ids* draw for the first time, in that order: each reports its select empty. */
async function drawFirst(...ids: string[]) {
  for (const id of ids) await select(id, emptied());
}

/** The interaction edge between *a* and *b* deleted, as the Delete key deletes it. */
async function unlink(a: string, b: string) {
  const link = api.edges.find((e) => (e.source === a && e.target === b) || (e.source === b && e.target === a))!.id;
  await act(async () => {
    canvas.deleteElements({ edges: [{ id: link }] });
  });
  await flush();
}

/** An interaction edge drawn between *source* and *target*, each end on its node's own dot, or on the dot of its view *sourceView* or *targetView*. */
async function connect(source: string, target: string, sourceView: string | null, targetView: string | null) {
  await act(async () => {
    api.onConnect({
      source,
      target,
      sourceHandle: sourceView === null ? 'in/out' : `in/out@${sourceView}`,
      targetHandle: targetView === null ? 'in/out' : `in/out@${targetView}`,
    } as Connection);
  });
  await flush();
}

/** Several views report in one event, with no render between their reports. */
async function selectTogether(...reports: Array<[string, Record<string, unknown>]>) {
  await act(async () => {
    for (const [viewId, details] of reports) dataOf(viewId).interactionsCallback(details, viewId);
  });
  await flush();
}

/** A chart's selection put back from its tags after it draws again (#884), marked as the draw's (utils/references/selectionTags `DRAWN_AGAIN`). */
const putBack = (rows: number[]) => ({
  pick: { type: VisInteractionType.POINT, data: rows, priority: 1, source: NodeType.VIS_VEGA, drawnAgain: true },
});

/** An Autark document of the views *ids*, a map, then plots: each with its id and dot, or for a null with neither, which a reader names by its pane (`plot:1`). */
const viewsDocument = (...ids: Array<string | null>) => JSON.stringify({
  map: [{ ...(ids[0] === null ? {} : { id: ids[0] }), layerRefs: [{ dataRef: 'input_0', isPick: true }] }],
  plot: ids.slice(1).map((id) => ({ ...(id === null ? {} : { id }), dataRef: 'input_0' })),
});

/** What an Autark node of views sends: each view's select it holds (its rows, or null when it holds none), the one made in *now* at priority 1 (utils/autkSelects). */
const autkSends = (now: string, selects: Record<string, number[] | null>) => Object.fromEntries(
  Object.entries(selects).map(([view, rows]) => [
    `autk_selection@${view}`,
    rows === null
      ? { ...autkPick([], view === now ? 1 : 0), type: VisInteractionType.UNDETERMINED }
      : autkPick(rows, view === now ? 1 : 0),
  ]),
);

/** What an Autark node of views sends as it draws again: the select of each view *views* names, which held a selection, told empty at priority 1; the node then forgets them, so its next pick sends none of them (adapters/node/autkGrammarBehavior.tsx:2196-2218). */
const autkRedrawn = (...views: string[]) => Object.fromEntries(views.map((view) => [
  `autk_selection@${view}`, { ...autkPick([], 1), type: VisInteractionType.UNDETERMINED },
]));

/** A Vega-Lite chart's click on no mark, which clears its pick: the select told empty at priority 1, of the type it held (hook/useVega.ts:1020-1053). */
const clickCleared = () => ({
  pick: { type: VisInteractionType.POINT, data: [], priority: 1, source: NodeType.VIS_VEGA },
});

/** Ten rows, as a chart matches a selection against the rows it draws: a pick names them by their positions, a Map Editor node's by their `osm_id`, each row's position. */
const TEN_ROWS = objectRows(Array.from({ length: 10 }, (_, osm_id) => ({ osm_id })));

/** The rows the selections *held* light, as a chart matches them (hook/useVega `matchSelections`: the last at priority 1). */
const rowsLit = (held: readonly unknown[]): number[] =>
  [...new Set(matchSelections(held as IncomingSelection[], TEN_ROWS))].sort((a, b) => a - b);

/**
 * What *nodeId* lights, by view, as its reader reads what it holds: a chart,
 * a Simple View, a Map Editor node or an Autark node of one view, every
 * selection it holds (`rowsLit`), under `''`; an Autark node of several
 * views, for each view by its id, else by its pane (`plot:1`), the selections
 * that reach that view alone when any does, one that picks nothing among
 * them, else those that reach the whole node (adapters/node/autkViews
 * `receivedByView`, autkGrammarBehavior `syncHighlights`).
 */
function litByView(nodeId: string): Map<string, number[]> {
  const data = dataOf(nodeId);
  const held: IInteraction[] = data?.interactions ?? [];
  const panes = (data?.nodeType === AUTARK ? documentViews(data?.defaultCode) : null) ?? [];
  if (panes.length < 2) return new Map([['', rowsLit(held)]]);
  const { whole, byView } = receivedByView(held, panes as unknown as ViewPanes);
  return new Map(panes.map((pane): [string, number[]] => [
    pane.id ?? `${pane.kind}:${pane.index}`,
    rowsLit(byView.get(`${pane.kind}:${pane.index}`) ?? whole),
  ]));
}

/** What *nodeId* lights, as text: `[1,2]`, or `dark` for no row; view by view for an Autark node of several views, `u:[1] v:dark`. */
function lit(nodeId: string): string {
  const byView = litByView(nodeId);
  return litText(byView.has('') ? [] : [...byView.keys()], (view) => byView.get(view) ?? []);
}

/** Each node *expected* names lights what it says (`lit`). */
function expectLit(expected: Record<string, string>) {
  expect(Object.fromEntries(Object.keys(expected).map((id) => [id, lit(id)]))).toEqual(expected);
}

/**
 * Issue #1329, case 4: a view lights the newest selection that reaches it. A
 * selection made or cleared replaces what the views linked straight to its
 * view lit, as on main. Further along a chain, a cleared selection or a chart
 * that draws again takes back only its own, so the view lights the newest
 * selection that still reaches it. When the edges change, each view lights
 * the newest selection that reaches it over the edges as they are, so it
 * falls back to an older one that still reaches it. Each test checks what
 * each node holds, and what each view lights through its reader (`lit`).
 */
describe('a view lights the latest selection that reaches it', () => {
  test("a chart drawn again two links from a pick leaves the pick there: U keeps M's pick when L, linked to M, draws again", async () => {
    await renderFlow();
    await addNodes(makeNode('U', VEGA), makeNode('M', VEGA), makeNode('L', VEGA));
    await draw('U', 'M', 'interaction');
    await draw('M', 'L', 'interaction');
    expectDrawn([['U', 'M', 'interaction'], ['M', 'L', 'interaction']]);
    await drawFirst('U', 'M', 'L');
    expectHeld({ U: [delivered('M', emptied())], M: [delivered('L', emptied())], L: [delivered('M', emptied())] });

    await select('M', pick([2]));
    expectHeld({ U: [delivered('M', pick([2]))], M: [delivered('L', emptied())], L: [delivered('M', pick([2]))] });
    expectLit({ U: '[2]', M: 'dark', L: '[2]' });

    // L draws again, and reports its select empty. Before, that went on from M to U.
    await select('L', emptied());
    expectHeld({ U: [delivered('M', pick([2]))], M: [delivered('L', emptied())], L: [delivered('M', pick([2]))] });
    expectLit({ U: '[2]', M: 'dark', L: '[2]' });
  });

  test("a new chart's first draw leaves the pick of the chart beyond its neighbour: A keeps B's pick when X, linked to B, draws", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'B', 'interaction');
    await drawFirst('A', 'B');
    expectHeld({ A: [delivered('B', emptied())], B: [delivered('A', emptied())] });
    await select('A', pick([1]));
    expectHeld({ A: [delivered('B', emptied())], B: [delivered('A', pick([1]))] });
    await select('B', pick([2]));
    expectHeld({ A: [delivered('B', pick([2]))], B: [delivered('A', pick([1]))] });

    await addNodes(makeNode('X', VEGA));
    await draw('X', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction'], ['X', 'B', 'interaction']]);
    // X holds the newest pick that reaches it, B's.
    expectHeld({
      A: [delivered('B', pick([2]))],
      B: [delivered('A', pick([1]))],
      X: [delivered('B', pick([2]))],
    });
    expectLit({ A: '[2]', B: '[1]', X: '[2]' });

    // X's first draw reports its select empty. Before, that went on from B to A.
    await select('X', emptied());
    expectHeld({
      A: [delivered('B', pick([2]))],
      B: [delivered('X', emptied())],
      X: [delivered('B', pick([2]))],
    });
    expectLit({ A: '[2]', B: 'dark', X: '[2]' });
  });

  test("deleting an edge of a chain leaves a view the older pick that still reaches it: B lights A's pick once B-C goes", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA), makeNode('D', VEGA));
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await draw('C', 'D', 'interaction');
    await select('A', pick([1]));
    expectHeld({ A: [], B: [delivered('A', pick([1]))], C: [delivered('A', pick([1]))], D: [delivered('A', pick([1]))] });
    await select('D', pick([4]));
    // D's pick is newer than A's and reaches B along the chain, so B lights it.
    expectHeld({
      A: [delivered('D', pick([4]))],
      B: [delivered('D', pick([4]))],
      C: [delivered('D', pick([4]))],
      D: [delivered('A', pick([1]))],
    });
    expectLit({ A: '[4]', B: '[4]', C: '[4]', D: '[1]' });

    await unlink('B', 'C');
    expectDrawn([['A', 'B', 'interaction'], ['C', 'D', 'interaction']]);
    expectHeld({ A: [], B: [delivered('A', pick([1]))], C: [delivered('D', pick([4]))], D: [] });
    expectLit({ A: 'dark', B: '[1]', C: '[4]', D: 'dark' });
  });

  test("a chart linked after two picks lights the newer one, whichever chart drew first: X lights B's pick", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA));
    await draw('A', 'B', 'interaction');
    // B draws first.
    await drawFirst('B', 'A');
    expectHeld({ A: [delivered('B', emptied())], B: [delivered('A', emptied())] });
    await select('A', pick([1]));
    expectHeld({ A: [delivered('B', emptied())], B: [delivered('A', pick([1]))] });
    await select('B', pick([2]));
    expectHeld({ A: [delivered('B', pick([2]))], B: [delivered('A', pick([1]))] });
    await addNodes(makeNode('X', VEGA));
    await drawFirst('X');
    expectHeld({ A: [delivered('B', pick([2]))], B: [delivered('A', pick([1]))], X: [] });

    await draw('X', 'B', 'interaction');
    expectDrawn([['A', 'B', 'interaction'], ['X', 'B', 'interaction']]);
    // The newest pick that reaches X.
    expectHeld({
      A: [delivered('B', pick([2]))],
      B: [delivered('A', pick([1]))],
      X: [delivered('B', pick([2]))],
    });
    expectLit({ A: '[2]', B: '[1]', X: '[2]' });
  });

  test("linking two linked pairs leaves each view the newest pick that reaches it: C keeps D's pick when B is linked to C", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA), makeNode('D', VEGA));
    await draw('A', 'B', 'interaction');
    await draw('C', 'D', 'interaction');
    await select('A', pick([1]));
    expectHeld({ A: [], B: [delivered('A', pick([1]))], C: [], D: [] });
    await select('D', pick([4]));
    expectHeld({ A: [], B: [delivered('A', pick([1]))], C: [delivered('D', pick([4]))], D: [] });

    await draw('B', 'C', 'interaction');
    expectDrawn([['A', 'B', 'interaction'], ['C', 'D', 'interaction'], ['B', 'C', 'interaction']]);
    expectHeld({
      A: [delivered('D', pick([4]))],
      B: [delivered('D', pick([4]))],
      C: [delivered('D', pick([4]))],
      D: [delivered('A', pick([1]))],
    });
    expectLit({ A: '[4]', B: '[4]', C: '[4]', D: '[1]' });
  });

  // On main, B was left dark.
  test("deleting the edge to the chart that picked last lights the older pick that still reaches the view between them: B lights A's", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await select('A', pick([1]));
    expectHeld({ A: [], B: [delivered('A', pick([1]))], C: [delivered('A', pick([1]))] });
    await select('C', pick([3]));
    expectHeld({ A: [delivered('C', pick([3]))], B: [delivered('C', pick([3]))], C: [delivered('A', pick([1]))] });
    expectLit({ A: '[3]', B: '[3]', C: '[1]' });

    await unlink('B', 'C');
    expectDrawn([['A', 'B', 'interaction']]);
    expectHeld({ A: [], B: [delivered('A', pick([1]))], C: [] });
    expectLit({ A: 'dark', B: '[1]', C: 'dark' });
  });
});

/**
 * Issue #1329, case 4: the cases of the fourth and fifth reviews, each checked
 * by what each view lights through its reader (`lit`), the rows a chart's
 * matchSelections picks, and for each view of an Autark node what autkViews
 * `receivedByView` hands it: its own selections when it has any, else the
 * whole node's. The rule: a view lights the newest selection that reaches
 * it. Each chart draws first, which reports its select empty, and each edge
 * is drawn in a render of its own, unless a test says otherwise. An Autark
 * node here has two views, u (a map) and v (a plot), each with its dot,
 * unless a test gives it a view with no id.
 */
describe('a view lights the newest selection that reaches it, view by view', () => {
  /** An Autark node of the views u and v. */
  const autark = (id: string) => makeNode(id, AUTARK, { defaultCode: viewsDocument('u', 'v') });

  test("a pick a chart puts back after a run is no new pick: B lights D's newer pick again once A's is put back", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA), makeNode('D', VEGA));
    await drawFirst('A', 'B', 'C', 'D');
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await draw('C', 'D', 'interaction');
    await select('A', pick([1]));
    await select('D', pick([4]));
    expectLit({ A: '[4]', B: '[4]', C: '[4]', D: '[1]' });

    // A runs again: its compile reports its select empty, which takes A's pick back.
    await select('A', emptied());
    expectLit({ A: '[4]', B: 'dark', C: '[4]', D: 'dark' });

    // Its selection tag puts the pick back, as old as it was.
    await select('A', putBack([1]));
    expectLit({ A: '[4]', B: '[4]', C: '[4]', D: '[1]' });
  });

  test("a pick put back after a run leaves the views both picks reach the newer one: B and C keep D's pick", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA), makeNode('D', VEGA));
    await drawFirst('A', 'B', 'C', 'D');
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await draw('D', 'C', 'interaction');
    await select('A', pick([1]));
    await select('D', pick([4]));
    expectLit({ B: '[4]', C: '[4]' });

    await select('A', emptied());
    await select('A', putBack([1]));
    expectLit({ B: '[4]', C: '[4]' });
  });

  test('two charts that report in one render are both routed: B and C go dark when A draws again in the same render as Z', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA), makeNode('Z', VEGA));
    await drawFirst('A', 'B', 'C', 'Z');
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await select('A', pick([1]));
    await select('C', pick([3]));
    expectLit({ A: '[3]', B: '[3]', C: '[1]' });

    await selectTogether(['A', emptied()], ['Z', emptied()]);
    expectLit({ A: '[3]', B: 'dark', C: 'dark' });
  });

  test('a chart drawn again in one render with another still darkens the view linked straight to it: B goes dark', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('Z', VEGA));
    await drawFirst('A', 'B', 'Z');
    await draw('A', 'B', 'interaction');
    await select('A', pick([1]));
    expectLit({ B: '[1]' });

    await selectTogether(['A', emptied()], ['Z', emptied()]);
    expectLit({ B: 'dark' });
  });

  test("two picks made in one render each reach their views: D lights A's pick, B and C D's newer one", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA), makeNode('D', VEGA));
    await drawFirst('A', 'B', 'C', 'D');
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await draw('D', 'C', 'interaction');

    await selectTogether(['A', pick([1])], ['D', pick([4])]);
    expectLit({ A: '[4]', B: '[4]', C: '[4]', D: '[1]' });
  });

  test("a selection cleared replaces what it lit view by view: N's view v keeps S2's pick when S1, linked to view u, draws again", async () => {
    await renderFlow();
    await addNodes(makeNode('S1', VEGA), makeNode('S2', VEGA), autark('N'));
    await drawFirst('S1', 'S2');
    await connect('S1', 'N', null, 'u');
    await connect('S2', 'N', null, 'v');
    await select('S1', pick([1]));
    await select('S2', pick([2]));
    expectLit({ N: 'u:[1] v:[2]' });

    await select('S1', emptied());
    expectLit({ N: 'u:dark v:[2]' });
  });

  test("a selection cleared replaces what it lit view by view, a chain into the other view too: N's view v keeps S2's pick through M", async () => {
    await renderFlow();
    await addNodes(makeNode('S1', VEGA), makeNode('S2', VEGA), makeNode('M', VEGA), autark('N'));
    await drawFirst('S1', 'S2', 'M');
    await connect('S1', 'N', null, 'u');
    await draw('S2', 'M', 'interaction');
    await connect('M', 'N', null, 'v');
    await select('S1', pick([1]));
    await select('S2', pick([2]));
    expectLit({ N: 'u:[1] v:[2]' });

    await select('S1', emptied());
    expectLit({ N: 'u:dark v:[2]' });

    await select('S1', pick([5]));
    await select('S2', emptied());
    expectLit({ N: 'u:[5] v:dark' });
  });

  test("a view lights one selection, the newest of those to its whole node and to it: N's view u lights S2's pick alone", async () => {
    await renderFlow();
    await addNodes(makeNode('S1', VEGA), makeNode('S2', VEGA), makeNode('M', VEGA), autark('N'));
    await drawFirst('S1', 'S2', 'M');
    await draw('S1', 'N', 'interaction');
    await draw('S2', 'M', 'interaction');
    await connect('M', 'N', null, 'u');
    await select('S1', pick([1]));
    expectLit({ N: 'u:[1] v:[1]' });

    await select('S2', pick([2]));
    expectLit({ N: 'u:[2] v:[1]' });
  });

  test("an edge into a view's dot hands it an older pick, which the newer pick to the whole node outlights: N's view u keeps S1's", async () => {
    await renderFlow();
    await addNodes(makeNode('S1', VEGA), makeNode('S2', VEGA), autark('N'));
    await drawFirst('S1', 'S2');
    await draw('S1', 'N', 'interaction');
    await select('S2', pick([2]));
    await select('S1', pick([1]));
    expectLit({ N: 'u:[1] v:[1]' });

    await connect('S2', 'N', null, 'u');
    expectLit({ N: 'u:[1] v:[1]' });
  });

  // On main, C kept D's pick.
  test("a pick made again is a new pick: B and C light A's pick again when A picks the same rows after D's pick", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA), makeNode('D', VEGA));
    await drawFirst('A', 'B', 'C', 'D');
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await draw('D', 'C', 'interaction');
    await select('A', pick([1]));
    await select('D', pick([4]));
    expectLit({ B: '[4]', C: '[4]' });

    await select('A', pick([1]));
    expectLit({ B: '[1]', C: '[1]' });
  });

  // On main, C lit E's older pick once E was linked to it.
  test("a pick made again keeps its place when an edge brings an older one: B, C and E light A's pick again once E is linked to C", async () => {
    await renderFlow();
    await addNodes(makeNode('E', VEGA), makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA), makeNode('D', VEGA));
    await drawFirst('E', 'A', 'B', 'C', 'D');
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await draw('D', 'C', 'interaction');
    await select('E', pick([9]));
    await select('A', pick([1]));
    await select('D', pick([4]));
    await select('A', pick([1]));
    expectLit({ B: '[1]', C: '[1]' });

    await draw('E', 'C', 'interaction');
    expectLit({ E: '[1]', B: '[1]', C: '[1]' });
  });

  test("a pick made again is a new selection, so a node that reads its selections as they change reads it again: the Map Editor picks the map's feature again after its Escape", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('E', EDITOR));
    await load([saved('link', 'M', 'E', 'interaction')]);
    const mapPick = { autk_selection: autkPick([0], 1) };
    await select('M', mapPick);
    expect(heldBy('E')).toEqual([delivered('M', mapPick)]);

    // E sends the map its pick, then Escape clears it there (components/editFeatures/LayerWorkbench.tsx:385-394, EditFeaturesBody.tsx:284-294).
    await select('E', editSelection([0], 'osm_id', 'input_0', NodeType.EDIT_FEATURES));
    await select('E', editSelection([], 'osm_id', 'input_0', NodeType.EDIT_FEATURES));
    const before = heldBy('E');
    expect(before).toEqual([delivered('M', mapPick)]);

    // The same feature picked on the map again: E holds the same selection in
    // a new list, so its effect on the list (LayerWorkbench.tsx:372-383) runs
    // and picks the feature again.
    await select('M', mapPick);
    expect(heldBy('E')).toEqual([delivered('M', mapPick)]);
    expect(heldBy('E')).not.toBe(before);
  });

  test("an Autark node's pick made again in a view is a new pick through its own dot: T lights A's pick in u again over X's", async () => {
    await renderFlow();
    await addNodes(autark('A'), makeNode('T', VEGA), makeNode('X', VEGA));
    await drawFirst('T', 'X');
    await draw('A', 'T', 'interaction');
    await draw('X', 'T', 'interaction');
    await select('A', autkSends('u', { u: [1] }));
    expectLit({ T: '[1]' });
    await select('X', pick([7]));
    expectLit({ T: '[7]' });
    await select('A', autkSends('v', { u: [1], v: [2] }));
    expectLit({ T: '[2]' });

    // The same rows picked in u again: the node sends u's select last, made
    // now (adapters/node/autkGrammarBehavior.tsx:509-525).
    await select('A', autkSends('u', { v: [2], u: [1] }));
    expectLit({ T: '[1]' });
  });

  test("an Autark node's pick in another view is no new pick in the view an edge carries: M and N keep X's newer pick", async () => {
    await renderFlow();
    await addNodes(autark('A'), makeNode('M', VEGA), makeNode('N', VEGA), makeNode('X', VEGA));
    await drawFirst('M', 'N', 'X');
    await connect('A', 'M', 'u', null);
    await draw('M', 'N', 'interaction');
    await draw('X', 'N', 'interaction');
    await select('A', autkSends('u', { u: [1] }));
    expectLit({ M: '[1]', N: '[1]' });
    await select('X', pick([7]));
    expectLit({ M: '[7]', N: '[7]' });

    // A picks in its view v, and sends its view u's select again, unchanged.
    await select('A', autkSends('v', { u: [1], v: [2] }));
    expectLit({ M: '[7]', N: '[7]' });
  });

  // On main too, T stayed dark.
  test("a view an Autark node's redraw forgot keeps what it last held: T stays dark when A, drawn again, picks in its other view", async () => {
    await renderFlow();
    await addNodes(autark('A'), makeNode('T', VEGA), makeNode('X', VEGA));
    await drawFirst('T', 'X');
    await connect('A', 'T', 'u', null);
    await draw('X', 'T', 'interaction');
    await select('X', pick([7]));
    expectLit({ T: '[7]' });
    await select('A', autkSends('u', { u: [1] }));
    expectLit({ T: '[1]' });

    await select('A', autkRedrawn('u'));
    expectLit({ T: 'dark' });

    // A picks in v: its report leaves u out, which it forgot as it drew again.
    await select('A', autkSends('v', { v: [2] }));
    expectLit({ T: 'dark' });

    await select('X', pick([8]));
    expectLit({ T: '[8]' });
  });

  test("each chart lights the newest of an Autark node's picks that reaches it: M lights A's pick in v, which reaches it through N", async () => {
    await renderFlow();
    await addNodes(autark('A'), makeNode('M', VEGA), makeNode('N', VEGA));
    await drawFirst('M', 'N');
    await connect('A', 'N', 'v', null);
    await connect('A', 'M', 'u', null);
    await draw('M', 'N', 'interaction');
    await select('A', autkSends('u', { u: [1] }));
    expectLit({ M: '[1]', N: '[1]' });

    await select('A', autkSends('v', { u: [1], v: [2] }));
    expectLit({ M: '[2]', N: '[2]' });

    // Clearing u takes back what u lit straight, and leaves v's pick where it reaches.
    await select('A', autkSends('u', { u: null, v: [2] }));
    expectLit({ M: 'dark', N: '[2]' });
  });

  test("a pick in an Autark node's view reaches the chart linked to that view after the other view was cleared: N lights A's v", async () => {
    await renderFlow();
    await addNodes(autark('A'), makeNode('M', VEGA), makeNode('N', VEGA));
    await drawFirst('M', 'N');
    await connect('A', 'N', 'v', null);
    await connect('A', 'M', 'u', null);
    await draw('M', 'N', 'interaction');
    await select('A', autkSends('u', { u: [1] }));
    await select('A', autkSends('u', { u: null }));
    expectLit({ M: 'dark', N: 'dark' });

    await select('A', autkSends('v', { u: null, v: [3] }));
    expectLit({ N: '[3]' });
    await select('A', autkSends('v', { u: null, v: [5] }));
    expectLit({ N: '[5]' });
  });

  test("a pick in an Autark node's view reaches the chart linked to the whole node though an older pick of another view reaches it too: N lights A's v", async () => {
    await renderFlow();
    await addNodes(autark('A'), makeNode('M', VEGA), makeNode('N', VEGA));
    await drawFirst('M', 'N');
    await draw('A', 'N', 'interaction');
    await connect('A', 'M', 'u', null);
    await draw('M', 'N', 'interaction');
    await select('A', autkSends('u', { u: [1] }));
    expectLit({ N: '[1]' });

    await select('A', autkSends('v', { u: [1], v: [2] }));
    expectLit({ N: '[2]' });
  });

  test("each chart of two chains lights the newest of an Autark node's picks that reaches it: P lights A's newer pick in u through M and N", async () => {
    await renderFlow();
    await addNodes(autark('A'), makeNode('M', VEGA), makeNode('P', VEGA), makeNode('N', VEGA));
    await drawFirst('M', 'P', 'N');
    await connect('A', 'M', 'u', null);
    await draw('M', 'N', 'interaction');
    await connect('A', 'P', 'v', null);
    await draw('P', 'N', 'interaction');
    await select('A', autkSends('u', { u: [1] }));
    expectLit({ M: '[1]', N: '[1]' });

    await select('A', autkSends('v', { u: [1], v: [2] }));
    expectLit({ P: '[2]', N: '[2]' });

    await select('A', autkSends('u', { u: [3], v: [2] }));
    expectLit({ M: '[3]', P: '[3]', N: '[3]' });

    await select('A', autkSends('u', { u: null, v: [2] }));
    expectLit({ M: 'dark', P: '[2]', N: '[2]' });
  });

  // Before, the view with no id went dark once the views with ids lit
  // different selections.
  test("a view with no id lights the newest selection to the whole node while the views with ids light their own: N's third view keeps S0's pick", async () => {
    await renderFlow();
    await addNodes(makeNode('S0', VEGA), makeNode('S1', VEGA), makeNode('S2', VEGA),
      makeNode('N', AUTARK, { defaultCode: viewsDocument('u', 'v', null) }));
    await drawFirst('S0', 'S1', 'S2');
    await draw('S0', 'N', 'interaction');
    await connect('S1', 'N', null, 'u');
    await connect('S2', 'N', null, 'v');
    await select('S0', pick([3]));
    expectLit({ N: 'u:[3] v:[3] plot:1:[3]' });

    await select('S1', pick([1]));
    // The newest selection to the whole node, once and first, then each view's own, the oldest first.
    expectHeld({
      N: [delivered('S0', pick([3])), { ...delivered('S0', pick([3])), toView: 'v' }, { ...delivered('S1', pick([1])), toView: 'u' }],
    });
    expectLit({ N: 'u:[1] v:[3] plot:1:[3]' });
    await select('S2', pick([2]));
    expectLit({ N: 'u:[1] v:[2] plot:1:[3]' });

    // u's own selection cleared darkens u, though the whole node's still
    // lights the view with no id.
    await select('S1', emptied());
    expectLit({ N: 'u:dark v:[2] plot:1:[3]' });

    // The whole node's selection cleared darkens the view with no id too, and
    // stays its newest after u's next pick.
    await select('S0', emptied());
    expectLit({ N: 'u:dark v:dark plot:1:dark' });
    await select('S1', pick([4]));
    expectLit({ N: 'u:[4] v:dark plot:1:dark' });
  });

  // On main, B went dark.
  test("a chart drawn again with no selection of its own leaves the views linked to it lit: B keeps A's pick when C draws again", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await drawFirst('A', 'B', 'C');
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await select('A', pick([1]));
    expectLit({ B: '[1]', C: '[1]' });

    await select('C', emptied());
    expectLit({ B: '[1]', C: '[1]' });
  });

  test("a chart drawn again that clears its pick darkens the views linked straight to it, as on main: B goes dark when C draws again", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await drawFirst('A', 'B', 'C');
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await select('A', pick([1]));
    await select('C', pick([3]));
    expectLit({ B: '[3]' });

    await select('C', emptied());
    expectLit({ A: 'dark', B: 'dark', C: '[1]' });
  });

  // On main and in round 4, B went dark: a click's empty select and a
  // compile's differed by their type.
  test("a chart cleared by a click, then drawn again, has no selection of its own: B and C keep A's pick when C draws again", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await drawFirst('A', 'B', 'C');
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    await select('C', pick([3]));
    await select('C', clickCleared());
    await select('A', pick([1]));
    expectLit({ B: '[1]', C: '[1]' });

    // C draws again: its compile reports its select empty, as the click left it.
    await select('C', emptied());
    expectLit({ B: '[1]', C: '[1]' });
  });

  test('a dataflow opened again counts its selections afresh: a chart drawn again after its pick still darkens the view linked straight to it', async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await drawFirst('A', 'B', 'C');
    await select('A', pick([1]));
    await select('C', pick([3]));
    await select('B', pick([2]));
    await draw('A', 'B', 'interaction');
    await draw('C', 'B', 'interaction');
    expectLit({ B: '[3]' });

    // Opened again: the same edges, and no selection yet.
    await load([saved('ab', 'A', 'B', 'interaction'), saved('cb', 'C', 'B', 'interaction')]);
    expect(api.edges).toHaveLength(2);
    expectLit({ A: 'dark', B: 'dark', C: 'dark' });

    await drawFirst('A', 'B', 'C');
    await select('C', pick([3]));
    await select('A', pick([1]));
    expectLit({ B: '[1]' });
    await select('A', emptied());
    expectLit({ B: 'dark' });
  });
});

/**
 * A seeded sweep: random dataflows of three to six nodes (Vega-Lite charts,
 * Autark nodes of three views, a map and a plot with ids and a plot with
 * none, Data Pools, Simple Views and Map Editor nodes), each node's first draw
 * reported, then ten to fifteen random steps, each report as the node that
 * sends it sends it (tests/_support/selectionSweep `SweepSenders`, which
 * names the sender's lines): a person's pick or clear, two in one render, the
 * same pick made again, a chart run again (its compile, then its pick put
 * back, or its selects told empty), an Autark node drawn again, an edge drawn
 * on a node's own dot or a view's, an edge deleted, a node deleted. After
 * each report and each edge change, for each target, a node or each view of
 * an Autark node, by the rows it lights through its reader (`litByView`):
 * (a) every selection a node holds is one its sender's latest selection
 *     gives it over the routes as they are, a view the sender's redraw forgot
 *     carrying what that view last held, one to the whole node as a view's
 *     too; a pool takes only the last of the selections told in one render,
 *     as on main;
 * (b) after a report, a target lights what it lit, unless what it holds for
 *     it, before or now, is a reporter's;
 * (c) after an edge change, a target the same selections reach, over the
 *     same routes straight from their nodes, lights what it lit, and a target
 *     no selection that lights something reaches is dark;
 * (d) each target lights the newest selection that reaches it, by the
 *     oracle's own record of each node's selection, view by view, and its own
 *     walk over the edges (`SelectionOracle`);
 * (e) a node that, by the oracle, lights a selection from another node or of
 *     another time holds its selections in a new array, which its reader,
 *     keyed on the array, reads again.
 */
describe('a seeded sweep of random dataflows', () => {
  /** A seed for each dataflow. */
  const SEEDS = Array.from({ length: 30 }, (_, index) => 1329 + index);
  /** The template of each kind of node. */
  const TEMPLATE: Record<SweepKind, string> = { vega: VEGA, autk: AUTARK, pool: POOL, simple: SIMPLE, editor: EDITOR };

  /** A target's rows, as text, and the nodes whose selections it holds for it. */
  type Target = { lit: string; senders: string[] };

  /** The selection *entry* *nodeId* holds, as `sameDelivery` tells two apart. */
  const told = (nodeId: string, entry: IInteraction) =>
    ({ at: nodeId, nodeId: entry.nodeId, toView: entry.toView ?? null, details: entry.details });

  test.each(SEEDS)('dataflow %i', async (seed) => {
    const rand = mulberry32(seed);
    const senders = new SweepSenders();
    const { kinds, firstReports, steps } = sweepDataflow(rand, senders);
    const kindOf = (id: string): SweepKind => kinds.get(id) ?? 'vega';
    const viewsOf = (id: string): readonly string[] => (kindOf(id) === 'autk' ? SWEEP_TARGETS : []);
    const isPoolIn = (ids: readonly string[]) => (id: string) => ids.includes(id) && kindOf(id) === 'pool';
    const passesOnIn = (ids: readonly string[]) => (id: string) => ids.includes(id) && kindOf(id) !== 'simple';
    const here = () => api.nodes.map((node) => node.id);
    const oracle = new SelectionOracle();
    // The nodes told first of two selections in one render, and not told since.
    const toldFirst = new Set<string>();

    /** Each target now, by `[node, view]` (`''` for a node of one view), with the nodes whose selections its reader reads for it: those for the view alone when it holds any, else those for the whole node (`litByView`). */
    const targets = () => {
      const out = new Map<string, Target>();
      for (const id of here()) {
        if (kindOf(id) === 'pool') continue;
        const byView = litByView(id);
        const held = heldBy(id) as IInteraction[];
        for (const view of viewsOf(id).length === 0 ? [''] : viewsOf(id)) {
          const own = held.filter((entry) => entry.toView === view);
          const read = view === '' ? held : own.length > 0 ? own : held.filter((entry) => entry.toView === undefined);
          out.set(JSON.stringify([id, view]), { lit: JSON.stringify(byView.get(view)), senders: read.map((entry) => entry.nodeId) });
        }
      }
      return out;
    };

    /** (a) */
    const expectGiven = () => {
      const ids = here();
      const routes = [...interactionRoutes(api.edges).values()];
      const given = new Map<string, IInteraction[]>();
      for (const [sender, details] of oracle.latest) {
        const kept = oracle.keptOf(sender);
        for (const [receiver, gives] of chainedDeliveries(sender, details, routes, isPoolIn(ids), passesOnIn(ids), undefined, undefined, kept)) {
          given.set(receiver, [...(given.get(receiver) ?? []), ...gives]);
        }
      }
      const stray = ids.flatMap((id) => (heldBy(id) as IInteraction[])
        .filter((entry) => !(given.get(id) ?? []).some((delivery) => sameDelivery(delivery, entry)
          || (delivery.toView === undefined && sameDelivery({ ...delivery, toView: entry.toView }, entry))))
        .filter((entry) => !(kindOf(id) === 'pool' && toldFirst.has(entry.nodeId)))
        .map((entry) => told(id, entry)));
      expect(stray).toEqual([]);
    };

    /** (b), after a report by *reporters*. */
    const expectReportersAlone = (before: Map<string, Target>, reporters: readonly string[]) => {
      const moved: string[] = [];
      for (const [key, now] of targets()) {
        const was = before.get(key);
        if (was === undefined || was.lit === now.lit) continue;
        if (![...was.senders, ...now.senders].some((sender) => reporters.includes(sender))) {
          moved.push(`${key}: ${was.lit} to ${now.lit}`);
        }
      }
      expect(moved).toEqual([]);
    };

    /** What reaches the target *view* of *id* over *edges* among the nodes *ids*: each selection, with the routes straight from its node that gave it, and whether one lights something. */
    const reachOf = (edges: readonly Edge[], ids: readonly string[], id: string, view: string) => {
      const routes = [...interactionRoutes(edges).values()];
      const reaching: string[] = [];
      let lights = false;
      for (const [sender, details] of oracle.latest) {
        const straight = new Map<IInteraction, InteractionRoute[]>();
        const given = chainedDeliveries(sender, details, routes, isPoolIn(ids), passesOnIn(ids), undefined, straight, oracle.keptOf(sender));
        for (const delivery of given.get(id) ?? []) {
          if (view !== '' && delivery.toView !== undefined && delivery.toView !== view) continue;
          reaching.push(JSON.stringify([sender, delivery.details, (straight.get(delivery) ?? []).map((route) => routeKey(route)).sort()]));
          if (rowsLit([delivery]).length > 0) lights = true;
        }
      }
      return { reaching: reaching.sort().join(' '), lights };
    };

    /** (c), after an edge change from *edgesBefore* among the nodes *idsBefore*. */
    const expectReachLit = (edgesBefore: readonly Edge[], idsBefore: readonly string[], before: Map<string, Target>) => {
      const ids = here();
      const wrong: string[] = [];
      for (const [key, now] of targets()) {
        const [id, view] = JSON.parse(key) as [string, string];
        const reach = reachOf(api.edges, ids, id, view);
        if (!reach.lights && now.lit !== '[]') wrong.push(`${key} lights ${now.lit}, and nothing that lights reaches it`);
        const was = before.get(key);
        if (was !== undefined && was.lit !== now.lit && reachOf(edgesBefore, idsBefore, id, view).reaching === reach.reaching) {
          wrong.push(`${key} lit ${was.lit} and lights ${now.lit}, the same selections reaching it`);
        }
      }
      expect(wrong).toEqual([]);
    };

    /** (d) */
    const expectOracle = () => {
      const ties: string[] = [];
      const rule = oracle.lights(api.edges, here(), kindOf, viewsOf, ties);
      const lights: Record<string, string> = {};
      const newest: Record<string, string> = {};
      for (const [id, byView] of rule) {
        lights[id] = lit(id);
        newest[id] = litText(viewsOf(id), (view) => {
          const chosen = byView.get(view);
          return rowsLit(chosen ? [chosen.delivery] : []);
        });
      }
      expect(ties).toEqual([]);
      expect(lights).toEqual(newest);
    };

    /** What each node lights by the oracle, view by view: the node each selection came from and its time, or null. */
    const litSelections = () => new Map([...oracle.lights(api.edges, here(), kindOf, viewsOf)].map(([id, byView]): [string, string] => [
      id,
      JSON.stringify([...byView].map(([view, chosen]) => [view, chosen === null ? null : [chosen.delivery.nodeId, chosen.time]])),
    ]));

    /** The array each node holds its selections in. */
    const arrays = () => new Map(here().map((id): [string, unknown] => [id, dataOf(id)?.interactions]));

    /** (e), after a step from what each node lit, *litBefore*, and the arrays it held, *heldBefore*. */
    const expectNewArrays = (litBefore: Map<string, string>, heldBefore: Map<string, unknown>) => {
      const same: string[] = [];
      for (const [id, now] of litSelections()) {
        const was = litBefore.get(id);
        if (was !== undefined && was !== now && heldBefore.get(id) === dataOf(id)?.interactions) {
          same.push(`${id} lit ${was} and lights ${now}, in the same array`);
        }
      }
      expect(same).toEqual([]);
    };

    /** *reports*, told in one render, then (a), (b), (d) and (e). */
    const tell = async (reports: Array<[string, SweepDetails]>) => {
      const before = targets();
      const litBefore = litSelections();
      const heldBefore = arrays();
      for (const [id, details] of reports) oracle.report(id, details);
      await selectTogether(...reports);
      const last = reports[reports.length - 1][0];
      for (const [id] of reports) if (id !== last) toldFirst.add(id);
      toldFirst.delete(last);
      expectGiven();
      expectReportersAlone(before, reports.map(([id]) => id));
      expectOracle();
      expectNewArrays(litBefore, heldBefore);
    };

    /** An edge change, *edit*, then (a), (c), (d) and (e). */
    const change = async (edit: () => void) => {
      const edgesBefore = api.edges;
      const idsBefore = here();
      const before = targets();
      const litBefore = litSelections();
      const heldBefore = arrays();
      await act(async () => {
        edit();
      });
      await flush();
      oracle.edgesNow(api.edges);
      expectGiven();
      expectReachLit(edgesBefore, idsBefore, before);
      expectOracle();
      expectNewArrays(litBefore, heldBefore);
    };

    await renderFlow();
    await addNodes(...[...kinds].map(([id, kind]) =>
      makeNode(id, TEMPLATE[kind], kind === 'autk' ? { defaultCode: SWEEP_DOCUMENT } : {})));
    for (const [id, details] of firstReports) {
      oracle.report(id, details);
      await select(id, details);
    }
    oracle.edgesNow(api.edges);
    for (let step = 0; step < steps; step++) {
      const next = nextStep(rand, { ids: here(), kinds, edges: api.edges }, senders);
      if (next.kind === 'tell') {
        await tell(next.reports);
      } else if (next.kind === 'run') {
        // Its compile's report, then what it puts back, each in a render of its own.
        for (const report of next.reports) await tell([[next.id, report]]);
      } else if (next.kind === 'link') {
        const { source, target, sourceHandle, targetHandle } = next;
        await change(() => {
          api.onConnect({ source, target, sourceHandle, targetHandle } as Connection);
        });
      } else if (next.kind === 'unlink') {
        const gone = api.edges[next.index].id;
        await change(() => {
          canvas.deleteElements({ edges: [{ id: gone }] });
        });
      } else if (next.kind === 'delete') {
        const gone = next.id;
        await change(() => {
          canvas.deleteElements({ nodes: [{ id: gone }] });
        });
      }
    }
  });
});
