# Optional local training host

The **stock Curio 0.17.559** workflow supports inference with a local ONNX export. The interactive **Train** panel belongs to a separate desktop integration. It needs a learning service, a training checkpoint or encoder, and a registered dataset. Importing a node package alone cannot install those services.

## Check a companion checkout

Use the companion host's own authenticated, local installation. Run the following from this directory before preparing any data.

```sh
python -B check_host.py "$COMPANION_CHECKOUT"
```

The check reads Python source only. It looks for the reference host's registration, guarded route declarations and worker file. Exit 1 means the expected layout is absent or incomplete. This is the expected result on stock Curio. A pass establishes source compatibility only. The check does not inspect accounts, images, models, local storage, the map bridge or a running server.

Use the companion's documented local start procedure and a **copy** of its workspace. Its authenticated blueprint runs inside that backend, using the owner's existing account, job registry and Model Catalog. The backend starts its own worker as `utk_curio.backend.app.sidewalk_learning.worker`. A standalone server would need to replicate that identity and state. This integration includes no service launcher, token proxy or Curio patch.

## Prepare the interactive session

1. Have the local operator register the source under the signed-in owner's account. The reference service expects a `sidewalk-learning.local-source/v1` record, verified original polygons and named zoom-19 tiles. It reads 256 × 256 RGB `tiles/<x>_<y>.jpg`, binary `masks_tile2net_polygons/<x>_<y>.png` and byte `masks_confidence/<x>_<y>.png` on the same EPSG:3857 grid. A saved `sidewalk-learning.dataset/v1` snapshot provides the initial dataset version. This is a separate operation from running the stock Tile2Net node.
2. Bind that version, the source ID, a workspace ID, the dataflow ID and covered tile keys as described in the Model Studio README. The live preview also needs the host's map bridge. A successful route check alone is insufficient for map interactions.
3. Install the local Stewards model with its `sources/learning.json` contract. ONNX supports prediction. Fine-tuning requires hash-matched, compatible `models/weights.pt` and the host's PyTorch implementation. Starting a fresh model requires the local ResNet34 encoder file selected by `CURIO_SIDEWALK_ENCODER_WEIGHTS`. Keep all files on the local machine.
4. In Map Editor commit the reviewed polygons. Select **Train** in Model Studio and save the explicit training labels. Unmarked areas stay out of the loss. Use at least two separate spatial groups for fitting and validation. The worker rejects shared imagery or overlapping regions between groups.
5. Start a training job. Inspect the resulting version and validation metrics in training history. The reference preset is a one-epoch local adaptation. Completion alone gives no accuracy guarantee. Explicitly activate a version to apply it. Verify that a rejected or failed run preserves the previous active model and the original Tile2Net layers.

## Service contract used by Studio

Every route below is relative to `/api/sidewalk-learning` on the same authenticated backend. Resource requests use opaque IDs or versions. Keep filesystem paths in operator-owned source registration.

| Request | Expected result |
| --- | --- |
| `GET /datasets/<version>?view=workspace` | Dataset identity and tile references, including grid and source hash |
| `POST /resources/tile`, `POST /resources/extend` | Read one registered tile or extend immutable workspace snapshots |
| `POST /reviews` | Save explicit reviewed labels against their source version and return the new dataset reference |
| `POST /models/validate` | Verify model identity, grid, five-channel input and checkpoint compatibility. Return `canInfer` and `canFineTune` separately |
| `GET` or `POST /studios/<workspace>/history` | Read model history or change the active version explicitly |
| `POST /studios/<workspace>/train` | Queue the saved label version with `mode` set to `fine-tune` or `fresh` |
| `POST /jobs/predict` | Queue selected tiles against the active model version |
| `GET /jobs/<run_id>` | Poll for `running`, `done` or `error`, with result or failure details |
| `POST /models/register` | Register a completed run in the owner's local Model Catalog |

When the companion is unavailable, use the stock Model Studio and Prediction previews nodes. They can apply the supported Dorchester ONNX checkpoint to the supplied raster and Tile2Net baseline and create local comparison cards without the training host.
