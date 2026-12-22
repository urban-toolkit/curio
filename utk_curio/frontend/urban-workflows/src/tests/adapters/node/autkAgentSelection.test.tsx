/**
 * An agent's selection in an Autark node's view (the View Analyst's
 * `view.select`): the entry the dataflow holds for the view, `*` for a node
 * of one view, else the view's `id`, goes into the view over the rows this
 * tab's input holds, on the layer whose key columns (`selectFields`) name the
 * entry's field. The map lights the positions a pick on those rows names, as
 * the pick lights them, and the node sends the selection the pick would send,
 * marked as the agent's (utils/references/agentSelections), so linked views
 * light it by their own routes. A person's pick takes its place in that tab
 * alone, until Show; taken off, the view goes back to the pick it held before.
 *
 * The grammar is the stand-in of _support/autkNodeMocks; the units are
 * _support/keyedSelections' fixture, drawn on the map in an order of its own.
 */
import { act } from '@testing-library/react';

jest.mock('../../../providers/FlowProvider', () => require('../../_support/autkNodeMocks').flowProviderModule);
jest.mock('../../../providers/ToastProvider', () => require('../../_support/autkNodeMocks').toastProviderModule);
jest.mock('../../../services/api', () => require('../../_support/autkNodeMocks').apiModule);
jest.mock('../../../JavaScriptInterpreter', () => ({
  JavaScriptInterpreter: class { },
}));
jest.mock(
  '@urban-toolkit/autk-grammar',
  () => require('../../_support/autkNodeMocks').autkGrammarModule,
  { virtual: true },
);
jest.mock('@urban-toolkit/autk-compute', () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });

import { NodeType, VisInteractionType } from '../../../constants';
import {
  AGENT_CHANGE,
  NODE_VIEW,
  agentSelectionStatus,
  resetAgentSelections,
  showAgentSelection,
} from '../../../utils/references/agentSelections';
import { DRAWN_AGAIN } from '../../../utils/references/selectionTags';
import { flowDashboard, grammarRuns as mockRuns, resetAutkNodeMocks } from '../../_support/autkNodeMocks';
import { lastSelection, mountAutkNode, stubWebGpu, unstubWebGpu, type MountedAutkNode } from '../../_support/autkNode';
import { UNIT_ROW, drawnAt, unitsCollection } from '../../_support/keyedSelections';

const NODE = 'map-1';
const KEYED_MAP = {
  map: { layerRefs: [{ dataRef: 'input_0', getFnv: 'height', isPick: true, selectFields: ['unit_id'] }] },
};

/** The View Analyst's selection of the units *units*, asked for by Ana. */
const entry = (units: number[], changeId = 'change-1') => ({
  field: 'unit_id', values: units, agent: 'View Analyst', coord: 'agent.curio.view-analyst@1',
  attachmentId: 'att-1', changeId, asker: { account: '7', name: 'Ana' }, at: '2026-12-19T20:15:00Z',
});
/** Where the map draws unit *unit*: the position a pick on it names. */
const unitAt = (unit: number) => drawnAt(UNIT_ROW[unit]);
/** The select a pick on the units *units* sends. */
const picked = (units: number[]) => ({
  type: VisInteractionType.POINT,
  data: units.map((unit_id) => ({ unit_id })),
  priority: 1,
  source: NodeType.AUTK_GRAMMAR,
  layerRef: 'input_0',
});

/** Lets the node's highlight sync, which reads its input again, end. */
const lit = () => act(async () => {
  await new Promise((resolve) => setTimeout(resolve, 0));
});

/** The node over the units, with the node data *data*, after a run of *spec* that drew. */
async function drawn(spec: object, data: Record<string, unknown> = {}, nodeId = NODE): Promise<MountedAutkNode> {
  const node = mountAutkNode(nodeId, unitsCollection(), { data });
  await node.run(spec);
  expect(node.lastOutput()).toEqual({ code: 'success', content: '' });
  await lit();
  return node;
}
/** The data that brings *selections* as the dataflow's doc does, and the node read it again. */
async function bring(node: MountedAutkNode, data: Record<string, unknown>, selections: unknown) {
  data.sharedSelections = selections;
  node.rerender();
  await lit();
}
const lastHighlight = (run = mockRuns[mockRuns.length - 1]) => run.highlights[run.highlights.length - 1];

beforeEach(() => {
  resetAutkNodeMocks();
  resetAgentSelections();
  stubWebGpu();
});

afterEach(unstubWebGpu);

describe("an agent's selection in an Autark node's map", () => {
  test("lights the positions a pick on its rows names, and is sent as that pick is, marked as the agent's", async () => {
    // A person's pick on unit 103, in a node of its own.
    const picker = await drawn(KEYED_MAP, {}, 'map-0');
    act(() => mockRuns[0].pick([unitAt(103)]));
    expect(lastSelection(picker)).toEqual(picked([103]));

    const node = await drawn(KEYED_MAP, { sharedSelections: { [NODE_VIEW]: entry([103]) } });

    expect(lastHighlight(mockRuns[1])).toEqual(['input_0', [unitAt(103)]]);
    expect(lastSelection(node)).toEqual({ ...lastSelection(picker), [AGENT_CHANGE]: 'change-1' });
    expect(agentSelectionStatus(NODE, NODE_VIEW)).toEqual({ changeId: 'change-1', state: 'shown', here: 1, kind: 'map' });
  });

  test("counts here the values this tab's rows hold", async () => {
    // Unit 999 is no row of this tab's input.
    await drawn(KEYED_MAP, { sharedSelections: { [NODE_VIEW]: entry([103, 105, 999]) } });
    expect(agentSelectionStatus(NODE, NODE_VIEW)).toEqual(expect.objectContaining({ state: 'shown', here: 2 }));
    expect([...lastHighlight()[1]].sort()).toEqual([unitAt(103), unitAt(105)].sort());
  });

  test('brought after the node drew, goes into the map as it stands; taken off, the map goes back to the pick it held', async () => {
    const data: Record<string, unknown> = {};
    const node = await drawn(KEYED_MAP, data);
    act(() => mockRuns[0].pick([unitAt(101)]));
    expect(lastSelection(node)).toEqual(picked([101]));

    await bring(node, data, { [NODE_VIEW]: entry([103]) });
    expect(mockRuns).toHaveLength(1);
    expect(lastHighlight()).toEqual(['input_0', [unitAt(103)]]);
    expect(lastSelection(node)).toEqual({ ...picked([103]), [AGENT_CHANGE]: 'change-1' });

    await bring(node, data, {});
    expect(lastSelection(node)).toEqual({ ...picked([101]), [AGENT_CHANGE]: null });
    expect(lastHighlight()).toEqual(['input_0', [unitAt(101)]]);
    expect(agentSelectionStatus(NODE, NODE_VIEW)).toBeUndefined();
  });

  test("a person's pick takes its place in this tab alone, and Show puts it back", async () => {
    const node = await drawn(KEYED_MAP, { sharedSelections: { [NODE_VIEW]: entry([103]) } });

    act(() => mockRuns[0].pick([unitAt(101)]));
    expect(lastSelection(node)).toEqual(picked([101]));
    expect(agentSelectionStatus(NODE, NODE_VIEW)).toEqual({ changeId: 'change-1', state: 'dismissed', here: 1, kind: 'map' });

    await act(async () => {
      showAgentSelection(NODE, NODE_VIEW);
    });
    await lit();
    expect(lastSelection(node)).toEqual({ ...picked([103]), [AGENT_CHANGE]: 'change-1' });
    expect(lastHighlight()).toEqual(['input_0', [unitAt(103)]]);
    expect(agentSelectionStatus(NODE, NODE_VIEW)).toEqual(expect.objectContaining({ state: 'shown' }));
  });

  test('drawn again, the map shows it again, and the empty select its draw sends is no person\'s', async () => {
    const node = await drawn(KEYED_MAP, { sharedSelections: { [NODE_VIEW]: entry([103]) } });
    const before = node.interactions.mock.calls.length;

    await node.run(KEYED_MAP);
    await lit();

    // Both are the draw's: a linked view keeps a newer click of another view.
    const sent = node.interactions.mock.calls.slice(before).map(([details]) => details.autk_selection);
    expect(sent[0]).toEqual({
      type: VisInteractionType.UNDETERMINED, data: [], priority: 1, source: NodeType.AUTK_GRAMMAR,
      layerRef: 'input_0', [DRAWN_AGAIN]: true, [AGENT_CHANGE]: null,
    });
    expect(sent[sent.length - 1]).toEqual({ ...picked([103]), [DRAWN_AGAIN]: true, [AGENT_CHANGE]: 'change-1' });
    expect(lastHighlight(mockRuns[1])).toEqual(['input_0', [unitAt(103)]]);
  });

  test("a layer whose key columns do not name the entry's field shows none, and says so", async () => {
    const node = await drawn(
      { map: { layerRefs: [{ dataRef: 'input_0', getFnv: 'height', isPick: true }] } },
      { sharedSelections: { [NODE_VIEW]: entry([103]) } },
    );
    expect(agentSelectionStatus(NODE, NODE_VIEW)).toEqual({ changeId: 'change-1', state: 'gone', here: null, kind: 'map' });
    expect(node.interactions.mock.calls.some(([details]) => details?.autk_selection?.[AGENT_CHANGE] !== undefined)).toBe(false);
    expect(mockRuns[0].highlights.some(([, positions]) => positions.includes(unitAt(103)))).toBe(false);
  });

  test('the dashboard page shows none', async () => {
    flowDashboard.on = true;
    const node = mountAutkNode(NODE, unitsCollection(), { data: { sharedSelections: { [NODE_VIEW]: entry([103]) } } });
    await node.run(KEYED_MAP);
    await lit();
    expect(mockRuns).toHaveLength(1);
    expect(agentSelectionStatus(NODE, NODE_VIEW)).toBeUndefined();
    expect(node.interactions.mock.calls.some(([details]) => details?.autk_selection?.[AGENT_CHANGE] !== undefined)).toBe(false);
    expect(mockRuns[0].highlights.some(([, positions]) => positions.includes(unitAt(103)))).toBe(false);
  });
});

describe("an agent's selection in one view of an Autark node of several", () => {
  const TWO_VIEWS = {
    map: { id: 'city', layerRefs: [{ dataRef: 'input_0', getFnv: 'height', isPick: true, selectFields: ['unit_id'] }] },
    plot: { dataRef: 'input_0', mark: 'bar', axis: ['height'], events: ['brushX'] },
  };

  test("named by the view's id, lights that map and is sent under its key", async () => {
    const node = await drawn(TWO_VIEWS, { sharedSelections: { city: entry([103]) } });

    const run = mockRuns[0];
    expect(run.calls).toContainEqual(['map', 'input_0', [unitAt(103)], 0]);
    const sent = node.interactions.mock.calls[node.interactions.mock.calls.length - 1][0];
    expect(sent['autk_selection@city']).toEqual({ ...picked([103]), [AGENT_CHANGE]: 'change-1' });
    expect(agentSelectionStatus(NODE, 'city')).toEqual(expect.objectContaining({ state: 'shown', here: 1 }));
    // An entry for the node's one view names no view of a node of several.
    expect(agentSelectionStatus(NODE, NODE_VIEW)).toBeUndefined();
  });

  // The flow reads the last report of a moment: the one that puts the agent's
  // selection back says the brush is gone too.
  test('put back by a draw, it is told with the brush the draw took off the other view, and a brush after it with no mark', async () => {
    const node = await drawn(TWO_VIEWS, { sharedSelections: { city: entry([103]) } });
    act(() => mockRuns[0].brushOn('input_0', [1, 2]));
    const lastSent = () => node.interactions.mock.calls[node.interactions.mock.calls.length - 1][0];
    const plot = Object.keys(lastSent()).find((key) => key !== 'autk_selection@city') as string;
    expect(lastSent()[plot]).toEqual(expect.objectContaining({ type: VisInteractionType.POINT, priority: 1 }));

    await node.run(TWO_VIEWS);
    await lit();

    expect(lastSent()).toEqual({
      'autk_selection@city': { ...picked([103]), [DRAWN_AGAIN]: true, [AGENT_CHANGE]: 'change-1' },
      [plot]: {
        type: VisInteractionType.UNDETERMINED, data: [], priority: 0, source: NodeType.AUTK_GRAMMAR,
        layerRef: 'input_0', [DRAWN_AGAIN]: true,
      },
    });

    act(() => mockRuns[1].brushOn('input_0', [2]));
    expect(lastSent()).toEqual({
      'autk_selection@city': { ...picked([103]), priority: 0, [AGENT_CHANGE]: 'change-1' },
      [plot]: expect.objectContaining({ type: VisInteractionType.POINT, priority: 1 }),
    });
    expect(lastSent()[plot]).not.toHaveProperty(DRAWN_AGAIN);
  });
});
