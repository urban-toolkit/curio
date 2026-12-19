# Typology Studio · Pair calibration

Connect **Data Loading** with a local `sidewalk-pairs-v1` JSON packet. Connect **Tables** to the output. Run both nodes and filter the table for `check = true`. Each row identifies one pair and reviewer. The reason names the questions or visibility concerns to inspect.

Read the five letters in order. They describe sidewalk presence at both sites, a driveway crossing at A, a continuous walking route at A, absence of driveway access at B, and comparable stretches. Y means yes, N means no and ? means unclear. The repeat uses the same two sites with swapped labels. Human decisions stay intact.

The package scores prepared records without model weights or network access. See `docs/sidewalk-calibration` in the checkout for the local review runner, example and input format.
