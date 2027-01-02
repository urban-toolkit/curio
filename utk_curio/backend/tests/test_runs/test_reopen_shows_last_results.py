"""A dataflow reopens with the results it was left with (``runs/reopen.py``).

The owner's plays and runs on the server keep each step's output 7 days, and
each node's last one for as long as the dataflow has the node, with what made
it (``runs/kept.py``). A canvas opens the dataflow with
``GET /api/projects/<id>?results=last``: each node a run executes shows the
newest output kept of what makes it now, however often the nodes above it ran
since, and whatever Curio's version and its other packages are; else its saved
output; else its last result, marked out of date (``stale``). Without
``results=last`` a load shows the saved outputs only, as a dashboard opens
with.

An Autark step only a browser runs, on its GPU, shows the last result its
canvas stored of it (``node_exec.NodeRun.result_of``) in the same way, told by
its document and its input.

The sandbox is a fake: each run answers an artifact named after its node and
its turn, and a JavaScript node's, as one that saves its output does, its
table's too. A play is posted as the canvas posts it: its code indented as
``PythonInterpreter.ts`` indents it, its type with its version, its input as
``executionInputRef`` sends it, and its wired circles.
"""
from __future__ import annotations

import io
import json
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from utk_curio.backend.app.runs import kept
from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

CODE = "curio.builtin/python-computation"
GRAMMAR = "curio.builtin/autk-grammar"
#: A document only a browser runs, on its GPU.
PASSES = {"compute": [{"type": "gpgpu", "shader": "x"}], "map": {"zoom": 3}}


class _Reply:
    status_code = 200
    ok = True
    text = ""
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1):
        yield json.dumps(self._payload).encode("utf-8")

    def close(self):
        pass


@pytest.fixture()
def sandbox(monkeypatch):
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.runs import jobs

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    state = {"runs": [], "sent": [], "made": {}}
    lock = threading.Lock()

    def run(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        node = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        with lock:
            state["sent"].append(body)
            state["runs"].append(node)
            made = [f"art-{node}-{len(state['runs'])}"]
            output = {"path": made[0], "dataType": "dataframe"}
            if path == "/execJs":
                made.append(f"{made[0]}-table")
                output = {"path": made[0], "dataType": "list", "dataset": made[1]}
            state["made"][body.get("output_session") or body["session_id"]] = made
        return _Reply({"stdout": [], "stderr": "", "output": output})

    def sessions(method, path, **kwargs):
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            return _Reply({"sessions": {s: {"bytes": 10, "ids": state["made"].get(s, [])} for s in named}})
        return _Reply({"forgotten": len(named)})

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    return state


def _content(node: str) -> str:
    return f"# node {node}\nreturn input_0"


def _node(node: str, **fields) -> dict:
    return {"id": node, "type": CODE, "content": _content(node), **fields}


def _edge(source: str, target: str, handle: str = "in") -> dict:
    return {"id": f"{source}-{target}", "source": source, "target": target, "targetHandle": handle}


def _create(client, token, nodes, edges=(), **dataflow) -> str:
    resp = client.post("/api/projects", data=json.dumps({
        "name": "Reopen",
        "spec": {"dataflow": {"name": "Reopen", "nodes": list(nodes), "edges": list(edges), **dataflow}},
        "outputs": [],
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _resave(client, token, project_id, nodes, edges=()):
    resp = client.put(f"/api/projects/{project_id}", data=json.dumps({
        "name": "Reopen",
        "spec": {"dataflow": {"name": "Reopen", "nodes": list(nodes), "edges": list(edges)}},
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)


def _as_a_play_posts(code: str) -> str:
    """``playIndent`` in ``PythonInterpreter.ts``."""
    return "".join("    " + line + "\n" for line in code.split("\n"))


def _play(
    client, token, project_id, node, *, inputs=(), kind="dataframe", content=None, node_type=CODE, **more,
) -> str:
    """*kind* is the type the sandbox answered its input with."""
    if len(inputs) > 1:
        input_ref = {"dataType": "outputs", "data": [{"path": name, "dataType": kind} for name in inputs]}
    elif inputs:
        input_ref = {"path": inputs[0], "dataType": kind}
    else:
        input_ref = ""
    body = {
        "code": _as_a_play_posts(content or _content(node)), "nodeType": f"{node_type}@1",
        "nodeId": node, "dataflowId": project_id, "input": input_ref, "saveOutputDataset": False, **more,
    }
    if inputs:
        body["inputSlots"] = list(range(len(inputs)))
    resp = client.post("/processPythonCode", data=json.dumps(body), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["output"]["path"]


def _opened(client, token, project_id, *, last=True) -> list:
    resp = client.get(
        f"/api/projects/{project_id}", query_string={"results": "last"} if last else {},
        headers=auth_headers(token),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["outputs"]


def _open(client, token, project_id, *, last=True) -> dict:
    opened = _opened(client, token, project_id, last=last)
    return {o["node_id"]: (o["filename"], o.get("data_type")) for o in opened}


def _opens(client, token, project_id) -> tuple[dict, list]:
    """``({node: the output it opens with}, [the nodes whose output is marked
    out of date])``."""
    opened = _opened(client, token, project_id)
    return {o["node_id"]: o["filename"] for o in opened}, sorted(o["node_id"] for o in opened if o.get("stale"))


def _edited(node: str) -> dict:
    return {**_node(node), "content": _content(node) + " * 2"}


def _chain(client, token, *nodes: str) -> tuple[str, dict]:
    """A dataflow of *nodes*, each reading the one before it, every one
    played: its id and ``{node: its output}``."""
    project_id = _create(client, token, [_node(n) for n in nodes], [_edge(a, b) for a, b in zip(nodes, nodes[1:])])
    made: dict = {}
    for node in nodes:
        made[node] = _play(client, token, project_id, node, inputs=list(made.values())[-1:])
    return project_id, made


def _gpu(document=PASSES, **layout) -> dict:
    return {"id": "gpu", "type": GRAMMAR, "content": json.dumps(document, **layout)}


def _drew(client, token, project_id, reads, *, document=PASSES, rows="[1, 2]", own_input="", **step) -> str:
    """The canvas stores what the browser made of the node ``gpu``, *document*
    run on the output *reads* (``persistLayersToBackend``,
    ``autkLayerMaterialize.ts``): the name of the output that holds it. The
    first line is the fake's, which reads the node's name in it."""
    resp = client.post("/processJavaScriptCode", data=json.dumps({
        "code": f"// # node gpu\nconst __wrapper = {rows};\nreturn __wrapper;", "nodeType": "AUTK_GRAMMAR",
        "nodeId": "gpu", "dataflowId": project_id, "input": own_input, "inputTypes": [], "saveOutputDataset": False,
        "resultOf": {
            "nodeType": f"{GRAMMAR}@1", "code": json.dumps(document),
            "input": {"path": reads, "dataType": "dataframe"}, "inputSlots": [0], **step,
        },
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["output"]["path"]


#: ``gpu``, which only a browser runs, between two nodes the server runs.
AROUND = [_edge("a", "gpu"), _edge("gpu", "b")]


def _around_the_gpu(client, token) -> tuple[str, dict]:
    """A dataflow of ``a``, ``gpu`` and ``b``, each run once, the document of
    ``gpu`` laid out otherwise than it ran: its id and ``{node: its output}``."""
    project_id = _create(client, token, [_node("a"), _gpu(indent=2), _node("b")], AROUND)
    made = {"a": _play(client, token, project_id, "a")}
    made["gpu"] = _drew(client, token, project_id, made["a"])
    made["b"] = _play(client, token, project_id, "b", inputs=[made["gpu"]], kind="list")
    return project_id, made


def _given(user, project_id, nodes, edges) -> dict:
    """``{node: the output an agent reads}``, of those it is given."""
    from utk_curio.backend.app.projects.output_reads import node_output
    from utk_curio.backend.app.projects.services import _user_dir_key

    spec = {"dataflow": {"name": "Reopen", "nodes": list(nodes), "edges": list(edges)}}
    read = {n["id"]: node_output(user, _user_dir_key(user), project_id, spec, n["id"]).ref for n in nodes}
    return {node: ref["path"] for node, ref in read.items() if ref}


def _gone(project_id, node):
    """*node*'s results are gone, as after a sweep once an agent's run, which
    keeps none, saved its output."""
    from utk_curio.backend.extensions import db

    went = KeptStepOutput.query.filter_by(project_id=project_id, node_id=node).delete()
    assert went
    db.session.commit()


def _swept_later(monkeypatch, **later) -> int:
    """The sweep of a moment *later*, which it is from now on: how many
    results went."""
    now = naive_utc_now() + timedelta(**later)
    monkeypatch.setattr(kept, "naive_utc_now", lambda: now)
    return kept.prune()


def _package(user, package_id, *, version="1.0.0", needs=(), says=""):
    """The package *package_id* in *user*'s store, as an install or an upgrade
    leaves it, with one node type, ``depth``, and *says* its description."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    folder = user_packages_dir(_user_dir_key(user)) / f"{package_id}@1"
    (folder / "sources").mkdir(parents=True, exist_ok=True)
    (folder / "sources" / "depth.py").write_text("return 1\n", encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps({
        "id": package_id, "version": version, "name": package_id, "publisher": "Test", "license": "MIT",
        "description": says,
        "compatibility": {"major": 1},
        "dependencies": {"packages": {f"{name}@1": "*" for name in needs}, "python": {}, "js": {}},
        "templates": [{
            "id": "depth", "label": "Depth", "category": "computation", "engine": "python", "editor": "code",
            "behavior": "code", "hasCode": True, "inputPorts": [],
            "outputPorts": [{"types": ["JSON"], "cardinality": "1"}], "source": "sources/depth.py",
        }],
    }), encoding="utf-8")


def _record_as_saved(user, project_id, node, name):
    """*name* recorded as *node*'s saved output, with a computed dataset for
    it, as a save records one."""
    from utk_curio.backend.app.datasets.install.installer import install_computed_file_for_node
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    user_key = _user_dir_key(user)
    install_computed_file_for_node(user_key, b"a\n1\n", f"{node}.csv", "csv", node_id=node, dataflow_id=project_id)
    storage.record_outputs(user_key, project_id, [{"node_id": node, "filename": name, "data_type": "dataframe"}])


def test_a_dataflow_reopens_with_what_its_plays_left(client, user_and_token, sandbox):
    user, token = user_and_token
    project_id = _create(client, token, [_node("a"), _node("b")], [_edge("a", "b")])
    made_a = _play(client, token, project_id, "a")
    made_b = _play(client, token, project_id, "b", inputs=[made_a])

    assert _open(client, token, project_id) == {"a": (made_a, "dataframe"), "b": (made_b, "dataframe")}


def test_a_node_with_several_inputs_reopens_with_its_result(client, user_and_token, sandbox):
    user, token = user_and_token
    project_id = _create(
        client, token, [_node("a"), _node("b"), _node("c")],
        [_edge("a", "c", "in"), _edge("b", "c", "in_1")],
    )
    made_a = _play(client, token, project_id, "a")
    made_b = _play(client, token, project_id, "b")
    made_c = _play(client, token, project_id, "c", inputs=[made_a, made_b])

    assert _open(client, token, project_id)["c"] == (made_c, "dataframe")


@pytest.mark.parametrize("content", ["", "{}"], ids=["empty", "dropped"])
def test_a_node_below_a_map_nobody_has_written_reopens_with_its_result(client, user_and_token, sandbox, content):
    user, token = user_and_token
    unwritten = {"id": "map", "type": "curio.builtin/autk-grammar", "content": content}
    project_id = _create(client, token, [_node("a"), unwritten, _node("b")], [_edge("a", "map"), _edge("map", "b")])
    made_a = _play(client, token, project_id, "a")
    # The map hands on the rows it draws, under the name they have.
    made_b = _play(client, token, project_id, "b", inputs=[made_a])

    assert _open(client, token, project_id) == {"a": (made_a, "dataframe"), "b": (made_b, "dataframe")}


def test_a_load_without_last_results_shows_the_saved_outputs_only(client, user_and_token, sandbox):
    user, token = user_and_token
    project_id = _create(client, token, [_node("a")])
    _play(client, token, project_id, "a")

    assert _open(client, token, project_id, last=False) == {}


def test_the_newest_result_shows(client, user_and_token, sandbox):
    user, token = user_and_token
    project_id = _create(client, token, [_node("a")])
    _play(client, token, project_id, "a")
    again = _play(client, token, project_id, "a")

    assert _open(client, token, project_id) == {"a": (again, "dataframe")}


def test_a_node_whose_code_changed_since_shows_its_last_result_out_of_date(client, user_and_token, sandbox):
    """The canvas as it was left: the edited node still shows its last result,
    marked, and the one below it the result it made from that one."""
    user, token = user_and_token
    project_id, made = _chain(client, token, "a", "b")
    edges = [_edge("a", "b")]

    _resave(client, token, project_id, [_edited("a"), _node("b")], edges)
    assert _opens(client, token, project_id) == (made, ["a"])

    _resave(client, token, project_id, [_node("a"), _edited("b")], edges)
    assert _opens(client, token, project_id) == (made, ["b"])


def test_a_node_run_again_with_nothing_changed_leaves_the_results_below_it(client, user_and_token, sandbox):
    """Its run names its output anew, and what is below it was made from the
    same."""
    user, token = user_and_token
    project_id, made = _chain(client, token, "a", "b", "c")

    again = _play(client, token, project_id, "a")

    assert again != made["a"]
    assert _opens(client, token, project_id) == ({**made, "a": again}, [])


def test_a_node_changed_and_run_alone_leaves_the_result_below_it_out_of_date(client, user_and_token, sandbox):
    user, token = user_and_token
    project_id, made = _chain(client, token, "a", "b", "c")
    _resave(client, token, project_id, [_edited("a"), _node("b"), _node("c")], [_edge("a", "b"), _edge("b", "c")])

    again = _play(client, token, project_id, "a", content=_edited("a")["content"])
    assert _opens(client, token, project_id) == ({**made, "a": again}, ["b"]), "c was made from what b still shows"

    below = _play(client, token, project_id, "b", inputs=[again])
    assert _opens(client, token, project_id) == ({"a": again, "b": below, "c": made["c"]}, ["c"])


def test_every_result_shows_after_curio_changes_version(client, user_and_token, sandbox, monkeypatch):
    user, token = user_and_token
    project_id, made = _chain(client, token, "a", "b")

    monkeypatch.setattr("utk_curio.__version__", "99.0.0")

    assert _opens(client, token, project_id) == (made, [])


def test_a_package_a_node_does_not_use_leaves_its_result_and_one_it_uses_marks_it(client, user_and_token, sandbox):
    """The package of the node's type, and one its package depends on, whose
    functions its code calls too; not one its package only speaks of."""
    user, token = user_and_token
    _package(user, "test.depth-base")
    _package(user, "test.depth-tools", needs=["test.depth-base"], says="Maps the depths test.other-tools samples.")
    depth = {**_node("b"), "type": "test.depth-tools/depth"}
    project_id = _create(client, token, [_node("a"), depth], packages=["test.depth-base@1", "test.depth-tools@1"])
    made = {
        "a": _play(client, token, project_id, "a"),
        "b": _play(client, token, project_id, "b", node_type="test.depth-tools/depth"),
    }
    assert _opens(client, token, project_id) == (made, [])

    _package(user, "test.other-tools")
    assert _opens(client, token, project_id) == (made, []), "a package no node uses hid or marked a result"

    _package(user, "test.depth-base", version="1.0.1")
    assert _opens(client, token, project_id) == (made, ["b"])


def test_a_dataset_changed_since_marks_the_result_that_read_it(client, user_and_token, sandbox):
    from utk_curio.backend.app.execution.node_exec import resolve_dataset_paths

    user, token = user_and_token
    imported = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(b"tree,species\n1,elm\n"), "trees.csv")}, content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_data(as_text=True)
    trees = imported.get_json()["id"]
    node = {**_node("a"), "content": f'# node a\nreturn curio_load_data("{trees}")'}
    project_id = _create(client, token, [node])
    listed = client.post(f"/api/dataflows/{project_id}/datasets/install", data=json.dumps({"datasetId": trees}),
                         headers=auth_headers(token))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    made = {"a": _play(client, token, project_id, "a", content=node["content"])}
    assert _opens(client, token, project_id) == (made, [])

    Path(resolve_dataset_paths(node["content"], project_id, user)[trees]).write_bytes(b"tree,species\n1,elm\n2,oak\n")

    assert _opens(client, token, project_id) == (made, ["a"])


def test_the_saved_output_of_a_node_whose_code_changed_since_is_out_of_date(client, user_and_token, sandbox):
    """Its saved output is one its runs kept, so what made it is known, and
    the input's, whose own is gone, is not."""
    user, token = user_and_token
    project_id, made = _chain(client, token, "a", "b")
    for node, name in made.items():
        _record_as_saved(user, project_id, node, name)
    assert _opens(client, token, project_id) == (made, [])
    _gone(project_id, "a")

    _resave(client, token, project_id, [_node("a"), _edited("b")], [_edge("a", "b")])

    assert _opens(client, token, project_id) == (made, ["b"])


def test_the_saved_table_of_a_javascript_node_whose_code_changed_since_is_out_of_date(client, user_and_token, sandbox):
    """Its saved output is its table, which its run made beside its value."""
    user, token = user_and_token
    script = {"id": "a", "type": "curio.builtin/js-computation", "content": "// # node a\nreturn [{ tree: 1 }];"}
    project_id = _create(client, token, [script])
    resp = client.post("/processJavaScriptCode", data=json.dumps({
        "code": script["content"], "nodeType": f"{script['type']}@1", "nodeId": "a", "dataflowId": project_id,
        "input": "", "saveOutputDataset": False,
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    output = resp.get_json()["output"]
    _record_as_saved(user, project_id, "a", output["dataset"])
    made = {"a": output["path"]}
    assert _opens(client, token, project_id) == (made, [])

    _resave(client, token, project_id, [{**script, "content": script["content"].replace("1", "2")}])

    assert _opens(client, token, project_id) == (made, ["a"])


def test_a_saved_output_whose_own_result_is_gone_marks_nothing_made_from_it(client, user_and_token, sandbox):
    """What made it is no longer known, and nothing says it changed."""
    user, token = user_and_token
    project_id, made = _chain(client, token, "a", "b")
    for node, name in made.items():
        _record_as_saved(user, project_id, node, name)
    _gone(project_id, "a")

    _package(user, "test.other-tools")

    assert _opens(client, token, project_id) == (made, [])


def test_a_node_below_a_saved_step_only_a_browser_makes_shows_its_result(client, user_and_token, sandbox):
    """On a canvas. An agent is given nothing of it: what made the step's
    saved output is not known."""
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    user, token = user_and_token
    project_id = _create(client, token, [_gpu(), _node("b")], [_edge("gpu", "b")])
    from_the_tab = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="gpu", session_id=token)
    _record_as_saved(user, project_id, "gpu", from_the_tab)
    made = {"gpu": from_the_tab, "b": _play(client, token, project_id, "b", inputs=[from_the_tab])}

    assert _opens(client, token, project_id) == (made, [])
    assert _given(user, project_id, [_gpu(), _node("b")], [_edge("gpu", "b")]) == {}


def test_what_a_browser_made_of_a_step_shows_with_the_results_around_it(client, user_and_token, sandbox):
    """On a canvas: an agent is given what it was before, nothing of the step
    or of what is below it."""
    user, token = user_and_token
    project_id, made = _around_the_gpu(client, token)

    assert _opens(client, token, project_id) == (made, [])
    assert _open(client, token, project_id, last=False) == {}
    assert _given(user, project_id, [_node("a"), _gpu(), _node("b")], AROUND) == {"a": made["a"]}


def test_what_a_browser_made_is_out_of_date_once_its_document_or_its_input_changes(client, user_and_token, sandbox):
    user, token = user_and_token
    project_id, made = _around_the_gpu(client, token)

    nearer = _gpu({**PASSES, "map": {"zoom": 4}})
    _resave(client, token, project_id, [_node("a"), nearer, _node("b")], AROUND)
    assert _opens(client, token, project_id) == (made, ["gpu"])

    _resave(client, token, project_id, [_edited("a"), _gpu(), _node("b")], AROUND)
    again = _play(client, token, project_id, "a", content=_edited("a")["content"])
    assert _opens(client, token, project_id) == ({**made, "a": again}, ["gpu"])

    drawn = _drew(client, token, project_id, again, rows="[3]")
    assert _opens(client, token, project_id) == ({**made, "a": again, "gpu": drawn}, ["b"])


@pytest.mark.parametrize("named", [False, True], ids=["sent again", "named"])
def test_the_rows_a_browser_makes_again_are_stored_once_and_up_to_date(client, user_and_token, sandbox, named):
    """A map's color edited: its passes make the rows they made. The canvas
    sends them again, or, while it knows where they are, that alone
    (``storedAs``)."""
    user, token = user_and_token
    project_id, made = _around_the_gpu(client, token)
    colored = {**PASSES, "map": {"zoom": 4}}
    _resave(client, token, project_id, [_node("a"), _gpu(colored), _node("b")], AROUND)
    ran = list(sandbox["runs"])

    step = {"rows": "", "storedAs": made["gpu"]} if named else {}
    assert _drew(client, token, project_id, made["a"], document=colored, **step) == made["gpu"]

    assert sandbox["runs"] == ran
    assert _opens(client, token, project_id) == (made, [])


def test_a_name_that_is_no_result_of_the_step_is_answered_with_no_output(
    client, user_and_token, sandbox, monkeypatch,
):
    """One that is gone, another node's, and one another dataflow of hers
    keeps: nothing runs, and nothing is kept or told anew. Nor is a result past its days answered with, whose rows the
    canvas sends then, unless it is the step's last."""
    user, token = user_and_token
    others = _around_the_gpu(client, token)[1]
    project_id, made = _around_the_gpu(client, token)
    colored = {**PASSES, "map": {"zoom": 4}}
    _resave(client, token, project_id, [_node("a"), _gpu(colored), _node("b")], AROUND)
    before = (list(sandbox["runs"]), KeptStepOutput.query.count())

    def named(name) -> str:
        return _drew(client, token, project_id, made["a"], document=colored, rows="", storedAs=name)

    assert [named(name) for name in ("gone", made["b"], others["gpu"])] == ["", "", ""]

    assert (sandbox["runs"], KeptStepOutput.query.count()) == before
    assert _opens(client, token, project_id) == (made, ["gpu"])

    last = _drew(client, token, project_id, made["a"], document=colored, rows="[3]")
    _swept_later(monkeypatch, days=8)
    assert [named(name) for name in (made["gpu"], last)] == ["", last]


def test_rows_stored_by_a_run_that_is_not_kept_go_by_their_name_while_its_sign_in_reads_them(
    client, user_and_token, sandbox,
):
    """Below a node that ran before the dataflow's first save, what a browser
    makes is stored under the sign-in and not kept."""
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    _user, token = user_and_token
    project_id = _create(client, token, [_node("a"), _gpu(), _node("b")], AROUND)

    def stored(node, session) -> str:
        return save_to_duckdb(pd.DataFrame({"n": [1]}), node_id=node, session_id=session)

    before_the_save, rows, anothers = stored("a", token), stored("gpu", token), stored("gpu", "another-sign-in")

    named = [
        _drew(client, token, project_id, before_the_save, rows="", storedAs=name) for name in (rows, anothers, "gone")
    ]

    assert named == [rows, "", ""]
    assert (sandbox["runs"], KeptStepOutput.query.count()) == ([], 0)


def test_storing_what_a_browser_made_reads_no_input_and_is_no_run_of_the_node(client, user_and_token, sandbox):
    """Its code is the rows: the node's journal, which its agents read, never
    says the node ran that."""
    from utk_curio.backend.app.execution import runtime_journal
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    project_id, made = _around_the_gpu(client, token)

    _drew(client, token, project_id, made["a"], rows="[3]", own_input={"path": made["b"], "dataType": "dataframe"})

    stored = sandbox["sent"][-1]
    assert (stored["file_path"], stored.get("saved_paths")) == ("", None)
    assert runtime_journal.read_record(_user_dir_key(user), project_id, "a") is not None
    assert runtime_journal.read_record(_user_dir_key(user), project_id, "gpu") is None


def test_a_result_kept_before_outputs_told_what_made_them_shows_by_its_key(client, user_and_token, sandbox):
    """Out of date once its key no longer matches: nothing says it is not."""
    from utk_curio.backend.extensions import db

    user, token = user_and_token
    project_id, made = _chain(client, token, "a")
    KeptStepOutput.query.filter_by(project_id=project_id).update({"made_from": None})
    db.session.commit()
    assert _opens(client, token, project_id) == (made, [])

    _package(user, "test.other-tools")

    assert _opens(client, token, project_id) == (made, ["a"])


def test_an_agent_is_given_no_result_out_of_date_nor_one_made_from_it(client, user_and_token, sandbox):
    """What an agent reads, and what its tries start from, is what a run of
    the dataflow now would make, a saved output too."""
    user, token = user_and_token
    project_id, made = _chain(client, token, "a", "b", "c")
    _record_as_saved(user, project_id, "b", made["b"])

    def given(*nodes) -> dict:
        return _given(user, project_id, nodes, [_edge("a", "b"), _edge("b", "c")])

    assert given(_node("a"), _node("b"), _node("c")) == made
    assert given(_node("a"), _node("b"), _edited("c")) == {"a": made["a"], "b": made["b"]}
    assert given(_edited("a"), _node("b"), _node("c")) == {}


def test_a_node_with_no_result_shows_its_saved_output(client, user_and_token, sandbox):
    user, token = user_and_token
    project_id = _create(client, token, [_node("a"), _node("b")])
    saved = "1700000000000_5a7ed000"
    _record_as_saved(user, project_id, "a", saved)
    made = _play(client, token, project_id, "a")
    made_b = _play(client, token, project_id, "b")
    assert _open(client, token, project_id) == {"a": (made, "dataframe"), "b": (made_b, "dataframe")}

    _gone(project_id, "a")
    _gone(project_id, "b")

    assert _open(client, token, project_id) == {"a": (saved, "dataframe")}


def test_a_saved_output_older_than_the_last_result_gives_way_to_it(client, user_and_token, sandbox):
    """What made the saved output is not known, but the node ran since: the
    canvas was left with that run's result, now out of date. One saved after
    the last result stays."""
    from utk_curio.backend.app.projects.output_reads import node_output
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    project_id = _create(client, token, [_node("a")])
    _record_as_saved(user, project_id, "a", "1700000000000_5a7ed000")
    made = _play(client, token, project_id, "a")
    _resave(client, token, project_id, [_edited("a")])

    assert _opens(client, token, project_id) == ({"a": made}, ["a"])
    spec = {"dataflow": {"name": "Reopen", "nodes": [_edited("a")], "edges": []}}
    assert not node_output(user, _user_dir_key(user), project_id, spec, "a").ref, "an agent was given either"

    _record_as_saved(user, project_id, "a", "9900000000000_5a7ed000")
    assert _opens(client, token, project_id) == ({"a": "9900000000000_5a7ed000"}, [])


def test_a_saved_output_older_than_what_a_browser_made_since_gives_way_to_it(client, user_and_token, sandbox):
    user, token = user_and_token
    project_id = _create(client, token, [_node("a"), _gpu()], AROUND[:1])
    _record_as_saved(user, project_id, "gpu", "1700000000000_5a7ed000")
    made = {"a": _play(client, token, project_id, "a")}
    made["gpu"] = _drew(client, token, project_id, made["a"])
    _resave(client, token, project_id, [_node("a"), _gpu({**PASSES, "map": {"zoom": 4}})], AROUND[:1])

    assert _opens(client, token, project_id) == (made, ["gpu"])


def test_each_nodes_last_result_shows_and_feeds_a_play_long_after_its_days(
    client, user_and_token, sandbox, monkeypatch,
):
    """guard, the owner's word of 12-23: 7 days take a node's older results,
    never its last."""
    _user, token = user_and_token
    project_id, made = _chain(client, token, "a", "b", "c")
    _resave(client, token, project_id, [_edited("a"), _node("b"), _node("c")], [_edge("a", "b"), _edge("b", "c")])
    again = _play(client, token, project_id, "a", content=_edited("a")["content"])

    assert _swept_later(monkeypatch, days=60) == 1
    assert kept.dataflow_entry(project_id, made["a"]) is None
    assert _opens(client, token, project_id) == ({**made, "a": again}, ["b"])

    below = _play(client, token, project_id, "b", inputs=[again])
    assert _opens(client, token, project_id) == ({"a": again, "b": below, "c": made["c"]}, ["c"])


def test_the_result_the_owner_reused_last_is_the_last_whatever_a_viewer_read(
    client, user_and_token, sandbox, monkeypatch,
):
    """A widget moved to another value and back: Run All shows the first
    value's result again, and it stays, not the one made last. A visitor's
    dashboard that reads that one moves nothing."""
    _user, token = user_and_token
    project_id = _create(client, token, [_node("a")])
    first = _play(client, token, project_id, "a")
    second = _play(client, token, project_id, "a", content=_edited("a")["content"])
    assert _play(client, token, project_id, "a", reuseKept=True) == first
    [other] = KeptStepOutput.query.filter_by(output_path=second)
    assert kept.kept_output(project_id, other.step_key)[0]["path"] == second

    assert _swept_later(monkeypatch, days=8) == 1

    assert _opens(client, token, project_id) == ({"a": first}, [])


def test_a_result_reads_for_an_hour_once_a_later_one_takes_its_place(client, user_and_token, sandbox, monkeypatch):
    """Another tab, or a run going on, may still read it."""
    _user, token = user_and_token
    project_id = _create(client, token, [_node("a")])
    before = _play(client, token, project_id, "a")
    _swept_later(monkeypatch, days=60)
    after = _play(client, token, project_id, "a", content=_edited("a")["content"])

    assert _swept_later(monkeypatch, days=60, minutes=30) == 0
    assert kept.dataflow_entry(project_id, before) is not None
    assert _swept_later(monkeypatch, days=60, minutes=90) == 1
    assert [entry.output_path for entry in KeptStepOutput.query] == [after]


def test_the_last_result_of_a_node_that_is_gone_goes_after_its_days(client, user_and_token, sandbox, monkeypatch):
    """No canvas opens with it. A dataflow whose file does not read says
    nothing of its nodes, and keeps every result."""
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    project_id, made = _chain(client, token, "a", "b")
    _resave(client, token, project_id, [_node("a")])
    assert kept.forget_gone_nodes() == 0, "a result within its days went"

    assert _swept_later(monkeypatch, days=60) == 0
    spec = storage.project_dir(_user_dir_key(user), project_id) / storage.SPEC_FILE
    held = spec.read_text(encoding="utf-8")
    spec.write_text("{", encoding="utf-8")
    assert kept.forget_gone_nodes() == 0
    spec.write_text(held, encoding="utf-8")
    assert kept.forget_gone_nodes() == 1

    assert [entry.output_path for entry in KeptStepOutput.query] == [made["a"]]


def test_a_hosted_guests_results_go_after_their_days_the_last_too(app, sandbox, monkeypatch):
    """Their copy of a dataflow has no row, and goes as the server starts."""
    from utk_curio.backend.extensions import db
    from utk_curio.common.kept_sessions import new_session_id

    db.session.add(KeptStepOutput(
        project_id="a-guests-copy", node_id="a", step_key="key-a", session_id=new_session_id(),
        output=json.dumps({"path": "art-a"}), output_path="art-a", made_by=kept.MADE_BY_OWNER,
    ))
    db.session.commit()

    assert _swept_later(monkeypatch, days=6) == 0
    assert _swept_later(monkeypatch, days=8) == 1


def test_a_dataflow_opens_with_its_saved_outputs_when_the_lookup_fails(client, user_and_token, sandbox, monkeypatch):
    """Whatever goes wrong finding its kept results, a dataflow opens, with
    its saved outputs."""
    user, token = user_and_token
    project_id = _create(client, token, [_node("a")])
    saved = "1700000000000_5a7ed000"
    _record_as_saved(user, project_id, "a", saved)
    _play(client, token, project_id, "a")

    def broken(_user_key):
        raise RuntimeError("the package store cannot be read")

    monkeypatch.setattr(kept, "packages_fingerprint", broken)

    assert _open(client, token, project_id) == {"a": (saved, "dataframe")}


def test_a_node_whose_code_does_not_compile_shows_its_last_result_out_of_date(
    client, user_and_token, sandbox, monkeypatch,
):
    user, token = user_and_token
    project_id = _create(client, token, [_node("a"), _node("b")])
    made = {node: _play(client, token, project_id, node) for node in ("a", "b")}
    real = kept.step_call

    def step_call(plan, step, code, input_ref):
        if step.node_id == "b":
            raise ValueError("an Autark document that does not compile")
        return real(plan, step, code, input_ref)

    monkeypatch.setattr(kept, "step_call", step_call)

    assert _opens(client, token, project_id) == (made, ["b"])


def test_another_account_opens_it_through_its_link_alone_with_the_same_results(
    client, db, user_and_token, sandbox,
):
    """guard, the owner's rule: whoever has the dataflow's link reads the
    results it was left with."""
    from utk_curio.backend.app.users.models import User, UserSession

    user, token = user_and_token
    project_id = _create(client, token, [_node("a")])
    made = _play(client, token, project_id, "a")
    other = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(other)
    db.session.flush()
    db.session.add(UserSession(user_id=other.id, token="bob-token-789"))
    db.session.commit()

    owners, link = (
        client.get(f"/api/projects/{project_id}{route}", query_string={"results": "last"},
                   headers=auth_headers("bob-token-789"))
        for route in ("", "/shared")
    )

    assert owners.status_code == 404
    assert [(o["node_id"], o["filename"]) for o in link.get_json()["outputs"]] == [("a", made)]


def _run_on_the_server(client, token, project_id) -> None:
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.extensions import db

    resp = client.post(f"/api/projects/{project_id}/runs", data=json.dumps({}), headers=auth_headers(token))
    assert resp.status_code in (200, 201, 202), resp.get_data(as_text=True)
    job = jobs.REGISTRY.get_job(resp.get_json()["id"])
    job.thread.join(timeout=30)
    assert not job.thread.is_alive()
    db.session.rollback()


def test_a_gpu_step_whose_document_has_a_layer_chip_shows_what_its_page_made(client, user_and_token, sandbox):
    """On a circle that holds one table its page reads the chip as that table,
    ``input_0``. The open read it as the layer, and called what the page made
    out of date."""
    user, token = user_and_token

    def document(table) -> dict:
        return {"compute": [{"type": "gpgpu", "dataRef": table, "shader": "x"}]}

    project_id = _create(client, token, [_node("a"), _gpu(document("[!! input_0:labels !!]"))], AROUND[:1])
    made = {"a": _play(client, token, project_id, "a")}
    made["gpu"] = _drew(client, token, project_id, made["a"], document=document("input_0"))

    assert _opens(client, token, project_id) == (made, [])


@pytest.mark.parametrize("above", [["a"], ["a", "b"]], ids=["on-its-one-circle", "on-one-of-two"])
def test_a_load_whose_document_has_a_layer_chip_reopens_with_its_run_on_the_server(
    client, user_and_token, sandbox, monkeypatch, above,
):
    """Its result is found by the code its document compiles to, which goes by
    how many circles the node has."""
    from utk_curio.common import autk_data_compiler

    monkeypatch.setattr(
        autk_data_compiler, "compile_data_spec", lambda text, circles=1: f"// # node bins on {circles} circles\n{text}")
    user, token = user_and_token
    bins = {"data": [{"type": "heatmap", "outputTableName": "bins", "joinDataRef": "[!! input_0:labels !!]"}]}
    project_id = _create(
        client, token, [*map(_node, above), {"id": "bins", "type": GRAMMAR, "content": json.dumps(bins)}],
        [_edge(node, "bins", handle) for node, handle in zip(above, ("in", "in_1"))])

    _run_on_the_server(client, token, project_id)

    opened, out_of_date = _opens(client, token, project_id)
    assert (sorted(opened), out_of_date) == ([*above, "bins"], [])
    [load] = [body["code"] for body in sandbox["sent"] if "# node bins" in body["code"]]
    assert '"joinDataRef": "input_0"' in load and f"on {len(above)} circles" in load, load


def test_a_dataflow_reopens_with_what_its_run_on_the_server_left(client, user_and_token, sandbox):
    """What a run on the server's steps made shows as a play's does: the
    canvas no longer restores the last run's steps itself."""
    user, token = user_and_token
    project_id = _create(client, token, [_node("a"), _node("b")], [_edge("a", "b")])

    _run_on_the_server(client, token, project_id)

    opened = _open(client, token, project_id)
    assert sorted(opened) == ["a", "b"]
    assert {filename.split("-")[1] for filename, _type in opened.values()} == {"a", "b"}
