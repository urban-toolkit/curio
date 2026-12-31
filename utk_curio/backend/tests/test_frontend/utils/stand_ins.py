"""What a shipped dataflow's e2e runs on where CI lacks the real thing.

The generic matrix runs every shipped dataflow as it ships, and some read what
no CI run holds. ``loaded_workflow`` (``fixtures.py``) puts stand-ins in place
around the class of each, from what the dataflow declares, and a test that opens
one on a page of its own does as well (:func:`stand_ins_in_place`):

- the weights a model package's ``fetch`` names, which a node's first run
  downloads (SAM 3's, Meta's 3.4 GB; Tile2Net's, 578 MB): the package's
  stand-in (``STAND_INS``), a tiny model, or the model's recorded answers with
  the package's module that reads them, planted as fetched in the backend's
  catalog through ``/api/testing/fetched-weights``
  (:func:`fetched_weights_planted`) and taken out after, once the package is
  the one it was and the Model Catalog says the weights download on first use
  again, so no later test sees the plant;
- what a node learns, which comes out as good on every machine and never the
  same on two (View Field's training, ``NODE_STAND_INS``): one recorded
  training, handed on by the package's module that learns, planted through
  ``/api/testing/package-sources`` (:func:`package_sources_planted`) and taken
  out after, once the package is the one it was;
- the map tiles of an aerial photo, which its service gives: those its nodes
  read (:func:`tiles_read`), each cut from a recorded one, put where a run finds
  those Curio has downloaded through ``/api/testing/source-tiles``
  (:func:`photo_tiles_planted`) and taken out after, but for those that come
  with Curio, which a run finds by itself; and those its maps draw, answered in
  the page with the recorded ones (``photos.photo_service``);
- the street map under its maps, which OpenStreetMap's service gives: one tile
  drawn for the tests, answered in the page (``street_tiles.street_tiles``);
- a committed collection whose files are in a bucket, which no CI stack
  mounts: its files cached for the account first, as the Data Catalog's
  **Cache files** caches them, from the recorded corpus the stack reads
  buckets from (:func:`cache_bucket_collections`), once the dataflow is open.
"""

from __future__ import annotations

import base64
import contextlib
import json
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError

from utk_curio.backend.tests._support import tile2net_answers, tiny_sam3, view_field_training
from utk_curio.common.tile_grid import Tile

from .db_stubs import api_json
from .environment import REPO_ROOT
from .photos import PhotoService, photo_service
from .street_tiles import draws_streets, street_tiles

REPO_ROOT_PATH = Path(REPO_ROOT)


@dataclass(frozen=True)
class StandIn:
    """What is planted for a model package: *files* builds those its ``fetch``
    lists, by their path in the package's entry, and *sources* the texts of its
    modules that need another one to run them, by their path in the package."""

    files: Callable[[], dict[str, bytes]]
    sources: Callable[[], dict[str, str]] = dict


#: The model packages whose weights no CI run holds, each with its stand-in: a
#: tiny SAM 3, and what Tile2Net's model said of the areas the examples read.
STAND_INS = {
    "model.curio.sam3@1": StandIn(tiny_sam3.checkpoint_files),
    "model.curio.tile2net@1": StandIn(tile2net_answers.files, tile2net_answers.sources),
}
#: The node packages of which a node learns, each with the texts of its modules
#: that hand on one recorded training in the place of the loop that learns.
NODE_STAND_INS = {"curio.view-field@1": view_field_training.sources}
#: How long a plant, a few tens of megabytes in base64, may take to answer.
PLANT_TIMEOUT_S = 180.0
#: How long the account's copy of a bucket collection's files may take.
CACHE_TIMEOUT_S = 300.0
_JOB_ENDS = ("completed", "failed", "refused", "cancelled")


def _testing_post(backend_url: str, route: str, payload: dict, *, timeout: float) -> dict:
    """POST *payload* to ``/api/testing/<route>``, which takes no sign-in,
    failing with the route's own answer."""
    try:
        # api_json sends a token whatever the route; the testing routes read none.
        return api_json(f"{backend_url}/api/testing/{route}", "unused", method="POST", payload=payload,
                        timeout=timeout)
    except HTTPError as error:
        raise AssertionError(f"/api/testing/{route} answered {error.code}: {error.read().decode('utf-8', 'replace')}") from error


def declared_stand_ins(spec: dict) -> list[str]:
    """The packages *spec*'s dataflow declares that a stand-in is planted for."""
    return [dir_name for dir_name in (spec.get("dataflow") or {}).get("packages") or [] if dir_name in STAND_INS]


def _downloads_on_first_use(backend_url: str, token: str, dir_name: str) -> bool:
    """Whether the Model Catalog says *dir_name*'s weights download on a
    node's first run: what its card's Weights row reads."""
    rows = api_json(f"{backend_url}/api/packages/catalog?kind=model", token)["packages"]
    (row,) = [row for row in rows if row.get("dirName") == dir_name]
    return bool(row["model"].get("downloadsOnFirstUse"))


def _stand_in_taken_out(backend_url: str, dir_name: str) -> str:
    """Take *dir_name*'s stand-in out of the backend's catalog, if one is there,
    and say which package that leaves: a digest of its files and integrity."""
    return _testing_post(backend_url, "fetched-weights", {"action": "remove", "dirName": dir_name},
                         timeout=PLANT_TIMEOUT_S)["package"]


@contextlib.contextmanager
def fetched_weights_planted(backend_url: str, token: str, dir_names: Iterable[str]) -> Iterator[None]:
    """Each package of *dir_names* with its stand-in planted as fetched, and
    taken out afterwards whatever happened. Before the plant and after the
    removal the Model Catalog must say its weights download on first use, and
    the removal must leave the package that was there before the plant, so the
    stand-in reached no test before or after."""
    planted = {}
    try:
        for dir_name in dir_names:
            assert _downloads_on_first_use(backend_url, token, dir_name), (
                f"the Model Catalog says {dir_name}'s weights are here before the stand-in is planted")
            stand_in = STAND_INS[dir_name]
            files = {rel: base64.b64encode(data).decode("ascii") for rel, data in stand_in.files().items()}
            planted[dir_name] = _stand_in_taken_out(backend_url, dir_name)
            answer = _testing_post(
                backend_url, "fetched-weights",
                {"action": "plant", "dirName": dir_name, "files": files, "sources": stand_in.sources()},
                timeout=PLANT_TIMEOUT_S,
            )
            assert answer.get("planted") == dir_name, answer
            assert not _downloads_on_first_use(backend_url, token, dir_name), (
                f"the Model Catalog says {dir_name}'s weights download on first use with its stand-in planted")
        yield
    finally:
        left = []
        for dir_name, package in planted.items():
            if _stand_in_taken_out(backend_url, dir_name) != package:
                left.append(f"{dir_name} is not the package it was")
            if not _downloads_on_first_use(backend_url, token, dir_name):
                left.append(f"the Model Catalog still says the weights of {dir_name} are here")
        assert not left, f"once the stand-ins are out, {', and '.join(left)}"


@contextlib.contextmanager
def package_sources_planted(backend_url: str, dir_names: Iterable[str]) -> Iterator[None]:
    """Each package of *dir_names* with its modules of :data:`NODE_STAND_INS`
    planted, and taken out afterwards whatever happened. The removal must leave
    the package that was there before the plant, so a later test runs the
    package's own."""
    def taken_out(dir_name: str) -> str:
        return _testing_post(backend_url, "package-sources", {"action": "remove", "dirName": dir_name}, timeout=PLANT_TIMEOUT_S)["package"]

    planted = {}
    try:
        for dir_name in dir_names:
            planted[dir_name] = taken_out(dir_name)
            asked = {"action": "plant", "dirName": dir_name, "sources": NODE_STAND_INS[dir_name]()}
            answer = _testing_post(backend_url, "package-sources", asked, timeout=PLANT_TIMEOUT_S)
            assert answer.get("planted") == dir_name, answer
        yield
    finally:
        left = [dir_name for dir_name, package in planted.items() if taken_out(dir_name) != package]
        assert not left, f"once the stand-ins are out, {', '.join(left)} is not the package it was"


def _committed_datasets(spec: dict) -> list:
    """The datasets *spec*'s dataflow declares that are committed, by their
    manifests in ``datasets/``."""
    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest
    from utk_curio.backend.tests.dataset_catalog_coverage import CatalogDataset

    roots = [REPO_ROOT_PATH / "datasets" / str(ref.get("dirName") or "")
             for ref in (spec.get("dataflow") or {}).get("datasets") or []]
    return [CatalogDataset(root=root, manifest=load_dataset_manifest(root))
            for root in roots if (root / "manifest.json").is_file()]


def declared_photo(spec: dict):
    """The committed photo of map tiles *spec*'s dataflow declares: its dataset,
    its source and the photo there (``dataset_catalog_coverage.photo_of``).
    None for a dataflow that declares none."""
    from utk_curio.backend.tests.dataset_catalog_coverage import photo_of

    found = [(dataset, *photo) for dataset in _committed_datasets(spec) if (photo := photo_of(dataset)) is not None]
    assert len(found) < 2, f"one photo is stood in for, and the dataflow declares {[each[0].dataset_id for each in found]}"
    return found[0] if found else None


def tiles_read(spec: dict) -> list[Tile]:
    """The map tiles the Python nodes of *spec*'s dataflow read of the photo it
    declares, each once: those ``curio_load_tiles`` is asked for in each node's
    code, its chips written out, found as a run finds them (``run_tiles.look``).
    An input such a call names is taken to bring that photo."""
    from utk_curio.backend.app.common.asker import Asker
    from utk_curio.backend.app.execution import run_tiles, tile_calls
    from utk_curio.backend.app.execution.tile_words import Photo
    from utk_curio.sandbox.util.collections import TILES_EXT

    from ..workflow_spec import PY_CODE_TYPES, parse_workflow_dict

    dataset, source, photo = declared_photo(spec)
    found = run_tiles.InCatalog(dataset.dataset_id, Photo.of(source, photo.id), dataset.data_file)
    photos = run_tiles.Photos(Asker("the tests", False), {dataset.dataset_id: found}.get)
    dataflow, read = parse_workflow_dict(spec), {}
    for node in dataflow.nodes:
        if node.type not in PY_CODE_TYPES or tile_calls.FUNCTION not in node.content:
            continue
        looked = run_tiles.look(
            dataflow.node_code(node, "python"),
            first_row=lambda _slot: {"ext": TILES_EXT, "dataset_id": dataset.dataset_id}, photos=photos,
        )
        assert looked.refused is None, f"a run of the node {node.id} gets no map tiles: {looked.refused}"
        for calls in looked.tiles_of.values():
            read.update(dict.fromkeys(tile for tiles in calls.values() for tile in tiles))
    return list(read)


def tiles_under(spec: dict, view: dict) -> list[Tile]:
    """The map tiles the nodes of *spec*'s dataflow read (:func:`tiles_read`) of
    the photo that *view*, a map of one of its documents, is drawn over: none
    for a map whose basemap names no input, or where no photo is declared."""
    from utk_curio.backend.app.agents.domain.contracts import autk_map_tiles_input

    return tiles_read(spec) if autk_map_tiles_input(view) and declared_photo(spec) is not None else []


def take_out_photo_tiles(backend_url: str, source: str, resource: str, tiles: Iterable[Tile]) -> None:
    """Take *tiles* of the photo *resource* of the source in the folder *source*
    out of where a run finds those Curio has downloaded. None may be left, so no
    later test finds one."""
    asked = {"action": "remove", "source": source, "resource": resource, "tiles": [tile.tile_id for tile in tiles]}
    left = _testing_post(backend_url, "source-tiles", asked, timeout=PLANT_TIMEOUT_S)["there"]
    assert not left, f"{left} map tiles of {source} are still there once taken out"


@contextlib.contextmanager
def photo_tiles_planted(backend_url: str, source: str, resource: str, tiles: Iterable[Tile]) -> Iterator[None]:
    """*tiles* of the photo *resource* of the source in the folder *source*,
    ready for the runs that read them: each is put where a run finds those Curio
    has downloaded, cut from the recorded tile two zooms out
    (``PhotoService.of_a_run``), but for those that come with Curio, which a run
    finds by itself. All of them are taken out before that, and again
    afterwards, whatever happened (:func:`take_out_photo_tiles`)."""
    service, tiles = PhotoService(source, resource), list(tiles)
    pictures = {tile.tile_id: base64.b64encode(service.of_a_run(tile)[0]).decode("ascii")
                for tile in tiles if tile.file_id not in service.shipped}

    take_out_photo_tiles(backend_url, source, resource, tiles)
    try:
        if pictures:
            asked = {"action": "plant", "source": source, "resource": resource, "tiles": pictures}
            there = _testing_post(backend_url, "source-tiles", asked, timeout=PLANT_TIMEOUT_S)["there"]
            assert there == len(pictures), f"{there} of {len(pictures)} map tiles of {source} are there once planted"
        yield
    finally:
        take_out_photo_tiles(backend_url, source, resource, tiles)


@contextlib.contextmanager
def stand_ins_in_place(page, backend_url: str, token: str, spec: dict) -> Iterator[None]:
    """What *spec*, a shipped dataflow's JSON, reads that CI lacks, put in place
    for one block: the stand-ins of its model packages and of what its nodes
    learn, of the photo it
    declares the tiles its nodes read and, in *page*, its service, and there
    too the street map under its maps. Enter it before *page*, signed in as
    *token*, opens the dataflow. Each is taken out as the block ends, whatever
    became of the others."""
    declared = (spec.get("dataflow") or {}).get("packages") or []
    with contextlib.ExitStack() as held:
        held.enter_context(fetched_weights_planted(backend_url, token, declared_stand_ins(spec)))
        held.enter_context(package_sources_planted(backend_url, [name for name in declared if name in NODE_STAND_INS]))
        if (photo := declared_photo(spec)) is not None:
            named = photo[1].dir_name, photo[2].id
            if tiles := tiles_read(spec):
                held.enter_context(photo_tiles_planted(backend_url, *named, tiles))
            held.enter_context(photo_service(page, named[0], resource=named[1]))
        # After the photo's, whose route takes every host outside the stack: a page asks the newest first.
        if draws_streets(spec):
            held.enter_context(street_tiles(page))
        yield


def declared_bucket_collections(spec: dict) -> list[str]:
    """The datasets *spec*'s dataflow declares that are committed collections
    whose files are in a bucket (``dataset_catalog_coverage.bucket_source``)."""
    from utk_curio.backend.tests.dataset_catalog_coverage import bucket_source

    return sorted(dataset.dataset_id for dataset in _committed_datasets(spec) if bucket_source(dataset) is not None)


def cache_bucket_collections(backend_url: str, token: str, dataset_ids: Iterable[str]) -> None:
    """Cache, for the account signed in as *token*, every file of each
    collection of *dataset_ids*, as the Data Catalog's **Cache files** does,
    and wait until the collection says each is on this machine."""
    for dataset_id in dataset_ids:
        started = api_json(f"{backend_url}/api/discovery/collections/{dataset_id}/cache", token,
                           method="POST", payload={})
        deadline = time.monotonic() + CACHE_TIMEOUT_S
        job = {"status": "queued"}
        while job.get("status") not in _JOB_ENDS and time.monotonic() < deadline:
            time.sleep(0.5)
            job = api_json(f"{backend_url}/api/discovery/jobs/{started['jobId']}", token)
        assert job.get("status") == "completed", f"Cache files of {dataset_id} ended {json.dumps(job)[:600]}"
        status = api_json(f"{backend_url}/api/discovery/collections/{dataset_id}", token)
        assert status["cachedFiles"] == status["fileCount"] > 0, (
            f"Cache files of {dataset_id} left {status['cachedFiles']} of its {status['fileCount']} files on this machine")
