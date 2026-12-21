/**
 * Simple View takes several inputs, a circle each (komar41's #1329, case 7),
 * and shows them as a Data Pool does (utils/inputTabs): a tab per table,
 * layer, raster or value, above the open one. One tab shows alone, with no
 * strip. A table is the pool's table (adapters/node/components/TabBodies): the
 * server's preview of the frame its input names, which says how many rows it
 * has. A raster's tab says what the raster is. A new input keeps the open tab
 * at its place, as a pool's does. With several inputs the view hands on the
 * bundle of them, and its outcome is what it read of each.
 */
import React from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import wire from '../../../utils/raster/rasterWire.cases.json';

const mockUpdateDataNode = jest.fn();
jest.mock('reactflow', () => ({ useEdges: () => [{ source: 'up', target: 'sv-1' }] }));
jest.mock('../../../providers/ProvenanceProvider', () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock('../../../providers/FlowProvider', () => ({
  useFlowContext: () => ({ workflowNameRef: { current: 'wf' }, updateDataNode: mockUpdateDataNode }),
}));
jest.mock('../../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
jest.mock('../../../services/api', () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));
jest.mock('../../../utils/backendUrl', () => ({ backendUrl: () => 'http://backend.test' }));
jest.mock('../../../utils/authApi', () => ({ getToken: () => 'tok-123' }));

import { useSimpleVisBehavior } from '../../../adapters/node/simpleVisBehavior';

const api = jest.requireMock('../../../services/api') as { fetchData: jest.Mock; fetchPreviewData: jest.Mock };

function Harness({ data, nodeState }: { data: any; nodeState: any }) {
  const { contentComponent } = useSimpleVisBehavior(data, nodeState);
  return <>{contentComponent}</>;
}

/** A frame, column by column, in the envelope the sandbox hands one over in. */
function frame(rows: Record<string, unknown>[]) {
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  return {
    dataType: 'dataframe',
    data: Object.fromEntries(columns.map((c) => [c, Object.fromEntries(rows.map((row, i) => [i, row[c] ?? null]))])),
  };
}

const TREES = frame([{ species: 'oak' }, { species: 'elm' }]);
const STATIONS = frame([{ station: 'Clark/Lake' }]);
const BLOCKS = frame([{ block: 'A' }, { block: 'B' }]);
const SHADE = frame([{ minutes: 40 }]);

const tabs = () => screen.getByTestId('simple-view-tabs');
const tabTitles = () => Array.from(tabs().querySelectorAll('.nav-link')).map((tab) => tab.textContent);
const openTab = () => tabs().querySelector('.nav-link.active')?.textContent;
/** The open tab's table, its rows' cells. */
const cells = () => Array.from(document.querySelectorAll('tbody tr')).map((tr) =>
  Array.from(tr.querySelectorAll('td')).map((td) => td.textContent));

const base = () => ({ nodeId: 'sv-1', outputCallback: jest.fn(), interactionsCallback: jest.fn() });

beforeEach(() => {
  api.fetchData.mockReset();
  api.fetchPreviewData.mockReset();
  api.fetchPreviewData.mockRejectedValue(new Error('no preview here'));
});

describe('Simple View with several inputs', () => {
  test('one frame shows alone, with no strip, as the server previews it: its first rows and how many it has', async () => {
    api.fetchData.mockResolvedValue(frame([{ trip: 1 }, { trip: 2 }, { trip: 3 }]));
    api.fetchPreviewData.mockResolvedValue({ ...frame([{ trip: 1 }, { trip: 2 }]), totalRows: 250 });
    render(<Harness data={{ ...base(), input: { path: 'art-trips', dataType: 'dataframe' } }} nodeState={{ setOutput: jest.fn() }} />);
    await act(async () => {});

    await waitFor(() => expect(screen.getByTestId('tabular-preview-row-notice')).toHaveTextContent('Showing first 2 of 250 rows'));
    expect(api.fetchPreviewData).toHaveBeenCalledWith('art-trips');
    expect(screen.getByRole('table', { name: 'tabular preview' })).toBeInTheDocument();
    expect(cells()).toEqual([['1'], ['2']]);
    expect(screen.queryByTestId('simple-view-tabs')).toBeNull();
  });

  test('two inputs show a tab each, and the open one\'s rows under them', async () => {
    const input = { dataType: 'outputs', data: [TREES, STATIONS] };
    render(<Harness data={{ ...base(), input }} nodeState={{ setOutput: jest.fn() }} />);

    expect(tabTitles()).toEqual(['Tab 1', 'Tab 2']);
    expect(openTab()).toBe('Tab 1');
    expect(cells()).toEqual([['oak'], ['elm']]);
    await act(async () => {
      fireEvent.click(within(tabs()).getByText('Tab 2'));
    });
    expect(openTab()).toBe('Tab 2');
    expect(cells()).toEqual([['Clark/Lake']]);
    expect(api.fetchData).not.toHaveBeenCalled();
  });

  test('with several inputs it hands on the bundle of them, and its outcome is what it read of each', async () => {
    api.fetchData.mockImplementation(async (id: string) => (id === 'art-trees' ? TREES : STATIONS));
    const nodeState = { setOutput: jest.fn() };
    const data = base();
    const view = render(<Harness data={{ ...data, input: '' }} nodeState={nodeState} />);
    const bundle = {
      dataType: 'outputs',
      data: [{ path: 'art-trees', dataType: 'dataframe' }, { path: 'art-stations', dataType: 'dataframe' }],
    };
    await act(async () => {
      view.rerender(<Harness data={{ ...data, input: bundle }} nodeState={nodeState} />);
    });

    await waitFor(() => expect(data.outputCallback).toHaveBeenCalledWith('sv-1', bundle));
    expect(nodeState.setOutput).toHaveBeenLastCalledWith({ code: 'success', content: { dataType: 'outputs', data: [TREES, STATIONS] } });
    expect(tabTitles()).toEqual(['Tab 1', 'Tab 2']);
    expect(api.fetchPreviewData).toHaveBeenCalledWith('art-trees');
  });

  test('a new input keeps the open tab at its place when it has one there, else opens the first', async () => {
    const nodeState = { setOutput: jest.fn() };
    const data = base();
    const view = render(<Harness data={{ ...data, input: { dataType: 'outputs', data: [TREES, STATIONS] } }} nodeState={nodeState} />);
    await act(async () => {
      fireEvent.click(within(tabs()).getByText('Tab 2'));
    });

    await act(async () => {
      view.rerender(<Harness data={{ ...data, input: { dataType: 'outputs', data: [BLOCKS, SHADE] } }} nodeState={nodeState} />);
    });
    expect(openTab()).toBe('Tab 2');
    expect(cells()).toEqual([['40']]);

    await act(async () => {
      view.rerender(<Harness data={{ ...data, input: BLOCKS }} nodeState={nodeState} />);
    });
    expect(screen.queryByTestId('simple-view-tabs')).toBeNull();
    expect(cells()).toEqual([['A'], ['B']]);
  });

  test("a raster's tab says it is a raster, and its size, bands and CRS", async () => {
    const heat = wire.cases[0].envelope;
    render(<Harness data={{ ...base(), input: { dataType: 'outputs', data: [TREES, heat] } }} nodeState={{ setOutput: jest.fn() }} />);

    expect(tabTitles()).toEqual(['Tab 1', 'heat']);
    await act(async () => {
      fireEvent.click(within(tabs()).getByText('heat'));
    });
    expect(screen.getByText('A raster')).toBeInTheDocument();
    const lines = Array.from(document.querySelectorAll('[data-curio-node-line]')).map((line) => line.textContent);
    expect(lines).toEqual(['4 by 3 cells · 1 band · Raster, EPSG:32616', 'Band: band_1']);
    expect(screen.queryByRole('table')).toBeNull();
  });
});
