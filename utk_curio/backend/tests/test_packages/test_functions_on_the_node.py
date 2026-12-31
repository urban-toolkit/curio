"""What a node's code can call, as the header above its code lists it, and a
package's functions, as its details list them.

- A module offers what its ``__all__`` names. The shipped packages name, in the
  module node code imports it from, only what node code calls: Deep Umbra's
  ``deep_umbra`` offers ``accumulated_shadow`` and ``season_factor``, and its
  other modules nothing; Rasterization's modules the calls its README lists,
  the mosaics in ``scout_rasters.mosaic``; Media's ``media_collections`` the
  three its video and audio nodes call and the reader their frames and SAM
  3's are read with; the weather model's ``weather_routing`` its route; the
  built-in package's ``spatial_join`` the Spatial Join's join.
  Every name a shipped ``__all__`` lists is a function its module offers, with
  a docstring.
- ``GET /api/packages/node-functions?nodeType=``: the engine of the node's
  template, Curio's functions for that engine from the page that lists them
  (``skills/node-functions/SKILL.md``), and, for a Python node, the functions
  the modules of its own package offer, then those of the packages its
  package names in ``dependencies.packages``, as Accumulated Shadow's and
  Mosaic Rasters' headers list Rasterization's after their own package's and
  Image Segmentation's lists Segmentation's; not those of the packages those
  name in turn, which a run is handed too, so SAM 3's nodes list Media's and
  none of Rasterization's, which Media names; and a built-in Python node's the
  built-in package's. Each with the call a click on it writes.
- ``GET /api/packages/<dir>/functions``: each module of a package with the
  functions it offers, from the account's copy, else the catalog's.

New code is imported inside each test, so a checkout without it fails each
test on its own instead of the whole module at collection.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGES = REPO / "packages"
DEEP_UMBRA = PACKAGES / "model.scout.deep-umbra@1"
RASTERIZATION = PACKAGES / "curio.rasterization@1"
MEDIA = PACKAGES / "curio.media@1"
SAM3 = PACKAGES / "model.curio.sam3@1"
SEGMENTATION = PACKAGES / "curio.segmentation@1"
DDRNET = PACKAGES / "model.curio.ddrnet23-slim@1"
WEATHER_GNN = PACKAGES / "model.scout.weather-gnn@1"
SHADOW = "model.scout.deep-umbra/accumulated-shadow"
MOSAIC = "curio.media/mosaic-rasters"
SAM3_NODES = ("model.curio.sam3/track-objects", "model.curio.sam3/segment-images")
#: The reader Media offers, which Sample Video Frames, Split Video and Track
#: Objects read their frames with, as its header lists it.
READER_CALL = (
    "read_video_frames(path, *, every_seconds=None, from_seconds=0, to_seconds=None, max_frames=None, "
    "width=None, pixel_format=None)"
)
#: What a click on each of Media's functions writes, in its module's order.
MEDIA_INSERTS = [
    ("sample_video_frames", "sample_video_frames(media, derived_file)"),
    ("split_audio", "split_audio(media, derived_file)"),
    ("split_video", "split_video(media, derived_file)"),
    ("read_video_frames", "read_video_frames(path)"),
]

#: Rasterization's modules that offer a function, as a header lists them
#: after the node's own package's, in module order.
RASTERIZATION_LISTED = [
    ("curio.rasterization@1", "scout_rasters.mosaic"),
    ("curio.rasterization@1", "scout_rasters.node_outputs"),
    ("curio.rasterization@1", "scout_rasters.raster_algebra"),
    ("curio.rasterization@1", "scout_rasters.web_tiles"),
    ("curio.rasterization@1", "scout_rasters.zones"),
]


def _offered(package: Path) -> dict[str, list[tuple[str, str]]]:
    """``{module: [(name, call)]}`` for each module of the shipped *package*."""
    from utk_curio.backend.app.packages.application.function_nodes import module_functions
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    rows = module_functions(package, load_package_manifest(package))
    assert all(row["problem"] is None for row in rows), rows
    return {row["module"]: [(f["name"], f["call"]) for f in row["functions"]] for row in rows}


# ---------------------------------------------------------------------------
# What the shipped packages offer
# ---------------------------------------------------------------------------

def test_deep_umbra_offers_accumulated_shadow_and_season_factor_from_the_package():
    assert _offered(DEEP_UMBRA) == {
        "deep_umbra": [
            ("accumulated_shadow", "accumulated_shadow(value, season, model, output_file)"),
            ("season_factor", "season_factor(season)"),
        ],
        "deep_umbra.deep_umbra": [],
        "deep_umbra.node_outputs": [],
    }


def test_rasterization_offers_the_calls_its_readme_lists_and_the_weather_model_its_route():
    assert _offered(RASTERIZATION) == {
        "scout_rasters": [],
        "scout_rasters.convert_to_raster": [],
        "scout_rasters.mosaic": [
            ("mosaic_rasters", "mosaic_rasters(tiles, path, *, crs, dtype, bands=1, nodata=None, resolution=None, "
                               "fill=0, band_descriptions=None, tags=None)"),
            ("mosaic_collection", "mosaic_collection(tiles, output_file)"),
        ],
        "scout_rasters.node_outputs": [
            ("rasterize_buildings", "rasterize_buildings(buildings, attribute, zoom, max_height, output_file)"),
        ],
        "scout_rasters.raster_algebra": [
            ("raster_calculate", "raster_calculate(operation, rasters, codes=None, *, absolute=False, output_file=None)"),
            ("raster_statistics", "raster_statistics(raster, band=1, mask=None, mask_values=None, where=None)"),
        ],
        # mosaic_web_tiles writes with mosaic_rasters, which scout_rasters.mosaic offers.
        "scout_rasters.web_tiles": [
            ("tile_bounds", "tile_bounds(x, y, zoom, crs='EPSG:3395')"),
            ("mosaic_web_tiles", "mosaic_web_tiles(tiles, zoom, path, *, crs='EPSG:3395', tile_size=256, "
                                 "dtype='float32', fill=0, nodata=None, band_descriptions=None, tags=None)"),
        ],
        "scout_rasters.zones": [("zonal_mean", "zonal_mean(first, second)")],
    }
    offered = _offered(WEATHER_GNN)
    routing = offered.pop("weather_routing")
    assert [name for name, _call in routing] == ["calculate_weather_route"]
    assert offered == {
        "weather_routing.calculate_isochrones": [],
        "weather_routing.road_graph": [],
        "weather_routing.weather_routing": [],
        "weather_routing.weight_calculation": [],
    }


def test_the_built_in_package_offers_the_spatial_joins_join():
    """Its one module, whose function the Spatial Join's code calls."""
    assert _offered(PACKAGES / "curio.builtin@1") == {
        "spatial_join": [("spatial_join", "spatial_join(left, right, operation='intersects', output='pairs')")],
    }


def test_media_offers_the_calls_of_its_video_and_audio_nodes_from_media_collections():
    assert _offered(MEDIA) == {
        "media_collections": [
            ("sample_video_frames", "sample_video_frames(media, derived_file, *, every_seconds=2.0, max_frames_per_video=300)"),
            ("split_audio", "split_audio(media, derived_file, *, window_seconds=5.0, max_windows_per_recording=2000)"),
            ("split_video", "split_video(media, derived_file, cuts=None, *, block_seconds=60.0, width=960, "
                            "max_frames=30000)"),
            ("read_video_frames", READER_CALL),
        ],
    }


def _values(tree: ast.Module) -> set[str]:
    """The names the module's top level assigns a value to."""
    targets = [
        target for node in tree.body if isinstance(node, (ast.Assign, ast.AnnAssign))
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
    ]
    return {name.id for target in targets for name in ast.walk(target) if isinstance(name, ast.Name)}


def test_every_name_a_shipped_modules_all_lists_is_there_and_each_function_says_what_it_does():
    """A name in a shipped ``__all__`` that nothing answers would be offered
    to nobody: each one is a function the module offers, one it defines or
    imports from its package, or a value it defines, such as Deep Umbra's
    model's input and output names; and each function says what it does in
    its docstring."""
    from utk_curio.backend.app.packages.application.function_nodes import PackageModules
    from utk_curio.backend.app.packages.domain.function_nodes import offered_names
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    checked = 0
    for folder in sorted(path.parent for path in PACKAGES.glob("*/manifest.json")):
        modules = PackageModules(folder, load_package_manifest(folder))
        for module, path in modules.files:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            names = offered_names(tree)
            if names is None:
                continue
            functions = [f.name for f in modules.functions(module)]
            values = _values(tree)
            stray = [name for name in names if name not in functions and name not in values]
            assert not stray, f"{folder.name}: {module}'s __all__ names {stray}, which it neither offers nor defines"
            assert functions == [name for name in names if name in functions], (folder.name, module, functions)
            for function in modules.functions(module):
                assert function.doc, f"{folder.name}: {module}.{function.name} says nothing in its docstring"
            checked += 1
    # Deep Umbra's three, Rasterization's six, the weather model's five and Media's one.
    assert checked >= 15, checked


# ---------------------------------------------------------------------------
# The header's route
# ---------------------------------------------------------------------------

def _get(client, token: str | None, query: str):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.get(f"/api/packages/node-functions{query}", headers=headers)


def _account(user) -> str:
    from utk_curio.backend.app.packages.application.seeding import seed_dev_packages
    from utk_curio.backend.app.projects.services import _user_dir_key

    key = _user_dir_key(user)
    seed_dev_packages(user_key=key)
    return key


def test_the_header_lists_what_accumulated_shadows_code_can_call(client, user_and_token):
    from utk_curio.backend.app.agents.domain import node_functions
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    user, token = user_and_token
    key = _account(user)
    for package in (RASTERIZATION, DEEP_UMBRA):
        install_package_from_directory(key, package)

    answer = _get(client, token, f"?nodeType={SHADOW}")
    assert answer.status_code == 200, answer.get_data(as_text=True)
    listed = answer.get_json()
    assert listed["engine"] == "python"
    # Its own package's module first, then Rasterization's, which Deep Umbra
    # names in dependencies.packages; a module that offers nothing is left out.
    assert [(row["package"], row["module"]) for row in listed["modules"]] == [
        ("model.scout.deep-umbra@1", "deep_umbra"),
        *RASTERIZATION_LISTED,
    ]
    shadow, season = listed["modules"][0]["functions"]
    assert shadow == {
        "name": "accumulated_shadow",
        "call": "accumulated_shadow(value, season, model, output_file)",
        "doc": "The accumulated shadow of the heights in *value*, in *season*, from the Deep Umbra session "
               "*model*: a raster in minutes on the heights' own grid. *output_file(name)* names where it is written.",
        "insert": "accumulated_shadow(value, season, model, output_file)",
    }
    assert (season["call"], season["insert"]) == ("season_factor(season)", "season_factor(season)")
    assert season["doc"].startswith("Minutes of shadow a pixel at 1 stands for")
    algebra = listed["modules"][3]["functions"]
    assert [(f["name"], f["insert"]) for f in algebra] == [
        ("raster_calculate", "raster_calculate(operation, rasters)"),
        ("raster_statistics", "raster_statistics(raster)"),
    ]
    # Curio's functions for Python, as the page that lists them gives them.
    page = node_functions.for_engine("python")
    assert [f["name"] for f in listed["curio"]] == [f.name for f in page]
    by_name = {f["name"]: f for f in listed["curio"]}
    assert by_name["curio_load_model"] == {
        "name": "curio_load_model", "call": "curio_load_model(model_id)",
        "doc": next(f.does for f in page if f.name == "curio_load_model"), "insert": "curio_load_model(model_id)",
    }
    assert by_name["curio_derived_file"]["insert"] == "curio_derived_file(dataset_id, file_id, t_ms)"
    assert by_name["curio_derived_file"]["call"] == (
        'curio_derived_file(dataset_id, file_id, t_ms, ext=None, *, kind="video", tag=None)'
    )


def test_mosaic_rasters_lists_medias_module_then_rasterizations_whose_mosaic_its_code_calls(client, user_and_token):
    """A Media node is handed Media's module, then Rasterization's, which Media
    names in dependencies.packages: Mosaic Rasters' code returns
    ``mosaic_collection``'s call, under ``scout_rasters.mosaic``. Mosaic Map,
    beside it, holds a document and no code, so it lists nothing to call."""
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    user, token = user_and_token
    key = _account(user)
    for package in (RASTERIZATION, MEDIA):
        install_package_from_directory(key, package)

    answer = _get(client, token, f"?nodeType={MOSAIC}")
    assert answer.status_code == 200, answer.get_data(as_text=True)
    listed = answer.get_json()
    assert listed["engine"] == "python"
    assert [(row["package"], row["module"]) for row in listed["modules"]] == [
        ("curio.media@1", "media_collections"),
        *RASTERIZATION_LISTED,
    ]
    assert [(f["name"], f["insert"]) for f in listed["modules"][0]["functions"]] == MEDIA_INSERTS
    assert [(f["name"], f["insert"]) for f in listed["modules"][1]["functions"]] == [
        ("mosaic_rasters", "mosaic_rasters(tiles, path, crs=crs, dtype=dtype)"),
        ("mosaic_collection", "mosaic_collection(tiles, output_file)"),
    ]
    assert all(f["doc"] for row in listed["modules"] for f in row["functions"]), listed["modules"]

    on_a_map = _get(client, token, "?nodeType=curio.media/mosaic-map")
    assert (on_a_map.status_code, on_a_map.get_json()) == (200, {"engine": None, "curio": [], "modules": []})


def test_sam3s_nodes_list_its_modules_then_medias_whose_reader_track_objects_calls_and_none_of_rasterizations(
        client, user_and_token):
    """A node's header lists its own package's functions and those of the
    packages its package names in dependencies.packages, not of the packages
    those name in turn (owner, 11-22). SAM 3 names Media, whose
    ``read_video_frames`` Track Objects reads its frames with, and Media names
    Rasterization: the header of each SAM 3 node lists SAM 3's modules, then
    Media's, and none of Rasterization's, 6 functions of packages, SAM 3's 2
    and Media's 4. A run of the node is still handed Rasterization's modules
    (test_sam3_package.py)."""
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    user, token = user_and_token
    key = _account(user)
    for package in (RASTERIZATION, MEDIA, SAM3):
        install_package_from_directory(key, package)

    for node_type in SAM3_NODES:
        answer = _get(client, token, f"?nodeType={node_type}")
        assert answer.status_code == 200, answer.get_data(as_text=True)
        listed = answer.get_json()
        assert listed["engine"] == "python"
        assert [(row["package"], row["module"]) for row in listed["modules"]] == [
            ("model.curio.sam3@1", "sam3_images"),
            ("model.curio.sam3@1", "sam3_tracking"),
            ("curio.media@1", "media_collections"),
        ], node_type
        media = listed["modules"][2]["functions"]
        assert [(f["name"], f["insert"]) for f in media] == MEDIA_INSERTS, node_type
        assert media[3]["call"] == READER_CALL
        assert media[3]["doc"].startswith("The frames of the video at *path*, each with its time in seconds"), media[3]
        assert sum(len(row["functions"]) for row in listed["modules"]) == 6, node_type


def test_ddrnets_image_segmentation_lists_segmentations_function_which_its_code_calls(client, user_and_token):
    """DDRNet23-Slim ships no module of its own and names Segmentation in
    dependencies.packages: its Image Segmentation node's header lists
    Segmentation's ``segment_images``, whose call its code returns."""
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    user, token = user_and_token
    key = _account(user)
    for package in (SEGMENTATION, DDRNET):
        install_package_from_directory(key, package)

    answer = _get(client, token, "?nodeType=model.curio.ddrnet23-slim/image-segmentation")
    assert answer.status_code == 200, answer.get_data(as_text=True)
    listed = answer.get_json()
    assert listed["engine"] == "python"
    assert [
        (row["package"], row["module"], [(f["name"], f["insert"]) for f in row["functions"]])
        for row in listed["modules"]
    ] == [
        ("curio.segmentation@1", "semantic_segmentation", [
            ("segment_images", "segment_images(images, model, derived_file)"),
        ]),
    ]


def test_a_javascript_node_lists_curios_functions_for_javascript_and_a_spec_nothing(client, user_and_token):
    from utk_curio.backend.app.agents.domain import node_functions

    user, token = user_and_token
    _account(user)

    javascript = _get(client, token, "?nodeType=curio.builtin/js-computation").get_json()
    assert javascript["engine"] == "javascript" and javascript["modules"] == []
    assert [f["name"] for f in javascript["curio"]] == [f.name for f in node_functions.for_engine("javascript")]
    assert javascript["curio"][0]["insert"] == "curio_layer(value, layer)"

    python = _get(client, token, "?nodeType=curio.builtin/python-computation").get_json()
    assert python["engine"] == "python" and python["modules"] == [BUILTIN_LISTED]
    assert [f["name"] for f in python["curio"]] == [f.name for f in node_functions.for_engine("python")]

    for spec in ("curio.builtin/vis-vega", "curio.builtin/autk-grammar", "ai.nobody/nothing"):
        assert _get(client, token, f"?nodeType={spec}").get_json() == {"engine": None, "curio": [], "modules": []}


#: What the header lists for a built-in Python node besides Curio's own
#: functions: the built-in package's one module, whose function the Spatial
#: Join's code calls.
BUILTIN_LISTED = {
    "package": "curio.builtin@1",
    "module": "spatial_join",
    "problem": None,
    "functions": [{
        "name": "spatial_join",
        "call": "spatial_join(left, right, operation='intersects', output='pairs')",
        "doc": "Pair each row of ``left`` with the rows of ``right`` whose shapes meet by ``operation``: "
               "intersects, within, contains, touches, overlaps, crosses or nearest.",
        "insert": "spatial_join(left, right)",
    }],
}


@pytest.mark.parametrize("node_type", [
    "curio.builtin/python-computation",
    "curio.builtin/data-loading",
    "curio.builtin/data-export",
    "curio.builtin/data-summary",
    "curio.builtin/spatial-join",
    "curio.builtin/edit-features",
])
def test_every_built_in_python_node_lists_spatial_join_after_curios_functions(client, user_and_token, node_type):
    """Every built-in Python node's header lists Curio's functions for Python
    and the built-in package's module: one more function than Curio's own."""
    from utk_curio.backend.app.agents.domain import node_functions

    user, token = user_and_token
    _account(user)
    listed = _get(client, token, f"?nodeType={node_type}").get_json()
    assert listed["engine"] == "python"
    assert listed["modules"] == [BUILTIN_LISTED]
    assert len(listed["curio"]) == len(node_functions.for_engine("python"))
    assert len(listed["curio"]) + sum(len(row["functions"]) for row in listed["modules"]) == (
        len(node_functions.for_engine("python")) + 1
    )


@pytest.mark.parametrize("query", ["", "?nodeType=", "?nodeType=" + "x" * 201])
def test_the_route_wants_a_node_type(client, user_and_token, query):
    _user, token = user_and_token
    refused = _get(client, token, query)
    assert refused.status_code == 400 and "'nodeType'" in refused.get_json()["error"], refused.get_json()


def test_the_route_wants_a_session(client):
    assert _get(client, None, f"?nodeType={SHADOW}").status_code == 401


# ---------------------------------------------------------------------------
# A package's details
# ---------------------------------------------------------------------------

def test_the_details_list_each_module_with_its_functions_from_the_account_else_the_catalog(client, user_and_token):
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    user, token = user_and_token
    key = _account(user)
    headers = {"Authorization": f"Bearer {token}"}

    def shown() -> dict:
        answer = client.get(f"/api/packages/{DEEP_UMBRA.name}/functions", headers=headers)
        assert answer.status_code == 200, answer.get_data(as_text=True)
        body = answer.get_json()
        assert body["dirName"] == DEEP_UMBRA.name
        return {row["module"]: [f["call"] for f in row["functions"]] for row in body["modules"]}

    expected = {
        "deep_umbra": ["accumulated_shadow(value, season, model, output_file)", "season_factor(season)"],
        "deep_umbra.deep_umbra": [],
        "deep_umbra.node_outputs": [],
    }
    # The catalog's copy, before the account adds it, then the account's.
    assert shown() == expected
    install_package_from_directory(key, RASTERIZATION)
    install_package_from_directory(key, DEEP_UMBRA)
    assert shown() == expected
    for missing in ("ai.nobody@1", "not-a-package"):
        assert client.get(f"/api/packages/{missing}/functions", headers=headers).status_code == 404
