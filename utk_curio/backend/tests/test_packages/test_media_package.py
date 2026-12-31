"""The ``curio.media@1`` nodes, run the way the canvas runs them.

Each template's source is indented as ``PythonInterpreter.ts`` does and run as
the sandbox runs it (``input_names.call_as_node``), fed the rows ``curio_load_collection`` returns
for the example storage source's collections, so the input is what a Data
Loading node would hand it. A starter is its settings and a call into a
module: Media's ``media_collections``, or Rasterization's ``scout_rasters``,
which Media names in ``dependencies.packages``. Both are staged for each run
as the sandbox stages a node's modules (the ``package_modules`` fixture). Its
settings are its template's widgets, whose chips a run writes in as their
values (``resolve_references``): their defaults, or what a test sets.

Mosaic Map holds no code: its source is an Autark document, checked here as
the agents check one, and drawn by a browser in
``test_frontend/test_map_tiles_e2e.py``. Each test that runs Mosaic Rasters
also opens the same files as the map tiles Mosaic Map draws (``on_a_map``),
but the one whose raster a zonal node reads, since a map hands on the rows.
"""

from __future__ import annotations

import ast
import contextlib
import json
import math
import re
from pathlib import Path

import pytest

from utk_curio.sandbox.tests.test_map_tile_collections import _opened_files
from utk_curio.sandbox.tests.test_map_tiles import Drawn, _refusal

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.media@1"
EXAMPLE = REPO / "discovery" / "source.curio.example-storage@1"
RASTERIZATION = REPO / "packages" / "curio.rasterization@1"
#: Media's module, and Rasterization's, whose mosaic Mosaic Rasters calls.
MODULE = "media_collections"
RASTER_MODULE = "scout_rasters"
#: The modules a run of a Media node is handed: its own package's first, then
#: Rasterization's (``python_modules.modules_for_node``).
MODULES = [
    {"root": str(PACKAGE / "sources"), "names": [MODULE]},
    {"root": str(RASTERIZATION / "sources"), "names": [RASTER_MODULE]},
]


def another_run(tmp_path: Path, mark: str = "f") -> Path:
    """The folder another run of a node derives its files in, named as the
    backend names a run's folder (``<media>/kept/<name>``): two runs of a node
    never write in one folder. *mark* tells two such runs apart."""
    return tmp_path / f"run-{mark}" / "kept" / ("k" + mark * 32)
#: Each starter's import, its settings, its widgets with their defaults, and
#: the call it returns, which reads each widget by its chip.
STARTERS = {
    "video-frames": (
        "from media_collections import sample_video_frames",
        {"every_seconds": 2.0, "max_frames_per_video": 300},
        "sample_video_frames(input_0, curio_derived_file, every_seconds=float([!! every_seconds !!]), "
        "max_frames_per_video=int([!! max_frames_per_video !!]))",
    ),
    "split-audio": (
        "from media_collections import split_audio",
        {"window_seconds": 5.0, "max_windows_per_recording": 2000},
        "split_audio(input_0, curio_derived_file, window_seconds=float([!! window_seconds !!]), "
        "max_windows_per_recording=int([!! max_windows_per_recording !!]))",
    ),
    # Its bottom circle, where to cut, is input_1: None when nothing is wired there.
    "split-video": (
        "from media_collections import split_video",
        {"block_seconds": 60.0, "width": 960, "max_frames": 30000},
        "split_video(input_0, curio_derived_file, input_1, block_seconds=float([!! block_seconds !!]), "
        "width=int([!! width !!]), max_frames=int([!! max_frames !!]))",
    ),
    "mosaic-rasters": (
        "from scout_rasters.mosaic import mosaic_collection",
        {},
        "mosaic_collection(input_0, curio_output_file)",
    ),
}
#: What each module the starters import offers node code: its ``__all__``.
#: Media's ends with the reader its video nodes, and SAM 3's Track Objects,
#: read their frames with.
OFFERED = {
    "media_collections": ["sample_video_frames", "split_audio", "split_video", "read_video_frames"],
    "scout_rasters.mosaic": ["mosaic_rasters", "mosaic_collection"],
}


def template_code(name: str) -> str:
    """Template *name*'s source, its chips as written."""
    return (PACKAGE / "sources" / f"{name}.py").read_text(encoding="utf-8")


def template_widgets(name: str) -> list[dict]:
    """The widgets a new node of template *name* starts with, as the manifest declares them."""
    raw = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    (template,) = [t for t in raw["templates"] if t["id"] == name]
    return template.get("widgets") or []


def node_source(name: str, **values) -> str:
    """Template *name*'s code as a run writes it: each widget's chip written
    in as its value, which is its default unless *values* sets it. Each name
    in *values* is one of the template's widgets."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    widgets = template_widgets(name)
    unknown = sorted(set(values) - {widget["name"] for widget in widgets})
    assert not unknown, f"{name} has no widget {', '.join(unknown)}"
    set_to = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in widgets]
    code, problems = resolve_references(template_code(name), set_to)
    assert problems == [], problems
    return code


def run_node(name: str, value, namespace: dict, **values):
    from utk_curio.sandbox.util.input_names import call_as_node

    body = "\n".join("    " + line for line in node_source(name, **values).splitlines())
    return call_as_node(body, dict(namespace), value, [0])


def _parsed(code: str) -> tuple[list, list]:
    """*code*'s statements, parsed as the sandbox runs it, inside a function,
    each chip standing as the name ``_chip_<k>_``, and the chips as written,
    ``chips[k]``."""
    from utk_curio.backend.app.execution.code_references import REFERENCE_RE

    chips: list[str] = []

    def stand_in(match) -> str:
        chips.append(match.group(0))
        return f"_chip_{len(chips) - 1}_"

    text = REFERENCE_RE.sub(stand_in, code)
    body = ast.parse("def node():\n" + "\n".join("    " + line for line in text.splitlines())).body[0].body
    return body, chips


def _chips_back(text: str, chips: list) -> str:
    """*text* with each chip's stand-in written back as the chip."""
    return re.sub(r"_chip_(\d+)_", lambda match: chips[int(match.group(1))], text)


#: The name of the folder of the run these nodes run in: every run derives in
#: a folder of its own, ``<media>/kept/<name>/`` (``media_dirs.derived_root``).
RUN = "k" + "0" * 32


def run_folder(tmp_path: Path) -> Path:
    """The run's own folder in the media folder under *tmp_path*, where
    ``curio_derived_file`` writes for the helpers :func:`collection_rows` makes."""
    return tmp_path / "media" / "kept" / RUN


def collection_rows(manifest, resource_id: str, tmp_path: Path, *, media: Path | None = None):
    """``(rows, helpers)``: what ``curio_load_collection`` returns for a resource of
    *manifest*, and the helpers a node runs with, which derive files in
    *media*, a run's own folder (:func:`run_folder` unless given)."""
    from utk_curio.backend.app.discovery.application import index_collection, scan
    from utk_curio.backend.app.discovery.infrastructure.storage import storage_root
    from utk_curio.backend.app.discovery.providers import build_storage
    from utk_curio.sandbox.util.collections import make_collection_helpers

    provider = build_storage(manifest, None)
    selection = scan.parse_resource_id(manifest, resource_id)
    result = scan.scan(manifest, provider, selection=selection)
    files = [f for g in result.groups for f in g.files]
    frame, columns = index_collection.to_frame(
        selection.spec, index_collection.build_rows(manifest, provider, selection.spec, files, account=None)
    )
    index_path = tmp_path / f"{resource_id}.parquet"
    index_collection.write_index(selection.spec, frame, columns, index_path)
    helpers = make_collection_helpers(
        lambda _id: str(index_path),
        {f"imported.x{resource_id}": {"root": str(storage_root(manifest))}},
        str(media or run_folder(tmp_path)),
        output_dir=str(tmp_path / "outputs"),
    )
    return helpers["curio_load_collection"](f"imported.x{resource_id}"), helpers


@contextlib.contextmanager
def modules_of_a_run(modules, run: Path):
    """While the block runs, *modules*, those a node's run is handed, import by
    name, staged into *run*, a folder of the run's own, as the sandbox stages
    them (``staging.stage_package_modules``). Yields what was staged. One run's
    block ends before another's starts, as runs do: two of them can each bring
    their own copy of one module."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run.mkdir()
    staged = stage_package_modules(modules, str(run))
    with importable(str(run / staged["root"]) if staged else None, staged["names"] if staged else []):
        yield staged


@pytest.fixture()
def package_modules(tmp_path):
    """While the test runs, the modules a run of a Media node is handed
    (``MODULES``) import by name (``modules_of_a_run``). Yields what was
    staged."""
    with modules_of_a_run(MODULES, tmp_path / "run-media") as staged:
        yield staged


@pytest.fixture()
def collection(tmp_path, package_modules):
    """``(rows_for(resource_id), helpers)`` over the example source, with the
    modules a Media node's run is handed importable (``package_modules``)."""
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest

    manifest = load_source_manifest(EXAMPLE)
    return lambda resource_id: collection_rows(manifest, resource_id, tmp_path)


@pytest.fixture()
def folder_collection(tmp_path, package_modules):
    """``(rows, helpers)`` for one resource over a folder a test writes, with
    the modules a Media node's run is handed importable (``package_modules``).
    ``media=`` names the folder the helpers' run derives files in."""
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
    from utk_curio.backend.tests.test_discovery.conftest import a_storage_manifest, write_source

    def rows_over(root: Path, resource: dict, **options):
        source = write_source(
            tmp_path / "discovery", "source.example.folder@1", a_storage_manifest(root, [resource])
        )
        return collection_rows(load_source_manifest(source), resource["id"], tmp_path, **options)

    return rows_over


@pytest.fixture()
def on_a_map(tmp_path, monkeypatch):
    """``on_a_map(rows)``: the map tiles Mosaic Map draws of a raster
    collection's *rows*, made by the sandbox's own reads. A row says which
    file it is, and the collection's index what that file is: a column given
    by name is changed there first, for the file of the first of *rows*."""
    from utk_curio.sandbox.app import api

    monkeypatch.setattr(api, "_isolation_state", False)

    def opened(rows, **changed):
        import pandas as pd

        first = rows.iloc[0]
        index = tmp_path / f"{first['dataset_id'].removeprefix('imported.x')}.parquet"
        if changed:
            files = pd.read_parquet(index).drop(columns="geometry")
            files.loc[files["file_id"] == first["file_id"], list(changed)] = list(changed.values())
            files.to_parquet(index)
        entry = {"root": first["path"].removesuffix(first["relpath"])}
        return Drawn(_opened_files(rows, {first["dataset_id"]: (index, entry)}, tmp_path), tmp_path)

    return opened


def most_apart(shown, raster) -> int:
    """How far, at most, a color the map tiles *shown* have at the center of a
    cell of the open *raster* is from that cell's own, one band's a gray. They
    are solid where the raster has data, and see-through elsewhere."""
    import numpy as np
    from rasterio.warp import transform

    from utk_curio.common.map_tiles import HALF_SIDE, pixel_side

    # Deep enough that a WebP, which blurs a color where it ends, keeps a
    # cell's own at its center: 36 pixels to a cell of half a meter.
    zoom = 23
    rows, columns = (places.ravel() for places in np.indices((raster.height, raster.width)))
    xs, ys = (np.array(places) for places in transform(raster.crs, "EPSG:3857", *raster.xy(rows, columns)))
    across, down = ((places / pixel_side(zoom)).astype(int) for places in (HALF_SIDE + xs, HALF_SIDE - ys))
    x, y = across.min() // 256, down.min() // 256
    pixels = shown.block(zoom, x, y, across.max() // 256 - x + 1, down.max() // 256 - y + 1)
    seen = pixels[down - y * 256, across - x * 256].reshape(raster.height, raster.width, 4).astype(int)
    assert np.array_equal(seen[..., 3], raster.dataset_mask())
    return int(np.abs(seen[..., :3] - np.moveaxis(raster.read(), 0, -1)).max())


def test_the_manifest_validates_and_names_five_nodes():
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    manifest = load_package_manifest(PACKAGE)
    raw = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in raw["templates"]] == [
        "video-frames", "split-audio", "split-video", "mosaic-rasters", "mosaic-map",
    ]
    assert manifest.python_deps["av"] and manifest.python_deps["rasterio"]


def test_split_video_has_a_top_circle_and_an_optional_bottom_one():
    """Split Video's two circles: the collection's rows on top, one edge; where
    to cut below, which nothing need be wired to (``[0,1]``). A node of two
    ports takes one edge on each, and the roster says the bottom one may
    stay empty."""
    from utk_curio.backend.app.packages.application.templates import _input_arity
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    (template,) = [t for t in load_package_manifest(PACKAGE).templates if t.template_id == "split-video"]
    assert [port.cardinality for port in template.input_ports] == ["1", "[0,1]"]
    inputs, capacity = _input_arity(template)
    assert [(port["min"], port["max"]) for port in inputs] == [(1, 1), (0, 1)]
    assert capacity == 2


def test_media_names_rasterization_and_ships_one_module():
    """Mosaic Rasters calls Rasterization's mosaic, so Media's manifest names
    Rasterization in ``dependencies.packages``, as Deep Umbra's does. Media's
    own module, which Sample Video Frames and Split Audio call, is
    ``media_collections``."""
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.repositories.python_modules import module_names

    raw = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    assert raw["dependencies"]["packages"] == {"curio.rasterization@1": "*"}
    manifest = load_package_manifest(PACKAGE)
    assert dict(manifest.package_deps) == {"curio.rasterization@1": "*"}
    assert module_names(PACKAGE, manifest) == frozenset({MODULE})


def test_a_run_of_a_media_node_is_handed_its_module_then_rasterizations(tmp_curio, package_modules):
    """A run of each Media node is handed Media's module, then Rasterization's,
    its own first, as any node of a package that names another is
    (``python_modules.modules_for_node``), and a run stages both."""
    from utk_curio.backend.app.packages.application.python_modules import modules_for_node
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.packages.repositories.store import package_dir

    for package in (RASTERIZATION, PACKAGE):
        install_package_from_directory("guest", package)
    handed = [
        {"root": str(package_dir("guest", PACKAGE.name) / "sources"), "names": [MODULE]},
        {"root": str(package_dir("guest", RASTERIZATION.name) / "sources"), "names": [RASTER_MODULE]},
    ]
    for template in STARTERS:
        assert modules_for_node("guest", f"curio.media/{template}") == handed, template
    assert package_modules == {"root": "package_modules", "names": [MODULE, RASTER_MODULE]}, package_modules


@pytest.mark.parametrize("template", sorted(STARTERS))
def test_each_starter_is_its_settings_and_a_call_into_a_module(template):
    """A node's logic is in functions of its package's modules, and its code
    holds its settings and a short call: its docstring, the import of one
    function of a module, and the return of that function's call, which reads
    every setting by its widget's chip. Its settings are its template's
    widgets, each with its default. No other statement, so no logic of its
    own, and nothing of Curio's code."""
    imported, settings, call = STARTERS[template]
    code = template_code(template)
    assert "utk_curio" not in code
    body, chips = _parsed(code)
    kinds = [type(statement).__name__ for statement in body]
    assert kinds == ["Expr", "ImportFrom", "Return"], kinds
    assert isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str), ast.dump(body[0])
    assert ast.unparse(body[1]) == imported
    assert {widget["name"]: widget["default"] for widget in template_widgets(template)} == settings
    assert _chips_back(ast.unparse(body[-1].value), chips) == call


def test_the_modules_offer_the_functions_their_all_names(package_modules):
    """What node code calls is what each module's ``__all__`` names: Media's
    ``media_collections`` and Rasterization's ``scout_rasters.mosaic``. Each
    name is a function the module defines, whose docstring's first paragraph
    says what it does, and each starter calls one of them."""
    import importlib
    import inspect

    for name, offered in OFFERED.items():
        module = importlib.import_module(name)
        assert list(module.__all__) == offered, (name, module.__all__)
        for function in offered:
            value = getattr(module, function)
            assert inspect.isfunction(value) and value.__module__ == name, (name, function)
            assert (inspect.getdoc(value) or "").split("\n\n")[0].strip(), (name, function)
    for imported, _settings, call in STARTERS.values():
        module, function = imported.removeprefix("from ").split(" import ")
        assert function in OFFERED[module] and call.startswith(f"{function}("), imported


#: Each Media node's code as a node saved before its settings were widgets
#: holds it, its settings constants: ``(template, collection, code, the same
#: values set in today's widgets)``.
SAVED_WITH_CONSTANTS = {
    "video-frames": ("survey", (
        "from media_collections import sample_video_frames\n\n"
        "EVERY_SECONDS = 0.5\nMAX_FRAMES_PER_VIDEO = 300\n\n"
        "return sample_video_frames(\n"
        "    input_0, curio_derived_file,\n"
        "    every_seconds=EVERY_SECONDS, max_frames_per_video=MAX_FRAMES_PER_VIDEO,\n"
        ")\n"
    ), {"every_seconds": 0.5}),
    "split-audio": ("noise", (
        "from media_collections import split_audio\n\n"
        "WINDOW_SECONDS = 0.25\nMAX_WINDOWS_PER_RECORDING = 2000\n\n"
        "return split_audio(\n"
        "    input_0, curio_derived_file,\n"
        "    window_seconds=WINDOW_SECONDS, max_windows_per_recording=MAX_WINDOWS_PER_RECORDING,\n"
        ")\n"
    ), {"window_seconds": 0.25}),
    "split-video": ("survey", (
        "from media_collections import split_video\n\n"
        "BLOCK_SECONDS = 0.5\nWIDTH = 960\nMAX_FRAMES = 30000\n\n"
        "return split_video(\n"
        "    input_0, curio_derived_file, input_1,\n"
        "    block_seconds=BLOCK_SECONDS, width=WIDTH, max_frames=MAX_FRAMES,\n"
        ")\n"
    ), {"block_seconds": 0.5}),
}


@pytest.mark.parametrize("template", sorted(SAVED_WITH_CONSTANTS))
def test_a_node_saved_with_its_settings_as_constants_runs_as_its_widgets_do(collection, template, monkeypatch):
    """A node's code is its content: a node saved with its settings as
    constants in its code, and no widgets, keeps running as it was saved, and
    makes what a node of today's template makes with the same values in its
    widgets, row for row and file for file.

    Both runs encode Split Video's blocks without x264's AVX-512 code: with
    it, x264 now and then writes other bytes for the same pictures on an AMD
    EPYC 9V45, a processor some of GitHub's machines have."""
    import importlib

    import pandas as pd

    from utk_curio.sandbox.util.input_names import call_as_node

    resource, code, values = SAVED_WITH_CONSTANTS[template]
    media, helpers = collection(resource)
    module = importlib.import_module(MODULE)
    monkeypatch.setitem(module.BLOCK_OPTIONS, "x264-params", "asm=AVX2")
    body = "\n".join("    " + line for line in code.splitlines())
    saved = call_as_node(body, dict(helpers), media, [0])
    assert len(saved) >= 2, saved
    files = {path: Path(path).read_bytes() for path in saved["path"]}
    widgets = run_node(template, media, helpers, **values)
    pd.testing.assert_frame_equal(widgets, saved)
    assert {path: Path(path).read_bytes() for path in widgets["path"]} == files
    assert importlib.import_module(MODULE) is module, "the runs did not encode with the options set above"


def test_sample_video_frames_makes_image_rows(collection):
    from PIL import Image

    media, helpers = collection("survey")
    frames = run_node("video-frames", media, helpers, every_seconds=0.5)
    # A one-second clip at 10 fps: its frames are 0.0 to 0.9, so there is no
    # frame at 1.0 to sample.
    assert list(frames["t_s"]) == [0.0, 0.5]
    assert list(frames["frame"]) == [0, 5]
    assert set(frames["kind"]) == {"frame"}
    assert set(frames["sequence"]) == {"clip_01.mp4"}
    assert all(fid.endswith(f"@{ms}") for fid, ms in zip(frames["file_id"], (0, 500)))
    for path in frames["path"]:
        with Image.open(path) as image:
            assert image.format == "JPEG" and image.size == (64, 48)
    assert frames["thumbnail"].str.contains("variant=thumb").all()
    assert "year" in frames.columns  # the video's own field travels with its frames


def test_split_audio_measures_each_window(collection):
    media, helpers = collection("noise")
    windows = run_node("split-audio", media, helpers, window_seconds=0.25)
    quiet = windows[
        (windows["sensor"] == "sensor_01") & (windows["recorded_at"].astype(str).str.startswith("2024-05-01 06"))
    ]
    assert len(quiet) == 2
    # A 0.2-amplitude sine: RMS 0.2/sqrt(2), peak 0.2.
    assert quiet["level_dbfs"].iloc[0] == pytest.approx(20 * math.log10(0.2 / math.sqrt(2)), abs=0.3)
    assert quiet["peak_dbfs"].iloc[0] == pytest.approx(20 * math.log10(0.2), abs=0.3)
    assert str(quiet["recorded_at"].iloc[1]) == "2024-05-01 06:00:00.250000"
    assert all(Path(p).stat().st_size > 44 for p in windows["path"])


def test_mosaic_rasters_joins_adjacent_tiles(collection, on_a_map):
    """Mosaic Rasters makes one raster of them, and Mosaic Map draws them as
    that raster has them."""
    import numpy as np
    import rasterio

    tiles, helpers = collection("orthos")
    one_year = tiles[tiles["year"] == 2024]
    mosaic = run_node("mosaic-rasters", one_year, helpers)
    assert mosaic.name.endswith(".vrt")
    assert (mosaic.width, mosaic.height, mosaic.count) == (64, 32, 3)
    assert mosaic.crs.to_epsg() == 32616
    left = rasterio.open(one_year.sort_values("tile")["path"].iloc[0]).read(1)
    assert np.array_equal(mosaic.read(1)[:, :32], left)

    shown = on_a_map(one_year)
    assert [file["path"] for file in shown.source["files"]] == list(one_year["path"])
    assert (shown.source["width"], shown.source["height"], shown.source["crs"]) == (64, 32, "EPSG:32616")
    assert most_apart(shown, mosaic) <= 12


def test_zonal_mean_reads_a_mosaic(tmp_path):
    """The mosaic is the RASTER a zonal-statistics node takes:
    Rasterization's Zonal Mean averages it under a polygon, as it does any
    raster. Both nodes' code imports ``scout_rasters``, Mosaic Rasters from the
    package its own depends on, so each runs with the modules its run is handed
    (``modules_of_a_run``)."""
    import geopandas as gpd
    import numpy as np
    from rasterio.features import geometry_mask
    from shapely.geometry import box

    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
    from utk_curio.sandbox.util.input_names import call_as_node

    with modules_of_a_run(MODULES, tmp_path / "run-media"):
        tiles, helpers = collection_rows(load_source_manifest(EXAMPLE), "orthos", tmp_path)
        mosaic = run_node("mosaic-rasters", tiles[tiles["year"] == 2024], helpers)
    west, south, east, north = mosaic.bounds
    # The mosaic's left half: one tile's footprint.
    zone = box(west, south, (west + east) / 2, north)
    zones = gpd.GeoDataFrame({"zone": ["left"]}, geometry=[zone], crs=mosaic.crs)
    code = (RASTERIZATION / "sources" / "zonal-mean.py").read_text(encoding="utf-8")
    body = "\n".join("    " + line for line in code.splitlines())

    # The raster on circle 0 and the zones on circle 1.
    with modules_of_a_run(MODULES[1:], tmp_path / "run-zonal-mean") as staged:
        assert staged == {"root": "package_modules", "names": [RASTER_MODULE]}, staged
        out = call_as_node(body, {}, [mosaic, zones], [0, 1])
    band = mosaic.read(1).astype(float)
    inside = geometry_mask([zone], transform=mosaic.transform, invert=True, out_shape=band.shape)
    assert out["mean"].iloc[0] == pytest.approx(float(np.mean(band[inside])))


def test_mosaic_rasters_names_what_differs(collection, on_a_map):
    tiles, helpers = collection("orthos")
    mixed = tiles.copy()
    mixed.loc[mixed.index[0], "crs"] = "EPSG:4326"
    with pytest.raises(ValueError, match="differ in crs"):
        run_node("mosaic-rasters", mixed, helpers)
    assert _refusal(lambda: on_a_map(tiles, crs="EPSG:4326")) == (
        422, "files-differ", "its files differ in crs: EPSG:4326, EPSG:32616")


def test_mosaic_rasters_refuses_a_rotated_tile(collection, on_a_map):
    tiles, helpers = collection("orthos")
    rotated = tiles[tiles["year"] == 2024].copy()
    transform = json.loads(rotated["transform"].iloc[0])
    transform[1] = 0.2
    rotated.loc[rotated.index[0], "transform"] = json.dumps(transform)
    with pytest.raises(ValueError, match="a tile is rotated; only north-up tiles make a mosaic"):
        run_node("mosaic-rasters", rotated, helpers)
    assert _refusal(lambda: on_a_map(rotated, transform=json.dumps(transform))) == (
        422, "rotated", "a file of it is rotated, and only north-up files are drawn side by side")


def test_mosaic_rasters_code_is_a_short_call_into_rasterizations_mosaic():
    """Mosaic Rasters' code is the call of ``mosaic_collection``, from
    Rasterization's ``scout_rasters.mosaic``, which holds the mosaic, and
    imports nothing of Curio's."""
    code = node_source("mosaic-rasters")
    assert "utk_curio" not in code
    assert "\nfrom scout_rasters.mosaic import mosaic_collection\n" in code
    assert code.rstrip("\n").endswith("\nreturn mosaic_collection(input_0, curio_output_file)")
    assert "<VRTDataset" not in code


def test_an_uncached_file_is_named_not_crashed_on(collection):
    media, helpers = collection("survey")
    media = media.copy()
    media["path"] = None
    with pytest.raises(ValueError, match="cache the collection's files first"):
        run_node("video-frames", media, helpers)


def _raw_mjpeg(path: Path, frames: int = 25) -> None:
    """A video whose file gives no length: raw MJPEG, read at 25 fps."""
    import av
    import numpy as np

    out = av.open(str(path), "w", format="mjpeg")
    stream = out.add_stream("mjpeg", rate=25)
    stream.codec_context.width, stream.codec_context.height, stream.codec_context.pix_fmt = 32, 24, "yuvj420p"
    for i in range(frames):
        image = np.full((24, 32, 3), i * 9, dtype=np.uint8)
        for packet in stream.encode(av.VideoFrame.from_ndarray(image, format="rgb24")):
            out.mux(packet)
    for packet in stream.encode():
        out.mux(packet)
    out.close()


def test_a_video_that_gives_no_length_is_sampled_all_through(folder_collection, tmp_path):
    root = tmp_path / "clips"
    root.mkdir()
    _raw_mjpeg(root / "raw.mjpeg")
    media, helpers = folder_collection(
        root, {"id": "clips", "name": "Clips", "kind": "videos", "path": "*", "extensions": ["mjpeg"]}
    )
    frames = run_node("video-frames", media, helpers, every_seconds=0.5)
    assert list(frames["t_s"]) == [0.0, 0.52]


def test_sample_video_frames_reads_each_video_once_with_frame_threading(folder_collection, tmp_path, monkeypatch):
    """Sample Video Frames reads a video once, from its start, with frame
    threading, as Track Objects and Split Video read one. On dev its defaults,
    a frame every 2 s and 300 at most, ran past a node's 300 s on the 864 s
    SideSeeing walk, whose key frames are 8.3 s apart: it sought each of the
    300 frames, decoding from the key frame before it, about 125 frames for
    each, with slice threading."""
    import importlib

    import av

    media, helpers = _walks(folder_collection, tmp_path, {"walk.mp4": 7.0})
    module = importlib.import_module(MODULE)
    reads, seeks = [], []
    real_open = av.open

    class _Recording:
        """The container the node opens, noting each read, how it is threaded, and each seek."""

        def __init__(self, container):
            self._container = container

        def __enter__(self):
            self._container.__enter__()
            return self

        def __exit__(self, *exc):
            return self._container.__exit__(*exc)

        def __getattr__(self, name):
            return getattr(self._container, name)

        def seek(self, *args, **kwargs):
            seeks.append(args)
            return self._container.seek(*args, **kwargs)

        def decode(self, *args, **kwargs):
            threading = args[0].codec_context.thread_type if args else None
            reads.append(getattr(threading, "name", threading))
            return self._container.decode(*args, **kwargs)

    monkeypatch.setattr(module.av, "open", lambda *args, **kwargs: _Recording(real_open(*args, **kwargs)))
    frames = run_node("video-frames", media, helpers, every_seconds=0.5)
    # The same frames as before: the first at or past each half second.
    assert list(frames["t_s"]) == [k / 2 for k in range(14)]
    assert list(frames["frame"]) == [5 * k for k in range(14)]
    assert (reads, seeks) == (["AUTO"], []), (reads, seeks)


def _stereo_left_only(path: Path, seconds: float = 1.0, rate: int = 8000) -> None:
    """A stereo recording with a 0.5-amplitude tone on its left channel only."""
    import av
    import numpy as np

    t = np.arange(int(seconds * rate)) / rate
    left = (0.5 * np.sin(2 * np.pi * 440 * t) * 32767).astype(np.int16)
    both = np.stack([left, np.zeros_like(left)], axis=1).reshape(1, -1)
    out = av.open(str(path), "w", format="wav")
    stream = out.add_stream("pcm_s16le", rate=rate, layout="stereo")
    frame = av.AudioFrame.from_ndarray(both, format="s16", layout="stereo")
    frame.sample_rate = rate
    for packet in stream.encode(frame):
        out.mux(packet)
    for packet in stream.encode():
        out.mux(packet)
    out.close()


def test_split_audio_measures_every_channel_and_keeps_them(folder_collection, tmp_path):
    import wave

    root = tmp_path / "noise"
    root.mkdir()
    _stereo_left_only(root / "left.wav")
    media, helpers = folder_collection(root, {"id": "noise", "name": "Noise", "kind": "audio", "path": "*"})
    windows = run_node("split-audio", media, helpers, window_seconds=0.5)
    assert len(windows) == 2
    # Over both channels: RMS sqrt((0.5^2 / 2 + 0) / 2) = 0.25, peak 0.5.
    assert windows["level_dbfs"].iloc[0] == pytest.approx(20 * math.log10(0.25), abs=0.3)
    assert windows["peak_dbfs"].iloc[0] == pytest.approx(20 * math.log10(0.5), abs=0.3)
    with wave.open(windows["path"].iloc[0]) as clip:
        assert clip.getnchannels() == 2 and clip.getnframes() == 4000


def test_two_split_audio_nodes_with_other_windows_keep_their_own_clips(folder_collection, tmp_path):
    """Two Split Audio nodes on one recording, one with windows of 5 s and one
    with windows of 10 s, both have a window at 0 s and one at 10 s. Each
    node's run writes in a folder of its own, so each window's clip is a file
    of its own: after the second node runs, every clip of the first still
    holds what the first wrote, 5 s of the recording, as its row says, and
    the two rows at 0 s, both named by where their window starts, name two
    files."""
    import wave

    root = tmp_path / "noise"
    root.mkdir()
    _stereo_left_only(root / "long.wav", seconds=20.0)
    resource = {"id": "noise", "name": "Noise", "kind": "audio", "path": "*"}
    media, helpers = folder_collection(root, resource)
    first = run_node("split-audio", media, helpers, window_seconds=5.0)
    wrote = {path: Path(path).read_bytes() for path in first["path"]}
    media, helpers = folder_collection(root, resource, media=another_run(tmp_path))
    second = run_node("split-audio", media, helpers, window_seconds=10.0)
    assert (list(first["t_s"]), list(second["t_s"])) == ([0.0, 5.0, 10.0, 15.0], [0.0, 10.0])
    replaced = [path for path, data in wrote.items() if Path(path).read_bytes() != data]
    assert replaced == [], f"the second node wrote over the first's clips: {replaced}"
    for row in first.itertuples():
        with wave.open(row.path) as clip:
            assert (clip.getnframes() / clip.getframerate(), row.duration_s) == (5.0, 5.0), row.path
    assert first["file_id"].iloc[0] == second["file_id"].iloc[0] == f"{media['file_id'].iloc[0]}@0"
    assert first["path"].iloc[0] != second["path"].iloc[0]
    with wave.open(second["path"].iloc[0]) as clip:
        assert clip.getnframes() / clip.getframerate() == 10.0


def _noise(folder_collection, tmp_path: Path, seconds: float = 1.0):
    """``(rows, helpers)`` for a folder holding one recording *seconds* long."""
    root = tmp_path / "noise"
    root.mkdir()
    _stereo_left_only(root / "left.wav", seconds=seconds)
    return folder_collection(root, {"id": "noise", "name": "Noise", "kind": "audio", "path": "*"})


def test_a_windows_clip_is_named_after_where_it_starts(folder_collection, tmp_path):
    """A clip's id is its recording's, then where its window starts, in
    milliseconds, and nothing of the settings that cut it: each run of the
    node writes in a folder of its own. The last window ends where the
    recording does. In one run's folder, a window that starts and ends at the
    same sample as one written before holds the same bytes, in the same file:
    here the last of 0.4 s windows and of 0.8 s ones, from 0.8 s to the
    recording's end at 1 s."""
    media, helpers = _noise(folder_collection, tmp_path)
    recording = media["file_id"].iloc[0]
    shorter = run_node("split-audio", media, helpers, window_seconds=0.4)
    assert list(shorter["file_id"]) == [f"{recording}@{start}" for start in (0, 400, 800)]
    assert list(shorter["duration_s"]) == [0.4, 0.4, 0.2]
    assert Path(shorter["path"].iloc[0]).name == "0.wav"
    last = Path(shorter["path"].iloc[2]).read_bytes()
    longer = run_node("split-audio", media, helpers, window_seconds=0.8)
    assert list(longer["file_id"]) == [f"{recording}@0", f"{recording}@800"]
    assert longer["path"].iloc[1] == shorter["path"].iloc[2]
    assert Path(longer["path"].iloc[1]).read_bytes() == last


def test_split_audio_cuts_windows_as_short_as_a_millisecond(folder_collection, tmp_path):
    """A millisecond, 8 samples at 8000 a second, is the shortest window, and
    each such window is a clip of its own."""
    import wave

    media, helpers = _noise(folder_collection, tmp_path, seconds=0.01)
    windows = run_node("split-audio", media, helpers, window_seconds=0.001)
    assert list(windows["t_s"]) == [round(k / 1000, 3) for k in range(10)]
    assert len(set(windows["path"])) == 10
    for path in windows["path"]:
        with wave.open(path) as clip:
            assert clip.getnframes() == 8


@pytest.mark.parametrize("window", [
    pytest.param(0.0009, id="under-a-millisecond"),
    pytest.param(0, id="zero"),
    pytest.param(-5.0, id="below-zero"),
    pytest.param(True, id="a-bool"),
    pytest.param("5", id="a-string"),
])
def test_split_audio_refuses_a_window_under_a_millisecond(folder_collection, tmp_path, window):
    """A clip is named after where its window starts, in milliseconds, so a
    window_seconds under 0.001, zero and below too, or one that is not a
    number, stops the node before it writes a clip. A number
    reaches split_audio through the node's widget. One that is not a number
    the Widgets tab refuses, and the node's call reads its widget as a
    number, so only code that calls split_audio hands it one."""
    import importlib

    from utk_curio.backend.app.execution.code_references import check_widget_value

    media, helpers = _noise(folder_collection, tmp_path)
    says = "window_seconds is the length of a window, in seconds: a number of 0.001 or more"
    if isinstance(window, bool) or not isinstance(window, (int, float)):
        (widget,) = [w for w in template_widgets("split-audio") if w["name"] == "window_seconds"]
        assert check_widget_value(widget, window) == "Enter a number.", window
        split_audio = importlib.import_module(MODULE).split_audio
        with pytest.raises(ValueError, match=re.escape(says)):
            split_audio(media, helpers["curio_derived_file"], window_seconds=window)
    else:
        with pytest.raises(ValueError, match=re.escape(says)):
            run_node("split-audio", media, helpers, window_seconds=window)
    assert sorted((tmp_path / "media").rglob("*.wav")) == []


def test_split_audio_refuses_a_window_that_holds_less_than_a_millisecond_of_samples(folder_collection, tmp_path):
    """At 44100 samples a second, 0.001 s is 44 samples once cut to whole
    samples, 0.998 ms, and windows 220 and 221 would both start at 220 ms,
    which names each one's clip. The node stops before it writes a clip and
    says the shortest window it takes at that rate, whose windows each start
    in a millisecond of their own."""
    root = tmp_path / "noise"
    root.mkdir()
    _stereo_left_only(root / "fine.wav", seconds=0.1, rate=44100)
    media, helpers = folder_collection(root, {"id": "noise", "name": "Noise", "kind": "audio", "path": "*"})
    says = (
        "fine.wav is sampled at 44100 Hz, where a window of 0.001 s holds 44 samples, less than a "
        "millisecond: give window_seconds 0.001021 or more"
    )
    with pytest.raises(ValueError, match=re.escape(says)):
        run_node("split-audio", media, helpers, window_seconds=0.001)
    assert sorted((tmp_path / "media").rglob("*.wav")) == []
    windows = run_node("split-audio", media, helpers, window_seconds=0.001021)
    assert len(windows) == 98 and windows["file_id"].is_unique and windows["path"].is_unique


def test_split_audios_window_widget_takes_what_split_audio_takes(package_modules):
    """The window's widget has split_audio's own floor, a millisecond: the
    Widgets tab takes 0.001 and refuses a shorter window, as the call does."""
    import importlib

    from utk_curio.backend.app.execution.code_references import check_widget_value

    shortest = importlib.import_module(MODULE).SHORTEST_WINDOW_SECONDS
    (widget,) = [w for w in template_widgets("split-audio") if w["name"] == "window_seconds"]
    assert widget["options"]["min"] == shortest == 0.001
    assert check_widget_value(widget, shortest) is None
    assert check_widget_value(widget, 0.0009) == "Enter a number of at least 0.001."


# ---------------------------------------------------------------------------
# Split Video
# ---------------------------------------------------------------------------

def _clip(path: Path, seconds: float, rate: int = 10, size: tuple[int, int] = (96, 64)) -> None:
    """A clip *seconds* long at *rate* frames a second, an orange box crossing a
    dark street, in MPEG-4 Part 2, which every FFmpeg build reads and writes."""
    import av
    import numpy as np

    width, height = size
    with av.open(str(path), "w") as out:
        stream = out.add_stream("mpeg4", rate=rate)
        stream.codec_context.width, stream.codec_context.height, stream.codec_context.pix_fmt = width, height, "yuv420p"
        for index in range(round(seconds * rate)):
            image = np.full((height, width, 3), 40, dtype=np.uint8)
            left = (4 * index) % (width - 16)
            image[20:44, left:left + 16] = (230, 120, 40)
            for packet in stream.encode(av.VideoFrame.from_ndarray(image, format="rgb24")):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


#: The folder of clips ``_walks`` writes, as a resource.
WALKS = {"id": "walks", "name": "Walks", "kind": "videos", "path": "*", "extensions": ["mp4"]}


def _walks(folder_collection, tmp_path: Path, clips: dict[str, float], **options):
    """``(rows, helpers)`` for a folder of clips, each ``{name: seconds}``,
    written once; ``media=`` names the folder the helpers' run derives in."""
    root = tmp_path / "walks"
    if not root.is_dir():
        root.mkdir()
        for name, seconds in clips.items():
            _clip(root / name, seconds)
    return folder_collection(root, WALKS, **options)


def run_split(media, helpers, cuts=None, **settings):
    """Split Video's code run as the canvas runs it: the collection on its top
    circle, and *cuts* on its bottom one, or nothing wired there when None,
    which its code reads as ``input_1`` None."""
    from utk_curio.sandbox.util.input_names import call_as_node

    body = "\n".join("    " + line for line in node_source("split-video", **settings).splitlines())
    if cuts is None:
        return call_as_node(body, dict(helpers), media, [0])
    return call_as_node(body, dict(helpers), [media, cuts], [0, 1])


def _played(path) -> tuple:
    """``(codec, pixel format, width, height, frame times)`` of a block's file."""
    import av

    with av.open(str(path)) as video:
        context = video.streams.video[0].codec_context
        times = [round(float(frame.time), 3) for frame in video.decode(video=0)]
        return context.name, context.pix_fmt, context.width, context.height, times


def _written(tmp_path: Path) -> list[str]:
    """The names of the blocks written under the media directory."""
    return sorted(path.name for path in (tmp_path / "media").rglob("*.mp4"))


def test_with_nothing_on_its_bottom_circle_split_video_cuts_every_block_seconds(folder_collection, tmp_path):
    """Nothing wired below is ``input_1`` None, and each video is cut every
    block_seconds, the last block what is left. Each block is an H.264 file in
    yuv420p no wider than its video, whose frames play at their own times from
    its start, named after the video and where the block starts, and nothing
    of the settings that cut it, since each run of the node writes in a
    folder of its own; its row leads with block, t_s and end_s, where it
    starts and ends in the video, and Simple View plays it."""
    media, helpers = _walks(folder_collection, tmp_path, {"corner.mp4": 7.0})
    video = media.iloc[0]
    blocks = run_split(media, helpers, block_seconds=2.0)
    assert list(blocks.columns[:3]) == ["block", "t_s", "end_s"]
    assert list(blocks["block"]) == [1, 2, 3, 4]
    assert list(blocks["t_s"]) == [0.0, 2.0, 4.0, 6.0]
    assert list(blocks["end_s"]) == [2.0, 4.0, 6.0, 7.0]
    assert list(blocks["duration_s"]) == [2.0, 2.0, 2.0, 1.0]
    assert list(blocks["file_id"]) == [f"{video['file_id']}@{start}.mp4" for start in (0, 2000, 4000, 6000)]
    assert [Path(path).name for path in blocks["path"]] == ["0.mp4", "2000.mp4", "4000.mp4", "6000.mp4"]
    assert set(blocks["kind"]) == {"video"} and set(blocks["video_file_id"]) == {video["file_id"]}
    assert set(blocks["name"]) == {"corner.mp4"} and set(blocks["dataset_id"]) == {video["dataset_id"]}
    assert blocks["thumbnail"].str.contains("variant=thumb").all() and blocks["audio_url"].isna().all()
    for row in blocks.itertuples():
        codec, pixels, width, height, times = _played(row.path)
        assert (codec, pixels, width, height) == ("h264", "yuv420p", 96, 64)
        assert times == [round(k / 10, 3) for k in range(round(row.duration_s * 10))]


def test_a_block_keeps_its_videos_fields_and_time(collection, folder_collection, tmp_path):
    """A block keeps the video's own fields, as a frame does, and its
    taken_at moves forward by where the block starts."""
    import pandas as pd

    media, helpers = collection("survey")
    blocks = run_split(media, helpers, block_seconds=0.5)
    assert list(blocks["t_s"]) == [0.0, 0.5]
    assert "year" in blocks.columns  # the video's own field travels with its blocks

    media, helpers = _walks(folder_collection, tmp_path, {"corner.mp4": 3.0})
    began = pd.Timestamp("2026-10-26 21:03:17.016")
    blocks = run_split(media.assign(taken_at=began), helpers, block_seconds=1.5)
    assert list(blocks["taken_at"]) == [began, began + pd.Timedelta(seconds=1.5)]


def test_split_video_cuts_where_its_bottom_circle_says_and_keeps_each_cuts_columns(folder_collection, tmp_path):
    """Each row on the bottom circle is a block: from its t_s to its end_s,
    else to where the next starts, else to the video's end, in the order of
    t_s. Its own columns, a street's name say, come right after block, so a
    card's caption leads with them; a cut's columns that a block has of its
    own, such as a frame's width, describe another file and stay out."""
    import pandas as pd

    media, helpers = _walks(folder_collection, tmp_path, {"walk.mp4": 7.0})
    cuts = pd.DataFrame([
        {"t_s": 0.0, "street": "N Halsted St", "from": "W Washington St", "to": "W Randolph St"},
        {"t_s": 4.0, "end_s": 5.0, "street": "N Union Ave", "from": "W Randolph St", "to": "W Lake St"},
        {"t_s": 2.5, "street": "W Randolph St", "from": "N Halsted St", "to": "N Union Ave"},
    ]).assign(width=1920, path="frame.jpg")
    blocks = run_split(media, helpers, cuts, block_seconds=2.0)
    assert list(blocks.columns[:6]) == ["block", "street", "from", "to", "t_s", "end_s"]
    assert list(blocks["street"]) == ["N Halsted St", "W Randolph St", "N Union Ave"]
    assert list(blocks["t_s"]) == [0.0, 2.5, 4.0]
    assert list(blocks["end_s"]) == [2.5, 4.0, 5.0]
    assert list(blocks["width"]) == [96, 96, 96] and "frame.jpg" not in set(blocks["path"])
    assert [len(_played(path)[4]) for path in blocks["path"]] == [25, 15, 10]
    assert blocks["file_id"].iloc[1].endswith("@2500.mp4")


def test_a_cut_with_a_video_file_id_cuts_that_video_and_one_without_every_video(folder_collection, tmp_path):
    import pandas as pd

    media, helpers = _walks(folder_collection, tmp_path, {"a.mp4": 3.0, "b.mp4": 3.0})
    a, b = (media.loc[media["name"] == name, "file_id"].iloc[0] for name in ("a.mp4", "b.mp4"))
    blocks = run_split(media, helpers, pd.DataFrame([{"t_s": 0.0, "video_file_id": a}, {"t_s": 1.0, "video_file_id": a}]))
    # b is no row's: it gets no block.
    assert list(zip(blocks["video_file_id"], blocks["t_s"])) == [(a, 0.0), (a, 1.0)]
    blocks = run_split(media, helpers, pd.DataFrame([{"t_s": 1.0}]))
    assert sorted(blocks["video_file_id"]) == sorted([a, b]) and set(blocks["t_s"]) == {1.0}


EMPTY = object()


@pytest.mark.parametrize(("cuts", "settings", "says"), [
    pytest.param([{"start": 1.0}], {}, "need a t_s column", id="no-t_s"),
    pytest.param(EMPTY, {}, "hold no row", id="no-row"),
    pytest.param([{"t_s": "soon"}], {}, "is a number of seconds", id="t_s-not-a-number"),
    pytest.param([{"t_s": -1.0}], {}, "a block starts at -1 s", id="before-the-start"),
    pytest.param([{"t_s": 9.0}], {}, "lasts 7.000 s, and a block starts at 9 s", id="past-the-end"),
    pytest.param([{"t_s": 0.0, "end_s": 3.0}, {"t_s": 2.0}], {}, "overlaps the one from 2 s", id="overlap"),
    pytest.param([{"t_s": 1.0}, {"t_s": 1.0}], {}, "two blocks start at 1 s", id="same-start"),
    pytest.param([{"t_s": 1.0, "end_s": 0.5}], {}, "before it starts", id="ends-first"),
    pytest.param([{"t_s": 1.0, "end_s": 1.05}], {}, "shorter than one of its frames", id="under-a-frame"),
    pytest.param([{"t_s": 0.0, "video_file_id": "ffffffffffffffff"}], {}, "No row of the cuts", id="no-video"),
    pytest.param(None, {"max_frames": 50}, "hold about 70 frames", id="max-frames"),
    pytest.param(None, {"block_seconds": 0}, "block_seconds is the length", id="no-block-length"),
    pytest.param(None, {"width": 1}, "width is the widest", id="too-narrow"),
])
def test_split_video_stops_before_it_writes_a_block(folder_collection, tmp_path, cuts, settings, says):
    import re

    import pandas as pd

    media, helpers = _walks(folder_collection, tmp_path, {"corner.mp4": 7.0})
    table = pd.DataFrame(columns=["t_s"]) if cuts is EMPTY else None if cuts is None else pd.DataFrame(cuts)
    with pytest.raises(ValueError, match=re.escape(says)):
        run_split(media, helpers, table, **settings)
    assert _written(tmp_path) == []


def test_two_blocks_that_start_in_one_millisecond_stop_the_call(package_modules):
    """A block is named by where it starts, to the millisecond: blocks that
    start 1.5 ms and 2.5 ms in, a millisecond apart, would both be named 2 ms.
    A video whose file gives no frame rate has no frame to measure them by,
    so their names decide, and the call stops before it writes a block."""
    import importlib

    import pandas as pd

    blocks_of = importlib.import_module(MODULE)._blocks_of
    video = pd.Series({"relpath": "walk.mp4", "file_id": "0" * 16})
    with pytest.raises(ValueError, match=re.escape("walk.mp4: the blocks from 0.0015 s and from 0.0025 s")):
        blocks_of(video, pd.DataFrame([{"t_s": 0.0015}, {"t_s": 0.0025}]), 1.0, 10.0, None)
    assert [block["start"] for block in blocks_of(video, pd.DataFrame([{"t_s": 0.0015}, {"t_s": 0.0035}]),
                                                    1.0, 10.0, None)] == [0.0015, 0.0035]


def test_split_video_names_a_video_not_on_this_machine(collection, tmp_path):
    media, helpers = collection("survey")
    media = media.copy()
    media["path"] = None
    with pytest.raises(ValueError, match="cache the collection's files first"):
        run_split(media, helpers)
    assert _written(tmp_path) == []


def _no_length(folder_collection, tmp_path: Path):
    root = tmp_path / "clips"
    root.mkdir()
    _raw_mjpeg(root / "raw.mjpeg")
    return folder_collection(
        root, {"id": "clips", "name": "Clips", "kind": "videos", "path": "*", "extensions": ["mjpeg"]}
    )


def test_a_video_that_gives_no_length_is_cut_as_its_frames_come(folder_collection, tmp_path):
    """Raw MJPEG says nothing of its length, 25 frames at 25 a second: its
    blocks are made as its frames come, the last one what is left."""
    media, helpers = _no_length(folder_collection, tmp_path)
    blocks = run_split(media, helpers, block_seconds=0.4)
    assert list(blocks["t_s"]) == [0.0, 0.4, 0.8]
    assert [len(_played(path)[4]) for path in blocks["path"]] == [10, 10, 5]


def test_a_cut_past_the_end_of_a_video_that_gives_no_length_stops_the_node_at_its_end(folder_collection, tmp_path):
    import pandas as pd

    media, helpers = _no_length(folder_collection, tmp_path)
    with pytest.raises(ValueError, match="has no frame from 5 s on, where a block starts"):
        run_split(media, helpers, pd.DataFrame([{"t_s": 0.0}, {"t_s": 5.0}]))


def test_past_max_frames_a_video_that_gives_no_length_stops_and_its_half_written_block_goes(
    folder_collection, tmp_path,
):
    """Its frames cannot be counted before it is read: the 13th of max_frames
    12 stops the node, and the block it would have gone in is removed."""
    media, helpers = _no_length(folder_collection, tmp_path)
    with pytest.raises(ValueError, match="re-encodes in one run"):
        run_split(media, helpers, block_seconds=0.4, max_frames=12)
    # Block 1, ten frames, was done; block 2 had two when the 13th frame came.
    assert _written(tmp_path) == ["0.mp4"]


def test_the_same_blocks_write_the_same_files_and_another_end_or_width_others(folder_collection, tmp_path):
    """A run that cuts the same blocks in its folder writes the same files
    again. Runs with another block length or width, as other nodes run, each
    write in a folder of their own, so every block of every run is a file of
    its own, though each run's first block is named by its start, 0."""
    media, helpers = _walks(folder_collection, tmp_path, {"corner.mp4": 4.0})
    first = run_split(media, helpers, block_seconds=2.0)
    assert list(run_split(media, helpers, block_seconds=2.0)["path"]) == list(first["path"])
    media, longer_helpers = _walks(folder_collection, tmp_path, {}, media=another_run(tmp_path, "e"))
    longer = run_split(media, longer_helpers, block_seconds=3.0)
    media, narrower_helpers = _walks(folder_collection, tmp_path, {}, media=another_run(tmp_path, "f"))
    narrower = run_split(media, narrower_helpers, block_seconds=2.0, width=48)
    assert len({first["file_id"].iloc[0], longer["file_id"].iloc[0], narrower["file_id"].iloc[0]}) == 1
    assert len({first["path"].iloc[0], longer["path"].iloc[0], narrower["path"].iloc[0]}) == 3
    assert len({*first["path"], *longer["path"], *narrower["path"]}) == 6
    assert _played(narrower["path"].iloc[0])[2:4] == (48, 32)
    assert _played(first["path"].iloc[0])[2:4] == (96, 64)


def test_a_tail_shorter_than_a_frame_is_the_last_blocks(folder_collection, tmp_path):
    """2.1 s cut every 2.05 s leaves 0.05 s, half a frame: no block of its own."""
    media, helpers = _walks(folder_collection, tmp_path, {"corner.mp4": 2.1})
    blocks = run_split(media, helpers, block_seconds=2.05)
    assert list(blocks["t_s"]) == [0.0] and list(blocks["duration_s"]) == [2.1]
    assert len(_played(blocks["path"].iloc[0])[4]) == 21


def test_the_blocks_of_a_video_with_a_position_keep_it(folder_collection, tmp_path):
    import geopandas as gpd

    media, helpers = _walks(folder_collection, tmp_path, {"corner.mp4": 3.0})
    placed = gpd.GeoDataFrame(media, geometry=gpd.points_from_xy([-87.6475], [41.8842]), crs="EPSG:4326")
    blocks = run_split(placed, helpers, block_seconds=1.5)
    assert isinstance(blocks, gpd.GeoDataFrame) and blocks.crs == placed.crs
    assert list(blocks.geometry.x) == [-87.6475, -87.6475]


def _tile(path: Path, x0: float, values, nodata=None) -> None:
    """A 4x4 one-band tile, north-up at *x0*, 1 m pixels, in UTM 16N."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    data = np.array(values, dtype=np.uint8).reshape(4, 4)
    with rasterio.open(
        path, "w", driver="GTiff", width=4, height=4, count=1, dtype="uint8",
        crs="EPSG:32616", transform=from_origin(x0, 4641000.0, 1.0, 1.0), nodata=nodata,
    ) as dst:
        dst.write(data, 1)


def test_mosaic_rasters_lets_a_tiles_empty_pixels_show_the_tile_below(folder_collection, tmp_path, on_a_map):
    root = tmp_path / "tiles"
    root.mkdir()
    _tile(root / "a.tif", 447000.0, [7] * 16, nodata=0)
    # Two columns over a's right half, the first of them empty.
    _tile(root / "b.tif", 447002.0, [0, 9, 9, 9] * 4, nodata=0)
    tiles, helpers = folder_collection(root, {"id": "t", "name": "Tiles", "kind": "rasters", "path": "*.tif"})
    mosaic = run_node("mosaic-rasters", tiles, helpers)
    assert mosaic.read(1)[0].tolist() == [7, 7, 7, 9, 9, 9]
    # Under 2 apart, so a 7 is no 9 on the map either.
    assert most_apart(on_a_map(tiles), mosaic) <= 1


def test_mosaic_rasters_lays_the_tiles_side_by_side_in_a_vrt_that_points_at_them(
    folder_collection, tmp_path, on_a_map,
):
    """The mosaic is a VRT that names each tile's file, each tile where its
    corner falls and the mosaic's corner the north-west tile's. The map's
    source names the same files, in the same places."""
    import numpy as np

    root = tmp_path / "tiles"
    root.mkdir()
    _tile(root / "a.tif", 447000.0, list(range(1, 17)), nodata=255)
    _tile(root / "b.tif", 447004.0, list(range(17, 33)), nodata=255)
    tiles, helpers = folder_collection(root, {"id": "t", "name": "Tiles", "kind": "rasters", "path": "*.tif"})
    mosaic = run_node("mosaic-rasters", tiles, helpers)
    with open(mosaic.name, encoding="utf-8") as handle:
        text = handle.read()
    assert len(tiles) == 2 and all(str(path) in text for path in tiles["path"]), text
    left, right = np.arange(1, 17).reshape(4, 4), np.arange(17, 33).reshape(4, 4)
    assert mosaic.read(1).tolist() == np.hstack([left, right]).tolist()
    assert tuple(mosaic.transform)[:6] == (1.0, 0.0, 447000.0, 0.0, -1.0, 4641000.0)

    shown = on_a_map(tiles)
    assert (shown.source["width"], shown.source["height"]) == (mosaic.width, mosaic.height) == (8, 4)
    assert tuple(shown.source["transform"]) == tuple(mosaic.transform)[:6]
    a, b = tiles["path"]
    assert [(file["path"], file["x"], file["y"]) for file in shown.source["files"]] == [(a, 0, 0), (b, 4, 0)]
    assert most_apart(shown, mosaic) <= 3


def test_mosaic_rasters_refuses_tiles_whose_empty_value_differs(folder_collection, tmp_path, on_a_map):
    root = tmp_path / "tiles"
    root.mkdir()
    _tile(root / "a.tif", 447000.0, [7] * 16, nodata=0)
    _tile(root / "b.tif", 447004.0, [9] * 16, nodata=255)
    tiles, helpers = folder_collection(root, {"id": "t", "name": "Tiles", "kind": "rasters", "path": "*.tif"})
    with pytest.raises(ValueError, match="differ in nodata"):
        run_node("mosaic-rasters", tiles, helpers)
    assert _refusal(lambda: on_a_map(tiles)) == (422, "files-differ", "its files differ in nodata: 0.0, 255.0")


def test_mosaic_rasters_names_a_tile_that_is_not_georeferenced(folder_collection, tmp_path, on_a_map):
    import numpy as np
    import rasterio

    root = tmp_path / "tiles"
    root.mkdir()
    _tile(root / "a.tif", 447000.0, [7] * 16)
    with rasterio.open(root / "plain.tif", "w", driver="GTiff", width=2, height=2, count=1, dtype="uint8") as dst:
        dst.write(np.zeros((2, 2), dtype=np.uint8), 1)
    tiles, helpers = folder_collection(root, {"id": "t", "name": "Tiles", "kind": "rasters", "path": "*.tif"})
    says = "plain.tif cannot be placed on a map: not georeferenced"
    with pytest.raises(ValueError, match=says):
        run_node("mosaic-rasters", tiles, helpers)
    assert _refusal(lambda: on_a_map(tiles)) == (422, "not-placed", says)


# ---------------------------------------------------------------------------
# Mosaic Map
# ---------------------------------------------------------------------------

MOSAIC_MAP = "curio.media/mosaic-map"
#: What a template declares of the node it is: what makes Mosaic Map the
#: Autark node to the canvas, a run and the agents.
AUTARK_FIELDS = (
    "behavior", "engine", "editor", "grammarId", "view", "bidirectional", "category", "badge",
    "hasCode", "hasGrammar", "hasWidgets",
)


def _template(package: Path, template_id: str) -> dict:
    """Template *template_id* of the package at *package*, as its manifest writes it."""
    raw = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    (template,) = [t for t in raw["templates"] if t["id"] == template_id]
    return template


def _document() -> str:
    """Mosaic Map's source, the document a new node opens with."""
    return (PACKAGE / "sources" / "mosaic-map.json").read_text(encoding="utf-8")


def test_mosaic_map_is_an_autark_node_beside_mosaic_rasters():
    """Mosaic Map declares what the built-in Autark template does. It takes
    the rows Mosaic Rasters takes, or one raster, and hands on what it takes;
    its document is its whole content, set by no widget."""
    template = _template(PACKAGE, "mosaic-map")
    autark = _template(REPO / "packages" / "curio.builtin@1", "autk-grammar")
    assert {name: template.get(name) for name in AUTARK_FIELDS} == {name: autark.get(name) for name in AUTARK_FIELDS}
    (takes,), (gives,) = template["inputPorts"], template["outputPorts"]
    (rows,) = _template(PACKAGE, "mosaic-rasters")["inputPorts"]
    assert takes == gives == {"cardinality": "1", "types": [*rows["types"], "RASTER"]}
    assert (template["source"], template["starterIsContent"]) == ("sources/mosaic-map.json", True)
    assert "widgets" not in template


def test_mosaic_maps_document_only_draws_its_input_as_map_tiles():
    """Its document is one map with no layer, whose basemap names the input:
    the node loads none of the input, whatever its size, and hands it on as it
    came. The agents' check takes it as it is written."""
    from utk_curio.backend.app.agents.domain import contracts, document_validation
    from utk_curio.backend.app.execution.autk_spec_kind import only_draws_its_input_string

    text = _document()
    document = json.loads(text)
    assert list(document) == ["map"] and document["map"]["layerRefs"] == [], document
    assert contracts.autk_map_tiles(document) == [{"path": "map", "input": "input_0"}]
    assert contracts.autk_map_tiles_only(document) == ["input_0"]
    assert only_draws_its_input_string(text)
    checked = document_validation.validate(
        MOSAIC_MAP, text, grammar_id="autk-grammar", content_kind="grammar", inputs=["input_0"],
    )
    assert checked == {"status": document_validation.STATUS_VALID}


def test_a_run_and_the_e2e_suite_read_mosaic_map_as_the_autark_node():
    """A template with the ``autk-grammar`` behavior and a grammar editor is
    the Autark node to the runner's offline tables and to the e2e suite
    (``workflow_spec``), as a package's code node is a Python Computation
    (``test_runs/test_autk_spec_kind.py`` checks what a run does with it)."""
    from utk_curio.backend.app.execution.workflow_spec import (
        classify_node, content_kind, grammar_id_of, normalize_type, package_code_types,
    )

    for node_type in (MOSAIC_MAP, f"{MOSAIC_MAP}@1"):
        assert normalize_type(node_type) == normalize_type("curio.builtin/autk-grammar") == "AUTK_GRAMMAR", node_type
        assert classify_node(normalize_type(node_type)) == content_kind(node_type) == "grammar", node_type
        assert grammar_id_of(node_type) == "autk-grammar", node_type
    # It is no code node, and Media's four code nodes still are.
    assert {name for name in package_code_types() if name.startswith("curio.media/")} == {
        f"curio.media/{template}" for template in STARTERS
    }


def test_a_new_mosaic_map_opens_with_its_document(tmp_curio):
    """The canvas fills a dropped node from the starters feed, the document as
    the package ships it."""
    from utk_curio.backend.app.packages.application.starters import generate_package_starters
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    for package in (RASTERIZATION, PACKAGE):
        install_package_from_directory("guest", package)
    starters = {starter["type"]: starter["code"] for starter in generate_package_starters("guest")}
    assert starters.get(f"{MOSAIC_MAP}@1") == _document(), sorted(starters)
