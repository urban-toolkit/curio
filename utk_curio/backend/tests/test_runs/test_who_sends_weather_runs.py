"""Who sends the runs of a WRF Settings node to its server, with both nodes of
``curio.weather-simulations@1`` as they ship.

alice's dataflow has WRF Settings, whose document names a server, and WRF Runs
below it. Somebody else opens it by its link and plays both nodes in a tab of
their own: bob, signed in with an account of his own, and a hosted guest. The
server gets nothing from either, and WRF Runs tells each of them who sends its
runs. Once alice sent them, each sees how far they are. Whoever lacks the package
is told that the node needs it, and the server is not even asked.

What any package's node asks a server is in ``test_servers_runs.py``, whose
server and sandbox these are.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.execution.code_references import resolve_references
from utk_curio.backend.app.execution.document_call import as_call
from utk_curio.backend.app.execution.node_exec import SIGN_IN, WATCHES
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_execution.test_runner import in_process_sandbox  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_packages.test_weather_simulations_package import (
    PACKAGE,
    TAKES,
    _storm,
    _template,
    _widgets,
)
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import _as_a_play_posts, _create
from utk_curio.backend.tests.test_runs.test_results_in_account_folders import computed  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people is a fixture
    _edge,
    _run,
    _steps,
    people,
)
from utk_curio.backend.tests.test_runs.test_servers_runs import _who_sent, server  # noqa: F401 - server is a fixture
from utk_curio.backend.tests.test_runs.test_who_started_a_run import GUESTS_TOKEN, guest  # noqa: F401 - a fixture

SETTINGS, RUNS = "curio.weather-simulations/wrf-settings", "curio.weather-simulations/wrf-runs"
#: An ensemble of two runs, and its server.
DOCUMENT = json.dumps({"server": "localhost", **_storm()})
#: The code of a new WRF Runs node.
LOADS = (PACKAGE / _template("wrf-runs")["source"]).read_text(encoding="utf-8")


def _holds_the_package(user) -> None:
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.projects.services import _user_dir_key

    install_package_from_directory(_user_dir_key(user), PACKAGE)


def _alices(client, people) -> str:  # noqa: F811
    """Her dataflow, which nothing of ran yet: its id."""
    _holds_the_package(people.alice)
    nodes = [
        {"id": "settings", "type": SETTINGS, "content": DOCUMENT},
        {"id": "runs", "type": RUNS, "content": LOADS, "metadata": {"widgets": _widgets("wrf-runs")}},
    ]
    return _create(client, people.tokens["alice"], nodes, [_edge("settings", "runs")], packages=[PACKAGE.name])


def _in_their_tab(client, token: str, project_id: str) -> dict:
    """The whole reply to WRF Runs, once the same tab played WRF Settings above
    it, each with the code its page sends."""
    def play(node: str, node_type: str, code: str, **above) -> dict:
        answer = client.post("/processPythonCode", headers=auth_headers(token), data=json.dumps({
            "code": _as_a_play_posts(code), "nodeType": f"{node_type}@1", "nodeId": node, "dataflowId": project_id,
            "saveOutputDataset": False, "input": "", **above,
        }))
        assert answer.status_code == 200, answer.get_data(as_text=True)
        return answer.get_json()

    setup = play("settings", SETTINGS, as_call(DOCUMENT, TAKES)[0])
    assert setup["output"]["path"], setup
    code, problems = resolve_references(LOADS, _widgets("wrf-runs"), "python", [{"slot": 0}])
    assert problems == [], problems
    return play("runs", RUNS, code, input=setup["output"], inputSlots=[0])


def _printed(reply: dict) -> str:
    assert reply["stderr"] == "" and not reply.get("missingModule"), reply
    return "\n".join(reply["stdout"])


@pytest.fixture(params=["bob", "a-hosted-guest"])
def other(request, people, guest):  # noqa: F811
    """Somebody who has the link alone: their account, their sign-in, what they
    are told of who sends, and where they get a package they lack."""
    if request.param == "bob":
        return people.bob, people.tokens["bob"], WATCHES, "catalog"
    return guest, GUESTS_TOKEN, SIGN_IN, "guest"


def test_who_opens_it_by_its_link_sends_nothing_and_is_told_who_does(
    client, people, computed, server, other,  # noqa: F811
):
    account, token, who_sends, _source = other
    project_id = _alices(client, people)
    _holds_the_package(account)

    told = _printed(_in_their_tab(client, token, project_id))

    assert told == f"2 runs are not on localhost. {who_sends}"
    assert server.asked and _who_sent(server) == [] and server.every_run() == []

    hers = _steps(_run(client, people.tokens["alice"], project_id))["runs"]
    assert hers["stdoutTail"].strip() == "2 runs are new on localhost, and on hold there: root, wsm6.", hers
    told = _printed(_in_their_tab(client, token, project_id))
    assert told == "Nothing was restarted on localhost: 2 runs are on hold."
    assert _who_sent(server) == ["alice"] and [run["name"] for run in server.every_run()] == ["root", "wsm6"]


def test_without_the_package_it_is_what_they_are_told_to_get(client, people, computed, server, other):  # noqa: F811
    """alice ran WRF Settings alone, whose result they see."""
    _account, token, _who_sends, source = other
    project_id = _alices(client, people)
    assert _steps(_run(client, people.tokens["alice"], project_id, target="settings"))["settings"]["status"] == "ok"

    needed = _in_their_tab(client, token, project_id)["missingModule"]

    assert (needed["reason"], needed["why"], needed["from"]) == ("package-needed", "no-result", source), needed
    assert needed["package"] == {"id": "curio.weather-simulations", "kind": "node", "name": "Weather Simulations"}
    assert server.asked == []
