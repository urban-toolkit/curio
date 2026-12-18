"""Build Model Studio for the Node Catalog and optional GeoAI for the Model Catalog."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
GEOAI_ROOT = ROOT / "geoai"
MODULE = Path("sources/chicago_model_studio")
GEOAI_HASH = "f2d8e2234f16b800274322405b528391378d9e08bf4a07b852c6a2ee2a3cf6f6"


def valid_tile(value):
    return (
        isinstance(value, str)
        and bool(re.fullmatch(r"[0-9]{1,6}_[0-9]{1,6}", value))
        and all(int(c) < 2**19 for c in value.split("_"))
    )


def binding_for(path):
    binding = json.loads(path.read_text())
    fields = {
        "flowId",
        "workspace",
        "datasetVersion",
        "sourceId",
        "imageryPath",
        "tiles",
        "coveredTiles",
        "trainingTiles",
    }
    if set(binding) != fields:
        raise ValueError("Use only the fields in binding.example.json.")
    for key in ("flowId", "workspace", "datasetVersion", "sourceId"):
        if not isinstance(binding[key], str) or not re.fullmatch(
            r"[A-Za-z0-9_.:@-]{1,250}", binding[key]
        ):
            raise ValueError(f"Invalid {key}")
    if not all(
        re.fullmatch(r"[a-zA-Z0-9_-]+", x) for x in binding["imageryPath"].split("/")
    ):
        raise ValueError(
            "Use a relative local imagery folder under the Curio file endpoint."
        )
    if not all(
        isinstance(binding[k], list) and all(map(valid_tile, binding[k]))
        for k in ("coveredTiles", "trainingTiles")
    ):
        raise ValueError("Supply lists of valid z19 tiles.")
    covered = set(binding["coveredTiles"])
    if not covered or not covered.issuperset(binding["trainingTiles"]):
        raise ValueError("Training tiles must have imagery.")
    if not all(
        re.fullmatch(r"W\d{2}", k) and v in covered for k, v in binding["tiles"].items()
    ):
        raise ValueError("Use Wnn aliases for covered tiles.")
    return binding


def write_geoai(archive, weights):
    """Build a self-contained model without any client code or workspace bindings."""
    manifest = json.loads((GEOAI_ROOT / "manifest.json").read_text())
    model = manifest["model"]
    if weights.stat().st_size != model["sizeBytes"]:
        raise ValueError("Wrong GeoAI export size.")
    with ZipFile(archive, "x") as bundle:
        bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
        source = manifest["templates"][0]["source"]
        bundle.write(GEOAI_ROOT / source, source)
        bundle.write(ROOT / MODULE / "geoai.py", "sources/geoai_buildings.py")
        bundle.write(ROOT / model["licenseFile"], model["licenseFile"])
        # Verify exactly the bytes being written to the model archive.
        digest = sha256()
        with weights.open("rb") as src, bundle.open(model["entry"], "w") as dst:
            while chunk := src.read(1024 * 1024):
                digest.update(chunk)
                dst.write(chunk)
        if digest.hexdigest() != GEOAI_HASH:
            raise ValueError("Wrong GeoAI export digest.")


def interactive(stage, manifest, options, module):
    binding = binding_for(options.binding)
    extra = json.loads((ROOT / "interactive.json").read_text())
    city = getattr(options, "city", None)
    if city:
        if options.tile not in binding["coveredTiles"]:
            raise ValueError("The initial city tile must be covered by this binding.")
        manifest["id"] += "." + city
        manifest["name"] += " · " + city
        extra["template"]["behavior"] = manifest["id"] + "/recife-studio"
    # Live previews use the built-in computation and Simple View. The stock
    # two-input rows template would add an unrelated item to this palette.
    manifest["templates"] = [
        t for t in manifest["templates"] if t["id"] == "model-studio"
    ]
    manifest["templates"][0].update(extra.pop("template"))
    manifest.update(extra)
    studio = stage / "sources/studio"
    for file in (ROOT / "sources/studio").rglob("*.ts*"):
        if file.suffix not in {".ts", ".tsx"}:
            continue
        dst = stage / file.relative_to(ROOT)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, dst)
    (studio / "binding.json").write_text(
        json.dumps(dict(binding, moduleName=module.name), indent=2)
    )
    (stage / "manifest.json").write_text(json.dumps(manifest, indent=2))
    subprocess.run(
        [
            "node",
            str(ROOT / "build_studio.cjs"),
            str(stage),
            str(options.curio.resolve()),
        ],
        check=True,
    )
    return {k: tuple(map(int, v.split("_"))) for k, v in binding["tiles"].items()}


def build(options):
    output = options.output
    geoai_output = getattr(options, "geoai_output", None)
    if geoai_output and not options.geoai:
        raise ValueError("--geoai-output requires --geoai.")
    if options.geoai:
        geoai_output = geoai_output or output.with_name("geoai.curio.zip")
        if output.resolve() == geoai_output.resolve():
            raise ValueError(
                "Choose different output paths for Model Studio and GeoAI."
            )
    for path in (output, geoai_output):
        if path and (not path.name.endswith(".curio.zip") or path.exists()):
            raise ValueError(f"Choose a new .curio.zip path for {path}.")
    if options.geoai and options.stewards:
        raise ValueError("Choose --stewards or the optional interactive build.")
    city = getattr(options, "city", None)
    module = MODULE
    if city:
        if not options.geoai or not re.fullmatch(r"[a-z][a-z0-9-]{0,61}[a-z0-9]", city):
            raise ValueError("Use a valid city ID with the interactive Studio build.")
        # Curio checks for duplicate Python module names across the whole catalog.
        module = MODULE.with_name("sidewalk_studio_" + city.replace("-", "_"))
    if not bool(options.geoai) == bool(options.binding) == bool(options.curio):
        raise ValueError(
            "The interactive build needs --geoai, --binding and --curio together."
        )
    if not valid_tile(options.tile):
        raise ValueError("Invalid z19 tile. Use x_y.")
    with TemporaryDirectory(prefix="studio-", dir=output.parent) as temp:
        stage = Path(temp) / "package"
        (stage / module).mkdir(parents=True)
        manifest = json.loads((ROOT / "manifest.json").read_text())
        aliases = interactive(stage, manifest, options, module) if options.geoai else {}
        if options.stewards or options.geoai:
            manifest["dependencies"]["python"]["onnxruntime"] = ">=1.17"
        suffix = (
            "-combined" if options.geoai else "-stewards" if options.stewards else ""
        )
        source = (ROOT / f"sources/model-studio{suffix}.py").read_text()
        (stage / "sources/model-studio.py").write_text(
            source.replace('"262144_262143"', json.dumps(options.tile)).replace(
                MODULE.name, module.name
            )
        )
        shutil.copyfile(ROOT / MODULE / "__init__.py", stage / module / "__init__.py")
        (stage / module / "geoai.py").write_text(
            (ROOT / MODULE / "geoai.py")
            .read_text()
            .replace("PILOT_TILES = {}", f"PILOT_TILES = {aliases!r}")
        )
        if not options.geoai:
            shutil.copyfile(
                ROOT / "sources/prediction-rows.py",
                stage / "sources/prediction-rows.py",
            )
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2))
        archive = Path(temp) / "studio.zip"
        with ZipFile(archive, "x", ZIP_DEFLATED) as bundle:
            for f in sorted(stage.rglob("*")):
                if f.is_file():
                    bundle.write(f, f.relative_to(stage))
        if not geoai_output:
            os.link(archive, output)
            return
        with TemporaryDirectory(prefix="geoai-", dir=geoai_output.parent) as work:
            model_archive = Path(work) / "geoai.zip"
            write_geoai(model_archive, options.geoai)
            os.link(archive, output)
            try:
                os.link(model_archive, geoai_output)
            except OSError:
                output.unlink()
                raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--stewards", action="store_true")
    parser.add_argument("--city", help="Scope this private Studio to a city example.")
    parser.add_argument("--tile", default="262144_262143")
    parser.add_argument(
        "--geoai-output",
        type=Path,
        help="New GeoAI model archive (default: geoai.curio.zip beside Model Studio).",
    )
    for key in ("geoai", "curio", "binding"):
        parser.add_argument("--" + key, type=Path)
    build(parser.parse_args())
