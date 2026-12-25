/**
 * The shared preview table lets its columns overflow (#203).
 *
 * No test file existed for this component at all, which matters because it has
 * three consumers: the Data Pool node (`DataPoolContent`), and the two dataset
 * previews (`DatasetBundlePreview`, `DatasetTablePreview`). The two defects
 * here were the same in every one of them.
 *
 * 1. MUI's `TableContainer` defaults to `overflowX: auto`. It is given no
 *    height, so its box is as tall as its content (up to 100 rows, ~3000px)
 *    while the visible node body is ~250px — its horizontal scrollbar was
 *    painted at the bottom of that 3000px box, reachable only after scrolling
 *    to the last row. It also *absorbed* the x overflow, so the node's own
 *    scroller never got a scrollbar of its own.
 * 2. Nothing set a min-width on `<Table>`. MUI's `width: 100%` with
 *    `table-layout: auto`, plus the short cells of that time, means the
 *    browser squeezes every column toward min-content instead of overflowing:
 *    the crushed columns in the report.
 *
 * And each cell says its value whole, or its tooltip does.
 */
import React from 'react';
import { render } from '@testing-library/react';
import { TabularPreviewTable } from '../../../components/tables/TabularPreviewTable';

/** A frame wide enough that the browser would otherwise crush the columns. */
function wideRows(columnCount = 30, rowCount = 3) {
  return Array.from({ length: rowCount }, (_, r) => {
    const row: Record<string, unknown> = {};
    for (let c = 0; c < columnCount; c += 1) {
      row[`column_number_${c}`] = `value ${r}-${c}`;
    }
    return row;
  });
}

function renderTable(rows: Record<string, unknown>[] = wideRows()) {
  return render(<TabularPreviewTable rows={rows} rowKeyPrefix="t" />);
}

describe('TabularPreviewTable overflow ownership', () => {
  test('the table declares a max-content min-width, so it overflows', () => {
    const { container } = renderTable();
    const table = container.querySelector('table') as HTMLElement;

    expect(table).not.toBeNull();
    // Without this the columns are squeezed toward min-content rather than
    // overflowing, and no scrollbar ever appears on any ancestor.
    expect(getComputedStyle(table).minWidth).toBe('max-content');
  });

  test('the MUI container no longer claims the x overflow for itself', () => {
    const { container } = renderTable();
    const mui = container.querySelector('.MuiTableContainer-root') as HTMLElement;

    expect(mui).not.toBeNull();
    // `visible`, so the overflow passes through to the consumer's own
    // scroller — the Data Pool's `overflow: auto` div, which is sized to the
    // visible node body rather than to the full height of the rows.
    expect(getComputedStyle(mui).overflowX).toBe('visible');
  });

  test('the wrapper can shrink inside a flex parent', () => {
    // A flex item refuses to go below its content size without these, so the
    // ancestor scroller would have nothing to scroll.
    const { container } = renderTable();
    const wrapper = container.firstElementChild as HTMLElement;

    expect(wrapper.style.display).toBe('flex');
    expect(wrapper.style.flexDirection).toBe('column');
    expect(wrapper.style.minHeight).toBe('0px');
    expect(wrapper.style.minWidth).toBe('0px');
  });
});

describe('TabularPreviewTable still renders its content', () => {
  test('every column gets a header', () => {
    const { container } = renderTable(wideRows(30, 2));
    expect(container.querySelectorAll('thead th')).toHaveLength(30);
  });

  test('rows are capped by maxRows', () => {
    const { container } = render(
      <TabularPreviewTable rows={wideRows(3, 50)} rowKeyPrefix="t" maxRows={10} />,
    );
    expect(container.querySelectorAll('tbody tr')).toHaveLength(10);
  });

  test('a table showing fewer rows than it has says so (#517)', () => {
    const { container, getByText } = render(
      <TabularPreviewTable rows={wideRows(3, 150)} rowKeyPrefix="t" />,
    );
    expect(getByText('Showing first 100 of 150 rows')).toBeInTheDocument();
    // Beside the table, not a row of it: consumers count the rows.
    expect(container.querySelectorAll('tbody tr')).toHaveLength(100);
  });

  test('a preview the server cut says how many rows the whole table has', () => {
    const { getByText } = render(
      <TabularPreviewTable rows={wideRows(3, 100)} totalRows={5000} rowKeyPrefix="t" />,
    );
    expect(getByText('Showing first 100 of 5,000 rows')).toBeInTheDocument();
  });

  test('a table shown whole says nothing about rows', () => {
    const { queryByTestId, rerender } = render(
      <TabularPreviewTable rows={wideRows(3, 3)} totalRows={3} rowKeyPrefix="t" />,
    );
    expect(queryByTestId('tabular-preview-row-notice')).toBeNull();
    rerender(<TabularPreviewTable rows={wideRows(3, 3)} rowKeyPrefix="t" />);
    expect(queryByTestId('tabular-preview-row-notice')).toBeNull();
  });

  test('an empty frame renders no headers and does not throw', () => {
    const { container } = render(<TabularPreviewTable rows={[]} rowKeyPrefix="t" />);
    expect(container.querySelectorAll('thead th')).toHaveLength(0);
  });

  test('the loading message shows while loading', () => {
    const { getByText } = render(
      <TabularPreviewTable
        rows={[]}
        rowKeyPrefix="t"
        loading
        loadingMessage="Loading preview…"
      />,
    );
    expect(getByText('Loading preview…')).toBeInTheDocument();
  });
});

describe('TabularPreviewTable object cells (#443)', () => {
  // The Data Pool builds its rows in the browser from a GeoJSON
  // FeatureCollection, so a property holding a dict or a secondary geometry
  // reaches the cell as an object. String(value) printed "[object Object]".
  const cells = (rows: Record<string, unknown>[]) => {
    const { container } = render(<TabularPreviewTable rows={rows} rowKeyPrefix="t" />);
    return Array.from(container.querySelectorAll('tbody td')).map((td) => td.textContent);
  };

  test('a geometry reads as WKT, the way the server writes it', () => {
    expect(cells([
      { g: { type: 'Point', coordinates: [1, 2] } },
      { g: { type: 'Polygon', coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] } },
      { g: { type: 'MultiPoint', coordinates: [[0, 0], [1.5, 2]] } },
    ])).toEqual([
      'POINT (1 2)',
      'POLYGON ((0 0, 1 0, 1 1, 0 0))',
      'MULTIPOINT ((0 0), (1.5 2))',
    ]);
  });

  test('any other object reads as JSON', () => {
    expect(cells([
      { a: { CurbRamp: 1.93, Obstacle: 0.5 } },
      { a: [1, 2] },
    ])).toEqual(['{"CurbRamp":1.93,"Obstacle":0.5}', '[1,2]']);
  });

  test('no cell says [object Object]', () => {
    const text = cells([{ a: { x: 1 }, g: { type: 'LineString', coordinates: [[0, 0], [1, 1]] } }]);
    expect(text.join(' ')).not.toContain('[object Object]');
  });
});

describe('TabularPreviewTable long values', () => {
  // The judgments of example 42's Map Editor: a verdict, a sentence and a map tile's id.
  const SENTENCE = 'Lines zigzag across a paved courtyard between two buildings. From above I cannot tell where people walk.';
  const judgments = [
    { verdict: 'Unclear', observation: SENTENCE, tile_id: '19/134457/194863' },
    { verdict: 'Mapping issue', observation: null, tile_id: '19/134500/194847' },
  ];
  const cellsOf = (rows: Record<string, unknown>[]) => {
    const { container } = render(<TabularPreviewTable rows={rows} rowKeyPrefix="t" />);
    return Array.from(container.querySelectorAll('tbody tr')).map((tr) => Array.from(tr.querySelectorAll('td')));
  };

  test('a sentence shows whole, wrapped in a column that reads from the left, and the others stay as they are', () => {
    const { container } = render(<TabularPreviewTable rows={judgments} rowKeyPrefix="t" />);
    const cells = Array.from(container.querySelectorAll('tbody td')) as HTMLElement[];
    expect(cells.map((td) => td.textContent)).toEqual([
      'Unclear', SENTENCE, '19/134457/194863', 'Mapping issue', 'null', '19/134500/194847',
    ]);
    const aligned = (each: Element) => getComputedStyle(each).textAlign;
    expect(Array.from(container.querySelectorAll('thead th')).map(aligned)).toEqual(['right', 'left', 'right']);
    expect(cells.map(aligned)).toEqual(['right', 'left', 'right', 'right', 'left', 'right']);
    const words = cells[1].firstElementChild as HTMLElement;
    expect([words.style.maxWidth, words.style.whiteSpace]).toEqual(['320px', 'normal']);
    // Everything shows, so nothing is left for a tooltip.
    expect(container.querySelector('[data-tooltip]')).toBeNull();
  });

  test('a longer text ends at a word with … and its tooltip says it whole', () => {
    const long = `${SENTENCE} The next tile shows the same yard from the other side.`;
    const [[cell]] = cellsOf([{ observation: long }]);
    expect(cell.textContent).toBe(`${SENTENCE} The next tile…`);
    expect(cell.getAttribute('data-tooltip')).toBe(long);
  });

  test('a date with its time, an id and a number of many digits show whole on one line', () => {
    const [cells] = cellsOf([{ at: '2025-08-09T12:00:00+00:00', id: '19/134488/194861', x: -87.65001234567892 }]);
    expect(cells.map((td) => td.textContent)).toEqual(['2025-08-09T12:00:00+00:00', '19/134488/194861', '-87.65001234567892']);
    expect(cells.map((td) => td.childElementCount)).toEqual([0, 0, 0]);
  });

  test('a shape, a list and a web address longer than a line stay short, their tooltip the value, as far as a screen holds it', () => {
    const ring = Array.from({ length: 200 }, (_, i) => [i, i + 0.5]);
    const url = 'https://example.org/photos/2025/08/09/w042/snapshot-0001.jpg';
    const [cells] = cellsOf([{ shape: { type: 'Polygon', coordinates: [ring] }, list: ring.slice(0, 20), url }]);
    expect(cells.map((td) => td.textContent)).toEqual(['POLYGON ((0 0.5…', '[[0,0.5],[1,1.5…', 'https://example…']);
    const said = cells.map((td) => td.getAttribute('data-tooltip') ?? '');
    expect(said[0].startsWith('POLYGON ((0 0.5, 1 1.5')).toBe(true);
    expect(said[0].length).toBeLessThanOrEqual(601);
    expect(said[0].endsWith('…')).toBe(true);
    expect(said.slice(1)).toEqual([JSON.stringify(ring.slice(0, 20)), url]);
  });
});

describe('TabularPreviewTable duration cells', () => {
  // A trip time (dropoff minus pickup) arrives as counts of its unit, which
  // the envelope's schema names (#1685): 25 min 30 s, 1 h 1 min, and a NaT.
  const rows = [
    { trip: 1, trip_time: 1530000000, counted: 1530000000 },
    { trip: 2, trip_time: 3660000000, counted: 3660000000 },
    { trip: 3, trip_time: null, counted: null },
  ];
  const dtypes = { trip: 'int64', trip_time: 'timedelta64[us]', counted: 'int64' };

  test('a timedelta64[us] column reads in words with its count in the tooltip, an int64 column of the same numbers stays a number', () => {
    const { container } = render(<TabularPreviewTable rows={rows} dtypes={dtypes} rowKeyPrefix="t" />);
    const cells = Array.from(container.querySelectorAll('tbody tr')).map((tr) =>
      Array.from(tr.querySelectorAll('td')).map((td) => [td.textContent, td.getAttribute('data-tooltip')]),
    );
    expect(cells).toEqual([
      [['1', null], ['25 min 30 s', '1530000000 microseconds'], ['1530000000', null]],
      [['2', null], ['1 h 1 min', '3660000000 microseconds'], ['3660000000', null]],
      [['3', null], ['null', null], ['null', null]],
    ]);
  });

  test('without the dtypes, the counts stay numbers', () => {
    const { container } = render(<TabularPreviewTable rows={rows} rowKeyPrefix="t" />);
    const column = Array.from(container.querySelectorAll('tbody tr')).map((tr) => tr.children[1].textContent);
    expect(column).toEqual(['1530000000', '3660000000', 'null']);
    expect(container.querySelector('[data-tooltip]')).toBeNull();
  });
});
