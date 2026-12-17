"""Rebuild the exact, checksum-pinned Tile2Net ONNX model from local upstream files."""

import argparse
from hashlib import file_digest
import os
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory

import numpy as np
import torch

TILE2NET_REVISION = "c737a4e8c8b907ee3c80739673c67140ce95483d"
SOURCE_SHA256 = "b819c51ab9dad23d62a4e70fb99542ac8b2790a430f2e5ed05e7ec0e901c1266"
SATELLITE_SHA256 = "745f8c099e98f112a152aedba493f61fb6d80c1761e5866f936eb5f361c7ab4d"
BACKBONE_SHA256 = "0efec102d97f2ef58f0e258b2c3076b3704b93ffc2b73f64c8da5462c0037ef8"
ONNX_SHA256 = "b7e5763174bc3b96b252d62ec460bae5914d2db23e892dc48e705e294f2c809a"
WINDOW_PIXELS = 1024  # Tile2Net's default four-by-four block of 256-pixel tiles.


class PortableTile2Net(torch.nn.Module):
    def __init__(self, model, mean, std):
        super().__init__()
        self.model = model
        self.register_buffer("mean", torch.tensor(mean).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor(std).view(1, 3, 1, 1))

    def forward(self, rgb):
        return self.model({"images": (rgb - self.mean) / self.std})["pred"]


def verify(path, expected):
    with path.open("rb") as handle:
        actual = file_digest(handle, "sha256").hexdigest()
    if actual != expected:
        raise ValueError(f"{path.name} has SHA-256 {actual}, expected {expected}.")


def export(source, checkpoint_folder, output):
    satellite = checkpoint_folder / "satellite_2021.pth"
    backbone = checkpoint_folder / "hrnetv2_w48_imagenet_pretrained.pth"
    verify(source, SOURCE_SHA256)
    verify(satellite, SATELLITE_SHA256)
    verify(backbone, BACKBONE_SHA256)
    if output.exists():
        raise FileExistsError(f"Choose a new output path. {output.name} already exists.")

    # Keep the upstream source and intermediate ONNX file outside the project.
    with TemporaryDirectory(prefix="tile2net-onnx-", dir=output.parent) as temporary:
        folder = Path(temporary)
        with tarfile.open(source, "r:gz") as archive:
            archive.extractall(folder, filter="data")
        sys.path.insert(0, str(folder / f"tile2net-{TILE2NET_REVISION}" / "src"))

        from tile2net.tileseg.config import assert_and_infer_cfg, cfg
        from tile2net.tileseg.network.ocrnet import HRNet_Mscale

        cfg.MODEL.HRNET_CHECKPOINT = str(backbone.resolve())
        cfg.DATASET.NUM_CLASSES = 4
        cfg.MODEL.MSCALE = True
        assert_and_infer_cfg(None, train_mode=False)
        torch.set_num_threads(2)
        network = HRNet_Mscale(num_classes=4, criterion=None)
        # The training snapshot includes NumPy scalar metrics alongside the tensors.
        with torch.serialization.safe_globals([
            (np._core.multiarray.scalar, "numpy.core.multiarray.scalar"),
            np.dtype, np.dtypes.Float32DType, np.dtypes.Float64DType,
        ]):
            snapshot = torch.load(satellite, map_location="cpu", weights_only=True)
        state = {name.removeprefix("module."): value for name, value in snapshot["state_dict"].items()}
        network.load_state_dict(state, strict=True)
        del snapshot, state
        model = PortableTile2Net(network, cfg.DATASET.MEAN, cfg.DATASET.STD).eval()

        exported = folder / "tile2net.onnx"
        with torch.no_grad():
            torch.onnx.export(
                model, (torch.zeros((1, 3, WINDOW_PIXELS, WINDOW_PIXELS)),), str(exported),
                input_names=["rgb"], output_names=["logits"], opset_version=17,
                dynamo=False, external_data=False,
            )
        verify(exported, ONNX_SHA256)
        os.link(exported, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_archive", type=Path, help="Pinned Tile2Net source tar.gz")
    parser.add_argument("checkpoint_folder", type=Path, help="Directory containing both upstream checkpoints")
    parser.add_argument("output", type=Path, help="New ONNX file path")
    args = parser.parse_args()
    try:
        export(args.source_archive, args.checkpoint_folder, args.output)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Verified Tile2Net ONNX written to {args.output}")
