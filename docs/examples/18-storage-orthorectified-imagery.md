# Example: Storage: orthorectified imagery

A folder of drone tiles, one GeoTIFF per tile, in a subfolder per year:

```
orthos/
  2023/  tile_0001.tif  tile_0002.tif
  2024/  tile_0001.tif  tile_0002.tif
```

The example storage source declares it as one resource, and the Discovery
Catalog adds it to the Data Catalog as one collection: an index with a row per
tile, while the tiles stay where they are.

```jsonc
{ "id": "orthos", "name": "Drone orthoimagery", "kind": "rasters",
  "path": "orthos/{year:int}/{tile}.tif" }
```

This example reads the committed copy of that collection, **Example drone
orthoimagery**, so it runs as it opens. Adding **Drone orthoimagery** from the
**Example storage** source gives you the same thing.

## Pipeline overview

```mermaid
flowchart LR
  L[`Data Loading`<br/>the tile collection] --> M[`Vega-Lite`<br/>footprints by year]
  L --> F[`Python Computation`<br/>2024 only]
  F --> P[`Mosaic Map`<br/>the 2024 photos]
  F --> B[`Python Computation`<br/>band means]
  B --> V[`Simple View`<br/>the means]
```

## Load the collection

```python
collection = curio_load_collection("data.curio.storage-orthos")

return collection
```

The rows are a GeoDataFrame: each tile's footprint in EPSG:4326, and its
`year` and `tile` from the path, with `crs`, `transform`, `width`, `height`,
`bands` and `dtype` read from the file. `path` is where the tile can be
opened.

## Where the tiles fall

```json
{
  "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
  "description": "Each tile's footprint, one panel per year it was flown.",
  "facet": {
    "column": {
      "field": "year",
      "type": "nominal",
      "title": "Year"
    }
  },
  "spec": {
    "width": 200,
    "height": 200,
    "mark": {
      "type": "geoshape",
      "stroke": "white",
      "strokeWidth": 1
    },
    "encoding": {
      "color": {
        "field": "year",
        "type": "nominal",
        "title": "Year"
      },
      "tooltip": [
        {
          "field": "tile",
          "type": "nominal"
        },
        {
          "field": "year",
          "type": "nominal"
        },
        {
          "field": "crs",
          "type": "nominal"
        }
      ]
    }
  }
}
```

## One year's photos on a map

Filter to one year first: the two years cover the same ground, and a map draws one image under its layers.

```python
tiles = input_0

return tiles[tiles["year"] == 2024]
```

**Mosaic Map**, a node of the [Media package](../../packages/curio.media@1/README.md),
draws a table of image files as one image on an Autark map. It opens with that
map already written: the basemap names the node's input, `input_0`, so the map
draws every file its rows name, each where it lies, under the map's layers. This
one adds a title for the photos and one layer, and leaves out the legend:

```json
{
  "map": {
    "basemap": {
      "source": {
        "urlTemplate": "[!! input_0 !!]",
        "attribution": ""
      },
      "title": "2024 orthophotos"
    },
    "layerRefs": [
      {
        "dataRef": "[!! input_0 !!]",
        "title": "Footprints",
        "color": "#ffd400",
        "opacity": 0.25
      }
    ],
    "showUi": {
      "legend": false
    }
  }
}
```

The layer is the same table, which draws the footprints over the photos. An
`opacity` of 0.25 lets the photos show through. With an empty `attribution`,
the map credits the source the collection was added from. The files must share
their CRS, cell size, bands, number type and no-data value. An **Autark** node
draws the same map from the same text. See
[Large rasters as map tiles](../USAGE.md#large-rasters-as-map-tiles).

The package's **Mosaic Rasters** joins the same files into one raster instead,
for a node that reads one.

## The mean of each band

A node that computes on the photos reads their files one at a time, each from
its row's `path`:

```python
import pandas as pd
import rasterio

photos = input_0

# Each file's cells, added up band by band, one file at a time.
totals, pixels = 0, 0
for path in photos["path"]:
    with rasterio.open(path) as photo:
        bands = photo.read()
    totals = totals + bands.sum(axis=(1, 2))
    pixels += bands[0].size

return pd.DataFrame({
    "band": [f"band {i + 1}" for i in range(len(totals))],
    "mean": (totals / pixels).round(2),
    "files": len(photos),
    "pixels": pixels,
})
```

The mean over several files is the sum of all their pixels divided by how many
pixels there are. Averaging the files' own means gives another number when the
files differ in size, since a small file then counts as much as a large one.

**Simple View** shows a row for each of the three bands: its mean, and the 2
files and 2,048 pixels it is taken over.
