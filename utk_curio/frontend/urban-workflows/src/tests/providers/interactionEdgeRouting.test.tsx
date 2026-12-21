/**
 * Where a selection made in a view goes, through the REAL FlowProvider
 * routing (providers/flow/useInteractions.ts).
 *
 * Every view's selection is recorded, whatever its edges, and
 * applyNewInteractions, the one writer of a node's `data.interactions`, sends
 * it along each edge whose both handles are `in/out`: to a Data Pool, or to
 * the view at the other end, and on from there along a chain of views. Two
 * other paths reach views with no interaction edge, by design: a Data Pool
 * echoes the rows a selection flags to every node it feeds on data edges, and
 * a selection tag reads any view.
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
import type { Connection, Node, NodeChange, ReactFlowInstance } from 'reactflow';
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
import type { IPropagation } from '../../providers/flow/flowTypes';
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
import { PLAYER_SELECT, latestSelect, playedRange, playerSelect } from '../../utils/playerSelection';
import { editSelection } from '../../utils/editFeatures/mapEditSelection';
import { AGENT_CHANGE } from '../../utils/references/agentSelections';
import { DRAWN_AGAIN } from '../../utils/references/selectionTags';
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
const EDITOR = 'curio.builtin/edit-features@1';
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

  test("with A linked to B and B linked to C, A's selection reaches B and goes on to C, as A's", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA));
    await draw('A', 'B', 'interaction');
    await draw('B', 'C', 'interaction');
    expectDrawn([['A', 'B', 'interaction'], ['B', 'C', 'interaction']]);

    await select('A', pick([1]));

    expect(picksFrom('B', 'A')).toEqual([1]);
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

/** A chart's pick taken off again. */
const cleared = () => pick([]);

/** What a chart reports of its select as it is drawn, before anyone uses it (hook/useVega.ts). */
const drawnEmpty = () => ({ pick: { type: VisInteractionType.UNDETERMINED, data: [], source: NodeType.VIS_VEGA } });

/** A pick an agent makes, and one a chart puts back after a run, as the chart marks each (hook/useVega.ts). */
const agentPick = (rows: number[]) => ({ pick: { ...pick(rows).pick, [AGENT_CHANGE]: 'change-1' } });
const putBack = (rows: number[]) => ({ pick: { ...pick(rows).pick, [DRAWN_AGAIN]: true } });

/** A chart's brush over the values of `v` between *from* and *to*. */
const brush = (from: number, to: number) => ({
  brush: { type: VisInteractionType.INTERVAL, data: { v: [from, to] }, priority: 1, source: NodeType.VIS_VEGA },
});

/** The selection *details* of *nodeId* as another node holds it, and the views it goes between, where an edge names one. */
const of = (nodeId: string, details: unknown, views: { fromView?: string; toView?: string } = {}) => ({
  nodeId, details, priority: 1, ...views,
});

/** Each of these nodes holds exactly these selections. */
function expectHeld(held: Record<string, unknown[]>) {
  expect(Object.fromEntries(Object.keys(held).map((id) => [id, heldBy(id)]))).toEqual(held);
}

const TEN_ROWS = objectRows(Array.from({ length: 10 }, (_, v) => ({ v })));

/** The rows the selections *nodeId* holds light in a chart of ten rows, whose `v` is 0 to 9. */
const rowsLit = (nodeId: string): number[] =>
  [...matchSelections(heldBy(nodeId) as IncomingSelection[], TEN_ROWS)].sort((a, b) => a - b);

/** A canvas of Vega-Lite charts, one per letter of *ids*, with an interaction edge for each pair of letters in *links*. */
async function charts(ids: string, ...links: string[]) {
  await renderFlow();
  await addNodes(...[...ids].map((id) => makeNode(id, VEGA)));
  for (const [a, b] of links) await draw(a, b, 'interaction');
  expectDrawn(links.map(([a, b]) => [a, b, 'interaction']));
}

/** Draw an interaction edge between two ends, each a node's own dot (`M`) or a view's (`M@city`). */
async function connect(a: string, b: string) {
  const [source, sourceView] = a.split('@');
  const [target, targetView] = b.split('@');
  await act(async () => {
    api.onConnect({
      source,
      target,
      sourceHandle: sourceView === undefined ? 'in/out' : `in/out@${sourceView}`,
      targetHandle: targetView === undefined ? 'in/out' : `in/out@${targetView}`,
    } as Connection);
  });
  await flush();
  expect(mockShowToast).not.toHaveBeenCalled();
}

/** Remove the interaction edge between *a* and *b*, as the Delete key does. */
async function unlink(a: string, b: string) {
  const edge = api.edges.find((e) => (e.source === a && e.target === b) || (e.source === b && e.target === a))!;
  await act(async () => {
    canvas.deleteElements({ edges: [{ id: edge.id }] });
  });
  await flush();
}

/** Several reports in one render, in this order. */
async function selectTogether(...reports: Array<[string, Record<string, unknown>]>) {
  await act(async () => {
    for (const [viewId, details] of reports) dataOf(viewId).interactionsCallback(details, viewId);
  });
  await flush();
}

/**
 * Issue #1329, case 4: a selection goes on from the view an edge brings it to,
 * over that view's own edges, and so along a chain of views, still the
 * selection of the node it was made in. A chain goes on through charts and
 * maps; a Simple View takes what reaches it and passes none on, and a Data
 * Pool or a Map Editor takes the selections of the views linked to it alone. A
 * view linked straight to the node that selected holds its latest report.
 * Further along, the pick a person makes replaces what a view holds, and any
 * other report goes only to a view that holds that node's selection already,
 * or shows no other.
 */
describe('a selection goes on along a chain of linked views', () => {
  test("in a row of three charts, A's pick reaches B and C, and C's pick then replaces it in B and reaches A", async () => {
    await charts('ABC', 'AB', 'BC');

    await select('A', pick([1]));
    expectHeld({ A: [], B: [of('A', pick([1]))], C: [of('A', pick([1]))] });

    await select('C', pick([3]));
    expectHeld({ A: [of('C', pick([3]))], B: [of('C', pick([3]))], C: [of('A', pick([1]))] });
  });

  test("clearing A's pick takes it from B and C, and brings no older pick back", async () => {
    await charts('ABC', 'AB', 'BC');
    await select('C', pick([3]));
    await select('A', pick([1]));
    expect([rowsLit('A'), rowsLit('B'), rowsLit('C')]).toEqual([[3], [1], [1]]);

    await select('A', cleared());

    expectHeld({ A: [of('C', pick([3]))], B: [of('A', cleared())], C: [of('A', cleared())] });
    expect([rowsLit('A'), rowsLit('B'), rowsLit('C')]).toEqual([[3], [], []]);
  });

  test("an agent's pick, one put back after a run, and a redrawn chart's empty report leave C the other selection it shows; the first two reach C when it shows none", async () => {
    await charts('ABCD', 'AB', 'BC', 'CD');
    await select('D', pick([4]));
    expectHeld({ B: [of('D', pick([4]))], C: [of('D', pick([4]))] });
    for (const report of [agentPick([1]), putBack([1]), drawnEmpty()]) {
      await select('A', report);
      // B is linked straight to A, and holds each.
      expectHeld({ B: [of('A', report)], C: [of('D', pick([4]))] });
    }

    for (const report of [agentPick([1]), putBack([1])]) {
      await select('D', pick([4]));
      await select('D', cleared());
      expectHeld({ C: [of('D', cleared())] });
      await select('A', report);
      expectHeld({ B: [of('A', report)], C: [of('A', report)] });
    }

    // C's own pick is a selection it shows too.
    await select('D', pick([4]));
    await select('D', cleared());
    await select('C', pick([2]));
    await select('A', agentPick([1]));
    expectHeld({ B: [of('A', agentPick([1]))], C: [of('D', cleared())] });
  });

  test("removing the edge from A to B takes A's pick from C too, unless another chain brings it, and an edge drawn from A to C keeps it", async () => {
    await charts('ABCD', 'AB', 'BC');
    await select('A', pick([1]));
    expectHeld({ B: [of('A', pick([1]))], C: [of('A', pick([1]))] });
    await unlink('A', 'B');
    expectHeld({ B: [], C: [] });

    // A square: C gets A's picks through B and through D.
    await draw('A', 'B', 'interaction');
    await draw('A', 'D', 'interaction');
    await draw('D', 'C', 'interaction');
    await select('A', pick([2]));
    const second = [of('A', pick([2]))];
    expectHeld({ B: second, C: second, D: second });
    // Without the edge from A, B gets it from the other side, through D and C.
    await unlink('A', 'B');
    expectHeld({ B: second, C: second, D: second });
    await unlink('A', 'D');
    expectHeld({ B: [], C: [], D: [] });

    await draw('A', 'B', 'interaction');
    await select('A', pick([3]));
    const third = [of('A', pick([3]))];
    expectHeld({ B: third, C: third, D: third });
    await draw('A', 'C', 'interaction');
    expectHeld({ B: third, C: third, D: third });
  });

  test('an edge drawn after a pick hands on the pick of the node at its end alone, and the next pick goes the whole chain', async () => {
    await charts('ABCD', 'BC');
    await select('A', pick([1]));
    await draw('A', 'B', 'interaction');
    expectHeld({ B: [of('A', pick([1]))], C: [] });
    // B holds A's pick and made none of its own, so its new edge hands D nothing.
    await draw('B', 'D', 'interaction');
    expectHeld({ B: [of('A', pick([1]))], C: [], D: [] });

    await select('A', pick([2]));
    const next = [of('A', pick([2]))];
    expectHeld({ B: next, C: next, D: next });
  });

  test("guard: a Data Pool linked to B gets nothing of A's pick, and one between two charts passes none on", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('C', VEGA), makeNode('P', POOL), makeNode('Q', POOL));
    await draw('A', 'B', 'interaction');
    await draw('B', 'P', 'interaction');
    await draw('A', 'Q', 'interaction');
    await draw('Q', 'C', 'interaction');
    expectDrawn([['A', 'B', 'interaction'], ['B', 'P', 'interaction'], ['A', 'Q', 'interaction'], ['Q', 'C', 'interaction']]);

    await select('A', pick([1]));
    expectHeld({ B: [of('A', pick([1]))], P: [], Q: [of('A', pick([1]))], C: [] });

    await select('B', pick([2]));
    expectHeld({ A: [of('B', pick([2]))], P: [of('B', pick([2]))], Q: [of('A', pick([1]))], C: [] });
  });

  // A Map Editor changes the features picked on the map it is linked to, so a
  // pick made two links away must not reach it.
  test("guard: a pick in a chart linked to a map lights the map and never reaches its Map Editor, whose own pick reaches the map and not the chart", async () => {
    await renderFlow();
    await addNodes(makeNode('E', EDITOR), makeNode('M', AUTARK), makeNode('X', VEGA));
    await draw('E', 'M', 'interaction');
    await draw('X', 'M', 'interaction');
    expectDrawn([['E', 'M', 'interaction'], ['X', 'M', 'interaction']]);

    await select('X', pick([2]));
    expectHeld({ M: [of('X', pick([2]))], E: [] });

    const edited = editSelection([136], 'building_id', 'input_0', NodeType.EDIT_FEATURES);
    await select('E', edited);
    expectHeld({ M: [of('E', edited)], X: [] });

    // The map's own pick reaches both.
    const onMap = { autk_selection: autkPick([1], 1) };
    await select('M', onMap);
    expectHeld({ E: [of('M', onMap)], X: [of('M', onMap)] });
  });

  test("a Simple View linked to B takes A's pick, and its own click goes on from B to A", async () => {
    await renderFlow();
    await addNodes(makeNode('A', VEGA), makeNode('B', VEGA), makeNode('S', SIMPLE));
    await draw('A', 'B', 'interaction');
    await draw('B', 'S', 'interaction');
    expectDrawn([['A', 'B', 'interaction'], ['B', 'S', 'interaction']]);

    await select('A', pick([1]));
    expectHeld({ B: [of('A', pick([1]))], S: [of('A', pick([1]))] });

    await select('S', cardClick(2));
    expectHeld({ A: [of('S', cardClick(2))], B: [of('S', cardClick(2))], S: [of('A', pick([1]))] });
  });

  // Example 31 links its player to a map and to a chart so.
  test("guard: with a Simple View between a map and a chart, the map's pick does not reach the chart, the chart drawn again leaves the map the range the Simple View played, and a card's click reaches both", async () => {
    await renderFlow();
    await addNodes(makeNode('S', SIMPLE), makeNode('M', AUTARK), makeNode('W', VEGA));
    await draw('S', 'M', 'interaction');
    await draw('S', 'W', 'interaction');
    expectDrawn([['S', 'M', 'interaction'], ['S', 'W', 'interaction']]);
    const played = latestSelect(cardClick(0), PLAYER_SELECT, playerSelect(playedRange({}, 4.5)));
    await select('S', played);
    expectHeld({ M: [of('S', played)], W: [of('S', played)] });

    const onMap = { autk_selection: autkPick([1], 1) };
    await select('M', onMap);
    expectHeld({ S: [of('M', onMap)], W: [of('S', played)] });

    await select('W', drawnEmpty());
    expectHeld({ S: [of('W', drawnEmpty())], M: [of('S', played)] });

    await select('S', cardClick(2));
    expectHeld({ M: [of('S', cardClick(2))], W: [of('S', cardClick(2))] });
  });
});

/**
 * Vega tells a chart's brush again when its scale moves under it: the chart is
 * resized, gets new rows, or draws only the rows it receives. Told again, a
 * brush takes no view from another selection, whether the view is linked
 * straight to the chart or further along a chain.
 */
describe('a brush told again', () => {
  test('it leaves a newer pick on a view linked straight and on one further along, and the brush moved replaces the pick on both', async () => {
    await charts('ABCD', 'AB', 'BC', 'CD');
    await select('A', brush(1.5, 4.5));
    await select('D', pick([4]));
    expectHeld({ B: [of('D', pick([4]))], C: [of('D', pick([4]))] });

    // An end moved by the rounding of the scale. D holds A's brush already, and holds it as told last.
    const again = brush(1.5, 4.5 + 1e-12);
    await select('A', again);
    expectHeld({ B: [of('D', pick([4]))], C: [of('D', pick([4]))], D: [of('A', again)] });

    const moved = [of('A', brush(2.5, 5.5))];
    await select('A', brush(2.5, 5.5));
    expectHeld({ B: moved, C: moved, D: moved });
  });

  test("a new brush told twice in one render replaces the pick, and so does one another node's report overtook once it is told again; one told before does not, overtaken or not", async () => {
    await charts('ABCDZ', 'AB', 'BC', 'CD');
    await select('A', brush(1.5, 4.5));
    await select('D', pick([4]));
    await selectTogether(['A', brush(2.5, 5.5)], ['A', brush(2.5, 5.5)]);
    expectHeld({ B: [of('A', brush(2.5, 5.5))], C: [of('A', brush(2.5, 5.5))] });

    // Z, linked to no chart, reports last in the render, so A's new brush goes nowhere yet.
    await select('D', pick([5]));
    await selectTogether(['A', brush(3.5, 6.5)], ['Z', pick([0])]);
    expectHeld({ B: [of('D', pick([5]))], C: [of('D', pick([5]))] });
    await select('A', brush(3.5, 6.5));
    expectHeld({ B: [of('A', brush(3.5, 6.5))], C: [of('A', brush(3.5, 6.5))] });

    // The brush that went out already, told again in such a render, and once more after it.
    await select('D', pick([6]));
    await selectTogether(['A', brush(3.5, 6.5)], ['Z', pick([1])]);
    expectHeld({ B: [of('D', pick([6]))], C: [of('D', pick([6]))] });
    await select('A', brush(3.5, 6.5));
    expectHeld({ B: [of('D', pick([6]))], C: [of('D', pick([6]))] });
  });

  test("a brush moved back after a move another node's report overtook is a new one, and replaces the pick", async () => {
    await charts('ABCDZ', 'AB', 'BC', 'CD');
    await select('A', brush(1.5, 4.5));
    await select('D', pick([4]));
    await selectTogether(['A', brush(2.5, 5.5)], ['Z', pick([0])]);
    expectHeld({ B: [of('D', pick([4]))], C: [of('D', pick([4]))] });

    await select('A', brush(1.5, 4.5));
    expectHeld({ B: [of('A', brush(1.5, 4.5))], C: [of('A', brush(1.5, 4.5))] });
  });

  // A chart that draws only the rows selected elsewhere tells its brush again,
  // an end moved by the rounding of its scale, whenever those rows change. So
  // linked ones could answer one another without end.
  test.each<[string, string, string[]]>([
    ['a row', 'in one render', ['AB', 'BC']],
    ['a row', 'one after another', ['AB', 'BC']],
    ['a triangle', 'in one render', ['AB', 'BC', 'AC']],
    ['a triangle', 'one after another', ['AB', 'BC', 'AC']],
  ])('three charts in %s that tell their brush again whenever the rows they receive change, %s, do so once each and end on the last brush', async (_shape, order, links) => {
    await charts('ABC', ...links);
    const brushes = new Map<string, [number, number]>();
    const received = () => [...'ABC'].map((id) => rowsLit(id).join());
    /** Brush *chart*, then let the charts answer until none has a brush to tell. The charts that told theirs again, in turn. */
    const answersTo = async (chart: string, from: number, to: number): Promise<string[]> => {
      const told: string[] = [];
      let waiting: string[] = [];
      let before = received();
      brushes.set(chart, [from, to]);
      await select(chart, brush(from, to));
      // A dozen answers to one brush are the loop: stop there.
      while (told.length < 12) {
        const now = received();
        const changed = [...'ABC'].filter((id, i) => brushes.has(id) && now[i] !== before[i]);
        waiting = [...new Set([...waiting, ...changed])];
        before = now;
        if (waiting.length === 0) break;
        const telling = waiting.splice(0, order === 'in one render' ? waiting.length : 1);
        told.push(...telling);
        await selectTogether(...telling.map((id): [string, Record<string, unknown>] => {
          const [start, end] = brushes.get(id)!;
          brushes.set(id, [start, end + 1e-12]);
          return [id, brush(start, end + 1e-12)];
        }));
      }
      return told;
    };

    expect(await answersTo('A', 0.5, 3.5)).toEqual([]);
    expect(await answersTo('B', 2.5, 5.5)).toEqual(['A']);
    expect(await answersTo('C', 4.5, 7.5)).toEqual(['A', 'B']);
    expect(await answersTo('A', 1.5, 6.5)).toEqual(['B', 'C']);
    expectHeld({ B: [of('A', brush(1.5, 6.5))], C: [of('A', brush(1.5, 6.5))] });
  });
});

/**
 * A chain through an Autark node of several views keeps to the views its edges
 * name: a selection into one view's dot goes on out of that dot and the node's
 * own, and one view's selection goes the way of that view's edges.
 */
describe('a chain through the views of an Autark node', () => {
  test("a pick into one view goes on out of that view's dot and the node's own, and not out of another view's", async () => {
    await renderFlow();
    await addNodes(makeNode('S', VEGA), makeNode('N', AUTARK), makeNode('P', VEGA), makeNode('Q', VEGA), makeNode('R', VEGA));
    await connect('S', 'N@city');
    await connect('N@city', 'P');
    await connect('N', 'Q');
    await connect('N@heights', 'R');

    await select('S', pick([1]));

    const reached = [of('S', pick([1]))];
    expectHeld({ N: [of('S', pick([1]), { toView: 'city' })], P: reached, Q: reached, R: [] });
  });

  // C and E each draw a map m and a plot p. C's map is linked to the chart B,
  // B to E's map, and E's map to the chart F; C's plot is linked to E's plot.
  test("a pick on C's map goes on through E's map to F, and a pick on C's plot then takes it from E and F", async () => {
    await renderFlow();
    await addNodes(makeNode('C', AUTARK), makeNode('B', VEGA), makeNode('E', AUTARK), makeNode('F', VEGA));
    await connect('C@m', 'B');
    await connect('B', 'E@m');
    await connect('E@m', 'F');
    await connect('C@p', 'E@p');

    const onMap = { 'autk_selection@m': autkPick([1], 1) };
    await select('C', onMap);
    expectHeld({
      B: [of('C', onMap, { fromView: 'm' })],
      E: [of('C', onMap, { fromView: 'm', toView: 'm' })],
      F: [of('C', onMap, { fromView: 'm' })],
    });

    // C is now linked straight to E for this selection, so the map's no longer goes along the chain through E.
    const onPlot = { 'autk_selection@p': autkPick([2], 1) };
    await select('C', { 'autk_selection@m': autkPick([1], 0), ...onPlot });
    expectHeld({
      B: [of('C', onMap, { fromView: 'm' })],
      E: [of('C', onPlot, { fromView: 'p', toView: 'p' })],
      F: [],
    });
  });
});
