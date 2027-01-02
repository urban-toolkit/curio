"""What someone who has only a dataflow's link gets for a node of its owner's
package, when their own account lacks that package.

alice's dataflow has ``rain``, which returns its widget's hours, ``clean``
below it, and ``depth``, a node of her package Flood tools, which reads what
clean made. She ran it. carol opens it from its link and has no Flood tools,
and so does erin, whom alice took off her editors.

A run of depth by either is answered with one of two things, however it is
asked for, by Run this node, Run All, a Shift+click or with Save output
dataset on:

- its stored result, when nothing it was made from changed: made from the very
  input it has, or the one the dataflow opens with, while each node above it
  ran in their tab as the dataflow has it;
- what it needs (``missingModule``, with ``reason`` ``package-needed``): the
  package, why no result shows (``why``) and how to get it (``from``).

alice's copy never runs for them, and the sandbox is asked nothing, not even
to read an input: each test checks the list of what it was asked. Once carol
adds the package, the node runs with her copy. The runs of alice and of bob,
whom she invited, and a dashboard's steps are as before.

Their tab posts a run as the canvas does. With depth's it tells the server of
the runs it made above it (``ranHere``: each request as it was sent, with the
name of the output it gave), followed back from depth's input. A run of an
Autark loader goes by its document (``loads``), in place of the code the page
compiled it to, whose text is never the server's.

The sandbox is a stand-in behind both of the backend's HTTP sessions with it
(``execution/sandbox_client.py`` and
``datasets/infrastructure/sandbox_artifacts.py``), so it sees whatever part of
the backend asks it something. The people are those of
``test_editor_packages.py``.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from utk_curio.backend.tests._support.own_autark_package import OWN_AUTARK, OWN_PACKAGE, hold_own_package
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_runs.test_copies_bring_results import _import, _made_with_alices_key
from utk_curio.backend.tests.test_runs.test_editor_packages import (  # noqa: F401 - flow is a fixture
    FLOOD_MODEL,
    TOOLS,
    TOOLS_DIR,
    _key,
    _sources,
    _tools_package,
    _write,
    flow,
)
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import (
    GRAMMAR,
    PASSES,
    _as_a_play_posts,
    _create,
    _record_as_saved,
)
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - counted is a fixture
    REPO,
    SURVEY,
    TREES,
    _each_account_runs_as_its_own,
    _edge,
    _install_a_package,
    _kept,
    _last_used,
    _listed,
    _made_at,
    _outputs,
    _run,
    counted,
)

CODE = "curio.builtin/python-computation"
POOL = "curio.builtin/data-pool"
DEPTH = f"{TOOLS}/depth"
#: The package depth is a node of, as the words name it.
FLOOD = {"id": TOOLS, "kind": "node", "name": "Flood tools"}
#: The code of each node of alice's dataflow.
CODES = {
    "rain": "# node rain\nreturn [!! hours !!]",
    "clean": "# node clean\nreturn input_0",
    "depth": "# node depth\nfrom flood_helpers import depth\n\nreturn depth(input_0)",
}
EDGES = [_edge("rain", "clean"), _edge("clean", "depth")]
#: A dataset that comes with Curio, in the shared Data Catalog.
AREAS = "data.cityofchicago.neighborhoods"
#: What a node's code says of its name, which no request to the sandbox holds.
NODE_MARK = re.compile(r"(?:#|//) node (\S+)")
#: An Autark document that only loads data, its rows in it: one well, whose
#: note is the name the stand-in reads in the code the document compiles to.
WELLS = {"data": [{
    "type": "geojson", "outputTableName": "wells", "coordinateFormat": "EPSG:4326",
    "geojsonObject": {"type": "FeatureCollection", "features": [{
        "type": "Feature", "geometry": {"type": "Point", "coordinates": [-87.64, 41.87]},
        "properties": {"note": "# node wells "},
    }]},
}]}
#: The same with a heatmap of the table the node above hands it.
DENSITY = {"data": [*WELLS["data"], {
    "type": "heatmap", "joinDataRef": "input_0", "outputTableName": "density", "near": {"distance": 400},
    "grid": {"rows": 2, "columns": 3},
}]}


class _Answer:
    """A reply of the sandbox, as ``requests`` hands one on."""

    status_code = 200
    ok = True
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload):
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=1):
        yield self.text.encode("utf-8")

    def close(self):
        pass


class Sandbox:
    """Stands in for the sandbox, and keeps the path of each request, in order
    (``asked``), and the last body each node was run with (``bodies``). A run
    answers an artifact named after its node and its turn, a dataframe unless
    ``types`` says otherwise of the node. A node whose code says ``# derive``
    first writes a file in its run's folder."""

    def __init__(self):
        self.lock = threading.Lock()
        self.asked: list[str] = []
        self.bodies: dict[str, dict] = {}
        self.types: dict[str, str] = {}
        self.made: dict[str, str] = {}
        self.turn = 0

    def get(self, url, **_sent):
        return self._answers(urlsplit(url).path, "{}")

    def post(self, url, **sent):
        return self._answers(urlsplit(url).path, sent.get("data") or "{}")

    def _answers(self, path: str, data: str) -> _Answer:
        body = json.loads(data)
        with self.lock:
            self.asked.append(path)
            if path in ("/exec", "/execJs"):
                return _Answer({"stdout": [], "stderr": "", "output": self._ran(body)})
            if path == "/artifact-sessions/describe":
                return _Answer({"sessions": {
                    session: {"bytes": 10, "ids": [self.made.get(session, "")]} for session in body["sessionIds"]
                }})
        return _Answer({"wraps": [], "rasters": []} if path == "/artifacts/wraps" else {})

    def _ran(self, body: dict) -> dict:
        node = NODE_MARK.search(body["code"]).group(1)
        if "# derive" in body["code"]:
            folder = Path(body["media_dir"])
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{node}.png").write_bytes(b"\x89PNG derived")
        self.turn += 1
        made = f"art-{node}-{self.turn}"
        self.made[body.get("output_session") or body["session_id"]] = made
        self.bodies[node] = body
        return {"path": made, "dataType": self.types.get(node, "dataframe")}


@pytest.fixture()
def sandbox(monkeypatch):
    from utk_curio.backend import config
    from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.backend.app.runs import jobs
    from utk_curio.sandbox.util import db as store

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    # A backend does not own the store: what it wants to know of an output, it
    # asks the sandbox, where an earlier test of this process may have read it.
    monkeypatch.setattr(store, "_writer_process", False)
    stand_in = Sandbox()
    monkeypatch.setattr(sandbox_client, "_sandbox_session", stand_in)
    monkeypatch.setattr(sandbox_artifacts, "_session", stand_in)
    jobs.REGISTRY.reset()
    yield stand_in
    jobs.REGISTRY.reset()


@pytest.fixture()
def catalog(tmp_curio, monkeypatch) -> Path:
    """The shared catalog, which holds Curio's own nodes and no Flood tools."""
    folder = tmp_curio / "catalog"
    shutil.copytree(REPO / "packages" / "curio.builtin@1", folder / "curio.builtin@1")
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(folder))
    return folder


# ---------------------------------------------------------------------------
# alice's dataflow
# ---------------------------------------------------------------------------

def _nodes(**codes) -> list:
    """rain, clean and depth, with other code for each that *codes* names."""
    written = {**CODES, **codes}
    hours = {"name": "hours", "type": "number", "label": "Hours", "default": 3}
    return [
        {"id": "rain", "type": CODE, "content": written["rain"], "metadata": {"widgets": [hours]}},
        {"id": "clean", "type": CODE, "content": written["clean"]},
        {"id": "depth", "type": DEPTH, "content": written["depth"]},
    ]


def _loading(call: str) -> tuple[list, list]:
    """``load``, which returns what *call* loads, and depth, which reads it."""
    load = {"id": "load", "type": CODE, "content": f"# node load\nreturn {call}"}
    return [load, _nodes()[-1]], [_edge("load", "depth")]


def _below_rain(node: dict) -> tuple[list, list]:
    """rain, *node* below it, and depth, which reads what *node* makes."""
    rain, _clean, depth = _nodes()
    return [rain, node, depth], [_edge("rain", node["id"]), _edge(node["id"], "depth")]


def _wells(document=WELLS, node_type=GRAMMAR) -> dict:
    """``wells``, an Autark loader of *document*."""
    return {"id": "wells", "type": node_type, "content": json.dumps(document)}


def _ran(client, flow, pid) -> dict:
    """alice's Run All of *pid*: ``{node: the output it made}``."""
    run = _run(client, flow.tokens["alice"], pid)
    assert run["status"] == "succeeded", run
    return _outputs(run)


def _alices(client, flow, nodes=None, edges=EDGES, *, packages=(TOOLS_DIR,), ran=True) -> SimpleNamespace:
    """alice's dataflow, which bob edits: its id, and what her Run All made of
    each node, nothing unless she *ran* it."""
    from utk_curio.backend.app.projects import access

    pid = _create(client, flow.tokens["alice"], _nodes() if nodes is None else nodes, edges, packages=list(packages))
    access.add_editor(flow.people.alice, pid, "bob")
    return SimpleNamespace(pid=pid, made=_ran(client, flow, pid) if ran else {})


def _alice_saves(client, flow, pid, nodes, edges=EDGES) -> None:
    """alice changes her dataflow, and runs nothing."""
    resp = client.put(f"/api/projects/{pid}", data=json.dumps({
        "name": "Reopen",
        "spec": {"dataflow": {"name": "Reopen", "nodes": nodes, "edges": edges, "packages": [TOOLS_DIR]}},
    }), headers=auth_headers(flow.tokens["alice"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)


def _dataset_folder(person, dataset_id: str) -> Path:
    """Where *person*'s account holds a dataset."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    return dataset_dir(_key(person), f"{dataset_id}@1")


def _computed_datasets(person) -> list[str]:
    """The nodes' outputs in *person*'s Data Catalog."""
    return sorted(folder.name for folder in _dataset_folder(person, "computed.any").parent.glob("computed.*"))


# ---------------------------------------------------------------------------
# A tab open on it
# ---------------------------------------------------------------------------

def _rain(hours: int) -> str:
    """rain's code once its widget says *hours*."""
    return CODES["rain"].replace("[!! hours !!]", str(hours))


def _names(input_ref) -> list[str]:
    """The outputs an input names, one to a circle, those a pool gathers on
    one in their place."""
    if not isinstance(input_ref, dict):
        return []
    if input_ref.get("dataType") == "outputs":
        return [name for part in input_ref["data"] for name in _names(part)]
    return [input_ref["path"]] if input_ref.get("path") else []


class Tab:
    """*who*'s tab, open on the dataflow *pid*. It posts each run as the canvas
    does, and with the run of a package's node those it made above it."""

    def __init__(self, client, flow, sandbox, pid: str, who: str = "carol"):
        self.client, self.sandbox, self.pid, self.token = client, sandbox, pid, flow.tokens[who]
        self.ran: list[dict] = []

    def run(self, node: str, reads=(), *, code=None, node_type=None, kind="dataframe", again=False,
            script=False, told=None, **sent) -> SimpleNamespace:
        """The reply to a run of *node* on the outputs *reads*, one to a
        circle, the output it names, and what the sandbox was asked for it.
        *again* is a Shift+click, *script* a JavaScript node, and *told* makes
        what the tab tells of its runs above something else. *sent* is the
        rest of the request, over what the canvas sends."""
        if code is None:
            code = _rain(3) if node == "rain" else CODES[node]
        node_type = node_type or (DEPTH if node == "depth" else CODE)
        refs = [{"path": name, "dataType": kind} for name in reads]
        body = {
            "code": code if script else _as_a_play_posts(code), "nodeType": f"{node_type}@1", "nodeId": node,
            "input": {"dataType": "outputs", "data": refs} if len(refs) > 1 else refs[0] if refs else "",
            "inputTypes": [], "dataflowId": self.pid, "saveOutputDataset": False,
            **({"inputSlots": list(range(len(refs)))} if refs else {}),
            **({} if again else {"reuseKept": True}),
            **sent,
        }
        if not node_type.startswith("curio.builtin/"):
            above = self._above(body["input"]) if told is None else told(self._above(body["input"]))
            if above:
                body["ranHere"] = above
        before = len(self.sandbox.asked)
        resp = self.client.post("/processJavaScriptCode" if script else "/processPythonCode",
                                data=json.dumps(body), headers=auth_headers(self.token))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        reply = resp.get_json()
        output = (reply.get("output") or {}).get("path") or ""
        if output:
            told_of = ("code", "nodeType", "nodeId", "input", "inputSlots", "resultOf", "loads")
            self.ran.append({
                **{key: body[key] for key in told_of if key in body},
                # What a browser made goes by its step, without its rows, and a loader by its document.
                **({"code": ""} if "resultOf" in body or "loads" in body else {}),
                "output": output, "language": "javascript" if script else "python",
            })
        return SimpleNamespace(reply=reply, output=output, asked=self.sandbox.asked[before:])

    def draw(self, node: str, reads: str, *, node_type=GRAMMAR) -> SimpleNamespace:
        """The tab stores what its browser made of the Autark step *node* on
        the output *reads* (``persistLayersToBackend``)."""
        return self.run(
            node, code=f"// # node {node}\nconst __wrapper = [1, 2];\nreturn __wrapper;", node_type=GRAMMAR,
            script=True, again=True, nodeType="AUTK_GRAMMAR", resultOf={
                "nodeType": f"{node_type}@1", "code": json.dumps(PASSES),
                "input": {"path": reads, "dataType": "dataframe"}, "inputSlots": [0],
            },
        )

    def load(self, reads=(), *, document=WELLS, node_type=GRAMMAR, again=False) -> SimpleNamespace:
        """The tab runs the Autark loader ``wells`` (``runDataInBackend``), of
        *document*, on what *reads* names, with the code the page's own bundle
        compiled the document to. It names no circle."""
        return self.run(
            "wells", reads, code="// # node wells\nconst a=[];return a", node_type=node_type, script=True,
            again=again, inputSlots=None, loads=json.dumps(document),
        )

    def _above(self, input_ref) -> list[dict]:
        """The runs of this tab that what *input_ref* names was made by."""
        found: list[dict] = []
        names = _names(input_ref)
        while names:
            name = names.pop(0)
            for ran in self.ran:
                if ran["output"] == name and ran not in found:
                    found.append(ran)
                    names += _names(ran.get("resultOf", ran)["input"])
        return found


def _shows(answer, hers, node: str = "depth") -> None:
    """*answer* is the result *hers* has stored of *node*, with when it was
    made, and the sandbox was asked nothing for it."""
    assert answer.asked == [], f"the sandbox was asked {answer.asked}, and answered {answer.reply}"
    assert answer.output == hers.made[node], answer.reply
    assert (answer.reply.get("reused") or {}).get("madeAt") == _made_at(_kept(hers.pid))[node], answer.reply
    assert not answer.reply.get("missingModule") and not answer.reply.get("installedDataset"), answer.reply


def _needs(answer, why: str, source: str = "owner", *, package: dict = FLOOD) -> None:
    """*answer* is what the node needs, and the sandbox was asked nothing for
    it: it made no output, and nothing failed."""
    assert answer.asked == [], f"the sandbox was asked {answer.asked}, and answered {answer.reply}"
    assert (answer.output, answer.reply["stderr"]) == ("", ""), answer.reply
    assert answer.reply.get("missingModule") == {
        "module": "", "distribution": None, "installable": False, "reason": "package-needed", "detail": None,
        "package": package, "why": why, "from": source,
    }, answer.reply


def _runs(counted: list[str]) -> list[str]:
    """What the monitor *counted* but the web requests: runs of nodes and of
    dataflows."""
    return [key for key in counted if key != "request"]


# ---------------------------------------------------------------------------
# With nothing changed, its stored result
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["carol", "erin"])
def test_someone_with_only_the_link_gets_the_stored_result_when_nothing_changed(client, flow, sandbox, counted, who):
    """guard: it is left as it was found, and counts as no run."""
    hers = _alices(client, flow)
    before, ran = _last_used(hers.pid), _runs(counted)

    _shows(Tab(client, flow, sandbox, hers.pid, who).run("depth", [hers.made["clean"]]), hers)

    assert _last_used(hers.pid) == before, "their run changed which result the dataflow keeps as its last"
    assert _runs(counted) == ran


@pytest.mark.parametrize("saves", [False, True], ids=["as-it-is", "with-save-on"])
def test_a_shift_click_gets_the_stored_result_too(client, flow, sandbox, saves):
    """Its code cannot run again in their account."""
    hers = _alices(client, flow)

    answer = Tab(client, flow, sandbox, hers.pid).run(
        "depth", [hers.made["clean"]], again=True, saveOutputDataset=saves,
    )

    _shows(answer, hers)
    assert _computed_datasets(flow.people.carol) == []


def test_a_stored_result_shown_with_save_on_adds_nothing_to_their_data_catalog(client, flow, sandbox):
    """guard: no run of theirs on alice's dataflow does."""
    hers = _alices(client, flow)

    _shows(Tab(client, flow, sandbox, hers.pid).run("depth", [hers.made["clean"]], saveOutputDataset=True), hers)

    assert _computed_datasets(flow.people.carol) == []


@pytest.mark.parametrize("asked", ["run-this-node", "run-all"])
@pytest.mark.parametrize("since", ["curio-was-updated", "alice-added-another-package"])
def test_the_stored_result_shows_though_its_key_moved(client, flow, sandbox, monkeypatch, since, asked):
    """Any other node computes again then, so a Run All makes clean's output
    anew in carol's tab, as the dataflow has it."""
    hers = _alices(client, flow)
    if since == "curio-was-updated":
        monkeypatch.setattr("utk_curio.__version__", "99.0.0")
    else:
        _install_a_package(flow.people.alice)
    tab, reads = Tab(client, flow, sandbox, hers.pid), hers.made["clean"]
    if asked == "run-all":
        rain = tab.run("rain")
        clean = tab.run("clean", [rain.output])
        assert (rain.asked, clean.asked) == (["/exec"], ["/exec"]), "nothing ran above it"
        reads = clean.output

    _shows(tab.run("depth", [reads]), hers)


def test_the_stored_result_shows_though_the_node_above_loads_its_dataset_in_another_account(
    client, flow, sandbox, monkeypatch,
):
    """A new version of Curio, on a dataflow that loads a dataset of the shared
    catalog. alice added it to her account and carol did not, so the node
    above computes again in carol's from a file of another time."""
    from utk_curio.backend.app.common.user_storage import users_base

    call = f'curio_load_data("{AREAS}")'
    hers = _alices(client, flow, *_loading(call), ran=False)
    _listed(client, flow.tokens["alice"], hers.pid, AREAS)
    [copy] = (users_base() / _key(flow.people.alice) / "datasets" / f"{AREAS}@1" / "data").glob("*.geojson")
    os.utime(copy, (0, 0))
    hers.made = _ran(client, flow, hers.pid)
    monkeypatch.setattr("utk_curio.__version__", "99.0.0")
    tab = Tab(client, flow, sandbox, hers.pid)

    loaded = tab.run("load", code=f"# node load\nreturn {call}")

    assert "/exec" in loaded.asked and set(sandbox.bodies["load"]["dataset_paths"]) == {AREAS}, loaded
    _shows(tab.run("depth", [loaded.output]), hers)


def test_the_stored_result_shows_though_alice_alone_downloaded_files_of_the_collection_above(
    client, flow, sandbox, monkeypatch,
):
    """A new version of Curio again: her account holds one of the collection's
    photos, which carol's does not."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs, storage

    monkeypatch.setenv(storage.ENV_ROOT, str(REPO / "discovery"))
    photo = media_dirs.media_work_root(_key(flow.people.alice)) / "objects" / SURVEY / "photo.jpg"
    photo.parent.mkdir(parents=True)
    photo.write_bytes(b"a photo")
    call = f'curio_load_collection("{SURVEY}")'
    hers = _alices(client, flow, *_loading(call))
    monkeypatch.setattr("utk_curio.__version__", "99.0.0")
    tab = Tab(client, flow, sandbox, hers.pid)

    loaded = tab.run("load", code=f"# node load\nreturn {call}")

    assert "/exec" in loaded.asked and set(sandbox.bodies["load"]["collections"]) == {SURVEY}, loaded
    _shows(tab.run("depth", [loaded.output]), hers)


#: The saved outputs of a dataflow, named by when they were made, as the store names one.
SAVED = {"rain": "1700000000001_5a7ed001", "clean": "1700000000002_5a7ed002", "depth": "1700000000003_5a7ed003"}


@pytest.mark.parametrize("asked", ["run-this-node", "run-all"])
def test_a_dataflow_saved_before_curio_recorded_its_results_shows_the_saved_one(client, flow, sandbox, asked):
    """It says when that one was made."""
    hers = _alices(client, flow, ran=False)
    for node, name in SAVED.items():
        _record_as_saved(flow.people.alice, hers.pid, node, name)
    assert _kept(hers.pid) == []
    tab, reads = Tab(client, flow, sandbox, hers.pid), SAVED["clean"]
    if asked == "run-all":
        reads = tab.run("clean", [tab.run("rain").output]).output
        assert reads.startswith("art-clean-"), "clean did not run in carol's account"

    answer = tab.run("depth", [reads])

    assert answer.asked == [], f"the sandbox was asked {answer.asked}, and answered {answer.reply}"
    assert (answer.output, answer.reply["output"]["dataType"]) == (SAVED["depth"], "dataframe"), answer.reply
    made_at = datetime.fromisoformat(answer.reply["reused"]["madeAt"])
    assert round(made_at.timestamp() * 1000) == int(SAVED["depth"].split("_")[0]), answer.reply
    assert not answer.reply.get("missingModule"), answer.reply


@pytest.mark.parametrize("between", ["a-pool", "a-step-of-the-browsers", "two-circles"])
def test_the_runs_of_this_tab_are_followed_through_every_node_between(client, flow, sandbox, monkeypatch, between):
    """A pool hands on what it is given under its name, a step only a browser
    runs is told by its document, and each circle by what reaches it. After a
    new version of Curio, so carol's Run All makes each of them anew."""
    rain, clean, depth = _nodes()
    if between == "a-pool":
        clean = {"id": "pool", "type": POOL, "content": ""}
    elif between == "a-step-of-the-browsers":
        clean = {"id": "gpu", "type": GRAMMAR, "content": json.dumps(PASSES)}
    edges = [_edge("rain", clean["id"]), _edge(clean["id"], "depth")]
    if between == "two-circles":
        edges.append(_edge("rain", "depth", "in_1"))
    hers = _alices(client, flow, [rain, clean, depth], edges, ran=False)

    def run_all(who: str):
        """Every node, in order, in *who*'s tab: depth's answer, and each name it read."""
        tab = Tab(client, flow, sandbox, hers.pid, who)
        rained = tab.run("rain").output
        reads = {
            "a-pool": lambda: [rained],
            "a-step-of-the-browsers": lambda: [tab.draw("gpu", rained).output],
            "two-circles": lambda: [tab.run("clean", [rained]).output, rained],
        }[between]()
        return tab.run("depth", reads), reads, tab

    made, hers_read, _tab = run_all("alice")
    hers.made = {"depth": made.output}
    assert made.output and not made.reply.get("reused"), made
    monkeypatch.setattr("utk_curio.__version__", "99.0.0")

    answer, read, tab = run_all("carol")

    assert not set(read) & set(hers_read), "nothing ran above it in carol's tab"
    _shows(answer, hers)
    if between == "two-circles":
        _needs(tab.run("depth", read[::-1]), "changed")


@pytest.mark.parametrize("asked", ["run-this-node", "run-all"])
def test_the_stored_result_shows_below_a_pool_of_two_nodes_on_one_circle_of_two(
    client, flow, sandbox, monkeypatch, asked,
):
    """A pool gathers rain and clean on depth's first circle, and rain is on
    the second: each is told in its place. A Run All makes both anew, after a
    new version of Curio. The same outputs in other places are another input."""
    rain, clean, depth = _nodes()
    hers = _alices(client, flow, [rain, clean, {"id": "pool", "type": POOL, "content": ""}, depth], [
        _edge("rain", "clean"), _edge("rain", "pool"), _edge("clean", "pool", "in_1"),
        _edge("pool", "depth"), _edge("rain", "depth", "in_1"),
    ])
    tab, rained, cleaned = Tab(client, flow, sandbox, hers.pid), hers.made["rain"], hers.made["clean"]
    if asked == "run-all":
        monkeypatch.setattr("utk_curio.__version__", "99.0.0")
        rained = tab.run("rain").output
        cleaned = tab.run("clean", [rained]).output
        assert not {rained, cleaned} & {hers.made["rain"], hers.made["clean"]}, "nothing ran above it in carol's tab"

    def several(*circles):
        return {"dataType": "outputs", "data": [
            several(*each) if isinstance(each, list) else {"path": each, "dataType": "dataframe"} for each in circles
        ]}

    def played(*circles):
        return tab.run("depth", input=several(*circles), inputSlots=[0, 1])

    _shows(played([rained, cleaned], rained), hers)
    _needs(played(rained, [cleaned, rained]), "changed")


@pytest.mark.parametrize("since", ["curio-was-updated", "a-shift-click"])
def test_a_loader_above_that_ran_again_is_told_by_the_document_it_loaded(client, flow, sandbox, monkeypatch, since):
    """The page posts the code its own bundle compiles the document to, which
    is never the server's text. The server compiles the document itself, once
    for the request, and another document is a change."""
    from utk_curio.common import autk_data_compiler

    hers = _alices(client, flow, [_wells(), _nodes()[-1]], [_edge("wells", "depth")])
    if since == "curio-was-updated":
        monkeypatch.setattr("utk_curio.__version__", "99.0.0")
    tab = Tab(client, flow, sandbox, hers.pid)
    loaded = tab.load(again=since == "a-shift-click")
    assert loaded.asked == ["/execJs"] and loaded.output != hers.made["wells"], loaded
    assert sandbox.bodies["wells"]["code"].endswith("const a=[];return a"), "the page's code is not what ran"

    compiled: list[str] = []
    compiles = autk_data_compiler.compile_data_spec
    monkeypatch.setattr(autk_data_compiler, "compile_data_spec",
                        lambda document: compiled.append(document) or compiles(document))
    _shows(tab.run("depth", [loaded.output]), hers)
    assert compiled == [json.dumps(WELLS)], "one request compiled the document more than once"

    pumps = {"data": [{**WELLS["data"][0], "outputTableName": "pumps"}]}
    _needs(tab.run("depth", [tab.load(document=pumps, again=True).output]), "changed")


@pytest.mark.parametrize("document, hours, shows", [(DENSITY, 3, True), (DENSITY, 6, False), (WELLS, 6, True)],
                         ids=["reads-its-input", "whose-input-changed", "reads-none-of-its-input"])
def test_a_loader_above_is_told_by_the_tables_of_its_input_it_reads_too(
    client, flow, sandbox, monkeypatch, document, hours, shows,
):
    """After a new version of Curio, so carol's Run All makes each node anew.
    A document that reads no table of the node above it loads on no input."""
    hers = _alices(client, flow, *_below_rain(_wells(document)))
    monkeypatch.setattr("utk_curio.__version__", "99.0.0")
    tab = Tab(client, flow, sandbox, hers.pid)
    rain = tab.run("rain", code=_rain(hours))
    loaded = tab.load([rain.output] if document is DENSITY else [], document=document)
    assert (rain.asked, loaded.asked) == (["/exec"], ["/execJs"]), "nothing ran above depth"

    answer = tab.run("depth", [loaded.output])

    if shows:
        _shows(answer, hers)
    else:
        _needs(answer, "changed")


@pytest.mark.parametrize("above", ["a-loader", "a-step-of-the-browsers"])
def test_an_autark_node_of_her_package_above_that_ran_again_needs_nothing_of_it(
    client, flow, sandbox, monkeypatch, above,
):
    """carol's account lacks the package the Autark node was saved into, which
    a run of the node uses nothing of."""
    hold_own_package(flow.people.alice)
    hers_type = OWN_AUTARK.removesuffix("@1")
    node = _wells(node_type=hers_type) if above == "a-loader" else {
        "id": "gpu", "type": hers_type, "content": json.dumps(PASSES),
    }
    hers = _alices(client, flow, *_below_rain(node), packages=[TOOLS_DIR, OWN_PACKAGE], ran=False)

    def run_all(who: str):
        """Every node, in order, in *who*'s tab: what depth read, and its answer."""
        tab = Tab(client, flow, sandbox, hers.pid, who)
        rained = tab.run("rain").output
        made = tab.load(node_type=hers_type) if above == "a-loader" else tab.draw("gpu", rained, node_type=hers_type)
        return made.output, tab.run("depth", [made.output])

    if above == "a-loader":
        hers.made = _ran(client, flow, hers.pid)
    else:
        hers.made = {"depth": run_all("alice")[1].output}
    monkeypatch.setattr("utk_curio.__version__", "99.0.0")

    read, answer = run_all("carol")

    assert read and read not in hers.made.values(), "the Autark node did not run in carol's tab"
    _shows(answer, hers)


def test_the_stored_result_shows_though_its_rows_name_files_alices_run_derived(client, flow, sandbox, monkeypatch):
    """Where each account's node code runs as a system account of its own, a
    run of carol's opens no file alice's derived. The dataflow opens with the
    result for her all the same."""
    _each_account_runs_as_its_own(monkeypatch)
    derives = CODES["depth"].replace("# node depth", "# node depth\n# derive")
    hers = _alices(client, flow, _nodes(depth=derives))

    _shows(Tab(client, flow, sandbox, hers.pid).run("depth", [hers.made["clean"]], code=derives), hers)


# ---------------------------------------------------------------------------
# Otherwise, what the node needs
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["carol", "erin"])
def test_a_node_nobody_ran_says_which_package_it_needs(client, flow, sandbox, counted, who):
    """Nothing ran: no count and no runtime journal takes it."""
    from utk_curio.backend.app.execution import runtime_journal

    hers = _alices(client, flow, ran=False)
    tab = Tab(client, flow, sandbox, hers.pid, who)
    clean = tab.run("clean", [tab.run("rain").output])
    ran = _runs(counted)

    _needs(tab.run("depth", [clean.output]), "no-result")

    assert _runs(counted) == ran, "it counted as a run"
    assert runtime_journal.read_record(_key(getattr(flow.people, who)), hers.pid, "depth") is None


def test_a_widget_changed_above_says_so_and_changed_back_shows_the_result_again(client, flow, sandbox):
    hers = _alices(client, flow)
    tab = Tab(client, flow, sandbox, hers.pid)

    def run_all(hours: int) -> SimpleNamespace:
        rain = tab.run("rain", code=_rain(hours))
        return tab.run("depth", [tab.run("clean", [rain.output]).output])

    _needs(run_all(6), "changed")
    _shows(run_all(3), hers)


def test_a_node_between_that_still_holds_the_changed_result_says_so(client, flow, sandbox):
    """The widget is back and its node ran again alone, so clean, between the
    two, still has what the other value made."""
    hers = _alices(client, flow)
    tab = Tab(client, flow, sandbox, hers.pid)
    clean = tab.run("clean", [tab.run("rain", code=_rain(6)).output])
    assert tab.run("rain").output == hers.made["rain"]

    _needs(tab.run("depth", [clean.output]), "changed")


@pytest.mark.parametrize("again", [False, True], ids=["run-all", "shift-click"])
def test_with_save_on_and_a_change_above_it_says_so_and_saves_nothing(client, flow, sandbox, again):
    hers = _alices(client, flow)
    tab = Tab(client, flow, sandbox, hers.pid)
    clean = tab.run("clean", [tab.run("rain", code=_rain(6)).output])

    _needs(tab.run("depth", [clean.output], again=again, saveOutputDataset=True), "changed")

    assert _computed_datasets(flow.people.carol) == []


def test_its_own_code_changed_in_their_tab_says_so(client, flow, sandbox):
    hers = _alices(client, flow)

    answer = Tab(client, flow, sandbox, hers.pid).run("depth", [hers.made["clean"]], code=CODES["depth"] + " * 2")

    _needs(answer, "changed")


def test_a_node_above_that_alice_changed_and_has_not_run_says_so(client, flow, sandbox):
    """clean opens out of date, so carol's run makes it anew."""
    hers = _alices(client, flow)
    changed = CODES["clean"] + " + 1"
    _alice_saves(client, flow, hers.pid, _nodes(clean=changed))
    tab = Tab(client, flow, sandbox, hers.pid)
    clean = tab.run("clean", [tab.run("rain").output], code=changed)
    assert clean.asked == ["/exec"], clean

    _needs(tab.run("depth", [clean.output]), "changed")


def test_a_result_kept_before_curio_told_what_made_it_is_out_of_date_once_its_key_moves(client, flow, sandbox):
    """As the canvas marks it."""
    from utk_curio.backend.app.runs.models import KeptStepOutput
    from utk_curio.backend.extensions import db

    hers = _alices(client, flow)
    KeptStepOutput.query.filter_by(project_id=hers.pid).update({"made_from": None})
    db.session.commit()
    tab = Tab(client, flow, sandbox, hers.pid)
    _shows(tab.run("depth", [hers.made["clean"]]), hers)

    _install_a_package(flow.people.alice)

    _needs(tab.run("depth", [hers.made["clean"]]), "changed")


@pytest.mark.parametrize("carols", [TREES, TREES.replace(b"elm", b"ash"), None],
                         ids=["the-same-rows", "other-rows", "none"])
def test_a_run_above_that_read_another_copy_of_a_dataset_says_so(client, flow, sandbox, carols):
    """carol computes the loader again, by a Shift+click, from her account's
    copy of alice's dataset: one of the same rows and another time is the same
    dataset. Without a copy she cannot read it."""
    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

    trees = _import(client, flow.tokens["alice"], "trees.csv")
    call = f'curio_load_data("{trees}")'
    hers = _alices(client, flow, *_loading(call), ran=False)
    _listed(client, flow.tokens["alice"], hers.pid, trees)
    hers.made = _ran(client, flow, hers.pid)
    copy = _dataset_folder(flow.people.carol, trees)
    if carols is not None:
        shutil.copytree(_dataset_folder(flow.people.alice, trees), copy)
        rows = copy / load_dataset_manifest(copy).data_file
        rows.write_bytes(carols)
        os.utime(rows, (0, 0))
    tab = Tab(client, flow, sandbox, hers.pid)

    loaded = tab.run("load", code=f"# node load\nreturn {call}", again=True)

    read = [Path(path).resolve() for path in sandbox.bodies["load"]["dataset_paths"].values()]
    assert [path.is_relative_to(copy.resolve()) for path in read] == ([] if carols is None else [True]), read
    answer = tab.run("depth", [loaded.output])
    if carols == TREES:
        _shows(answer, hers)
    else:
        _needs(answer, "changed")


@pytest.mark.parametrize("call, shows", [("1", True), ("1 or curio_load_runs(None)", False)],
                         ids=["loads-nothing", "loads-a-servers-runs"])
def test_a_run_above_that_loads_a_servers_runs_says_so(client, flow, sandbox, call, shows):
    """Nothing tells what the server had when carol's own run asked it."""
    hers = _alices(client, flow, *_loading(call))
    tab = Tab(client, flow, sandbox, hers.pid)

    loaded = tab.run("load", code=f"# node load\nreturn {call}", again=True)

    answer = tab.run("depth", [loaded.output])
    _shows(answer, hers) if shows else _needs(answer, "changed")


@pytest.mark.parametrize("holding", [
    {"dataType": "outputs", "data": [{"dataType": "dataframe", "data": {"hours": [3]}}]},
    {"dataType": "dataframe", "data": {"hours": [3]}},
], ids=["a-layer-of-its-own", "rows-handed-on"])
def test_a_selection_a_data_pool_hands_on_counts_as_changed(client, flow, sandbox, holding):
    """The pool above holds its rows itself, and names no stored output."""
    hers = _alices(client, flow)

    answer = Tab(client, flow, sandbox, hers.pid).run("depth", input=holding, inputSlots=[0])

    _needs(answer, "changed")


#: What a page may tell of its runs that accounts for nothing, given what it should tell.
TOLD = {
    "nothing": lambda above: [],
    "no-list": lambda above: "rain, then clean",
    "no-runs": lambda above: [None, 3, {}, {"output": {}}, {"output": above[0]["output"]}],
    "a-run-that-reads-itself": lambda above: [
        {**above[0], "input": {"path": above[0]["output"], "dataType": "dataframe"}}, *above[1:],
    ],
    "one-missing": lambda above: above[:1],
    "too-many": lambda above: [
        *({**above[1], "output": f"art-other-{number}"} for number in range(10_000)), *above,
    ],
}


@pytest.mark.parametrize("told", list(TOLD))
def test_an_input_the_page_does_not_account_for_counts_as_changed(client, flow, sandbox, monkeypatch, told):
    """rain and clean ran again in carol's tab after a new version of Curio.
    Told of both, the server knows that nothing changed. What the page sends is
    text: the server reads a bounded part of it, and trusts none."""
    hers = _alices(client, flow)
    monkeypatch.setattr("utk_curio.__version__", "99.0.0")
    tab = Tab(client, flow, sandbox, hers.pid)
    clean = tab.run("clean", [tab.run("rain").output])

    _needs(tab.run("depth", [clean.output], told=TOLD[told]), "changed")


def test_a_look_up_that_fails_says_what_the_node_needs(client, flow, sandbox, monkeypatch):
    """Curio cannot tell then whether anything changed."""
    from utk_curio.backend.app.runs import kept

    hers = _alices(client, flow)

    def broken(_user_key):
        raise RuntimeError("the package store cannot be read")

    monkeypatch.setattr(kept, "packages_fingerprint", broken)

    _needs(Tab(client, flow, sandbox, hers.pid).run("depth", [hers.made["clean"]]), "changed")


def test_a_result_made_with_a_saved_key_stays_closed(client, flow, sandbox):
    """alice's key made it, so it is hers alone: to carol the node has none."""
    hers = _alices(client, flow)
    _made_with_alices_key(hers.pid, "depth")

    _needs(Tab(client, flow, sandbox, hers.pid).run("depth", [hers.made["clean"]]), "no-result")


def test_the_sandbox_is_not_asked_which_outputs_an_input_names(client, flow, sandbox):
    """clean's output is a dict, which can be a wrapper that names others."""
    sandbox.types["clean"] = "dict"
    hers = _alices(client, flow)
    tab = Tab(client, flow, sandbox, hers.pid)

    _shows(tab.run("depth", [hers.made["clean"]], kind="dict"), hers)

    clean = tab.run("clean", [tab.run("rain", code=_rain(6)).output])
    _needs(tab.run("depth", [clean.output], kind="dict"), "changed")


# ---------------------------------------------------------------------------
# How to get the package
# ---------------------------------------------------------------------------

def _published(flow, catalog: Path, major: int) -> None:
    """alice's Flood tools in the shared catalog, as its version *major*."""
    from utk_curio.backend.app.packages.repositories.store import package_dir

    folder = catalog / f"{TOOLS}@{major}"
    shutil.copytree(package_dir(flow.key, TOOLS_DIR), folder)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    manifest.update(version=f"{major}.0.0", compatibility={"major": major})
    _write(folder, {"manifest.json": json.dumps(manifest)})


@pytest.mark.parametrize("major, source", [(None, "owner"), (1, "catalog"), (2, "owner")],
                         ids=["not-in-it", "in-it", "another-major"])
def test_it_says_whether_the_shared_catalog_has_the_package(client, flow, sandbox, catalog, major, source):
    hers = _alices(client, flow, ran=False)
    if major is not None:
        _published(flow, catalog, major)
    tab = Tab(client, flow, sandbox, hers.pid)
    clean = tab.run("clean", [tab.run("rain").output])

    _needs(tab.run("depth", [clean.output]), "no-result", source)


@pytest.mark.parametrize("major, listed", [(None, False), (1, True), (2, False)],
                         ids=["not-in-it", "in-it", "another-major"])
def test_the_list_of_the_dataflows_packages_says_whether_the_catalog_has_each(client, flow, catalog, major, listed):
    """The canvas reads it there for a node whose package has a backend of its
    own, which asks the server to run nothing."""
    hers = _alices(client, flow, ran=False)
    if major is not None:
        _published(flow, catalog, major)

    resp = client.get(f"/api/packages/dataflows/{hers.pid}", headers=auth_headers(flow.tokens["carol"]))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    [row] = [row for row in resp.get_json()["packages"] if row["dirName"] == TOOLS_DIR]
    assert row.get("inCatalog") is listed, row


@pytest.mark.parametrize("in_the_catalog", [False, True], ids=["only-alice-has-it", "the-catalog-has-it"])
def test_a_hosted_guest_is_told_to_sign_in_whoever_has_the_package(
    client, db, flow, sandbox, catalog, monkeypatch, in_the_catalog,
):
    """A guest of a Curio started with ``--deploy``. With nothing changed it
    gets the stored result, as anyone with the link."""
    from utk_curio.backend import config
    from utk_curio.backend.app.users.models import User, UserSession

    guest = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(guest)
    db.session.flush()
    flow.tokens["guest"] = "guest-token-for-tests"
    db.session.add(UserSession(user_id=guest.id, token=flow.tokens["guest"]))
    db.session.commit()
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    hers = _alices(client, flow)
    if in_the_catalog:
        _published(flow, catalog, 1)
    tab = Tab(client, flow, sandbox, hers.pid, "guest")
    _shows(tab.run("depth", [hers.made["clean"]]), hers)
    clean = tab.run("clean", [tab.run("rain", code=_rain(6)).output])

    _needs(tab.run("depth", [clean.output]), "changed", "guest")


def test_a_node_of_a_models_package_names_the_model(client, flow, sandbox):
    trees = {"id": "trees", "type": f"{FLOOD_MODEL}/run", "content": "# node trees\nreturn 1"}
    hers = _alices(client, flow, [trees], [], packages=[f"{FLOOD_MODEL}@1"], ran=False)

    answer = Tab(client, flow, sandbox, hers.pid).run("trees", code=trees["content"], node_type=trees["type"])

    _needs(answer, "no-result", package={"id": FLOOD_MODEL, "kind": "model", "name": FLOOD_MODEL})


def test_once_carol_adds_the_package_the_node_runs_with_her_copy(client, flow, sandbox):
    """On the page as it is: each run asks whether her account has it."""
    hers = _alices(client, flow)
    tab = Tab(client, flow, sandbox, hers.pid)
    clean = tab.run("clean", [tab.run("rain", code=_rain(6)).output])
    _needs(tab.run("depth", [clean.output]), "changed")

    _tools_package(_key(flow.people.carol))
    ran = tab.run("depth", [clean.output])

    assert ran.asked == ["/exec"] and ran.output, ran
    assert sandbox.bodies["depth"]["package_modules"] == {
        "root": _sources(_key(flow.people.carol), TOOLS_DIR), "names": ["flood_helpers"],
    }


# ---------------------------------------------------------------------------
# Which nodes, and whose runs
# ---------------------------------------------------------------------------

#: The nodes of a package of alice's, by the template each is of, and whether
#: it runs with nothing of its package, as the canvas says of the same nodes
#: (``runsWithoutItsPackage``, ``tests/registry/declaredNodesCases.test.ts``).
#: Each draws or hands on its input; every other has code to run.
RUNS_WITHOUT_ITS_PACKAGE = {
    "pool": True, "chart": True, "table": True, "map": True,
    "data-pool": False, "vis-vega": False, "retouch": False, "script": False, "download": False, "bare": False,
    "missing": False,
}


@pytest.mark.parametrize("template, without", [
    pytest.param(template, without, id=f"{template}-{'runs-without' if without else 'needs'}-its-package")
    for template, without in RUNS_WITHOUT_ITS_PACKAGE.items()
])
def test_the_server_tells_the_nodes_that_need_their_package_as_the_canvas_does(
    client, flow, sandbox, template, without,
):
    """The packages are those of ``registry/declaredNodes.cases.json``. guard
    for a pool, a chart, a table and a map: a request for one goes on as
    before."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    cases = REPO / "utk_curio" / "frontend" / "urban-workflows" / "src" / "registry" / "declaredNodes.cases.json"
    [acme] = json.loads(cases.read_text(encoding="utf-8"))["packages"]
    _write(user_packages_dir(flow.key) / "acme.tools@1", {"manifest.json": json.dumps(acme)})
    script = template == "script"
    node = {"id": "step", "type": f"acme.tools/{template}", "content": f"{'//' if script else '#'} node step\nreturn 1"}
    hers = _alices(client, flow, [node], [], packages=["acme.tools@1"], ran=False)

    answer = Tab(client, flow, sandbox, hers.pid).run(
        "step", code=node["content"], node_type=node["type"], script=script,
    )

    if without:
        assert answer.asked == ["/exec"] and answer.output and not answer.reply.get("missingModule"), answer
    else:
        _needs(answer, "no-result", package={"id": "acme.tools", "kind": "node", "name": "Acme tools"})


@pytest.mark.parametrize("who", ["alice", "bob"])
def test_alices_run_and_her_editors_run_the_node_with_her_copy(client, flow, sandbox, who):
    """guard: with nothing stored, and again on a Shift+click."""
    hers = _alices(client, flow, ran=False)
    tab = Tab(client, flow, sandbox, hers.pid, who)
    clean = tab.run("clean", [tab.run("rain").output])

    for again in (False, True):
        sandbox.bodies.clear()
        ran = tab.run("depth", [clean.output], again=again)
        assert "/exec" in ran.asked and ran.output and not ran.reply.get("missingModule"), ran
        assert sandbox.bodies["depth"]["package_modules"] == {
            "root": _sources(flow.key, TOOLS_DIR), "names": ["flood_helpers"],
        }


def test_a_dashboards_step_runs_the_node_with_alices_copy(client, flow, sandbox, monkeypatch):
    """guard: a visitor's page, signed in to nothing, has the dashboard's nodes
    run in alice's name."""
    from utk_curio.backend import config
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.tests.test_runs.test_dashboard_viewer_runs import _wait

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    viewer.reset()
    chart = {"id": "chart", "type": "curio.builtin/vis-vega", "content": "{}", "dashboardPinned": True}
    hers = _alices(client, flow, [*_nodes(), chart], [*EDGES, _edge("depth", "chart")], ran=False)

    started = client.post(f"/api/projects/{hers.pid}/dashboard/runs", data=json.dumps({"values": {}}),
                          headers={"Content-Type": "application/json"})

    assert started.status_code == 202, started.get_data(as_text=True)
    _wait(started.get_json()["runId"])
    assert sorted(sandbox.bodies) == ["clean", "depth", "rain"]
    assert sandbox.bodies["depth"]["package_modules"] == {
        "root": _sources(flow.key, TOOLS_DIR), "names": ["flood_helpers"],
    }


def test_a_node_of_a_package_alice_lacks_too_is_run_as_before(client, flow, sandbox):
    """guard: she has no copy to speak of, and nobody to ask for one."""
    gone = {"id": "gone", "type": "ai.test.gone/step", "content": "# node gone\nreturn 1"}
    hers = _alices(client, flow, [gone], [], packages=["ai.test.gone@1"], ran=False)

    answer = Tab(client, flow, sandbox, hers.pid).run("gone", code=gone["content"], node_type=gone["type"])

    assert answer.asked == ["/exec"] and answer.output and not answer.reply.get("missingModule"), answer
