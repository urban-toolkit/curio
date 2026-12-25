import React, { useEffect, useMemo, useState } from "react";
import type { DatasetCatalogItem, DatasetFormat } from "../../services/datasetCatalog";
import { datasetCatalogApi } from "../../services/datasetCatalog";
import { visiblePreviewColumns } from "../../utils/tabularPreview";
import { cellText, cellTooltip } from "../../utils/cellText";
import { durationCell } from "../../utils/durationText";
import styles from "../catalog/CatalogBrowseLayout.module.css";

const ROW_LIMIT = 3;
const MAX_COLUMNS = 4;
const EXCLUDE_COLUMNS = ["geometry", "geom", "wkt", "the_geom"];

const colors: Record<DatasetFormat, { fill: string; stroke: string; bg: string }> = {
  geojson: { fill: "rgba(47,143,74,0.12)", stroke: "rgba(47,143,74,0.3)", bg: "#F0FAF2" },
  csv: { fill: "rgba(59,111,212,0.1)", stroke: "rgba(59,111,212,0.25)", bg: "#F0F4FF" },
  json: { fill: "rgba(122,75,209,0.1)", stroke: "rgba(122,75,209,0.25)", bg: "#F7F2FF" },
  parquet: { fill: "rgba(251,170,105,0.12)", stroke: "rgba(251,170,105,0.3)", bg: "#FFF8F0" },
  geotiff: { fill: "rgba(46,104,116,0.1)", stroke: "rgba(46,104,116,0.25)", bg: "#F0F6F7" },
  shp: { fill: "rgba(122,72,101,0.1)", stroke: "rgba(122,72,101,0.25)", bg: "#F7F2F5" },
  bundle: { fill: "rgba(91,100,114,0.1)", stroke: "rgba(91,100,114,0.25)", bg: "#F2F3F5" },
  osm: { fill: "rgba(122,182,72,0.12)", stroke: "rgba(122,182,72,0.3)", bg: "#F4FAEF" },
  gpkg: { fill: "rgba(166,84,35,0.1)", stroke: "rgba(166,84,35,0.25)", bg: "#FBF4EF" },
  gtfs: { fill: "rgba(0,137,168,0.1)", stroke: "rgba(0,137,168,0.25)", bg: "#EFF9FB" },
  collection: { fill: "rgba(184,58,94,0.1)", stroke: "rgba(184,58,94,0.25)", bg: "#FCF2F5" },
  onnx: { fill: "rgba(138,106,18,0.1)", stroke: "rgba(138,106,18,0.25)", bg: "#FAF6EC" },
  netcdf: { fill: "rgba(52,68,154,0.1)", stroke: "rgba(52,68,154,0.25)", bg: "#F1F3FB" },
};

function formatCell(value: unknown): string {
  if (value == null) return "—";
  const text = cellText(value);
  return text.length > 20 ? `${text.slice(0, 17)}…` : text;
}

function DecorativePreview({ format }: { format: DatasetFormat }) {
  const c = colors[format] || colors.geojson;
  return (
    <svg className={styles.geoPreviewSvg} viewBox="0 0 296 112" fill="none" xmlns="http://www.w3.org/2000/svg">
      <path
        d="M60 80 L100 50 L145 62 L180 48 L210 68 L208 98 L165 106 L110 103 L60 96 Z"
        fill={c.fill}
        stroke={c.stroke}
        strokeWidth="1"
      />
      <path
        d="M80 84 L115 58 L148 68 L172 58 L195 74 L193 95 L160 100 L118 98 L80 92 Z"
        fill={c.fill}
      />
    </svg>
  );
}

export function DataCatalogGeoPreview({ dataset }: { dataset: DatasetCatalogItem }) {
  const [fetching, setFetching] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [unsupportedMessage, setUnsupportedMessage] = useState<string | null>(null);
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  // Each column's pandas dtype, which the preview names for a frame.
  const [dtypes, setDtypes] = useState<Record<string, string> | undefined>(undefined);

  useEffect(() => {
    let cancelled = false;
    setFetching(true);
    setError(null);
    setUnsupportedMessage(null);
    setRows([]);
    setDtypes(undefined);
    void datasetCatalogApi
      .preview(dataset.id, { rowLimit: ROW_LIMIT })
      .then((response) => {
        if (cancelled) return;
        if (response.unsupported) {
          setUnsupportedMessage(response.message || "Preview unavailable");
          return;
        }
        setRows((response.rows || []) as Record<string, unknown>[]);
        setDtypes(response.dtypes);
      })
      .catch((err) => {
        if (!cancelled) {
          setError((err as Error)?.message || "Preview unavailable");
        }
      })
      .finally(() => {
        if (!cancelled) setFetching(false);
      });
    return () => {
      cancelled = true;
    };
  }, [dataset.id]);

  const columns = useMemo(
    () => visiblePreviewColumns(rows, EXCLUDE_COLUMNS).slice(0, MAX_COLUMNS),
    [rows],
  );
  const showTable = !fetching && columns.length > 0 && rows.length > 0;
  const c = colors[dataset.format] || colors.geojson;
  const statusMessage = fetching
    ? "Loading preview…"
    : error || unsupportedMessage || (!showTable ? "No preview rows" : null);

  return (
    <div className={styles.geoPreview} style={{ background: c.bg }} aria-label="Dataset preview">
      {!showTable ? <DecorativePreview format={dataset.format} /> : null}
      {showTable ? (
        <div className={styles.drawerPreviewTableWrap}>
          <table className={styles.drawerPreviewTable}>
            <thead>
              <tr>
                {columns.map((column) => (
                  <th key={column} data-tooltip={column}>
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, ROW_LIMIT).map((row, rowIndex) => (
                <tr key={`${dataset.id}-${rowIndex}`}>
                  {columns.map((column) => {
                    // A duration reads in words, the count it stores in its tooltip.
                    const duration = durationCell(row[column], dtypes?.[column]);
                    const text = duration ? duration.text : formatCell(row[column]);
                    const said = duration ? duration.tooltip : row[column] == null ? text : cellTooltip(row[column]);
                    return (
                      <td key={column} data-tooltip={said}>
                        {text}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {statusMessage && !showTable ? (
        <span className={styles.geoPreviewStatus}>{statusMessage}</span>
      ) : null}
    </div>
  );
}
