"""Photos of map tiles in an account's Data Catalog, for the tests of what
their runs bring: the sources are ``tile_sources``'s, and the service that
would give their tiles is ``tile_service``'s stand-in. Nothing here opens a
socket."""

from __future__ import annotations

import json
import shutil
import threading
from contextlib import contextmanager
from pathlib import Path

import requests

from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.datasets.infrastructure import left_out_files
from utk_curio.backend.app.discovery.application import cache_collection, source_tiles, tile_home
from utk_curio.backend.app.discovery.application.catalog import DiscoveryCatalog
from utk_curio.backend.app.discovery.domain.request_form import request_digest
from utk_curio.backend.app.discovery.infrastructure import storage, tile_store
from utk_curio.backend.app.execution import tile_calls
from utk_curio.backend.app.execution.tile_words import Photo
from utk_curio.backend.tests._support.left_out_files import FakeGitHub, write_record
from utk_curio.backend.tests._support.tile_service import StandIn, ship
from utk_curio.backend.tests._support.tile_sources import COUNTY, HARBOR
from utk_curio.common.tile_grid import Tile, tile_at

#: The photos every rule of a run is tested on, by name: one has the numbers of
#: a photo Curio ships, and the other shares none of them.
PHOTOS = {"county": COUNTY, "harbor": HARBOR}


# -- the photo ----------------------------------------------------------------


def a_catalog(monkeypatch, root: Path, *manifests: dict) -> list[str]:
    """The Discovery Catalog holds the sources *manifests*, written below
    *root*, and no other; their folders' names, by which they are found."""
    names = [f"{manifest['id']}@{manifest['compatibility']['major']}" for manifest in manifests]
    for name, manifest in zip(names, manifests):
        (root / name).mkdir(parents=True, exist_ok=True)
        (root / name / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv(storage.ENV_ROOT, str(root))
    return names


def key_of(user) -> str:
    """The name of *user*'s store."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(user)


def add_photo(user, source: str, resource: str = "photo") -> dict:
    """The photo *resource* of the source in the folder *source*, added to
    *user*'s Data Catalog as the Discovery Catalog adds it: the dataset."""
    from utk_curio.backend.app.discovery.service import DiscoveryService

    service = DiscoveryService(key_of(user), user=user)
    return service._service_acquire.acquire(DiscoveryCatalog().get_manifest(source), resource)["dataset"]


def share(monkeypatch, root: Path, photo: dict, dataset_id: str = "data.example.photo") -> str:
    """The dataset *photo* as a shipped example's is: in the Data Catalog every
    account reads, which holds nothing else and is made at *root*. Its id there,
    *dataset_id*."""
    folder = root / f"{dataset_id}@1"
    shutil.copytree(Path(photo["path"]).parents[1], folder)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    (folder / "manifest.json").write_text(json.dumps({**manifest, "id": dataset_id}), encoding="utf-8")
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(root))
    return dataset_id


def digest_of(source: str, resource: str = "photo") -> str:
    """The name of the folder the server keeps the photo's tiles in."""
    manifest = DiscoveryCatalog().get_manifest(source)
    return request_digest(manifest.provider.base_url, manifest.resource(resource).request)


def photo_of(source: str, resource: str = "photo") -> Photo:
    """The photo as a run's messages tell of it."""
    return Photo.of(DiscoveryCatalog().get_manifest(source), resource)


def tiles_of(source: str, count: int = 4, resource: str = "photo") -> list[Tile]:
    """So many tiles of the photo, at most 32, at the zoom nodes read it at:
    four to a row, from its middle southward."""
    photo = photo_of(source, resource).tile
    west, south, east, north = photo.bounds
    middle = tile_at((west + east) / 2, (south + north) / 2, photo.zoom)
    column, row = middle.x - middle.x % 4, middle.y - middle.y % 4
    return [Tile(middle.z, column + east, row + south) for south in range(8) for east in range(4)][:count]


def a_pip_install(monkeypatch, source: str, tiles: list[Tile]) -> FakeGitHub:
    """Curio as pip installs it when *tiles* of the photo of *source*, a source of
    :func:`a_catalog`'s, come with it: the package holds no zip of them, and the
    GitHub that has it is this one."""
    folder = storage.source_dir(source)
    zipped = ship(folder, digest_of(source), tiles)
    contents = {f"discovery/{source}/tiles/{zipped.name}": zipped.read_bytes()}
    shutil.rmtree(zipped.parent)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    (folder / "manifest.json").write_text(json.dumps({**manifest, "downloadOnFirstUse": ["tiles"]}), encoding="utf-8")
    package = folder.parents[1]
    record = write_record(package / "record.json", contents, contents=contents)
    monkeypatch.setattr(left_out_files, "SHIPPED_ROOT", package)
    monkeypatch.setattr(left_out_files, "RECORD_PATH", record)
    return FakeGitHub(contents=contents).serve(monkeypatch)


# -- a run of it --------------------------------------------------------------


def code_of(photo: str, tiles: list[Tile], **more) -> str:
    """The code of a node that loads *tiles*, with the arguments *more*, of the
    photo in the dataset *photo*, or of the one *photo* names, such as
    ``input_0``."""
    named = photo if photo.isidentifier() else f"curio_load_collection({json.dumps(photo)})"
    arguments = [named, f"tiles={json.dumps([tile.tile_id for tile in tiles])}"]
    return f"return curio_load_tiles({', '.join(arguments + [f'{name}={value!r}' for name, value in more.items()])})"


def as_played(code: str) -> str:
    """*code* as a Play posts it (``playIndent`` in ``PythonInterpreter.ts``)."""
    return "".join(f"    {line}\n" for line in code.split("\n"))


def asked_for(
    code: str, dataset: str, digest: str, tiles: list[Tile], *, without: tuple[Tile, ...] = (), ext: str = "jpg",
) -> dict:
    """What a run's request holds for the one call in *code*, when each of its
    *tiles* came as a JPEG, or with the ending *ext*, but those *without* a
    picture."""
    [call] = tile_calls.calls_in(as_played(code))
    here = [[tile.tile_id, None if tile in without else ext] for tile in tiles]
    return {dataset: {"store": digest, "calls": {call.key: here}}}


def names_of(tiles: list[Tile]) -> list[str]:
    """The names of the files the server has of *tiles*, which are JPEGs."""
    return sorted(f"{tile.file_id}.jpg" for tile in tiles)


def stored(digest: str) -> list[str]:
    """The files the server has of the photo whose tiles are in the folder
    *digest*, by name."""
    return sorted(path.name for path in (tile_store.root() / digest).rglob("*") if path.is_file())


def held_by(user) -> int:
    """The bytes of the files *user*'s collections and photos hold for the
    account."""
    return cache_collection.used_bytes(key_of(user))


# -- what a run asks ----------------------------------------------------------


@contextmanager
def a_service(monkeypatch):
    """The stand-in, in place of every map tile service, asked by a queue that
    knows of no run, day or pause from before; nor does it after."""
    stand_in = StandIn()
    monkeypatch.setattr(tile_home, "fetch", stand_in)
    source_tiles.forget()
    try:
        yield stand_in
    finally:
        stand_in.may_answer.set()
        source_tiles.forget()


class Calls:
    """The calls runs make to the queue, each passed on to it: *made*, what each
    was, in order, and *askers*, whom each run was begun for. *after* gets each
    call's name and answer before the run does."""

    def __init__(self, monkeypatch) -> None:
        self.made: list[str] = []
        self.askers: list[Asker] = []
        self.after = lambda _call, _answer: None
        for name in ("begin", "ask", "end"):
            monkeypatch.setattr(source_tiles, name, self._passed_on(name, getattr(source_tiles, name)))

    def _passed_on(self, name: str, call):
        def passed_on(*asked):
            self.made.append(name)
            if name == "begin":
                self.askers.append(asked[1])
            answer = call(*asked)
            self.after(name, answer)
            return answer

        return passed_on


class Sandbox:
    """The sandbox as a node's run meets it: it keeps each run's request, in
    order (*runs*), and answers as one whose node returned a table, the first
    ``made-1``. *rows* are the first rows of the outputs it stores, by name; it
    gives no row of any other, nor of one a run made that the session it is
    asked under may not read. *read* are those it was asked for one of."""

    def __init__(self) -> None:
        self.runs: list[dict] = []
        self.rows: dict[str, dict] = {}
        self.read: list[str] = []
        #: The session each output was made in, by the output's name.
        self._made: dict[str, str] = {}
        self._lock = threading.Lock()

    def __call__(self, _method: str, path: str, **asked) -> requests.Response:
        with self._lock:
            if path == "/output-match":
                return self._first_row(asked["params"]["fileName"], asked["params"]["sessionId"])
            body = json.loads(asked["data"])
            if path in ("/exec", "/execJs"):
                return answered(self._ran(body))
            assert path.startswith("/artifact-sessions/"), f"the run asked the sandbox for {path}"
            return answered({"forgotten": 0, "sessions": {
                session: {"bytes": 10, "ids": [made for made, by in self._made.items() if by == session]}
                for session in body["sessionIds"]
            }})

    def _ran(self, body: dict) -> dict:
        """What a node's run answers, its request kept."""
        self.runs.append(body)
        made = f"made-{len(self.runs)}"
        self._made[made] = body["session_id"]
        return {"stdout": [], "stderr": "", "output": {"path": made, "dataType": "dataframe"}}

    def ran_by_the_runner(self, path: str, payload: dict) -> dict:
        """The same, for the runner of an agent's Run node and of a Solve, which
        posts a node's run by itself (``runner._http_exec``)."""
        return self("POST", path, data=json.dumps(payload)).json()

    def _first_row(self, name: str, session: str | None) -> requests.Response:
        from utk_curio.sandbox.util.parsers import session_may_read

        self.read.append(name)
        if name not in self.rows or not session_may_read(self._made.get(name), session):
            return answered({"error": "not-a-table", "message": f"{name} is no table."}, 422)
        return answered({"count": 1, "row": 0, "cells": self.rows[name]})

    def takes_the_place(self, monkeypatch) -> Sandbox:
        """This, in place of the sandbox for whatever a run asks it."""
        from utk_curio.backend.app.execution import node_exec, runner
        from utk_curio.backend.app.projects import output_reads
        from utk_curio.backend.app.runs import kept

        for module in (node_exec, output_reads, kept):
            monkeypatch.setattr(module, "sandbox_request", self)
        monkeypatch.setattr(runner, "_http_exec", self.ran_by_the_runner)
        return self


def answered(body: dict, status: int = 200) -> requests.Response:
    """An answer of the sandbox, read whole or a part at a time."""
    answer = requests.Response()
    answer.status_code = status
    answer._content = json.dumps(body).encode()
    answer._content_consumed = True
    return answer


def row_of(photo: dict) -> dict:
    """The one row of the dataset *photo*, as the sandbox reads it in the
    output of a node that hands on what ``curio_load_collection`` gave it."""
    from utk_curio.sandbox.util.collections import make_collection_helpers

    loaders = make_collection_helpers(lambda _id: photo["path"], {photo["id"]: {"kind": "rasters"}}, None)
    [row] = loaders["curio_load_collection"](photo["id"]).to_dict("records")
    return json.loads(json.dumps(row, default=str))


__all__ = [
    "Calls", "PHOTOS", "Sandbox", "a_catalog", "a_pip_install", "a_service", "add_photo", "answered", "as_played",
    "asked_for", "code_of", "digest_of", "held_by", "key_of", "names_of", "photo_of", "row_of", "share", "stored",
    "tiles_of",
]
