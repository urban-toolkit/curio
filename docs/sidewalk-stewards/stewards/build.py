"""Build a personal Curio package from authorized local Stewards files."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ONNX_HASH = "bf5461c308a01c8382c1bdc76566ae0309f8b95b2ec0ab2675705f8c88626b47"


def write_verified(archive, source, entry, expected):
    digest = hashlib.sha256()
    with source.open("rb") as stream, archive.open(entry, "w") as target:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            target.write(chunk)
    if digest.hexdigest() != expected:
        raise ValueError(
            f"Unexpected digest for {entry}. Use the original local export."
        )


def build(onnx, output, checkpoint=None):
    """Bundle approved bytes only. Never follow unrelated files from the model folder."""
    metadata = json.loads((HERE / "checkpoint.json").read_text())
    manifest = json.loads((HERE / "manifest.json").read_text())
    if not checkpoint:
        manifest["description"] = (
            "Five-channel local Sidewalk Stewards repair inference."
        )
    with TemporaryDirectory(dir=output.parent) as work:
        archive = Path(work) / "model.zip"
        with ZipFile(archive, "x") as package:
            package.writestr("manifest.json", json.dumps(manifest, indent=2))
            for name in (
                "LICENSE",
                "sources/predict.py",
                "sources/dorchester_sidewalk_repair.py",
            ):
                package.write(HERE / name, name)
            write_verified(package, onnx, "models/repair.onnx", ONNX_HASH)
            contract = {
                **metadata,
                "inference": {
                    "runtime": "onnx",
                    "entry": "models/repair.onnx",
                    "sha256": ONNX_HASH,
                    "input": "NCHW float32, 5 channels: RGB/255, binary Tile2Net mask, confidence in [0,1]",
                    "shape": "minimum 64, multiples of 32, no resizing",
                },
            }
            package.writestr("sources/learning.json", json.dumps(contract, indent=2))
            if checkpoint:
                write_verified(
                    package, checkpoint, "models/weights.pt", metadata["weightsSha256"]
                )
                package.write(HERE / "checkpoint.json", "models/model.json")
        os.link(archive, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("onnx", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--checkpoint", type=Path, help="Optional local training checkpoint"
    )
    args = parser.parse_args()
    build(args.onnx, args.output, args.checkpoint)
