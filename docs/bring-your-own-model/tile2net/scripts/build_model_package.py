#!/usr/bin/env python3
"""Make a Curio Model Catalog archive from the validated local Tile2Net ONNX."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import zipfile

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
MODEL_ID = "model.vida.tile2net-reference"
MODEL_ENTRY = "models/tile2net.onnx"
ONNX_SHA256 = "b7e5763174bc3b96b252d62ec460bae5914d2db23e892dc48e705e294f2c809a"
ONNX_BYTES = 289081352


def _write_model(archive, path):
    digest = hashlib.sha256()
    with path.open("rb") as source, archive.open(MODEL_ENTRY, "w") as destination:
        while block := source.read(1024 * 1024):
            digest.update(block)
            destination.write(block)
    if digest.hexdigest() != ONNX_SHA256:
        raise ValueError(f"The ONNX file does not match the validated SHA-256 ({ONNX_SHA256}).")


def _write_prepared(archive, directories):
    """Include only verified outputs in a private, machine-local archive."""
    sys.path.insert(0, str(PACKAGE_ROOT / "sources"))
    from curio_tile2net_reference.city_cache import OUTPUTS, verify

    seen = set()
    for directory in directories:
        identifier = verify(directory)["recipe"]["imagery"]["sha256"]
        if (len(identifier) != 64 or any(c not in "0123456789abcdef" for c in identifier)
                or identifier in seen):
            raise ValueError("Provide distinct prepared imagery digests.")
        seen.add(identifier)
        for name in ("baseline.json", "receipt.json", *OUTPUTS):
            archive.write(directory / name, f"models/prepared/{identifier}/{name}")


def _manifest(weights_terms):
    return {
        "$schema": "https://raw.githubusercontent.com/urban-toolkit/curio/main/docs/schemas/node-package.v4.json",
        "compatibility": {"curioRuntime": ">=0.17.554", "major": 1},
        "createdAt": "2026-12-14T00:00:00Z",
        "description": "Tile2Net sidewalk extraction with the upstream 1,024-pixel inference windows and network recipe.",
        "id": MODEL_ID,
        "kind": "model",
        "license": "MIT",
        "model": {
            "entry": MODEL_ENTRY,
            "homepage": "https://github.com/VIDA-NYU/tile2net",
            "input": {
                "dtype": "float32", "height": 1024, "width": 1024, "layout": "NCHW",
                "scale": 1 / 255,
            },
            "labels": ["sidewalk", "road", "crosswalk", "background"],
            "license": weights_terms,
            "publisher": "VIDA-NYU (Tile2Net)",
            "runtime": "onnx",
            "sizeBytes": ONNX_BYTES,
            "type": "tile2net-sidewalk-baseline",
        },
        "name": "Tile2Net (reference recipe)",
        "permissions": [],
        "publisher": "Local installation",
        "dependencies": {
            "packages": {},
            "js": {},
            "python": {
                "centerline": ">=1.1",
                "geopandas": ">=1.1.3",
                "numpy": "",
                "onnxruntime": ">=1.17",
                "pandas": ">=3.0.2",
                "pyproj": ">=3.7.2",
                "rasterio": ">=1.4",
                "scipy": ">=1.13",
                "shapely": ">=2.0",
                "tqdm": ">=4.67.3",
            },
        },
        "templates": [{
            "behavior": "code",
            "category": "computation",
            "dataflowCategories": {"tags": ["Sidewalks"], "dataTypes": ["Imagery", "Geometries", "Rasters"]},
            "description": "Generate sidewalk polygons and a pedestrian network from an aerial RGB GeoTIFF. Connect native Data Loading, run the node, and send its layers to Autark or Data Export.",
            "editor": "code",
            "engine": "python",
            "hasCode": True,
            "hasGrammar": False,
            "hasWidgets": False,
            "iconRef": "fa-solid:person-walking",
            "id": "extract-sidewalks",
            "inputPorts": [{"cardinality": "1", "types": ["RASTER"]}],
            "label": "Tile2Net",
            "outputPorts": [{"cardinality": "1", "types": ["RASTER", "GEODATAFRAME", "DATAFRAME"]}],
            "source": "sources/extract-sidewalks.py",
        }],
        "version": "1.0.0",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("onnx", type=Path, help="Path to the validated Tile2Net ONNX file")
    parser.add_argument("archive", type=Path, help="Destination .curio.zip")
    parser.add_argument("--weights-terms", required=True, help="License or usage terms supplied with the weights")
    parser.add_argument("--private-baseline", action="append", type=Path,
                        help="Include this local extraction for offline reuse. Never share the resulting package.")
    args = parser.parse_args()
    if not args.archive.name.endswith(".curio.zip"):
        parser.error("the destination must end in .curio.zip")
    if not args.weights_terms.strip():
        parser.error("supply the terms that apply to your copy of the weights")
    if args.archive.exists():
        parser.error("choose a new archive destination")
    if args.private_baseline and args.archive.resolve().is_relative_to(PACKAGE_ROOT.parents[2]):
        parser.error("Keep the model and its private baselines outside this checkout.")

    try:
        if args.onnx.stat().st_size != ONNX_BYTES:
            raise ValueError(f"The validated Tile2Net ONNX must be {ONNX_BYTES} bytes.")
        # Publish only the finished ZIP, without replacing an existing archive.
        # Curio calculates integrity when the completed archive is imported.
        with TemporaryDirectory(prefix="tile2net-package-", dir=args.archive.parent) as directory:
            staged = Path(directory) / "tile2net.curio.zip"
            with zipfile.ZipFile(staged, mode="x") as archive:
                archive.writestr("manifest.json", json.dumps(_manifest(args.weights_terms), indent=2) + "\n")
                archive.write(PACKAGE_ROOT / "starters/extract-sidewalks.py", "sources/extract-sidewalks.py")
                for path in sorted((PACKAGE_ROOT / "sources").rglob("*")):
                    if path.is_file() and "__pycache__" not in path.parts:
                        archive.write(path, path.relative_to(PACKAGE_ROOT).as_posix())
                _write_model(archive, args.onnx)
                if args.private_baseline:
                    _write_prepared(archive, args.private_baseline)
            os.link(staged, args.archive)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(args.archive)


if __name__ == "__main__":
    main()
