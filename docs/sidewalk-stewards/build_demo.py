"""Build the offline walkthrough packages and matching Trill file in a new folder."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from workflow import ROOT, build


def package(directory, out):
    """Use the source allowlist for this demo. Curio computes integrity at import."""
    with ZipFile(out, "x", ZIP_DEFLATED) as z:
        for f in sorted(directory.rglob("*")):
            name = f.relative_to(directory)
            if not f.is_file() or "__pycache__" in name.parts or f.is_symlink():
                continue
            if name.parts[0] in (
                "scripts",
                "sources",
                "manifest.json",
                "README.md",
            ) and f.suffix in {
                ".json",
                ".js",
                ".py",
                ".ts",
                ".tsx",
                ".md",
                ".jpg",
                ".txt",
            }:
                z.write(f, name.as_posix())


def assemble(output, frontend):
    output.mkdir(parents=True, exist_ok=False)
    python = sys.executable
    with TemporaryDirectory() as temp:
        work = Path(temp)
        packet = work / "packet"
        ts = work / "curio.tile2net-typology-review@1"
        sv = work / "curio.streetvision@1"

        def run(*cmd):
            subprocess.run(cmd, check=True, cwd=ROOT)

        run(python, "-B", "typology-review/synthetic.py", packet)
        run("node", "typology-review/build.cjs", ts, packet, frontend)
        run("node", "typology-review/tests/smoke.cjs", packet, ts, frontend)
        run("node", "street-vision/build.cjs", frontend, sv)
        run("node", "street-vision/test.cjs", frontend)
        run("node", "local/test.cjs", frontend)
        spec = build(packet, demo=True)
        if spec != json.loads((ROOT / "examples/synthetic.trill.json").read_text()):
            raise ValueError("The checked-in example needs to be regenerated.")
        run(
            python,
            "-B",
            "model-studio/build_package.py",
            output / "Model-Studio.curio.zip",
        )
        package(ROOT / "fixture", output / "Example-streets.curio.zip")
        package(ts, output / "Typology-Studio.curio.zip")
        package(sv, output / "Street-Vision.curio.zip")
        (output / "Sidewalk-Stewards.trill.json").write_text(
            json.dumps(spec, indent=2, ensure_ascii=False) + "\n"
        )
        (output / "README.md").write_text((ROOT / "examples/README.md").read_text())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("destination", type=Path)
    p.add_argument(
        "--frontend",
        type=Path,
        default=ROOT.parents[1] / "utk_curio/frontend/urban-workflows",
    )
    args = p.parse_args()
    assemble(args.destination.resolve(), args.frontend.resolve())
