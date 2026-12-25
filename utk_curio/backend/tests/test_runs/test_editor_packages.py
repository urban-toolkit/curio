"""What an invited editor's runs use of the owner's packages and models.

alice owns a dataflow that uses two things of her store: her package
``ai.test.flood-tools@1``, which its lockfile names and whose node imports the
module ``flood_helpers`` the package ships, and her model
``ai.test.flood-model@1``, dropped onto its ``flood`` node. Her store also
holds Rasterization (``curio.rasterization@1``) and a second model, ``ai.test.private-model@1``,
which the dataflow does not use, though a node of Rasterization's and a node whose code
names that model are on it, as a tab could write them. bob is an editor she
invited, erin was one until alice took her off and now watches, and carol was
never invited.

A run of bob's on alice's dataflow, a play, a run on the server or one an
agent makes, runs the package node with the modules of alice's copy and the
model with her weights, as her own run does. Rasterization and the second model stay
hers: bob's runs get neither. erin's and carol's runs get nothing of her store,
and the package node does not run for them (``test_link_package_nodes.py``).
The agents bob drives hold the skills of the dataflow's packages. Nothing is
added to bob's store, and he cannot publish, export or remove her package.

What bob works with follows the same rule: every canvas of her dataflow lists
the packages it uses from her store, so his and a watcher's draw their nodes;
his call of her package's backend runs her copy; his agent judges a node's
imports by the modules his runs get, and lists, checks and reads the packages
and models his runs can use, his own among them, and nothing else of hers; and
his runs name her node libraries for an isolated sandbox to read after his own.
A new node of her package starts on his canvas with the code it starts with on
hers, or with that of his own copy of the package, when his account has one.

A node of hers can be saved into a package of one's own, by bob and by carol,
who has the dataflow's link alone. The copy names the package whose functions
it calls and the model it loads, which come with the save when the shared
catalog has them. A save that needs what only alice has is refused, unless
the package it goes into named it already: the refusal says to ask her to
export it, and once that is imported the same save lands. A model whose
weights Curio downloads, and a hosted guest, are refused as on a dataflow of
one's own.

The sandbox is a fake behind ``node_exec.sandbox_request``, and an agent's run
reaches a fake behind ``runner._http_exec``. The module is here, beside the
other runs' tests, for their database in a file: a run on the server writes
from threads of its own (``conftest.py``).
"""
from __future__ import annotations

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
FLOOD_MODEL = "ai.test.flood-model"
PRIVATE_MODEL = "ai.test.private-model"
RASTERIZATION_DIR = "curio.rasterization@1"
SKILL = "flood-depths"
ATTACHMENT = "att-editor-packages"
TOKENS = {"bob": "bob-token-for-tests", "erin": "erin-token-for-tests", "carol": "carol-token-for-tests"}
#: alice's dataflow: a node of her package, a node her model was dropped
#: onto, a node of Rasterization's and a node whose code names her second model. The
#: first line of each node's code names it in what the sandbox is sent.
NODES = {
    "helpers": ("ai.test.flood-tools/depth", "from flood_helpers import depth\nreturn depth(2)\n"),
    "flood": ("curio.builtin/python-computation", f'model = curio_load_model("{FLOOD_MODEL}")\nreturn 1\n'),
    "calc": ("curio.rasterization/raster-calculator", "return 1\n"),
    "private": ("curio.builtin/python-computation", f'model = curio_load_model("{PRIVATE_MODEL}")\nreturn 1\n'),
}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _code(node_id: str) -> str:
    return f"# node {node_id}\n{NODES[node_id][1]}"


def _account(db, username: str):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=TOKENS[username]))
    db.session.commit()
    return user


def _key(user) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(user)


def _write(folder: Path, files: dict) -> None:
    for relative, text in files.items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _tools_package(key: str) -> None:
    """alice's package as an install leaves it: one Python node, the module
    beside it, and one skill for the agents."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    _write(user_packages_dir(key) / TOOLS_DIR, {
        "manifest.json": json.dumps({
            "id": TOOLS, "version": "1.0.0", "name": "Flood tools", "publisher": "Test", "license": "MIT",
            "compatibility": {"major": 1}, "dependencies": {"packages": {}, "python": {}, "js": {}},
            "templates": [{
                "id": "depth", "label": "Depth", "category": "computation", "engine": "python", "editor": "code",
                "behavior": "code", "hasCode": True, "inputPorts": [],
                "outputPorts": [{"types": ["JSON"], "cardinality": "1"}], "source": "sources/depth.py",
            }],
        }),
        "sources/depth.py": "return 1\n",
        "sources/flood_helpers.py": "def depth(value):\n    return value * 2\n",
        f"skills/{SKILL}/SKILL.md": (
            f"---\nname: {SKILL}\ndescription: Use this skill when a node works on flood depths.\n"
            "license: MIT\nmetadata:\n  author: test\n---\nRead a flood's depths with flood_helpers.depth.\n"
        ),
    })


def _model_package(key: str, package_id: str) -> None:
    """The model package *package_id* in the store *key*, holding its weights."""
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


@pytest.fixture()
def flow(client, db, user_and_token):
    """alice's dataflow, its packages and models in her store, an agent
    attached to it, bob invited to edit it, and erin invited, then taken off."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects import storage as projects_storage

    alice, alice_token = user_and_token
    people = SimpleNamespace(alice=alice, bob=_account(db, "bob"), erin=_account(db, "erin"),
                             carol=_account(db, "carol"))
    key = _key(alice)
    _tools_package(key)
    _model_package(key, FLOOD_MODEL)
    _model_package(key, PRIVATE_MODEL)
    shutil.copytree(REPO / "packages" / RASTERIZATION_DIR, user_packages_dir(key) / RASTERIZATION_DIR)

    resp = client.post("/api/projects", json={
        "name": "Flood check", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": [],
    }, headers=_auth(alice_token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    pid = resp.get_json()["id"]
    spec = projects_storage.read_spec(key, pid)
    dataflow = spec["dataflow"]
    dataflow["nodes"] = [
        {"id": node_id, "type": node_type, "content": _code(node_id), "in": "DEFAULT", "out": "DEFAULT",
         "goal": "", "x": 0, "y": 0,
         "metadata": {"modelRefs": [{"id": FLOOD_MODEL}]} if node_id == "flood" else {}}
        for node_id, (node_type, _content) in NODES.items()
    ]
    dataflow["edges"] = []
    dataflow["packages"] = [TOOLS_DIR]
    dataflow["agentAttachments"] = [{
        "attachmentId": ATTACHMENT, "coord": "agent.curio.node-builder@1",
        "target": {"kind": "node", "targetId": "flood"},
    }]
    projects_storage.write_spec(key, pid, spec)
    access.add_editor(alice, pid, "bob")
    access.add_editor(alice, pid, "erin")
    access.remove_editor(alice, pid, people.erin.id)
    return SimpleNamespace(pid=pid, key=key, people=people, tokens={"alice": alice_token, **TOKENS})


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


def _play(client, flow, sandbox, who: str, node_id: str) -> dict | None:
    """*who*'s play of the node *node_id* of alice's dataflow: what it sent the
    sandbox, None when it sent nothing."""
    before = len(sandbox.sent)
    resp = client.post("/processPythonCode", json={
        "code": _code(node_id), "nodeType": NODES[node_id][0], "dataflowId": flow.pid,
        "input": {"path": "", "dataType": "str"}, "saveOutputDataset": False,
    }, headers=_auth(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return sandbox.sent[-1] if len(sandbox.sent) > before else None


def _server_run(client, flow, sandbox, who: str, *node_ids: str) -> dict:
    """*who*'s run on the server of the nodes *node_ids* of alice's dataflow,
    to its end: what each node sent the sandbox, by its id."""
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.extensions import db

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


def _sources(key: str, dir_name: str) -> str:
    from utk_curio.backend.app.packages.repositories.store import package_dir

    return str(package_dir(key, dir_name) / "sources")


def _folder(key: str, dir_name: str) -> str:
    from utk_curio.backend.app.packages.repositories.store import package_dir

    return str(package_dir(key, dir_name))


# ---------------------------------------------------------------------------
# What the dataflow uses runs from the owner's store, for her and her editors
# ---------------------------------------------------------------------------

def test_her_package_node_imports_her_copys_modules_for_her_and_the_editor_she_invited_only(client, flow, sandbox):
    """A play of the node of alice's package, which her dataflow's lockfile
    names, imports the module her copy ships, for alice and for bob, whose
    store does not hold the package. erin, whom she took off her editors, and
    carol, never invited, get nothing of her store: their play of it sends the
    sandbox nothing."""
    played = {who: _play(client, flow, sandbox, who, "helpers") for who in ("alice", "bob", "erin", "carol")}

    hers = {"root": _sources(flow.key, TOOLS_DIR), "names": ["flood_helpers"]}
    assert {who: played[who].get("package_modules") for who in ("alice", "bob")} == {"alice": hers, "bob": hers}
    assert (played["erin"], played["carol"]) == (None, None)


def test_the_model_her_dataflow_uses_runs_from_her_store_for_her_and_the_editor_she_invited_only(
    client, flow, sandbox,
):
    """A play of the node alice's model was dropped onto loads her weights,
    for alice and for bob, who never added the model. erin and carol get no
    model of hers, as before."""
    models = {who: _play(client, flow, sandbox, who, "flood").get("models")
              for who in ("alice", "bob", "erin", "carol")}

    hers = {FLOOD_MODEL: _folder(flow.key, f"{FLOOD_MODEL}@1")}
    assert models == {"alice": hers, "bob": hers, "erin": None, "carol": None}


def test_an_editors_run_on_the_server_runs_her_package_and_her_model_and_nothing_else_of_hers(
    client, flow, sandbox,
):
    """bob's run on the server of alice's dataflow runs each node as his play
    does: the node of her package with her copy's module, the node her model
    was dropped onto with her weights, and Rasterization's node and the node naming
    her second model with nothing of hers."""
    bodies = _server_run(client, flow, sandbox, "bob", "helpers", "flood", "calc", "private")

    assert bodies["helpers"].get("package_modules") == {
        "root": _sources(flow.key, TOOLS_DIR), "names": ["flood_helpers"],
    }
    assert bodies["flood"].get("models") == {FLOOD_MODEL: _folder(flow.key, f"{FLOOD_MODEL}@1")}
    assert bodies["calc"].get("package_modules") is None
    assert bodies["private"].get("models") is None
    assert all(body["user_key"] == _key(flow.people.bob) for body in bodies.values())


def test_an_editors_agent_holds_her_dataflows_package_skills_and_runs_its_model_from_her_store(
    client, flow, monkeypatch,
):
    """bob's chat on alice's dataflow lists the skill her package ships, as
    hers does, and not Rasterization's, which the dataflow does not use; and his
    agent's run of the node her model was dropped onto loads her weights."""
    listed = {}
    for who in ("alice", "bob"):
        resp = client.get(f"/api/agents/projects/{flow.pid}/attachments/{ATTACHMENT}/skills",
                          headers=_auth(flow.tokens[who]))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        listed[who] = [skill["name"] for skill in resp.get_json()["skills"]]
    assert SKILL in listed["alice"] and "rasterization" not in listed["alice"], listed
    assert listed["bob"] == listed["alice"]

    payload = _agent_run(client, flow, monkeypatch, "bob", "flood")
    assert payload.get("models") == {FLOOD_MODEL: _folder(flow.key, f"{FLOOD_MODEL}@1")}, payload


def test_a_package_and_a_model_of_hers_the_dataflow_does_not_use_stay_hers(client, flow, sandbox, monkeypatch):
    """Rasterization and alice's second model are in her store and not in what her
    dataflow uses: bob's agent's runs and bob's plays of their nodes get
    neither, from her store or his. alice's plays get both."""
    assert _agent_run(client, flow, monkeypatch, "bob", "calc").get("package_modules") is None
    assert _agent_run(client, flow, monkeypatch, "bob", "private").get("models") is None
    assert _play(client, flow, sandbox, "bob", "calc").get("package_modules") is None
    assert _play(client, flow, sandbox, "bob", "private").get("models") is None

    assert _play(client, flow, sandbox, "alice", "calc")["package_modules"]["root"] == _sources(flow.key, RASTERIZATION_DIR)
    assert _play(client, flow, sandbox, "alice", "private")["models"] == {
        PRIVATE_MODEL: _folder(flow.key, f"{PRIVATE_MODEL}@1"),
    }


# ---------------------------------------------------------------------------
# The editor runs with her package; it stays hers
# ---------------------------------------------------------------------------

def test_an_editor_runs_her_package_and_cannot_publish_export_or_remove_it(
    client, flow, sandbox, tmp_curio, monkeypatch,
):
    """bob's plays run with alice's package and model, and add neither to his
    store. His Publish, Export and Remove of her package are refused, and her
    copy, her dataflow's lockfile and the shared catalog stay as they were."""
    from utk_curio.backend.app.packages.repositories.store import list_user_packages, package_dir
    from utk_curio.backend.app.packages.routes import common as routes_common
    from utk_curio.backend.app.projects import storage as projects_storage

    catalog = tmp_curio / "catalog"
    catalog.mkdir()
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(catalog))
    monkeypatch.setattr(routes_common, "CURIO_ALLOW_FACTORY_CATALOG_PUBLISH", True)
    assert _play(client, flow, sandbox, "bob", "helpers").get("package_modules") == {
        "root": _sources(flow.key, TOOLS_DIR), "names": ["flood_helpers"],
    }
    assert _play(client, flow, sandbox, "bob", "flood").get("models") == {
        FLOOD_MODEL: _folder(flow.key, f"{FLOOD_MODEL}@1"),
    }

    bob = _auth(flow.tokens["bob"])
    for method, path, body in (
        ("post", "/api/packages/factory/publish-catalog", {"dirName": TOOLS_DIR}),
        ("get", f"/api/packages/{TOOLS_DIR}/archive", None),
        ("delete", f"/api/packages/{TOOLS_DIR}", None),
        ("delete", f"/api/packages/{TOOLS_DIR}?unusedOnly=true", None),
        ("delete", f"/api/packages/projects/{flow.pid}/{TOOLS_DIR}", None),
    ):
        resp = getattr(client, method)(path, json=body, headers=bob)
        assert resp.status_code == 404, f"{method} {path}: {resp.status_code} {resp.get_data(as_text=True)[:200]}"

    assert (package_dir(flow.key, TOOLS_DIR) / "sources" / "flood_helpers.py").is_file()
    assert TOOLS_DIR in projects_storage.read_spec(flow.key, flow.pid)["dataflow"]["packages"]
    assert list(catalog.iterdir()) == []
    hers = {TOOLS_DIR, f"{FLOOD_MODEL}@1", f"{PRIVATE_MODEL}@1", RASTERIZATION_DIR}
    assert not hers & {folder.name for folder in list_user_packages(_key(flow.people.bob))}


# ---------------------------------------------------------------------------
# What the editor works with: the canvas, the package backends, the agents'
# gate and the node libraries
# ---------------------------------------------------------------------------

#: alice's package with a backend handler, which her dataflow uses too.
COUNTER = "ai.test.flood-counter"
COUNTER_DIR = f"{COUNTER}@1"
#: A package of bob's own, which alice's dataflow does not use.
TIDE = "ai.test.tide-tools"
TIDE_DIR = f"{TIDE}@1"


@pytest.fixture()
def counter(flow):
    """alice's package with a backend, pinned as an install pins it, which her
    dataflow's lockfile names too."""
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir
    from utk_curio.backend.app.projects import storage as projects_storage

    _write(user_packages_dir(flow.key) / COUNTER_DIR, {
        "manifest.json": json.dumps({
            "id": COUNTER, "version": "1.0.0", "name": "Flood counter", "publisher": "Test", "license": "MIT",
            "compatibility": {"major": 1}, "permissions": ["server-code"],
            "dependencies": {"packages": {}, "python": {}, "js": {}},
            "backend": {"entry": "backend/handler.py", "handlers": [{"name": "word-count", "timeoutClass": "quick"}]},
            "templates": [{
                "id": "count", "label": "Count", "category": "computation", "engine": "python", "editor": "code",
                "behavior": "code", "hasCode": True, "inputPorts": [],
                "outputPorts": [{"types": ["JSON"], "cardinality": "1"}], "source": "sources/count.py",
            }],
        }),
        "sources/count.py": "return 1\n",
        "backend/handler.py": (
            "def _count(payload):\n"
            "    return {'words': len(str(payload.get('text', '')).split())}\n"
            "HANDLERS = {'word-count': _count}\n"
        ),
    })
    assert backend_runtime.record_entry_pin(flow.key, COUNTER_DIR)
    spec = projects_storage.read_spec(flow.key, flow.pid)
    spec["dataflow"]["packages"].append(COUNTER_DIR)
    projects_storage.write_spec(flow.key, flow.pid, spec)
    return COUNTER_DIR


def _tide_package(key: str) -> None:
    """bob's own package: one Python node and the module beside it."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    _write(user_packages_dir(key) / TIDE_DIR, {
        "manifest.json": json.dumps({
            "id": TIDE, "version": "1.0.0", "name": "Tide tools", "publisher": "Test", "license": "MIT",
            "compatibility": {"major": 1}, "dependencies": {"packages": {}, "python": {}, "js": {}},
            "templates": [{
                "id": "tide", "label": "Tide", "category": "computation", "engine": "python", "editor": "code",
                "behavior": "code", "hasCode": True, "inputPorts": [],
                "outputPorts": [{"types": ["JSON"], "cardinality": "1"}], "source": "sources/tide.py",
            }],
        }),
        "sources/tide.py": "return 1\n",
        "sources/tide_helpers.py": "def level(value):\n    return value\n",
    })


def test_every_canvas_of_her_dataflow_lists_the_packages_it_uses_from_her_store(client, flow):
    """The canvas of alice's dataflow lists the packages it uses as her store
    holds them, each read-only, so it draws their nodes: hers, bob's, whom she
    invited, and those of erin and carol, who open it by its link and watch.
    Her package and her model are listed, and Rasterization and her second model,
    which it does not use, are not. Only their manifests are read: her
    package's README is not listed. Nothing is added to anyone's store. A
    dataflow that is gone lists nothing, and no one signed out reads it."""
    from utk_curio.backend.app.packages.repositories.store import list_user_packages, package_dir

    (package_dir(flow.key, TOOLS_DIR) / "README.md").write_text("Her notes on the flood tools.\n", encoding="utf-8")
    listed = {}
    for who in ("alice", "bob", "erin", "carol"):
        resp = client.get(f"/api/packages/dataflows/{flow.pid}", headers=_auth(flow.tokens[who]))
        assert resp.status_code == 200, f"{who}: {resp.status_code} {resp.get_data(as_text=True)[:200]}"
        rows = resp.get_json()["packages"]
        assert not [row["dirName"] for row in rows if "readme" in row], rows
        listed[who] = {row["dirName"]: row.get("readOnly") for row in rows}

    hers = {TOOLS_DIR: True, f"{FLOOD_MODEL}@1": True}
    assert listed == {"alice": hers, "bob": hers, "erin": hers, "carol": hers}
    gone = client.get("/api/packages/dataflows/no-such-dataflow", headers=_auth(flow.tokens["bob"]))
    assert gone.status_code == 404
    assert client.get(f"/api/packages/dataflows/{flow.pid}").status_code == 401
    for who in ("bob", "erin", "carol"):
        assert not set(hers) & {folder.name for folder in list_user_packages(_key(getattr(flow.people, who)))}


def test_an_editors_call_of_her_package_backend_runs_her_copy(client, flow, counter):
    """bob's call of the backend of alice's package, which her dataflow uses,
    from her dataflow's canvas runs her copy, as his runs of its nodes do.
    His call that names no dataflow, and the calls of erin, whom she took off
    her editors, and of carol, never invited, find no such package, as
    before. Nothing of hers is added to bob's store."""
    from utk_curio.backend.app.packages.repositories.store import list_user_packages

    def call(who, **body):
        return client.post(f"/api/packages/{counter}/backend/word-count",
                           json={"payload": {"text": "high tide at noon"}, **body},
                           headers=_auth(flow.tokens[who]))

    for who in ("alice", "bob"):
        resp = call(who, dataflowId=flow.pid)
        assert resp.status_code == 200, f"{who}: {resp.status_code} {resp.get_data(as_text=True)[:300]}"
        reply = resp.get_json()["reply"]
        assert reply["ok"] is True and reply["result"] == {"words": 4}, reply

    refused = {
        "bob, naming no dataflow": call("bob").status_code,
        "erin": call("erin", dataflowId=flow.pid).status_code,
        "carol": call("carol", dataflowId=flow.pid).status_code,
    }
    assert refused == {"bob, naming no dataflow": 404, "erin": 404, "carol": 404}
    assert counter not in {folder.name for folder in list_user_packages(_key(flow.people.bob))}


def test_an_editors_agent_judges_imports_by_the_modules_his_runs_get(client, flow):
    """The gate an agent's Python code passes judges a node's imports by the
    modules a run hands that node. For bob's agent on alice's dataflow those
    are what his runs get: her package's, which her dataflow uses, and his
    own package's, and not Rasterization's, which her store holds and her dataflow
    does not use. alice's agent judges them by her store's, as before."""
    from flask import g

    from utk_curio.backend.app.agents.application.turns import grounding
    from utk_curio.backend.app.projects import storage as projects_storage

    _tide_package(_key(flow.people.bob))
    spec = projects_storage.read_spec(flow.key, flow.pid)
    nodes = {node["id"]: node for node in spec["dataflow"]["nodes"]}
    node_types = {"helpers": NODES["helpers"][0], "calc": NODES["calc"][0], "tide": f"{TIDE}/tide"}
    seen = {}
    for who in ("alice", "bob"):
        with client.application.test_request_context():
            g.user = getattr(flow.people, who)
            base = grounding._solve_grounding_base(flow.key, flow.pid, spec, nodes, ["helpers"])
            reachable = {
                name: grounding._grounding_context(
                    flow.key, flow.pid, {}, node_type=node_type, base=base, code_engine="python",
                ).reachable_modules
                for name, node_type in node_types.items()
            }
        handed = {name for name, entry in base["package_modules"].items() if entry["added"]}
        seen[who] = (handed, reachable)

    assert seen["bob"] == ({"flood_helpers", "tide_helpers"}, {
        "helpers": frozenset({"flood_helpers"}), "calc": frozenset(), "tide": frozenset({"tide_helpers"}),
    })
    alices, alices_reachable = seen["alice"]
    assert "flood_helpers" in alices and "tide_helpers" not in alices
    assert alices_reachable["helpers"] == frozenset({"flood_helpers"})
    assert alices_reachable["calc"] and alices_reachable["calc"] <= alices
    assert alices_reachable["tide"] == frozenset()


def test_an_editors_runs_of_her_dataflow_name_her_node_libraries_after_his_own(client, flow, sandbox):
    """Under fork isolation each account's node libraries, a package's Python
    dependencies among them, are a folder of its own. bob's play and his run
    on the server of alice's dataflow name hers, for the sandbox to read after
    his own (``library_keys``). alice's runs name no one else's, nor do
    erin's and carol's, of a node of Curio's own."""
    plays = (("alice", "helpers"), ("bob", "helpers"), ("erin", "flood"), ("carol", "flood"))
    named = {who: _play(client, flow, sandbox, who, node_id).get("library_keys") for who, node_id in plays}
    assert named == {"alice": None, "bob": [flow.key], "erin": None, "carol": None}

    sandbox.bodies.clear()
    bodies = _server_run(client, flow, sandbox, "bob", "helpers", "flood")
    assert {node_id: body.get("library_keys") for node_id, body in bodies.items()} == {
        "helpers": [flow.key], "flood": [flow.key],
    }


def test_a_javascript_nodes_runs_name_their_account_as_a_python_nodes_do(client, flow, sandbox):
    """A JavaScript node's runs name the account they are for, and for an
    editor the owner invited her key after his (``library_keys``), as a
    Python node's runs do: under fork isolation its Node runs as his system
    account, and its input is read for him. bob's play and his run on the
    server of a JavaScript node of alice's dataflow name his key, then hers;
    alice's and carol's plays name their own key alone. A Solve's or a
    validation's run of it for bob names his key, then hers."""
    from utk_curio.backend.app.execution import runner
    from utk_curio.backend.app.packages import service as packages_services
    from utk_curio.backend.app.projects import storage as projects_storage

    code = "// # node lines\nreturn 1;\n"
    spec = projects_storage.read_spec(flow.key, flow.pid)
    spec["dataflow"]["nodes"].append({
        "id": "lines", "type": "curio.builtin/js-computation", "content": code, "in": "DEFAULT", "out": "DEFAULT",
        "goal": "", "x": 0, "y": 0, "metadata": {},
    })
    projects_storage.write_spec(flow.key, flow.pid, spec)

    def play(who):
        resp = client.post("/processJavaScriptCode", json={
            "code": code, "nodeType": "curio.builtin/js-computation", "dataflowId": flow.pid,
            "input": {"path": "", "dataType": "str"}, "saveOutputDataset": False,
        }, headers=_auth(flow.tokens[who]))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = [sent for sent in sandbox.sent if "# node lines" in sent["code"]][-1]
        return body.get("user_key"), body.get("library_keys")

    assert {who: play(who) for who in ("alice", "bob", "carol")} == {
        "alice": (flow.key, None), "bob": (_key(flow.people.bob), [flow.key]),
        "carol": (_key(flow.people.carol), None),
    }

    sandbox.bodies.clear()
    body = _server_run(client, flow, sandbox, "bob", "lines")["lines"]
    assert (body.get("user_key"), body.get("library_keys")) == (_key(flow.people.bob), [flow.key])

    sent: list = []

    def _exec(_endpoint, payload):
        sent.append(payload)
        return {"stdout": [], "stderr": "", "output": {"path": f"art-{len(sent)}", "dataType": "str"}}

    runner.run_through_node(flow.key, flow.pid, spec, "lines", exec_fn=_exec,
                            templates=packages_services.roster_templates(flow.key, flow.pid),
                            exec_user_key=flow.key, acting_user=flow.people.bob)
    assert [(payload.get("user_key"), payload.get("library_keys")) for payload in sent] == [
        (_key(flow.people.bob), [flow.key]),
    ]


def test_an_editors_agent_runs_name_his_node_libraries_then_hers(client, flow, monkeypatch):
    """A Solve's or a validation's run for bob of the node of alice's
    package, whose runner is handed her key as the dataflow's, names his
    storage key to the sandbox, then hers (``library_keys``), as his play
    does: under fork isolation it reads his node libraries, then hers. So
    does his agent's Run node, which runs the node of her package as code, as
    Solve's runs do. alice's agent's runs name her key alone, and erin, whom
    she took off her editors, and carol, never invited, run no agent of hers."""
    from utk_curio.backend.app.execution import runner
    from utk_curio.backend.app.packages import service as packages_services
    from utk_curio.backend.app.projects import storage as projects_storage

    sent: list = []

    def _exec(_endpoint, payload):
        sent.append(payload)
        return {"stdout": [], "stderr": "", "output": {"path": f"art-{len(sent)}", "dataType": "str"}}

    spec = projects_storage.read_spec(flow.key, flow.pid)
    templates = packages_services.roster_templates(flow.key, flow.pid)
    for who in ("alice", "bob"):
        runner.run_through_node(flow.key, flow.pid, spec, "helpers", exec_fn=_exec, templates=templates,
                                exec_user_key=flow.key, acting_user=getattr(flow.people, who))
    assert [(payload.get("user_key"), payload.get("library_keys")) for payload in sent] == [
        (flow.key, None), (_key(flow.people.bob), [flow.key]),
    ]

    named = {who: _agent_run(client, flow, monkeypatch, who, "helpers") for who in ("alice", "bob")}
    assert {who: (payload.get("user_key"), payload.get("library_keys")) for who, payload in named.items()} == {
        "alice": (flow.key, None), "bob": (_key(flow.people.bob), [flow.key]),
    }
    for who in ("erin", "carol"):
        resp = client.post(f"/api/agents/projects/{flow.pid}/attachments/{ATTACHMENT}/run-node",
                           json={"nodeId": "helpers"}, headers=_auth(flow.tokens[who]))
        assert resp.status_code == 403, f"{who}: {resp.status_code} {resp.get_data(as_text=True)[:200]}"


# ---------------------------------------------------------------------------
# What the editor's agents list, check and read: what his runs can use
# ---------------------------------------------------------------------------

#: alice's package that her dataflow does not use, which the shared catalog does not hold.
NOTES = "ai.test.flood-notes"
NOTES_DIR = f"{NOTES}@1"
#: bob's own model.
TIDE_MODEL = "ai.test.tide-model"
#: alice's model that her dataflow's lockfile names.
DEPTH_MODEL = "ai.test.depth-model"
#: The models of these tests, whoever holds them.
MODELS = {FLOOD_MODEL, PRIVATE_MODEL, TIDE_MODEL, DEPTH_MODEL}


def _notes_package(key: str, description: str) -> None:
    """A copy of the package NOTES in the store *key*, described as
    *description*: one Python node and the module beside it."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    _write(user_packages_dir(key) / NOTES_DIR, {
        "manifest.json": json.dumps({
            "id": NOTES, "version": "1.0.0", "name": "Flood notes", "description": description,
            "publisher": "Test", "license": "MIT", "compatibility": {"major": 1},
            "dependencies": {"packages": {}, "python": {}, "js": {}},
            "templates": [{
                "id": "note", "label": "Note", "category": "computation", "engine": "python", "editor": "code",
                "behavior": "code", "hasCode": True, "inputPorts": [],
                "outputPorts": [{"types": ["JSON"], "cardinality": "1"}], "source": "sources/note.py",
            }],
        }),
        "sources/note.py": "return 1\n",
        "sources/notes_helpers.py": "def note(text):\n    return text\n",
    })


@pytest.fixture()
def reach(flow):
    """What the agents of alice's dataflow could name beyond what its runs
    use: bob's own package and model, and her package the dataflow does not
    use; and her model that its lockfile names, which it uses. bob's storage
    key."""
    from utk_curio.backend.app.projects import storage as projects_storage

    bob_key = _key(flow.people.bob)
    _tide_package(bob_key)
    _model_package(bob_key, TIDE_MODEL)
    _model_package(flow.key, DEPTH_MODEL)
    _notes_package(flow.key, "Her notes on the flood.")
    spec = projects_storage.read_spec(flow.key, flow.pid)
    spec["dataflow"]["packages"].append(f"{DEPTH_MODEL}@1")
    projects_storage.write_spec(flow.key, flow.pid, spec)
    return bob_key


def _read(client, flow, who: str, tool: str, params: dict) -> tuple[str, str]:
    """The read *tool* of *who*'s agent on alice's dataflow, with *params*, in
    a request of theirs, as a chat turn makes it: its status and text."""
    from flask import g

    from utk_curio.backend.app.agents.application import tools

    with client.application.test_request_context():
        g.user = getattr(flow.people, who)
        return tools.execute_read_tool(tool, user_key=flow.key, project_id=flow.pid, target=None, params=params)


def _listed(client, flow, who: str, tool: str, query: str) -> set:
    """What *who*'s agent's models.search or packages.catalog lists for
    *query*: model ids, or package dirNames."""
    status, text = _read(client, flow, who, tool, {"q": query})
    assert status == "ok", text
    rows, key = ("models", "id") if tool == "models.search" else ("packages", "dirName")
    return {row[key] for row in json.loads(text)[rows]}


def _block(client, flow, who: str) -> str:
    """The block of *who*'s agent's run that writes code on alice's dataflow."""
    from flask import g

    from utk_curio.backend.app.agents.application import dataflow_block

    with client.application.test_request_context():
        g.user = getattr(flow.people, who)
        return dataflow_block.compose(flow.key, flow.pid, datasets=()) or ""


def test_an_editors_agent_lists_his_own_and_what_her_dataflow_uses_and_nothing_else_of_hers(client, flow, reach):
    """bob's agent on alice's dataflow lists what his runs can use: in
    models.search his own model, her model the lockfile names and her model
    dropped onto a node, and in packages.catalog his own package and model and
    her package and models the dataflow uses. Her second model and her package
    the dataflow does not use are in neither. The block of his run that writes
    code lists her model the lockfile names, and not her second model. alice's
    agent lists her store, as before."""
    assert _listed(client, flow, "bob", "models.search", "ai.test.") == {TIDE_MODEL, DEPTH_MODEL, FLOOD_MODEL}
    assert _listed(client, flow, "bob", "packages.catalog", "ai.test.") == {
        TIDE_DIR, f"{TIDE_MODEL}@1", TOOLS_DIR, f"{DEPTH_MODEL}@1", f"{FLOOD_MODEL}@1",
    }
    bobs = _block(client, flow, "bob")
    assert DEPTH_MODEL in bobs and PRIVATE_MODEL not in bobs, bobs

    assert _listed(client, flow, "alice", "models.search", "ai.test.") == {DEPTH_MODEL, FLOOD_MODEL, PRIVATE_MODEL}
    assert _listed(client, flow, "alice", "packages.catalog", "ai.test.") == {
        TOOLS_DIR, NOTES_DIR, f"{DEPTH_MODEL}@1", f"{FLOOD_MODEL}@1", f"{PRIVATE_MODEL}@1",
    }
    assert DEPTH_MODEL in _block(client, flow, "alice")


def test_an_editors_roster_and_reuse_evidence_offer_his_packages_and_none_of_hers_the_dataflow_does_not_use(
    client, flow, reach,
):
    """bob's chat that can enlist a package offers, among the packages not in
    alice's dataflow, his own, and neither her package the dataflow does not
    use nor her Rasterization. The reuse evidence a delegated package author
    is handed for him lists his package and hers the dataflow uses, and none of
    hers it does not use. alice's are her store's, as before."""
    from flask import g

    from utk_curio.backend.app.agents.application.turns import delegates, prepare

    seen = {}
    for who in ("alice", "bob"):
        with client.application.test_request_context():
            g.user = getattr(flow.people, who)
            blocks = prepare._roster_blocks(flow.key, flow.pid, None, ["node.create", "package.install"])
            evidence = delegates._authoring_reuse_evidence(flow.key, flow.pid)
        seen[who] = "\n".join(block for block in blocks if block), {row["dirName"] for row in evidence["packages"]}

    roster, evidence = seen["bob"]
    assert f"(package {TIDE_DIR})" in roster, roster
    assert f"(package {NOTES_DIR})" not in roster and f"(package {RASTERIZATION_DIR})" not in roster, roster
    assert {TIDE_DIR, TOOLS_DIR} <= evidence and not {NOTES_DIR, f"{PRIVATE_MODEL}@1"} & evidence, evidence
    roster, evidence = seen["alice"]
    assert f"(package {NOTES_DIR})" in roster and f"(package {RASTERIZATION_DIR})" in roster, roster
    assert f"(package {TIDE_DIR})" not in roster, roster
    assert {NOTES_DIR, f"{PRIVATE_MODEL}@1", TOOLS_DIR} <= evidence and TIDE_DIR not in evidence, evidence


def test_an_editors_code_check_takes_the_models_his_runs_load_and_no_other_of_hers(client, flow, reach):
    """The check of code an agent writes for alice's dataflow takes a loader
    of a model the run loads. For bob's agent those are his own model, her
    model the lockfile names and her model dropped onto a node: a loader of
    her second model is refused, and a refusal names his model and not hers.
    A Solve bob starts checks against the same models. alice's agent's check
    takes her store's models, as before."""
    from flask import g

    from utk_curio.backend.app.agents.application.turns import grounding
    from utk_curio.backend.app.projects import storage as projects_storage

    spec = projects_storage.read_spec(flow.key, flow.pid)
    nodes = {node["id"]: node for node in spec["dataflow"]["nodes"]}

    def refusal(model_id: str) -> str | None:
        base = {"catalog_paths": {}, "catalog_ids": {}, "texts": [], "verified": {}, "secrets": {}}
        _verdict, refused = grounding._gate_generated_content(
            flow.key, flow.pid, {}, code=f'model = curio_load_model("{model_id}")\nreturn model.path',
            engine="python", node_type=NODES["flood"][0], base=base, is_data_loading=False,
        )
        return refused

    seen = {}
    for who in ("alice", "bob"):
        with client.application.test_request_context():
            g.user = getattr(flow.people, who)
            taken = {model_id for model_id in MODELS if refusal(model_id) is None}
            made_up = refusal("ai.test.no-such-model") or ""
            solve = set(grounding._solve_grounding_base(flow.key, flow.pid, spec, nodes, ["flood"])["models"])
        seen[who] = taken, made_up, solve & MODELS

    taken, made_up, solve = seen["bob"]
    assert taken == solve == {TIDE_MODEL, DEPTH_MODEL, FLOOD_MODEL}, seen["bob"]
    assert TIDE_MODEL in made_up and PRIVATE_MODEL not in made_up, made_up
    taken, made_up, solve = seen["alice"]
    assert taken == solve == {DEPTH_MODEL, FLOOD_MODEL, PRIVATE_MODEL}, seen["alice"]
    assert PRIVATE_MODEL in made_up and TIDE_MODEL not in made_up, made_up


def test_an_editors_resolve_and_install_reach_his_packages_and_none_of_hers_the_dataflow_does_not_use(
    client, flow, reach,
):
    """bob's agent's packages.resolve reads the functions of his own package
    from his store and of her package the dataflow uses from hers, and knows
    no package of hers the dataflow does not use, which his package.install
    refuses as not in the Nodes Catalog; her package the dataflow uses is
    already installed. alice's agent resolves and proposes her own package,
    and knows none of bob's, as before."""
    from flask import g

    from utk_curio.backend.app.agents.application.proposals import mint

    def resolved(who: str, dir_name: str):
        status, text = _read(client, flow, who, "packages.resolve", {"dirNames": [dir_name]})
        if status != "ok":
            return text
        (package,) = json.loads(text)["packages"]
        return [(row["module"], [function["name"] for function in row["functions"]]) for row in package["functions"]]

    def install(who: str, dir_name: str) -> tuple[str, str]:
        with client.application.test_request_context():
            g.user = getattr(flow.people, who)
            status, text, _part = mint._mint_package_install(
                flow.key, flow.pid, {"attachment_id": ATTACHMENT, "session_id": "install-check", "granted": []},
                {"params": {"dirName": dir_name}},
            )
        return status, str(text)

    assert resolved("bob", TIDE_DIR) == [("tide_helpers", ["level"])]
    assert resolved("bob", TOOLS_DIR) == [("flood_helpers", ["depth"])]
    assert resolved("bob", NOTES_DIR) == f"unknown package(s): {NOTES_DIR}"
    assert resolved("alice", NOTES_DIR) == [("notes_helpers", ["note"])]
    assert resolved("alice", TIDE_DIR) == f"unknown package(s): {TIDE_DIR}"

    status, text = install("bob", NOTES_DIR)
    assert status == "refused" and "is not in the Nodes Catalog" in text, text
    status, text = install("bob", TOOLS_DIR)
    assert status == "refused" and "is already installed" in text, text
    status, text = install("alice", NOTES_DIR)
    assert status == "proposed", text


def test_a_package_and_a_model_his_change_names_in_her_lockfile_are_listed_as_his_runs_get_them(
    client, flow, reach, sandbox,
):
    """bob's change names in alice's lockfile her package the dataflow did not
    use, of which he holds a copy of his own, and her second model. No change
    of hers names either, so neither goes on her record of what the dataflow
    uses, and his runs read neither from her store. His agent lists the
    package as his copy describes it, and neither models.search nor the block
    of his run that writes code lists her model, which his play does not load.
    alice's agent lists her copies, as before."""
    from utk_curio.backend.app.collaboration import dataflow_docs, owner_uses

    _notes_package(reach, "His notes on the tide.")
    owner_uses.recorded(flow.key, flow.pid)  # her record, kept before his change
    spec = dataflow_docs.live(flow.key, flow.pid)
    spec["dataflow"]["packages"] = [*spec["dataflow"]["packages"], NOTES_DIR, f"{PRIVATE_MODEL}@1"]
    written = dataflow_docs.write(flow.key, flow.pid, spec, dataflow_docs.person(flow.people.bob.id, "save"))
    assert written.wrote
    record = owner_uses.recorded(flow.key, flow.pid)
    assert record.package(TOOLS_DIR) and not record.package(NOTES_DIR) and not record.package(f"{PRIVATE_MODEL}@1")

    def notes(who: str) -> list:
        status, text = _read(client, flow, who, "packages.catalog", {"q": NOTES})
        assert status == "ok", text
        return [(row["dirName"], row["description"], row["installed"]) for row in json.loads(text)["packages"]]

    assert notes("bob") == [(NOTES_DIR, "His notes on the tide.", True)]
    assert PRIVATE_MODEL not in _listed(client, flow, "bob", "models.search", "ai.test.")
    assert PRIVATE_MODEL not in _block(client, flow, "bob")
    assert _play(client, flow, sandbox, "bob", "private").get("models") is None
    assert notes("alice") == [(NOTES_DIR, "Her notes on the flood.", True)]
    assert PRIVATE_MODEL in _listed(client, flow, "alice", "models.search", "ai.test.")
    assert PRIVATE_MODEL in _block(client, flow, "alice")


def test_an_editors_agent_lists_the_model_she_dropped_onto_a_node_and_his_run_loads_it(client, flow, sandbox):
    """alice dropped her model onto a node of her dataflow, and its lockfile
    does not name it. bob's agent's models.search lists it, with the line that
    loads it, and his play of that node loads it from her store."""
    from utk_curio.backend.app.packages import service as packages_services

    status, text = _read(client, flow, "bob", "models.search", {"q": FLOOD_MODEL})
    assert status == "ok", text
    assert [(row["id"], row["loader"]) for row in json.loads(text)["models"]] == [
        (FLOOD_MODEL, packages_services.model_loader_line(FLOOD_MODEL)),
    ]
    assert _play(client, flow, sandbox, "bob", "flood").get("models") == {
        FLOOD_MODEL: _folder(flow.key, f"{FLOOD_MODEL}@1"),
    }


# ---------------------------------------------------------------------------
# What a new node of her package starts with on the editor's canvas
# ---------------------------------------------------------------------------

def _starters(client, flow, who: str, dataflow_id: str | None = None) -> dict:
    """What a new node of each template starts with on *who*'s canvas of the
    dataflow *dataflow_id*, or of none: its starter's name and code, by the
    template's id."""
    resp = client.get("/starters", query_string={"dataflowId": dataflow_id} if dataflow_id else None,
                      headers=_auth(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {starter["type"]: (starter["name"], starter["code"]) for starter in resp.get_json()}


def test_a_new_node_of_her_package_starts_with_its_code_for_the_editor_she_invited_only(client, flow):
    """A new node of alice's package and one of her model start on bob's
    canvas of her dataflow with the code they start with on hers: the file her
    package ships, and the cell Curio writes for her model. bob gets nothing
    of Rasterization and her second model, which the dataflow does not use,
    and nothing of hers when he names no dataflow. erin, whom she took off her
    editors, and carol, never invited, get nothing either. Nothing is added to
    bob's store."""
    from utk_curio.backend.app.packages.repositories.store import list_user_packages

    hers = _starters(client, flow, "alice")
    assert hers[f"{TOOLS}/depth@1"] == ("depth", "return 1\n")
    used = (f"{TOOLS}/depth@1", f"{FLOOD_MODEL}/run@1")
    assert _starters(client, flow, "bob", flow.pid) == {node_type: hers[node_type] for node_type in used}

    assert _starters(client, flow, "bob") == {}
    assert _starters(client, flow, "erin", flow.pid) == {}
    assert _starters(client, flow, "carol", flow.pid) == {}
    assert list_user_packages(_key(flow.people.bob)) == []


def test_a_new_node_of_hers_with_a_widget_starts_with_it_and_the_code_that_reads_it_for_her_editor(client, flow):
    """The template of alice's package declares a widget, and its code reads
    it: bob's canvas of her dataflow gets the code, and is listed the widget."""
    folder = Path(_folder(flow.key, TOOLS_DIR))
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    manifest["templates"][0]["widgets"] = [{"name": "limit", "type": "number", "label": "Limit", "default": 2}]
    _write(folder, {"manifest.json": json.dumps(manifest), "sources/depth.py": "return [!! limit !!]\n"})

    assert _starters(client, flow, "bob", flow.pid).get(f"{TOOLS}/depth@1") == ("depth", "return [!! limit !!]\n")
    resp = client.get(f"/api/packages/dataflows/{flow.pid}", headers=_auth(flow.tokens["bob"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    (template,) = next(row for row in resp.get_json()["packages"] if row["dirName"] == TOOLS_DIR)["templates"]
    assert [(widget["name"], widget["default"]) for widget in template["widgets"]] == [("limit", 2)]


def test_a_new_node_starts_with_the_code_of_the_copy_the_editors_own_account_holds(client, flow):
    """bob's account has a copy of alice's package, whose node starts with
    other code: on his canvas of her dataflow too, a new node starts with that
    copy's, which is the only one he is given."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    his = user_packages_dir(_key(flow.people.bob)) / TOOLS_DIR
    shutil.copytree(_folder(flow.key, TOOLS_DIR), his)
    _write(his, {"sources/depth.py": "return 2\n"})

    resp = client.get("/starters", query_string={"dataflowId": flow.pid}, headers=_auth(flow.tokens["bob"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    codes = [starter["code"] for starter in resp.get_json() if starter["type"] == f"{TOOLS}/depth@1"]
    assert codes == ["return 2\n"]


# ---------------------------------------------------------------------------
# A node of hers saved into a package of someone else's own
# ---------------------------------------------------------------------------

#: The package a node of alice's is saved into, in the account of whoever saves it.
COPIES = "ai.test.copies"
COPIES_DIR = f"{COPIES}@1"


@pytest.fixture()
def catalog(tmp_curio, monkeypatch) -> Path:
    """The shared catalog, which holds nothing yet."""
    folder = tmp_curio / "catalog"
    folder.mkdir()
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(folder))
    return folder


def _published(flow, catalog: Path, dir_name: str, *, major: int = 1) -> Path:
    """Put alice's package *dir_name* in the shared catalog, as its version
    *major*, and return its folder there."""
    folder = catalog / f"{dir_name.rsplit('@', 1)[0]}@{major}"
    shutil.copytree(_folder(flow.key, dir_name), folder)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    manifest.update(version=f"{major}.0.0", compatibility={"major": major})
    _write(folder, {"manifest.json": json.dumps(manifest)})
    return folder


def _draft(client, flow, who: str, node_id: str) -> dict:
    """What Save as package node sends when *who* saves the node *node_id* of
    alice's dataflow into the new package COPIES: a template, the node's code
    and the package it is of. A canvas that is not alice's sends too what it
    was listed of her packages: the modules a node of that one can import, and
    her models, with whose weights they are for one that Curio downloads."""
    node_type, code = NODES[node_id]
    package_id, template_id = node_type.split("/")
    draft = {
        "manifest": {
            "id": COPIES, "version": "1.0.0", "name": "Copies", "publisher": "Test", "license": "MIT",
            "compatibility": {"major": 1}, "dependencies": {"packages": {}, "python": {}, "js": {}},
            "templates": [{
                "id": template_id, "label": "Copy", "category": "computation", "engine": "python", "editor": "code",
                "behavior": "code", "hasCode": True, "inputPorts": [],
                "outputPorts": [{"types": ["JSON"], "cardinality": "1"}], "source": f"sources/{template_id}.py",
            }],
        },
        "sources": {template_id: {"filename": f"{template_id}.py", "code": code}},
        "savedFrom": f"{package_id}@1",
    }
    if who == "alice":
        return draft
    resp = client.get(f"/api/packages/dataflows/{flow.pid}", headers=_auth(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    listed = {row["dirName"]: row for row in resp.get_json()["packages"]}
    return {
        **draft,
        "ownersModules": listed.get(draft["savedFrom"], {}).get("importableModules") or {},
        "ownersModels": {
            row["packageId"]: {
                "package": dir_name, "name": row["name"],
                **({"weightsFrom": row["weightsFrom"]} if "weightsFrom" in row else {}),
            }
            for dir_name, row in listed.items() if row["kind"] == "model"
        },
    }


def _dependencies(built) -> dict:
    """What the package *built* from a draft declares it needs."""
    manifest = built.manifest
    return {"packages": manifest.package_deps, "python": manifest.python_deps, "js": manifest.js_deps}


@pytest.mark.parametrize("who", ["bob", "carol"])
def test_a_copy_of_her_node_needs_her_package_as_her_own_copy_does_and_the_catalog_brings_it(
    client, flow, catalog, who,
):
    """bob, whom alice invited, and carol, who has the link alone, each save
    her node into a package of their own. The copy names alice's package,
    whose function its code calls, and needs what her own copy of the node
    needs. The shared catalog has the package, which comes into their account
    with the save, and the copy's node imports the function from there."""
    from utk_curio.backend.app.packages.application.factory_install import install_draft
    from utk_curio.backend.app.packages.application.store_install import install_what_it_needs
    from utk_curio.backend.app.packages.service import modules_for_node

    _published(flow, catalog, TOOLS_DIR)
    key = _key(getattr(flow.people, who))
    built, _ = install_draft(key, _draft(client, flow, who, "helpers"), replace=False)
    named = dict(built.manifest.package_deps)
    assert named == {TOOLS_DIR: "*"}
    hers, _ = install_draft(flow.key, _draft(client, flow, "alice", "helpers"), replace=False)
    assert _dependencies(built) == _dependencies(hers)

    install_what_it_needs(key, built.manifest)
    assert modules_for_node(key, f"{COPIES}/depth") == {"root": _sources(key, TOOLS_DIR), "names": ["flood_helpers"]}


@pytest.mark.parametrize("who, catalog_has", [
    ("bob", "no-copy"),
    ("bob", "a-copy-without-the-function"),
    ("bob", "another-major"),
    ("carol", "no-copy"),
])
def test_a_copy_of_her_node_is_refused_when_only_she_has_the_function_it_calls(
    client, flow, catalog, who, catalog_has,
):
    """The shared catalog has no copy of alice's package, one that ships
    without the function's module, or another major of it: the save is
    refused, and nothing lands in the account of whoever made it."""
    from utk_curio.backend.app.packages.application.factory_install import install_draft
    from utk_curio.backend.app.packages.domain.errors import PackageServiceError
    from utk_curio.backend.app.packages.repositories.store import list_user_packages

    if catalog_has == "a-copy-without-the-function":
        (_published(flow, catalog, TOOLS_DIR) / "sources" / "flood_helpers.py").unlink()
    elif catalog_has == "another-major":
        _published(flow, catalog, TOOLS_DIR, major=2)
    key = _key(getattr(flow.people, who))
    draft = _draft(client, flow, who, "helpers")
    with pytest.raises(PackageServiceError) as refused:
        install_draft(key, draft, replace=False)
    assert refused.value.status == 409
    assert list_user_packages(key) == []


@pytest.mark.parametrize("who", ["bob", "carol"])
def test_an_exported_copy_of_her_node_names_her_package_as_her_own_export_does(client, flow, catalog, who):
    """Export of that copy names alice's package too, and is not refused,
    though the shared catalog has no copy of it."""
    from utk_curio.backend.app.packages.application.factory_install import build_draft_for_download

    built, cleanup = build_draft_for_download(
        _key(getattr(flow.people, who)), _draft(client, flow, who, "helpers"),
    )
    cleanup()
    named = dict(built.manifest.package_deps)
    assert named == {TOOLS_DIR: "*"}
    hers, cleanup = build_draft_for_download(flow.key, _draft(client, flow, "alice", "helpers"))
    cleanup()
    assert _dependencies(built) == _dependencies(hers)


@pytest.mark.parametrize("who", ["bob", "carol"])
def test_a_copy_of_the_node_that_loads_her_model_needs_the_model_and_the_catalog_brings_it(
    client, flow, catalog, who,
):
    """The copy of the node alice dropped her model onto names the model's
    package among its needs and holds none of its weights. The shared catalog
    has the model, which comes into the account with the save."""
    from utk_curio.backend.app.packages.repositories.store import list_user_packages, package_dir

    _published(flow, catalog, f"{FLOOD_MODEL}@1")
    resp = client.post("/api/packages/factory/install", json=_draft(client, flow, who, "flood"),
                       headers=_auth(flow.tokens[who]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    saved = resp.get_json()["package"]
    assert saved["dependencies"]["packages"] == {f"{FLOOD_MODEL}@1": "*"}
    assert saved["kind"] == "node"
    key = _key(getattr(flow.people, who))
    assert not (package_dir(key, COPIES_DIR) / "models").exists()
    assert {folder.name for folder in list_user_packages(key)} == {COPIES_DIR, f"{FLOOD_MODEL}@1"}


@pytest.mark.parametrize("who", ["bob", "carol"])
def test_a_copy_of_the_node_that_loads_her_model_is_refused_when_only_she_has_the_model(client, flow, catalog, who):
    """The shared catalog has no copy of alice's model: the save is refused,
    and nothing lands in the account of whoever made it."""
    from utk_curio.backend.app.packages.repositories.store import list_user_packages

    resp = client.post("/api/packages/factory/install", json=_draft(client, flow, who, "flood"),
                       headers=_auth(flow.tokens[who]))
    assert resp.status_code == 409, resp.get_data(as_text=True)
    assert list_user_packages(_key(getattr(flow.people, who))) == []


def test_a_copy_names_the_package_that_ships_the_function_her_package_has_from_another(client, flow, catalog):
    """alice's package depends on Rasterization, whose functions its nodes can
    call too. bob's canvas is listed each module with the package that ships
    it, and his copy of a node that calls one of Rasterization's names
    Rasterization, not alice's package."""
    from utk_curio.backend.app.packages.application.factory_install import install_draft

    folder = Path(_folder(flow.key, TOOLS_DIR))
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    manifest["dependencies"]["packages"] = {RASTERIZATION_DIR: "*"}
    _write(folder, {"manifest.json": json.dumps(manifest)})
    _published(flow, catalog, RASTERIZATION_DIR)

    draft = _draft(client, flow, "bob", "helpers")
    draft["sources"]["depth"]["code"] = "from scout_rasters import raster_algebra\nreturn 1\n"
    built, _ = install_draft(_key(flow.people.bob), draft, replace=False)
    named = dict(built.manifest.package_deps)
    assert named == {RASTERIZATION_DIR: "*"}
    assert draft["ownersModules"] == {
        "flood_helpers": {"package": TOOLS_DIR, "name": "Flood tools"},
        "scout_rasters": {"package": RASTERIZATION_DIR, "name": "Rasterization"},
    }


def _save(client, flow, who: str, draft: dict):
    """The answer to *who*'s Save as package node of *draft*."""
    return client.post("/api/packages/factory/install", json=draft, headers=_auth(flow.tokens[who]))


def test_a_save_says_which_package_of_hers_the_catalog_added_with_it(client, flow, catalog):
    """bob's save of the node that loads alice's model names the model that
    the shared catalog added to his account."""
    _published(flow, catalog, f"{FLOOD_MODEL}@1")
    resp = _save(client, flow, "bob", _draft(client, flow, "bob", "flood"))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert resp.get_json().get("broughtPackages") == [{"dirName": f"{FLOOD_MODEL}@1", "name": FLOOD_MODEL}]


def test_a_save_refused_for_what_only_she_has_cuts_its_text_at_each_name(client, flow, catalog):
    """The refusal of that save comes whole, and cut at the names it holds,
    which the dialog sets in bold: every second part is one."""
    resp = _save(client, flow, "bob", _draft(client, flow, "bob", "flood"))
    assert resp.status_code == 409, resp.get_data(as_text=True)
    body = resp.get_json()
    assert "".join(body["errorParts"]) == body["error"]
    assert body["errorParts"][1::2] == [FLOOD_MODEL]


#: What the refusal of a save says, by what only alice has of what the node needs.
REFUSALS = {
    "package": (
        "This node calls functions of Flood tools, which only this dataflow's owner has, so a copy would not run. "
        "Ask them to export the package for you, import it on the Node Catalog page, then save again."
    ),
    "model": (
        "This node loads Street trees, which only this dataflow's owner has, so a copy would not run. "
        "Ask them to export the model for you, import it on the Model Catalog page, then save again."
    ),
    "both": (
        "This node needs Flood tools and Street trees, which only this dataflow's owner has, so a copy would not run. "
        "Ask them to export the package and the model for you, import both, then save again."
    ),
}


@pytest.mark.parametrize("only_she_has", list(REFUSALS))
def test_a_save_refused_for_what_only_she_has_says_what_to_ask_her_for(client, flow, catalog, only_she_has):
    """bob's copy of a node that calls alice's package, loads her model, or
    does both, is refused with what the node needs and how to get it."""
    from utk_curio.backend.app.packages.application.factory_install import install_draft
    from utk_curio.backend.app.packages.domain.errors import PackageServiceError

    model = Path(_folder(flow.key, f"{FLOOD_MODEL}@1"))
    manifest = json.loads((model / "manifest.json").read_text(encoding="utf-8"))
    _write(model, {"manifest.json": json.dumps({**manifest, "name": "Street trees"})})
    draft = _draft(client, flow, "bob", "flood" if only_she_has == "model" else "helpers")
    if only_she_has == "both":
        source = draft["sources"]["depth"]
        source["code"] = f'model = curio_load_model("{FLOOD_MODEL}")\n{source["code"]}'
    with pytest.raises(PackageServiceError) as refused:
        install_draft(_key(flow.people.bob), draft, replace=False)
    assert (refused.value.status, str(refused.value)) == (409, REFUSALS[only_she_has])


def test_the_refusal_of_a_save_that_needs_several_of_hers_names_them_all():
    """Several packages, several models, and more than two of both kinds."""
    from utk_curio.backend.app.packages.application.factory_install import OwnersPackage, _only_the_owner_has

    def says(packages: str, models: str) -> str:
        return str(_only_the_owner_has([
            *(OwnersPackage(f"ai.test.{name.lower()}@1", name, modules=frozenset({"m"})) for name in packages),
            *(OwnersPackage(f"ai.test.{name.lower()}@1", name, is_model=True) for name in models),
        ]))

    hers = "which only this dataflow's owner has, so a copy would not run."
    assert says("AB", "") == (
        f"This node calls functions of A and B, {hers} "
        "Ask them to export the packages for you, import them on the Node Catalog page, then save again."
    )
    assert says("", "AB") == (
        f"This node loads A and B, {hers} "
        "Ask them to export the models for you, import them on the Model Catalog page, then save again."
    )
    assert says("AB", "C") == (
        f"This node needs A, B and C, {hers} "
        "Ask them to export the packages and the model for you, import them all, then save again."
    )


@pytest.mark.parametrize("node_id, needed", [
    pytest.param("helpers", TOOLS_DIR, id="package"),
    pytest.param("flood", f"{FLOOD_MODEL}@1", id="model"),
])
def test_a_refused_save_lands_once_he_imported_what_she_exported_for_him(client, flow, catalog, node_id, needed):
    """bob does what the refusal says: alice exports what only she has, he
    imports it into his account, and the same save lands. His copy is what
    her own save of that node makes."""
    from utk_curio.backend.app.packages.application.factory_install import install_draft
    from utk_curio.backend.app.packages.domain.errors import PackageServiceError

    key = _key(flow.people.bob)
    draft = _draft(client, flow, "bob", node_id)
    with pytest.raises(PackageServiceError) as refused:
        install_draft(key, draft, replace=False)
    assert refused.value.status == 409

    exported = client.get(f"/api/packages/{needed}/archive", headers=_auth(flow.tokens["alice"]))
    assert exported.status_code == 200, exported.get_data(as_text=True)
    imported = client.post(
        "/api/packages/upload", data={"file": (io.BytesIO(exported.data), f"{needed}.curio.zip")},
        headers=_auth(flow.tokens["bob"]), content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_data(as_text=True)

    his, _ = install_draft(key, draft, replace=False)
    hers, _ = install_draft(flow.key, _draft(client, flow, "alice", node_id), replace=False)
    assert (his.manifest.kind, _dependencies(his)) == (hers.manifest.kind, _dependencies(hers))


def test_a_save_into_a_package_that_needs_her_model_already_lands_and_says_what_is_missing(client, flow, catalog):
    """bob's package names alice's model among its needs already, and neither
    his account nor the shared catalog has it. His save of the node into that
    package names nothing new: it lands, and says what the package lacks."""
    from utk_curio.backend.app.packages.repositories.store import list_user_packages, user_packages_dir

    key = _key(flow.people.bob)
    draft = _draft(client, flow, "bob", "flood")
    draft["manifest"]["dependencies"]["packages"] = {f"{FLOOD_MODEL}@1": "*"}
    _write(user_packages_dir(key) / COPIES_DIR, {
        "manifest.json": json.dumps(draft["manifest"]),
        "sources/python-computation.py": "return 2\n",
    })

    resp = _save(client, flow, "bob", {**draft, "replace": True})
    assert resp.status_code == 201, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["package"]["dependencies"]["packages"] == {f"{FLOOD_MODEL}@1": "*"}
    assert f"{FLOOD_MODEL}@1" in body["dependencyError"]
    assert "broughtPackages" not in body
    assert {folder.name for folder in list_user_packages(key)} == {COPIES_DIR}


def test_a_save_into_a_package_that_ships_the_module_the_node_imports_needs_no_package_of_hers(client, flow, catalog):
    """bob's package ships a module of its own by the name of the one alice's
    node imports, and neither his account nor the shared catalog has her
    package. His save of the node into that package lands and names no
    package: the copy is handed the module of his package."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir
    from utk_curio.backend.app.packages.service import modules_for_node

    key = _key(flow.people.bob)
    draft = _draft(client, flow, "bob", "helpers")
    _write(user_packages_dir(key) / COPIES_DIR, {
        "manifest.json": json.dumps(draft["manifest"]),
        "sources/depth.py": "return 2\n",
        "sources/flood_helpers.py": "def depth(value):\n    return value * 3\n",
    })

    resp = _save(client, flow, "bob", {**draft, "replace": True})
    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert resp.get_json()["package"]["dependencies"]["packages"] == {}
    assert modules_for_node(key, f"{COPIES}/depth") == {"root": _sources(key, COPIES_DIR), "names": ["flood_helpers"]}


def test_a_copy_of_a_node_that_names_a_model_her_dataflow_does_not_use_needs_no_package(client, flow, catalog):
    """A node's code names alice's second model, which her dataflow does not
    use: bob's canvas is told nothing of that model, and his copy is saved as
    the node is written."""
    draft = _draft(client, flow, "bob", "private")
    assert set(draft["ownersModels"]) == {FLOOD_MODEL}
    resp = _save(client, flow, "bob", draft)
    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert resp.get_json()["package"]["dependencies"]["packages"] == {}


def _downloaded_weights(flow, publisher: str) -> None:
    """alice's model, as one of *publisher*'s, or of nobody it names, whose
    weights Curio downloads: her package holds none."""
    folder = Path(_folder(flow.key, f"{FLOOD_MODEL}@1"))
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    manifest["templates"][0]["source"] = "sources/run.py"
    manifest["model"] = {
        "type": "concept-segmentation", "runtime": "transformers", "entry": "models/checkpoint",
        "labels": ["water"], "license": "Acme's terms", "publisher": publisher, "sizeBytes": 16,
        "fetch": {
            "huggingface": "acme/flood", "revision": "0" * 40,
            "files": [{"path": "model.safetensors", "sha256": "0" * 64}],
        },
    }
    shutil.rmtree(folder / "models")
    _write(folder, {"manifest.json": json.dumps(manifest), "sources/run.py": "return 1\n"})


@pytest.mark.parametrize("asked", ["install", "build"])
@pytest.mark.parametrize("catalog_has, publisher", [
    pytest.param("no-copy", "Acme", id="no-copy"),
    pytest.param("no-copy", "", id="no-copy-no-publisher"),
    pytest.param("a-copy", "Acme", id="a-copy"),
])
def test_a_copy_of_the_node_that_loads_her_model_is_refused_as_her_own_is_when_curio_downloads_its_weights(
    client, flow, catalog, catalog_has, publisher, asked,
):
    """Curio downloads the weights of alice's model, so her own save and
    export of the node that loads it are refused, saying why and where the
    weights come from. bob's are refused in the same words, whether or not
    the shared catalog has the model, and nothing lands in his account."""
    from utk_curio.backend.app.packages.repositories.store import list_user_packages

    _downloaded_weights(flow, publisher)
    if catalog_has == "a-copy":
        _published(flow, catalog, f"{FLOOD_MODEL}@1")
    hers, his = (
        client.post(f"/api/packages/factory/{asked}", json=_draft(client, flow, who, "flood"),
                    headers=_auth(flow.tokens[who]))
        for who in ("alice", "bob")
    )
    assert hers.status_code == 409, hers.get_data(as_text=True)
    weights_from = publisher or "Hugging Face (acme/flood)"
    assert f"its weights come from {weights_from} under their terms" in hers.get_json()["error"]
    assert (his.status_code, his.get_json()) == (409, hers.get_json())
    assert list_user_packages(_key(flow.people.bob)) == []


def test_a_hosted_guests_save_of_her_node_is_refused_as_each_save_of_a_guest_is(
    client, db, flow, catalog, monkeypatch,
):
    """A guest of a Curio started with ``--deploy`` opens alice's dataflow and
    saves the node that loads her model, which only she has: it is told that
    guests install no packages, and not what to ask her for."""
    from utk_curio.backend import config
    from utk_curio.backend.app.packages.repositories.store import package_dir
    from utk_curio.backend.app.users.models import User, UserSession

    draft = _draft(client, flow, "carol", "flood")
    guest = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(guest)
    db.session.flush()
    db.session.add(UserSession(user_id=guest.id, token="guest-token-for-tests"))
    db.session.commit()
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)

    resp = client.post("/api/packages/factory/install", json=draft, headers=_auth("guest-token-for-tests"))
    assert resp.status_code == 403, resp.get_data(as_text=True)
    assert resp.get_json() == {"error": (
        "Installing packages is not available for guest users, because every guest shares one account. "
        "Sign in with an account to install one."
    )}
    assert not package_dir(_key(guest), COPIES_DIR).exists()
