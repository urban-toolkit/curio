"""Record what the original of the neural view field answers, for the package's tests.

The original is urban-toolkit/neural-3d at 612b27bf0bb: the network that its
server loads, ``encoder_100.pt``, run by its own ``nerf.py`` and
``positional_encoder.py``, and the search of ``gradient_walk_utils.py``. This
writes beside itself:

- ``encoder_100.npz``: the numbers of each layer of that network, in 32 bits;
- ``original.json``: how it scales a view; 200 views of its ``test.csv``, places
  its training never saw, with what it answers for each class, from -1 to 1;
  and 20 searches from places of that table, each with where it stands after
  some of its steps.

Needs the network and torch, and takes about ten seconds. Recorded on
2026-12-30 with torch 2.16.0, on macOS::

    python record_original.py <an empty folder>
"""
from __future__ import annotations

import csv
import json
import pickle
import re
import sys
import types
import urllib.request
import zipfile
from collections import OrderedDict
from pathlib import Path

import numpy as np
import torch

HERE = Path(__file__).resolve().parent
ORIGINAL = "https://raw.githubusercontent.com/urban-toolkit/neural-3d/612b27bf0bb"
SCENE, CODE = "utils/assets/data/semantics", "utils/scripts/architectures/torch_nerf_src"
CLASSES = ["building", "water", "road", "sidewalk", "surface", "tree", "sky", "miscellaneous"]
#: What the searches look for: 40% of river and 40% of sky, and nothing else, each within 5 points.
WANTED = dict.fromkeys(CLASSES, 0.0) | {"water": 0.4, "sky": 0.4}
STEPS, INTERVAL, ENOUGH = 75, 0.05, 0.01
KEPT_STEPS = (1, 2, 3, 5, 10, 15, 20, 30, 40)


def fetched(folder: Path, name: str) -> Path:
    path = folder / Path(name).name
    if not path.exists():
        with urllib.request.urlopen(f"{ORIGINAL}/{name}", timeout=60) as answer:
            path.write_bytes(answer.read())
    return path


def numbers_of(path: Path) -> dict[str, np.ndarray]:
    """Each layer's numbers in the checkpoint at *path*, a zip, read without running anything it holds."""
    archive = zipfile.ZipFile(path)
    root = archive.namelist()[0].split("/")[0]

    class Plain(pickle.Unpickler):
        def persistent_load(self, pid):
            return np.frombuffer(archive.read(f"{root}/data/{pid[2]}"), np.float32)

        def find_class(self, module, name):
            if name == "_rebuild_tensor_v2":
                return lambda storage, offset, size, stride, *_: np.lib.stride_tricks.as_strided(storage[offset:], size, [4 * step for step in stride]).copy()
            if name in ("OrderedDict", "FloatStorage"):
                return {"OrderedDict": OrderedDict, "FloatStorage": "FloatStorage"}[name]
            return type(name, (dict,), {"__setstate__": lambda self, held: self.update(held if isinstance(held, dict) else {}), "__init__": lambda self, *_, **__: None})

    def arrays(held, name=""):
        if isinstance(held, np.ndarray):
            yield name, held
        elif isinstance(held, dict):
            for key, value in held.items():
                yield from arrays(value, f"{name}.{key}")

    found = {}
    for name, value in arrays(Plain(archive.open(f"{root}/data.pkl")).load()):
        layer = re.search(r"(fc_\w+)\.(weight|bias)$", name) or re.search(r"(fc_\w+).*\.(weight|bias)$", name)
        if layer:
            found[f"{layer[1]}.{layer[2]}"] = value
    return found


def their_modules(folder: Path) -> tuple[types.ModuleType, types.ModuleType]:
    """Their encoder and their network, each its own file but for the imports of what neither runs."""
    encoder = types.ModuleType("signal_encoder")
    text = fetched(folder, f"{CODE}/signal_encoder/positional_encoder.py").read_text()
    exec(re.sub(r"^from .*signal_encoder_base.*$", "SignalEncoderBase = object", text, flags=re.M), encoder.__dict__)
    encoder.positional_encoder = types.SimpleNamespace(PositionalEncoder=encoder.PositionalEncoder)
    network = types.ModuleType("nerf")
    network.signal_encoder = encoder
    text = fetched(folder, f"{CODE}/network/nerf.py").read_text()
    exec(re.sub(r"^from (tkinter|sklearn|utils\.scripts).*$", "", text, flags=re.M), network.__dict__)
    return encoder, network


def their_search(folder: Path, net, norm: dict):
    """``gradient_walk`` with ``interval_desired_target_loss``. What stands in for the readers of its files hands them the same numbers."""
    def as_tensor(start, target, info):
        start = np.asarray(start, float)
        return {"input_pos_raw": torch.tensor(((start[:3] - info["xyz_centroid"]) / info["xyz_max-min"]).astype(np.float32))[None],
                "input_dir_raw": torch.tensor(((start[3:] - info["xyzh_centroid"]) / info["xyzh_max-min"]).astype(np.float32))[None].requires_grad_(),
                "output": torch.tensor(np.asarray(target, np.float32))[None]}

    walks = types.ModuleType("walks")
    info = {"xyz_centroid": norm["center"], "xyz_max-min": norm["size"], "xyzh_centroid": norm["angle"], "xyzh_max-min": norm["turn"]}
    walks.__dict__.update(np=np, torch=torch, tqdm=lambda steps: steps, initialize_trained_encoder=lambda: (net, info), initialize_input_as_tensor=as_tensor,
                          rescale_from_norm_params=lambda values, center, size: values * size + center)
    text = fetched(folder, "utils/gradient_walk_utils.py").read_text()
    for name, after in (("gradient_walk", "prediction_is_close_enough"), ("interval_desired_target_loss", "get_gradient_from_location_and_output")):
        exec(re.search(rf"^def {name}\(.*?(?=^def {after}\()", text, re.S | re.M)[0], walks.__dict__)
    return walks.gradient_walk


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    encoder, network = their_modules(folder)
    layers = numbers_of(fetched(folder, f"{SCENE}/models/encoder_100.pt"))
    net = network.NeRF(60, 8, 60, 256)
    net.load_state_dict({name: torch.from_numpy(value) for name, value in layers.items()})
    info = json.loads(fetched(folder, f"{SCENE}/models/training_info_100.json").read_text())["0"]
    norm = {"center": np.array(info["xyz_centroid"], float), "size": float(np.ravel(info["xyz_max-min"])[0]),
            "angle": np.array(info["xyzh_centroid"], float), "turn": float(np.ravel(info["xyzh_max-min"])[0])}
    with open(fetched(folder, f"{SCENE}/test.csv"), newline="") as file:
        header, *rows = csv.reader(file)
    # Each row starts with its number, which the header has no name for: then x, y, z and the three angles.
    assert header[:6] == ["x", "y", "z", "xh", "yh", "zh"] and len(rows[0]) == len(header) + 1
    views = np.array([[float(value) for value in row[1:7]] for row in rows])

    asked = views[np.sort(np.random.default_rng(200).choice(len(views), 200, replace=False))]
    scaled = np.concatenate([(asked[:, :3] - norm["center"]) / norm["size"], (asked[:, 3:] - norm["angle"]) / norm["turn"]], axis=1)
    waves = encoder.PositionalEncoder(6, 10, False).encode(torch.tensor(scaled.astype(np.float32)))
    with torch.no_grad():
        answers = net(waves[:, :60], waves[:, 60:])
    answers = (answers[0] if isinstance(answers, tuple) else answers).numpy().astype(float)

    walk, walks = their_search(folder, net, norm), []
    for start in views[np.sort(np.random.default_rng(20).choice(len(views), 20, replace=False))].tolist():
        path = walk(start, [2 * WANTED[name] - 1 for name in CLASSES], np.full(8, INTERVAL), STEPS, ENOUGH, True)[2]
        walks.append({"start": start, "after": {str(step): [round(float(v), 4) for v in path[step][:3]] for step in KEPT_STEPS if step < len(path)}})

    np.savez_compressed(HERE / "encoder_100.npz", **layers)
    (HERE / "original.json").write_text(json.dumps({
        "from": "urban-toolkit/neural-3d at 612b27bf0bb, with models/encoder_100.pt", "classes": CLASSES,
        "center": norm["center"].tolist(), "size": norm["size"], "angle": norm["angle"].tolist(), "turn": norm["turn"],
        "views": asked.tolist(), "answers": answers.round(6).tolist(),
        "wanted": WANTED, "interval": INTERVAL, "steps": STEPS, "rate": 0.01, "walks": walks,
    }) + "\n", encoding="utf-8")
    print(*(f"{(HERE / name).stat().st_size:,} bytes of {name}" for name in ("encoder_100.npz", "original.json")), sep="\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
