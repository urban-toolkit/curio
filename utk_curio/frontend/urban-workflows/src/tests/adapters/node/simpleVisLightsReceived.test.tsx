/**
 * Simple View lights the rows a view linked to it picks (#1329, case 1), as a
 * chart linked straight to another lights them, with no Data Pool: it matches
 * the selections it receives (`data.interactions`) against the rows its open
 * tab shows, with the matcher such a chart uses (utils/selectionMatch). A
 * table tints the rows lit; a card is lit by a received selection or by the
 * flag a Data Pool set on its row. Receiving a selection hands nothing on:
 * the view tells the flow nothing, writes nothing on its rows, keeps its
 * outcome, and keeps its body, so the node stays on the tab it shows.
 */
import React from 'react';
import { act, fireEvent, render, waitFor, within } from '@testing-library/react';
import type { NodeBehaviorData, UseNodeStateReturn } from '../../../registry/types';
import { NodeType, VisInteractionType } from '../../../constants';

jest.mock('reactflow', () => ({ useEdges: () => [{ source: 'up', target: 'sv-1' }] }));
jest.mock('../../../providers/ProvenanceProvider', () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
// One flow for every render, as the provider's context is: the view's writes,
// and so its body, keep their identity from render to render.
const mockFlow = { nodeExecStatus: {}, workflowNameRef: { current: 'wf' }, updateDataNode: jest.fn(), edges: [] };
jest.mock('../../../providers/FlowProvider', () => ({
  useFlowContext: () => mockFlow,
}));
jest.mock('../../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
jest.mock('../../../services/api', () => ({
  fetchData: jest.fn(),
  fetchPreviewData: jest.fn(() => Promise.reject(new Error('no preview in these tests'))),
  fetchRaster: jest.fn(),
}));
jest.mock('../../../services/nodeRuntimeReport', () => ({ reportNodeRuntime: jest.fn() }));
jest.mock('../../../utils/backendUrl', () => ({ backendUrl: () => 'http://backend.test' }));
jest.mock('../../../utils/authApi', () => ({ getToken: () => 'tok-123' }));

import { useSimpleVisBehavior } from '../../../adapters/node/simpleVisBehavior';
import { useDataPoolBehavior } from '../../../adapters/node/dataPoolBehavior';
import { TabularPreviewTable } from '../../../components/tables/TabularPreviewTable';

/** A frame, column by column, in the envelope the sandbox hands one over in. */
function frame(rows: Record<string, unknown>[]) {
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  return {
    dataType: 'dataframe',
    data: Object.fromEntries(columns.map((c) => [c, Object.fromEntries(rows.map((row, i) => [i, row[c] ?? null]))])),
  };
}

/** Readings of units, in the order they were taken: a row's place says nothing of its unit. */
const READINGS = [
  { reading: '104-1', unit_id: 104, level: 7 },
  { reading: '101-1', unit_id: 101, level: 4 },
  { reading: '103-1', unit_id: 103, level: 6 },
  { reading: '102-1', unit_id: 102, level: 5 },
  { reading: '103-2', unit_id: 103, level: 7 },
  { reading: '101-2', unit_id: 101, level: 5 },
];

/** Two tables of units, each in an order of its own. */
const NORTH = [{ reading: 'n-103', unit_id: 103 }, { reading: 'n-101', unit_id: 101 }, { reading: 'n-104', unit_id: 104 }];
const SOUTH = [{ reading: 's-101', unit_id: 101 }, { reading: 's-102', unit_id: 102 }, { reading: 's-103', unit_id: 103 }];

/** The selection of the view *nodeId*, as the flow hands it to a view linked to it. */
const from = (nodeId: string, details: Record<string, unknown>, priority = 1) => ({ nodeId, details, priority });

const point = (data: unknown[]) => ({ type: VisInteractionType.POINT, data, priority: 1 });

/** A pick on an Autark map of the row at *row* of its table *table*. */
const onMap = (table: string, row: number) =>
  from('map', { autk_selection: { ...point([row]), source: NodeType.AUTK_GRAMMAR, layerRef: table } });

function nodeState(): UseNodeStateReturn {
  return { setOutput: jest.fn() } as unknown as UseNodeStateReturn;
}

/** Renders the view's body, keeping each one it renders in *bodies*. */
function View({ data, state, bodies }: { data: any; state: UseNodeStateReturn; bodies?: unknown[] }) {
  const { contentComponent } = useSimpleVisBehavior(data, state);
  bodies?.push(contentComponent);
  return <>{contentComponent}</>;
}

/** The view on *input*, and a way to hand it what reaches it. */
async function openView(input: unknown) {
  const state = nodeState();
  const bodies: unknown[] = [];
  const data = { nodeId: 'sv-1', input, outputCallback: jest.fn(), interactionsCallback: jest.fn() };
  const view = render(<View data={data} state={state} bodies={bodies} />);
  await act(async () => {});
  const receive = async (interactions: unknown[]) => {
    await act(async () => {
      view.rerender(<View data={{ ...data, interactions }} state={state} bodies={bodies} />);
    });
  };
  const open = async (tab: string) => {
    await act(async () => {
      fireEvent.click(within(view.getByTestId('simple-view-tabs')).getByText(tab));
    });
  };
  return { view, data, state, bodies, receive, open };
}

const tableOf = (container: HTMLElement) => container.querySelector('table[aria-label="tabular preview"]') as HTMLElement;

/** The first cell of each row the table lights, in row order. */
const litIn = (container: HTMLElement) =>
  Array.from(tableOf(container).querySelectorAll('tbody tr[data-curio-lit="true"]'))
    .map((row) => row.querySelector('td')?.textContent);

/** Stands in for the pictures the cards load. */
function drawPictures() {
  (global as any).fetch = jest.fn().mockResolvedValue({ ok: true, blob: () => Promise.resolve(new Blob()) });
  (global as any).URL.createObjectURL = jest.fn(() => 'blob:stub');
  (global as any).URL.revokeObjectURL = jest.fn();
}
const card = (index: number) => document.getElementById(`imageBox_content_sv-1_${index}`);
/** What a card lit wears. */
const RED = { border: '3px solid rgb(255, 0, 0)' };
/** *rows*, each with a picture of its own, as a frame. */
const pictured = (rows: Record<string, unknown>[]) =>
  frame(rows.map((row) => ({ ...row, image_url: `https://example.test/${row.reading}.png` })));
/** The places of the cards lit among the first *count*. */
const cardsLit = (count: number) =>
  Array.from({ length: count }, (_, index) => index).filter((index) => getComputedStyle(card(index)!).border === RED.border);

describe('Simple View lights the rows a linked view picks', () => {
  beforeEach(() => jest.clearAllMocks());

  test("a Vega-Lite chart's point select over fields lights every row that holds the value, tinted", async () => {
    const { view, receive } = await openView(frame(READINGS));
    expect(litIn(view.container)).toEqual([]);

    await receive([from('chart', { pick: point([{ unit_id: 103 }]) })]);

    expect(litIn(view.container)).toEqual(['103-1', '103-2']);
    for (const row of Array.from(tableOf(view.container).querySelectorAll('tbody tr[data-curio-lit="true"]'))) {
      expect(row).toHaveStyle({ backgroundColor: '#FDECEC' });
    }
  });

  test("an Autark view's pick named by its selectFields lights the rows that hold the values", async () => {
    const { view, receive } = await openView(frame(READINGS));

    await receive([from('map', {
      autk_selection: { ...point([{ unit_id: 101 }]), source: NodeType.AUTK_GRAMMAR, layerRef: 'input_0' },
    })]);

    expect(litIn(view.container)).toEqual(['101-1', '101-2']);
  });

  test("a brush's interval lights the rows within its bounds", async () => {
    const { view, receive } = await openView(frame(READINGS));

    await receive([from('chart', { brush: { type: VisInteractionType.INTERVAL, data: { level: [5, 6] }, priority: 1 } })]);

    expect(litIn(view.container)).toEqual(['103-1', '102-1', '101-2']);
  });

  test('a click a chart names by row position lights the row at that place', async () => {
    const { view, receive } = await openView(frame(READINGS));

    await receive([from('chart', { pick: point([1]) })]);

    expect(litIn(view.container)).toEqual(['101-1']);
  });

  test('of two charts linked to it, the newest selection lights: B picks after A, and only B\'s rows light', async () => {
    const { view, receive } = await openView(frame(READINGS));

    await receive([from('A', { pick: point([{ unit_id: 103 }]) })]);
    expect(litIn(view.container)).toEqual(['103-1', '103-2']);

    // The flow hands each view the selection made last
    // (providers/flow/useInteractions `applyNewInteractions`); one that hands
    // the older too, at priority 0, lights the newest alone as well.
    await receive([from('B', { pick: point([{ unit_id: 101 }]) })]);
    expect(litIn(view.container)).toEqual(['101-1', '101-2']);
    await receive([from('A', { pick: point([{ unit_id: 103 }]) }, 0), from('B', { pick: point([{ unit_id: 101 }]) })]);
    expect(litIn(view.container)).toEqual(['101-1', '101-2']);
  });

  test('with no selection received no row is lit, and a selection taken away leaves the table as it was drawn', async () => {
    const { view, receive } = await openView(frame(READINGS));
    const drawn = tableOf(view.container).outerHTML;
    expect(tableOf(view.container).querySelector('[data-curio-lit]')).toBeNull();
    expect(tableOf(view.container).querySelector('tbody tr[style]')).toBeNull();

    await receive([from('chart', { pick: point([{ unit_id: 103 }]) })]);
    expect(litIn(view.container)).toEqual(['103-1', '103-2']);

    await receive([]);
    // React takes a tint away by emptying the row's style, which leaves the
    // attribute behind, empty: the table is otherwise the one drawn.
    expect(tableOf(view.container).querySelector('[data-curio-lit]')).toBeNull();
    for (const row of Array.from(tableOf(view.container).querySelectorAll('tbody tr'))) {
      expect((row as HTMLElement).style.backgroundColor).toBe('');
    }
    const unstyled = (html: string) => html.split(' style=""').join('');
    expect(unstyled(tableOf(view.container).outerHTML)).toBe(unstyled(drawn));
  });

  test('a tab opened matches the selection again, against the rows that tab shows', async () => {
    const { view, receive, open } = await openView({ dataType: 'dict', data: { north: frame(NORTH), south: frame(SOUTH) } });
    await receive([from('chart', { pick: point([{ unit_id: 103 }]) })]);
    expect(litIn(view.container)).toEqual(['n-103']);

    await open('south');

    expect(litIn(view.container)).toEqual(['s-103']);
  });

  test("a map's pick by row lights the tab of the table it was made on, and no row at its place in another tab", async () => {
    const { view, receive, open } = await openView({ dataType: 'dict', data: { north: frame(NORTH), south: frame(SOUTH) } });

    await receive([onMap('south', 1)]);
    expect(litIn(view.container)).toEqual([]);
    await open('south');
    expect(litIn(view.container)).toEqual(['s-102']);

    await receive([onMap('north', 1)]);
    expect(litIn(view.container)).toEqual([]);
    await open('north');
    expect(litIn(view.container)).toEqual(['n-101']);
  });

  test("guard: a map's pick by row lights the same row in the tab of a table made from the picked one", async () => {
    const shaded = SOUTH.map((row, shade) => ({ ...row, shade }));
    const { view, receive, open } = await openView({ dataType: 'dict', data: { south: frame(SOUTH), shaded: frame(shaded) } });

    await receive([onMap('south', 1)]);
    expect(litIn(view.container)).toEqual(['s-102']);
    await open('shaded');
    expect(litIn(view.container)).toEqual(['s-102']);
  });

  test("a map's pick by row lights the card of the table it was made on, and no card at its place in another tab", async () => {
    drawPictures();
    const { receive, open } = await openView({ dataType: 'dict', data: { north: pictured(NORTH), south: pictured(SOUTH) } });

    await receive([onMap('south', 1)]);
    expect(card(1)).not.toHaveStyle(RED);
    await open('south');
    expect(card(0)).not.toHaveStyle(RED);
    expect(card(1)).toHaveStyle(RED);
    expect(card(2)).not.toHaveStyle(RED);
  });

  // The flow hands a view linked straight to another its own selection back
  // (providers/flow/interactionRoutes `ownRoutes`). A click names a row, and no
  // table: the view knows the tab it was made on.
  test('a card clicked in the view lights on the tab it was clicked on, and no card at its place in another tab', async () => {
    drawPictures();
    const { data, receive, open } = await openView({ dataType: 'dict', data: { north: pictured(NORTH), south: pictured(SOUTH) } });
    /** A click on the card at *index*, which the view tells the flow, and gets back. */
    const click = async (index: number) => {
      await act(async () => { fireEvent.click(card(index)!); });
      const [details, told] = data.interactionsCallback.mock.calls.slice(-1)[0];
      expect([details, told]).toEqual([{ images_click: { ...point([index]), source: NodeType.VIS_SIMPLE } }, 'sv-1']);
      await receive([from('sv-1', details)]);
    };
    await open('south');
    await click(1);
    expect(cardsLit(3)).toEqual([1]);
    await open('north');
    expect(cardsLit(3)).toEqual([]);
    await open('south');
    expect(cardsLit(3)).toEqual([1]);

    // The card at the same place on the other tab: a click of its own.
    await open('north');
    await click(1);
    expect(cardsLit(3)).toEqual([1]);
    await open('south');
    expect(cardsLit(3)).toEqual([]);

    // Another view's click by row names no table either: it lights the row at that place, as before.
    await receive([from('chart', { pick: point([2]) })]);
    expect(cardsLit(3)).toEqual([2]);
    await open('north');
    expect(cardsLit(3)).toEqual([2]);
  });

  test("cards light the rows a received selection picks, and the rows a Data Pool flagged", async () => {
    drawPictures();
    const rows = [
      { image_url: 'https://example.test/a.png', unit_id: 101, interacted: '1' },
      { image_url: 'https://example.test/b.png', unit_id: 102, interacted: '0' },
      { image_url: 'https://example.test/c.png', unit_id: 103, interacted: '0' },
      { image_url: 'https://example.test/d.png', unit_id: 104, interacted: '0' },
    ];
    const { receive } = await openView(frame(rows));
    expect(card(0)).toHaveStyle(RED);
    expect(card(2)).not.toHaveStyle(RED);

    await receive([from('chart', { pick: point([{ unit_id: 103 }]) })]);

    expect(card(0)).toHaveStyle(RED);
    expect(card(1)).not.toHaveStyle(RED);
    expect(card(2)).toHaveStyle(RED);
    expect(card(3)).not.toHaveStyle(RED);
  });

  test('a selection received is handed on to no view, written on none of its rows, and leaves its outcome', async () => {
    const input = frame(READINGS);
    const { view, data, state, receive } = await openView(input);
    const told = data.interactionsCallback.mock.calls.length;
    const handed = data.outputCallback.mock.calls.length;
    const outcomes = (state.setOutput as jest.Mock).mock.calls.length;

    await receive([from('chart', { pick: point([{ unit_id: 103 }]) })]);

    expect(litIn(view.container)).toEqual(['103-1', '103-2']);
    expect(data.interactionsCallback.mock.calls.length).toBe(told);
    expect(data.outputCallback.mock.calls.length).toBe(handed);
    expect((state.setOutput as jest.Mock).mock.calls.length).toBe(outcomes);
    expect(input).toEqual(frame(READINGS));
  });

  test('a selection received leaves the view\'s body as it was, so the node stays on the tab it shows', async () => {
    const { view, bodies, receive } = await openView(frame(READINGS));
    const body = bodies[bodies.length - 1];

    await receive([from('chart', { pick: point([{ unit_id: 103 }]) })]);

    expect(litIn(view.container)).toEqual(['103-1', '103-2']);
    expect(bodies[bodies.length - 1]).toBe(body);
  });
});

describe('the shared table tints only the rows it is told are lit', () => {
  const rows = READINGS.map(({ reading, level }) => ({ reading, level }));
  const rowsOf = (container: HTMLElement) => Array.from(container.querySelectorAll('tbody tr')).map((row) => row.outerHTML);

  test('told no lit row, it draws every row as it does untold', () => {
    const untold = render(<TabularPreviewTable rows={rows} rowKeyPrefix="t" />).container.innerHTML;
    const none = render(<TabularPreviewTable rows={rows} rowKeyPrefix="t" litRows={new Set()} />).container.innerHTML;

    expect(none).toBe(untold);
  });

  test('a lit row is tinted and marked, and every other row is drawn as untold', () => {
    const untold = rowsOf(render(<TabularPreviewTable rows={rows} rowKeyPrefix="t" />).container);
    const lit = render(<TabularPreviewTable rows={rows} rowKeyPrefix="t" litRows={new Set([2])} />).container;
    const drawn = rowsOf(lit);

    expect(drawn.filter((_, index) => index !== 2)).toEqual(untold.filter((_, index) => index !== 2));
    const row = lit.querySelectorAll('tbody tr')[2];
    expect(row).toHaveAttribute('data-curio-lit', 'true');
    expect(row).toHaveStyle({ backgroundColor: '#FDECEC' });
    expect(lit.querySelectorAll('tbody tr[data-curio-lit]')).toHaveLength(1);
  });
});

describe("a Data Pool's table lights nothing it receives", () => {
  function Pool({ data }: { data: NodeBehaviorData }) {
    const [state] = React.useState(nodeState);
    return <>{useDataPoolBehavior(data, state).contentComponent}</>;
  }

  test('it shows the flags its selection sets, and tints no row', async () => {
    const outputCallback = jest.fn();
    const data = {
      nodeId: 'pool-1',
      nodeType: 'curio.builtin/data-pool@1',
      input: frame(READINGS),
      outputCallback,
      propagationCallback: jest.fn(),
      interactionsCallback: jest.fn(),
    } as unknown as NodeBehaviorData;
    const pool = render(<Pool data={data} />);
    await waitFor(() => expect(outputCallback).toHaveBeenCalledTimes(1));

    await act(async () => {
      pool.rerender(<Pool data={{ ...data, interactions: [from('chart', { pick: point([{ unit_id: 103 }]) })] } as unknown as NodeBehaviorData} />);
    });
    await waitFor(() => expect(outputCallback).toHaveBeenCalledTimes(2));

    const flagged = outputCallback.mock.calls[1][1];
    expect(Object.values(flagged.data.interacted)).toEqual(['0', '0', '1', '0', '1', '0']);
    expect(pool.container.querySelector('[data-curio-lit]')).toBeNull();
  });
});
