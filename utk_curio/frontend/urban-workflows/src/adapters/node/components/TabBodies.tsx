/**
 * The bodies of a node's tabs (utils/poolTabs), one for the Data Pool and
 * Simple View: a table's rows, and a raster, which says what it is.
 */
import React, { useState, useEffect, useMemo } from "react";
import { PREVIEW_MAX_ROWS, TabularPreviewTable } from '../../../components/tables/TabularPreviewTable';
import { matchSelections, objectRows, type IncomingSelection } from '../../../utils/selectionMatch';
import { NodeEmptyState } from '../../../components/nodes/NodeEmptyState';
import { fetchPreviewData } from '../../../services/api';
import { sandboxArtifactId } from '../../../utils/flowOutputRef';
import { previewTotalRows, rowsFromParseOutput } from '../../../utils/tabularPreview';
import { RASTER_TAB_TITLE } from '../../../utils/poolTabs';
import { rasterBandsText, rasterCutText, rasterOf, rasterSizeText } from '../../../utils/raster/rasterDescription';

/** The server's preview of an artifact: its first 100 rows, and how many it has. */
interface Preview {
  /** The artifact it was read from, once its read has ended. */
  of: string | null;
  rows: Record<string, unknown>[];
  total?: number;
  /** Each column's dtype, which the preview's envelope names (`schema`). */
  dtypes?: Record<string, string>;
}

/**
 * A table's tab: its rows, or the server's preview of them when the tab's
 * input (`data.input`) is the one frame it names (utils/inputTabs
 * `previewedInput`).
 */
export const TabTable = ({
  outputTable,
  dtypes,
  data,
  selectionShown,
  selections,
}: {
  outputTable: any;
  /** Each column's dtype, which the envelope of *outputTable*'s tab names (`schema`). */
  dtypes?: Record<string, string>;
  data: any;
  selectionShown: boolean;
  /**
   * The selections a Simple View receives from the views linked to it: the
   * rows they pick among those the table shows are lit. Only a Simple View
   * hands them; a Data Pool shows the flags its selections set instead.
   */
  selections?: readonly IncomingSelection[];
}) => {
  const [preview, setPreview] = useState<Preview>({ of: null, rows: [] });
  // The artifact the server previews for the tab's input: none when the tab
  // is not one table a node returned.
  const artifact = sandboxArtifactId(data.input);

  useEffect(() => {
      const fileId = sandboxArtifactId(data.input);
      if (!fileId) return;
      let cancelled = false;

      const loadPreviewData = async () => {
          // A read that fails, or finds no rows, has ended too: the table
          // stays the pool's own.
          let read: Preview = { of: fileId, rows: [] };
          try {
              const previewData = await fetchPreviewData(fileId);
              read = {
                  of: fileId,
                  rows: rowsFromParseOutput(previewData),
                  total: previewTotalRows(previewData),
                  dtypes: previewData?.schema,
              };
          } catch (error) {
              console.log("[TabTable] Preview fetch failed, falling back to outputTable:", error);
          }
          // Not once the input has moved on.
          if (!cancelled) setPreview(read);
      };

      loadPreviewData();

      return () => {
          cancelled = true;
      };
  }, [data.input]);

  // The body shows the server's preview of its input once that has come, and
  // the pool's own table until then, under "Loading preview...". Only a
  // selection that reached the pool since its input did shows the pool's own
  // table in its place, with the flags the selection set. Nothing else does:
  // not the pool's read of its input, whether it lands before the preview or
  // after it, nor a run that reads the input again. Either way the table shows
  // at most 100 rows and says how many there are, and the dtypes of the rows
  // it shows.
  const previewRead = artifact !== null && preview.of === artifact;
  const showingPreview = !selectionShown && previewRead && preview.rows.length > 0;
  const waitingForPreview = !selectionShown && artifact !== null && !previewRead;
  const displayTable = showingPreview ? preview.rows : outputTable;
  const displayTotal = showingPreview ? preview.total : outputTable?.length;
  const displayDtypes = showingPreview ? preview.dtypes : dtypes;
  // The rows shown that the selections received pick, matched as a chart
  // linked straight to a view matches them (hook/useVega): by the values of a
  // select over fields, a brush's bounds, or a click's row positions. Only the
  // rows the table draws are matched: its first, up to its cap.
  const litRows = useMemo(
    () => (selections && selections.length > 0 && Array.isArray(displayTable)
      ? new Set(matchSelections([...selections], objectRows(displayTable.slice(0, PREVIEW_MAX_ROWS))))
      : undefined),
    [selections, displayTable],
  );

  return (
      <div
          className="nowheel"
          data-curio-datapool-scroll="true"
          // Whether the body waits for the preview, shows it, or shows the
          // pool's own table: the e2e captures wait while it says "loading".
          data-curio-preview={waitingForPreview ? "loading" : showingPreview ? "shown" : "none"}
          // overflow:'auto' is what makes this the scroll owner. The outer clamp
          // below is overflow:'hidden', so without it the rows are simply clipped
          // and the user has to resize the node to see them (#156).
          style={{ flex: 1, minHeight: 0, minWidth: 0, display: "flex", flexDirection: "column", overflow: "auto" }}
      >
          <TabularPreviewTable
              rows={displayTable}
              dtypes={displayDtypes}
              totalRows={displayTotal}
              rowKeyPrefix={data.nodeId}
              loading={waitingForPreview}
              excludeColumns={[]}
              litRows={litRows}
          />
      </div>
  );
};

/**
 * A raster's tab. It has no rows to read or show: it says it is a raster, and
 * what it is, in the words a chip's hover says it in, from what the node holds
 * of it: an Autark raster's envelope, or what the sandbox read of a Python one
 * beside its file. A raster held by its reference alone is not read for it.
 */
export function RasterTab({ tab }: { tab: unknown }) {
  const raster = rasterOf(tab);
  const lines = raster
    ? [rasterSizeText(raster), rasterBandsText(raster), rasterCutText(raster)]
      .filter((line): line is string => !!line)
    : [];
  return <NodeEmptyState reason="not-tabular" title={RASTER_TAB_TITLE} hint="" lines={lines} />;
}
