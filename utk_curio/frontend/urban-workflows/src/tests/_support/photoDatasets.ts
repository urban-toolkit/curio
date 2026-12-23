/**
 * One aerial photo as the Data Catalog lists it in its two forms: added as map
 * tiles, which nodes download as they read them, and downloaded whole, as one
 * GeoTIFF, before its source gave tiles.
 */
import type { DatasetCatalogItem, DatasetCollection } from "../../services/datasetCatalog";

const BLOCK: DatasetCollection = {
  kind: "rasters",
  sourceId: "source.example.aerial-photos@1",
  sourceName: "Cook County Aerial Imagery 2025",
  provider: "request",
  resourceId: "photo",
  resource: "photo",
  resourceName: "Cook County aerial photo 2025",
  path: "",
  fields: [],
  counts: { raster: 1 },
  fileCount: 1,
  totalBytes: 0,
  hasGps: false,
  probeErrors: 0,
  indexedAt: "2026-12-22T15:00:00Z",
  fingerprint: "f",
  crs: ["EPSG:3857"],
  bounds: [-88.2942, 41.441, -87.4912, 42.1782],
};

/** The photo as map tiles. */
export function photoOfTiles(over: Partial<DatasetCatalogItem> = {}): DatasetCatalogItem {
  return {
    id: "imported.xtiles",
    title: "Cook County aerial photo 2025",
    origin: "imported",
    format: "collection",
    uri: "",
    path: "/x/data/index.parquet",
    consumerNodeIds: [],
    createdAt: "2026-12-22T15:00:00Z",
    updatedAt: "2026-12-22T15:00:00Z",
    tags: [],
    rowCount: 1,
    collection: { ...BLOCK, tiles: { size: 256, zoom: 19, minZoom: 8, maxZoom: 20 } },
    ...over,
  };
}

/** The photo downloaded whole. */
export function photoDownloadedWhole(over: Partial<DatasetCatalogItem> = {}): DatasetCatalogItem {
  return photoOfTiles({
    id: "imported.xwhole",
    collection: { ...BLOCK, totalBytes: 4096, crs: ["EPSG:32616"] },
    ...over,
  });
}
