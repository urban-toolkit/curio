import React from "react";
import Paper from "@mui/material/Paper";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import { shortenString } from "../../utils/parsing";
import { cellText } from "../../utils/cellText";
import { durationCell } from "../../utils/durationText";
import { visiblePreviewColumns } from "../../utils/tabularPreview";

export interface TabularPreviewTableProps {
  rows: Record<string, unknown>[];
  /**
   * Each column's pandas dtype, as the envelope's `schema` names it: a
   * duration column's cells read in words (utils/durationText).
   */
  dtypes?: Record<string, string>;
  rowKeyPrefix?: string;
  maxRows?: number;
  /**
   * How many rows the whole table has, when *rows* is a preview cut from it.
   * Whenever fewer rows are shown than exist, the table says so.
   */
  totalRows?: number;
  excludeColumns?: string[];
  loading?: boolean;
  loadingMessage?: string;
  emptyMessage?: string;
  className?: string;
  /**
   * The places, among *rows*, of the rows a selection lights: tinted, as a
   * Simple View lights the rows a linked view picks. Without it no row is,
   * and every row is drawn as it always was.
   */
  litRows?: ReadonlySet<number>;
}

/** How many of its rows the table draws, unless told otherwise (`maxRows`). */
export const PREVIEW_MAX_ROWS = 100;

/** The tint of a lit row, the pale of the red a selected card's border is. */
export const LIT_ROW_COLOR = "#FDECEC";

const LIT_ROW_STYLE = { backgroundColor: LIT_ROW_COLOR };

function formatCell(value: unknown): string {
  if (value === undefined || value === null) {
    return "null";
  }
  return shortenString(cellText(value));
}

export const TabularPreviewTable: React.FC<TabularPreviewTableProps> = ({
  rows,
  dtypes,
  rowKeyPrefix = "preview",
  maxRows = PREVIEW_MAX_ROWS,
  totalRows,
  excludeColumns = [],
  loading = false,
  loadingMessage = "Loading preview...",
  emptyMessage = "No rows to preview",
  className,
  litRows,
}) => {
  const displayRows = rows.slice(0, maxRows);
  const columns = visiblePreviewColumns(displayRows, excludeColumns);
  const allRows = Math.max(totalRows ?? 0, rows.length);
  const cut = displayRows.length > 0 && allRows > displayRows.length;

  return (
    <div
      className={className}
      // minHeight/minWidth: 0 so this box can actually shrink inside a flex
      // ancestor - without them a flex item refuses to go below its content
      // size and the scroller above it never gets anything to scroll.
      style={{ display: "flex", flexDirection: "column", minHeight: 0, minWidth: 0 }}
    >
      {loading ? (
        <div style={{ padding: "10px", textAlign: "center", color: "#666" }}>
          {loadingMessage}
        </div>
      ) : null}
      {/* MUI's TableContainer defaults to `overflowX: auto`, and that default is
          the #203 bug: it takes no height, so its box is as tall as the content
          (up to 100 rows, ~3000px) while the visible node body is ~250px - its
          horizontal scrollbar is painted at the BOTTOM of that 3000px box,
          reachable only after scrolling to the last row. It also absorbs the x
          overflow, so the node's own `overflow: auto` scroller never sees any.
          Turning it off is what hands both axes to that scroller. */}
      <TableContainer component={Paper} sx={{ overflowX: "visible" }}>
        {/* Without a min-width MUI's `width: 100%` + `table-layout: auto` squeezes
            every column toward min-content instead of overflowing, which is the
            crushed-columns half of the same report. */}
        <Table aria-label="tabular preview" sx={{ minWidth: "max-content" }}>
          {columns.length > 0 ? (
            <TableHead>
              <TableRow>
                {columns.map((column) => (
                  <TableCell
                    key={`${rowKeyPrefix}_header_${column}`}
                    align="right"
                    style={{ fontWeight: "bold" }}
                  >
                    {column}
                  </TableCell>
                ))}
              </TableRow>
            </TableHead>
          ) : null}
          <TableBody>
            {displayRows.length === 0 && !loading ? (
              <TableRow>
                <TableCell colSpan={Math.max(columns.length, 1)} align="center">
                  {emptyMessage}
                </TableCell>
              </TableRow>
            ) : (
              displayRows.map((row, rowIndex) => {
                // A lit row is tinted and says so; any other is drawn as it always was.
                const lit = litRows?.has(rowIndex) === true;
                return (
                  <TableRow
                    key={`${rowKeyPrefix}_row_${rowIndex}`}
                    sx={{ "&:last-child td, &:last-child th": { border: 0 } }}
                    style={lit ? LIT_ROW_STYLE : undefined}
                    data-curio-lit={lit ? "true" : undefined}
                  >
                    {columns.map((column, columnIndex) => {
                      // A duration reads in words, the count it stores in its tooltip.
                      const duration = durationCell(row[column], dtypes?.[column]);
                      return (
                        <TableCell
                          key={`${rowKeyPrefix}_cell_${rowIndex}_${columnIndex}`}
                          align="right"
                          data-tooltip={duration?.tooltip}
                        >
                          {duration ? duration.text : formatCell(row[column])}
                        </TableCell>
                      );
                    })}
                  </TableRow>
                );
              })
            )}
          </TableBody>
        </Table>
      </TableContainer>
      {cut ? (
        // Pinned to the bottom-left of whatever scrolls this table, so it is in
        // view without scrolling to the last row.
        <div
          data-testid="tabular-preview-row-notice"
          style={{
            position: "sticky",
            bottom: 0,
            left: 0,
            alignSelf: "flex-start",
            padding: "4px 10px",
            fontSize: 12,
            color: "#555",
            background: "#fff",
          }}
        >
          {`Showing first ${displayRows.length.toLocaleString()} of ${allRows.toLocaleString()} rows`}
        </div>
      ) : null}
    </div>
  );
};
