# From local observations to candidate patterns

The research question is whether a particular urban configuration increases the chance of a specific mapping failure. Counting errors alone cannot answer it. The workflow distinguishes a detector flag, a reviewer’s judgment and a confirmed association.

## 1. Lock the frame

Identify eligible walking opportunities, confidence bands, independent blocks, sectors and quality strata before examining outcomes. Choose the focal opportunity by a reproducible rule, such as the nearest visible feature to a seeded point. Collapse overlapping windows from the same corridor into one sampling unit. Keep previously reviewed windows, formal audit blocks and confirmation blocks out of discovery. Use the [formal protocol](protocol/README.md) for capacity checks, spatial separation and the sequential design.

The quick screen expects one anchor per tile. Put the plan in a private JSON file. These coordinates illustrate the format only.

```json
{
  "packet": "city-run-01",
  "cases": [
    {"id":"C01","tileId":"262145_262143","anchorPixel":[241,268]}
  ]
}
```

Coordinates start at the upper left of the 512 × 512 context. Each anchor coordinate must be between 128 and 383. Provide full surrounding imagery. The screen needs enough independent blocks for both the check sample and matched discovery. One row only demonstrates the file shape.

## 2. Prepare local evidence

From the checkout root, set `aerial`, `tile2net` and `plan` to local files. Use a fresh, private destination.

```sh
ss=docs/sidewalk-stewards
work=$(mktemp -d)
packet="$work/packet"
python "$ss/prepare_packet.py" "$aerial" "$tile2net" "$plan" "$packet"
```

The command runs reference Tile2Net locally and writes 512-pixel views of the aerial image, raw sidewalk mask, saved pedestrian network and combined evidence. It retains the original confidence and class rasters, recipe, run identity and crop digests. The default graph reports sidewalk pixels and the count of valid z19 pixels with maximum class confidence below 200/255.

Optionally use [measure_morphology.py](../typology-review/local-agent/measure_morphology.py) with an already installed SAM 3 checkpoint. It measures overlapping prompt coverage on each z18 parent. The script verifies the source and confidence grid against the recipe. Finish all measurements before building the Studio package.

```sh
python "$ss/typology-review/local-agent/measure_morphology.py" \
  "$packet/review-config.json" "$packet/baseline.json" "$aerial" \
  "$packet/tile2net-confidence.tif" "$checkpoint" "$packet/morphology-metrics.json"
```

The seven morphology axes are contextual descriptors. They cannot establish where an error lies or define all possible types. Use relations measured at the same focal feature as the detector signal. Do not pass Dorchester categories as the discovery vocabulary.

## 3. Screen observable configurations

[screen.py](screen.py) accepts a local detector or an independent assessment pipeline’s **pre-review** observations. The signal producer is an explicit dependency. This adapter does not infer ground truth from a Tile2Net mask or derive spatial relations from scalar SAM coverage. Use the baseline run ID and one row per measured tile. Set `signals` to an empty list for an assessable observation with no flag, or JSON null when unresolved.

```json
{
  "runId": "replace-with-the-baseline-run-id",
  "detector": "local-detector-version-and-settings-digest",
  "bandCuts": [1200, 5300],
  "observations": [
    {"id":"C01","tileId":"262145_262143","block":"B12","sector":"S04",
     "quality":"clear","relations":["side access crosses walking strip","setback changes"],
     "signals":["gap"]}
  ]
}
```

The cuts and budgets below illustrate command syntax. Set them before looking at results. Count valid pixels below the fixed threshold on all eligible tiles to choose local band cutoffs. Equal counts stay in the same band. The quick screen alternates occupied sector and band cells. It reserves one random representative per supplied block and sets aside a small check sample before mining. It cannot verify that a block ID actually implies independence.

```sh
python "$ss/discovery/screen.py" "$packet" "$observations" \
  --seed 709 --explore 108 --audit 6 --min-blocks 3
```

The screen enumerates individual relations and two-relation intersections. It pairs exposed and unexposed observations within sector, band and imagery quality without using signals to choose partners. Each comparison uses distinct blocks. A candidate must recur in the minimum number of flagged exposed blocks and have more flags among exposed cases than among their controls. Equal-support definitions collapse to a single representative. Multiple conditions may apply to one tile. Unresolved observations cannot act as negative controls.

The screen freezes the discovery rows, matched pairs and definitions in `screen-snapshot.json`. It then projects each condition onto the entire supplied packet, including unflagged cases, and writes `agent-report.json`. Unmeasured city tiles remain unknown. Registry comparison can begin after freezing. The screen takes no registry input. A strict field list blocks extra answer fields, but the producer must also keep prior labels out of the relation text.

## 4. Check a small sample in Studio

Build the [workflow](../README.md#work-with-a-real-area) from that packet. With a report, **Candidate types** opens first. The chart has a separate membership column per candidate. Candidate cards show the matched detector counts with denominators. The small sample lets the user inspect the saved Tile2Net output with one judgment per feature. The original proposal list and chart are hidden during the check. This is a usability and calibration sample. Prior exposure to candidate cards can influence a reviewer. A separate reviewer and independently sealed records are required for a blind claim.

The synthetic walkthrough uses fixed, clearly labeled display data. The [screen tests](../tests/test_workflow.py) separately demonstrate discovery from unnamed observations, withholding audit signals, correctly mapped controls, no findings and loss of independence.

## 5. Decide whether the evidence supports a claim

Use the [sequential protocol](protocol/README.md) separately for a formal study. It controls exposure to new blocks, locks definitions within attempts, records verification of novelty, accounts for unresolved evidence, and preserves *saturation unestablished* when capacity runs out. At a 5% novelty tolerance with 2.5% allocated across attempts, the first two boundaries are 86 and 107 fresh assessable windows. The independent fixed audit has its own 2.5% allocation and needs 72 assessable windows with no verified novelty for that specific bound. A six-case spot check cannot make that claim.

Freeze the condition and endpoint before confirmation. Use fresh matched opportunities in separate blocks, retain correct mappings in denominators and estimate the difference in error rates with block-aware uncertainty. Correct for testing multiple conditions. Keep unclear outcomes separate and double-code a random subset. No screen result automatically becomes a registry entry. Neither the demonstration nor the package tests establish that any real urban condition raises error risk.

## Screening an entire local area

The [two city workflows](../examples/CITIES.md) use a different entry point. After preparing the local extraction and its receipt, run the command below in a fresh private work directory containing that extraction. The optional exclusion file is a JSON array of z19 `x_y` IDs covering previously examined locations and reserved study areas. Include adjoining tiles that have already been viewed. Keep the file free of labels and answers.

```sh
python docs/sidewalk-stewards/prepare_city.py "$city" "$work" review "$aerial" \
  --exclude "$work/avoid.json"
```

[city_discovery.py](city_discovery.py) and [city_signals.py](city_signals.py) implement an exploratory check for **local disagreement between a sidewalk mask and the line derived from it**. These examples run offline without SAM 3, a language model, human judgments or registry categories.

1. **Choose the sample before scoring.** The seed defaults to 709. Each focal point is the nearest mapped sidewalk pixel to a uniformly drawn tile pixel, restricted to the interior 8 m from the edges. Only complete, vectorized tiles with an eligible point and full 3 × 3 context can enter the draw. Drop the entire context when any of its tiles was excluded. Count eligible centers on all nine possible disjoint 3 × 3 lattices. Use the largest count, breaking ties by the lowest column offset then row offset. The snapshot records all nine counts. These grid cells can share streets, so their independence remains unverified.
2. **Balance the first wave.** Divide eligible centers into thirds by the number of pixels below 200/255 confidence, keeping ties together. Alternate easy, medium and hard bands and shuffle within a 4 × 3 sector grid. Hold out six spot checks first. A frame with at least 534 eligible centers also reserves 36 development, 96 audit and 36 confirmation blocks. Explore up to 108 blocks, ideally 36 per band. The subsequent stream is a seeded random permutation without replacement. The command refuses fewer than seven eligible centers.
3. **Measure the focal feature.** Use the connected sidewalk mask within a 5 m radius of the point. Flag it when over 20% of its pixels lie more than 2 m from the nearest saved sidewalk or sidewalk-connection line. Ground distances use a local Web Mercator scale correction. This area-based flag differs from a distance check along a human-marked stretch. Wide paths can trigger it even with a correct centerline. Completely missed sidewalks cannot be detected this way.
4. **Find recurring conditions.** Test individual descriptors and two-way intersections. Descriptors include RGB colors on and beside the strip, proximity to mapped roads or crosswalks, and bends or branches inferred from mask arms crossing the outer metre of the disk. Match exposed and unexposed blocks within sector, band and image contrast class. Require flags in at least three exposed blocks and more flags among exposures than controls in both forward and reversed pairing order. Prefer a passing single descriptor over a conjunction containing it. Reversed pairing checks sensitivity to ordering and uses the same observations.
5. **Track novelty.** After 108 exploration draws, evaluate each fresh draw against the cumulative matched screen. A previously unseen qualifying definition starts a new attempt. Existing definitions remain locked. Unresolved draws consume budget without advancing the counter. Stop at the protocol boundary (86, 107, 121, …), exhaustion of the frame, or 360 draws including exploration. Preserve all nominations and display those still supported by both pairing orders at close. The procedure lacks independent novelty verification, corridor validation and calibrated unresolved limits. **Saturation remains unestablished**, even if the automated counter reaches a boundary.
6. **Project frozen conditions.** Only after recording the snapshot hash, apply the definitions to every covered tile, including previously excluded locations. The chart records condition presence (1), absence (0) or unresolved (−1). Partial coverage, skipped vectorization, no interior mask or a focal mask below 4 m² all give unresolved results. The full-area flag count is separate from condition membership. Each tile represents one focal opportunity. Absence at that point cannot rule out a match elsewhere in the tile.

Keep `screen-snapshot.json`, `tile-classification.json`, `agent-report.json`, `plan.json` and the local evidence private. The six checks assess the workflow. They cannot establish a citywide error rate or substitute for the independent audit. Because projection includes the reserves, restrict access to the full chart and table until a separate blind study is complete.
