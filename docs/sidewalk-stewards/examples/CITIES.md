# Chicago and Dorchester workflows

Open each Trill file in a separate project. Both have the same ten nodes, sixteen connections and West Loop layout. Typology Studio and its linked plot sit above Model Studio and Autark. Map Editor edits copies of the baseline and proposals. Simple View displays predictions. Street View Panorama stays unconfigured for offline use.

| Workflow | City ID | Northwest z19 tile | Grid | Available tiles | Initial model tile | Inference windows / batches |
| --- | --- | --- | ---: | ---: | --- | ---: |
| [Chicago West Loop](cities/chicago-west-loop.trill.json) | `chicago-west-loop` | `134469_194848` | 30 × 20 | 600 | `134481_194857` | 40 / 1 |
| [Dorchester, Boston](cities/dorchester.trill.json) | `dorchester` | `158598_193981` | 100 × 92 | 9,200 | `158648_194027` | 575 / 12 |

These are the available imagery footprints. Edge padding and empty windows count toward the inference grid only. Each inference window spans 4 × 4 base tiles. The network is constructed once across the stitched result.

## Understand the results

* **Coverage** includes one row per available tile. A valid aerial tile can still have an unresolved assessment, for example when no interior sidewalk mask is visible.
* **Discovery** uses a smaller set of spatially disjoint windows. It holds out six checks, balances exploration across Tile2Net confidence bands and sectors, then tests for further recurring conditions in a fresh random stream when enough windows remain. Each city has its own frozen definitions and stopping record.
* **Projection** applies those definitions to the whole footprint. Use a candidate axis to select tiles exhibiting its condition on Autark. Use **Flags only** to see the subset that also triggered the geometry check. A chart value of −1 means unresolved.
* **Inspection** presents six spot checks per area. The [discovery method and limitations](../discovery/README.md) explain why these checks cannot establish saturation or confirm error rates. The screen compares a mapped mask with its derived line. It cannot find sidewalks absent from both layers.

## Prepare private inputs

Keep imagery, evidence, precomputed baselines, weights, project bindings, saved outputs and reviews outside the checkout. Use the [synthetic walkthrough](README.md) to try the interface without local data.

1. Create two empty projects. Use a trusted [local companion page](../local/README.md) served only on loopback. The interactive Apply and Train controls require the [learning service](../local/training/README.md).
2. Use the [Tile2Net model and dependencies](../../bring-your-own-model/tile2net/README.md) with the Curio Python environment. Prepare an 8-bit RGB GeoTIFF for each grid in EPSG:3857 with 256 × 256 pixels per cell. Mask missing cells completely. Leave no partially masked cells. Set `root` to a private directory outside the checkout, `model` to the verified ONNX graph and `page` to the private page directory.
3. Run the following from the checkout root for each city. Set `city` and `tile` from the table, `image` to the corresponding GeoTIFF and `project` to the new project ID. Supply `avoid.json` as a private JSON array of all previously used or reserved z19 tile IDs in `x_y` form. Use an empty array only for a fresh study.

```sh
ss=docs/sidewalk-stewards
work="$root/$city"
mkdir -p "$work"
python "$ss/prepare_city.py" "$city" "$work" extract "$image" "$model"
python "$ss/prepare_city.py" "$city" "$work" review "$image" --exclude "$work/avoid.json"
python "$ss/prepare_city.py" "$city" "$work" bind "$project" "full-$city"
python "$ss/city_basemap.py" "$city" "$image" "$work/packet" "$page"
```

If interrupted, repeat the extraction command to reuse verified window checkpoints. A completed extraction or sample is protected against overwriting. Use a new private directory to repeat the study. The basemap builder verifies the source digest and writes a new `sidewalk-imagery/<city>` directory at zooms 12–19. Serve it from the same local origin as the map.

4. Prepare each city's [Model Studio binding](../model-studio/README.md#optional-interactive-integration). The generated `binding.json` lists the covered cells and starts with no training tiles. For interactive model use, register the same imagery with the local service and use its workspace, source ID, dataset version and registered training subset in the binding. Set `geoai` to the local building model.

```sh
frontend="$PWD/utk_curio/frontend/urban-workflows"
python "$ss/model-studio/build_package.py" --city "$city" --tile "$tile" \
  --curio "$PWD" --geoai "$geoai" --binding "$work/binding.json" "$work/studio.curio.zip"
node "$ss/typology-review/build.cjs" "$work/types" "$work/packet" "$frontend" "$city"
(cd "$work/types" && zip -qr ../types.curio.zip manifest.json scripts sources)
```

5. After both extractions finish, build one **private** Tile2Net archive for this local instance. This avoids repeating long inference inside an interactive node. Set `terms` to the usage terms for your weights.

```sh
python docs/bring-your-own-model/tile2net/scripts/build_model_package.py \
  "$model" "$root/Tile2Net.curio.zip" --weights-terms "$terms" \
  --private-baseline "$root/chicago-west-loop/extraction" \
  --private-baseline "$root/dorchester/extraction"
```

6. Import this archive, [Sidewalk Stewards](../README.md#work-with-a-real-area), [Street Vision](../street-vision/README.md) and one copy of the shared GeoAI model. Import both pairs of Studio archives in Node Catalog. Attach only the matching pair and four shared packages to each project. Load its Trill file, choose the GeoTIFF in Data Loading and run Tile2Net. The private archive requires an exact imagery and mask match. Typology Studio verifies the upstream run identity. Confirm that selections highlight the same area on Autark and edits leave the upstream baseline intact.

The basemap credit identifies the local area. Supply the imagery provider's required attribution in `map.basemap.source.attribution` for your source before sharing a map. The portable examples contain no city imagery or saved results. Internal IDs containing `west-loop` are shared interaction identifiers. Regenerate the two templates with `python docs/sidewalk-stewards/cities.py NEW_DIRECTORY`.
