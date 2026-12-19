# Sidewalk typology calibration

Check whether a second reviewer can distinguish a driveway crossing from a comparable stretch of sidewalk. This step comes **before revealing mapping outputs**. It evaluates agreement about which pairs qualify. Estimating whether driveways increase Tile2Net errors requires a separate outcome analysis.

## Try the example in Curio

Use a local Curio checkout. From this directory, create an importable ZIP with the four files included by Curio’s exporter.

```sh
(cd example.sidewalk-calibration@1 && zip -q ../sidewalk-calibration.curio.zip \
  manifest.json README.md sources/calibrate.py sources/sidewalk_calibration.py)
```

1. Import the ZIP in the [Node Catalog](../NODE-CATALOG.md) and add the package to your project.
2. Add [demo.json](demo.json) to the local Data Catalog and load it with **Data Loading**.
3. Connect **Data Loading → Typology Studio · Pair calibration → Tables**. Run from left to right.
4. Filter for `check = true`. Example 2 has a disagreement and an unstable decision. Example 3 has unclear evidence and shadow. Example 1 remains available as a comparison. The printed summary should show 12 of 15 answers matching versus 14 for always answering yes.

The node only scores the compact packet. It has no model dependency or external service. The optional steps below prepare private inputs and run inference outside Curio. Keep the local study directory outside the checkout. Use a new destination for each run.

## Prepare the pairs

Select pairs before looking at mapping outputs. For each pair, identify a suspected driveway crossing A and a comparable nearby control B on the same street side. Measure each 10 m segment in a projected coordinate system first. Use one clean, north-up aerial crop containing both. Save each pair as two straight segments in crop pixel coordinates, measured from the top left. Check that the crop, midpoint markers and the two full segments are visible. The script cannot verify scale or remove embedded map overlays.

Save a list like this in the study folder as `pairs.json`. Use opaque IDs and filenames relative to that file.

```json
[
  {"id":"example", "image":"aerial.png", "A":[[150,210],[150,320]], "B":[[150,375],[150,485]]}
]
```

Use Python 3.11 or later with Pillow 11.2 or later. From this directory, set `study` to the absolute private folder.

```sh
python -B calibration.py prepare "$study/pairs.json" "$study/packet" --seed 481702
```

The seed controls order and initial roles. Tokens are fresh on each preparation. Each trial contains the guided view followed by the clean view. The second half shuffles the pairs and swaps X and Y. Store the packet once and reuse it across reviewers. Archive `key.sha256` separately before review.

Give the model only the `packet/blind` folder. Keep the private key, human form, prior reviews, Tile2Net output and original metadata outside the reviewer's environment. The tools separate inputs by design. Use a read-only mount and deny network access at the operating system level for enforced isolation. Plain file checksums detect accidental changes. They cannot authenticate a reviewer or prevent someone replacing a file and its checksum.

## Collect independent judgments

**Human.** Fill out a copy of [examples.csv](examples.csv) from the clean aerial and the original A/B locations. Use Y, N or ? for each question in this order.

1. Is a sidewalk identifiable at both locations?
2. Does vehicle access cross the sidewalk at the marked point A?
3. Does the pedestrian route continue through A?
4. Is B clear of driveway access?
5. Are width, paving and visibility comparable?

Record building shadow at B separately. Blank, `?` or `Not reported` is unknown. Keep a copy of the original human decisions. Do not show the human the model judgments during this pass.

**Local MLX reviewer.** On Apple Silicon, use a separate environment with local Gemma 4 E2B MLX weights and the required tokenizer and configuration. The tested runtime used mlx 0.32.5 and mlx-vlm 0.8.4. The runner sets offline flags, disables remote model code and uses a fresh two-image prompt per trial. Inspect the [questions](questions.txt) before starting.

```sh
python -B local_review.py "$study/packet/blind" "$model_dir" "$study/reviewer" --name "Local Gemma"
```

**Other independent reviewers.** To import already collected assessments, use each entry of `blind/order.json` as the trial record. Attach an `answers` field following `blind/schema.json` and save as `<id>.json` in a separate response directory. Preserve the two image digests and anonymous ID. An invalid model answer or explicit null scores as all unknown. A missing trial blocks comparison. Seal each reviewer separately.

```sh
python -B calibration.py seal "$study/packet/blind" "$study/responses" "Second reviewer" "$study/second.json"
```

## Compare after all reviews are frozen

```sh
python -B calibration.py assemble "$study/packet" "$study/human.csv" "$study/results" \
  "$study/reviewer/frozen.json"
```

Append other frozen files to the same command to compare reviewers against identical cases. Load `results/calibration.json` in place of the demo. It contains IDs, reviewer names, judgments, shadow flags and receipt hashes. Keep this file private too. The node trusts its JSON input. Run the local assembly step against the original frozen files to verify the hashes and repeated views.

- **checks.csv** lists disagreements, changed answers, unresolved evidence and B shadows. Revisit each highlighted pair once across reviewers. Use the shadow flag to check visibility. A flag alone never excludes a pair.
- **summary.json** records counts per reviewer and question. Divide matches by known human answers for overall agreement or by decisive responses to known human answers for conditional agreement. Leave a zero denominator undefined. Compare against always answering yes or always retaining. Report unclear answers and sample size alongside agreement.
- **calibration.json** follows the [example](demo.json). Each five-character string uses the question order above. Either missing sidewalk makes Q1 negative. Q4 reverses the access answer for B. Any N excludes, all Y retain, and the rest defer. The original human result is always kept. The repeat measures consistency only. Repeated uncertainty can be stable.

The queue supports adjudication. This calibration requires human ratings for every calibration pair. It does not establish that unreviewed cases are safe to auto-accept, that two reviewers are independent human raters, or that an urban condition raises mapping risk.

## Verify

From the repository root with Curio development dependencies and Pillow installed, run `python -B -m pytest -q docs/sidewalk-calibration`. After changing the node, run `python scripts/regen_integrity.py docs/sidewalk-calibration/example.sidewalk-calibration@1` before packaging. Tests use synthetic fixtures and do not download models.
