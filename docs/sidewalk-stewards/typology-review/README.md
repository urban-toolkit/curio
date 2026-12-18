# Typology Studio and linked parallel coordinates

Typology Studio lets a reviewer inspect potential mapping failures in their urban context. It reads a frozen local packet and the matching Tile2Net run. When the packet includes an agent report, **Candidate types** opens first and **Start audit** presents only the selected sample. The linked native Autark parallel coordinates plot (PCP) contains every measured case in the packet. One tile may support multiple hypotheses.

## Reproduce the interface

Use this checkout's installed Curio frontend dependencies and Python with Pillow. The build uses Node.js, webpack, babel-loader and the Babel env, React and TypeScript presets. The test also uses jsdom, React and React DOM. Run from the repository root in the Curio environment.

```sh
studio=docs/sidewalk-stewards/typology-review
work=$(mktemp -d)
pkg="$work/curio.tile2net-typology-review@1"
python3 "$studio/synthetic.py" "$work/packet"
node "$studio/build.cjs" "$pkg" "$work/packet"
python3 scripts/regen_integrity.py "$pkg"
node "$studio/tests/smoke.cjs" "$work/packet" "$pkg"
node "$studio/tests/city.cjs" "$work/packet"
```

The fixture uses four schematic streets, invented measurements, a fixed two-tile hypothesis and two audit cases. No trained model is needed. The test mounts the compiled behavior with a simulated Curio host, verifies binary membership for all four tiles, triggers selection by mouse and keyboard, checks the two-case review screen and rejects an upstream run mismatch. Real map drawing, model quality and statistical claims are outside this test.

The second test generates 9,200 synthetic tile records with two audit cases. It exercises the compiled package with one candidate and with none. It checks the projected measurements, unresolved tiles, condition matches, detector flags, brush selections and hidden graph during the audit against a simulated local map.

Use a fresh output folder each time. The builder and smoke test accept a final optional path to `utk_curio/frontend/urban-workflows` in another checkout. With real evidence, the **whole generated package is private**. It contains the four JPEG views per case and packet metadata. Keep it, the input packet and review exports out of version control. Install only into a separate local Curio profile to preserve any existing packet under the same package ID.

## Connect the nodes

| Source | Target | Purpose |
| --- | --- | --- |
| Tile2Net | Typology Studio (`typology-review`) | JSON carrying the frozen run ID. The fixture provides `baseline.json`. |
| Typology Studio | Native Autark PCP (`west-loop-typology-pcp`) | Geodataframe of z19 tile footprints, measurements and candidate support. |
| Native Autark PCP | Typology Studio | Interaction with `case_id` for brush selection. |
| Native Autark map (`inspect-network`) | Typology Studio | Map selection from `coverage.tile_id`. |

The Studio template is `curio.tile2net-typology-review/review`. Use `review-config.json` as its node content and `pcp.json` for a native `curio.builtin/autk-grammar` plot. Both are generated with the synthetic packet. The Studio reads a matching baseline inline or through the local Curio host. Its packaged review expects `window.curioRecifeLiveMap.editMap` and `editMapLayerId` from the integration's map adapter. The contract is in [typologyReviewMap.ts](sources/typologyReviewMap.ts). Stock Curio alone does not provide that bridge. A reviewer can judge an output only after the corresponding evidence is visible on the connected map.

The plot receives the `west_loop_typology_metrics` layer in EPSG:3395. On a signed-in local workflow the package can update only its directly linked native PCP's columns using Curio's conditional node-history API. It checks the node ID, link, mark and data reference first. Candidate columns use 1 for membership and 0 otherwise. Select a column heading to highlight members or values above zero, then select again to clear. Enter and Space also activate the heading. Heading events rely on the native plot's rendered `.autkAxisLabels .axis-label` elements. Brushing uses the existing Autark selection event. No Autark or Curio source change is needed.

## Explore an entire study area

The [two city templates](../examples/CITIES.md) require `tile-classification.json` alongside the audit packet. The plot shows every available tile. Only audit cases require four image crops. Evidence for other tiles comes from the local map.

- **Show matches on map** highlights all tiles that meet a proposed condition. Each tile can match several conditions. **Flags only** narrows the selection to matches with the detector signal. Both selections are provisional. A detector flag still needs human verification.
- For each candidate, 1 means the condition is present and 0 means it is absent. −1 means the tile could not be assessed. Select **Unresolved** to inspect these tiles. A pixel count of −1 also means that measurement was unavailable.
- **Start audit** opens the separate sample. The graph and selected tile outlines disappear during review. Returning to **Candidate types** restores the selection.

The classification file carries the packet name, run ID, discovery snapshot and one unique row per tile. Rows bind each `caseId` to an `x_y` tile ID, raw pixel counts, an `assessable` flag, `candidateIds` and the optional subset `flaggedCandidateIds`. The builder checks the report's match lists against the table and cross-checks audit measurements. Studio checks the expected tile count and grid extent on opening a city template. Keep the table and generated package private.

## Prepare a packet

Inspect the metadata produced by [synthetic.py](synthetic.py) for the field shapes. Supply a distinct packet ID and the original Tile2Net run ID. Use [the local packet builder](../discovery/README.md) to prepare the files in the evidence directory.

- `candidate-provenance.json` binds each case ID to a unique z19 tile in `x_y` format, the center-tile anchor in 512-pixel crop space, geographic bounds, network count and SHA-256 digests of each view.
- `<case>-aerial.jpg`, `<case>-mask.jpg`, `<case>-network.jpg` and `<case>-combined.jpg` must show the same 512 × 512 crop with a central 256 × 256 target tile. The builder checks each digest. The crop producer is responsible for georeferencing and visual registration.
- `baseline-metrics.json` supplies raw sidewalk and low-confidence pixel counts when no morphology measurement is available. The plot omits unmeasured axes.
- An optional `morphology-metrics.json` supersedes those counts and supplies a row per case on the same baseline. Seven potentially overlapping prompt masks give cover fractions on a z18 parent. The PCP displays these as percentages. The final measurement counts pixels below 200 on the Tile2Net confidence byte scale in the z19 tile, with 65,536 valid pixels. Several tiles can share the same parent. Neither cover nor confidence establishes a mapping error.

An optional `agent-report.json` switches on the agent-first interface. The producing process must finish discovery and choose the audit sample **before** the build. Studios read the frozen report and do not train the detector or infer support from the review.

```json
{
  "runId": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "status": "Synthetic example · Provisional results only",
  "auditIds": ["W02", "W03"],
  "candidates": [
    {
      "id": "demo-gap",
      "title": "Driveway gap",
      "condition": "Sidewalk through a driveway",
      "discrepancy": "Missing segment",
      "caseIds": ["W01", "W02"],
      "blocks": 1
    }
  ]
}
```

The report must reference the same run and known cases. The builder checks ID uniqueness, a nonempty audit sample and plausible block counts. The producer is responsible for verifying block independence. A digest separates browser sessions for different frozen reports. During an audit, the Studio hides the connected plot and its selection highlights and shows only the requested cases. Audit links on candidate cards remain hidden until the sample is complete. This interface reduces cues. A person who has explored the full plot beforehand may still remember which tiles support a candidate. Use a separate blinded reviewer for independent validation.

Reviewers can judge the combined overlay, inspect individual layers, flag multiple discrepancies and mark points, rectangles or outlines. They can also record an unclear location. Review progress is stored locally in the browser. Use **Review options** to export a backup or resume from a file. The summary counts any mapping issue on an audited feature. Establishing excess error risk for a specific condition needs fresh matched controls and independently assessed outcomes.

## Optional local tools

- [measure_morphology.py](local-agent/measure_morphology.py) uses Python 3.11+, NumPy, rasterio, Pillow, PyTorch, Transformers with SAM 3 support and a locally prepared checkpoint. Inputs are the review configuration, baseline provenance, RGB GeoTIFF, confidence GeoTIFF, checkpoint directory and output JSON. It supports CPU and MPS.
- [frame_capacity.py](local-agent/frame_capacity.py) uses pandas and a Parquet reader such as pyarrow to bound available disjoint context windows. Supply coverage Parquet, the review configuration and provenance from the same run.
- Without a report, the previous workflow offers manual review of all cases, optional `candidate-cards.json` and local grouping of completed judgments. [review_agent.py](local-agent/review_agent.py) uses macOS `sandbox-exec`, Apple MLX, `mlx-vlm` with structured generation, the included reviewer prompt and a local Gemma 4 E2B 4-bit MLX directory. Run `python3 local-agent/review_agent.py --model /path/to/local/model` from this folder. The helper listens on loopback port 8681, accepts the specified local Curio origin (default `http://127.0.0.1:8080`) and processes text records. This optional reviewer is separate from the upstream discovery pass.
