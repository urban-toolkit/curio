"""The sandbox as the tests of the backend's map tiles meet it
(``projects/map_tiles.py``), and what those tests share.

:class:`Sandbox` stands in for the sandbox's two map tile routes
(``sandbox/app/map_tiles.py``) behind the HTTP session of
``execution/sandbox_client.py``. It decides by itself what an opening reads,
as the sandbox does: an output is found by its saved file, or by its name in
the session that made it, and is not there for anyone else. A table of raster
files answers the ids of its collections before any of them is named to it,
and refuses one it is not given. For a test that asks, it also tells which
rasters of other outputs an output names (:func:`tells_what_outputs_name`).
Every opening and every tile it is asked is kept, for a test to say what
reached it and what did not.
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pyarrow
from pyarrow import parquet

from utk_curio.backend.tests._support.result_copies import copied_by_name
from utk_curio.common import map_tiles as grid
from utk_curio.common.kept_sessions import SESSION_HEADER

REPO = Path(__file__).resolve().parents[4]

#: The header a read names its account in, then the owners it reads for.
ACCOUNT_HEADER = "X-Curio-Account"

#: What an opening's body holds, all of it, every time.
OPENING_FIELDS = {"fileName", "part", "savedPath", "collections", "indexes", "opensAs", "visitor", "address"}

#: The box of every source the stand-in opens, that of the tile
#: 14/4200/6088, and its first and last zoom.
BOUNDS = [-9764371.74, 5143906.26, -9761925.76, 5146352.24]
DEGREES = [-87.714844, 41.885921, -87.692871, 41.902277]
ZOOMS = (3, 15)

#: A tile that shows a source, and four that show nothing of it: one beside
#: it, one before its first zoom, one past its last, and one no grid has.
INSIDE = (14, 4200, 6088)
OUTSIDE = {"beside it": (14, 4300, 6088), "before its zooms": (2, 1, 1),
           "past its zooms": (16, 16802, 24354), "on no grid": (3, 8, 2)}

#: The sandbox's words, as ``sandbox/app/map_tiles.py`` has them.
NOT_THERE = "it is not there any more; run the node that makes it again"
NOT_OPEN = "it is not open here any more; ask for its map tiles again"


@dataclass
class Output:
    """A raster a node returned, or, with *collections*, a table of the files
    of the raster collections it names. *one_file* is false for a raster that
    reads other files than its own, as a VRT does; *state* is ``ready`` or
    ``preparing``; *refusal*, ``(status, code, words)``, is what opening it
    answers instead. *rasters* are the rasters of other outputs it names, each
    ``(output, part)``, as what an Autark node hands on does
    (:func:`tells_what_outputs_name`)."""

    name: str
    collections: tuple = ()
    one_file: bool = True
    state: str = "ready"
    refusal: Optional[tuple] = None
    rasters: tuple = ()


class Reply:
    """A reply of the sandbox, as ``requests`` hands one on."""

    def __init__(self, status: int, payload=None, *, content: bytes = b"", kind: str = "application/json"):
        self.status_code = status
        self.ok = status < 400
        self.headers = {"Content-Type": kind}
        self.content = json.dumps(payload).encode("utf-8") if payload is not None else content

    def json(self):
        return json.loads(self.content)

    def iter_content(self, chunk_size=1):
        yield self.content

    def close(self):
        pass


def refused(status: int, code: str, words: str) -> Reply:
    return Reply(status, {"error": code, "message": words})


class Sandbox:
    """The stand-in. *made* and *saved* are what it holds: each output by its
    session and its name, and each by its saved file. *openings* and *tiles*
    are what its map tile routes were asked, and *reads* what any other was.
    *answers*, when it holds any, are given to the next map tile requests in
    place of its own: a :class:`Reply`, or an error to raise."""

    def __init__(self):
        self.made: dict = {}
        self.saved: dict = {}
        self.openings: list = []
        self.tiles: list = []
        self.reads: list = []
        self.answers: list = []
        self._sources: dict = {}

    def post(self, url, timeout=None, **asked):
        if url.endswith("/artifact-sessions/copy"):
            return self._copied(asked["data"])
        if not url.endswith("/map-tiles/open"):
            return self._another_read(url, asked)
        headers = dict(asked.get("headers") or {})
        body = asked["json"]
        self.openings.append(SimpleNamespace(
            url=url, headers=headers, session=headers.get(SESSION_HEADER), account=headers.get(ACCOUNT_HEADER),
            timeout=timeout, **body,
        ))
        assert set(body) == OPENING_FIELDS, f"an opening of another shape: {sorted(body)}"
        return self._next() or self._opened(self.openings[-1])

    def get(self, url, timeout=None, **asked):
        if not url.endswith("/map-tiles/tile"):
            return self._another_read(url, asked)
        headers = dict(asked.get("headers") or {})
        self.tiles.append(SimpleNamespace(
            url=url, headers=headers, timeout=timeout, key=headers.get(grid.KEY_HEADER),
            address=headers.get(grid.ADDRESS_HEADER), visitor=headers.get(grid.VISITOR_HEADER),
            place=tuple(asked["params"][axis] for axis in "zxy"),
        ))
        source = self._sources.get(self.tiles[-1].key)
        return self._next() or (
            refused(404, "not-found", NOT_OPEN) if source is None
            else Reply(200, content=picture(source), kind=grid.TILE_TYPE)
        )

    def _another_read(self, url, asked) -> Reply:
        headers = dict(asked.get("headers") or {})
        self.reads.append(SimpleNamespace(
            url=url, session=headers.get(SESSION_HEADER), account=headers.get(ACCOUNT_HEADER),
            params=dict(asked.get("params") or {}),
        ))
        if url.endswith("/artifacts/wraps"):
            params, session = self.reads[-1].params, self.reads[-1].session
            output = self._held(params.get("savedPath"), session, params["fileName"])
            return Reply(200, {"wraps": [], "rasters": list(output.rasters) if output is not None else []})
        return refused(404, "not-found", "not one of the map tiles' routes")

    def _copied(self, data) -> Reply:
        """Each output a copy of a dataflow asks for (``runs/kept.copy_sessions``),
        held under the session of the copy too."""
        for copy in json.loads(data)["copies"]:
            self.made.update({(copy["to"], name): self.made[(copy["session"], name)] for name in copy["ids"]})
        return Reply(200, copied_by_name(data))

    def _held(self, saved_path, session, file_name) -> Optional[Output]:
        """The output a read finds: by its saved file, or by its name in the
        session that made it."""
        return self.saved.get(saved_path) or self.made.get((session, file_name))

    def _next(self) -> Optional[Reply]:
        if not self.answers:
            return None
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def _opened(self, opening) -> Reply:
        output = self._held(opening.savedPath, opening.session, opening.fileName)
        if output is None:
            return refused(404, "not-found", NOT_THERE)
        if output.refusal is not None:
            return refused(*output.refusal)
        if output.collections and opening.collections is None:
            return Reply(200, {"state": "collections", "collections": list(output.collections)})
        for dataset_id in output.collections:
            if dataset_id not in opening.collections or dataset_id not in opening.indexes:
                words = f"its collection '{dataset_id}' is not available in this environment"
                return refused(422, "not-available", words)
        key = hashlib.sha256(json.dumps([output.name, opening.opensAs]).encode("utf-8")).hexdigest()
        if output.state == "preparing":
            return Reply(202, {"state": "preparing", "key": key})
        self._sources[key] = output.name
        return Reply(200, {
            "state": "ready", "key": key, "bounds": BOUNDS, "degrees": DEGREES, "minZoom": ZOOMS[0],
            "maxZoom": ZOOMS[1], "tileSize": grid.TILE_SIZE, "credit": None if output.collections else "A city, 2024",
            "collections": list(output.collections), "oneFile": output.one_file and not output.collections,
        })


def picture(name: str) -> bytes:
    """The stand-in's tile of the output *name*, which says whose it is."""
    return b"RIFF" + f"a tile of {name}".encode("utf-8")


def stand_in(monkeypatch) -> Sandbox:
    """A :class:`Sandbox` in place of the real one, with nothing remembered of
    the links and the requests of an earlier test."""
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.backend.app.projects import map_tiles

    sandbox = Sandbox()
    monkeypatch.setattr(sandbox_client, "_sandbox_session", sandbox)
    monkeypatch.setattr(map_tiles, "_CHECKS", map_tiles.Checks())
    map_tiles._BUDGET.reset()
    return sandbox


def tells_what_outputs_name(monkeypatch, sandbox: Sandbox) -> None:
    """Have *sandbox* answer which rasters of other outputs an output names
    (``Output.rasters``) too, asked over HTTP, as a backend that does not own
    the store asks it (``datasets/infrastructure/sandbox_artifacts.py``)."""
    from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts
    from utk_curio.sandbox.util import db as store

    monkeypatch.setattr(store, "_writer_process", False)
    monkeypatch.setattr(sandbox_artifacts, "_session", sandbox)


class Clock:
    """The clock the links' checks are remembered by and their requests
    counted by, which stands still until a test moves it."""

    def __init__(self, monkeypatch):
        from utk_curio.backend.app.projects import map_tiles

        self.now = 1000.0
        monkeypatch.setattr(map_tiles, "_clock", lambda: self.now)


# ---------------------------------------------------------------------------
# What a page asks
# ---------------------------------------------------------------------------

def auth(token: Optional[str]) -> dict:
    signed_in = {"Authorization": f"Bearer {token}"} if token else {}
    return {"Content-Type": "application/json", **signed_in}


def ask(client, route: str, file_name: str, *, token: Optional[str] = None, part=None, named_by=None, headers=None):
    """The answer of the link route *route* for the output *file_name*, which
    the output *named_by* named, when it is a raster an Autark node handed on."""
    body = {"fileName": file_name, "part": part, **({} if named_by is None else {"namedBy": named_by})}
    return client.post(route, data=json.dumps(body), headers={**auth(token), **(headers or {})})


def link(client, route: str, file_name: str, **asked) -> dict:
    """The link the route *route* gives for the output *file_name*."""
    answer = ask(client, route, file_name, **asked)
    assert answer.status_code == 200, answer.get_data(as_text=True)
    return answer.get_json()


def tile_url(template: str, place: tuple = INSIDE) -> str:
    """The URL a map asks the tile *place* by, the way it fills a template."""
    for axis, number in zip("zxy", place):
        assert f"{{{axis}}}" in template, template
        template = template.replace(f"{{{axis}}}", str(number))
    return template


def token_of(template: str) -> str:
    return template.split("?t=", 1)[1]


def said_by(template: str) -> dict:
    """What the token in *template* says to whoever holds the link, read with
    no key."""
    from itsdangerous import URLSafeTimedSerializer

    _signed, claims = URLSafeTimedSerializer("a key of nobody's").loads_unsafe(token_of(template))
    assert isinstance(claims, dict), template
    return claims


# ---------------------------------------------------------------------------
# Accounts, dataflows and what they hold
# ---------------------------------------------------------------------------

def account(db, name: str) -> tuple:
    """``(user, token)`` of a new account, signed in."""
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=name, name=name.title(), email=f"{name}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=f"{name}-token"))
    db.session.commit()
    return user, f"{name}-token"


def dataflow(client, token: str, *, pinned: bool = True, name: str = "Imagery") -> str:
    """A dataflow of *token*'s account: the node ``scenes`` feeds ``map``, a
    card of its dashboard when *pinned*, and ``aside`` feeds nothing."""
    code = "curio.builtin/python-computation"
    created = client.post("/api/projects", headers=auth(token), data=json.dumps({
        "name": name, "outputs": [], "spec": {"dataflow": {
            "name": name,
            "nodes": [
                {"id": "scenes", "type": code, "x": 0, "y": 0},
                {"id": "map", "type": "curio.builtin/vis-simple", "x": 300, "y": 0, "dashboardPinned": pinned},
                {"id": "aside", "type": code, "x": 0, "y": 300},
            ],
            "edges": [{"id": "scenes-map", "source": "scenes", "target": "map"}],
        }},
    }))
    assert created.status_code == 201, created.get_data(as_text=True)
    return created.get_json()["id"]


def pin(client, token: str, project_id: str, pinned: bool) -> None:
    """Pin ``map`` to the dashboard of *project_id*, or take it off, as the
    owner's canvas saves it."""
    spec = client.get(f"/api/projects/{project_id}", headers=auth(token)).get_json()["spec"]
    for node in spec["dataflow"]["nodes"]:
        if node["id"] == "map":
            node["dashboardPinned"] = pinned
    saved = client.put(f"/api/projects/{project_id}", data=json.dumps({"spec": spec}), headers=auth(token))
    assert saved.status_code == 200, saved.get_data(as_text=True)


def invite(client, token: str, project_id: str, name: str) -> None:
    invited = client.post(f"/api/projects/{project_id}/editors", data=json.dumps({"username": name}),
                          headers=auth(token))
    assert invited.status_code == 201, invited.get_data(as_text=True)


def store_key(user) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(user)


def save(sandbox: Sandbox, user, project_id: str, output: Output, *, node_id: str = "scenes") -> str:
    """*output* as a run saves it for the node *node_id* of *user*'s dataflow
    *project_id*, beside those saved before, its file read by *sandbox*; the
    name the dataflow gives it."""
    from utk_curio.backend.app.datasets.install.installer import install_computed_file_for_node
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.schemas import OutputRef

    file_name = f"17000000000{len(sandbox.saved):02d}_{output.name}.parquet"
    listed = (storage.read_manifest(store_key(user), project_id) or {}).get("outputs") or []
    table = io.BytesIO()
    parquet.write_table(pyarrow.table({"row": [1]}), table)
    kept = install_computed_file_for_node(
        store_key(user), table.getvalue(), file_name, "parquet", node_id=node_id, dataflow_id=project_id,
    )
    storage.write_manifest(store_key(user), project_id, 1, [
        *(OutputRef(node_id=entry["node_id"], filename=entry["filename"], data_type="dataframe") for entry in listed),
        OutputRef(node_id=node_id, filename=file_name, data_type="dataframe"),
    ])
    sandbox.saved[str(kept.dest / kept.manifest.data_file)] = output
    return file_name


def keep(
    sandbox: Sandbox, project_id: str, output: Output, *, node_id: str = "scenes", made_by: str = "viewer",
    private_to: Optional[str] = None, days: int = 0,
) -> str:
    """*output* as a run kept it *days* ago (``runs/kept.py``) for the node
    *node_id* of *project_id*: a dashboard viewer's for every page, or, with
    *private_to*, for whom that names alone; the session it was made in."""
    from datetime import timedelta

    from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
    from utk_curio.backend.extensions import db
    from utk_curio.common.kept_sessions import new_session_id

    session, made = new_session_id(), naive_utc_now() - timedelta(days=days)
    db.session.add(KeptStepOutput(
        project_id=project_id, node_id=node_id, step_key=uuid.uuid4().hex * 2, session_id=session,
        output=json.dumps({"path": output.name, "dataType": "dataframe"}), output_path=output.name,
        artifact_ids=json.dumps([output.name]), size_bytes=100, private_to=private_to,
        made_by=made_by, created_at=made, used_at=made,
    ))
    db.session.commit()
    sandbox.made[(session, output.name)] = output
    return session


def raster_collection(user, tmp_path, monkeypatch) -> dict:
    """A raster collection added to *user*'s Data Catalog as the Discovery
    Catalog adds one, its index the shipped orthophotos' and its source the
    committed one; the catalog's item. No other account finds it."""
    from utk_curio.backend.app.datasets.service import DatasetCatalogService
    from utk_curio.backend.app.discovery.infrastructure import storage as discovery_storage

    monkeypatch.setenv(discovery_storage.ENV_ROOT, str(REPO / "discovery"))
    shipped = REPO / "datasets" / "data.curio.storage-orthos@1"
    manifest = json.loads((shipped / "manifest.json").read_text(encoding="utf-8"))
    staged = Path(tmp_path) / f"index-{uuid.uuid4().hex}.parquet"
    shutil.copyfile(shipped / "data" / "index.parquet", staged)
    return DatasetCatalogService(user)._mutations._install_imported_path(
        staged, "index.parquet", "collection", title=manifest["name"], discovery_source=manifest["discoverySource"],
        row_count=manifest["rowCount"], collection=manifest["collection"],
    )


def add_to_dataflow(client, token: str, project_id: str, item: dict) -> None:
    """The owner's Add to project of the collection *item*."""
    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=json.dumps({"datasetId": item["id"]}),
                        headers=auth(token))
    assert added.status_code == 200, added.get_data(as_text=True)
