"""Record what Train View Field learned from a table of views, for the tests that run it in the place of the training.

From the repository's root, with the package's libraries:

    python -m utk_curio.backend.tests._support.view_field_training.record <views.parquet> [passes] [seed]

It trains for real, on a graphics card where there is one, and writes ``training.npz`` beside this file: the numbers of
each layer in 16 bits, the error after each pass, and what the training was asked for, by which the tests know it again.
Record it again when the views of example 43, the split into views learned and held out, or the network change.
"""

from __future__ import annotations

import json
import sys

import numpy as np

from utk_curio.backend.tests._support.view_field_training import PACKAGE, TRAINING, asked_for


def main(path: str, passes: int = 20, seed: int = 0) -> None:
    import geopandas as gpd

    sys.path.insert(0, str(PACKAGE / "sources"))
    from view_field import training

    held = {}

    def learn(*asked):
        net, loss, device = learned(*asked)
        held.update({name: part.numpy().astype(np.float16) for name, part in net.state_dict().items()})
        held.update({"asked for": np.array(asked_for(*asked)), "loss": np.array(json.dumps(loss)), "learned on": np.array(device)})
        return net, loss, device

    learned, training.learn = training.learn, learn
    errors = training.train_view_field(gpd.read_parquet(path), passes=passes, seed=seed)["errors"]
    np.savez_compressed(TRAINING, **held)
    print(errors.round(4).to_string(index=False), f"\n{TRAINING.stat().st_size:,} bytes")


if __name__ == "__main__":
    main(sys.argv[1], *map(int, sys.argv[2:4]))
