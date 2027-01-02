"""Dataflows whose node loads the runs of a server, as ``curio_load_runs(input_0)``.

The server computes for hours. The first run of the dataflow sends it the runs it
does not have, which wait there until its owner starts them. From then on the
node is out of date each time the server has something new, and a Run All brings
it (``execution/run_servers.py``, ``runs/kept.py``).

- A result is stored under the answer its node was given, whatever the lookups of
  that run were told before it, and also when the server had no room for a run.
- The owner and the editors she invited send. Nobody else does, and no run that an
  agent or a visitor starts: tested by what the server was asked. Who sends none is
  told who does, and an agent's run is not.
- A copy uses what the original has until the server has more, but what a copier
  computed in his own page opens out of date in it.
- A server that does not answer stops the node in words, holds no open longer than
  two seconds and no place of another visitor.
- The key of the server is in nothing that Curio sends, stores, answers or logs.

The sandbox is its own routes in this process (``computed``), and the server the
tests' own, whose model is made up (``_support/run_server.py``).
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import threading
import time
from pathlib import Path

import pytest

from utk_curio.backend.app.execution import run_servers, server_runs_store
from utk_curio.backend.app.execution.node_exec import AGENTS_CHANGE, SAVE_FIRST, SIGN_IN, WATCHES
from utk_curio.backend.tests._support.curio_account import signed_in_as_curio
from utk_curio.backend.tests._support.run_server import RunServer, asked_by_this_curio, silent
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_execution.test_run_servers import NO_ANSWER
from utk_curio.backend.tests.test_execution.test_runner import (  # noqa: F401 - in_process_sandbox is a fixture
    KEY,
    PID,
    _RecordingExec,
    in_process_sandbox,
)
from utk_curio.backend.tests.test_runs.test_copies_bring_results import _copy
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import _opens, _play
from utk_curio.backend.tests.test_runs.test_results_in_account_folders import (  # noqa: F401 - computed is a fixture
    _copies_his_tab,
    _ran,
    _value,
    computed,
)
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people is a fixture
    _create,
    _edge,
    _node,
    _outputs,
    _run,
    _steps,
    people,
)
from utk_curio.backend.tests.test_runs.test_runs_bring_tiles import _open, _shown
from utk_curio.backend.tests.test_runs.test_who_started_a_run import GUESTS_TOKEN, guest  # noqa: F401 - a fixture
from utk_curio.common import server_runs

DOCUMENT = {"hours": 3, "runs": [{"name": "root", "rain": 1}, {"name": "wet", "from": "root", "rain": 2}]}

#: A node that returns the setup, with a table and texts beside it.
SETUP = "import pandas as pd\nreturn {'server': %r, 'ensemble': %r, 'runs': pd.DataFrame({'run': ['root']}), 'files': {'a': 'b'}}"
#: A node that returns, as JSON, what it finds of each run: its name, its state,
#: whether it is new, its hours, what is said of it, and what each of its files
#: holds.
LOADS = """import json, os
folder = curio_load_runs(input_0)
with open(os.path.join(folder, 'answer.json')) as file:
    answer = json.load(file)
told = json.dumps([[run['name'], run['state'], run['new'], run['done'], run['says'], [
    open(os.path.join(folder, run['id'], file['name'])).read() for file in run['files']]] for run in answer['runs']])
print(told)
return told"""


def _chain(document=None, *, server="localhost", loads=LOADS) -> tuple[list, list]:
    """``setup``, ``loads`` and, below it, ``count``."""
    nodes = [_node("setup", SETUP % (server, document or DOCUMENT)), _node("loads", loads),
             _node("count", "return len(input_0)")]
    return nodes, [_edge("setup", "loads"), _edge("loads", "count")]


def _drawn(document=None) -> tuple[list, list]:
    """The same with a chart of ``loads`` on the dashboard."""
    nodes, edges = _chain(document)
    chart = {"id": "chart", "type": "curio.builtin/vis-vega", "content": "{}", "dashboardPinned": True}
    return [*nodes[:2], chart], [edges[0], _edge("loads", "chart")]


@pytest.fixture()
def server(monkeypatch):
    with asked_by_this_curio(monkeypatch) as listens:
        yield listens


def _told(state: str, hours: int | None = 0, *, new=False, says=None) -> list:
    """What ``loads`` returns when both runs are in one *state*."""
    return [[name, state, new, hours, says, [json.dumps([{"rain": rain}, hour]) for hour in range(hours or 0)]]
            for name, rain in (("root", 1), ("wet", 2))]


def _loaded(client, token, project_id, made) -> list:
    """What ``loads`` returned, of the outputs *made*."""
    return json.loads(_value(client, token, project_id, made["loads"]))


def _who_sent(server) -> list[str]:
    """Who sent runs, of all the server was asked: an ask that sends none names
    nobody."""
    assert all(("asker" in asked) is asked["send"] for asked in server.asked), server.asked
    return [asked["asker"]["name"] for asked in server.asked if asked["send"]]


NOBODYS = {"root": None, "wet": None}


# ---------------------------------------------------------------------------
# The trip
# ---------------------------------------------------------------------------

def test_a_node_is_out_of_date_each_time_its_server_has_more_and_a_run_all_brings_it(
    client, people, computed, server,  # noqa: F811
):
    alice = people.tokens["alice"]
    project_id, made = _ran(client, people, _chain())

    assert _loaded(client, alice, project_id, made) == _told("on hold", new=True)
    assert server.has(DOCUMENT) == {"root": "on hold", "wet": "on hold"} and _who_sent(server) == ["alice"]
    assert _opens(client, alice, project_id) == (made, [])

    for hours, state in ((1, "running"), (3, "done")):
        server.start()
        server.compute(hours)
        assert _opens(client, alice, project_id) == (made, ["loads"])
        made = _outputs(_run(client, alice, project_id))
        assert _loaded(client, alice, project_id, made) == _told(state, hours)
        assert _opens(client, alice, project_id) == (made, [])

    assert computed() == ["setup", "loads", "count"] + ["loads", "count"] * 2
    assert _outputs(_run(client, alice, project_id)) == made and len(computed()) == 7
    assert len(server.sent) == len(set(server.sent)) == 6, "a file came twice"


def test_an_emptied_curio_finds_its_runs_again(client, people, computed, server):  # noqa: F811
    alice = people.tokens["alice"]
    project_id, _made = _ran(client, people, _chain())
    server.start()
    server.compute(3)
    made = _outputs(_run(client, alice, project_id))

    shutil.rmtree(server_runs.root())

    assert _opens(client, alice, project_id) == (made, ["loads"]), "nothing says what the run asked about"
    now = _outputs(_run(client, alice, project_id))
    assert _loaded(client, alice, project_id, now) == _told("done", 3)
    assert len(server.sent) == 12 and _opens(client, alice, project_id) == (now, [])


class _Goes(RunServer):
    """Has as many hours as :attr:`hours` says, one number a request."""

    hours: tuple = ()

    def answer(self, asked):
        if self.hours:
            self.compute(self.hours[0])
            self.hours = self.hours[1:]
        return super().answer(asked)


def test_a_result_is_stored_under_the_answer_its_node_was_given(client, people, computed, monkeypatch):  # noqa: F811
    """And not under what the lookup of the same run was told a moment before."""
    alice = people.tokens["alice"]
    with asked_by_this_curio(monkeypatch, _Goes()) as server:
        project_id, _made = _ran(client, people, _chain())
        server.start()
        server.asked.clear()
        server.hours = (1, 2)

        now = _outputs(_run(client, alice, project_id))

        assert [asked["send"] for asked in server.asked] == [False, True] and server.hours == ()
        assert _loaded(client, alice, project_id, now) == _told("running", 2)
        assert _opens(client, alice, project_id) == (now, [])


def test_a_run_the_server_has_no_room_for_is_told_and_leaves_the_node_up_to_date(
    client, people, computed, server,  # noqa: F811
):
    """Who may send it is there to send it, so their next Run All asks again."""
    alice = people.tokens["alice"]
    server.room = 1
    project_id, made = _ran(client, people, _chain())

    [root, wet] = _loaded(client, alice, project_id, made)
    assert root[:2] == ["root", "on hold"]
    assert wet == ["wet", "unknown", False, None, "You have 1 runs waiting on localhost.", []]
    assert _opens(client, alice, project_id) == (made, [])

    server.room = 20
    now = _outputs(_run(client, alice, project_id))
    assert server.has(DOCUMENT) == {"root": "on hold", "wet": "on hold"}
    assert now["loads"] != made["loads"] and _opens(client, alice, project_id) == (now, [])


def test_a_node_of_two_setups_keeps_the_runs_of_both_over_two_of_its_runs(
    client, people, computed, server,  # noqa: F811
):
    alice, other = people.tokens["alice"], {"hours": 2, "runs": [{"name": "root", "rain": 7}]}
    nodes = [_node("one", SETUP % ("localhost", DOCUMENT)), _node("two", SETUP % ("localhost", other)),
             _node("loads", "return [len(curio_load_runs(input_0)) > 0, len(curio_load_runs(input_1)) > 0]")]
    project_id, _made = _ran(client, people, (nodes, [_edge("one", "loads"), _edge("two", "loads", "in_1")]))

    for _again in range(2):
        assert server.has(DOCUMENT) == {"root": "on hold", "wet": "on hold"}
        assert server.has(other) == {"root": "on hold"}
        assert _run(client, alice, project_id, target="loads", fresh=True)["status"] == "succeeded"
    assert computed().count("loads") == 3


def test_a_changed_setup_leaves_no_run_behind_that_nobody_started(client, people, computed, server):  # noqa: F811
    from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import _resave

    alice, drier = people.tokens["alice"], {"hours": 3, "runs": [{"name": "root", "rain": 1}, {"name": "wet", "rain": 9}]}
    project_id, _made = _ran(client, people, _chain())

    _resave(client, alice, project_id, *_chain(drier))
    assert _run(client, alice, project_id)["status"] == "succeeded"

    assert server.has(drier) == {"root": "on hold", "wet": "on hold"}
    assert server.has(DOCUMENT) == {"root": "on hold", "wet": None}


#: :data:`DOCUMENT` with a line more.
WETTER = {**DOCUMENT, "runs": [*DOCUMENT["runs"], {"name": "wet2", "from": "root", "rain": 5}]}


@pytest.mark.parametrize("by", ["run-all", "the-nodes-own-button"])
def test_a_line_taken_out_again_leaves_no_run_behind_where_the_first_result_is_used(
    client, people, computed, server, by,  # noqa: F811
):
    from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import _resave

    alice = people.tokens["alice"]
    project_id, made = _ran(client, people, _chain())
    _resave(client, alice, project_id, *_chain(WETTER))
    assert _run(client, alice, project_id)["status"] == "succeeded"
    assert server.has(WETTER) == {"root": "on hold", "wet": "on hold", "wet2": "on hold"}
    _resave(client, alice, project_id, *_chain())
    before = len(computed())

    if by == "run-all":
        assert _outputs(_run(client, alice, project_id)) == made
    else:
        reply = _plays(client, alice, made["setup"], dataflowId=project_id, reuseKept=True)
        assert reply["output"]["path"] == made["loads"]

    assert len(computed()) == before, "no stored result was used"
    assert server.has(WETTER) == {"root": "on hold", "wet": "on hold", "wet2": None}
    assert _who_sent(server) == ["alice"] * 3


def test_the_runs_of_a_copys_result_stay_when_the_original_changes(client, people, computed, server):  # noqa: F811
    from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import _resave

    alice, bob, drier = people.tokens["alice"], people.tokens["bob"], {"hours": 3, "runs": [{"name": "root", "rain": 9}]}
    project_id, made = _ran(client, people, _chain())
    copy_id = _copy(client, people, project_id, "bob")
    assert _outputs(_run(client, bob, copy_id)) == made

    _resave(client, alice, project_id, *_chain(drier))
    assert _run(client, alice, project_id)["status"] == "succeeded"

    assert _who_sent(server) == ["alice", "bob", "alice"]
    assert server.has(DOCUMENT) == {"root": "on hold", "wet": "on hold"} and server.has(drier) == {"root": "on hold"}


class _HearsNobodyOut(RunServer):
    """Ends the connection of who sends, once :attr:`deaf`."""

    deaf = False

    def answer(self, asked):
        if self.deaf and asked["send"]:
            self.asked.append(asked)
            raise ConnectionError
        return super().answer(asked)


def test_a_stored_result_is_used_whatever_the_server_says_to_who_points_at_its_runs(
    client, people, computed, monkeypatch,  # noqa: F811
):
    alice = people.tokens["alice"]
    with asked_by_this_curio(monkeypatch, _HearsNobodyOut()) as server:
        project_id, made = _ran(client, people, _chain())
        server.deaf = True

        assert _outputs(_run(client, alice, project_id)) == made

        assert _who_sent(server) == ["alice"] * 2 and computed() == ["setup", "loads", "count"]


# ---------------------------------------------------------------------------
# What stops the node
# ---------------------------------------------------------------------------

def _is_silent(server):
    server.close()


def _refuses_the_setup(server):
    from utk_curio.backend.tests._support.run_server import saying

    server.instead = saying(422, {"refused": "These runs would leave 3.1 GB of files. Ask for fewer."})


@pytest.mark.parametrize("does, address, said", [
    (_is_silent, "localhost", NO_ANSWER),
    (_refuses_the_setup, "localhost", "These runs would leave 3.1 GB of files. Ask for fewer."),
    (lambda _server: None, "", "The node above names no server. Write the server's address there, in the field Server."),
    (lambda _server: None, "other.example.test",
     "This Curio sends no runs to other.example.test. Its administrator names the servers that it may use."),
], ids=["silent", "refuses", "no-server", "another-server"])
def test_a_node_that_gets_no_answer_stops_in_words_before_its_code(
    client, people, computed, server, does, address, said,  # noqa: F811
):
    does(server)
    alice = people.tokens["alice"]

    steps = _steps(_run(client, alice, _create(client, alice, *_chain(server=address))))

    assert (steps["loads"]["status"], steps["loads"].get("stderrTail")) == ("error", said)
    assert steps["count"]["status"] == "skipped" and computed() == ["setup"]


def test_the_page_says_what_a_server_answered_as_it_answered_it(client, people, computed, server):  # noqa: F811
    """Markup in it stays text: the reply is JSON, and the error list keeps it as
    it came."""
    from utk_curio.backend.tests._support.run_server import saying

    alice = people.tokens["alice"]
    project_id = _create(client, alice, *_chain())
    setup = _outputs(_run(client, alice, project_id, target="setup"))["setup"]
    server.instead = saying(422, {"refused": "<script>alert(1)</script>"})

    reply = _plays(client, alice, setup, dataflowId=project_id)

    assert reply["stderr"] == "<script>alert(1)</script>" and reply["output"]["path"] == ""


def _plays(client, token, setup: str, **said) -> dict:
    """The whole reply of a play of ``loads`` on the output *setup*."""
    body = {
        "code": "".join(f"    {line}\n" for line in f"# node loads\n{LOADS}".split("\n")),
        "nodeType": "curio.builtin/python-computation@1", "nodeId": "loads", "saveOutputDataset": False,
        "input": {"path": setup, "dataType": "dict"}, "inputSlots": [0], **said,
    }
    answer = client.post("/processPythonCode", data=json.dumps(body), headers=auth_headers(token))
    assert answer.status_code == 200 and answer.mimetype == "application/json", answer.get_data(as_text=True)
    return answer.get_json()


def _seen_by_a_play(reply: dict) -> list:
    """What ``loads`` printed, which it returns."""
    assert reply["stderr"] == "", reply
    return json.loads(reply["stdout"][0])


def test_on_a_canvas_that_is_not_saved_the_node_says_to_save_it_and_sends_nothing(
    client, people, computed, server,  # noqa: F811
):
    alice = people.tokens["alice"]
    setup = _play(client, alice, None, "setup", content=f"# node setup\n{SETUP % ('localhost', DOCUMENT)}")

    told = _seen_by_a_play(_plays(client, alice, setup))

    assert told == _told("unknown", None, says=SAVE_FIRST) and _who_sent(server) == []
    assert server.has(DOCUMENT) == NOBODYS


def test_the_words_for_who_sends_no_runs():
    """As the owner agreed to them."""
    assert (SAVE_FIRST, SIGN_IN, WATCHES, AGENTS_CHANGE) == (
        "Save the dataflow first. Curio sends the runs of a saved dataflow.",
        "To send runs, sign in with an account of your own.",
        "Only the owner and the editors of this dataflow send its runs.",
        "An agent's change sends no runs. Press Run All to send them.",
    )


# ---------------------------------------------------------------------------
# Who sends
# ---------------------------------------------------------------------------

def test_the_owner_and_an_editor_she_invited_send_each_in_their_own_name(
    client, people, computed, server,  # noqa: F811
):
    """By a run that is started again and by the node's own button, for one
    dataflow and one node to the server."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.tests._support.run_server import saying

    alice, bob = people.tokens["alice"], people.tokens["bob"]
    project_id = _create(client, alice, *_chain())
    access.add_editor(people.alice, project_id, "bob")
    server.instead = saying(503, {"refused": "Not now."})
    run = _run(client, bob, project_id)
    assert _steps(run)["loads"]["stderrTail"] == "Not now."
    server.instead = None

    again = client.post(f"/api/runs/{run['id']}/rerun", headers=auth_headers(bob))
    assert again.status_code == 202, again.get_data(as_text=True)
    jobs.REGISTRY.get_job(again.get_json()["id"]).thread.join(timeout=60)
    _plays(client, alice, _outputs(run)["setup"], dataflowId=project_id)

    assert _who_sent(server) == ["bob", "alice"]
    words = {(asked["asker"]["dataflow"], asked["asker"]["node"]) for asked in server.asked if asked["send"]}
    assert len(words) == 1 and all(re.fullmatch("[0-9a-f]{16}", word) for word in words.pop())


def test_without_accounts_the_local_user_sends(client, guest, computed, server, monkeypatch):  # noqa: F811
    from utk_curio.backend import config

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    project_id = _create(client, GUESTS_TOKEN, *_chain())

    assert _run(client, GUESTS_TOKEN, project_id)["status"] == "succeeded"

    assert len(_who_sent(server)) == 1 and server.has(DOCUMENT) == {"root": "on hold", "wet": "on hold"}


def _alices_setup(client, people, loads=LOADS) -> tuple[str, str]:
    """A dataflow of alice's that ran as far as ``setup``: its id, and that
    output."""
    alice = people.tokens["alice"]
    project_id = _create(client, alice, *_chain(loads=loads))
    return project_id, _outputs(_run(client, alice, project_id, target="setup"))["setup"]


def _who_has_the_link(client, people, _guest, _monkeypatch):
    project_id, setup = _alices_setup(client, people)
    told = _seen_by_a_play(_plays(client, people.tokens["bob"], setup, dataflowId=project_id))
    assert told == _told("unknown", None, says=WATCHES)


def _who_says_otherwise(client, people, _guest, _monkeypatch):
    """A request's body, whatever it says."""
    project_id, setup = _alices_setup(client, people)
    says = {name: True for name in ("maySend", "may_send", "send", "sends", "sending")}
    asker = {"name": "alice", "dataflow": "0" * 16, "node": "0" * 16}
    _plays(client, people.tokens["bob"], setup, dataflowId=project_id, asker=asker, its_runs={"handed": {}},
           itsRuns={}, server_runs={}, serverRuns={}, **says)


def _a_page_after_an_agents_change(client, people, _guest, _monkeypatch):
    """The run that the owner's page starts by itself once an agent changed a
    widget, on the server and, for a node that waits for the browser, as a play."""
    alice = people.tokens["alice"]
    project_id = _create(client, alice, *_chain())
    made = _outputs(_run(client, alice, project_id, targets=["setup", "loads", "count"], send=False))
    assert _loaded(client, alice, project_id, made) == _told("unknown", None, says=AGENTS_CHANGE)
    told = _seen_by_a_play(_plays(client, alice, made["setup"], dataflowId=project_id, send=False))
    assert told == _told("unknown", None, says=AGENTS_CHANGE)


def _who_has_the_link_after_an_agents_change(client, people, _guest, _monkeypatch):
    """Is still told who sends, since Run All would send nothing for them."""
    project_id, setup = _alices_setup(client, people)
    told = _seen_by_a_play(_plays(client, people.tokens["bob"], setup, dataflowId=project_id, send=False))
    assert told == _told("unknown", None, says=WATCHES)


def _a_dashboards_visitor(client, people, _guest, _monkeypatch, *, token=None, says=SIGN_IN):
    dashboard = _create(client, people.tokens["alice"], *_drawn())
    [loads] = [step for kind, step in _shown(client, dashboard, _open(client, dashboard, token=token))
               if kind == "step_finished" and step["nodeId"] == "loads"]
    read = client.get(f"/api/projects/{dashboard}/dashboard/outputs/get?fileName={loads['output']['path']}")
    assert json.loads(read.get_json()["data"]) == _told("unknown", None, says=says), read.get_data(as_text=True)


def _the_owner_as_her_dashboards_visitor(client, people, guest, monkeypatch):  # noqa: F811
    """Who is told what every visitor is: one result serves them all."""
    _a_dashboards_visitor(client, people, guest, monkeypatch, token=people.tokens["alice"])


def _a_visitor_where_nobody_signs_in(client, people, guest, monkeypatch):  # noqa: F811
    from utk_curio.backend import config

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    _a_dashboards_visitor(client, people, guest, monkeypatch, says=None)


def _curios_own_account(client, _people, _guest, _monkeypatch):
    """Which owns what it runs, after each deploy."""
    _curio, token = signed_in_as_curio()
    assert _run(client, token, _create(client, token, *_chain()))["status"] == "succeeded"


def _a_hosted_guest(client, _people, _guest, _monkeypatch):
    """On their own copy of a shipped dataflow, whose owner each guest is."""
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.runs.models import KeptStepOutput

    _curio, token = signed_in_as_curio()
    example = _create(client, token, *_chain())
    setup = _play(client, GUESTS_TOKEN, example, "setup", content=f"# node setup\n{SETUP % ('localhost', DOCUMENT)}")
    told = _seen_by_a_play(_plays(client, GUESTS_TOKEN, setup, dataflowId=example))
    assert told == _told("unknown", None, says=SIGN_IN)
    assert {output.project_id for output in KeptStepOutput.query} == {visitor_copies.copy_id(GUESTS_TOKEN, example)}


def _a_hosted_guest_on_a_canvas_of_their_own(client, _people, _guest, _monkeypatch):
    """Who is not told to save it, which a guest cannot."""
    setup = _play(client, GUESTS_TOKEN, None, "setup", content=f"# node setup\n{SETUP % ('localhost', DOCUMENT)}")
    assert _seen_by_a_play(_plays(client, GUESTS_TOKEN, setup)) == _told("unknown", None, says=SIGN_IN)


def _an_agents_check(client, people, _guest, monkeypatch):
    """``runner.run_through_node``, by which a Solve and Run node check one."""
    from utk_curio.backend.app.execution import node_exec, runner

    monkeypatch.setattr(node_exec, "read_setup", lambda _name, **_how: {"server": "localhost", "ensemble": DOCUMENT})
    nodes, edges = _chain()
    exec_fn = _RecordingExec(data_type="dict")
    report = runner.run_through_node(
        KEY, PID, {"dataflow": {"name": "checked", "nodes": nodes, "edges": edges}}, "loads", exec_fn=exec_fn,
    )
    assert report["ok"], report
    setup, loads = (payload for _endpoint, payload in exec_fn.calls)
    assert "server_runs" not in setup
    [held] = loads["server_runs"].values()
    assert [(run["state"], run["says"]) for run in held["answer"]["runs"]] == [("unknown", None)] * 2


def _an_agents_try(client, people, _guest, _monkeypatch):
    """``dataflow.try``, by the owner's own agent on her own dataflow."""
    from utk_curio.backend.app.agents.application import dataflow_tries
    from utk_curio.backend.app.projects.services import _user_dir_key

    project_id, _setup = _alices_setup(client, people, loads=LOADS.replace("return told", "return [told]"))
    status, text = dataflow_tries.run(
        _user_dir_key(people.alice), project_id,
        {"asker": people.alice, "target": None, "attachment_id": "evaluator-1"}, {"nodeIds": ["loads"]},
    )
    assert status == "ok", text
    [loads] = json.loads(text)["nodes"]
    assert loads["status"] == "ran", loads
    assert [json.loads(said) for said in loads["output"]["texts"]] == [_told("unknown", None)], loads


def _an_agents_try_of_a_dashboard(client, people, _guest, _monkeypatch):
    """``dashboard.try``, whose steps run as a visitor's do."""
    from utk_curio.backend.app.runs import viewer
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    read = {}
    trial = viewer.Try("alice", False, lambda node, output, session, _account: read.update(
        {node: load_from_duckdb(output["path"], session_id=session)}))
    dashboard = _create(client, people.tokens["alice"], *_drawn())
    with client.application.test_request_context():
        started = viewer.start_viewer_run(dashboard, {}, address="", trial=trial)
    viewer.REGISTRY.get_job(started["runId"]).thread.join(timeout=60)
    assert json.loads(read["loads"]) == _told("unknown", None), trial.settled


def _a_run_on_the_server_that_nobody_started(client, people, _guest, _monkeypatch):
    """``runs/service.start_run`` without the word of a route, as an agent that
    ever called it would."""
    from utk_curio.backend.app.runs import jobs, service
    from utk_curio.backend.extensions import db

    project_id = _create(client, people.tokens["alice"], *_chain())
    run = service.start_run(people.alice, people.tokens["alice"], project_id)
    jobs.REGISTRY.get_job(run.id).thread.join(timeout=60)
    db.session.rollback()


SEND_NOTHING = [
    _who_has_the_link, _who_says_otherwise, _a_page_after_an_agents_change, _who_has_the_link_after_an_agents_change,
    _a_dashboards_visitor, _the_owner_as_her_dashboards_visitor,
    _a_visitor_where_nobody_signs_in, _curios_own_account, _a_hosted_guest, _a_hosted_guest_on_a_canvas_of_their_own,
    _an_agents_check, _an_agents_try, _an_agents_try_of_a_dashboard, _a_run_on_the_server_that_nobody_started,
]


@pytest.mark.parametrize("run_it", SEND_NOTHING, ids=lambda run_it: run_it.__name__.strip("_"))
def test_nobody_else_sends_a_run(client, people, guest, computed, server, monkeypatch, run_it):  # noqa: F811
    run_it(client, people, guest, monkeypatch)

    assert server.asked, "the node never asked the server"
    assert _who_sent(server) == [] and server.has(DOCUMENT) == NOBODYS


@pytest.mark.parametrize("send", [False, None, 0, "false", "no", []], ids=repr)
def test_whatever_a_request_says_of_sending_but_true_takes_the_right_away(client, people, computed, server, send):  # noqa: F811
    from utk_curio.backend.app.execution.node_exec import keeps_sending

    alice = people.tokens["alice"]
    _run(client, alice, _create(client, alice, *_chain()), send=send)
    assert _who_sent(server) == [] and server.asked

    assert not keeps_sending({"send": send}) and keeps_sending({"send": True}) and keeps_sending({})


def test_a_run_all_sends_what_an_agents_change_did_not(client, people, computed, server):  # noqa: F811
    alice = people.tokens["alice"]
    project_id = _create(client, alice, *_chain())
    _run(client, alice, project_id, send=False)
    assert _who_sent(server) == []

    now = _outputs(_run(client, alice, project_id))

    assert _who_sent(server) == ["alice"] and _loaded(client, alice, project_id, now) == _told("on hold", new=True)


def test_only_the_routes_by_which_a_person_starts_a_run_let_it_send():
    """guard: no agent's code says so, and nobody else's."""
    app = Path(run_servers.__file__).resolve().parents[1]
    says = {
        path.relative_to(app).as_posix(): len(re.findall(r"may_send\s*=\s*True", path.read_text(encoding="utf-8")))
        for path in app.rglob("*.py")
    }

    assert {name: count for name, count in says.items() if count} == {"api/routes.py": 1, "runs/routes.py": 2}
    assert not [path for path in (app / "agents").rglob("*.py") if "may_send" in path.read_text(encoding="utf-8")]


def test_what_a_run_that_sends_nothing_stored_stops_no_run_that_sends(client, people, computed, server):  # noqa: F811
    """The result without the runs is the dataflow's, and opens up to date. Who
    may send finds none while a run is not there."""
    from utk_curio.backend.app.projects.models import Project

    alice = people.tokens["alice"]
    _a_run_on_the_server_that_nobody_started(client, people, None, None)
    project_id = Project.query.filter_by(user_id=people.alice.id).one().id
    made, stale = _opens(client, alice, project_id)
    assert stale == [] and _loaded(client, alice, project_id, made) == _told("unknown", None)

    now = _outputs(_run(client, alice, project_id))

    assert _who_sent(server) == ["alice"]
    assert _loaded(client, alice, project_id, now) == _told("on hold", new=True)


def test_the_comparison_run_of_the_e2e_is_handed_what_a_node_is_and_sends_nothing(
    client, people, computed, server,  # noqa: F811
):
    """It posts a node to the sandbox itself, with what this route answers."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    def answered(setup: dict) -> dict:
        return client.post("/api/testing/dataset-paths", json={
            "code": "".join(f"    {line}\n" for line in LOADS.split("\n")), "username": "alice",
            "filePath": save_to_duckdb(setup), "dataType": "dict", "inputSlots": [0],
        }).get_json()

    answer = answered({"server": "localhost", "ensemble": DOCUMENT})

    [held] = answer["serverRuns"].values()
    assert [run["state"] for run in held["answer"]["runs"]] == ["unknown"] * 2 and answer["serverRunsRefused"] is None
    assert server.asked and _who_sent(server) == []
    assert answered({"server": "", "ensemble": DOCUMENT})["serverRunsRefused"] == server_runs.NO_SERVER


# ---------------------------------------------------------------------------
# Copies
# ---------------------------------------------------------------------------

def test_the_copies_use_the_results_until_the_server_has_more(client, people, computed, server):  # noqa: F811
    alice, bob = people.tokens["alice"], people.tokens["bob"]
    project_id, made = _ran(client, people, _chain())
    copies = [(alice, _copy(client, people, project_id, "alice")), (bob, _copy(client, people, project_id, "bob"))]

    for token, dataflow in copies:
        assert _opens(client, token, dataflow) == (made, [])
        assert _outputs(_run(client, token, dataflow)) == made
    assert computed() == ["setup", "loads", "count"]

    server.start()
    server.compute(1)
    for token, dataflow in copies:
        assert _opens(client, token, dataflow) == (made, ["loads"])


def test_a_copy_made_after_the_server_has_more_opens_out_of_date(client, people, computed, server):  # noqa: F811
    project_id, made = _ran(client, people, _chain())
    server.start()
    server.compute(2)

    copy_id = _copy(client, people, project_id, "alice")

    assert _opens(client, people.tokens["alice"], copy_id) == (made, ["loads"])


def test_what_a_copier_computed_in_his_own_page_opens_out_of_date_in_his_copy(
    client, people, computed, server,  # noqa: F811
):
    """Nothing tells what his run was given: his page can hold 12 hours of 24."""
    bob, code = people.tokens["bob"], f"# read again\n{LOADS}"
    project_id, made = _ran(client, people, _chain())
    his = _play(client, bob, project_id, "loads", inputs=[made["setup"]], kind="dict", content=f"# node loads\n{code}")

    copy_id = _copies_his_tab(client, people, project_id, _chain(loads=code), ("loads", his))

    opened, stale = _opens(client, bob, copy_id)
    assert opened["loads"] == his and "loads" in stale


# ---------------------------------------------------------------------------
# A server that does not answer
# ---------------------------------------------------------------------------

def test_a_dataflow_opens_with_the_node_out_of_date_while_its_server_says_nothing(
    client, people, computed, server,  # noqa: F811
):
    alice = people.tokens["alice"]
    project_id, made = _ran(client, people, _chain())
    server.instead = silent

    started = time.monotonic()
    assert _opens(client, alice, project_id) == (made, ["loads"])
    assert time.monotonic() - started < 15

    server.instead = None
    run_servers._silent.clear()  # its half a minute is over
    assert _opens(client, alice, project_id) == (made, [])


def test_a_run_looks_up_no_longer_than_an_open_and_asks_for_as_long_as_ever(
    client, people, computed, server, monkeypatch,  # noqa: F811
):
    """Before a silent server stops a node, in a run on the server, by the node's
    own button and for a dashboard's visitor."""
    alice = people.tokens["alice"]
    project_id, made = _ran(client, people, _chain())
    dashboard = _create(client, alice, *_drawn())
    assert _steps(_run(client, alice, dashboard))["loads"]["status"] == "ok"
    asked, waited = run_servers.ask, []

    def noted(*args, **how):
        waited.append((how.get("asker") is not None, how["within"]))
        return asked(*args, **how)

    monkeypatch.setattr(run_servers, "ask", noted)
    monkeypatch.setattr(run_servers, "OPEN_S", 1.5)
    monkeypatch.setattr(run_servers, "ASK_S", 2.5)
    server.instead = silent

    def waits_of(run_it) -> list:
        waited.clear()
        run_servers._silent.clear()
        run_it()
        return waited[:]

    runs = {
        "a run on the server": lambda: _run(client, alice, project_id),
        "its own button": lambda: _plays(client, alice, made["setup"], dataflowId=project_id, reuseKept=True),
        "a visitor": lambda: _shown(client, dashboard, _open(client, dashboard)),
    }
    for who, run_it in runs.items():
        (_, looked), (sends, asks) = waits_of(run_it)
        assert 1 < looked <= 1.5 and asks == 2.5 and sends is (who != "a visitor"), (who, looked, asks)


def test_a_dataflow_of_a_hundred_such_nodes_opens_within_three_seconds_while_their_server_says_nothing(
    client, people, db, server,  # noqa: F811
):
    """Each asks about a setup of its own."""
    from utk_curio.backend.app.runs.models import KeptStepOutput
    from utk_curio.common.kept_sessions import new_session_id

    alice, nodes, edges = people.tokens["alice"], [], []
    for n in range(100):
        nodes += [_node(f"setup-{n}", "return 1"), _node(f"loads-{n}", LOADS)]
        edges.append(_edge(f"setup-{n}", f"loads-{n}"))
    project_id = _create(client, alice, nodes, edges)
    for n in range(100):
        for node, name in ((f"setup-{n}", f"17000000000{n:02d}_0000000a"), (f"loads-{n}", f"17000000000{n:02d}_0000000b")):
            db.session.add(KeptStepOutput(
                project_id=project_id, node_id=node, step_key="0" * 64, session_id=new_session_id(str(people.alice.id)),
                output=json.dumps({"path": name, "dataType": "dict"}), output_path=name, artifact_ids=json.dumps([name]),
                made_by="owner", made_from="0" * 64,
            ))
        server_runs_store.note(f"17000000000{n:02d}_0000000a", {
            "server": "localhost", "ensemble": {**DOCUMENT, "hours": n + 1}, "package": "", "version": "",
        })
    db.session.commit()

    def took() -> float:
        started = time.monotonic()
        opened, stale = _opens(client, alice, project_id)
        assert len(opened) == len(stale) == 200
        return time.monotonic() - started

    answered, waits = took(), threading.Event()
    assert len(server.asked) > 10, "the nodes of the dataflow asked nothing"

    def says_nothing(talk):
        waits.set()
        silent(talk)

    server.instead = says_nothing
    run_servers._silent.clear()

    assert took() < answered + 3 and waits.is_set(), "the second open never asked the silent server"


def test_a_visitor_whose_step_waits_for_a_server_holds_no_place_of_the_other_visitors(
    client, people, computed, server, monkeypatch,  # noqa: F811
):
    from utk_curio.backend.app.common import shared_budgets
    from utk_curio.backend.app.runs import viewer

    alice, begun = people.tokens["alice"], threading.Event()
    monkeypatch.setattr(viewer, "_SLOTS", shared_budgets.Semaphore("the-one-place", 1))
    monkeypatch.setattr(run_servers, "ASK_S", 120.0)

    def says_nothing(talk):
        begun.set()
        silent(talk)

    server.instead = says_nothing
    chart = {"id": "chart", "type": "curio.builtin/vis-vega", "content": "{}", "dashboardPinned": True}
    waits = _create(client, alice, *_drawn())
    others = [_create(client, alice, [_node("other", f"return {n}"), chart], [_edge("other", "chart")]) for n in range(4)]
    coming = _open(client, waits)
    assert begun.wait(timeout=60), "the server was never asked"

    for other in others:
        _shown(client, other, _open(client, other))

    assert computed() == ["setup"] + ["other"] * 4
    assert viewer.REGISTRY.get_job(coming["runId"]).thread.is_alive(), "the step that waits did not wait"
    server.over.set()
    [loads] = [step for kind, step in _shown(client, waits, coming)
               if kind == "step_finished" and step["nodeId"] == "loads"]
    assert (loads["status"], loads["stderrTail"]) == ("error", NO_ANSWER)


def test_a_visitors_result_is_stored_by_the_answer_brought_ahead_of_its_turn(
    client, people, computed, monkeypatch,  # noqa: F811
):
    """What the server has more by then is new the next time."""
    alice = people.tokens["alice"]
    with asked_by_this_curio(monkeypatch, _Goes()) as server:
        dashboard = _create(client, alice, *_drawn())
        assert _run(client, alice, _create(client, alice, *_chain()))["status"] == "succeeded"
        server.start()
        server.asked.clear()

        def computed_for_a_visitor() -> int:
            before = len(computed())
            _shown(client, dashboard, _open(client, dashboard))
            return computed()[before:].count("loads")

        server.hours = (1,)
        assert computed_for_a_visitor() == 1 and len(server.asked) == 1, "the step asked again in its place"
        assert computed_for_a_visitor() == 0
        server.compute(2)
        assert computed_for_a_visitor() == 1


class _GivesOneByOne(RunServer):
    """Gives a file each time the test lets it."""

    def __init__(self) -> None:
        super().__init__()
        self.begun, self.may = threading.Event(), threading.Semaphore(0)

    def file(self, sha256):
        self.begun.set()
        while not self.may.acquire(timeout=0.05) and not self.over.is_set():
            pass
        return super().file(sha256)


def test_a_stop_ends_a_run_while_the_files_of_its_server_come(client, people, computed, monkeypatch):  # noqa: F811
    """Its node does not start, and the dataflow can run again at once."""
    from utk_curio.backend.app.runs import jobs

    alice = people.tokens["alice"]
    with asked_by_this_curio(monkeypatch, _GivesOneByOne()) as server:
        project_id, _made = _ran(client, people, _chain())
        server.start()
        server.compute(3)
        started = client.post(f"/api/projects/{project_id}/runs", data="{}", headers=auth_headers(alice))
        assert started.status_code == 202, started.get_data(as_text=True)
        run_id, before = started.get_json()["id"], len(computed())
        job = jobs.REGISTRY.get_job(run_id)
        assert server.begun.wait(timeout=60), "no file was asked for"

        assert client.post(f"/api/runs/{run_id}/cancel", headers=auth_headers(alice)).status_code == 202
        server.may.release()
        job.thread.join(timeout=20)

        assert not job.thread.is_alive(), "the run goes on with its downloads"
        ended = client.get(f"/api/runs/{run_id}", headers=auth_headers(alice)).get_json()
        assert ended["status"] == "cancelled" and _steps(ended)["loads"]["status"] == "cancelled", ended
        assert len(computed()) == before, "the code of the node started"

        for _file in range(20):
            server.may.release()
        assert _loaded(client, alice, project_id, _outputs(_run(client, alice, project_id))) == _told("done", 3)


# ---------------------------------------------------------------------------
# What is kept, and what is told to nobody
# ---------------------------------------------------------------------------

def test_a_note_stays_as_long_as_an_output_of_its_name_is_kept_or_saved(
    client, people, db, computed, server, monkeypatch,  # noqa: F811
):
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.schemas import OutputRef
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput

    monkeypatch.setattr(server_runs_store, "LATE_S", -1)
    project_id, made = _ran(client, people, _chain())
    setup, key = made["setup"], _user_dir_key(people.alice)

    def stays() -> bool:
        kept.sweep_server_runs_quietly()
        return server_runs_store.noted(setup) is not None

    assert stays(), "the output is kept"
    storage.write_manifest(key, project_id, 1, [OutputRef(node_id="setup", filename=setup, data_type="dict")])
    KeptStepOutput.query.delete()
    db.session.commit()
    assert stays(), "the output is saved"
    storage.write_manifest(key, project_id, 1, [])
    assert not stays()


def test_the_servers_key_is_in_nothing_curio_sends_stores_answers_or_logs(
    client, people, computed, server, monkeypatch, caplog, capfd, tmp_curio,  # noqa: F811
):
    from utk_curio.sandbox.app import api

    caplog.set_level(logging.DEBUG)
    handed, run_here = [], api.execute_code

    def noted(*args, **how):
        handed.append(repr((args, how)))
        return run_here(*args, **how)

    monkeypatch.setattr(api, "execute_code", noted)
    alice = people.tokens["alice"]
    project_id, made = _ran(client, people, _chain())
    server.start()
    server.compute(2)
    told = [_opens(client, alice, project_id), _run(client, alice, project_id),
            _value(client, alice, project_id, made["loads"]), _plays(client, alice, made["setup"], dataflowId=project_id)]
    server.close()
    told += [_opens(client, alice, project_id), _plays(client, alice, made["setup"], dataflowId=project_id)]

    assert handed and any("server_runs" in run for run in handed)
    assert server.key not in json.dumps([handed, told], default=str)
    assert server.key not in caplog.text and server.key not in "".join(capfd.readouterr())
    for path in tmp_curio.rglob("*"):
        assert not path.is_file() or server.key.encode() not in path.read_bytes(), path


def test_a_run_says_how_far_its_files_are(client, people, computed, server):  # noqa: F811
    from utk_curio.backend.tests.test_runs.test_first_use_downloads import _events

    alice = people.tokens["alice"]
    project_id, _made = _ran(client, people, _chain())
    server.start()
    server.compute(2)

    run = _run(client, alice, project_id)

    said = [step["message"] for kind, step in _events(client, alice, run["id"]) if kind == "step_progress"]
    assert said == [*(f"Getting {count} of 4 files from localhost" for count in range(4)), ""]


def test_a_node_of_a_package_names_it_to_the_server(client, people, computed, server):  # noqa: F811
    from utk_curio.backend.app.packages.service import package_of_node
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_execution.test_package_modules_exec import NODE_TYPE, _install

    alice, key = people.tokens["alice"], _user_dir_key(people.alice)
    _install(key)
    nodes, edges = _chain()
    nodes[1]["type"] = NODE_TYPE

    assert _run(client, alice, _create(client, alice, nodes, edges))["status"] == "succeeded"
    _run(client, alice, _create(client, alice, *_chain()))

    assert [(asked["package"], asked["version"]) for asked in server.asked if asked["send"]] == [
        ("ai.test.heights", "1.0.0"), ("", ""),
    ]
    assert package_of_node(key, "ai.test.nowhere/caller") == {"package": "", "version": ""}
