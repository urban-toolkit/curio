# Model Studio and Simple View

Start with the **stock Curio** build for the first run. It uses Python package functions and Curio's existing Map Editor. The optional interactive sources preserve the Apply and Train panels from the local integration. They require the additional host services described below. All builds share the same package ID, `curio.sidewalk-model-studio@1`. Install one build in a fresh workspace. Replacing the package in an existing workspace affects other flows that use it.

## Stock Curio

From this directory, choose an unused path for the zip. Import the resulting package through the Node Catalog.

```sh
python build_package.py /tmp/studio.curio.zip
```

1. Connect the source georeferenced RGB raster to **Model Studio** input 0 and the Tile2Net bundle to input 1. This is the same image used for extraction.
2. Run Model Studio. The default build copies the three baseline layers and picks up either proposal layer if already present. With no predictions, both proposal layers are empty. This is a wiring check.
3. Connect the result to **Map Editor**. On each baseline layer use `feature_id` as the key. On each proposal layer use `proposal_id`. Display the edited result in the native Autark map. Keep the upstream Tile2Net output for comparison.
4. In parallel connect Model Studio to **Prediction previews** input 0 and the same raster to input 1. Feed its table to the native **Simple View** gallery. Use `id` for the proposal key, `image_url` and `overlay_url` for the image pair, and `proposal`, `kind`, `tile` and `model` as descriptors. The `interacted` field starts at `"0"`. This branch previews the proposals. Editing takes place on the Map Editor branch.

| Upstream bundle key | Editor layer | Behaviour |
| --- | --- | --- |
| `sidewalk_polygons` | `editable_sidewalk_polygons` | Copy |
| `crossing_polygons` | `editable_crosswalk_polygons` | Copy |
| `pedestrian_network_map` | `editable_pedestrian_network` | Copy |
| `building_footprint_proposals` | Same name | Optional proposals |
| `sidewalk_stewards_proposals` | Same name | Optional proposals or local inference |

Each input vector layer must be a GeoDataFrame with a declared CRS. Model Studio returns named GeoJSON layers in WGS84. Repeated baseline geometry in a layer is rejected to prevent ambiguous edit IDs. For imported proposals, supply a unique `proposal_id`, `pilot_window` (a zoom-19 `x_y` tile) and `model`. Regenerating predictions or changing the source geometry may invalidate saved edits. Keep the original baseline and review a new run in a copy.

Model Studio assigns IDs from the original shapes before preparing the map. It repairs polygon copies that are invalid or would intersect themselves on Autark's centimetre grid. A polygon that collapses to a line or a point on that grid is omitted from the editable display and counted in the run log. The Tile2Net polygons remain available in the original output.

## Run Sidewalk Stewards locally

Install the local `model.sidewalk.stewards-dorchester@1` checkpoint in the Model Catalog and ensure ONNX Runtime is installed in the sandbox environment. Build this variant in place of the wiring check, substituting a tile covered by your raster.

```sh
python build_package.py --stewards --tile 262144_262143 /tmp/studio-stewards.curio.zip
```

The tile in the command belongs to the synthetic example. Use the node's `tile` argument to change it. The inference variant reads the same two inputs plus the model via `curio_load_model`. It requires 8-bit RGB imagery and single-band Tile2Net `classes` and `confidence` rasters on the same north-up EPSG:3857 zoom-19 XYZ grid. A tile is 256 pixels square. The class raster uses 0 for sidewalk and 255 for nodata. The confidence raster uses bytes with nodata 0.

For a selected tile, the module reads a 512 × 512 context window and passes RGB, sidewalk mask and confidence to the local CPU model. It retains valid new sidewalk pixels above 0.5 in the central 256 × 256 tile. These become unreviewed polygon proposals. No baseline pixels are removed. The stock build runs one tile at a time. Empty predictions yield an empty gallery. A gallery contains local, spatially aligned 128 × 128 PNG crops and transparent overlays as data URLs with an 8 million character limit across both image fields. Treat outputs and any exported flow containing them as private imagery.

## Optional interactive integration

The `sources/studio` frontend retains the later local Apply and Train tabs, Shift multi-selection, active tile spotlight, on-map preview, proposal selection, gallery and committed Map Editor labels. Open **Model settings** beside the model selector to change the active Sidewalk Stewards model or the GeoAI score threshold. Settings stay open when switching between Apply and Train. Training labels, history and resources stay in Train.

Its interactive host must provide the live map bridge (`window.curioRecifeLiveMap`), compatible project and history APIs, the local `/api/sidewalk-learning` service, and private XYZ imagery under `/file/<imageryPath>/19/<x>/<y>.png`. **Stock Curio alone does not provide this integration.** GeoAI is inference-only. The training panel uses the local learning service for Sidewalk Stewards. The basic stock builds above never require these services.

The integration uses node IDs `load-orthophoto`, `tile2net-extraction`, `model-studio`, `building-proposal-map-editor`, `inspect-network`, `west-loop-prediction-rows` and `west-loop-prediction-review`. The Studio feeds the editor, and the editor feeds Autark. The setup button can add the map interaction edge and migrate earlier Studio settings in the bound project. Use a separate local copy.

Copy `binding.example.json` outside the repository. Set the exact dataflow ID, learning workspace, dataset version, source identifier and local imagery path. List the XYZ keys in `coveredTiles` and the subset enabled for training in `trainingTiles`. The W01–W04 aliases are synthetic examples. Use a local Curio checkout with its frontend dependencies installed, the approved GeoAI ONNX export described in `sources/WEIGHTS-LICENSE.txt`, and the separate Stewards checkpoint. The builder checks the GeoAI export size and digest.

```sh
python build_package.py --curio "$CURIO_CHECKOUT" --geoai "$GEOAI_ONNX" \
  --binding "$LOCAL_BINDING" --tile 262144_262143 /tmp/studio-ui.curio.zip
```

The interactive build creates two private archives. Import `studio-ui.curio.zip` through **Node Catalog**. It contains the controls and the local workflow binding. Import the sibling `geoai.curio.zip` through **Model Catalog**. It holds the GeoAI building model and its license. Use `--geoai-output` to choose another path for the model. Add both packages and the Sidewalk Stewards model to the project. The stock Studio builds contain no binding or weights.

## Checks

```sh
python -B -m pytest -q -p no:cacheprovider test_studio.py
```

The tests use artificial rasters and geometry. They verify baseline isolation, a known repair clipped to the target tile, aligned gallery crops, missing or misaligned inputs, and both stock archives. The repair test needs ONNX Runtime. For a manual check on the integration host, apply to two selected tiles, compare the selection in the gallery and map, make a single edit, then verify the original Tile2Net layer and the other tile remain unchanged.
