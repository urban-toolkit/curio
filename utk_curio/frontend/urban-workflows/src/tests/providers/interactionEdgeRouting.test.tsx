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
 * A view lights the latest selection that reaches it, the last one it holds.
 * A report replaces what the nodes linked straight to its node held, as on
 * main; further along a chain it replaces only its own node's earlier
 * selection there, so one that picks nothing leaves the rest.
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
import { chainedDeliveries, interactionRoutes, sameDelivery } from '../../providers/flow/interactionRoutes';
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
import { isActiveSelect, objectRows, type SelectDetail } from '../../utils/selectionMatch';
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
  for (const templateId of ['data-loading', 'data-pool', 'vis-vega', 'vis-simple', 'autk-grammar']) {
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

  test("two edges from two views of one node each carry their own view's select, and removing one takes back that view's alone", async () => {
    await renderFlow();
    await addNodes(makeNode('M', AUTARK), makeNode('B', VEGA));
    await load([link('city', 'M', 'city', 'B', null), link('heights', 'M', 'heights', 'B', null)]);
    await select('M', BOTH);
    expect(heldBy('B')).toEqual([CITY, HEIGHTS]);

    await act(async () => {
      canvas.deleteElements({ edges: [{ id: 'city' }] });
    });
    await flush();

    expect(api.edges.map((e) => e.id)).toEqual(['heights']);
    expect(heldBy('B')).toEqual([HEIGHTS]);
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

/**
 * Issue #1329, case 4: a view lights the latest selection that reaches it,
 * the last one it holds. A report replaces what the nodes linked straight to
 * its node held, as on main. Further along a chain it replaces only its own
 * node's earlier selection there, and one that picks nothing, a cleared
 * selection or a chart that draws again, leaves the rest. When the edges
 * change, a node whose reach changed holds every selection that picks
 * something and reaches it, the newest last, so it falls back to an older
 * one that still reaches it.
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

    // L draws again, and reports its select empty. Before, that went on from M to U.
    await select('L', emptied());
    expectHeld({ U: [delivered('M', pick([2]))], M: [delivered('L', emptied())], L: [delivered('M', pick([2]))] });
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
    expectHeld({
      A: [delivered('B', pick([2]))],
      B: [delivered('A', pick([1]))],
      X: [delivered('A', pick([1])), delivered('B', pick([2]))],
    });

    // X's first draw reports its select empty. Before, that went on from B to A.
    await select('X', emptied());
    expectHeld({
      A: [delivered('B', pick([2]))],
      B: [delivered('X', emptied())],
      X: [delivered('A', pick([1])), delivered('B', pick([2]))],
    });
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
    // Two links from D, B keeps A's pick, and D's comes last.
    expectHeld({
      A: [delivered('D', pick([4]))],
      B: [delivered('A', pick([1])), delivered('D', pick([4]))],
      C: [delivered('D', pick([4]))],
      D: [delivered('A', pick([1]))],
    });

    await unlink('B', 'C');
    expectDrawn([['A', 'B', 'interaction'], ['C', 'D', 'interaction']]);
    expectHeld({ A: [], B: [delivered('A', pick([1]))], C: [delivered('D', pick([4]))], D: [] });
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
    // Every pick that reaches X, the newest last.
    expectHeld({
      A: [delivered('B', pick([2]))],
      B: [delivered('A', pick([1]))],
      X: [delivered('A', pick([1])), delivered('B', pick([2]))],
    });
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
      B: [delivered('A', pick([1])), delivered('D', pick([4]))],
      C: [delivered('A', pick([1])), delivered('D', pick([4]))],
      D: [delivered('A', pick([1]))],
    });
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

    await unlink('B', 'C');
    expectDrawn([['A', 'B', 'interaction']]);
    expectHeld({ A: [], B: [delivered('A', pick([1]))], C: [] });
  });
});

/**
 * A seeded sweep: random dataflows of three to six nodes (Vega-Lite charts,
 * Autark nodes of two views, Data Pools and Simple Views), each put through
 * ten to fifteen random steps: a pick, a report that picks nothing, an edge
 * drawn on a node's own dot or a view's, an edge deleted, a node deleted.
 * After every step:
 * (a) every selection a node holds is one its sender's latest selection
 *     gives it over the routes as they are;
 * (b) after a report, a node the selection reaches only past the first hop
 *     changed only in the reporter's own selections;
 * (c) after an edge change, a node that is no pool and whose reach changed
 *     holds exactly the selections that pick something and reach it, the
 *     newest last.
 */
describe('a seeded sweep of random dataflows', () => {
  /** mulberry32: numbers in [0, 1), the same ones for the same seed. */
  const mulberry32 = (seed: number) => {
    let state = seed | 0;
    return () => {
      state = (state + 0x6d2b79f5) | 0;
      let t = Math.imul(state ^ (state >>> 15), 1 | state);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  };
  /** The kinds of node a dataflow is made of, a chart twice as often. */
  const KINDS = [VEGA, VEGA, AUTARK, POOL, SIMPLE];
  /** The two views of each Autark node, by their dots. */
  const VIEWS = ['u', 'v'];
  /** A seed for each dataflow. */
  const SEEDS = Array.from({ length: 30 }, (_, index) => 1329 + index);

  /** What a node of *nodeType* reports: a pick when *picks*, else its selects
   * empty. An Autark node sends every view's select under the view's key, the
   * one made now at priority 1 (utils/autkSelects). */
  const reportOf = (nodeType: string, rand: () => number, picks: boolean): Record<string, unknown> => {
    const row = Math.floor(rand() * 5);
    if (nodeType === AUTARK) {
      const made = VIEWS[Math.floor(rand() * VIEWS.length)];
      const details: Record<string, unknown> = {};
      for (const view of VIEWS) {
        const priority = view === made ? 1 : 0;
        const picked = picks && (view === made || rand() < 0.5);
        details[`autk_selection@${view}`] = picked
          ? autkPick([view === made ? row : Math.floor(rand() * 5)], priority)
          : { ...autkPick([], priority), type: VisInteractionType.UNDETERMINED };
      }
      return details;
    }
    if (nodeType === SIMPLE) {
      return picks
        ? cardClick(row)
        : { images_click: { type: VisInteractionType.UNDETERMINED, data: [], priority: 1, source: NodeType.VIS_SIMPLE } };
    }
    return picks ? pick([row]) : emptied();
  };

  /** Whether *delivery* holds a select that picks something. */
  const picksSomething = (delivery: IInteraction) =>
    Object.values(delivery.details ?? {}).some((detail) => isActiveSelect(detail as SelectDetail));

  /** The selections *held*, each as `sameDelivery` tells two apart. */
  const told = (held: unknown[]) =>
    held.map((entry: any) => ({ nodeId: entry?.nodeId, toView: entry?.toView ?? null, details: entry?.details }));

  test.each(SEEDS)('dataflow %i', async (seed) => {
    const rand = mulberry32(seed);
    const types = new Map<string, string>();
    const count = 3 + Math.floor(rand() * 4);
    for (let index = 0; index < count; index++) types.set(`n${index}`, KINDS[Math.floor(rand() * KINDS.length)]);
    const isPool = (id: string) => types.get(id) === POOL;
    const passesOn = (id: string) => types.get(id) !== SIMPLE;
    // Each node's latest selection, in the order they were made, the newest
    // last: a report the same as the node's last one keeps its place.
    const latest = new Map<string, Record<string, unknown>>();
    /** What the latest selections give each node over *edges*, the newest
     * selection last; with *live*, only what picks something. */
    const reachOver = (edges: readonly Edge[], live: boolean) => {
      const routes = [...interactionRoutes(edges).values()];
      const reach = new Map<string, IInteraction[]>();
      for (const [sender, details] of latest) {
        for (const [receiver, gives] of chainedDeliveries(sender, details, routes, isPool, passesOn)) {
          const list = reach.get(receiver) ?? [];
          for (const delivery of gives) {
            if ((!live || picksSomething(delivery)) && !list.some((held) => sameDelivery(held, delivery))) list.push(delivery);
          }
          reach.set(receiver, list);
        }
      }
      return reach;
    };
    /** (c), for an edge change from *edgesBefore*. */
    const expectReachHeld = (edgesBefore: readonly Edge[]) => {
      const now = reachOver(api.edges, true);
      const then = reachOver(edgesBefore, true);
      for (const node of api.nodes) {
        if (isPool(node.id)) continue;
        const reaches = now.get(node.id) ?? [];
        const reached = then.get(node.id) ?? [];
        const changed = reaches.some((delivery) => !reached.some((other) => sameDelivery(delivery, other)))
          || reached.some((delivery) => !reaches.some((other) => sameDelivery(delivery, other)));
        if (changed) expect(told(heldBy(node.id))).toEqual(told(reaches));
      }
    };

    await renderFlow();
    await addNodes(...[...types].map(([id, nodeType]) => makeNode(id, nodeType)));
    const steps = 10 + Math.floor(rand() * 6);
    for (let step = 0; step < steps; step++) {
      const what = rand();
      const ids = api.nodes.map((node) => node.id);
      const senders = ids.filter((id) => !isPool(id));
      if (what < 0.45 && senders.length > 0) {
        // A pick, or a report that picks nothing.
        const id = senders[Math.floor(rand() * senders.length)];
        const details = reportOf(types.get(id)!, rand, what < 0.3);
        const before = new Map(ids.map((node) => [node, heldBy(node)]));
        if (JSON.stringify(latest.get(id)) !== JSON.stringify(details)) latest.delete(id);
        latest.set(id, details);
        await select(id, details);
        // (b)
        const firstHop = new Set<string>();
        const routes = [...interactionRoutes(api.edges).values()];
        const reached = chainedDeliveries(id, details, routes, isPool, passesOn, firstHop);
        const others = (held: unknown[]) => told(held.filter((entry: any) => entry?.nodeId !== id));
        for (const receiver of reached.keys()) {
          if (!firstHop.has(receiver)) expect(others(heldBy(receiver))).toEqual(others(before.get(receiver) ?? []));
        }
      } else if (what < 0.8) {
        // An edge drawn, on a node's own dot or a view's.
        const source = ids[Math.floor(rand() * ids.length)];
        const rest = ids.filter((id) => id !== source);
        const target = rest[Math.floor(rand() * rest.length)];
        const sourceView = types.get(source) === AUTARK && rand() < 0.5 ? VIEWS[Math.floor(rand() * VIEWS.length)] : null;
        const targetView = types.get(target) === AUTARK && rand() < 0.5 ? VIEWS[Math.floor(rand() * VIEWS.length)] : null;
        // The canvas refuses an edge between two Simple Views.
        if (types.get(source) === SIMPLE && types.get(target) === SIMPLE) continue;
        const edgesBefore = api.edges;
        await act(async () => {
          api.onConnect({
            source,
            target,
            sourceHandle: sourceView === null ? 'in/out' : `in/out@${sourceView}`,
            targetHandle: targetView === null ? 'in/out' : `in/out@${targetView}`,
          } as Connection);
        });
        await flush();
        expectReachHeld(edgesBefore);
      } else if (what < 0.92) {
        // An edge deleted.
        if (api.edges.length === 0) continue;
        const gone = api.edges[Math.floor(rand() * api.edges.length)].id;
        const edgesBefore = api.edges;
        await act(async () => {
          canvas.deleteElements({ edges: [{ id: gone }] });
        });
        await flush();
        expectReachHeld(edgesBefore);
      } else {
        // A node deleted, with its edges.
        if (ids.length <= 2) continue;
        const gone = ids[Math.floor(rand() * ids.length)];
        const edgesBefore = api.edges;
        await act(async () => {
          canvas.deleteElements({ nodes: [{ id: gone }] });
        });
        await flush();
        expectReachHeld(edgesBefore);
      }
      // (a)
      const given = reachOver(api.edges, false);
      for (const node of api.nodes) {
        const stale = heldBy(node.id).filter((entry) => !(given.get(node.id) ?? []).some((delivery) => sameDelivery(delivery, entry)));
        expect(told(stale)).toEqual([]);
      }
    }
  });
});
