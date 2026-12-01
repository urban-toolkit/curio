"""Step 5.28 of the agent chat plan, item 1: what a run printed names no path
of the server.

A node's run prints what its code and its libraries say, and a failing read
says the file it read: ``FileNotFoundError: [Errno 2] No such file or
directory: '/app/.curio/users/2/datasets/...'``. That is the path of a file in
an account's store on the server, with the account's number in it. On main the
text went as it was, to the person who played the node, into the dataflow's
runtime journal, and from there to every agent that reads it
(``node.runtime.read``) and to every member who may read the run's text
(``execution/run_text.py``), and a Solve's rounds handed it to the builder and
showed it in the Solve's card. The sandbox redacts saved keys only.

Now each text a run leaves names a path into Curio's state folder as the
person knows it: the dataset the run was handed, by its id, or "a file of this
dataflow". A dataset the run was not handed is never named by its path: the
reader of the run's text may not read it (#1673). The error a run on the
server stops on is told the same way, and a step's live event names the
dataset its run saved by the dataset's id alone.

alice owns the dataflow. It lists her street trees, and not her salaries; bob
edits it. The sandbox is a fake behind ``node_exec.sandbox_request`` (Play)
and the runner's ``exec_fn`` (a Solve's rounds), answering each run with the
path the backend handed it for the dataset its code names, as a real failing
read says it, beside a frame of a library outside the state folder.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""
from __future__ import annotations

import json
import re
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from utk_curio.backend.tests.test_agents.test_run_text_for_members import (
    _account,
    _agent_reads,
    _node_runtime,
    _play,
)
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_datasets.test_editor_datasets import _import, _install

CODE = "curio.builtin/python-computation"
BOB_TOKEN = "bob-token-for-server-paths"
TREES = b"tree,species\n1,elm\n2,oak\n"
SALARIES = b"name,salary\nalice,100\n"

#: A frame of a library, outside the state folder: it stays as it is.
LIBRARY_FRAME = '  File "/usr/lib/python3.12/site-packages/pandas/io/common.py", line 873, in get_handle'
#: What every failing read says first, before the file.
NOT_FOUND = "FileNotFoundError: [Errno 2] No such file or directory: "
#: What a path into the state folder that names no dataset the run read is told as.
A_FILE = "a file of this dataflow"

_LOADS = re.compile(r'curio_load_data\("([^"]+)"\)')


def _answer(body: dict, paths: dict) -> dict:
    """What the sandbox answers a run whose read fails: the file it read,
    printed and in its traceback. A node that loads a dataset by its id read
    the path the backend handed it (``dataset_paths``); one that reads a file
    by its path read the path *paths* holds for its node."""
    code = body["code"]
    loads = _LOADS.search(code)
    node = code.split("# node ", 1)[1].split("\n", 1)[0].strip()
    path = (body.get("dataset_paths") or {}).get(loads.group(1)) if loads else paths.get(node)
    return {
        "stdout": [f"reading {path}"],
        "stderr": "\n".join([
            "Traceback (most recent call last):", LIBRARY_FRAME, "    handle = open(",
            f"{NOT_FOUND}'{path}'",
        ]),
        "output": {"path": "", "dataType": "str"},
    }


@pytest.fixture()
def flow(client, db, user_and_token, monkeypatch):
    """alice's dataflow, which lists her street trees and not her salaries,
    and which bob edits. ``fails`` loads the trees by their id and fails to
    read them; ``bypath`` reads her salaries' file by its path on the server,
    which its code names and the run was never handed."""
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.services import _user_dir_key

    alice, alice_token = user_and_token
    bob = _account(db, "bob", BOB_TOKEN)
    trees = _import(client, alice_token, "trees.csv", TREES)["id"]
    salaries = _import(client, alice_token, "salaries.csv", SALARIES)["id"]
    salaries_file = node_exec.resolve_dataset_ids([salaries], None, alice)[salaries]
    nodes = [
        {"id": "fails", "type": CODE, "goal": "show the trees",
         "content": f'# node fails\nd = curio_load_data("{trees}")\nreturn d'},
        {"id": "bypath", "type": CODE, "goal": "show a table",
         "content": f'# node bypath\nimport pandas as pd\nreturn pd.read_csv("{salaries_file}")'},
    ]
    resp = client.post("/api/projects", data=json.dumps({
        "name": "Trees", "spec": {"dataflow": {"name": "Trees", "nodes": nodes, "edges": []}}, "outputs": [],
    }), headers=auth_headers(alice_token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    pid = resp.get_json()["id"]
    _install(client, alice_token, pid, trees)
    access.add_editor(alice, pid, "bob")
    paths = {"bypath": salaries_file}
    bodies: list = []

    def fake_call(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        bodies.append(body)
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = _answer(body, paths)
        return resp

    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", fake_call)
    return SimpleNamespace(
        pid=pid, key=_user_dir_key(alice), people={"alice": alice, "bob": bob},
        tokens={"alice": alice_token, "bob": BOB_TOKEN}, nodes={n["id"]: n for n in nodes},
        trees=trees, salaries=salaries, salaries_file=salaries_file, bodies=bodies, paths=paths,
    )


def _names_the_server(text: str, flow, root) -> list[str]:
    """What of the server *text* names: a path into the state folder
    (``.curio``) or into the workspace *root*, or the store's folder of an
    account of *flow*."""
    needles = ["/.curio/", str(root)]
    needles += [f"users/{person.id}/" for person in flow.people.values()]
    return [needle for needle in needles if needle in text]


def _in_her_store(path: str, flow) -> None:
    """The test's premise: *path* is a file in alice's store on the server,
    her account's number in it."""
    assert "/.curio/" in path and f"users/{flow.people['alice'].id}/" in path, path


def _a_useful_message(text: str, *names: str) -> None:
    """*text* still says what failed: the read's error, the library's frame,
    and each of *names*, what the path is told as."""
    assert NOT_FOUND in text, text
    assert LIBRARY_FRAME in text, text
    for name in names:
        assert name in text, (name, text)


def _whole(value) -> str:
    """*value* as one text, every string of it in it."""
    return json.dumps(value, ensure_ascii=False)


def _printed(record: dict) -> str:
    """What *record* says its run printed, as its reader reads it: a Play's
    answer (``stdout``, ``stderr``) or a run's record (``stdoutTail``,
    ``stderrTail``)."""
    out = record.get("stdoutTail", record.get("stdout"))
    out = "\n".join(str(line) for line in out) if isinstance(out, list) else str(out or "")
    return f"{out}\n{record.get('stderrTail', record.get('stderr')) or ''}"


# ---------------------------------------------------------------------------
# What a Play's run printed
# ---------------------------------------------------------------------------

def test_her_failing_loader_names_no_path_of_her_store_to_her_or_to_either_agent(app, client, flow, tmp_curio):
    """alice plays ``fails``, whose read of her trees fails naming their file
    in her store. Her own view of it (the Play's answer and the node's record,
    ``/nodeRuntime``), her agent's read of it and bob's agent's read of it
    hold no path of the server and no account's number, and each still says
    what failed: the read's error, the library's frame, and the dataset by its
    id."""
    played = _play(client, flow, "alice", "fails")
    _in_her_store(flow.bodies[-1]["dataset_paths"][flow.trees], flow)
    node = _node_runtime(client, flow, "alice", "fails")
    hers, his = _agent_reads(app, flow, "alice", "fails"), _agent_reads(app, flow, "bob", "fails")
    seen = {
        "her play": (_whole(played), _printed(played)),
        "her node": (_whole(node), _printed(node.get("run") or {})),
        "her agent": (hers, _printed(json.loads(hers))),
        "his agent": (his, _printed(json.loads(his))),
    }
    for who, (whole, printed) in seen.items():
        assert _names_the_server(whole, flow, tmp_curio) == [], (who, whole)
        _a_useful_message(printed, flow.trees)


def test_his_own_play_of_her_loader_names_no_path_of_her_store(client, flow, tmp_curio):
    """bob plays ``fails``: his run reads alice's trees from her store, as
    an editor's runs read a dataset of hers the dataflow lists, and its read
    fails naming their file there. What his Play answers him holds no path of
    her store and no account's number, and still says what failed."""
    played = _play(client, flow, "bob", "fails")
    _in_her_store(flow.bodies[-1]["dataset_paths"][flow.trees], flow)
    assert _names_the_server(_whole(played), flow, tmp_curio) == [], played
    _a_useful_message(_printed(played), flow.trees)


def test_a_path_of_her_store_the_run_was_not_handed_names_no_dataset(app, client, flow, tmp_curio):
    """alice plays ``bypath``, whose code reads her salaries' file by its path
    in her store. The run was handed no dataset, so it read none bob may not
    read, and bob's agent reads its text: the path is a file of this
    dataflow, never the salaries by their id, which the dataflow does not
    list for him (#1673)."""
    _play(client, flow, "alice", "bypath")
    _in_her_store(flow.salaries_file, flow)
    assert not flow.bodies[-1].get("dataset_paths"), flow.bodies[-1].get("dataset_paths")
    text = _agent_reads(app, flow, "bob", "bypath")
    assert _names_the_server(text, flow, tmp_curio) == [], text
    assert flow.salaries not in text, text
    _a_useful_message(_printed(json.loads(text)), A_FILE)


def _her_failure_as_the_sandbox_printed_it(flow) -> dict:
    """What the sandbox answers a run of ``fails`` by alice, the path of her
    trees in her store in it, as it reached the journal and a run's events
    before their text was told as its reader knows it."""
    from utk_curio.backend.app.execution import node_exec

    path = node_exec.resolve_dataset_ids([flow.trees], flow.pid, flow.people["alice"])[flow.trees]
    _in_her_store(path, flow)
    return _answer({"code": flow.nodes["fails"]["content"], "dataset_paths": {flow.trees: path}}, flow.paths)


def test_a_record_the_journal_held_before_reads_without_the_path_of_her_store(app, client, flow, tmp_curio):
    """A record of ``fails`` that the journal held as the sandbox printed it,
    written before its text was told as its reader knows it: what her agent
    and his agent read of it names no path of the server and no account's
    number, and still says what failed, the dataset by its id."""
    from utk_curio.backend.app.execution import runtime_journal

    printed = _her_failure_as_the_sandbox_printed_it(flow)
    runtime_journal.record_execution(
        flow.key, flow.pid, "fails", code=flow.nodes["fails"]["content"], stdout=printed["stdout"],
        stderr=printed["stderr"], output=printed["output"], started_at="2026-12-01T00:00:00Z", duration_ms=5,
        ran_by=flow.key, reads={"datasets": [flow.trees], "collections": []},
    )
    for who in ("alice", "bob"):
        text = _agent_reads(app, flow, who, "fails")
        assert _names_the_server(text, flow, tmp_curio) == [], (who, text)
        _a_useful_message(_printed(json.loads(text)), flow.trees)


def test_a_live_step_of_a_run_on_the_server_names_no_path_of_her_store(app, client, flow, tmp_curio):
    """A finished step's event of a run on the server, as its follower reads
    it while the run goes (``runs/service._event_for``), its text as the
    sandbox printed it: alice, who ran it, and bob, who may read every
    dataset it read, read no path of the server in its tails or its reply,
    and what failed, the dataset by its id."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.runs import service

    printed = _her_failure_as_the_sandbox_printed_it(flow)
    payload = {
        "nodeId": "fails", "status": "error", "stdoutTail": "\n".join(printed["stdout"]),
        "stderrTail": printed["stderr"],
        "reply": {**printed, "reads": {"datasets": [flow.trees], "collections": []}},
    }
    for who in ("alice", "bob"):
        text = run_text.RunText(flow.people[who], store_key=flow.key, dataflow_id=flow.pid)
        shown = service._event_for("step_finished", payload, text, flow.key)
        assert not shown.get(run_text.WITHHELD), (who, shown)
        assert _names_the_server(_whole(shown), flow, tmp_curio) == [], (who, shown)
        _a_useful_message(_printed(shown), flow.trees)
        _a_useful_message(_printed(shown["reply"]), flow.trees)


# ---------------------------------------------------------------------------
# What an editor's run on the server saved, and the error it stopped on
# ---------------------------------------------------------------------------

def _in_his_store(path: str, flow) -> None:
    """The test's premise: *path* is a file in bob's store on the server,
    his account's number in it."""
    assert "/.curio/" in path and f"users/{flow.people['bob'].id}/" in path, path


def _his_key(flow) -> str:
    """bob's storage key, which a run he started names him by."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(flow.people["bob"])


def _what_his_step_saved(flow) -> tuple[dict, dict]:
    """``(installedDataset, datasetDiagnostic)`` of a step of bob's run that
    saved its output, as ``auto_install_node_output`` makes them: the
    computed dataset it installed in his store, its path there in both."""
    from utk_curio.backend.app.datasets.application.auto_install import _diagnostic
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

    dataset_id = computed_dataset_id("fails", flow.pid)
    folder = f"{dataset_id}@1"
    installed = {
        "id": dataset_id, "dirName": folder, "origin": "computed", "format": "parquet",
        "path": (dataset_dir(_his_key(flow), folder) / "data" / "output.parquet").as_posix(),
        "producerNodeId": "fails", "replaced": False,
    }
    return installed, _diagnostic("installed", node_id="fails", data_type="dataframe", dataset=installed)


def test_his_runs_live_step_names_what_it_saved_by_the_datasets_id_alone(app, client, flow, tmp_curio):
    """bob runs ``fails`` on the server, and its step saves its output as a
    computed dataset in his store: the step's event carries what the run
    installed (``installedDataset``) and the install's diagnostic
    (``datasetDiagnostic``), each with the dataset's path in his store.
    alice follows his run live, as the owner follows every run of her
    dataflow, and bob follows it too: neither reads a path of the server or
    an account's number in the event, whether its text is theirs to read or
    withheld, and both read which dataset it saved, by its id."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.runs import service

    installed, diagnostic = _what_his_step_saved(flow)
    _in_his_store(installed["path"], flow)
    output = {"path": "1764547200000_ab12cd34_output.parquet", "dataType": "dataframe"}
    for reads in ({"datasets": [flow.trees], "collections": []}, None):
        payload = {
            "nodeId": "fails", "status": "ok", "stdoutTail": "saved", "output": output,
            "reply": {"stdout": ["saved"], "stderr": "", "output": output, "installedDataset": installed,
                      "datasetDiagnostic": diagnostic, "reads": reads},
        }
        for who in ("alice", "bob"):
            text = run_text.RunText(flow.people[who], store_key=flow.key, dataflow_id=flow.pid)
            shown = service._event_for("step_finished", payload, text, _his_key(flow))
            # Both ways an event is read: alice is withheld the text of a run
            # that says nothing of what it read, as the rule has it.
            assert bool(shown.get(run_text.WITHHELD)) == (who == "alice" and reads is None), (who, reads, shown)
            assert _names_the_server(_whole(shown), flow, tmp_curio) == [], (who, reads, shown)
            reply = shown["reply"]
            assert reply["installedDataset"]["id"] == installed["id"], (who, reads, reply)
            assert reply["datasetDiagnostic"]["status"] == "installed", (who, reads, reply)
            assert reply["datasetDiagnostic"]["dataset"]["id"] == installed["id"], (who, reads, reply)


def _a_failure_in_his_store(flow) -> FileNotFoundError:
    """A read of a file in bob's store that failed, as Python raises it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    path = (dataset_dir(_his_key(flow), "imported.x0b0b0b0b0b0b@1") / "data" / "his.csv").as_posix()
    _in_his_store(path, flow)
    return FileNotFoundError(2, "No such file or directory", path)


def _his_run(flow) -> str:
    """A run bob starts on alice's dataflow, as ``start_run`` records it: its id."""
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.app.runs import repositories as runs_repo

    run = runs_repo.create_run(
        project_id=flow.pid, user_id=flow.people["bob"].id, trigger="all", boot_id=jobs.BOOT_ID,
        steps=[{"node_id": "fails", "label": "fails", "node_type": CODE, "level": 0, "role": "run"}],
    )
    return run.id


def _errors_she_reads(client, flow, run_id: str) -> dict:
    """The error of bob's run *run_id* as alice reads it: in her dataflow's
    list of runs, every account's, and in the run itself."""
    listed = client.get(f"/api/projects/{flow.pid}/runs", headers=auth_headers(flow.tokens["alice"]))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    one = client.get(f"/api/runs/{run_id}", headers=auth_headers(flow.tokens["alice"]))
    assert one.status_code == 200, one.get_data(as_text=True)
    (row,) = [run for run in listed.get_json()["runs"] if run["id"] == run_id]
    return {"her list": row.get("error"), "the run": one.get_json().get("error")}


def test_his_run_that_stops_on_an_error_names_no_folder_of_his_store_to_her(app, client, flow, tmp_curio,
                                                                         monkeypatch):
    """bob's run on the server stops on an error that names a file in his
    store, as a failing read says it. The run's record keeps the error
    ("The run stopped: ..."), which alice reads in her dataflow's list of
    runs and in the run: none of it names a path of the server or an
    account's number, neither the error kept from now on nor one a record
    kept as it was before, and each still says what failed."""
    from utk_curio.backend.app.execution import run_engine
    from utk_curio.backend.app.runs import repositories as runs_repo
    from utk_curio.backend.app.runs import service

    failure = _a_failure_in_his_store(flow)

    def run_events(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr(run_engine, "run_events", run_events)
    stopped = _his_run(flow)
    with pytest.raises(FileNotFoundError):
        list(service._run_thread(
            app, stopped, flow.people["bob"].id, BOB_TOKEN, flow.pid, None, None, flow.key, records_outputs=False,
        ))
    kept_before = _his_run(flow)
    runs_repo.update_run(kept_before, status="failed", error=f"The run stopped: FileNotFoundError: {failure}")
    assert runs_repo.get_run(stopped).status == "failed"
    for run_id in (stopped, kept_before):
        for where, error in _errors_she_reads(client, flow, run_id).items():
            assert error and _names_the_server(error, flow, tmp_curio) == [], (run_id, where, error)
            assert "FileNotFoundError" in error and "No such file or directory" in error, (run_id, where, error)
    kept = runs_repo.get_run(stopped).error
    assert _names_the_server(kept, flow, tmp_curio) == [], kept


def test_his_runs_live_error_names_no_folder_of_his_store_to_her(app, client, flow, tmp_curio):
    """The error event of bob's run's stream as alice follows it live: the
    failure of the run's job, which its job registry sends as ``job failed:
    ...`` (``common/job_registry``), names a file in his store. What she
    reads of it names no path of the server and no account's number, and
    still says what failed."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.runs import service

    sent = f"job failed: {_a_failure_in_his_store(flow)}"[:300]
    text = run_text.RunText(flow.people["alice"], store_key=flow.key, dataflow_id=flow.pid)
    shown = service._event_for("error", sent, text, _his_key(flow))
    assert _names_the_server(_whole(shown), flow, tmp_curio) == [], shown
    assert "No such file or directory" in str(shown), shown


# ---------------------------------------------------------------------------
# What a Solve's rounds hand the builder and show in the Solve's card
# ---------------------------------------------------------------------------

class _Resolution:
    coord = "agent.curio.node-builder@1"
    outcome = "ok"


def _solve_rounds(app, flow, who: str, node_id: str):
    """The rounds of a Solve of *node_id* for *who*, as Solve this node runs
    them: its code first, then the builder's corrections, which give back
    the same code. Returns ``(what the builder was asked, the outcome, the
    runs' payloads)``."""
    from flask import g

    from utk_curio.backend.app.agents.application.solve import rounds
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import storage as projects_storage

    spec = projects_storage.read_spec(flow.key, flow.pid)
    node = next(n for n in spec["dataflow"]["nodes"] if n["id"] == node_id)
    user = flow.people[who]
    asked: list = []
    payloads: list = []

    def _delegate(inputs, refused=None):
        asked.append(inputs)
        return "ok", node["content"], {"executionId": f"child-{len(asked)}"}

    def _exec(_endpoint, payload):
        payloads.append(payload)
        return _answer(payload, flow.paths)

    outcome = None
    with app.test_request_context():
        g.user = user
        gen = rounds._verified_content_rounds(
            flow.key, flow.pid, spec=spec, node=node, resolution=_Resolution(), config=None,
            parent_execution_id="exec-server-paths", parent_coord="agent.curio.dataflow-builder@1",
            attachment_id="att-server-paths", exec_fn=_exec,
            grounding_loop_ctx={"granted": [], "manifest": None},
            delegate_runner=_delegate, acting_user=user, start_from_current=True,
            dataset_paths_fn=lambda codes, formats: node_exec.resolve_dataset_paths(
                "\n".join(codes), flow.pid, user, formats),
        )
        try:
            while True:
                next(gen)
        except StopIteration as stop:
            outcome = stop.value
    return asked, outcome, payloads


def test_his_solves_corrections_and_its_refusal_name_no_path_of_her_store(app, client, flow, tmp_curio):
    """bob's Solve of ``fails``: each round's read of alice's trees fails
    naming their file in her store. What the builder is asked to correct and
    what the Solve's card shows of each attempt hold no path of the server
    and no account's number, and still say what failed."""
    from utk_curio.backend.app.agents.application.solve import rounds

    asked, outcome, payloads = _solve_rounds(app, flow, "bob", "fails")
    assert payloads, "no round ran"
    _in_her_store(payloads[0]["dataset_paths"][flow.trees], flow)
    assert asked, "the builder was never asked for a correction"
    told = _whole(asked)
    assert _names_the_server(told, flow, tmp_curio) == [], told
    assert NOT_FOUND in told and flow.trees in told, told
    assert outcome is not None and outcome.get("verdict") != "pass", outcome
    attempts = _whole(outcome.get("attempts"))
    assert _names_the_server(attempts, flow, tmp_curio) == [], attempts
    assert any(NOT_FOUND in str(attempt.get("stderrTail") or "") and flow.trees in str(attempt.get("stderrTail"))
               for attempt in outcome.get("attempts") or []), attempts
    card = _whole(rounds._solve_attempts_part(
        {"dataflow": {"nodes": list(flow.nodes.values()), "edges": []}}, "fails", "Fails", outcome,
    ))
    assert _names_the_server(card, flow, tmp_curio) == [], card


# ---------------------------------------------------------------------------
# The one function, on the shapes a path takes in a run's text
# ---------------------------------------------------------------------------

def test_a_path_into_the_state_folder_is_told_as_the_person_knows_it(monkeypatch, tmp_path):
    """Each shape a path into the state folders takes in a run's text: quoted
    in a traceback, bare in what code printed, followed by a colon, relative
    to the launch folder, written with backslashes, under the test rig's
    ``test`` folder, under a ``CURIO_STATE_DIR`` that holds no ``.curio``,
    and beside a ``CURIO_SHARED_DATA`` outside both. A dataset's file is told
    by the dataset's id only when the run was handed it; anything else is a
    file of this dataflow. A path outside the state folders stays as it is,
    and so does one into Curio's downloads on first use, which no account
    holds, so a pip install's message still says where to save such a file."""
    from utk_curio.backend.app.execution import run_text

    state = tmp_path / "state with space"
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path / "work"))
    monkeypatch.delenv("CURIO_STATE_DIR", raising=False)
    launch_root = str(tmp_path / "work" / ".curio")
    handed = "imported.xa1b2c3d4e5f6"
    other = "imported.xf6e5d4c3b2a1"
    store = f"{launch_root}/test/users/7/datasets/{handed}@1/data/trees.csv"
    cases = {
        f"No such file or directory: '{store}'": f"No such file or directory: 'the dataset {handed}'",
        f"reading {store}\n": f"reading the dataset {handed}\n",
        f"{launch_root}/users/7/datasets/{handed}@1/data/other.csv: No such file":
            f"data/other.csv of the dataset {handed}: No such file",
        f"open('{launch_root}/users/7/datasets/{other}@1/data/x.csv')": f"open('{A_FILE}')",
        f"wrote .curio/users/7/projects/p1/out.parquet now": f"wrote {A_FILE} now",
        "C:\\\\srv\\\\.curio\\\\users\\\\7\\\\media\\\\f.png failed": f"{A_FILE} failed",
        f'  File "{launch_root}/exec-scratch/users/7/run/pkg/mod.py", line 3':
            f'  File "{A_FILE}", line 3',
        LIBRARY_FRAME: LIBRARY_FRAME,
        "/usr/share/data/trees.csv": "/usr/share/data/trees.csv",
        # A file Curio downloads on first use, which no account holds: the
        # message that names it tells its operator where to save it by hand.
        f"save it as {launch_root}/test/fetched/abc123/datasets/data.utk.mrt@1/data/mrt.tif, or":
            f"save it as {launch_root}/test/fetched/abc123/datasets/data.utk.mrt@1/data/mrt.tif, or",
    }
    for text, told in cases.items():
        assert run_text.without_server_paths(text, {handed: store}) == told, text
    monkeypatch.setenv("CURIO_STATE_DIR", str(state))
    relocated = f"read {state}/test/users/7/datasets/{handed}@1/data/trees.csv, then"
    assert run_text.without_server_paths(relocated, [handed]) == (
        f"read data/trees.csv of the dataset {handed}, then"), relocated
    assert run_text.without_server_paths(relocated, []) == f"read {A_FILE}, then", relocated
    # The sandbox's data folder outside both, and the folder of each account's
    # isolated runs beside it (``supervisor.user_work_dir``).
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "shared" / "data"))
    beside = f'  File "{tmp_path}/shared/exec-scratch/users/7/run/x.py", line 3'
    assert run_text.without_server_paths(beside) == f'  File "{A_FILE}", line 3', beside
    assert run_text.without_server_paths(None) is None
