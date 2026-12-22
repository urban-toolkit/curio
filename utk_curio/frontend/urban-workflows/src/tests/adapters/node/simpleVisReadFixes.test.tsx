/**
 * What Simple View shows while its inputs change (#1329, case 1):
 *
 * - A read that ends after a newer input arrived shows nothing, hands nothing
 *   on and sets no outcome. Before, the older input's rows came back.
 * - Wiring in a second node that has not run keeps the rows and the open tab,
 *   though the view's input is empty until that node runs. It did before too.
 */
import React from 'react';
import { act, fireEvent, render, within } from '@testing-library/react';
import type { UseNodeStateReturn } from '../../../registry/types';

jest.mock('reactflow', () => ({ useEdges: () => [{ source: 'up', target: 'view' }] }));
jest.mock('../../../providers/ProvenanceProvider', () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock('../../../providers/FlowProvider', () => ({
  useFlowContext: () => ({ nodeExecStatus: {}, workflowNameRef: { current: 'wf' }, updateDataNode: jest.fn(), edges: [] }),
}));
jest.mock('../../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
const mockFetchData = jest.fn();
jest.mock('../../../services/api', () => ({
  fetchData: (...a: any[]) => mockFetchData(...a),
  fetchPreviewData: jest.fn(() => Promise.reject(new Error('no preview in these tests'))),
}));
jest.mock('../../../utils/backendUrl', () => ({ backendUrl: () => 'http://backend.test' }));
jest.mock('../../../utils/authApi', () => ({ getToken: () => 'tok-123' }));

import { useSimpleVisBehavior } from '../../../adapters/node/simpleVisBehavior';
import { nodeInputFromSlots } from '../../../utils/inputSlots';

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));

/** A frame, column by column, in the envelope the sandbox hands one over in. */
function frame(rows: Record<string, unknown>[]) {
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  return {
    dataType: 'dataframe',
    data: Object.fromEntries(columns.map((c) => [c, Object.fromEntries(rows.map((row, i) => [i, row[c] ?? null]))])),
  };
}

const image = (name: string) => `https://example.test/${name}.png`;
const TREES = [{ species: 'oak', image_url: image('oak') }, { species: 'elm', image_url: image('elm') }];
const STATIONS = [{ station: 'Clark/Lake', image_url: image('clark') }, { station: 'Jackson', image_url: image('jackson') }];

function nodeState(): UseNodeStateReturn {
  return { setOutput: jest.fn() } as unknown as UseNodeStateReturn;
}

function View({ data, state }: { data: any; state: UseNodeStateReturn }) {
  return <>{useSimpleVisBehavior(data, state).contentComponent}</>;
}

/** The open tab's table, each row by its columns. */
function tableIn(container: HTMLElement) {
  const shown = container.querySelector('table[aria-label="tabular preview"]');
  if (!shown) return null;
  const columns = Array.from(shown.querySelectorAll('thead th')).map((th) => th.textContent ?? '');
  return Array.from(shown.querySelectorAll('tbody tr')).map((tr) => {
    const cells = Array.from(tr.querySelectorAll('td')).map((td) => td.textContent);
    return Object.fromEntries(columns.map((column, i) => [column, cells[i]]));
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  mockFetchData.mockReset();
  (global as any).fetch = jest.fn().mockResolvedValue({ ok: true, blob: () => Promise.resolve(new Blob()) });
  (global as any).URL.createObjectURL = jest.fn(() => 'blob:stub');
  (global as any).URL.revokeObjectURL = jest.fn();
});

describe('Simple View keeps the rows it shows while its inputs change', () => {
  /** What `/get` answers for each artifact. */
  const READ: Record<string, unknown> = {
    'art-stations': frame(STATIONS),
  };

  test('a read that ends after a newer input arrived shows nothing, hands nothing on and sets no outcome', async () => {
    let finishOld: (value: unknown) => void = () => undefined;
    mockFetchData.mockImplementation((id: string) => (id === 'art-old'
      ? new Promise((resolve) => { finishOld = resolve; })
      : Promise.resolve({ ...clone(READ[id] as object), filename: id })));
    const state = nodeState();
    const outputCallback = jest.fn();
    const data = { nodeId: 'view', input: frame(TREES), outputCallback, interactionsCallback: jest.fn() };
    const view = render(<View data={data} state={state} />);
    await act(async () => {});

    const older = { path: 'art-old', dataType: 'dataframe' };
    const newer = { path: 'art-stations', dataType: 'dataframe' };
    await act(async () => {
      view.rerender(<View data={{ ...data, input: older }} state={state} />);
    });
    await act(async () => {
      view.rerender(<View data={{ ...data, input: newer }} state={state} />);
    });
    expect(view.container.querySelector('#imageBox_content_view_0')?.textContent).toContain('Clark/Lake');

    await act(async () => {
      finishOld({ ...frame([{ species: 'birch', image_url: image('birch') }]), filename: 'art-old' });
    });

    expect(view.container.querySelector('#imageBox_content_view_0')?.textContent).toContain('Clark/Lake');
    expect(view.container.textContent).not.toContain('birch');
    expect(outputCallback.mock.calls.map((call) => call[1])).toEqual([newer]);
    const outcomes = (state.setOutput as jest.Mock).mock.calls.map((call) => call[0].content);
    expect(outcomes[outcomes.length - 1]).toEqual({ ...frame(STATIONS), filename: 'art-stations' });
  });

  test('guard: wiring in a second node that has not run keeps the rows and the open tab', async () => {
    const first = {
      dataType: 'dict',
      data: { trees: frame([{ species: 'oak' }]), stations: frame([{ station: 'Clark/Lake' }, { station: 'Jackson' }]) },
    };
    const state = nodeState();
    const outputCallback = jest.fn();
    const data = { nodeId: 'view', inputSlots: [first], input: nodeInputFromSlots([first], [0]), outputCallback, interactionsCallback: jest.fn() };
    const view = render(<View data={data} state={state} />);
    await act(async () => {});
    await act(async () => {
      fireEvent.click(within(view.getByTestId('simple-view-tabs')).getByText('stations'));
    });
    const openTab = () => view.getByTestId('simple-view-tabs').querySelector('.nav-link.active')?.textContent;
    const rows = [{ station: 'Clark/Lake' }, { station: 'Jackson' }];
    expect(openTab()).toBe('stations');
    expect(tableIn(view.container)).toEqual(rows);
    const outcomes = (state.setOutput as jest.Mock).mock.calls.length;

    // The new edge's circle holds no value yet, so the view reads no input,
    // though its first circle still holds the first node's.
    const circles = [first, ''];
    const input = nodeInputFromSlots(circles, [0, 1]);
    expect(input).toBe('');
    await act(async () => {
      view.rerender(<View data={{ ...data, inputSlots: circles, input }} state={state} />);
    });

    expect(openTab()).toBe('stations');
    expect(tableIn(view.container)).toEqual(rows);
    expect(outputCallback).not.toHaveBeenCalled();
    expect((state.setOutput as jest.Mock).mock.calls.length).toBe(outcomes);
  });
});
