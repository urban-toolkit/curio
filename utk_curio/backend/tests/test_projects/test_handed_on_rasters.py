"""A Python node's raster on a dashboard's map, through an Autark node that
computes (``projects/handed_on_rasters.py``).

``scenes``, a Python node, returned a table, a raster of the ground, and the
same raster 7 higher in every cell. ``blend``, an Autark node, stored what it
hands on as the canvas does (``adapters/node/autkHandOn.ts``): a layer of its
own, and the rasters by the output they were read from and their part there.
``map``, a card of the dashboard, reads ``blend``, and its page asks for a
raster by its output, its part and the output that names it, ``namedBy``.
No card reads ``scenes``, whose output the dataflow saved and no run kept.

The outputs are in the store and in the dataflow's saved datasets, and the
sandbox's own routes answer the backend here
(``sandbox_reads.every_call_answered_here``). The tests of the same raster as
map tiles (``projects/map_tiles.py``), and of the run of the dashboard that
makes one that is gone again (``runs/viewer.py``), have the stand-in of
``_support/map_tiles.py`` for the sandbox instead, and nothing in the store.
"""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import requests

from utk_curio.backend import config
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.projects import visitor_copies
from utk_curio.backend.app.runs import kept
from utk_curio.backend.tests._support import map_tiles as tiles
from utk_curio.backend.tests._support import sandbox_reads
from utk_curio.backend.tests.test_projects.test_guest_copy_leaks import (  # noqa: F401 - app is a fixture
    VISITOR_A,
    VISITOR_B,
    app,
)
from utk_curio.backend.tests.test_projects.test_map_tiles_guests import guest  # noqa: F401 - a fixture
from utk_curio.common.kept_sessions import is_kept_session

RUN_TOKEN = "X-Curio-Run-Token"

PYTHON, AUTARK = "curio.builtin/python-computation", "curio.builtin/autk-grammar"
COMPUTE = json.dumps({"compute": [{
    "dataRef": "input_0", "attributes": {"v": "properties.n"}, "outputColumnName": "doubled",
    "wgslFunction": ["return v * 2.0;"],
}]})
MAP = json.dumps({"map": {"layerRefs": [{"dataRef": "input_1", "getFnv": "band_1"}]}})

NODES = [
    {"id": "scenes", "type": PYTHON, "content": "return input_0", "x": 0, "y": 0},
    {"id": "blend", "type": AUTARK, "content": COMPUTE, "x": 300, "y": 0},
    {"id": "map", "type": AUTARK, "content": MAP, "x": 600, "y": 0, "dashboardPinned": True},
    {"id": "aside", "type": PYTHON, "content": "return input_0", "x": 0, "y": 300},
]

#: The GeoTIFF the sandbox's raster tests read: 40 x 30 cells in EPSG:32616.
RASTER = Path(__file__).resolve().parents[1] / "test_frontend" / "data" / "autark_raster_utm16n.tif"

#: The layer of its own that ``blend`` hands on.
LAYER = {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": []}, "layerName": "input_0"}

NO_CARD = (404, "not-found", "no card of this dashboard reads it")
UNPLUGGED = (404, "closed", "the node that made it no longer feeds this map")
NEEDS_A_KEY = (404, "closed", "the node that makes it needs a key")
GONE = (404, "gone", "this dataflow no longer has it; the node that makes it has to run again")
UNANSWERED = (503, "unavailable", "it cannot be read now; try again in a moment")
#: The sandbox's words for what map tiles cannot draw (``sandbox/reads/map_tiles.py``).
NOT_A_RASTER = (422, "not-a-raster", "it is neither a raster nor the rows of a raster collection")


@pytest.fixture(autouse=True)
def _sandbox_routes_take_no_secret(monkeypatch):
    """The sandbox's routes want the shared secret when one is configured, as
    in CI's container; its own suite clears it the same way."""
    monkeypatch.delenv("CURIO_SANDBOX_TOKEN", raising=False)


@pytest.fixture()
def alice(user_and_token):
    return user_and_token


# ---------------------------------------------------------------------------
# What the nodes made
# ---------------------------------------------------------------------------

def _name() -> str:
    """A name as the store gives an output, that no output has."""
    return f"1700000000000_{uuid.uuid4().hex[:8]}"


def _returned(tmp_path, node_id: str, session: str, name=None) -> str:
    """The name of what the Python node *node_id* returned in *session*: a
    table, the ground, and the ground 7 higher."""
    import pandas as pd
    import rasterio

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    ground, higher = tmp_path / "ground.tif", tmp_path / "higher.tif"
    if not higher.exists():
        shutil.copyfile(RASTER, ground)
        with rasterio.open(ground) as low, rasterio.open(higher, "w", **low.profile) as high:
            high.write(low.read() + 7)
    with rasterio.open(ground) as low, rasterio.open(higher) as high:
        value = (pd.DataFrame({"n": [1, 2]}), low, high)
        return save_to_duckdb(value, node_id=node_id, session_id=session, art_id=name)


def _by_name(output: str, part=None) -> dict:
    """The raster *part* of the output *output*, or that output itself, as an
    Autark node hands it on. No read opens the path."""
    named = {"dataType": "raster", "data": "/srv/curio/data/a.tif", "artifact": output, "layerName": "input_1"}
    return named if part is None else {**named, "part": part}


def _layers(*rasters: dict) -> dict:
    return {"dataType": "outputs", "data": [LAYER, *rasters]}


def _handed_on(value: dict, node_id: str, session: str, name=None) -> str:
    """The name of *value*, what the Autark node *node_id* handed on in *session*."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(value, node_id=node_id, session_id=session, art_id=name)


def _kept(project_id: str, node_id: str, name=None, **fields) -> tuple:
    """The name and the session of an output a run kept for *node_id*
    (``tiles.keep``), which the test then stores under them."""
    name = name or _name()
    return name, tiles.keep(tiles.Sandbox(), project_id, tiles.Output(name), node_id=node_id, **fields)


def _forget(session: str) -> None:
    """Take what *session* made out of the store, which leaves what the
    dataflow saved."""
    from utk_curio.sandbox.util.parsers import forget_session_artifacts

    assert forget_session_artifacts([session])


# ---------------------------------------------------------------------------
# The dataflow, and what its page asks
# ---------------------------------------------------------------------------

def _edges(*pairs) -> list:
    return [{"id": f"{source}-{target}", "source": source, "target": target} for source, target in pairs]


def _created(client, token: str, name: str, outputs=()) -> str:
    """The id of a new dataflow of the account *token* signs in to, with the
    nodes above, which saved *outputs*."""
    created = client.post("/api/projects", headers=tiles.auth(token), data=json.dumps({
        "name": name, "outputs": list(outputs),
        "spec": {"dataflow": {"name": name, "nodes": NODES, "edges": _edges(("scenes", "blend"), ("blend", "map"))}},
    }))
    assert created.status_code == 201, created.get_data(as_text=True)
    assert created.get_json()["dataset_install_warnings"] == []
    return created.get_json()["id"]


def _flow(client, token: str, scenes: str, *rasters: dict, blend=None, aside=None, name="Layers"):
    """A dataflow of the account *token* signs in to: its id, and the names of
    the outputs it saved. ``scenes`` saved *scenes*, and ``blend`` its layer
    with *rasters* (:func:`_by_name`), or *blend* instead when given; *aside*,
    ``(name, data type)``, is what ``aside`` saved, if anything."""
    saved = {"scenes": (scenes, "outputs"), "blend": (_handed_on(blend or _layers(*rasters), "blend", token), "dict")}
    if aside:
        saved["aside"] = aside
    project_id = _created(client, token, name, [
        {"node_id": node_id, "filename": output, "data_type": kind} for node_id, (output, kind) in saved.items()
    ])
    return SimpleNamespace(id=project_id, **{node_id: output for node_id, (output, _) in saved.items()})


def _rewire(client, token: str, flow, *pairs, add=()) -> None:
    """Save *flow* with the nodes *add* beside its own, and the edges *pairs*
    in place of its own, as the owner's canvas saves it."""
    spec = client.get(f"/api/projects/{flow.id}", headers=tiles.auth(token)).get_json()["spec"]
    spec["dataflow"]["nodes"] += add
    spec["dataflow"]["edges"] = _edges(*pairs)
    saved = client.put(f"/api/projects/{flow.id}", data=json.dumps({"spec": spec}), headers=tiles.auth(token))
    assert saved.status_code == 200, saved.get_data(as_text=True)


def _raster(client, flow, file_name: str, part=None, *, named_by=None, token=None, follows=None):
    """What the dashboard of *flow* answers its page, signed in with *token*
    if anyone is and following a run with *follows* if any, which asks for the
    raster *part* of *file_name*, named by *named_by*: ``blend``'s saved
    output when not given, no output when empty."""
    asked = {"fileName": file_name, "namedBy": flow.blend if named_by is None else named_by}
    if part is not None:
        asked["part"] = part
    return client.get(
        f"/api/projects/{flow.id}/dashboard/outputs/raster", query_string=asked,
        headers={**tiles.auth(token), **({RUN_TOKEN: follows} if follows else {})},
    )


def _above_ground(answer) -> float:
    """How far above the ground the raster *answer* holds is, the same in
    every cell: 0 for the ground, 7 for the higher one."""
    import rasterio
    from rasterio.io import MemoryFile

    assert answer.status_code == 200, answer.get_data(as_text=True)
    with rasterio.open(RASTER) as ground, MemoryFile(answer.get_data()) as memory, memory.open() as served:
        assert (served.width, served.height, served.crs) == (ground.width, ground.height, ground.crs)
        above = np.unique(np.round(served.read(1) - ground.read(1), 3))
    assert above.size == 1, above
    return float(above[0])


def _refusal(answer) -> tuple:
    said = answer.get_json()
    assert set(said) == {"error", "message"}, said
    return answer.status_code, said["error"], said["message"]


def _rasters_read(asked: list) -> list:
    """The requests among *asked*, what the backend asked the sandbox, that
    read a raster."""
    return [read for read in asked if read.path == "/raster"]


# ---------------------------------------------------------------------------
# What a map gets
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("signed_in", [False, True], ids=["with-no-sign-in", "signed-in-to-another-account"])
@pytest.mark.parametrize("stored", [True, False], ids=["in-the-store", "saved-files-alone"])
def test_a_visitors_map_gets_each_raster_by_the_output_that_names_it(
    client, db, alice, tmp_path, monkeypatch, stored, signed_in,
):
    """``blend`` hands on the tuple's second raster before its first, so a
    raster's place among the layers is not its part of the tuple: each part
    gives its own cells. Each is read as the dashboard's other saved outputs
    are, for the owner's account and under a session of its own, whether the
    store still holds what ran or the saved files alone are left."""
    user, token = alice
    scenes = _returned(tmp_path, "scenes", token)
    flow = _flow(client, token, scenes, _by_name(scenes, 2), _by_name(scenes, 1))
    if not stored:
        _forget(token)
    visitor = tiles.account(db, "carol")[1] if signed_in else None
    asked = sandbox_reads.every_call_answered_here(monkeypatch)

    assert _above_ground(_raster(client, flow, scenes, 1, token=visitor)) == 0
    assert _above_ground(_raster(client, flow, scenes, 2, token=visitor)) == 7

    reads = _rasters_read(asked)
    assert [(read.params["fileName"], read.params["part"]) for read in reads] == [(scenes, "1"), (scenes, "2")]
    assert {read.account for read in reads} == {tiles.store_key(user)}
    sessions = {read.session for read in reads}
    assert len(sessions) == 2 and not sessions & {None, token, visitor}, sessions
    assert not any(is_kept_session(session) for session in sessions), sessions


def test_a_raster_handed_on_alone_draws(client, alice, tmp_path, monkeypatch):
    """An Autark node stores one layer alone with no wrapper around it."""
    token = alice[1]
    scenes = _returned(tmp_path, "scenes", token)
    flow = _flow(client, token, scenes, blend=_by_name(scenes, 2))
    sandbox_reads.every_call_answered_here(monkeypatch)

    assert _above_ground(_raster(client, flow, scenes, 2)) == 7


def test_the_page_holds_the_cards_output_and_nothing_in_the_rasters_place(client, alice, tmp_path, monkeypatch):
    """No output of ``scenes``, none of its cells, and no refusal of a part
    of ``blend``'s output, which holds no raster itself."""
    token = alice[1]
    scenes = _returned(tmp_path, "scenes", token)
    flow = _flow(client, token, scenes, _by_name(scenes, 2), _by_name(scenes, 1))
    asked = sandbox_reads.every_call_answered_here(monkeypatch)

    answer = client.get(f"/api/projects/{flow.id}/dashboard")

    assert answer.status_code == 200, answer.get_data(as_text=True)
    page = answer.get_json()
    assert page["rasters"] == []
    assert list(page["outputs"]) == [ref["filename"] for ref in page["outputRefs"]] == [flow.blend]
    assert _rasters_read(asked) == []


# ---------------------------------------------------------------------------
# Only what a card's output names
# ---------------------------------------------------------------------------

def test_a_raster_is_found_by_an_output_a_card_reads_that_names_it_and_by_no_other(
    client, alice, tmp_path, monkeypatch,
):
    """An output no card reads finds none, though it names the raster, nor
    does the raster's own, one that is not there, or none at all. A card's
    output finds no part and no output it does not name. Nothing is read of
    what is not found."""
    token = alice[1]
    scenes = _returned(tmp_path, "scenes", token)
    aside = _handed_on(_layers(_by_name(scenes, 1)), "aside", token)
    flow = _flow(client, token, scenes, _by_name(scenes, 1), aside=(aside, "dict"))
    asked = sandbox_reads.every_call_answered_here(monkeypatch)

    assert _above_ground(_raster(client, flow, scenes, 1)) == 0
    for named_by in (aside, scenes, _name()):
        assert _refusal(_raster(client, flow, scenes, 1, named_by=named_by)) == NO_CARD, named_by
    for file_name, part in ((scenes, 2), (scenes, None), (scenes, "one"), (flow.blend, 1), (aside, 1)):
        assert _refusal(_raster(client, flow, file_name, part)) == NO_CARD, (file_name, part)
    assert _raster(client, flow, scenes, 1, named_by="").status_code == 404
    elsewhere = SimpleNamespace(id="no-such-dataflow", blend=flow.blend)
    assert _refusal(_raster(client, elsewhere, scenes, 1)) == NO_CARD
    assert len(_rasters_read(asked)) == 1


def test_an_output_that_names_more_rasters_than_a_node_hands_on_finds_none(client, alice, tmp_path, monkeypatch):
    token = alice[1]
    scenes = _returned(tmp_path, "scenes", token)
    most = _flow(client, token, scenes, *(_by_name(scenes, part) for part in range(1024)))
    more = _flow(client, token, scenes, *(_by_name(scenes, part) for part in range(1025)), name="More")
    sandbox_reads.every_call_answered_here(monkeypatch)

    assert _above_ground(_raster(client, most, scenes, 1)) == 0
    assert _refusal(_raster(client, more, scenes, 1)) == NO_CARD


def test_a_name_opens_a_raster_and_never_a_table(client, alice, tmp_path, monkeypatch):
    """The table beside the rasters, and the tuple as a whole, are refused by
    the sandbox as no raster, though the card's output names each as one."""
    token = alice[1]
    scenes = _returned(tmp_path, "scenes", token)
    flow = _flow(client, token, scenes, _by_name(scenes, 0), _by_name(scenes), _by_name(scenes, 1))
    sandbox_reads.every_call_answered_here(monkeypatch)

    assert _above_ground(_raster(client, flow, scenes, 1)) == 0
    for part in (0, None):
        answer = _raster(client, flow, scenes, part)
        assert (answer.status_code, answer.get_json()["error"]) == (422, "not-a-raster"), part


def test_the_dashboards_other_reads_do_not_know_the_output_that_names_it(client, alice, tmp_path, monkeypatch):
    """None of them finds ``scenes``' output by the output that names it."""
    token = alice[1]
    scenes = _returned(tmp_path, "scenes", token)
    flow = _flow(client, token, scenes, _by_name(scenes, 1))
    asked = sandbox_reads.every_call_answered_here(monkeypatch)
    dashboard = f"/api/projects/{flow.id}/dashboard"
    named = {"fileName": scenes, "namedBy": flow.blend, "part": 1}

    assert _above_ground(_raster(client, flow, scenes, 1)) == 0
    read = len(asked)
    for route in ("outputs/get", "outputs/get-preview", "outputs/output-file"):
        assert client.get(f"{dashboard}/{route}", query_string=named).status_code == 404, route
    links = client.post(f"{dashboard}/media", headers=tiles.auth(None), data=json.dumps({
        **named, "files": [{"datasetId": "data.curio.storage-survey", "fileId": "0" * 16, "kept": None}],
    }))
    assert links.status_code == 404, links.get_data(as_text=True)
    assert len(asked) == read


# ---------------------------------------------------------------------------
# For whom, and from which node
# ---------------------------------------------------------------------------

def test_what_one_page_handed_on_names_rasters_for_that_page_alone(client, alice, tmp_path, monkeypatch):
    """The page's own result of ``blend``, kept under its run's token."""
    token = alice[1]
    scenes = _returned(tmp_path, "scenes", token)
    flow = _flow(client, token, scenes)
    result, session = _kept(flow.id, "blend", private_to=kept.digest("this-page"))
    _handed_on(_layers(_by_name(scenes, 2)), "blend", session, result)
    asked = sandbox_reads.every_call_answered_here(monkeypatch)

    assert _above_ground(_raster(client, flow, scenes, 2, named_by=result, follows="this-page")) == 7
    for others in ({}, {"follows": "another-page"}, {"token": token}):
        assert _refusal(_raster(client, flow, scenes, 2, named_by=result, **others)) == NO_CARD, others
    assert len(_rasters_read(asked)) == 1


def test_a_raster_a_saved_key_made_stays_closed_and_draws_for_whose_key_it_is(
    client, db, alice, tmp_path, monkeypatch,
):
    """One the owner's key made and one an editor's did, each kept for whose
    key it is and not saved. The dashboard's route gives neither to anyone and
    says why: closed, not gone, which a page answers by running the node. The
    owner's page has it from the dataflow's own route, which a page someone is
    signed in on asks next."""
    token = alice[1]
    scenes = _returned(tmp_path, "scenes", token)
    owners, editors = _name(), _name()
    flow = _flow(client, token, scenes, _by_name(scenes, 1), _by_name(owners, 1), _by_name(editors, 1))
    bob, bobs_token = tiles.account(db, "bob")
    tiles.invite(client, token, flow.id, "bob")
    by_bob = kept.account_private(bob.id)
    for name, made_by, private_to in ((owners, "owner", kept.OWNER_ONLY), (editors, by_bob, by_bob)):
        _, session = _kept(flow.id, "scenes", name, made_by=made_by, private_to=private_to)
        _returned(tmp_path, "scenes", session, name)
    asked = sandbox_reads.every_call_answered_here(monkeypatch)

    assert _above_ground(_raster(client, flow, scenes, 1)) == 0
    for name in (owners, editors):
        for who in (None, token, bobs_token):
            assert _refusal(_raster(client, flow, name, 1, token=who)) == NEEDS_A_KEY, (name, who)
    assert len(_rasters_read(asked)) == 1
    own = client.get(
        f"/api/projects/{flow.id}/outputs/raster",
        query_string={"fileName": owners, "part": 1}, headers=tiles.auth(token),
    )
    assert _above_ground(own) == 0


def test_a_raster_of_a_node_that_does_not_feed_the_autark_node_is_closed(client, alice, tmp_path, monkeypatch):
    """Of ``aside``, which the dataflow holds and which feeds nothing, and of
    ``scenes`` once it is unplugged."""
    token = alice[1]
    scenes, aside = _returned(tmp_path, "scenes", token), _returned(tmp_path, "aside", token)
    flow = _flow(client, token, scenes, _by_name(scenes, 1), _by_name(aside, 1), aside=(aside, "outputs"))
    asked = sandbox_reads.every_call_answered_here(monkeypatch)

    assert _above_ground(_raster(client, flow, scenes, 1)) == 0
    assert _refusal(_raster(client, flow, aside, 1)) == UNPLUGGED
    _rewire(client, token, flow, ("blend", "map"))
    assert _refusal(_raster(client, flow, scenes, 1)) == UNPLUGGED
    assert len(_rasters_read(asked)) == 1


def test_a_raster_reaches_a_card_through_autark_nodes_and_data_pools_alone(client, alice, tmp_path, monkeypatch):
    """Each of them hands on what reaches it, as far as the card. A Python
    node makes values of its own, so what feeds one reaches no card through
    it."""
    token = alice[1]
    scenes = _returned(tmp_path, "scenes", token)
    flow = _flow(client, token, scenes, _by_name(scenes, 1))
    asked = sandbox_reads.every_call_answered_here(monkeypatch)
    on_the_way = [
        {"id": "pool", "type": "curio.builtin/data-pool", "x": 100, "y": 0},
        {"id": "again", "type": AUTARK, "content": COMPUTE, "x": 200, "y": 0},
    ]

    _rewire(client, token, flow, ("scenes", "pool"), ("pool", "again"), ("again", "blend"), ("blend", "map"),
            add=on_the_way)
    assert _above_ground(_raster(client, flow, scenes, 1)) == 0
    _rewire(client, token, flow, ("scenes", "aside"), ("aside", "blend"), ("blend", "map"))
    assert _refusal(_raster(client, flow, scenes, 1)) == UNPLUGGED
    assert len(_rasters_read(asked)) == 1


def test_a_raster_the_dataflow_does_not_hold_is_gone_whoever_holds_it(client, alice, tmp_path, monkeypatch):
    """One no dataflow holds and one another dataflow of the same owner saved
    get the same answer, and neither is read."""
    token = alice[1]
    scenes, elsewhere, nowhere = _returned(tmp_path, "scenes", token), _returned(tmp_path, "scenes", token), _name()
    another = _flow(client, token, elsewhere, _by_name(elsewhere, 1), name="Another")
    flow = _flow(client, token, scenes, _by_name(scenes, 1), _by_name(elsewhere, 1), _by_name(nowhere, 1))
    asked = sandbox_reads.every_call_answered_here(monkeypatch)

    assert _above_ground(_raster(client, flow, scenes, 1)) == 0
    assert _above_ground(_raster(client, another, elsewhere, 1)) == 0
    for name in (elsewhere, nowhere):
        assert _refusal(_raster(client, flow, name, 1)) == GONE, name
    assert len(_rasters_read(asked)) == 2


def test_a_guests_copy_draws_the_examples_raster_until_it_changes_the_node_that_makes_it(
    client, guest, tmp_path, monkeypatch,
):
    """``visit`` is what an earlier visit's run kept of ``blend`` on the
    example, for every page of it. A's copy changes its card, then its
    ``scenes``; B and a page with no sign-in see the example."""
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    scenes = _returned(tmp_path, "scenes", VISITOR_A)
    example = _flow(client, VISITOR_A, scenes, _by_name(scenes, 1), name="Example")
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    visit, session = _kept(example.id, "blend")
    _handed_on(_layers(_by_name(scenes, 1)), "blend", session, visit)
    sandbox_reads.every_call_answered_here(monkeypatch)

    _change_copy(guest, VISITOR_A, example.id, "map", json.dumps({"map": {"layerRefs": [{"dataRef": "input_1"}]}}))
    for who in (VISITOR_A, VISITOR_B, None):
        assert _above_ground(_raster(client, example, scenes, 1, token=who)) == 0, who
        assert _above_ground(_raster(client, example, scenes, 1, named_by=visit, token=who)) == 0, who

    _change_copy(guest, VISITOR_A, example.id, "scenes", "return input_0 + 1")
    # The copy shows neither the example's own output of ``blend`` nor, by
    # what the visit kept of it, the example's raster.
    assert _refusal(_raster(client, example, scenes, 1, token=VISITOR_A)) == NO_CARD
    assert _refusal(_raster(client, example, scenes, 1, named_by=visit, token=VISITOR_A)) == UNPLUGGED
    for who in (VISITOR_B, None):
        assert _above_ground(_raster(client, example, scenes, 1, token=who)) == 0, who


def _change_copy(guest, token: str, example: str, node_id: str, content: str) -> None:
    """Give *node_id* the code *content* on the copy of *example* that the
    guest signed in as *token* has, made now when there is none."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    own = visitor_copies.for_request(guest, example, sign_in=token)
    assert own == visitor_copies.copy_id(token, example)
    with dataflow_docs.writing(GUEST_KEY, own, dataflow_docs.by_curio(GUEST_KEY, "test")) as spec:
        for node in spec["dataflow"]["nodes"]:
            if node["id"] == node_id:
                node["content"] = content


# ---------------------------------------------------------------------------
# A sandbox that does not answer
# ---------------------------------------------------------------------------

def _silent_sandbox() -> SimpleNamespace:
    """What the backend asks the sandbox over, with no answer to any request."""
    def silent(*_url, **_asked):
        raise requests.ConnectionError("the sandbox is starting")

    return SimpleNamespace(get=silent, post=silent)


def test_a_sandbox_that_did_not_say_what_an_output_names_is_asked_again(client, alice, tmp_path, monkeypatch):
    """Asked over HTTP, as a backend that does not own the store asks it, and
    under a session of its own. The answer it gives then is remembered."""
    from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts
    from utk_curio.sandbox.util import db as store

    token = alice[1]
    scenes = _returned(tmp_path, "scenes", token)
    flow = _flow(client, token, scenes, _by_name(scenes, 1))
    asked = sandbox_reads.every_call_answered_here(monkeypatch)
    answering = sandbox_artifacts._session
    monkeypatch.setattr(store, "_writer_process", False)

    monkeypatch.setattr(sandbox_artifacts, "_session", _silent_sandbox())
    assert _refusal(_raster(client, flow, scenes, 1)) == UNANSWERED
    assert _rasters_read(asked) == []

    monkeypatch.setattr(sandbox_artifacts, "_session", answering)
    for _time in range(2):
        assert _above_ground(_raster(client, flow, scenes, 1)) == 0
    [told] = [read for read in asked if read.path == "/artifacts/wraps"]
    assert told.params["fileName"] == flow.blend
    assert told.session not in (None, token) and not is_kept_session(told.session), told.session


# ---------------------------------------------------------------------------
# The same raster as map tiles
# ---------------------------------------------------------------------------

@pytest.fixture()
def sandbox(app, monkeypatch):  # noqa: F811 - app is a fixture
    """The stand-in for the sandbox, which tells what an output names too."""
    sandbox = tiles.stand_in(monkeypatch)
    tiles.tells_what_outputs_name(monkeypatch, sandbox)
    return sandbox


def _tiled(client, sandbox, owner: tuple, name="Layers") -> SimpleNamespace:
    """A dataflow of *owner*, ``(user, token)``: its id, and the name of the
    output ``scenes`` saved, whose rasters *sandbox* opens."""
    user, token = owner
    project_id = _created(client, token, name)
    return SimpleNamespace(id=project_id, scenes=tiles.save(sandbox, user, project_id, tiles.Output("scenes")))


def _naming(sandbox, user, flow, *rasters: tuple, node_id="blend") -> str:
    """The name of what *node_id* saved in *flow*, which names *rasters*, each
    ``(output, part)``."""
    return tiles.save(sandbox, user, flow.id, tiles.Output(node_id, rasters=rasters), node_id=node_id)


def _map_tiles(flow) -> str:
    return f"/api/projects/{flow.id}/dashboard/map-tiles"


def _refused_link(answer) -> bool:
    return _refusal(answer)[:2] == (403, "link-refused")


@pytest.mark.parametrize("parts", [(2, 1), (None,)], ids=["two-of-a-tuple", "an-output-that-is-one-raster"])
def test_a_visitors_map_tiles_are_of_the_raster_the_cards_output_names(client, alice, sandbox, parts):
    """Each is opened from its output's saved file, by its part there and not
    by its place among the layers, for the owner's account and under a session
    of its own. Its link says the node that hands it on and the node that made
    it, which its tiles are checked by, and no output's name."""
    user, token = alice
    flow = _tiled(client, sandbox, alice)
    blend = _naming(sandbox, user, flow, *((flow.scenes, part) for part in parts))

    for part in reversed(parts):
        template = tiles.link(client, _map_tiles(flow), flow.scenes, part=part, named_by=blend)["urlTemplate"]
        opening = sandbox.openings[-1]
        assert (opening.fileName, opening.part, opening.account) == (flow.scenes, part, tiles.store_key(user))
        assert sandbox.saved[opening.savedPath].name == "scenes"
        said = tiles.said_by(template)
        assert set(said) == {"k", "b", "z", "v", "d", "n", "m"}, said
        assert (said["d"], said["n"], said["m"]) == (flow.id, "blend", "scenes")
        assert flow.scenes not in json.dumps(said) and blend not in json.dumps(said)
        drawn = client.get(tiles.tile_url(template))
        assert (drawn.status_code, drawn.data) == (200, tiles.picture("scenes"))

    sessions = {opening.session for opening in sandbox.openings}
    assert len(sessions) == len(parts) and not sessions & {None, token}, sessions
    assert not any(is_kept_session(session) for session in sessions), sessions


def test_a_link_is_to_a_raster_an_output_a_card_reads_names_and_to_no_other(client, alice, sandbox):
    """An output no card reads finds none, though it names the raster, nor
    does the raster's own, one that is not there, or none at all. A card's
    output finds no part it does not name, and what one page handed on finds
    one for that page alone. Nothing is opened for a link that is not given."""
    user, token = alice
    flow = _tiled(client, sandbox, alice)
    blend = _naming(sandbox, user, flow, (flow.scenes, 1))
    aside = _naming(sandbox, user, flow, (flow.scenes, 1), node_id="aside")
    tiles.keep(sandbox, flow.id, tiles.Output("this-pages", rasters=((flow.scenes, 2),)), node_id="blend",
               private_to=kept.digest("this-page"))
    route = _map_tiles(flow)

    tiles.link(client, route, flow.scenes, part=1, named_by=blend)
    tiles.link(client, route, flow.scenes, part=2, named_by="this-pages", headers={RUN_TOKEN: "this-page"})
    for asked in (
        {"part": 1, "named_by": aside},
        {"part": 1, "named_by": flow.scenes},
        {"part": 1, "named_by": "no-such-output"},
        {"part": 1},
        {"part": 2, "named_by": blend},
        {"named_by": blend},
        {"part": 2, "named_by": "this-pages"},
        {"part": 2, "named_by": "this-pages", "headers": {RUN_TOKEN: "another-page"}},
        {"part": 2, "named_by": "this-pages", "token": token},
    ):
        assert _refusal(tiles.ask(client, route, flow.scenes, **asked)) == NO_CARD, asked
    assert len(sandbox.openings) == 2


def test_a_table_named_as_a_raster_draws_no_file(client, alice, sandbox, tmp_path, monkeypatch):
    """Neither the files of a raster collection, which the owner reads and the
    dataflow lists, nor any other table, which the sandbox refuses in its
    words."""
    user, token = alice
    flow = _tiled(client, sandbox, alice)
    imagery = tiles.raster_collection(user, tmp_path, monkeypatch)["id"]
    tiles.add_to_dataflow(client, token, flow.id, {"id": imagery})
    tiles.keep(sandbox, flow.id, tiles.Output("files", collections=(imagery,)))
    tiles.keep(sandbox, flow.id, tiles.Output("rows", refusal=NOT_A_RASTER))
    blend = _naming(sandbox, user, flow, (flow.scenes, 1), ("files", 0), ("rows", 0))

    tiles.link(client, _map_tiles(flow), flow.scenes, part=1, named_by=blend)
    for table, refusal in (("files", NO_CARD), ("rows", NOT_A_RASTER)):
        assert _refusal(tiles.ask(client, _map_tiles(flow), table, part=0, named_by=blend)) == refusal, table
    assert [(opening.fileName, opening.collections) for opening in sandbox.openings] == [
        (flow.scenes, None), ("files", None), ("rows", None)]


def test_a_link_that_is_not_given_says_why(client, alice, sandbox):
    """In the words the raster's own route has, with nothing opened."""
    user, _token = alice
    flow = _tiled(client, sandbox, alice)
    aside = tiles.save(sandbox, user, flow.id, tiles.Output("aside"), node_id="aside")
    tiles.keep(sandbox, flow.id, tiles.Output("with-a-key"), made_by="owner", private_to=kept.OWNER_ONLY)
    whys = {aside: UNPLUGGED, "with-a-key": NEEDS_A_KEY, "nowhere": GONE}
    blend = _naming(sandbox, user, flow, (flow.scenes, 1), *((name, 1) for name in whys))

    tiles.link(client, _map_tiles(flow), flow.scenes, part=1, named_by=blend)
    for name, why in whys.items():
        assert _refusal(tiles.ask(client, _map_tiles(flow), name, part=1, named_by=blend)) == why, name
    assert len(sandbox.openings) == 1


def test_an_editors_raster_is_opened_for_the_account_whose_run_made_it(client, db, alice, sandbox):
    """In the session that made it, with the owner's files, which that run
    read too, whether or not the dataflow saved it as well."""
    user, token = alice
    flow = _tiled(client, sandbox, alice)
    bob, _bobs_token = tiles.account(db, "bob")
    tiles.invite(client, token, flow.id, "bob")
    sessions = {
        name: tiles.keep(sandbox, flow.id, tiles.Output(name), made_by=kept.account_private(bob.id))
        for name in (flow.scenes, "not-saved")
    }
    blend = _naming(sandbox, user, flow, *((name, 1) for name in sessions))

    for name, session in sessions.items():
        template = tiles.link(client, _map_tiles(flow), name, part=1, named_by=blend)["urlTemplate"]
        opening = sandbox.openings[-1]
        assert (opening.session, opening.savedPath) == (session, None), name
        assert opening.account == f"{tiles.store_key(bob)},{tiles.store_key(user)}", name
        assert client.get(tiles.tile_url(template)).data == tiles.picture(name)


@pytest.mark.parametrize("change", ["its-card-taken-off", "its-node-unplugged"])
def test_a_link_stops_drawing_within_30_seconds_of(client, alice, sandbox, monkeypatch, change):
    """The link to ``aside``'s raster. The one to ``scenes``', which the same
    node hands on, has a check of its own: it goes on while a card reads that
    node."""
    user, token = alice
    clock = tiles.Clock(monkeypatch)
    flow = _tiled(client, sandbox, alice)
    aside = tiles.save(sandbox, user, flow.id, tiles.Output("aside"), node_id="aside")
    blend = _naming(sandbox, user, flow, (flow.scenes, 1), (aside, 1))
    _rewire(client, token, flow, ("scenes", "blend"), ("aside", "blend"), ("blend", "map"))
    beside, stops = (
        tiles.tile_url(tiles.link(client, _map_tiles(flow), name, part=1, named_by=blend)["urlTemplate"])
        for name in (flow.scenes, aside)
    )
    assert [client.get(url).status_code for url in (beside, stops)] == [200, 200]

    if change == "its-card-taken-off":
        tiles.pin(client, token, flow.id, False)
    else:
        _rewire(client, token, flow, ("scenes", "blend"), ("blend", "map"))
    clock.now += 29.9
    assert client.get(stops).status_code == 200, "a check that is remembered was made again"
    clock.now += 0.1

    assert client.get(beside).status_code == (403 if change == "its-card-taken-off" else 200)
    assert _refused_link(client.get(stops))


def test_a_guests_map_tiles_are_of_the_examples_raster_until_their_copy_makes_it_another_way(
    client, guest, sandbox, monkeypatch,
):
    """``visit`` is what an earlier visit's run kept of ``blend`` on the
    example, for every page of it. A's copy changes its card, then its
    ``scenes``; B and a page with no sign-in see the example."""
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    example = _tiled(client, sandbox, (guest, VISITOR_A), name="Example")
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    blend = _naming(sandbox, guest, example, (example.scenes, 1))
    tiles.keep(sandbox, example.id, tiles.Output("visit", rasters=((example.scenes, 1),)), node_id="blend")
    route = _map_tiles(example)

    _change_copy(guest, VISITOR_A, example.id, "map", json.dumps({"map": {"layerRefs": [{"dataRef": "input_1"}]}}))
    for who in (VISITOR_A, VISITOR_B, None):
        for named_by in (blend, "visit"):
            link = tiles.link(client, route, example.scenes, part=1, named_by=named_by, token=who)
            assert client.get(tiles.tile_url(link["urlTemplate"])).data == tiles.picture("scenes"), (who, named_by)

    _change_copy(guest, VISITOR_A, example.id, "scenes", "return input_0 + 1")
    opened = len(sandbox.openings)
    for named_by, refusal in ((blend, NO_CARD), ("visit", UNPLUGGED)):
        refused = tiles.ask(client, route, example.scenes, part=1, named_by=named_by, token=VISITOR_A)
        assert _refusal(refused) == refusal, named_by
    assert len(sandbox.openings) == opened
    for who in (VISITOR_B, None):
        tiles.link(client, route, example.scenes, part=1, named_by=blend, token=who)


# ---------------------------------------------------------------------------
# A raster that is gone, made again by a run of the dashboard
# ---------------------------------------------------------------------------

@pytest.fixture()
def nodes_run(client, sandbox, monkeypatch):
    """The nodes in the run that a dashboard's page starts with its saved
    controls, naming *again*, the outputs that its maps were told name a
    raster that is gone. No node runs here."""
    from utk_curio.backend.app.runs import viewer

    viewer.reset()
    monkeypatch.setattr(viewer.REGISTRY, "start", lambda **_run: None)

    def started(flow, again, *, token=None) -> list:
        answer = client.post(f"/api/projects/{flow.id}/dashboard/runs", headers=tiles.auth(token),
                             data=json.dumps({"values": {}, "again": again}))
        assert answer.status_code in (200, 202), answer.get_data(as_text=True)
        return sorted(answer.get_json()["nodeIds"])

    return started


def test_a_run_makes_again_a_raster_that_is_gone_and_no_other(client, alice, sandbox, nodes_run):
    """``scenes`` runs, and ``blend`` with it though its output is saved, when
    one of the rasters that output names is gone. One that is still here has
    nothing run, nor has one that is closed: made with the account's saved
    key, whose node saved no output, or by a node that does not feed
    ``blend``."""
    user, token = alice

    def run_for(*rasters) -> list:
        flow = SimpleNamespace(id=_created(client, token, "Layers"))
        tiles.keep(sandbox, flow.id, tiles.Output("with-a-key"), made_by="owner", private_to=kept.OWNER_ONLY)
        saved = {name: tiles.save(sandbox, user, flow.id, tiles.Output(name), node_id=name)
                 for name in rasters if name in ("scenes", "aside")}
        return nodes_run(flow, [_naming(sandbox, user, flow, *((saved.get(name, name), 1) for name in rasters))])

    made = [run_for(*rasters) for rasters in (("nowhere",), ("scenes", "nowhere"))]
    assert made == [["blend", "scenes"]] * 2
    assert [run_for(name) for name in ("scenes", "with-a-key", "aside")] == [[], [], []]


def test_a_run_makes_nothing_again_for_a_name_that_is_no_saved_output_a_card_reads(client, alice, sandbox, nodes_run):
    """No card reads ``aside`` or ``scenes``, and ``visit`` is what a visitor's
    run kept of ``blend``. What is no list of names makes nothing either."""
    user, _token = alice
    flow = _tiled(client, sandbox, alice)
    blend, aside = (
        _naming(sandbox, user, flow, ("nowhere", 1), node_id=node_id) for node_id in ("blend", "aside")
    )
    tiles.keep(sandbox, flow.id, tiles.Output("visit", rasters=(("nowhere", 1),)), node_id="blend")
    others = [aside, flow.scenes, "visit", "nowhere", "no-such-output", None, 7, [blend]]

    for again in ([], None, blend, {blend: True}, *([name] for name in others)):
        assert nodes_run(flow, again) == [], again
    assert nodes_run(flow, [*others, blend]) == ["blend", "scenes"]


def test_a_run_makes_nothing_again_while_the_sandbox_does_not_say_what_an_output_names(
    client, alice, sandbox, nodes_run, monkeypatch,
):
    from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts

    user, _token = alice
    flow = _tiled(client, sandbox, alice)
    blend = _naming(sandbox, user, flow, ("nowhere", 1))

    with monkeypatch.context() as starting:
        starting.setattr(sandbox_artifacts, "_session", _silent_sandbox())
        assert nodes_run(flow, [blend]) == []
    assert nodes_run(flow, [blend]) == ["blend", "scenes"]


def test_a_run_makes_again_each_autark_node_the_raster_comes_through(client, alice, sandbox, nodes_run):
    """``relay``, an Autark node too, hands on what ``blend`` handed it, and a
    card reads each of them. The output of ``blend`` names the raster as that
    of ``relay`` does, which is the one asked for."""
    user, token = alice
    flow = _tiled(client, sandbox, alice)
    _rewire(client, token, flow, ("scenes", "blend"), ("blend", "relay"), ("relay", "map"), ("blend", "beside"), add=[
        {"id": "relay", "type": AUTARK, "content": COMPUTE, "x": 300, "y": 300},
        {"id": "beside", "type": AUTARK, "content": MAP, "x": 600, "y": 300, "dashboardPinned": True},
    ])
    blend, relay = (
        _naming(sandbox, user, flow, ("nowhere", 1), node_id=node_id) for node_id in ("blend", "relay")
    )

    assert nodes_run(flow, [relay]) == ["blend", "relay", "scenes"]
    assert nodes_run(flow, [blend]) == ["blend", "scenes"]


def test_a_guests_run_makes_again_the_examples_raster_that_their_copy_shows(
    client, guest, sandbox, nodes_run, monkeypatch,
):
    """A's copy changed its card, and shows what the example saved of
    ``blend``. B and a page with no sign-in see the example."""
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    example = _tiled(client, sandbox, (guest, VISITOR_A), name="Example")
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    blend = _naming(sandbox, guest, example, ("nowhere", 1))
    _change_copy(guest, VISITOR_A, example.id, "map", json.dumps({"map": {"layerRefs": [{"dataRef": "input_1"}]}}))

    for who in (VISITOR_A, VISITOR_B, None):
        assert nodes_run(example, [blend], token=who) == ["blend", "scenes"], who
        assert nodes_run(example, [], token=who) == [], who
