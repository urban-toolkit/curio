"""What an invited editor's change to the owner's dataflow puts within reach of
his runs: nothing of hers.

alice owns a dataflow that uses, of her store, her street trees (its
``datasets`` list them), her package ``ai.test.flood-tools@1`` (its lockfile
names it, and its ``helpers`` node imports the module the package ships) and her
model ``ai.test.flood-model@1`` (bound to its ``flood`` node). Her store also
holds what the dataflow does not use: her salaries, Rasterization (``curio.rasterization@1``)
and a second model, ``ai.test.private-model@1``, which the code of its
``private`` and ``private-2`` nodes names though no node is bound to it. bob is
an editor she invited; his store holds his bus stops, his package
``ai.test.bobs-tools@1`` and his model ``ai.test.bobs-model@1``.

A change of bob's that puts another item of alice's in the dataflow's lists
(its datasets, collections among them, its lockfile, a node of a package, a
model bound to a node),
made in his tab or by an agent run he asked for, does not put it within reach
of his runs: a play, a run on the server and his agent's run read it from his
own store, which does not hold it, and his chat holds none of the skills of a
package of hers he added. Once alice puts it in herself (her tab, Add to
project or to all projects, an agent run she asked for), his runs read it from
her store, a package his node already counted in or his change named in her
lockfile among them. Her add of another package, her removal of one and a
script's save of the whole dataflow write out a lockfile that read as the
packages of the nodes, his node's among them, and put none of those within
his reach. His own items and the shared catalog's load as before, and alice's
runs read all of hers.

A change of his tab's that waits for one of hers does not either. yrs holds a
struct whose dependency is missing, and a deletion of what the doc does not hold
yet, until a later update brings it, and lands it in that update's transaction.
Every tab can name alice's next key ahead (her tab's client id and next clock),
and the server's next write too, so his tab can make a change land in a
transaction of hers: such a transaction took in more than its own input carried,
and is no one's. Her record gains nothing from it, his runs read nothing of hers
it named, no point of the history named after her holds it, and her tab gets it
as every other tab does. A transaction that took in only what its tab sent is
the tab's as before: a sync after a reconnect that carries another tab's change
with hers, an agent's write for her among tabs that type, and two tabs' updates
in one batch (``test_collaboration/test_doc_batches.py``).

A tab is a pycrdt doc syncing over a Flask-SocketIO test client
(``test_collaboration/_ydoc_client.py``). Each change it makes is written into
the server's doc over its socket, and the doc is then written to the spec, as
the server does a second after the change. The sandbox is a fake behind
``node_exec.sandbox_request``, and an agent's run reaches a fake behind
``runner._http_exec``. The module is here, beside the other runs' tests, for
their database in a file: a run on the server writes from threads of its own.
"""
from __future__ import annotations

import copy
import io
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

REPO = Path(__file__).resolve().parents[4]
TOOLS = "ai.test.flood-tools"
TOOLS_DIR = f"{TOOLS}@1"
BOBS_TOOLS = "ai.test.bobs-tools"
BOBS_DIR = f"{BOBS_TOOLS}@1"
GAUGES = "ai.test.gauge-tools"
GAUGES_DIR = f"{GAUGES}@1"
RAIN = "ai.test.rain-tools"
RAIN_DIR = f"{RAIN}@1"
FLOOD_MODEL = "ai.test.flood-model"
PRIVATE_MODEL = "ai.test.private-model"
BOBS_MODEL = "ai.test.bobs-model"
RASTERIZATION_DIR = "curio.rasterization@1"
BUILTIN = "curio.builtin/python-computation"
COORD = "agent.curio.node-builder@1"
ATTACHMENT = "att-editor-additions"
HUB_ID = "data.test.street-lights"
TREES = b"tree,species\n1,elm\n2,oak\n"
SALARIES = b"name,salary\nalice,100\n"
BUS_STOPS = b"stop,routes\nClark,22\n"
LIGHTS = b"light,watts\n1,40\n"
BOB_TOKEN = "bob-token-for-tests"
#: Each node a test runs: its type, and its code after a first line that names
#: it in what the sandbox is sent.
NODES = {
    "helpers": (f"{TOOLS}/depth", "from flood_helpers import depth\nreturn depth(2)\n"),
    "flood": (BUILTIN, f'model = curio_load_model("{FLOOD_MODEL}")\nreturn 1\n'),
    "private": (BUILTIN, f'model = curio_load_model("{PRIVATE_MODEL}")\nreturn 1\n'),
    "private-2": (BUILTIN, f'model = curio_load_model("{PRIVATE_MODEL}")\nreturn 2\n'),
    "calc": ("curio.rasterization/raster-calculator@1", "return 1\n"),
    "calc-2": ("curio.rasterization/raster-calculator@1", "return 2\n"),
    "bobs": (f"{BOBS_TOOLS}/count@1", "from bobs_helpers import count\nreturn count()\n"),
    "bobs-model": (BUILTIN, f'model = curio_load_model("{BOBS_MODEL}")\nreturn 1\n'),
    "gauge": (f"{GAUGES}/reading@1", "from gauge_helpers import reading\nreturn reading()\n"),
    "rain": (f"{RAIN}/rainfall@1", "from rain_helpers import rainfall\nreturn rainfall()\n"),
}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _code(node_id: str) -> str:
    return f"# node {node_id}\n{NODES[node_id][1]}"


def _node(node_id: str, **metadata) -> dict:
    """The node *node_id* as a dataflow's Trill holds it."""
    node = {"id": node_id, "type": NODES[node_id][0], "content": _code(node_id), "in": "DEFAULT",
            "out": "DEFAULT", "goal": "", "x": 0, "y": 0}
    if metadata:
        node["metadata"] = metadata
    return node


def _key(user) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(user)


def _account(db, username: str, token: str):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=token))
    db.session.commit()
    return user


def _write(folder: Path, files: dict) -> None:
    for relative, text in files.items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _package(key: str, package_id: str, template: str, module: str, source: str) -> None:
    """A package of the store *key* as an install leaves it: one Python node
    and the module beside it."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    _write(user_packages_dir(key) / f"{package_id}@1", {
        "manifest.json": json.dumps({
            "id": package_id, "version": "1.0.0", "name": package_id, "publisher": "Test", "license": "MIT",
            "compatibility": {"major": 1}, "dependencies": {"packages": {}, "python": {}, "js": {}},
            "templates": [{
                "id": template, "label": template.title(), "category": "computation", "engine": "python",
                "editor": "code", "behavior": "code", "hasCode": True, "inputPorts": [],
                "outputPorts": [{"types": ["JSON"], "cardinality": "1"}], "source": f"sources/{template}.py",
            }],
        }),
        f"sources/{template}.py": "return 1\n",
        f"sources/{module}.py": source,
    })


def _model_package(key: str, package_id: str) -> None:
    """A model package of the store *key*, holding its weights."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    folder = user_packages_dir(key) / f"{package_id}@1"
    _write(folder, {"manifest.json": json.dumps({
        "id": package_id, "version": "1.0.0", "name": package_id, "publisher": "Test", "license": "MIT",
        "compatibility": {"major": 1}, "kind": "model",
        "templates": [{"id": "run", "label": "Run", "category": "computation", "engine": "python",
                       "editor": "code", "inputPorts": [], "outputPorts": [{"types": ["JSON"]}]}],
        "model": {"type": "node-regression", "runtime": "onnx", "entry": "models/w.onnx",
                  "labels": [], "license": "MIT", "sizeBytes": 16},
    })})
    (folder / "models").mkdir()
    (folder / "models" / "w.onnx").write_bytes(b"not-a-real-model")


def _import(client, token: str, name: str, body: bytes) -> dict:
    """A file imported into the Data Catalog of the account *token* signs in."""
    resp = client.post("/api/datasets/import", headers=_auth(token),
                       data={"file": (io.BytesIO(body), name)}, content_type="multipart/form-data")
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()


def _ref(item: dict, installed_at: str = "2000-01-01T00:00:00Z") -> dict:
    """A ref of a dataflow's ``datasets`` to the dataset *item*, as Add to
    project writes one, *installed_at* a time no install of a test writes."""
    return {"datasetId": item["id"], "dirName": item["dirName"], "origin": "imported",
            "producerNodeId": None, "consumerNodeIds": [], "installedAt": installed_at}


def _dataflow(client, key: str, token: str, *, packages: list, datasets: list) -> str:
    """alice's dataflow, as her tab and her Data Catalog leave it: the
    ``helpers`` node of her package, the ``flood`` node her model is bound
    to, the ``private`` and ``private-2`` nodes whose code names her second
    model, the lockfile *packages*, the refs *datasets*, and an agent
    attached to ``flood``; its id."""
    from utk_curio.backend.app.projects import storage as projects_storage

    resp = client.post("/api/projects", json={
        "name": "Flood check", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": [],
    }, headers=_auth(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    pid = resp.get_json()["id"]
    spec = projects_storage.read_spec(key, pid)
    dataflow = spec["dataflow"]
    dataflow["nodes"] = [_node("helpers"), _node("flood", modelRefs=[{"id": FLOOD_MODEL}]),
                         _node("private"), _node("private-2")]
    dataflow["edges"] = []
    dataflow["packages"] = packages
    dataflow["datasets"] = datasets
    dataflow["agentAttachments"] = [{
        "attachmentId": ATTACHMENT, "coord": COORD, "target": {"kind": "node", "targetId": "flood"},
    }]
    projects_storage.write_spec(key, pid, spec)
    return pid


@pytest.fixture(autouse=True)
def _rooms():
    from utk_curio.backend.app.collaboration import room_state

    room_state.reset_for_tests()
    yield
    room_state.reset_for_tests()


@pytest.fixture()
def flow(client, db, user_and_token):
    """alice's dataflow, which uses her street trees, her package and her
    first model, the rest of her store and bob's own items, and bob invited
    to edit it."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir
    from utk_curio.backend.app.projects import access

    alice, alice_token = user_and_token
    bob = _account(db, "bob", BOB_TOKEN)
    key, bob_key = _key(alice), _key(bob)
    _package(key, TOOLS, "depth", "flood_helpers", "def depth(value):\n    return value * 2\n")
    _package(bob_key, BOBS_TOOLS, "count", "bobs_helpers", "def count():\n    return 3\n")
    for store, model in ((key, FLOOD_MODEL), (key, PRIVATE_MODEL), (bob_key, BOBS_MODEL)):
        _model_package(store, model)
    shutil.copytree(REPO / "packages" / RASTERIZATION_DIR, user_packages_dir(key) / RASTERIZATION_DIR)
    trees = _import(client, alice_token, "trees.csv", TREES)
    salaries = _import(client, alice_token, "salaries.csv", SALARIES)
    bus_stops = _import(client, BOB_TOKEN, "bus_stops.csv", BUS_STOPS)
    pid = _dataflow(client, key, alice_token, packages=[TOOLS_DIR], datasets=[_ref(trees)])
    access.add_editor(alice, pid, "bob")
    return SimpleNamespace(
        pid=pid, key=key, bob_key=bob_key, alice=alice, bob=bob,
        tokens={"alice": alice_token, "bob": BOB_TOKEN},
        trees=trees, salaries=salaries, bus_stops=bus_stops,
    )


@pytest.fixture()
def sandbox(monkeypatch):
    """The sandbox: every request's body, in order (``sent``), and the last
    one of each node, by the name its code's first line gives (``bodies``).
    Each run is answered at once, with an output."""
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.runs import jobs

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    state = SimpleNamespace(sent=[], bodies={})

    def fake_call(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        state.sent.append(body)
        if "# node " in body["code"]:
            state.bodies[body["code"].split("# node ", 1)[1].split("\n", 1)[0]] = body
        resp = MagicMock()
        resp.json.return_value = {"stdout": [], "stderr": "", "output": {"path": "art", "dataType": "str"}}
        return resp

    monkeypatch.setattr(node_exec, "sandbox_request", fake_call)
    return state


# ---------------------------------------------------------------------------
# Tabs, runs and what they read
# ---------------------------------------------------------------------------

def _tab(app, flow, who: str, client_id=None):
    """A tab of alice's dataflow signed in as *who*, synced with its doc; its
    doc's client id *client_id*, when given."""
    from utk_curio.backend.tests.test_collaboration._ydoc_client import synced_tab

    return synced_tab(app, flow.tokens[who], flow.pid, client_id)


def _edit(tab, edit) -> None:
    """The tab's change to the dataflow: *edit*, a function of the Trill
    dataflow the tab holds, written into its doc as a canvas writes what
    changed (``doc_mapping.apply_dataflow``) and sent over its socket. The
    server's doc is then written to the spec."""
    from utk_curio.backend.app.collaboration import dataflow_docs, doc_mapping

    tab.pump()

    def change(doc):
        base = doc_mapping.doc_to_dataflow(doc)
        target = copy.deepcopy(base)
        edit(target)
        doc_mapping.apply_dataflow(doc, base, target)

    acks = tab.edit(change)
    assert acks and all(ack.get("ok") is True for ack in acks), acks
    assert dataflow_docs.flush(tab.project_id), "the server's doc held no change to write"


def _with_node(*nodes: dict):
    def edit(dataflow: dict) -> None:
        dataflow["nodes"] = [*dataflow.get("nodes", []), *nodes]

    return edit


def _bound(node_id: str, model: str):
    """A change that binds *model* to the node *node_id*, as a model dropped
    onto the node does."""

    def edit(dataflow: dict) -> None:
        node = next(node for node in dataflow["nodes"] if node["id"] == node_id)
        node.setdefault("metadata", {})["modelRefs"] = [{"id": model}]

    return edit


def _on_disk(flow) -> dict:
    from utk_curio.backend.app.projects import storage as projects_storage

    return projects_storage.read_spec(flow.key, flow.pid)["dataflow"]


def _play(client, flow, sandbox, who: str, node_id: str) -> dict:
    """*who*'s play of the node *node_id* of alice's dataflow: what it sent the
    sandbox."""
    sent = len(sandbox.sent)
    resp = client.post("/processPythonCode", json={
        "code": _code(node_id), "nodeType": NODES[node_id][0], "dataflowId": flow.pid,
        "input": {"path": "", "dataType": "str"}, "saveOutputDataset": False,
    }, headers=_auth(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert len(sandbox.sent) == sent + 1, "the play reached no sandbox"
    return sandbox.sent[-1]


def _loaded(client, flow, sandbox, who: str, *items: dict) -> dict:
    """The datasets *items* that *who*'s run of a node loading each one on
    alice's dataflow resolved, by id: ``{id: file}``."""
    code = "".join(f'    d{i} = curio_load_data("{item["id"]}")\n' for i, item in enumerate(items))
    sent = len(sandbox.sent)
    resp = client.post("/processPythonCode", json={
        "code": code + "    return d0\n", "nodeType": "PYTHON_COMPUTATION", "dataflowId": flow.pid,
        "input": {"path": "", "dataType": "str"}, "saveOutputDataset": False,
    }, headers=_auth(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert len(sandbox.sent) == sent + 1, "the run reached no sandbox"
    return sandbox.sent[-1]["dataset_paths"]


def _server_run(client, flow, sandbox, who: str, *node_ids: str) -> dict:
    """*who*'s run on the server of the nodes *node_ids* of alice's dataflow,
    to its end: what each node sent the sandbox, by its id."""
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.extensions import db

    for node_id in node_ids:
        sandbox.bodies.pop(node_id, None)
    resp = client.post(f"/api/projects/{flow.pid}/runs", json={"targets": list(node_ids)},
                       headers=_auth(flow.tokens[who]))
    assert resp.status_code == 202, resp.get_data(as_text=True)
    job = jobs.REGISTRY.get_job(resp.get_json()["id"])
    job.thread.join(timeout=30)
    assert not job.thread.is_alive()
    # End this thread's read, so it sees what the run's threads committed.
    db.session.rollback()
    missing = set(node_ids) - set(sandbox.bodies)
    assert not missing, f"the run sent the sandbox nothing for {sorted(missing)}; it ran {sorted(sandbox.bodies)}"
    return {node_id: sandbox.bodies[node_id] for node_id in node_ids}


def _agent_run(client, flow, monkeypatch, who: str, node_id: str) -> dict:
    """*who*'s agent runs alice's dataflow through the node *node_id*, as its
    chat's Run node does, on the run's own thread: what that node sent the
    sandbox."""
    sent: list = []

    def _exec(_endpoint, payload):
        sent.append(payload)
        return {"stdout": [], "stderr": "", "output": {"path": f"art-{len(sent)}", "dataType": "str"}}

    monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", _exec)
    resp = client.post(f"/api/agents/projects/{flow.pid}/attachments/{ATTACHMENT}/run-node",
                       json={"nodeId": node_id}, headers=_auth(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    events = []
    for block in resp.get_data(as_text=True).strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    name, done = events[-1]
    assert name == "done" and done["ok"] is True, events
    (payload,) = [p for p in sent if f"# node {node_id}\n" in p["code"]]
    return payload


def _agents_change(app, flow, who: str, edit) -> None:
    """A change the agent attached to alice's dataflow makes for *who*, who
    asked for it: *edit*, written through the dataflow's doc by the agent, as
    the account the agents' code names who asks (``spec_reads._agent_actor``)."""
    from flask import g

    from utk_curio.backend.app.agents.application import spec_reads
    from utk_curio.backend.app.collaboration import dataflow_docs

    with app.test_request_context():
        g.user = getattr(flow, who)
        spec = dataflow_docs.live(flow.key, flow.pid)
        edit(spec["dataflow"])
        actor = spec_reads._agent_actor(flow.key, spec, ATTACHMENT, "plan")
        written = dataflow_docs.write(flow.key, flow.pid, spec, actor)
        assert written.wrote


def _owners_model(client, flow) -> None:
    """alice's LLM configuration, which her agents answer with whoever asks
    them; its key is a stand-in, no real key."""
    resp = client.post("/api/agents/llm/configs", json={
        "label": "Owner's model", "apiType": "openai_compatible", "baseUrl": "https://llm.example.test/v1",
        "apiKey": "not-a-real-llm-key-alice", "model": "owners-model",
    }, headers=_auth(flow.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    resp = client.put("/api/agents/llm/default", json={"configId": resp.get_json()["config"]["id"]},
                      headers=_auth(flow.tokens["alice"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)


def _chat_skills(client, flow, who: str) -> list:
    """The skills *who*'s next chat run on alice's dataflow lists, by name."""
    resp = client.get(f"/api/agents/projects/{flow.pid}/attachments/{ATTACHMENT}/skills",
                      headers=_auth(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return [skill["name"] for skill in resp.get_json()["skills"]]


def _strings(value) -> list:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in _strings(item)]
    return []


def _told(client, flow, monkeypatch, who: str) -> str:
    """What the model is told in *who*'s chat run on alice's dataflow, the
    owner's model answering with a scripted reply: every text of each call's
    messages and options. As in the agents' suite (``test_agents/conftest.py``),
    the endpoint is never asked whether it calls tools natively: the run
    speaks the fenced protocol, whose system turn lists the chat's skills."""
    from utk_curio.backend.app.agents.application.turns import titles
    from utk_curio.backend.app.agents.infrastructure import providers

    calls: list = []

    def _model(config, messages, **kwargs):
        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        calls.append("\n".join(_strings([messages, kwargs])))
        return "Here is what the node does."

    monkeypatch.setattr(providers, "probe_native_tools",
                        lambda config, usage_out=None: (None, "not asked in the test suite", "unanswered"))
    monkeypatch.setattr(providers, "run_chat_turn", _model)
    resp = client.post(f"/api/agents/projects/{flow.pid}/attachments/{ATTACHMENT}/run",
                       json={"message": "What does this node do?"}, headers=_auth(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert calls, "the chat asked its model nothing"
    return "\n".join(calls)


def _rasterization_skill(flow):
    """A skill alice's copy of Rasterization ships, as a run reads it."""
    from utk_curio.backend.app.agents.domain import skills as skill_format
    from utk_curio.backend.app.packages.repositories.store import package_dir

    folders = sorted(path for path in (package_dir(flow.key, RASTERIZATION_DIR) / "skills").iterdir() if path.is_dir())
    assert folders, "Rasterization ships no skill"
    return skill_format.parse(folders[0])


def _sources(key: str, dir_name: str) -> str:
    from utk_curio.backend.app.packages.repositories.store import package_dir

    return str(package_dir(key, dir_name) / "sources")


def _folder(key: str, dir_name: str) -> str:
    from utk_curio.backend.app.packages.repositories.store import package_dir

    return str(package_dir(key, dir_name))


def _collection(user, tmp_path, monkeypatch) -> dict:
    """A collection of *user*'s Data Catalog, added as the Discovery Catalog
    adds one (``StorageAcquire._add_collection``), its index the shipped
    noise recordings', its source the committed Discovery Catalog's; the
    catalog item."""
    import uuid

    from utk_curio.backend.app.datasets.service import DatasetCatalogService
    from utk_curio.backend.app.discovery.infrastructure import storage as discovery_storage

    monkeypatch.setenv(discovery_storage.ENV_ROOT, str(REPO / "discovery"))
    noise = REPO / "datasets" / "data.curio.storage-noise@1"
    manifest = json.loads((noise / "manifest.json").read_text(encoding="utf-8"))
    staged = tmp_path / f"index-{uuid.uuid4().hex}.parquet"
    shutil.copyfile(noise / "data" / "index.parquet", staged)
    return DatasetCatalogService(user)._mutations._install_imported_path(
        staged, "index.parquet", "collection", title=manifest["name"],
        discovery_source=manifest["discoverySource"], row_count=manifest["rowCount"],
        collection=manifest["collection"],
    )


def _collection_run(client, flow, sandbox, who: str, item: dict) -> dict:
    """*who*'s run of a node that loads the collection *item* on alice's
    dataflow: what it sent the sandbox."""
    sent = len(sandbox.sent)
    resp = client.post("/processPythonCode", json={
        "code": f'    c0 = curio_load_collection("{item["id"]}")\n    return c0\n',
        "nodeType": "PYTHON_COMPUTATION", "dataflowId": flow.pid,
        "input": {"path": "", "dataType": "str"}, "saveOutputDataset": False,
    }, headers=_auth(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert len(sandbox.sent) == sent + 1, "the run reached no sandbox"
    return sandbox.sent[-1]


def _hub_dataset(tmp_path, monkeypatch) -> dict:
    """A dataset of the shared catalog, which every account browses."""
    from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest, write_manifest

    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    folder = catalog / f"{HUB_ID}@1"
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "lights.csv").write_bytes(LIGHTS)
    write_manifest(DatasetManifest(
        id=HUB_ID, name="Street lights", version="1.0.0", format="csv", description="",
        publisher="Curio", license="MIT", tags=["lights"], data_file="data/lights.csv", major=1,
    ), folder)
    return {"id": HUB_ID}


# ---------------------------------------------------------------------------
# Each kind of item an editor's tab puts in, and the owner after him
# ---------------------------------------------------------------------------

def test_a_dataset_of_hers_an_editor_lists_loads_in_his_runs_only_once_she_adds_it(
    app, client, flow, sandbox, tmp_path, monkeypatch,
):
    """bob's tab lists alice's salaries in her dataflow's datasets. His run
    loads her street trees, his own bus stops and the shared catalog's street
    lights, and not her salaries, which his listing of the dataflow does not
    show either; alice's run loads them. Once alice adds them herself, with
    Add to project, bob's run loads them from her store."""
    hub = _hub_dataset(tmp_path, monkeypatch)
    bob = _tab(app, flow, "bob")
    _edit(bob, lambda dataflow: dataflow["datasets"].append(_ref(flow.salaries)))
    assert _ref(flow.salaries) in _on_disk(flow)["datasets"]

    paths = _loaded(client, flow, sandbox, "bob", flow.trees, flow.bus_stops, hub, flow.salaries)
    assert set(paths) == {flow.trees["id"], flow.bus_stops["id"], HUB_ID}, f"bob's run resolved {paths}"
    listed = client.get(f"/api/datasets/catalog?dataflowId={flow.pid}", headers=_auth(BOB_TOKEN))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    assert flow.salaries["id"] not in {item["id"] for item in listed.get_json()["items"]}
    assert set(_loaded(client, flow, sandbox, "alice", flow.salaries)) == {flow.salaries["id"]}

    resp = client.post(f"/api/dataflows/{flow.pid}/datasets/install", json={"datasetId": flow.salaries["id"]},
                       headers=_auth(flow.tokens["alice"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    paths = _loaded(client, flow, sandbox, "bob", flow.salaries)
    assert set(paths) == {flow.salaries["id"]}, f"bob's run resolved {paths}"
    assert Path(paths[flow.salaries["id"]]).read_bytes() == SALARIES


def test_a_collection_of_hers_an_editor_lists_loads_in_his_runs_only_once_she_adds_it(
    app, client, flow, sandbox, tmp_path, monkeypatch,
):
    """bob's tab lists a collection of alice's Data Catalog in her dataflow's
    datasets. His run of a node that loads it gets neither its index nor its
    files, while alice's run gets both. Once alice adds it herself, with Add
    to project, bob's run gets it from her store."""
    collection = _collection(flow.alice, tmp_path, monkeypatch)
    _edit(_tab(app, flow, "bob"), lambda dataflow: dataflow["datasets"].append(_ref(collection)))
    assert _ref(collection) in _on_disk(flow)["datasets"]

    body = _collection_run(client, flow, sandbox, "bob", collection)
    assert body["collections"] == {}, f"bob's run resolved the collections {body['collections']}"
    assert collection["id"] not in body["dataset_paths"]
    assert set(_collection_run(client, flow, sandbox, "alice", collection)["collections"]) == {collection["id"]}

    resp = client.post(f"/api/dataflows/{flow.pid}/datasets/install", json={"datasetId": collection["id"]},
                       headers=_auth(flow.tokens["alice"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = _collection_run(client, flow, sandbox, "bob", collection)
    assert set(body["collections"]) == {collection["id"]}, f"bob's run resolved the collections {body['collections']}"
    assert collection["id"] in body["dataset_paths"]


def test_a_package_of_hers_an_editor_adds_runs_from_her_store_only_once_she_adds_it(
    app, client, flow, sandbox, monkeypatch,
):
    """bob's tab adds a node of alice's Rasterization and Rasterization to the lockfile, and a
    node of his own package. His play, his run on the server and his agent's
    run of the Rasterization node get none of her Rasterization's modules, and his own node
    gets his package's; her play of it gets hers. Once alice adds a node of
    Rasterization herself, bob's play of his Rasterization node gets her Rasterization's modules."""
    bob = _tab(app, flow, "bob")

    def edit(dataflow: dict) -> None:
        dataflow["nodes"].extend([_node("calc"), _node("bobs")])
        dataflow["packages"] = [*dataflow["packages"], RASTERIZATION_DIR]

    _edit(bob, edit)
    assert RASTERIZATION_DIR in _on_disk(flow)["packages"]

    assert _play(client, flow, sandbox, "bob", "calc").get("package_modules") is None
    assert _server_run(client, flow, sandbox, "bob", "calc")["calc"].get("package_modules") is None
    assert _agent_run(client, flow, monkeypatch, "bob", "calc").get("package_modules") is None
    assert _play(client, flow, sandbox, "bob", "bobs").get("package_modules") == {
        "root": _sources(flow.bob_key, BOBS_DIR), "names": ["bobs_helpers"],
    }
    hers = _sources(flow.key, RASTERIZATION_DIR)
    assert _play(client, flow, sandbox, "alice", "calc")["package_modules"]["root"] == hers

    _edit(_tab(app, flow, "alice"), _with_node(_node("calc-2")))
    assert _play(client, flow, sandbox, "bob", "calc")["package_modules"]["root"] == hers


def test_a_node_of_a_package_only_she_holds_runs_without_her_modules_when_an_editor_adds_it(
    app, client, flow, sandbox,
):
    """On a dataflow of alice's whose lockfile is empty, so it uses the
    package of each node on its canvas, bob's tab adds a node of her Rasterization. His
    play of it gets none of her Rasterization's modules, while his play of her
    ``helpers`` node gets her package's; her play of his node gets her
    Rasterization's."""
    from utk_curio.backend.app.projects import access

    flow.pid = _dataflow(client, flow.key, flow.tokens["alice"], packages=[], datasets=[])
    access.add_editor(flow.alice, flow.pid, "bob")
    _edit(_tab(app, flow, "bob"), _with_node(_node("calc")))
    assert not _on_disk(flow).get("packages"), "the dataflow's lockfile names a package"

    assert _play(client, flow, sandbox, "bob", "calc").get("package_modules") is None
    assert _play(client, flow, sandbox, "bob", "helpers").get("package_modules") == {
        "root": _sources(flow.key, TOOLS_DIR), "names": ["flood_helpers"],
    }
    assert _play(client, flow, sandbox, "alice", "calc")["package_modules"]["root"] == _sources(flow.key, RASTERIZATION_DIR)


def _counted_in_by_his_node(app, client, flow, sandbox) -> None:
    """alice's gauge package, which her store alone holds, and a dataflow of
    hers whose lockfile is empty, so it uses the package of each node on its
    canvas. bob's tab adds a node of the package: the dataflow then reads as
    using it already, while bob's play of his node gets none of its modules."""
    from utk_curio.backend.app.projects import access

    _package(flow.key, GAUGES, "reading", "gauge_helpers", "def reading():\n    return 4\n")
    flow.pid = _dataflow(client, flow.key, flow.tokens["alice"], packages=[], datasets=[])
    access.add_editor(flow.alice, flow.pid, "bob")
    _edit(_tab(app, flow, "bob"), _with_node(_node("gauge")))
    assert not _on_disk(flow).get("packages"), "the dataflow's lockfile names a package"
    listed = client.get(f"/api/packages/projects/{flow.pid}", headers=_auth(flow.tokens["alice"]))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    assert GAUGES_DIR in listed.get_json()["packages"], "his node does not count her package in"
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") is None


def test_a_package_she_adds_to_a_dataflow_his_node_counted_it_in_runs_from_her_store(app, client, flow, sandbox):
    """bob's node counts alice's gauge package in on a dataflow whose lockfile
    is empty. Her Add to project of the package is her change all the same:
    her lockfile names it beside the package her ``helpers`` node uses, her
    record of what the dataflow uses holds it, and bob's play of his node gets
    her package's modules, while his play of ``helpers`` still gets hers."""
    from utk_curio.backend.app.collaboration import owner_uses

    _counted_in_by_his_node(app, client, flow, sandbox)

    resp = client.post(f"/api/packages/projects/{flow.pid}/install", json={"dirName": GAUGES_DIR},
                       headers=_auth(flow.tokens["alice"]))

    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert GAUGES_DIR in (_on_disk(flow).get("packages") or []), "her Add left her lockfile naming no package"
    assert TOOLS_DIR in _on_disk(flow)["packages"], "her Add took the package of her helpers node out"
    assert owner_uses.recorded(flow.key, flow.pid).package(GAUGES_DIR), "her Add is not on her record"
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == {
        "root": _sources(flow.key, GAUGES_DIR), "names": ["gauge_helpers"],
    }
    assert _play(client, flow, sandbox, "bob", "helpers").get("package_modules") == {
        "root": _sources(flow.key, TOOLS_DIR), "names": ["flood_helpers"],
    }


def test_a_package_she_adds_to_all_projects_runs_from_her_store_where_his_node_counted_it_in(
    app, client, flow, sandbox,
):
    """The same with Add to all projects, on the Node Catalog page: the
    dataflow whose lockfile was empty names her gauge package, and bob's play
    of his node gets her package's modules."""
    _counted_in_by_his_node(app, client, flow, sandbox)

    resp = client.post("/api/packages/defaults", json={"dirName": GAUGES_DIR}, headers=_auth(flow.tokens["alice"]))

    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert GAUGES_DIR in (_on_disk(flow).get("packages") or []), (
        "her Add to all projects left this dataflow's lockfile naming no package"
    )
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == {
        "root": _sources(flow.key, GAUGES_DIR), "names": ["gauge_helpers"],
    }


def _gauges(key: str) -> dict:
    """What a play of the ``gauge`` node gets from the copy of the gauge
    package the store *key* holds."""
    return {"root": _sources(key, GAUGES_DIR), "names": ["gauge_helpers"]}


def _gauges_in_both_stores(flow) -> None:
    """The gauge package in alice's store and in bob's, each copy with a
    module of its own, and alice's rain package, which no node of hers uses."""
    _package(flow.key, GAUGES, "reading", "gauge_helpers", "def reading():\n    return 4\n")
    _package(flow.bob_key, GAUGES, "reading", "gauge_helpers", "def reading():\n    return 5\n")
    _package(flow.key, RAIN, "rainfall", "rain_helpers", "def rainfall():\n    return 7\n")


def _counted_in_from_his_own_copy(app, client, flow, sandbox, *hers: dict) -> None:
    """The gauge and rain packages (:func:`_gauges_in_both_stores`) and a
    dataflow of alice's whose lockfile is empty, so it uses the package of
    each node on its canvas: her nodes *hers*, which her tab adds, and a node
    of the gauge package, which bob's tab adds. The dataflow reads as using
    the gauge package, while bob's play of his node gets his own copy's
    modules."""
    from utk_curio.backend.app.projects import access

    _gauges_in_both_stores(flow)
    flow.pid = _dataflow(client, flow.key, flow.tokens["alice"], packages=[], datasets=[])
    access.add_editor(flow.alice, flow.pid, "bob")
    if hers:
        _edit(_tab(app, flow, "alice"), _with_node(*hers))
    _edit(_tab(app, flow, "bob"), _with_node(_node("gauge")))
    assert not _on_disk(flow).get("packages"), "the dataflow's lockfile names a package"
    listed = client.get(f"/api/packages/projects/{flow.pid}", headers=_auth(flow.tokens["alice"]))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    assert GAUGES_DIR in listed.get_json()["packages"], "his node does not count the gauge package in"
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == _gauges(flow.bob_key)


def _add_to_project(client, flow, dir_name: str) -> None:
    """alice's Add to project of the package *dir_name*, in her canvas's
    Node Catalog drawer."""
    resp = client.post(f"/api/packages/projects/{flow.pid}/install", json={"dirName": dir_name},
                       headers=_auth(flow.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)


def _add_to_all_projects(client, flow, dir_name: str) -> None:
    """alice's Add to all projects of the package *dir_name*, on the Node
    Catalog page."""
    resp = client.post("/api/packages/defaults", json={"dirName": dir_name}, headers=_auth(flow.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)


def test_her_add_of_another_package_leaves_the_one_his_node_counted_in_off_her_record(app, client, flow, sandbox):
    """bob's node counts the gauge package in on a dataflow of alice's whose
    lockfile is empty, and his store holds a copy of it as hers does. Her Add
    to project of her rain package names the gauge package in her lockfile
    too, as the lockfile read, but only the rain package goes on her record of
    what the dataflow uses: bob's play of his node still gets his own copy's
    modules. Once she adds the gauge package herself, his play gets hers."""
    from utk_curio.backend.app.collaboration import owner_uses

    _counted_in_from_his_own_copy(app, client, flow, sandbox)

    _add_to_project(client, flow, RAIN_DIR)

    assert {TOOLS_DIR, GAUGES_DIR, RAIN_DIR} <= set(_on_disk(flow).get("packages") or []), (
        "her Add left out of her lockfile a package it read as"
    )
    record = owner_uses.recorded(flow.key, flow.pid)
    assert record.package(RAIN_DIR), "her Add is not on her record"
    assert not record.package(GAUGES_DIR), "her Add of the rain package put the package his node counted in on her record"
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == _gauges(flow.bob_key)

    _add_to_project(client, flow, GAUGES_DIR)

    assert owner_uses.recorded(flow.key, flow.pid).package(GAUGES_DIR), "her Add of the gauge package is not on her record"
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == _gauges(flow.key)


def test_her_add_to_all_projects_of_another_package_leaves_the_one_his_node_counted_in_off_her_record(
    app, client, flow, sandbox,
):
    """The same with Add to all projects, on the Node Catalog page: the rain
    package goes on her record of the dataflow whose lockfile was empty, the
    gauge package his node counted in does not, and bob's play of his node
    gets his own copy's modules until she adds the gauge package too."""
    from utk_curio.backend.app.collaboration import owner_uses

    _counted_in_from_his_own_copy(app, client, flow, sandbox)

    _add_to_all_projects(client, flow, RAIN_DIR)

    assert {TOOLS_DIR, GAUGES_DIR, RAIN_DIR} <= set(_on_disk(flow).get("packages") or []), (
        "her Add to all projects left out of this dataflow's lockfile a package it read as"
    )
    record = owner_uses.recorded(flow.key, flow.pid)
    assert record.package(RAIN_DIR), "her Add to all projects is not on her record"
    assert not record.package(GAUGES_DIR), (
        "her Add to all projects of the rain package put the package his node counted in on her record"
    )
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == _gauges(flow.bob_key)

    _add_to_all_projects(client, flow, GAUGES_DIR)

    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == _gauges(flow.key)


def test_a_package_he_named_in_her_lockfile_runs_from_her_store_once_she_adds_it(app, client, flow, sandbox):
    """bob's tab adds a node of the gauge package to alice's dataflow and
    names the package in its lockfile, beside her flood tools; his store
    holds a copy of the package as hers does, and his play of his node gets
    his own. Her Add to project of the package, which her lockfile names
    already, is her change all the same: her record of what the dataflow uses
    holds it, and bob's play of his node gets her copy's modules."""
    from utk_curio.backend.app.collaboration import owner_uses

    _gauges_in_both_stores(flow)

    def edit(dataflow: dict) -> None:
        dataflow["nodes"].append(_node("gauge"))
        dataflow["packages"] = [*dataflow["packages"], GAUGES_DIR]

    _edit(_tab(app, flow, "bob"), edit)
    assert GAUGES_DIR in _on_disk(flow)["packages"]
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == _gauges(flow.bob_key)

    _add_to_project(client, flow, GAUGES_DIR)

    assert owner_uses.recorded(flow.key, flow.pid).package(GAUGES_DIR), (
        "her Add of a package her lockfile named already is not on her record"
    )
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == _gauges(flow.key)


def test_her_removal_of_a_package_leaves_the_one_his_node_counted_in_off_her_record(app, client, flow, sandbox):
    """On a dataflow of alice's whose lockfile is empty, her node of her rain
    package and bob's node of the gauge package count both in. Her removal of
    the rain package from her account takes it out of her lockfile, which then
    names the other packages it read as, the gauge package among them: none
    of them goes on her record of what the dataflow uses, and bob's play of
    his node still gets his own copy's modules."""
    from utk_curio.backend.app.collaboration import owner_uses

    _counted_in_from_his_own_copy(app, client, flow, sandbox, _node("rain"))

    resp = client.delete(f"/api/packages/{RAIN_DIR}", headers=_auth(flow.tokens["alice"]))

    assert resp.status_code == 204, resp.get_data(as_text=True)
    packages = _on_disk(flow).get("packages") or []
    assert GAUGES_DIR in packages and RAIN_DIR not in packages, f"her removal left her lockfile naming {packages}"
    assert not owner_uses.recorded(flow.key, flow.pid).package(GAUGES_DIR), (
        "her removal of the rain package put the package his node counted in on her record"
    )
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == _gauges(flow.bob_key)


def test_her_save_of_the_whole_dataflow_leaves_the_package_his_node_counted_in_off_her_record(
    app, client, flow, sandbox,
):
    """A save that sends the whole dataflow, as a script's does (a tab sends
    none: the dataflow's doc keeps it), writes out alice's lockfile as it
    read, the gauge package bob's node counted in among its packages: none of
    them goes on her record of what the dataflow uses, and bob's play of his
    node still gets his own copy's modules."""
    from utk_curio.backend.app.collaboration import owner_uses
    from utk_curio.backend.app.projects import storage as projects_storage

    _counted_in_from_his_own_copy(app, client, flow, sandbox)

    resp = client.put(f"/api/projects/{flow.pid}", json={"spec": projects_storage.read_spec(flow.key, flow.pid)},
                      headers=_auth(flow.tokens["alice"]))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert GAUGES_DIR in (_on_disk(flow).get("packages") or []), "her save left her lockfile naming no package"
    assert not owner_uses.recorded(flow.key, flow.pid).package(GAUGES_DIR), (
        "her save put the package his node counted in on her record"
    )
    assert _play(client, flow, sandbox, "bob", "gauge").get("package_modules") == _gauges(flow.bob_key)


def test_a_model_of_hers_an_editor_binds_to_a_node_loads_in_his_runs_only_once_she_binds_it(
    app, client, flow, sandbox,
):
    """bob's tab binds alice's second model to her ``private`` node, and his
    own model to a node he adds. His play of ``private`` loads no model of
    hers, his own node loads his model, and her play of ``private`` loads
    hers. Once alice binds the model to her ``private-2`` node herself, bob's
    play of ``private`` loads it from her store."""
    bob = _tab(app, flow, "bob")
    _edit(bob, _bound("private", PRIVATE_MODEL))
    _edit(bob, _with_node(_node("bobs-model", modelRefs=[{"id": BOBS_MODEL}])))

    assert _play(client, flow, sandbox, "bob", "private").get("models") is None
    assert _play(client, flow, sandbox, "bob", "bobs-model").get("models") == {
        BOBS_MODEL: _folder(flow.bob_key, f"{BOBS_MODEL}@1"),
    }
    hers = {PRIVATE_MODEL: _folder(flow.key, f"{PRIVATE_MODEL}@1")}
    assert _play(client, flow, sandbox, "alice", "private").get("models") == hers

    _edit(_tab(app, flow, "alice"), _bound("private-2", PRIVATE_MODEL))
    assert _play(client, flow, sandbox, "bob", "private").get("models") == hers


# ---------------------------------------------------------------------------
# Agents, and what the owner takes out
# ---------------------------------------------------------------------------

def test_what_an_agent_run_adds_is_within_an_editors_reach_only_when_the_owner_asked_for_it(
    app, client, flow, sandbox,
):
    """An agent run bob asked for adds a node of alice's Rasterization, Rasterization to the
    lockfile, and her salaries to the datasets: his runs get neither from her
    store. An agent run alice asked for adds another node of Rasterization and lists
    the salaries again: bob's runs then get both from her store."""

    def bobs(dataflow: dict) -> None:
        dataflow["nodes"].append(_node("calc"))
        dataflow["packages"] = [*dataflow["packages"], RASTERIZATION_DIR]
        dataflow["datasets"] = [*dataflow["datasets"], _ref(flow.salaries)]

    _agents_change(app, flow, "bob", bobs)
    assert _play(client, flow, sandbox, "bob", "calc").get("package_modules") is None
    assert _loaded(client, flow, sandbox, "bob", flow.salaries) == {}

    def alices(dataflow: dict) -> None:
        dataflow["nodes"].append(_node("calc-2"))
        dataflow["datasets"] = [ref for ref in dataflow["datasets"] if ref.get("datasetId") != flow.salaries["id"]]
        dataflow["datasets"].append(_ref(flow.salaries, installed_at="2000-01-02T00:00:00Z"))

    _agents_change(app, flow, "alice", alices)
    assert _play(client, flow, sandbox, "bob", "calc")["package_modules"]["root"] == _sources(flow.key, RASTERIZATION_DIR)
    assert set(_loaded(client, flow, sandbox, "bob", flow.salaries)) == {flow.salaries["id"]}


def test_an_item_she_takes_out_stays_out_of_an_editors_reach_when_he_puts_it_back(app, client, flow, sandbox):
    """bob's tab takes alice's street trees out of her dataflow and puts them
    back, as his Undo does: his run still loads them. Once alice takes them
    out herself, bob's tab putting them back leaves them out of his runs,
    while hers load them."""
    bob = _tab(app, flow, "bob")
    trees = _ref(flow.trees)

    def without_trees(dataflow: dict) -> None:
        dataflow["datasets"] = [ref for ref in dataflow["datasets"] if ref.get("datasetId") != flow.trees["id"]]

    def with_trees(dataflow: dict) -> None:
        dataflow["datasets"] = [*dataflow["datasets"], trees]

    _edit(bob, without_trees)
    _edit(bob, with_trees)
    assert set(_loaded(client, flow, sandbox, "bob", flow.trees)) == {flow.trees["id"]}

    _edit(_tab(app, flow, "alice"), without_trees)
    _edit(bob, with_trees)
    assert trees in _on_disk(flow)["datasets"]
    assert _loaded(client, flow, sandbox, "bob", flow.trees) == {}
    assert set(_loaded(client, flow, sandbox, "alice", flow.trees)) == {flow.trees["id"]}


# ---------------------------------------------------------------------------
# The skills of her packages in an editor's chat
# ---------------------------------------------------------------------------

def test_a_package_an_editor_adds_to_her_lockfile_brings_no_skill_into_his_chat_until_she_adds_it(
    app, client, flow, monkeypatch,
):
    """bob's tab adds alice's Rasterization to her dataflow's lockfile. His chat
    neither lists the skill her Rasterization ships nor tells its model the skill's
    words, while alice's chat does both. Once alice adds a node of Rasterization
    herself, bob's chat lists the skill and tells its model too."""
    from xml.sax.saxutils import escape

    rasterization = _rasterization_skill(flow)
    words = escape(rasterization.description)
    _owners_model(client, flow)
    _edit(_tab(app, flow, "bob"), lambda dataflow: dataflow.__setitem__(
        "packages", [*dataflow["packages"], RASTERIZATION_DIR],
    ))
    assert RASTERIZATION_DIR in _on_disk(flow)["packages"]

    assert rasterization.name not in _chat_skills(client, flow, "bob")
    assert words not in _told(client, flow, monkeypatch, "bob")
    assert rasterization.name in _chat_skills(client, flow, "alice")
    assert words in _told(client, flow, monkeypatch, "alice")

    _edit(_tab(app, flow, "alice"), _with_node(_node("calc-2")))
    assert rasterization.name in _chat_skills(client, flow, "bob")
    assert words in _told(client, flow, monkeypatch, "bob")


# ---------------------------------------------------------------------------
# What his tab leaves waiting for her next change
# ---------------------------------------------------------------------------

#: The line an agent alice asked for writes at the end of her ``flood`` node.
AGENTS_LINE = "# the agent's line\n"


def _typed(node_id: str, text: str):
    """A change of a tab's doc that types *text* at the end of the node
    *node_id*'s code."""

    def change(doc):
        from pycrdt import Map

        code = doc.get("nodes", type=Map)[node_id]["content"]
        code.insert(len(str(code).encode("utf-8")), text)

    return change


def _erased(node_id: str, text: str):
    """A change of a tab's doc that deletes the first *text* in the node
    *node_id*'s code."""

    def change(doc):
        from pycrdt import Map

        code = doc.get("nodes", type=Map)[node_id]["content"]
        held = str(code)
        start = len(held[:held.index(text)].encode("utf-8"))
        del code[start:start + len(text.encode("utf-8"))]

    return change


def _in_trill(edit):
    """A change of a tab's doc that makes *edit*, a function of the Trill
    dataflow the tab holds, as a canvas writes what changed."""

    def change(doc):
        from utk_curio.backend.app.collaboration import doc_mapping

        base = doc_mapping.doc_to_dataflow(doc)
        target = copy.deepcopy(base)
        edit(target)
        doc_mapping.apply_dataflow(doc, base, target)

    return change


def _then(*changes):
    """One change of a tab's doc made of *changes*, in their order."""

    def change(doc):
        for each in changes:
            each(doc)

    return change


def _appended(node_id: str, text: str):
    """A change of the Trill dataflow that adds *text* at the end of the node
    *node_id*'s code."""

    def edit(dataflow: dict) -> None:
        node = next(node for node in dataflow["nodes"] if node["id"] == node_id)
        node["content"] = node["content"] + text

    return edit


def _on_the_server(flow) -> dict:
    """alice's dataflow as the server's doc of it holds it now."""
    from utk_curio.backend.app.collaboration import dataflow_docs, doc_mapping

    entry = dataflow_docs._open_entry(flow.pid)
    assert entry is not None, "the server holds no doc of the dataflow"
    with entry.lock:
        return doc_mapping.doc_to_dataflow(entry.doc)


def _ids(dataflow: dict) -> list:
    return [node.get("id") for node in dataflow.get("nodes") or []]


def _node_in(dataflow: dict, node_id: str) -> dict:
    """The node *node_id* of *dataflow*, or nothing when it holds none."""
    return next((node for node in dataflow.get("nodes") or [] if node.get("id") == node_id), {})


def _models_bound(dataflow: dict, node_id: str) -> list:
    return list((_node_in(dataflow, node_id).get("metadata") or {}).get("modelRefs") or [])


def _code_in(dataflow: dict, node_id: str) -> str:
    return _node_in(dataflow, node_id).get("content") or ""


@pytest.fixture()
def door_open(monkeypatch):
    """The doc's door (``dataflow_docs._at_the_door``) left open: every tab's
    update applies, so what one leaves waiting lands later in another's
    transaction, and the line behind the door (``dataflow_docs._its_own``) is
    what holds. A checkout without the door has nothing to open."""
    from utk_curio.backend.app.collaboration import dataflow_docs, update_reads

    def let_in(_entry, data, _held, _sender=None):
        return update_reads.read(data) or update_reads.Read((), {}), None

    monkeypatch.setattr(dataflow_docs, "_at_the_door", let_in, raising=False)


def _his_after_her_next_key(app, flow, his, *, typing_first: bool = False, gap: int = 0):
    """bob's tab sends *his*, a change of its doc, made right after alice's
    next key in her ``helpers`` node: a key typed there, then *his*, so each
    struct of his needs her key, which his tab names ahead. With *gap*, bob's
    tab has typed once and then made *gap* changes it never sends, so his
    update starts past the clocks the server holds of his tab. With
    *typing_first*, alice's tab types there first, her typing under way.
    alice's tab, bob's, her key, which her tab holds back, and the acks of
    bob's update."""
    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    if gap:
        assert bob.edit(_typed("flood", "b"))[0].get("ok") is True
        alice.pump()
    if typing_first:
        assert alice.edit(_typed("helpers", "x"))[0].get("ok") is True
        bob.pump()
    her_key = alice.hold(_typed("helpers", "#"))
    bob.take(her_key)
    for _ in range(gap):
        bob.hold(_typed("flood", "z"))
    acks = bob.edit(_then(_typed("helpers", " "), his))
    return alice, bob, her_key, acks


def _waiting_for_her(app, flow, his, *, typing_first: bool = False):
    """:func:`_his_after_her_next_key`, the door open (:func:`door_open`):
    bob's update applies, each struct of his waiting for her key. alice's
    tab, bob's, and her key, which her tab holds back."""
    alice, bob, her_key, acks = _his_after_her_next_key(app, flow, his, typing_first=typing_first)
    assert acks and all(ack.get("ok") is True for ack in acks), acks
    return alice, bob, her_key


def _refused(acks) -> bool:
    """Whether the server refused the update these acks answer, as an update
    that does not read or would leave something waiting."""
    return bool(acks) and all(ack.get("ok") is False and ack.get("error") == "invalid_message" for ack in acks)


def _number(value: int) -> bytes:
    """*value* as lib0's unsigned number, as an update writes one."""
    out = bytearray()
    while True:
        byte, value = value & 0x7F, value >> 7
        out.append(byte | 0x80 if value else byte)
        if not value:
            return bytes(out)


def _text(value: str) -> bytes:
    raw = value.encode("utf-8")
    return _number(len(raw)) + raw


def _deleting(*ranges) -> bytes:
    """A delete set: one range ``(client, first clock, length)`` a client."""
    return _number(len(ranges)) + b"".join(
        _number(client) + _number(1) + _number(start) + _number(length) for client, start, length in ranges)


def _a_type(client: int, clock: int, ref: int) -> bytes:
    """The structs of an update: one of *client* at *clock*, a shared type of
    the kind *ref* under the key "k" of a root map "zz"."""
    return (_number(1) + _number(1) + _number(client) + _number(clock) + bytes([7 | 0x20]) + _number(1)
            + _text("zz") + _text("k") + _number(ref))


def _made_ahead(flow, edit):
    """A write of *edit* into alice's dataflow, made ahead of it: the dataflow
    as a writer reads it now (``dataflow_docs.live``) with *edit* made in it,
    and the update its write will make, made in a doc that holds the server's
    and writes as the server's own client, as ``dataflow_docs.write`` makes
    it. The spec, the update and that doc."""
    from pycrdt import Doc

    from utk_curio.backend.app.collaboration import dataflow_docs, doc_mapping
    from utk_curio.backend.app.projects import scenarios as project_scenarios

    entry = dataflow_docs._open_entry(flow.pid)
    spec = dataflow_docs.live(flow.key, flow.pid)
    edit(spec["dataflow"])
    theirs = dataflow_docs._writable(spec)
    project_scenarios.normalize_spec_scenarios(theirs, keep_empty=True)
    ahead = Doc(client_id=entry.doc.client_id)
    with entry.lock:
        ahead.apply_update(entry.doc.get_update())
    made: list = []
    subscription = ahead.observe(lambda event: made.append(event.update))
    doc_mapping.apply_dataflow(ahead, doc_mapping.owned(spec.base["dataflow"]), doc_mapping.owned(theirs["dataflow"]))
    ahead.unobserve(subscription)
    assert len(made) == 1, f"the write made ahead is {len(made)} updates"
    return spec, made[0], ahead


def _agent_writes(app, flow, who: str, spec, ahead=None) -> None:
    """The agent attached to alice's dataflow writes *spec*, which
    :func:`_made_ahead` made, for *who*, who asked for it; it lands as it was
    made ahead, in *ahead*, when given."""
    from flask import g

    from utk_curio.backend.app.agents.application import spec_reads
    from utk_curio.backend.app.collaboration import dataflow_docs

    with app.test_request_context():
        g.user = getattr(flow, who)
        actor = spec_reads._agent_actor(flow.key, spec, ATTACHMENT, "plan")
        written = dataflow_docs.write(flow.key, flow.pid, spec, actor)
    assert written.wrote, "the agent's write wrote nothing"
    if ahead is not None:
        entry = dataflow_docs._open_entry(flow.pid)
        server = entry.doc.client_id
        assert dataflow_docs._clocks(entry.doc)[server] == dataflow_docs._clocks(ahead)[server], (
            "the agent's write made other structs than the write made ahead"
        )


def _hers_holding(flow, holds) -> list:
    """Each point of the history named after alice whose change *holds* is
    true of: false of the dataflow its change found, true of the one it
    left. Her typing under way is a point first."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history

    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        history.close_typing(entry)
    hers = {str(flow.alice.id), str(flow.key)}
    out = []
    for point in history.points(flow.key, flow.pid):
        if "doc" not in point or str((point.get("by") or {}).get("account")) not in hers:
            continue
        found = history.dataflow_found_by(flow.key, flow.pid, point)
        left = history.dataflow_at(flow.key, flow.pid, point["id"])
        assert found is not None and left is not None, f"the point {point['id']} does not rebuild"
        if not holds(found) and holds(left):
            out.append({name: point.get(name) for name in ("id", "kind", "what", "by")})
    return out


def test_a_node_of_hers_his_tab_leaves_waiting_for_her_next_key_stays_out_of_his_runs(
    app, client, flow, sandbox, door_open,
):
    """Behind the door, left open: bob's tab sends a node of alice's
    Rasterization, made right after her next key in her code: it waits for
    that key and lands in its transaction, which took in more than her tab
    sent. Her record does not gain Rasterization, his play of the node gets
    none of its modules, and no point of the history named after her holds
    his node."""
    from utk_curio.backend.app.collaboration import dataflow_docs, owner_uses

    alice, _bob, her_key = _waiting_for_her(app, flow, _in_trill(_with_node(_node("calc"))))
    assert "calc" not in _ids(_on_the_server(flow)), "his node landed before the key it waits for"

    assert alice.release(her_key).get("ok") is True
    assert "calc" in _ids(_on_the_server(flow)), "his node did not land with her key"
    assert dataflow_docs.flush(flow.pid)

    assert not owner_uses.recorded(flow.key, flow.pid).package(RASTERIZATION_DIR), (
        "her key's transaction, which took in his node, put her Rasterization on her record"
    )
    assert _play(client, flow, sandbox, "bob", "calc").get("package_modules") is None
    assert _hers_holding(flow, lambda dataflow: "calc" in _ids(dataflow)) == [], (
        "a point named after alice holds bob's node"
    )


def test_a_lockfile_entry_his_tab_leaves_waiting_for_her_next_key_stays_out_of_his_runs(
    app, client, flow, sandbox, door_open,
):
    """Behind the door, left open: bob's tab adds a node of alice's
    Rasterization, his own change, then names Rasterization in her lockfile
    right after her next key: the entry lands in her key's transaction,
    which took in more than her tab sent. Her record does not gain
    Rasterization, his play of his node still gets none of its modules, and
    no point named after her holds the entry."""
    from utk_curio.backend.app.collaboration import dataflow_docs, owner_uses

    _edit(_tab(app, flow, "bob"), _with_node(_node("calc")))
    alice, _bob, her_key = _waiting_for_her(app, flow, _in_trill(
        lambda dataflow: dataflow.__setitem__("packages", [*dataflow["packages"], RASTERIZATION_DIR]),
    ))
    assert RASTERIZATION_DIR not in (_on_the_server(flow).get("packages") or [])

    assert alice.release(her_key).get("ok") is True
    assert RASTERIZATION_DIR in (_on_the_server(flow).get("packages") or []), "his entry did not land with her key"
    assert dataflow_docs.flush(flow.pid)

    assert not owner_uses.recorded(flow.key, flow.pid).package(RASTERIZATION_DIR), (
        "her key's transaction, which took in his lockfile entry, put her Rasterization on her record"
    )
    assert _play(client, flow, sandbox, "bob", "calc").get("package_modules") is None
    assert _hers_holding(flow, lambda dataflow: RASTERIZATION_DIR in (dataflow.get("packages") or [])) == [], (
        "a point named after alice holds bob's lockfile entry"
    )


def test_her_tab_gets_what_her_keys_transaction_took_in_of_his(app, flow, door_open):
    """Behind the door, left open: the node bob's tab left waiting for
    alice's next key lands in her key's transaction, which holds more than
    her tab sent: every tab gets that transaction, hers too, so her canvas
    holds his node as the server's doc does."""
    alice, _bob, her_key = _waiting_for_her(app, flow, _in_trill(_with_node(_node("calc"))))
    assert alice.release(her_key).get("ok") is True

    assert "calc" in _ids(alice.dataflow()), "her tab never got his node, which landed in her key's transaction"
    assert alice.dataflow() == _on_the_server(flow), "her tab holds another dataflow than the server's"


def test_her_typing_around_the_key_his_tab_left_a_node_waiting_for_holds_none_of_it(app, flow, door_open):
    """Behind the door, left open: alice types in her ``helpers`` node, then
    her next key there lands the node bob's tab left waiting for it, and she
    types on. That key's transaction is no one's and ends her typing under
    way first, so no point named after her, her typing before it or after
    it, holds his node, and the note of her typing before it holds the code
    the node held where that typing ended."""
    from utk_curio.backend.app.collaboration import history

    alice, _bob, her_key = _waiting_for_her(app, flow, _in_trill(_with_node(_node("calc"))), typing_first=True)
    assert alice.release(her_key).get("ok") is True
    alice.pump()
    assert alice.edit(_typed("helpers", "y"))[0].get("ok") is True
    assert "calc" in _ids(_on_the_server(flow)), "his node did not land with her key"

    assert _hers_holding(flow, lambda dataflow: "calc" in _ids(dataflow)) == [], (
        "a point named after alice, her typing around her key among them, holds bob's node"
    )
    typed = [point for point in history.points(flow.key, flow.pid) if point.get("kind") == "typing"]
    assert typed, "her typing made no point"
    for point in typed:
        held = _code_in(history.dataflow_at(flow.key, flow.pid, point["id"]), "helpers")
        assert point["notes"][0]["sha"] == history._sha(held), (
            f"the note of typing point {point['id']} holds other code than its node held where it ended: {held!r}"
        )


def test_what_his_tab_leaves_waiting_for_an_agents_write_for_her_stays_out_of_his_runs(
    app, client, flow, sandbox, door_open,
):
    """Behind the door, left open: bob's tab types right after the line an
    agent alice asked for is about to write into her ``flood`` node, then
    binds her second model to her ``private`` node, so both wait for the
    agent's write, which his tab makes ahead (the server's client id and next
    clock). The write lands without them: the server's own transaction takes
    in nothing that waits. Her next key lands them, in a transaction that
    took in more than her tab sent: her record does not gain the model, his
    play of ``private`` loads none of hers, and no point named after her
    holds his binding."""
    from utk_curio.backend.app.collaboration import dataflow_docs, owner_uses

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    spec, update, ahead = _made_ahead(flow, _appended("flood", AGENTS_LINE))
    bob.take(update)
    acks = bob.edit(_then(_typed("flood", "!"), _in_trill(_bound("private", PRIVATE_MODEL))))
    assert acks and all(ack.get("ok") is True for ack in acks), acks

    _agent_writes(app, flow, "alice", spec, ahead)
    assert _code_in(_on_the_server(flow), "flood").endswith(AGENTS_LINE), "the agent's line did not land"
    assert _models_bound(_on_the_server(flow), "private") == [], "his binding landed with the agent's write"

    assert alice.edit(_typed("helpers", "#"))[0].get("ok") is True
    assert _models_bound(_on_the_server(flow), "private") == [{"id": PRIVATE_MODEL}], (
        "his binding did not land with her next key"
    )
    assert dataflow_docs.flush(flow.pid)

    assert not owner_uses.recorded(flow.key, flow.pid).package(f"{PRIVATE_MODEL}@1"), (
        "her key's transaction, which took in his binding, put her model on her record"
    )
    assert _play(client, flow, sandbox, "bob", "private").get("models") is None
    assert _hers_holding(flow, lambda dataflow: bool(_models_bound(dataflow, "private"))) == [], (
        "a point named after alice holds bob's binding"
    )


def test_his_deletion_left_waiting_for_an_agents_write_for_her_is_no_change_of_hers(app, flow):
    """bob's tab deletes the line an agent alice asked for is about to write
    into her ``flood`` node, ahead of the write: yrs would hold the deletion
    until the write brings the line, and land it in the next update it
    applies, alice's next key. The doc refuses it at the door instead, as it
    deletes what the doc does not hold yet: the line stays after her key, and
    no point of the history named after her holds its deletion."""
    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    spec, update, ahead = _made_ahead(flow, _appended("flood", AGENTS_LINE))
    bob.take(update)
    acks = bob.edit(_erased("flood", AGENTS_LINE))

    _agent_writes(app, flow, "alice", spec, ahead)
    assert _code_in(_on_the_server(flow), "flood").endswith(AGENTS_LINE), "the agent's line did not land"
    assert alice.edit(_typed("helpers", "#"))[0].get("ok") is True

    assert _code_in(_on_the_server(flow), "flood").endswith(AGENTS_LINE), "his deletion landed with her next key"
    assert _hers_holding(flow, lambda dataflow: AGENTS_LINE not in _code_in(dataflow, "flood")) == [], (
        "a point named after alice holds bob's deletion of the agent's line"
    )
    assert _refused(acks), f"the doc took his deletion of what it does not hold yet: {acks}"


def test_a_write_for_her_whose_transaction_takes_in_what_his_tab_left_waiting_is_no_change_of_hers(
    app, client, flow, sandbox, monkeypatch, door_open,
):
    """Behind the door, left open: the server's own transaction never takes
    in what waits (the tests above), but a write for alice is credited only
    with what it made all the same: here the agent's write she asked for
    applies, inside its own transaction, her key that bob's binding of her
    model waited for, so the write took in his binding. Her record does not
    gain the model, his play of ``private`` loads none of hers, and no point
    named after her holds his binding."""
    from utk_curio.backend.app.collaboration import dataflow_docs, doc_mapping, owner_uses

    _alice, _bob, her_key = _waiting_for_her(app, flow, _in_trill(_bound("private", PRIVATE_MODEL)))
    entry = dataflow_docs._open_entry(flow.pid)
    real = doc_mapping.apply_dataflow
    applied: list = []

    def taking_in(doc, base, target, **kwargs):
        if doc is entry.doc and not applied:
            applied.append(her_key)
            doc.apply_update(her_key)
        return real(doc, base, target, **kwargs)

    spec = dataflow_docs.live(flow.key, flow.pid)
    _with_node(_node("calc-2"))(spec["dataflow"])
    monkeypatch.setattr(doc_mapping, "apply_dataflow", taking_in)
    _agent_writes(app, flow, "alice", spec)
    monkeypatch.setattr(doc_mapping, "apply_dataflow", real)
    assert applied, "the agent's write applied nothing in its transaction"
    assert _models_bound(_on_the_server(flow), "private") == [{"id": PRIVATE_MODEL}], (
        "his binding did not land in the agent's write"
    )

    assert not owner_uses.recorded(flow.key, flow.pid).package(f"{PRIVATE_MODEL}@1"), (
        "the agent's write, which took in his binding, put her model on her record"
    )
    assert _play(client, flow, sandbox, "bob", "private").get("models") is None
    assert _hers_holding(flow, lambda dataflow: bool(_models_bound(dataflow, "private"))) == [], (
        "a point named after alice holds bob's binding"
    )


# ---------------------------------------------------------------------------
# The door: nothing another socket sent waits inside the doc
# ---------------------------------------------------------------------------

def test_his_node_made_after_her_next_key_is_refused_at_the_door(app, client, flow, sandbox):
    """bob's tab sends a node of alice's Rasterization, made right after her
    next key: his update needs an item the doc does not hold yet, so the doc
    refuses it before it applies, and nothing of it waits for her key. Her
    key lands alone: his node never lands, her record does not gain
    Rasterization, his play gets none of its modules, and no point named
    after her holds his node."""
    from utk_curio.backend.app.collaboration import dataflow_docs, owner_uses

    alice, _bob, her_key, acks = _his_after_her_next_key(app, flow, _in_trill(_with_node(_node("calc"))))
    assert alice.release(her_key).get("ok") is True
    assert dataflow_docs.flush(flow.pid)

    assert "calc" not in _ids(_on_the_server(flow)), "his node landed with her key"
    assert not owner_uses.recorded(flow.key, flow.pid).package(RASTERIZATION_DIR)
    assert _play(client, flow, sandbox, "bob", "calc").get("package_modules") is None
    assert _hers_holding(flow, lambda dataflow: "calc" in _ids(dataflow)) == []
    assert _refused(acks), f"the doc took his update, which needs her next key: {acks}"


def _past_a_gap(app, client, flow, sandbox, his, holds):
    """bob's tab has typed once, then sends *his*, made right after alice's
    next key, from three clocks past those the server holds of his tab: yrs
    lands a struct past a gap in its client's clocks without moving that
    client's clock, so his structs would land with her key unseen. The doc
    refuses his update at the door: nothing of it lands with her key (*holds*
    is false of the server's dataflow), her record does not gain
    Rasterization, his play of his node gets none of its modules, and no
    point named after her holds his change."""
    from utk_curio.backend.app.collaboration import dataflow_docs, owner_uses

    alice, _bob, her_key, acks = _his_after_her_next_key(app, flow, his, gap=3)
    assert alice.release(her_key).get("ok") is True
    assert dataflow_docs.flush(flow.pid)

    assert not owner_uses.recorded(flow.key, flow.pid).package(RASTERIZATION_DIR), (
        "her key's transaction, which took in his change past the gap, put her Rasterization on her record"
    )
    assert _play(client, flow, sandbox, "bob", "calc").get("package_modules") is None
    assert _hers_holding(flow, holds) == [], "a point named after alice holds bob's change"
    assert not holds(_on_the_server(flow)), "his change landed with her key"
    assert _refused(acks), f"the doc took his update, which starts past his clocks: {acks}"


def test_his_node_past_a_gap_in_his_clocks_is_refused_at_the_door(app, client, flow, sandbox):
    _past_a_gap(app, client, flow, sandbox, _in_trill(_with_node(_node("calc"))),
                lambda dataflow: "calc" in _ids(dataflow))


def test_his_lockfile_entry_past_a_gap_in_his_clocks_is_refused_at_the_door(app, client, flow, sandbox):
    _edit(_tab(app, flow, "bob"), _with_node(_node("calc")))
    _past_a_gap(app, client, flow, sandbox, _in_trill(
        lambda dataflow: dataflow.__setitem__("packages", [*dataflow["packages"], RASTERIZATION_DIR]),
    ), lambda dataflow: RASTERIZATION_DIR in (dataflow.get("packages") or []))


def _his_deletion_of_the_agents_next_line(app, flow, crafted):
    """bob's tab, which has typed once, sends *crafted* (a function of his
    client, his next clock, the server's client and its next clock, giving
    an update that deletes the server's next clocks, as many as the agent's
    line), ahead of an agent's write of that line for alice; then alice
    types. The doc refuses his update at the door: the line stays after her
    key, and no point named after her holds its deletion."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    assert bob.edit(_typed("flood", "b"))[0].get("ok") is True
    alice.pump()
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        clocks = dataflow_docs._clocks(entry.doc)
    server = entry.doc.client_id
    ack = bob.release(crafted(bob.doc.client_id, clocks[bob.doc.client_id], server, clocks[server]))
    spec = dataflow_docs.live(flow.key, flow.pid)
    _appended("flood", AGENTS_LINE)(spec["dataflow"])
    _agent_writes(app, flow, "alice", spec)
    alice.pump()
    assert alice.edit(_typed("helpers", "#"))[0].get("ok") is True

    assert _code_in(_on_the_server(flow), "flood").endswith(AGENTS_LINE), "his deletion landed with her key"
    assert _hers_holding(flow, lambda dataflow: AGENTS_LINE not in _code_in(dataflow, "flood")) == [], (
        "a point named after alice holds bob's deletion of the agent's line"
    )
    assert _refused([ack]), f"the doc took his update: {ack}"


def test_his_deletion_written_past_32_bit_clocks_is_refused_at_the_door(app, flow):
    """yrs reads a clock as 32 bits, so a deletion written at 2**32 past the
    server's next clock deletes that clock."""
    _his_deletion_of_the_agents_next_line(app, flow, lambda bob, b, server, s: (
        b"\x00" + _deleting((server, s + 2 ** 32, len(AGENTS_LINE)))))


def test_his_deletion_beside_a_shared_type_curio_does_not_read_is_refused_at_the_door(app, flow):
    """A shared type of the kind 15, which yrs reads and no tab of Curio
    sends, beside the deletion."""
    _his_deletion_of_the_agents_next_line(app, flow, lambda bob, b, server, s: (
        _a_type(bob, b, 15) + _deleting((server, s, len(AGENTS_LINE)))))


def test_his_deletion_behind_an_xml_hook_is_refused_at_the_door(app, flow):
    """An XmlHook, which yrs reads with no name, before the deletion: read
    with a name, the same bytes would delete nothing."""
    _his_deletion_of_the_agents_next_line(app, flow, lambda bob, b, server, s: (
        _a_type(bob, b, 5) + _number(2) + _number(5) + _number(1) + _number(0) + _number(1)
        + _number(server) + _number(1) + _number(s) + _number(len(AGENTS_LINE))))


def test_his_node_sent_with_a_struct_curio_does_not_read_is_refused_whole(app, flow):
    """alice is typing when bob's tab sends a node of his merged with one
    struct of a shared type of the kind 15, which yrs reads and no tab of
    Curio sends. The doc refuses the whole update at the door: his node does
    not land, no point names no one for it, and her typing goes on, one
    point."""
    from pycrdt import merge_updates

    from utk_curio.backend.app.collaboration import dataflow_docs, history

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    assert alice.edit(_typed("helpers", "# hers\n"))[0].get("ok") is True
    bob.pump()
    count = len(history.points(flow.key, flow.pid))
    his = bob.hold(_in_trill(_with_node(_node("bobs"))))
    extra = _a_type(bob.doc.client_id, dataflow_docs._clocks(bob.doc)[bob.doc.client_id], 15) + b"\x00"
    ack = bob.release(merge_updates(his, extra))
    alice.pump()
    assert alice.edit(_typed("helpers", "# more\n"))[0].get("ok") is True
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        history.close_typing(entry)

    made = history.points(flow.key, flow.pid)[count:]
    assert [point for point in made if not point.get("by")] == [], f"a point names no one: {made}"
    assert [(point["kind"], str(point["by"]["account"])) for point in made] == [
        ("typing", str(flow.alice.id)),
    ], made
    assert "bobs" not in _ids(_on_the_server(flow)), "his node landed"
    assert _refused([ack]), f"the doc took his update with a struct it does not read: {ack}"


def test_a_struct_under_the_servers_own_client_is_refused_at_the_door(app, flow):
    """bob's tab sends a struct under the server doc's own client id, one
    clock past its next: yrs would land it past the gap and the server's
    later writes would never move its clock nor reach a tab. The doc refuses
    it at the door, so the next write of an agent alice asked for moves the
    server's clock and reaches her tab."""
    from pycrdt import Doc, Map

    from utk_curio.backend.app.collaboration import dataflow_docs

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    entry = dataflow_docs._open_entry(flow.pid)
    server = entry.doc.client_id
    forger = Doc(client_id=server)
    with entry.lock:
        forger.apply_update(entry.doc.get_update())
        before = dataflow_docs._clocks(entry.doc)[server]
    with forger.transaction():
        forger.get("scratch", type=Map)["k"] = 1
    skipped = forger.get_state()
    with forger.transaction():
        forger.get("scratch", type=Map)["his"] = 2
    ack = bob.release(forger.get_update(skipped))
    spec = dataflow_docs.live(flow.key, flow.pid)
    _appended("flood", AGENTS_LINE)(spec["dataflow"])
    _agent_writes(app, flow, "alice", spec)

    assert _code_in(alice.dataflow(), "flood").endswith(AGENTS_LINE), "the agent's write never reached her tab"
    with entry.lock:
        assert dataflow_docs._clocks(entry.doc)[server] > before, "the agent's write did not move the server's clock"
    assert _refused([ack]), f"the doc took a struct under its own client id: {ack}"


def test_a_struct_of_hers_his_tab_forges_past_her_clocks_is_refused_and_her_keys_stay_hers(app, flow, monkeypatch):
    """bob's tab sends a struct under alice's tab's client id, one clock past
    her next, that names her Rasterization in her lockfile; then her next two
    keys come in one batch, as the doc's thread takes them when they queued
    while it was busy. yrs would land his struct at once, past the gap, then
    take her first key as filling it and drop her second as one it holds, so
    her transaction would hold his entry. The doc refuses his struct at the
    door: her two keys land, no point named after her holds his entry, and
    her lockfile does not name Rasterization."""
    import copy as copy_module
    from types import SimpleNamespace

    from pycrdt import Doc, Map

    from utk_curio.backend.app.collaboration import dataflow_docs, doc_mapping
    from utk_curio.backend.tests.test_collaboration.test_doc_batches import _Burst

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    assert alice.edit(_typed("helpers", "a"))[0].get("ok") is True
    entry = dataflow_docs._open_entry(flow.pid)
    forger = Doc(client_id=alice.doc.client_id)
    with entry.lock:
        forger.apply_update(entry.doc.get_update())
    with forger.transaction():
        forger.get("scratch", type=Map)["k"] = 1
    skipped = forger.get_state()
    base = doc_mapping.doc_to_dataflow(forger)
    target = copy_module.deepcopy(base)
    target["packages"] = [*(target.get("packages") or []), RASTERIZATION_DIR]
    with forger.transaction():
        doc_mapping.apply_dataflow(forger, base, target)
    ack = bob.release(forger.get_update(skipped))

    alice.pump()
    burst = _Burst(SimpleNamespace(docs=dataflow_docs, project_id=flow.pid), monkeypatch)
    held = burst.hold(lambda: bob.edit(_typed("flood", "z")))
    try:
        her_acks = alice.edit(_typed("helpers", "b")) + alice.edit(_typed("helpers", "c"))
    finally:
        burst.let_go(held)
    assert her_acks == [{"ok": True, "queued": True}] * 2, f"her two keys did not wait for one batch: {her_acks}"

    assert _hers_holding(flow, lambda dataflow: RASTERIZATION_DIR in (dataflow.get("packages") or [])) == [], (
        "a point named after alice holds bob's lockfile entry"
    )
    assert _code_in(_on_the_server(flow), "helpers").endswith("abc"), "a key of hers was lost on the server"
    assert RASTERIZATION_DIR not in (_on_the_server(flow).get("packages") or []), "his entry landed"
    assert _refused([ack]), f"the doc took a struct of hers past her clocks: {ack}"


#: One level past the deepest a value may nest at the doc's door
#: (``update_reads.VALUE_DEPTH``, 100): Curio's tabs write each value as JSON
#: text, nested not at all.
PAST_THE_DEPTH = 101


def _a_deep_value(client: int, clock: int, depth: int) -> bytes:
    """An update of one struct of *client* at *clock*: a value of *depth*
    arrays, each within the last, under the key "k" of a root map "zz"."""
    return (_number(1) + _number(1) + _number(client) + _number(clock) + bytes([8 | 0x20]) + _number(1)
            + _text("zz") + _text("k") + _number(1) + bytes([117, 1]) * depth + bytes([126]) + b"\x00")


@pytest.fixture()
def applied(monkeypatch):
    """Every update anything applied to a doc while the test runs, the
    server's, a scratch doc's and the tabs' alike."""
    from pycrdt import Doc

    seen: list = []
    apply = Doc.apply_update

    def spy(doc, update, *args, **kwargs):
        seen.append(bytes(update))
        return apply(doc, update, *args, **kwargs)

    monkeypatch.setattr(Doc, "apply_update", spy)
    return seen


def test_a_value_nested_past_the_doors_depth_is_refused_before_anything_applies_it(app, flow, applied):
    """bob's tab sends a value nested one level deeper than the doc's door
    reads. The doc refuses it at the door, before anything applies it."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    bob = _tab(app, flow, "bob")
    assert bob.edit(_typed("flood", "b"))[0].get("ok") is True
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        clock = dataflow_docs._clocks(entry.doc)[bob.doc.client_id]
    deep = _a_deep_value(bob.doc.client_id, clock, PAST_THE_DEPTH)

    ack = bob.release(deep)

    assert deep not in applied, "a value nested past the door's depth was applied"
    assert _refused([ack]), f"the doc took a value nested past its door's depth: {ack}"


def _his_node_then_a_struct_in_her_character(app, flow):
    """alice's tab types; bob's sends his node, merged with one struct whose
    type it is in is her last character: a string, no type. yrs lands his
    node, then raises on that struct. alice's tab, bob's, the acks of his
    update, and the history's points before it."""
    from pycrdt import merge_updates

    from utk_curio.backend.app.collaboration import dataflow_docs, history

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    assert alice.edit(_typed("helpers", "x"))[0].get("ok") is True
    bob.pump()
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        her_char = dataflow_docs._clocks(entry.doc)[alice.doc.client_id] - 1
    his = bob.hold(_in_trill(_with_node(_node("bobs"))))
    after = dataflow_docs._clocks(bob.doc)[bob.doc.client_id]
    in_her_char = (_number(1) + _number(1) + _number(bob.doc.client_id) + _number(after) + bytes([4 | 0x20])
                   + _number(0) + _number(alice.doc.client_id) + _number(her_char) + _text("k") + _text("y") + b"\x00")
    count = len(history.points(flow.key, flow.pid))
    acks = [bob.release(merge_updates(his, in_her_char))]
    return alice, bob, acks, count


def test_his_node_sent_with_a_struct_in_her_character_is_refused_at_the_door(app, flow):
    """yrs lands what comes before a struct whose type it is in holds no
    type, then raises, and does not take back what it landed. The doc refuses
    the whole update at the door: his node does not land, no point names no
    one, and her typing goes on."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history

    alice, _bob, acks, count = _his_node_then_a_struct_in_her_character(app, flow)
    assert alice.edit(_typed("helpers", "z"))[0].get("ok") is True
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        history.close_typing(entry)

    assert "bobs" not in _ids(_on_the_server(flow)), "his node landed"
    made = history.points(flow.key, flow.pid)[count:]
    assert [point for point in made if not point.get("by")] == [], f"a point names no one: {made}"
    assert _refused(acks), f"the doc took a struct in her character: {acks}"


def test_what_yrs_lands_of_his_update_before_it_raises_is_his(app, flow, door_open):
    """The door open: yrs lands his node, then raises on a struct in her
    character. What landed is what his update carried, so his transaction is
    his: the point that adds his node is named after bob, not after no one."""
    from utk_curio.backend.app.collaboration import history

    _alice, _bob, acks, count = _his_node_then_a_struct_in_her_character(app, flow)

    assert "bobs" in _ids(_on_the_server(flow)), "yrs no longer lands his node before it raises"
    made = [point for point in history.points(flow.key, flow.pid)[count:] if point.get("kind") == "graph"]
    assert [(point["what"], str((point.get("by") or {}).get("account"))) for point in made] == [
        ("Node added", str(flow.bob.id)),
    ], made
    assert _refused(acks), f"an update yrs raised on was kept: {acks}"


#: What alice types: a line with an emoji, a surrogate pair in UTF-16.
WITH_A_PAIR = "été \U0001F600 é 中文\n"


@pytest.mark.parametrize("half", [5, 4], ids=["its second half", "its first half"])
def test_his_deletion_of_half_her_emojis_pair_is_refused_and_her_keys_reach_the_room(app, flow, half):
    """alice types a line with an emoji; bob's tab sends a deletion of one
    half of its surrogate pair: yrs splits the pair there wrongly, her clock
    on the server sticks, and her later keys no longer reach the room. The
    doc refuses his deletion at the door: each of her next keys reaches
    another tab of the room, and the server's code is hers."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    alice, bob, other = _tab(app, flow, "alice"), _tab(app, flow, "bob"), _tab(app, flow, "bob")
    assert alice.edit(_typed("helpers", WITH_A_PAIR))[0].get("ok") is True
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        end = dataflow_docs._clocks(entry.doc)[alice.doc.client_id]
    first = end - len(WITH_A_PAIR.encode("utf-16-le")) // 2
    ack = bob.release(b"\x00" + _deleting((alice.doc.client_id, first + half, 1)))
    alice.pump()
    acks = []
    for key in "123":
        acks += alice.edit(_typed("helpers", key))
    other.pump()

    assert _code_in(other.dataflow(), "helpers").endswith("\U0001F600 é 中文\n123"), (
        f"her keys did not reach the room: {_code_in(other.dataflow(), 'helpers')!r}"
    )
    assert _code_in(_on_the_server(flow), "helpers") == _code_in(alice.dataflow(), "helpers")
    assert all(each.get("ok") is True for each in acks), acks
    assert _refused([ack]), f"the doc took a deletion of half her emoji's pair: {ack}"


def test_his_character_cutting_her_emojis_pair_is_refused_and_her_keys_reach_the_room(app, flow):
    """alice types a line with an emoji; bob's tab sends a character as if
    typed between its pair's halves, its right origin the second half. yrs
    cuts the pair there wrongly and her clock on the server sticks. The doc
    refuses his character at the door: each of her next keys reaches
    another tab of the room, and the server's code is hers."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    alice, bob, other = _tab(app, flow, "alice"), _tab(app, flow, "bob"), _tab(app, flow, "bob")
    assert alice.edit(_typed("helpers", WITH_A_PAIR))[0].get("ok") is True
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        clocks = dataflow_docs._clocks(entry.doc)
    first = clocks[alice.doc.client_id] - len(WITH_A_PAIR.encode("utf-16-le")) // 2
    his = clocks.get(bob.doc.client_id, 0)
    ack = bob.release(_number(1) + _number(1) + _number(bob.doc.client_id) + _number(his) + bytes([4 | 0x40])
                      + _number(alice.doc.client_id) + _number(first + 5) + _text("Z") + b"\x00")
    alice.pump()
    acks = []
    for key in "123":
        acks += alice.edit(_typed("helpers", key))
    other.pump()

    assert _code_in(other.dataflow(), "helpers").endswith(" é 中文\n123"), (
        f"her keys did not reach the room: {_code_in(other.dataflow(), 'helpers')!r}"
    )
    assert _code_in(_on_the_server(flow), "helpers") == _code_in(alice.dataflow(), "helpers")
    assert all(each.get("ok") is True for each in acks), acks
    assert _refused([ack]), f"the doc took a character cutting her emoji's pair: {ack}"


def test_her_updates_sent_merged_again_leave_the_door_keeping_nothing_she_deleted(app, flow):
    """alice's tab types a line with an emoji and then deletes it; then it
    sends the two merged, as its provider sends what it held, all of which
    the doc holds already, so yrs takes in none of it. What the door keeps
    follows what the doc keeps: nothing of her line, the second half of its
    pair among it."""
    from pycrdt import merge_updates

    from utk_curio.backend.app.collaboration import dataflow_docs

    alice = _tab(app, flow, "alice")
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        start = dataflow_docs._clocks(entry.doc).get(alice.doc.client_id, 0)
    held = [alice.hold(_typed("helpers", WITH_A_PAIR))]
    assert alice.release(held[0]).get("ok") is True
    held.append(alice.hold(_erased("helpers", WITH_A_PAIR)))
    assert alice.release(held[1]).get("ok") is True

    assert alice.release(merge_updates(*held)).get("ok") is True

    end = start + len(WITH_A_PAIR.encode("utf-16-le")) // 2
    with entry.lock:
        kept = [clock for clock in range(start, end) if entry.shape.holds_content(alice.doc.client_id, clock)]
        halves = [clock for clock in range(start, end) if entry.shape.second(alice.doc.client_id, clock)]
    assert (kept, halves) == ([], []), f"the door keeps her deleted line: strings at {kept}, second halves at {halves}"


#: One level past the deepest a struct may lie in the doc's shared types at
#: its door (``update_reads.TYPE_DEPTH``, 16): the layout nests a few.
PAST_THE_TYPES = 17


def _maps_nested(client: int, clock: int, levels: int) -> bytes:
    """An update of *client* from *clock*: *levels* maps, each within the one
    before, the first under the key "k" of a root map "zz"."""
    structs = bytes([7 | 0x20]) + _number(1) + _text("zz") + _text("k") + _number(1)
    structs += b"".join(bytes([7 | 0x20]) + _number(0) + _number(client) + _number(clock + level - 1) + _text("k")
                        + _number(1) for level in range(1, levels))
    return _number(1) + _number(levels) + _number(client) + _number(clock) + structs + b"\x00"


def test_maps_nested_past_the_doors_depth_are_refused_before_anything_applies_them(app, flow, applied):
    """bob's tab sends maps nested one level deeper than the doc's door lets
    shared types nest. The doc refuses them at the door, before anything
    applies them."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    bob = _tab(app, flow, "bob")
    assert bob.edit(_typed("flood", "b"))[0].get("ok") is True
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        clock = dataflow_docs._clocks(entry.doc)[bob.doc.client_id]
    nested = _maps_nested(bob.doc.client_id, clock, PAST_THE_TYPES)

    ack = bob.release(nested)

    assert nested not in applied, "maps nested past the door's depth were applied"
    assert _refused([ack]), f"the doc took maps nested past its door's depth: {ack}"


def _maps_nested_under(parent: tuple, client: int, clock: int, levels: int) -> bytes:
    """An update of *client* from *clock*: *levels* maps, each within the one
    before, the first under the key "k" of the map whose id is *parent*."""
    parents = [parent] + [(client, clock + level) for level in range(levels - 1)]
    structs = b"".join(bytes([7 | 0x20]) + _number(0) + _number(owner) + _number(at) + _text("k") + _number(1)
                       for owner, at in parents)
    return _number(1) + _number(levels) + _number(client) + _number(clock) + structs + b"\x00"


def test_maps_nested_under_a_map_deleted_in_the_same_batch_are_refused_before_anything_applies_them(
        app, flow, applied, monkeypatch):
    """bob's tab puts a map in alice's helpers node; then, in one batch, as
    the doc's thread takes the updates that queued while it was busy, it
    deletes the map and sends maps nested under it one level deeper than
    the doc's door lets shared types nest. yrs keeps a type deleted in a
    transaction until the transaction ends, and takes in what lands in it
    meanwhile. The door reads the batch's later update against the map the
    earlier one deletes, and refuses the maps before anything applies them;
    his deletion lands."""
    from types import SimpleNamespace

    from pycrdt import Map

    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.tests.test_collaboration.test_doc_batches import _Burst

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    start = dataflow_docs._clocks(bob.doc).get(bob.doc.client_id, 0)
    assert bob.edit(lambda doc: doc.get("nodes", type=Map)["helpers"].__setitem__("doomed", Map()))[0].get("ok") is True
    nested = _maps_nested_under((bob.doc.client_id, start), bob.doc.client_id, start + 1, PAST_THE_TYPES)

    burst = _Burst(SimpleNamespace(docs=dataflow_docs, project_id=flow.pid), monkeypatch)
    held = burst.hold(lambda: alice.edit(_typed("flood", "a")))
    try:
        acks = bob.edit(lambda doc: doc.get("nodes", type=Map)["helpers"].pop("doomed")) + [bob.release(nested)]
    finally:
        burst.let_go(held)
    assert acks == [{"ok": True, "queued": True}] * 2, f"his two updates did not wait for one batch: {acks}"

    assert nested not in applied, "maps nested under a map deleted in the same batch were applied"
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        assert "doomed" not in entry.doc.get("nodes", type=Map)["helpers"].keys(), "his deletion did not land"


def test_a_doc_that_holds_maps_nested_deep_still_reads_saves_and_lists_its_versions(app, flow, door_open):
    """The door open, as a doc could take them before the door bounded them:
    bob's tab nests maps far deeper than the door lets in, under alice's
    helpers node, and alice types after it. Reading them back no longer
    recurses: the dataflow reads, a writer reads it, it saves, its versions
    list, and it reads again once opened anew from its log."""
    from pycrdt import Map

    from utk_curio.backend.app.collaboration import dataflow_docs, history

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")

    def nest(doc):
        level = doc.get("nodes", type=Map)["helpers"]
        for _ in range(1200):
            level["deep"] = Map()
            level = level["deep"]

    assert bob.edit(nest)[0].get("ok") is True
    alice.pump()
    assert alice.edit(_typed("helpers", "# hers\n"))[0].get("ok") is True

    spec = dataflow_docs.read(flow.key, flow.pid)
    assert spec is not None and "deep" in _node_in(spec["dataflow"], "helpers"), "the dataflow does not read"
    assert dataflow_docs.live(flow.key, flow.pid) is not None, "a writer cannot read the dataflow"
    assert dataflow_docs.flush(flow.pid), "the dataflow does not save"
    assert history.versions(flow.key, flow.pid) is not None, "its versions do not list"
    dataflow_docs.close_all()  # as at a stop: every open doc written and out of memory
    again = dataflow_docs.read(flow.key, flow.pid)
    assert again is not None and "deep" in _node_in(again["dataflow"], "helpers"), "it does not read opened anew"


def test_a_node_key_holding_json_text_nested_deep_still_reads_saves_and_lists_its_versions(app, flow):
    """bob's tab sets a key of alice's helpers node to JSON text nested far
    deeper than any writer of Curio's nests a value: a string, which the
    door lets in. The dataflow still reads, a writer reads it, it saves and
    its versions list: a text that does not read as JSON is kept as it is."""
    from pycrdt import Map

    from utk_curio.backend.app.collaboration import dataflow_docs, history

    deep = "[" * 200_000 + "]" * 200_000
    acks = _tab(app, flow, "bob").edit(lambda doc: doc.get("nodes", type=Map)["helpers"].__setitem__("deep", deep))

    spec = dataflow_docs.read(flow.key, flow.pid)
    assert spec is not None and _node_in(spec["dataflow"], "helpers").get("deep") == deep, "the dataflow does not read"
    assert dataflow_docs.live(flow.key, flow.pid) is not None, "a writer cannot read the dataflow"
    assert dataflow_docs.flush(flow.pid), "the dataflow does not save"
    assert history.versions(flow.key, flow.pid) is not None, "its versions do not list"
    assert acks and acks[0].get("ok") is True, acks


def test_two_tabs_setting_one_key_at_once_leave_the_door_keeping_only_the_value_that_stays(app, flow):
    """Alice's and bob's tabs set the same new key of the helpers node at
    once, each to a map holding a text of emoji. yrs keeps one value and
    deletes the other as it takes the second in, which neither update's
    deletions name. What the door keeps follows what the doc keeps: the
    second halves of the value that stays, and none of the other's."""
    from pycrdt import Map, Text

    from utk_curio.backend.app.collaboration import dataflow_docs

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        before = sum(len(clocks) for clocks in entry.shape.seconds.values())

    def setting(emoji):
        return lambda doc: doc.get("nodes", type=Map)["helpers"].__setitem__("k", Map({"t": Text(emoji * 50)}))

    assert alice.edit(setting("\U0001F600"))[0].get("ok") is True
    assert bob.edit(setting("\U0001F601"))[0].get("ok") is True  # his tab has not taken hers

    with entry.lock:
        kept = str(entry.doc.get("nodes", type=Map)["helpers"]["k"]["t"])
        halves = sum(len(clocks) for clocks in entry.shape.seconds.values()) - before
    assert kept in ("\U0001F600" * 50, "\U0001F601" * 50), kept
    assert halves == 50, f"the door keeps {halves} second halves where the doc keeps 50"


def test_a_doc_opened_anew_holding_a_value_the_door_does_not_read_still_refuses_half_a_pair(app, flow, monkeypatch):
    """alice types a line with an emoji; then a value nested past the door's
    depth lands past the door, as one could before the door bounded values.
    Opened anew from its log, the doc does not read whole as the door reads
    updates, but the door keeps what it can of it: bob's deletion of the
    second half of her emoji's pair is refused, and her line stays as she
    typed it."""
    from utk_curio.backend.app.collaboration import dataflow_docs, update_reads

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    assert alice.edit(_typed("helpers", WITH_A_PAIR))[0].get("ok") is True
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        clocks = dataflow_docs._clocks(entry.doc)
    second = clocks[alice.doc.client_id] - len(WITH_A_PAIR.encode("utf-16-le")) // 2 + 5
    with monkeypatch.context() as door:
        door.setattr(dataflow_docs, "_at_the_door",
                     lambda _entry, data, _held: (update_reads.read(data) or update_reads.Read((), {}), None))
        planted = bob.release(_a_deep_value(bob.doc.client_id, clocks.get(bob.doc.client_id, 0), PAST_THE_DEPTH))
    assert planted.get("ok") is True, planted
    dataflow_docs.close_all()  # as at a stop: every open doc written and out of memory

    ack = _tab(app, flow, "bob").release(b"\x00" + _deleting((alice.doc.client_id, second, 1)))

    assert _code_in(_on_the_server(flow), "helpers").endswith(WITH_A_PAIR), "his deletion split her emoji's pair"
    assert _refused([ack]), f"the doc opened anew took a deletion of half her emoji's pair: {ack}"


def _with_her_rasterization(node_id: str):
    """A change of the Trill dataflow that adds the node *node_id*, of
    alice's Rasterization, and names Rasterization in the lockfile, as her
    Add of the package does with a node of it."""

    def edit(dataflow: dict) -> None:
        dataflow["nodes"] = [*dataflow.get("nodes", []), _node(node_id)]
        dataflow["packages"] = [*dataflow.get("packages", []), RASTERIZATION_DIR]

    return edit


def test_her_sync_after_a_reconnect_that_carries_his_change_with_hers_is_hers_as_before(app, client, flow, sandbox):
    """Both tabs have typed. alice's tab then holds a change of bob's tab that
    the server's doc does not (as when the server lost the last change it
    relayed): more of his typing. It makes one of its own while its
    connection is down: a node of her Rasterization, which her lockfile
    names. Its sync, once the connection is back, carries both, neither from
    its tab's first clock, each needing only what the doc holds: the doc
    takes it, in one transaction that took in only what her tab sent: hers,
    as before. Her record gains Rasterization, the point is named after her,
    and bob's play of her node gets her Rasterization's modules."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history, owner_uses

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    assert alice.edit(_typed("helpers", "# hers\n"))[0].get("ok") is True
    assert bob.edit(_typed("flood", "# his\n"))[0].get("ok") is True
    alice.pump()
    bob.pump()
    count = len(history.points(flow.key, flow.pid))
    alice.take(bob.hold(_typed("flood", "# more of his\n")))
    alice.hold(_in_trill(_with_her_rasterization("calc")))

    assert alice.reconnect(app, flow.tokens["alice"]).get("ok") is True
    _answer, ack = alice.answers[-1]
    assert ack.get("ok") is True, ack
    assert "calc" in _ids(_on_the_server(flow)), "her sync's answer did not land"
    assert _code_in(_on_the_server(flow), "flood").endswith("# more of his\n"), "his change in it did not land"
    assert dataflow_docs.flush(flow.pid)

    assert owner_uses.recorded(flow.key, flow.pid).package(RASTERIZATION_DIR), (
        "her node, in her sync's answer, is not on her record"
    )
    made = [point for point in history.points(flow.key, flow.pid)[count:] if point.get("kind") == "graph"]
    assert [(point["what"], str(point["by"]["account"])) for point in made] == [
        ("Node added", str(flow.alice.id)),
    ], made
    assert _play(client, flow, sandbox, "bob", "calc")["package_modules"]["root"] == _sources(
        flow.key, RASTERIZATION_DIR,
    )


def test_her_sync_after_a_reconnect_that_carries_his_node_with_hers_after_it_is_hers_as_before(
    app, client, flow, sandbox,
):
    """As above, but the change of bob's tab that alice's holds is a node,
    and hers, a node of her Rasterization, comes after it in the dataflow, so
    her change needs his. Her tab's client id is the higher, so her sync's
    answer holds her structs before his, as yrs writes an update: yrs lands
    it whole all the same, and so the doc takes it, in one transaction that
    took in only what her tab sent: hers, as before. Her record gains
    Rasterization, the point is named after her, and bob's play of her node
    gets her Rasterization's modules."""
    from pycrdt import Doc

    from utk_curio.backend.app.collaboration import dataflow_docs, history, owner_uses

    alice, bob = _tab(app, flow, "alice", client_id=2 ** 52 + 5), _tab(app, flow, "bob", client_id=1001)
    assert alice.edit(_typed("helpers", "# hers\n"))[0].get("ok") is True
    assert bob.edit(_typed("flood", "# his\n"))[0].get("ok") is True
    alice.pump()
    bob.pump()
    count = len(history.points(flow.key, flow.pid))
    alice.take(bob.hold(_in_trill(_with_node(_node("bobs")))))
    hers = alice.hold(_in_trill(_with_her_rasterization("calc")))
    alone = Doc()
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        alone.apply_update(entry.doc.get_update())
    alone.apply_update(hers)
    mine = alice.doc.client_id
    assert dataflow_docs._clocks(alone).get(mine, 0) < dataflow_docs._clocks(alice.doc)[mine], (
        "her change lands without his: it does not need his"
    )

    assert alice.reconnect(app, flow.tokens["alice"]).get("ok") is True
    _answer, ack = alice.answers[-1]
    assert ack.get("ok") is True, ack
    assert {"bobs", "calc"} <= set(_ids(_on_the_server(flow))), "her sync's answer did not land"
    assert dataflow_docs.flush(flow.pid)

    assert owner_uses.recorded(flow.key, flow.pid).package(RASTERIZATION_DIR), (
        "her node, in her sync's answer, is not on her record"
    )
    made = [point for point in history.points(flow.key, flow.pid)[count:] if point.get("kind") == "graph"]
    assert [(point["what"], str(point["by"]["account"])) for point in made] == [
        ("2 nodes added", str(flow.alice.id)),
    ], made
    assert _play(client, flow, sandbox, "bob", "calc")["package_modules"]["root"] == _sources(
        flow.key, RASTERIZATION_DIR,
    )


def test_her_changes_held_offline_then_sent_merged_after_her_sync_are_kept_as_hers(app, flow):
    """alice's tab, past its first clock, makes three changes while its
    connection is down, one a node of her Rasterization named in her
    lockfile. Its sync once the connection is back carries them all; then
    the tab sends the three merged, as its provider sends what it held, all
    of which the doc holds already. Neither is refused, and her change is
    hers: her record gains Rasterization."""
    from pycrdt import merge_updates

    from utk_curio.backend.app.collaboration import dataflow_docs, owner_uses

    alice = _tab(app, flow, "alice")
    assert alice.edit(_typed("helpers", "# hers\n"))[0].get("ok") is True
    held = [alice.hold(_typed("helpers", "# one\n")), alice.hold(_in_trill(_with_her_rasterization("calc"))),
            alice.hold(_typed("calc", "# two\n"))]

    assert alice.reconnect(app, flow.tokens["alice"]).get("ok") is True
    _answer, answered = alice.answers[-1]
    merged = alice.release(merge_updates(*held))

    assert answered.get("ok") is True, answered
    assert merged.get("ok") is True, merged
    flow_now = _on_the_server(flow)
    assert _code_in(flow_now, "helpers").endswith("# hers\n# one\n") and "# two\n" in _code_in(flow_now, "calc")
    assert dataflow_docs.flush(flow.pid)
    assert owner_uses.recorded(flow.key, flow.pid).package(RASTERIZATION_DIR), "her held change is not hers"


def test_an_agents_write_for_her_among_tabs_that_type_is_hers_and_their_typing_theirs(app, client, flow, sandbox):
    """alice's tab types, an agent she asked for adds a node of her
    Rasterization and names Rasterization in her lockfile, bob's tab types
    into that node's code and alice's types again: each transaction took in
    only what it made, so the agent's write is hers, as before, and each
    typing is its tab's. Her record gains Rasterization, bob's play of the
    agent's node gets its modules, and the history names each change after
    who made it: her one typing point holds both her keys."""
    from utk_curio.backend.app.collaboration import dataflow_docs, history, owner_uses

    alice, bob = _tab(app, flow, "alice"), _tab(app, flow, "bob")
    count = len(history.points(flow.key, flow.pid))
    assert alice.edit(_typed("helpers", "# hers\n"))[0].get("ok") is True
    spec, _update, ahead = _made_ahead(flow, _with_her_rasterization("calc"))
    _agent_writes(app, flow, "alice", spec, ahead)
    bob.pump()
    assert bob.edit(_typed("calc", "# his\n"))[0].get("ok") is True
    alice.pump()
    assert alice.edit(_typed("helpers", "# hers again\n"))[0].get("ok") is True
    assert dataflow_docs.flush(flow.pid)

    assert owner_uses.recorded(flow.key, flow.pid).package(RASTERIZATION_DIR), (
        "the agent's write she asked for is not on her record"
    )
    assert _play(client, flow, sandbox, "bob", "calc")["package_modules"]["root"] == _sources(
        flow.key, RASTERIZATION_DIR,
    )
    entry = dataflow_docs._open_entry(flow.pid)
    with entry.lock:
        history.close_typing(entry)
    made = history.points(flow.key, flow.pid)[count:]
    agents = [point for point in made if point.get("kind") == "agent"]
    assert [point["by"].get("agent") for point in agents] == [COORD], made
    typed = {(note["node"], str(point["by"]["account"])) for point in made if point.get("kind") == "typing"
             for note in point.get("notes") or []}
    assert typed == {("helpers", str(flow.alice.id)), ("calc", str(flow.bob.id))}, made
    (hers,) = [point for point in made if point.get("kind") == "typing"
               and str(point["by"]["account"]) == str(flow.alice.id)]
    code = _code_in(history.dataflow_at(flow.key, flow.pid, hers["id"]), "helpers")
    assert "# hers\n" in code and "# hers again\n" in code, f"her typing point holds {code!r}, not both her keys"
