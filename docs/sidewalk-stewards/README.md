# Sidewalk Stewards in Curio

Start with one georeferenced aerial image. Follow a sidewalk from the original Tile2Net extraction through model suggestions, a visual comparison and an explicit map edit. The same baseline also supports an independent investigation of where mapping errors recur.

This is a set of opt-in package recipes and example workflows for [Curio 0.17.559](https://github.com/urban-toolkit/curio/commit/69d0ce1e6083e9d7f3aa5b0f3939b254ef24598f). It adds no built-in node, migration or server route. The example uses Curio's existing Autark, Map Editor and Simple View. All published examples use invented data or empty input slots.

## Start here

Use a fresh local workspace with Curio's Python and frontend dependencies installed. Run from the repository root with the Curio Python environment active. The walkthrough also uses Pillow, rasterio, GeoPandas, NumPy, pandas and Shapely. The build runs the package UI tests with the installed frontend dependencies, including jsdom.

```sh
work=$(mktemp -d)
python -B docs/sidewalk-stewards/build_demo.py "$work/demo"
```

Open the [walkthrough](examples/README.md) and import the four archives and [example dataflow](examples/synthetic.trill.json) from the resulting directory. The drawing and example baseline replace the two input nodes in the production flow. The remaining eight nodes have the same responsibilities. The example contains two fabricated proposals and a frozen four-case review packet. It exercises the interface without downloading models. Completed user reviews and city imagery are excluded.

For the interactive integration, open one of the [two city workflows](examples/CITIES.md) in its own project. [Chicago West Loop](examples/cities/chicago-west-loop.trill.json) and [Dorchester](examples/cities/dorchester.trill.json) share the same layout, ten nodes and sixteen connections. Each uses its own local imagery and Studio packages. Full-area extraction and condition matching cover the available imagery. Typology Studio draws a smaller discovery sample and presents six human spot checks per area.

## How the nodes work together

Use **Built-in** for Map Editor, Autark and Simple View. Open **Node Catalog** for Model Studio, Typology Studio and Street View Panorama. **Model Catalog** holds the trained models, including GeoAI buildings in the interactive setup.

The workflow follows Curio's output-saving preference, off by default. Map Editor records committed edits in the workflow and replays them on copies of the original layers. To reuse a result in another workflow, enable the database icon on that node and run it. **Data Catalog → Saved outputs** then lists the dataset under the node's name. Dragging it onto the canvas loads the data.

```mermaid
flowchart LR
    I[Data Loading] --> T[Tile2Net]
    I --> S[Model Studio]
    T --> S
    T --> M[Autark map]
    S --> E[Map Editor] --> M
    I --> P[Prediction previews]
    S --> P --> G[Simple View]
    T --> Y[Typology Studio] --> C[Sidewalk Typology PCP]
    C -. selection .-> Y
    Y <-. selected tiles .-> M
    M <-. location .-> V[Street View Panorama]
```

| Node | What the reviewer can check |
| --- | --- |
| Data Loading | One local RGB GeoTIFF supplies both extraction and model imagery. |
| [Tile2Net](../bring-your-own-model/tile2net/README.md) | The reference recipe produces class and confidence rasters, coverage, sidewalk and crossing polygons, a network and a run identity. The display copy is separate from the analytical network. |
| [Model Studio](model-studio/README.md) | Prepare three editable baseline copies plus separate Stewards and building proposal layers. Run local Stewards inference on a chosen tile when authorized weights are available. |
| Map Editor | Commit an edit by feature ID or proposal ID. Rerun the editor to replay the edits. The source extraction stays unchanged. |
| Autark map | Inspect coverage and the five editor layers. The native map receives independent baseline and editor inputs. |
| Prediction previews | Create aligned aerial and overlay crops with stable proposal IDs. Empty predictions produce an empty table. |
| Simple View | Use Curio's native Simple View gallery to compare those proposals. Gallery selection alone never commits an edit. |
| [Typology Studio](typology-review/README.md) | Open a frozen report of possible urban conditions and mapping discrepancies. Check a small sample with one judgment per feature. A point, rectangle, freehand region or unclear location records evidence separately from edits. |
| Sidewalk Typology PCP | Brush a native parallel coordinates plot or select a heading. Separate columns encode overlapping candidate membership, measured cover and confidence. A candidate flag does not certify an error. |
| [Street View Panorama](street-vision/README.md) | Optionally inspect an explicit location. Direct picking and the Stewards pointer use the local adapter. Leave the provider unconfigured to stay offline. |

The [migration table](street-vision/legacy.md) maps earlier Preparation, Map Sources, Tile Edit, Suggestion Gallery, Previews and Model Studio prototypes to this workflow. [Pair calibration](../sidewalk-calibration/README.md) is an independent research check, outside the map editing path.

## Choose a runtime

| Capability | Required installation |
| --- | --- |
| Synthetic layers, prediction cards, native editor and plot | Standard Curio and the four walkthrough packages |
| Tile2Net and trained Stewards prediction | Standard Curio plus the two locally provisioned Model Catalog archives and inference build of Model Studio |
| Map evidence overlays, direct picking, area drawing and tile focus | [Optional local companion page](local/README.md) and a live Map Editor → Autark data connection. This build reads Curio's internal map registry. Recheck it when upgrading. |
| Interactive Apply and Train tabs, multi-tile previews and training jobs | The [interactive build](model-studio/README.md) and the [companion learning service](local/training/README.md) with authorized local assets. The service is a separate dependency. |
| Street-level photos | A configured external provider. Requests leave the machine. The workflow can run without this service. |

The standard Model Studio is a code node. The optional desktop integration has additional controls. Both variants share a package ID, so install only one per workspace. The previous live sessions use private bindings, training records and saved edits. This project never opens or rewrites those sessions.

## Work with a real area

The aerial image is the raw geographic input. Model weights are deployment dependencies. A sampling plan and detector observations are additional inputs for the research branch. To run just the extraction, use the [three-node Tile2Net example](../bring-your-own-model/tile2net/examples/tile2net.trill.json).

1. Follow the [Tile2Net recipe](../bring-your-own-model/tile2net/README.md). Import the resulting model. Use the same ONNX graph, image bytes and library versions for the extraction and the evidence packet.
2. For repair inference, build a private package from the authorized Dorchester export. The [builder](stewards/build.py) checks the graph digest. The optional `--checkpoint` flag also verifies and bundles the original training weights. Original training metrics are unavailable.
3. For combined review, prepare the [sampling plan and local report](discovery/README.md). The crop adapter currently requires a complete z19 XYZ-aligned Web Mercator raster. Its second local extraction keeps review images and the plot tied to the computed run ID. If Curio reports a mismatch, rebuild with the same environment and input. Never overwrite the ID.
4. Build the Studio packages and flow with the same tile, profile and evidence. The following commands assume `work` is a new private directory and `packet` is the path to the completed packet. Set `tile` to a covered z19 `x_y` and `repair` to the local repair ONNX path.

```sh
ss=docs/sidewalk-stewards
python "$ss/stewards/build.py" "$repair" "$work/repair.curio.zip"
python "$ss/model-studio/build_package.py" --stewards --tile "$tile" "$work/studio.curio.zip"
node "$ss/typology-review/build.cjs" "$work/types" "$packet"
(cd "$work/types" && zip -qr ../types.curio.zip manifest.json scripts sources)
python "$ss/workflow.py" "$packet" "$work/local.trill.json" --mode stewards --tile "$tile"
python scripts/validate_trill.py "$work/local.trill.json"
```

5. Import the private repair and Tile2Net models via Model Catalog, then the Studio packages and [Street Vision](street-vision/README.md) via Node Catalog. Open the generated dataflow, choose the same GeoTIFF and run upstream first. For baseline-only editing, omit the repair package, omit `--stewards` and choose `--mode baseline`. Use `--mode interactive` only with the corresponding companion installation.
6. Keep real packets, model archives, training records, review exports and generated workflows in private storage. A gallery can contain actual image pixels and the review package embeds crops.

## Verification

Run these checks from a source checkout with Curio's testing dependencies, the Tile2Net dependencies including centerline, and the frontend dependencies available.

```sh
python -m pytest -q docs/sidewalk-stewards docs/sidewalk-calibration docs/bring-your-own-model/tile2net/scripts/tests
python scripts/validate_trill.py docs/sidewalk-stewards/examples/synthetic.trill.json
python scripts/validate_trill.py docs/bring-your-own-model/tile2net/examples/tile2net.trill.json
```

For a manual integration check, run the [walkthrough](examples/README.md) in a separate workspace. Compare the two gallery cards, edit one proposal, inspect the other four layers and confirm the original baseline is unchanged. On the companion page, select a candidate, clear it and audit both cases. Verify that the map preserves the selected view across editing. The automated tests use a simulated browser host and native Python editing functions. Live WebGPU drawing, authenticated training and external panorama retrieval require separate checks.
