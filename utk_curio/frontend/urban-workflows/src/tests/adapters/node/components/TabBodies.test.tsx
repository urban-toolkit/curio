/**
 * The bodies of a Data Pool's and a Simple View's tabs (TabBodies), with the
 * cases of the table Simple View had of its own before it showed the pool's
 * (komar41's #1329, case 7). A table's scroller owns both axes and its table
 * overflows rather than crushing its columns (#203); a cell reads a geometry as
 * WKT and any other object as JSON (#443), a missing value as null, and a
 * duration in words, its count in the tooltip; at most 100 rows show, with how
 * many there are, and a received selection is matched against those alone
 * (#1329, case 1). A raster's tab says what the raster is.
 */
import React from 'react';
import { render, screen } from '@testing-library/react';
import wire from '../../../../utils/raster/rasterWire.cases.json';

jest.mock('../../../../services/api', () => ({ fetchPreviewData: jest.fn() }));

import { RasterTab, TabTable } from '../../../../adapters/node/components/TabBodies';
import { PREVIEW_MAX_ROWS } from '../../../../components/tables/TabularPreviewTable';
import { VisInteractionType } from '../../../../constants';

const api = jest.requireMock('../../../../services/api') as { fetchPreviewData: jest.Mock };

/** A tab's table of *rows*, held inline: no artifact to preview. */
function table(rows: Record<string, unknown>[], dtypes?: Record<string, string>) {
  return render(<TabTable outputTable={rows} dtypes={dtypes} selectionShown={false} data={{ nodeId: 'n1', input: '' }} />);
}

describe('TabTable', () => {
  afterEach(() => expect(api.fetchPreviewData).not.toHaveBeenCalled());

  test('an empty table has no header, and says it has no rows', () => {
    const { container } = table([]);
    expect(container.querySelector('table')).toBeTruthy();
    expect(container.querySelectorAll('th')).toHaveLength(0);
    expect(screen.getByText('No rows to preview')).toBeInTheDocument();
  });

  test('its scroller owns both axes (#203)', () => {
    // `overflowY` only, and wide frames had no way to reach their right-hand
    // columns.
    const { container } = table([{ a: 1, b: 2 }]);
    const scroller = container.firstElementChild as HTMLElement;

    expect(scroller).toHaveClass('nowheel');
    expect(scroller.style.overflow).toBe('auto');
    expect(scroller.style.overflowY).toBe('');
  });

  test('the table overflows rather than crushing its columns (#203)', () => {
    const { container } = table([{ a: 1, b: 2 }]);
    const element = container.querySelector('table') as HTMLElement;
    const mui = container.querySelector('.MuiTableContainer-root') as HTMLElement;

    expect(getComputedStyle(element).minWidth).toBe('max-content');
    // MUI's default would otherwise absorb the x overflow before the scroller
    // above ever sees it.
    expect(getComputedStyle(mui).overflowX).toBe('visible');
  });

  test('renders column headers from object keys', () => {
    const { container } = table([
      { name: 'Alice', age: 30 },
      { name: 'Bob', age: 25 },
    ]);

    expect(screen.getByText('name')).toBeInTheDocument();
    expect(screen.getByText('age')).toBeInTheDocument();
    expect(container.querySelector('[class*="MuiTableCell"]')).toBeTruthy();
  });

  test('renders row data correctly', () => {
    table([{ city: 'London', pop: 9000000 }]);

    expect(screen.getByText('London')).toBeInTheDocument();
    expect(screen.getByText('9000000')).toBeInTheDocument();
  });

  test('an object cell reads as WKT or JSON, not [object Object] (#443)', () => {
    // A frame's property can hold a second geometry, a dict or a list, and the
    // Simple View printed String(value).
    const { container } = table([
      { v: { type: 'Point', coordinates: [1, 2] } },
      { v: { x: 1 } },
      { v: [1, 2] },
    ]);
    const cells = Array.from(container.querySelectorAll('tbody td')).map((td) => td.textContent);
    expect(cells).toEqual(['POINT (1 2)', '{"x":1}', '[1,2]']);
  });

  test('renders "null" for null/undefined values', () => {
    table([{ col: null }]);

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
    const { container } = table(rows, dtypes);
    const cells = Array.from(container.querySelectorAll('tbody tr')).map((tr) =>
      Array.from(tr.querySelectorAll('td')).map((td) => [td.textContent, td.getAttribute('data-tooltip')]),
    );
    expect(cells).toEqual([
      [['1', null], ['25 min 30 s', '1530000000 microseconds'], ['1530000000', null]],
      [['2', null], ['1 h 1 min', '3660000000 microseconds'], ['3660000000', null]],
      [['3', null], ['null', null], ['null', null]],
    ]);
  });

  test('limits rows to 100, and says how many there are', () => {
    const { container } = table(Array.from({ length: 150 }, (_, i) => ({ id: i })));

    expect(container.querySelectorAll('tbody tr')).toHaveLength(100);
    expect(screen.getByTestId('tabular-preview-row-notice')).toHaveTextContent('Showing first 100 of 150 rows');
  });

  test('a received selection is matched against the rows drawn: the last of them lights, and no row past them is read', () => {
    // The last row drawn and every row past it hold the unit picked. Each row
    // notes when its unit is read, which the matching alone does past the cap.
    const read = new Set<number>();
    const rows = Array.from({ length: PREVIEW_MAX_ROWS + 50 }, (_, index) => ({
      id: index,
      get unit_id() {
        read.add(index);
        return index >= PREVIEW_MAX_ROWS - 1 ? 103 : 101;
      },
    }));
    const pick = { type: VisInteractionType.POINT, data: [{ unit_id: 103 }], priority: 1 };
    const { container } = render(
      <TabTable outputTable={rows} selectionShown={false} data={{ nodeId: 'n1', input: '' }} selections={[{ details: { pick }, priority: 1 }]} />,
    );

    const lit = Array.from(container.querySelectorAll('tbody tr[data-curio-lit="true"]'));
    expect(lit.map((row) => row.querySelector('td')?.textContent)).toEqual([String(PREVIEW_MAX_ROWS - 1)]);
    expect(Math.max(...read)).toBe(PREVIEW_MAX_ROWS - 1);
  });
});

describe('RasterTab', () => {
  const lines = () => Array.from(document.querySelectorAll('[data-curio-node-line]')).map((line) => line.textContent);

  test("an Autark raster's tab says its size in cells, its band and its CRS", () => {
    render(<RasterTab tab={wire.cases[0].envelope} />);

    expect(screen.getByText('A raster')).toBeInTheDocument();
    expect(lines()).toEqual(['4 by 3 cells · 1 band · Raster, EPSG:32616', 'Band: band_1']);
  });

  test('a raster held by its reference alone says only that it is a raster', () => {
    render(<RasterTab tab={{ path: 'art-raster', dataType: 'raster' }} />);

    expect(screen.getByText('A raster')).toBeInTheDocument();
    expect(lines()).toEqual([]);
  });
});
