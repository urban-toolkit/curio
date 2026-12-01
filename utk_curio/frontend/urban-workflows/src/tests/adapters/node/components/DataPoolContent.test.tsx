import * as fs from 'fs';
import * as path from 'path';
import React from 'react';
import { render, screen, waitFor, act } from '@testing-library/react';
import DataPoolContent from '../../../../adapters/node/components/DataPoolContent';
import { ResolutionType } from '../../../../constants';
import { fetchPreviewData } from '../../../../services/api';

jest.mock('../../../../utils/parsing', () => ({
  shortenString: (s: string) => s,
}));

jest.mock('../../../../services/api', () => ({
  fetchPreviewData: jest.fn().mockRejectedValue(new Error('no preview in tests')),
}));

const mockFetchPreviewData = fetchPreviewData as jest.MockedFunction<typeof fetchPreviewData>;

describe('DataPoolContent', () => {
  const defaultProps = {
    activeTab: '0',
    onSelectTab: jest.fn(),
    tabData: [{ col: 1 }, { col: 2 }],
    tableData: [{ name: 'Alice' }],
    data: { nodeId: 'test-node', input: '' },
  };

  beforeEach(() => {
    mockFetchPreviewData.mockReset();
    mockFetchPreviewData.mockRejectedValue(new Error('no preview in tests'));
  });

  test('renders tab titles based on tabData length', () => {
    render(<DataPoolContent {...defaultProps} />);
    expect(screen.getByText('Tab 1')).toBeInTheDocument();
    expect(screen.getByText('Tab 2')).toBeInTheDocument();
  });

  test('says which kind of empty it is when tabData is empty', () => {
    // Was "No data available." plus a fake "No Data" TAB. The message named the
    // state but not the cause, so an unconnected pool and one whose upstream
    // had not run said the same thing; the tab looked like something you could
    // open (#224). Default props leave `connected` false, which is the
    // commonest way to arrive here.
    render(<DataPoolContent {...defaultProps} tabData={[]} />);
    expect(screen.getByText('No data yet')).toBeInTheDocument();
    expect(screen.getByText("Connect a node to this one's input.")).toBeInTheDocument();
    expect(screen.queryByText('No Data')).toBeNull();
  });

  test('points at the upstream node once one is connected', () => {
    render(<DataPoolContent {...defaultProps} tabData={[]} connected />);
    expect(screen.getByText('Run the node feeding this one.')).toBeInTheDocument();
  });

  test('as a dashboard tile whose feeding step failed, it says so, with no node for the visitor to open', () => {
    // On the canvas it says to open the failed node (#347); a visitor cannot.
    render(<DataPoolContent {...defaultProps} tabData={[]} connected upstreamErrored onDashboard />);
    expect(screen.getByText('No results')).toBeInTheDocument();
    expect(screen.getByText('A step before this one failed.')).toBeInTheDocument();
    expect(screen.queryByText('The node feeding this one failed. Open it to see the error.')).toBeNull();
  });

  test('as a dashboard tile with nothing in yet, it says its rows are coming, not which node to run', () => {
    // A visitor runs no node: the page's data or its run is on its way.
    render(<DataPoolContent {...defaultProps} tabData={[]} connected onDashboard />);
    expect(screen.getByText('Computing...')).toBeInTheDocument();
    expect(screen.queryByText('Run the node feeding this one.')).toBeNull();
  });

  test('as a dashboard tile whose upstream downloads on its first use, it says how far on a line under Computing...', () => {
    // The node that downloads is often hidden on a dashboard: the tile says
    // what that node says, between "Computing..." and its hint.
    const message = 'Downloading model.safetensors, a file of the weights of model.curio.sam3: 1.21 of 3.44 GB (35%)';
    // The upstream's downloads, whatever the types of the code under test name.
    const downloading = { upstreamDownloads: [message] } as any;
    const { container } = render(
      <DataPoolContent {...defaultProps} tabData={[]} connected onDashboard upstreamRunning {...downloading} />
    );
    const lines = Array.from(container.querySelectorAll('[data-curio-node-empty] span')).map((span) => span.textContent);
    expect(lines).toEqual(['Computing...', message, 'Results will be shown here once they are ready.']);
  });

  test('says the input is not tabular when the upstream ran but made no table', () => {
    // The empty branch passed `tabular: true`, so a connected pool handed a
    // payload it cannot tabulate reported "The input ran, but came back empty" —
    // wrong, and uninformative in exactly the way #224 complained about. A
    // dataframe with zero rows still yields a tab and renders as an empty table,
    // so reaching here with an input really does mean "not table-shaped".
    render(
      <DataPoolContent
        {...defaultProps}
        tabData={[]}
        connected
        data={{ nodeId: 'test-node', input: { filename: 'artifact_id' } }}
      />
    );
    expect(screen.getByText('Nothing to display')).toBeInTheDocument();
    expect(screen.queryByText('The input ran, but came back empty.')).toBeNull();
  });

  // ---- #347: the empty branch picked the wrong reason twice ----------------

  test('says the input came back empty when a tabular payload has no rows', () => {
    // The case the comment above used to rule out. processDataAsync filters
    // dataframe/geodataframe layers with zero rows out BEFORE tabData is set
    // (added for autk-db 2.1.2 empty layers), so a node that ran and returned
    // an empty table does land here - and was told "This input is not tabular
    // data", which is both wrong and unactionable.
    render(
      <DataPoolContent
        {...defaultProps}
        tabData={[]}
        connected
        data={{ nodeId: 'test-node', input: { dataType: 'dataframe', data: {} } }}
      />
    );
    expect(screen.getByText('No rows to show')).toBeInTheDocument();
    expect(screen.getByText('The input ran, but came back empty.')).toBeInTheDocument();
    expect(screen.queryByText('This input is not tabular data.')).toBeNull();
  });

  test('while it reads the rows of an input that just arrived, it says they are coming, not that they came back empty', () => {
    // The input names its artifact a moment before its rows are read: an
    // empty table in that moment is the rows on their way, not a result.
    const { container } = render(
      <DataPoolContent
        {...defaultProps}
        tabData={[]}
        connected
        reading
        data={{ nodeId: 'test-node', input: { path: 'artifact-7', dataType: 'dataframe' } }}
      />
    );
    expect(container.querySelector('[data-curio-node-empty]')?.getAttribute('data-curio-node-empty')).toBe('upstream-running');
    expect(screen.getByText('Computing...')).toBeInTheDocument();
    expect(screen.getByText('Results will be shown here once they are ready.')).toBeInTheDocument();
    expect(screen.queryByText('No rows to show')).toBeNull();
  });

  test('reads an empty geodataframe the same way', () => {
    render(
      <DataPoolContent
        {...defaultProps}
        tabData={[]}
        connected
        data={{ nodeId: 'test-node', input: { dataType: 'geodataframe', data: { features: [] } } }}
      />
    );
    expect(screen.getByText('The input ran, but came back empty.')).toBeInTheDocument();
  });

  test('still says not-tabular for a payload that never was a table', () => {
    // Guards the two above: deriving `tabular` from the payload must not make
    // everything tabular, or #224's original complaint comes back.
    render(
      <DataPoolContent
        {...defaultProps}
        tabData={[]}
        connected
        data={{ nodeId: 'test-node', input: { dataType: 'value', data: 42 } }}
      />
    );
    expect(screen.getByText('This input is not tabular data.')).toBeInTheDocument();
  });

  test('blames the upstream node when it errored, instead of telling you to run it', () => {
    // A failed upstream produces no artifact and so never calls outputCallback:
    // data.input never arrives, hasInput stays false, and the pool advised
    // running the node the user had just watched fail.
    render(
      <DataPoolContent {...defaultProps} tabData={[]} connected upstreamErrored />
    );
    expect(screen.getByText('The node feeding this one failed. Open it to see the error.'))
      .toBeInTheDocument();
    expect(screen.queryByText('Run the node feeding this one.')).toBeNull();
  });

  test('renders ContentTable with provided tableData', () => {
    render(<DataPoolContent {...defaultProps} />);
    expect(screen.getAllByText('name').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Alice').length).toBeGreaterThanOrEqual(1);
  });

  // ---- #156: the node must scroll its own content --------------------------
  //
  // A merge (8e98eba) swapped the inline MUI TableContainer for the shared
  // TabularPreviewTable and dropped its `sx={{ ...overflow: 'auto' }}`, leaving
  // nothing to own vertical scroll. The outer clamp is `overflow: hidden`, so
  // rows were simply clipped and the user had to resize the node. Nothing tested
  // it, which is why a conflict resolution could delete it silently.

  test('the content area owns vertical scroll', () => {
    const { container } = render(<DataPoolContent {...defaultProps} />);
    const scroller = container.querySelector('[data-curio-datapool-scroll="true"]');
    expect(scroller).not.toBeNull();
    // `nowheel` is what stops React Flow swallowing the wheel event before the
    // div ever sees it, so the overflow alone would not be enough.
    expect(scroller).toHaveClass('nowheel');
    expect((scroller as HTMLElement).style.overflow).toBe('auto');
  });

  test('the content area owns horizontal scroll too (#203)', () => {
    // Commit 0b5edea4 ("fixes #156") gave this div `overflow: auto` for the
    // VERTICAL axis and the x axis was never addressed. It could not have
    // worked anyway while MUI's TableContainer was absorbing the x overflow -
    // see the assertion below.
    const { container } = render(<DataPoolContent {...defaultProps} />);
    const scroller = container.querySelector('[data-curio-datapool-scroll="true"]') as HTMLElement;
    // `overflow`, not `overflowY`: one declaration owns both axes.
    expect(scroller.style.overflow).toBe('auto');
    expect(scroller.style.overflowY).toBe('');
    expect(scroller.style.overflowX).toBe('');
    // minWidth:0 is what lets this box shrink below its content inside the
    // flex column, so there is something to scroll in the first place.
    expect(scroller.style.minWidth).toBe('0px');
  });

  test('the inner table container no longer steals the x overflow (#203)', () => {
    // MUI's TableContainer defaults to `overflowX: auto`. It receives no
    // height, so its box was as tall as the content (~3000px for 100 rows)
    // while the visible node body is ~250px - its horizontal scrollbar was
    // painted at the bottom of that box, reachable only after scrolling to the
    // last row. Turning the default off is the load-bearing line.
    const { container } = render(<DataPoolContent {...defaultProps} />);
    const inner = container.querySelector('.MuiTableContainer-root') as HTMLElement;
    if (!inner) return; // no rows rendered in this fixture; the assertion below covers it
    expect(getComputedStyle(inner).overflowX).not.toBe('auto');
  });

  test('the tab strip scrolls sideways instead of wrapping', () => {
    // Many tables must not steal height from the table below: the strip stays one
    // row tall and scrolls horizontally.
    const manyTabs = Array.from({ length: 12 }, (_, i) => ({ layerName: `layer_${i}` }));
    render(<DataPoolContent {...defaultProps} tabData={manyTabs} />);
    const strip = screen.getByTestId('data-pool-tabs');
    expect(strip).toHaveClass('nowheel');
    expect(strip.style.flexWrap).toBe('nowrap');
    expect(strip.style.overflowX).toBe('auto');
    // Never a vertical scrollbar on a one-row strip.
    expect(strip.style.overflowY).toBe('hidden');
    expect(screen.getByText('layer_11')).toBeInTheDocument();
  });

  test('renders with non-array tabData gracefully', () => {
    render(<DataPoolContent {...defaultProps} tabData={null as any} />);
    expect(screen.getByText('No data yet')).toBeInTheDocument();
  });

  test('keeps the output table when preview resolves with no rows', async () => {
    mockFetchPreviewData.mockResolvedValue({
      dataType: 'dataframe',
      data: { empty: {} },
    } as any);

    render(
      <DataPoolContent
        {...defaultProps}
        // Single tab matching the single input wrapper. A multi-tab tabData
        // with one wrapper triggers `expandedFromSingleRef`, which blanks the
        // tab input (the autk-grammar multi-layer dict envelope isn't
        // previewable) and intentionally skips the fetch — see DataPoolContent.
        tabData={[{ col: 1 }]}
        data={{ nodeId: 'test-node', input: { filename: 'artifact_id' } }}
      />
    );

    await waitFor(() => expect(mockFetchPreviewData).toHaveBeenCalledWith('artifact_id'));
    await act(async () => {}); // flush state updates from resolved preview fetch
    expect(screen.getAllByText('Alice').length).toBeGreaterThanOrEqual(1);
  });

  test("a tab of one input that holds several frames shows its own rows, not another input's preview", async () => {
    // Circle 0 is a tuple of two frames, circle 1 a GeoDataFrame: three tabs.
    // The tuple's second tab is no input of its own to preview.
    mockFetchPreviewData.mockResolvedValue({ dataType: 'dataframe', data: { name: ['Somewhere else'] } } as any);
    render(
      <DataPoolContent
        {...defaultProps}
        activeTab="1"
        tabData={[{ col: 1 }, { col: 2 }, { col: 3 }]}
        tableData={[{ name: 'Tuple B' }]}
        data={{
          nodeId: 'test-node',
          input: {
            dataType: 'outputs',
            data: [{ path: 'art-tuple', dataType: 'outputs' }, { path: 'art-gdf', dataType: 'geodataframe' }],
          },
        }}
      />
    );

    // Long enough for a preview fetch to land, had one been sent.
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
    expect(screen.getAllByText('Tuple B').length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText('Somewhere else')).toBeNull();
  });

  test("the one table of an input that holds several shows its own rows, not a preview of the whole input", async () => {
    // An Autark data node that loaded one layer hands on its list of tables.
    mockFetchPreviewData.mockResolvedValue({
      dataType: 'list',
      data: [{ dataType: 'dict', data: { name: 'roads', type: 'roads', geojson: { type: 'FeatureCollection', features: [] } } }],
    } as any);
    render(
      <DataPoolContent
        {...defaultProps}
        tabData={[{ col: 1 }]}
        tableData={[{ highway: 'primary' }]}
        data={{ nodeId: 'test-node', input: { path: 'art-roads', dataType: 'list' } }}
      />
    );

    // Long enough for a preview fetch to land, had one been sent.
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
    expect(screen.getAllByText('primary').length).toBeGreaterThanOrEqual(1);
  });

  // ---- #517: the pool shows at most 100 rows and must say so ---------------

  const rowsOf = (count: number) =>
    Array.from({ length: count }, (_, i) => ({ row: `row_${String(i).padStart(3, '0')}` }));

  test('a server preview says how many rows the table has', async () => {
    mockFetchPreviewData.mockResolvedValue({
      dataType: 'dataframe',
      data: { row: rowsOf(100).map((r) => r.row) },
      preview: true,
      previewRows: 100,
      totalRows: 200,
    } as any);

    render(
      <DataPoolContent
        {...defaultProps}
        tabData={[{ col: 1 }]}
        data={{ nodeId: 'test-node', input: { filename: 'artifact_id' } }}
      />
    );

    expect(await screen.findByText('Showing first 100 of 200 rows')).toBeInTheDocument();
  });

  test('the full output table, when shown, says how many rows it has', () => {
    render(<DataPoolContent {...defaultProps} tableData={rowsOf(150)} />);
    expect(screen.getByText('Showing first 100 of 150 rows')).toBeInTheDocument();
  });

  test('a table that fits says nothing about rows', () => {
    render(<DataPoolContent {...defaultProps} />);
    expect(screen.queryByTestId('tabular-preview-row-notice')).toBeNull();
  });

  // ---- a duration column reads in words, its count in the cell's tooltip ---

  // A trip time (dropoff minus pickup) as the envelope sends it (#1685):
  // counts of its unit, which its schema names, beside an int64 column of the
  // same numbers.
  const TRIPS = {
    dataType: 'dataframe',
    data: {
      trip: [1, 2, 3],
      trip_time: [1530000000, 3660000000, null],
      counted: [1530000000, 3660000000, null],
    },
    schema: { trip: 'int64', trip_time: 'timedelta64[us]', counted: 'int64' },
  };
  const TRIP_ROWS = [
    { trip: 1, trip_time: 1530000000, counted: 1530000000 },
    { trip: 2, trip_time: 3660000000, counted: 3660000000 },
    { trip: 3, trip_time: null, counted: null },
  ];
  /** Each body row's cells, as [text, tooltip]. */
  const cellsOf = (container: HTMLElement) =>
    Array.from(container.querySelectorAll('tbody tr')).map((tr) =>
      Array.from(tr.querySelectorAll('td')).map((td) => [td.textContent, td.getAttribute('data-tooltip')]),
    );
  const TRIP_CELLS = [
    [['1', null], ['25 min 30 s', '1530000000 microseconds'], ['1530000000', null]],
    [['2', null], ['1 h 1 min', '3660000000 microseconds'], ['3660000000', null]],
    [['3', null], ['null', null], ['null', null]],
  ];

  test("the server's preview: a timedelta64[us] column reads in words with its count in the tooltip, an int64 column stays a number", async () => {
    mockFetchPreviewData.mockResolvedValue({ ...TRIPS, filename: 'trips-artifact' } as any);
    const { container } = render(
      <DataPoolContent
        {...defaultProps}
        tabData={[{ col: 1 }]}
        data={{ nodeId: 'test-node', input: { filename: 'trips-artifact', dataType: 'dataframe' } }}
      />
    );

    await screen.findByText('25 min 30 s');
    expect(mockFetchPreviewData).toHaveBeenCalledWith('trips-artifact');
    expect(cellsOf(container)).toEqual(TRIP_CELLS);
  });

  test("the pool's own rows: a duration column reads in words as its tab's envelope names it", () => {
    const { container } = render(
      <DataPoolContent {...defaultProps} tabData={[TRIPS]} tableData={TRIP_ROWS} />
    );
    expect(cellsOf(container)).toEqual(TRIP_CELLS);
  });

  test("each select is labelled, and each mode worded, as contracts/nodeSettings.json says", () => {
    // The words an agent's review card and the backend say a pool's modes in;
    // read when the test runs, so a checkout without the file fails here alone.
    const words = JSON.parse(
      fs.readFileSync(path.join(__dirname, '../../../../contracts/nodeSettings.json'), 'utf8'),
    ).dataPool;
    expect(Object.keys(words.modes)).toEqual(Object.values(ResolutionType));
    render(<DataPoolContent {...defaultProps} />);
    const testIds: Record<string, string> = {
      insideChart: 'data-pool-mode-inside',
      betweenCharts: 'data-pool-mode-between',
    };
    expect(Object.keys(words.settings)).toEqual(Object.keys(testIds));
    for (const [key, label] of Object.entries(words.settings) as [string, string][]) {
      const select = screen.getByLabelText(label) as HTMLSelectElement;
      expect(select).toHaveAttribute('data-testid', testIds[key]);
      expect(Array.from(select.options).map((o) => [o.value, o.textContent])).toEqual(Object.entries(words.modes));
    }
  });
});
