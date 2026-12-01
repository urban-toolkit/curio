import React from 'react';
import { render, screen } from '@testing-library/react';
import ContentTable from '../../../../adapters/node/components/ContentTable';

jest.mock('../../../../utils/parsing', () => ({
  shortenString: (s: string) => (s.length > 15 ? s.slice(0, 15) + '...' : s),
}));

describe('ContentTable', () => {
  test('renders nothing when tableData is empty', () => {
    const { container } = render(<ContentTable tableData={[]} />);
    const table = container.querySelector('table');
    expect(table).toBeTruthy();
    expect(container.querySelectorAll('th')).toHaveLength(0);
    expect(container.querySelectorAll('td')).toHaveLength(0);
  });

  test('the Simple View scroller owns both axes (#203)', () => {
    // Identical defect to the Data Pool's: `overflowY` only, so wide frames
    // had no way to reach their right-hand columns.
    const { container } = render(<ContentTable tableData={[{ a: 1, b: 2 }]} />);
    const scroller = container.firstElementChild as HTMLElement;

    expect(scroller).toHaveClass('nowheel');
    expect(scroller.style.overflow).toBe('auto');
    expect(scroller.style.overflowY).toBe('');
  });

  test('the table overflows rather than crushing its columns (#203)', () => {
    const { container } = render(<ContentTable tableData={[{ a: 1, b: 2 }]} />);
    const table = container.querySelector('table') as HTMLElement;
    const mui = container.querySelector('.MuiTableContainer-root') as HTMLElement;

    expect(getComputedStyle(table).minWidth).toBe('max-content');
    // MUI's default would otherwise absorb the x overflow before the scroller
    // above ever sees it.
    expect(getComputedStyle(mui).overflowX).toBe('visible');
  });

  test('renders column headers from object keys', () => {
    const data = [
      { name: 'Alice', age: 30 },
      { name: 'Bob', age: 25 },
    ];
    render(<ContentTable tableData={data} />);

    expect(screen.getByText('name')).toBeInTheDocument();
    expect(screen.getByText('age')).toBeInTheDocument();
  });

  test('renders row data correctly', () => {
    const data = [
      { city: 'London', pop: 9000000 },
    ];
    render(<ContentTable tableData={data} />);

    expect(screen.getByText('London')).toBeInTheDocument();
    expect(screen.getByText('9000000')).toBeInTheDocument();
  });

  test('an object cell reads as WKT or JSON, not [object Object] (#443)', () => {
    // A frame's property can hold a second geometry, a dict or a list, and the
    // Simple View printed String(value). The preview table's cases
    // (TabularPreviewTable.test.tsx).
    const cells = (rows: Record<string, unknown>[]) => {
      const { container } = render(<ContentTable tableData={rows} />);
      return Array.from(container.querySelectorAll('tbody td')).map((td) => td.textContent);
    };
    expect(cells([
      { v: { type: 'Point', coordinates: [1, 2] } },
      { v: { x: 1 } },
      { v: [1, 2] },
    ])).toEqual(['POINT (1 2)', '{"x":1}', '[1,2]']);
  });

  test('renders "null" for null/undefined values', () => {
    const data = [{ col: null }];
    render(<ContentTable tableData={data as any} />);

    expect(screen.getByText('null')).toBeInTheDocument();
  });

  test('a timedelta64[us] column reads in words with its count in the tooltip, an int64 column of the same numbers stays a number', () => {
    // A trip time (dropoff minus pickup) arrives as counts of its unit, which
    // the envelope's schema names (#1685): 25 min 30 s, 1 h 1 min, and a NaT.
    const rows = [
      { trip: 1, trip_time: 1530000000, counted: 1530000000 },
      { trip: 2, trip_time: 3660000000, counted: 3660000000 },
      { trip: 3, trip_time: null, counted: null },
    ];
    const dtypes = { trip: 'int64', trip_time: 'timedelta64[us]', counted: 'int64' };
    const { container } = render(<ContentTable tableData={rows} dtypes={dtypes} />);
    const cells = Array.from(container.querySelectorAll('tbody tr')).map((tr) =>
      Array.from(tr.querySelectorAll('td')).map((td) => [td.textContent, td.getAttribute('data-tooltip')]),
    );
    expect(cells).toEqual([
      [['1', null], ['25 min 30 s', '1530000000 microseconds'], ['1530000000', null]],
      [['2', null], ['1 h 1 min', '3660000000 microseconds'], ['3660000000', null]],
      [['3', null], ['null', null], ['null', null]],
    ]);
  });

  test('limits rows to 100', () => {
    const data = Array.from({ length: 150 }, (_, i) => ({ id: i }));
    const { container } = render(<ContentTable tableData={data} />);
    const rows = container.querySelectorAll('tbody tr');
    expect(rows).toHaveLength(100);
  });

  test('uses nodeId for stable key prefixes', () => {
    const data = [{ x: 1 }];
    const { container } = render(<ContentTable tableData={data} nodeId="n1" />);
    const headerCell = container.querySelector('[class*="MuiTableCell"]');
    expect(headerCell).toBeTruthy();
  });

  test('has nowheel className on wrapper div', () => {
    const { container } = render(<ContentTable tableData={[]} />);
    expect(container.firstChild).toHaveClass('nowheel');
  });
});
