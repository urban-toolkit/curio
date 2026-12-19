# Tile2Net in Curio

**Data Loading → Tile2Net → Autark**

Use one georeferenced aerial RGB GeoTIFF to produce a Tile2Net sidewalk
baseline. **Tile2Net** runs pretrained segmentation and joins the
predicted areas across tile edges before building the pedestrian network.
The node runs in Curio's Python sandbox and makes its rasters and tables
available to native Autark and Data Export.

The package can be installed alongside the earlier 256-pixel prototype.
The example selects **Tile2Net (reference recipe)** from the Model Catalog.

## Provision the model once

This repository contains the computation functions and the model package
recipe. Use a local copy of the validated Tile2Net ONNX graph. Its SHA-256 is
`b7e5763174bc3b96b252d62ec460bae5914d2db23e892dc48e705e294f2c809a`.
The graph was exported on Apple Silicon from the
[pinned Tile2Net revision](https://github.com/VIDA-NYU/tile2net/tree/c737a4e8c8b907ee3c80739673c67140ce95483d)
using PyTorch 2.13.0. It takes normalized-by-255 float RGB in
`1 × 3 × 1024 × 1024` order, applies the model's channel normalization internally,
and returns four class logits per pixel. The upstream artifacts and hashes
recorded for the export are:

| Upstream artifact | SHA-256 |
| --- | --- |
| [Tile2Net satellite checkpoint](https://doi.org/10.6084/m9.figshare.33315570.v1) | `745f8c099e98f112a152aedba493f61fb6d80c1761e5866f936eb5f361c7ab4d` |
| [HRNet initialization checkpoint](https://doi.org/10.6084/m9.figshare.33315558.v1) | `0efec102d97f2ef58f0e258b2c3076b3704b93ffc2b73f64c8da5462c0037ef8` |

To rebuild the graph, download the [pinned source archive](https://codeload.github.com/VIDA-NYU/tile2net/tar.gz/c737a4e8c8b907ee3c80739673c67140ce95483d)
and place both upstream checkpoints in one directory under their original
names. Use an export environment with the upstream Python dependencies,
Python 3.12, PyTorch 2.13.0, NumPy 2.2.6, and ONNX 1.17.0. The converter
checks the source archive, both checkpoints, and the final ONNX file.

```sh
python docs/bring-your-own-model/tile2net/scripts/export_onnx.py \
  /path/to/tile2net-source.tar.gz /path/to/checkpoints /path/to/tile2net.onnx
```

Build the model archive from the known graph, supplying the usage terms for
your copy. The builder checks the graph's size and digest before packaging it.

```sh
python docs/bring-your-own-model/tile2net/scripts/build_model_package.py \
  /path/to/tile2net.onnx /path/to/tile2net-reference.curio.zip \
  --weights-terms 'Terms supplied with the local weights'
```

Import the ZIP into the Model Catalog on the Curio instance that will run the
workflow. The archive contains one **Tile2Net** template, its Python
functions, and the ONNX graph. Local CPU inference uses ONNX Runtime with
four threads. The computation needs the imported graph and the node's
declared Python dependencies. The export environment is for preparing the
model artifact.

## Run the example

1. Import [the example dataflow](examples/tile2net.trill.json) after
   installing the model in the Model Catalog.
2. Upload an 8-bit RGB GeoTIFF to the Data Catalog on that Curio instance and
   select it in the native **Data Loading** node. For a large image, upload a
   smaller GeoTIFF that preserves the source validity mask. Native Data
   Loading's bounds option preserves scalar nodata but drops a separate
   validity mask.
3. Run the loader, **Tile2Net**, and **Autark** in order. The example
   map uses the polygon and line layers over the tile coverage. The original
   RGB image stays in Data Loading. To show an existing color XYZ source,
   configure the optional `map.basemap.source` with its URL template and
   attribution and turn off the coverage fill. A direct GeoTIFF layer uses
   one band.
4. Connect **Data Export** to **Tile2Net** to download the complete
   named bundle. Set **Part** to a named output to download just that part.

| Output | Meaning |
| --- | --- |
| `coverage` | Tile IDs, extents, valid image coverage, and a flag showing whether the inference window was eligible for vectorization |
| `classes` | Raw Tile2Net class IDs for sidewalk (0), road (1), crosswalk (2), and background (3), with nodata (255) |
| `confidence` | The winning class's softmax score quantized to a byte, with 0 reserved for nodata |
| `sidewalk_polygons`, `crossing_polygons` | Vector areas from the stitched raster |
| `pedestrian_network` | PedNet linework built from the stitched geometry |
| `pedestrian_network_map` | Display copy on Autark's one-centimetre workspace grid |
| `provenance` | The run identifier and the imagery, model, and processing recipe |

## Processing recipe

The node resamples the GeoTIFF onto the zoom-19 Web Mercator grid with
bilinear interpolation and its validity mask. It starts at the northwest
tile of the input and runs the model on consecutive 4 × 4 blocks of
256-pixel tiles. Imagery gaps and padding to the east and south enter
inference as black. The output rasters mark those pixels as nodata.
The standalone `run_tile2net` example allows up to 48 stitched windows.

The [two city workflows](../../sidewalk-stewards/examples/CITIES.md) use
`run_city_tile2net` for up to 16 batches of 48 windows. The batches share
one grid and a single network construction step. Only cells with imagery
appear in their coverage tables. For long runs, prepare the baseline locally
and pass `--private-baseline` to the archive builder once per extraction.
An archive containing prepared results checks the model digest, raster
pixels, mask, spatial metadata and output checksums before reuse. A mismatch
stops the node. Keep these archives and their checkpoints private.

A window with more than 25% black pixels keeps its valid mask predictions
and is skipped for vectorization, following Tile2Net's geometry filter.
The coverage table records that decision for each base tile. Use a crop
with enough imagery to fill at least 75% of a stitched window if you need
polygons and a network for a small area.

The linework uses adapted geometry routines from
[Tile2Net `beeda45`](https://github.com/VIDA-NYU/tile2net/tree/beeda45ce2b9697e46c63b510dc5306d0ad0f662).
The adapter uses `Tile.map_features` for eligible windows,
`Grid.save_ntw_polygons` to merge the polygons, and
`PedNet.convert_whole_poly2line` to build the network. Pixels outside the
valid imagery are excluded before polygonization. The vector layers are
WGS 84. The exported network omits line fragments shorter than one
micrometre, which can arise when coincident points are reprojected.
For routing, convert the linework to a graph with explicit junctions.
A downstream Sidewalk Stewards repair checkpoint needs its separately
validated, rasterized polygon input and compatible confidence encoding.

## Verification

The West Loop regression uses the 2023 USDA NAIP crop in its original UTM
CRS. The test footprint spans 600 zoom-19 tiles and 40 stitched inference
windows. Python in the standalone Tile2Net installation independently
produces the PyTorch masks, while Curio loads the GeoTIFF in a native
Data Loading node and saves the ONNX and PedNet results through the
Data Catalog.

Using 256-pixel windows with the same weights and RGB pixels changed
12.29% of the class predictions. The comparison uses the 1,024-pixel
recipe on both sides. Curio and the installed Tile2Net model agree on
36,448,476 of 36,448,513 valid class pixels, and the confidence differs by
at most one byte. Six of the 40 windows exceed the black-pixel threshold
for vectorization.

When the two runs use the same geospatial libraries, the sidewalk and
crossing polygon intersections over union are 99.996% and 100%,
respectively. All 494 planar junctions with at least three incident line
segments match one-to-one within one metre with the same degree. In a
comparison with the separate standalone installation's library versions,
479 junctions match within one metre and over 99% of both networks' length
falls within one metre of the other network. Curio records the geospatial
library versions with each export.

The offline tests cover seam continuity, black padding, nodata,
crossing connections, unreferenced imagery and missing weights.

```sh
python -m pytest docs/bring-your-own-model/tile2net/scripts/tests
```
