/**
 * What a type of data is called and its color, where a loader says what it
 * loads: its color is the Data Catalog's for the format. Its icon is the one
 * the loader's manifest names for it (`dataIconRefs`), never one from here.
 */
import type { LoaderDataType } from "../services/datasetCatalog/loaderProfile";

const LABELS: Record<Exclude<LoaderDataType, "unknown">, string> = {
  geojson: "GeoJSON",
  shp: "SHP",
  gpkg: "GeoPackage",
  csv: "CSV",
  parquet: "Parquet",
  geotiff: "Raster",
  netcdf: "NetCDF",
  json: "JSON",
  osm: "OSM",
  collection: "Collection",
  gtfs: "GTFS",
  bundle: "Bundle",
  onnx: "ONNX",
  dataframe: "Table",
  geodataframe: "Geo table",
  raster: "Raster",
};

/** The format whose color a type a run returned takes. */
const COLORED_AS: Partial<Record<LoaderDataType, string>> = {
  dataframe: "csv",
  geodataframe: "geojson",
  raster: "geotiff",
};

export interface DataTypeVisual {
  label: string;
  color: string;
}

/** Null of a type nobody knows. */
export function dataTypeVisual(type: LoaderDataType): DataTypeVisual | null {
  if (type === "unknown") return null;
  return { label: LABELS[type], color: `var(--curio-format-${COLORED_AS[type] ?? type}-on-tint)` };
}
