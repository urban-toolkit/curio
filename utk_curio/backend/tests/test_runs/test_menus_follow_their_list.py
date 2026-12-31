"""A menu whose choices another node hands on (``options.choicesFrom``), in the
runs on the server, the owner's and a dashboard visitor's: a run looks the pick
up in the list it made, before the node's code runs, and nothing else reads that
list.

boroughs hands on two names. blocks has a menu of them and hands on the blocks
of the one picked, block has a menu of those and writes its pick in a comment, a
text and a value, and report reads what block makes. On a dashboard the two menus
are on their tiles, and a chart below block draws what it makes: a visitor's run
goes up to the nodes that feed a tile. The sandbox is its own routes in this
process (``_support/sandbox_reads.py``), so each list is what its node returned.
What the resolvers make of a list is in ``codeReferences.cases.json``.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.execution.node_exec import INPUT_VALUE_MAX_BYTES
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_execution.test_runner import in_process_sandbox  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_runs.test_copies_bring_results import _copy
from utk_curio.backend.tests.test_runs.test_dashboard_viewer_runs import AUTARK, COMPUTE, TOKEN_HEADER, _events, _keep_step
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import _opens, _play
from utk_curio.backend.tests.test_runs.test_results_in_account_folders import _copies_his_tab, _ran, _value
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people is a fixture
    NODE_MARK,
    _create,
    _edge,
    _node,
    _outputs,
    _resave,
    _run,
    _steps,
    people,
)

BLOCKS = {"Bronx": ["12", "174"], "Queens": ["7"]}
GONE = 'Block: "174" is not in the list of Blocks now. Pick another.'


def _menu(name: str, pick: str) -> dict:
    """The widgets of a node with one menu, of the list on its first circle."""
    return {"widgets": [{"name": name, "type": "choice", "label": name.title(), "default": "", "value": pick,
                         "options": {"choicesFrom": "input_0"}}]}


def _block(pick: str) -> dict:
    code = "# of [!! block !!]\ntitle = 'Block [!! block !!]'\nreturn [title, [!! block !!]]"
    return _node("block", code, title="Block", dashboardPinned=True, metadata=_menu("block", pick))


def _dataflow(borough="Bronx", block="174") -> tuple[list, list]:
    nodes = [
        _node("boroughs", f"return {list(BLOCKS)!r}", title="Boroughs"),
        _node("blocks", f"return {BLOCKS!r}[[!! borough !!]]", title="Blocks", dashboardPinned=True,
              metadata=_menu("borough", borough)),
        _block(block),
        _node("report", "return input_0[0]", title="Report"),
    ]
    return nodes, [_edge("boroughs", "blocks"), _edge("blocks", "block"), _edge("block", "report")]


#: The tile that draws what block makes.
CHART = {"id": "chart", "type": "curio.builtin/vis-vega", "content": "{}", "dashboardPinned": True}


def _dashboard() -> tuple[list, list]:
    nodes, edges = _dataflow()
    return [*nodes, CHART], [*edges, _edge("block", "chart")]


@pytest.fixture()
def sandbox(in_process_sandbox, monkeypatch):  # noqa: F811 - the fixture above
    """Every request the backend sent the sandbox, in order."""
    from utk_curio.backend import config
    from utk_curio.backend.app.runs import jobs, viewer
    from utk_curio.backend.tests._support import sandbox_reads

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    viewer.reset()
    jobs.REGISTRY.reset()
    yield sandbox_reads.every_call_answered_here(monkeypatch)
    jobs.REGISTRY.reset()


def _codes(sandbox) -> list[str]:
    """The code of each node the sandbox ran, in order."""
    return [call.body["code"] for call in list(sandbox) if call.path in ("/exec", "/execJs")]


def _nodes_run(sandbox) -> list[str]:
    return [NODE_MARK.search(code).group(1) for code in _codes(sandbox)]


def _start(client, project_id, values, *, token=None, **more):
    headers = {"Content-Type": "application/json", **({TOKEN_HEADER: token} if token else {})}
    return client.post(f"/api/projects/{project_id}/dashboard/runs", data=json.dumps({"values": values, **more}),
                       headers=headers)


def _visited(client, project_id, values, **more) -> tuple[dict, dict]:
    """A visitor's run with *values*, to its end: what its start answered, and
    ``{node: how its step ended}``."""
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.extensions import db

    resp = _start(client, project_id, values, **more)
    assert resp.status_code == 202, resp.get_data(as_text=True)
    started = resp.get_json()
    viewer.REGISTRY.get_job(started["runId"]).thread.join(timeout=60)
    db.session.rollback()
    events = _events(client, project_id, started["runId"], started["token"])
    return started, {step["nodeId"]: step for kind, step in events if kind == "step_finished"}


def _ended(steps: dict) -> dict:
    return {node: step["status"] for node, step in steps.items()}


def _plain(answered):
    """The value a page reads in what a read of an output answered."""
    from utk_curio.backend.app.execution.node_exec import plain_value

    return plain_value(answered.get_json())


def _drawn(client, project_id, step: dict, token=None):
    """The value of the output *step* made, as the dashboard's page reads it."""
    read = client.get(f"/api/projects/{project_id}/dashboard/outputs/get-preview", query_string={
        "fileName": step["output"]["path"]}, headers={TOKEN_HEADER: token} if token else {})
    assert read.status_code == 200, read.get_data(as_text=True)
    return _plain(read)


def test_a_pick_that_is_gone_stops_its_node_and_the_old_list_brings_its_result_back(client, people, sandbox):
    alice = people.tokens["alice"]
    project_id, made = _ran(client, people, _dataflow())
    assert _value(client, alice, project_id, made["report"]) == "Block 174"
    assert _nodes_run(sandbox) == ["boroughs", "blocks", "block", "report"]

    _resave(client, alice, project_id, *_dataflow("Queens"))
    gone = _steps(_run(client, alice, project_id))

    assert _ended(gone) == {"boroughs": "ok", "blocks": "ok", "block": "error", "report": "skipped"}
    assert gone["block"]["stderrTail"] == GONE
    assert '"Block", failed' in gone["report"]["skipReason"]
    assert _nodes_run(sandbox)[4:] == ["blocks"], "the node whose pick is gone ran"

    _resave(client, alice, project_id, *_dataflow())
    assert _outputs(_run(client, alice, project_id)) == made
    assert _nodes_run(sandbox)[5:] == [], "the picks used before were computed again"


def test_a_dataflow_opens_with_its_results_and_no_list_is_read_for_it(client, people, sandbox):
    alice = people.tokens["alice"]
    project_id, made = _ran(client, people, _dataflow())
    del sandbox[:]

    assert _opens(client, alice, project_id) == (made, [])
    _resave(client, alice, project_id, *_dataflow(block="12"))
    assert _opens(client, alice, project_id) == (made, ["block"])

    assert [call.path for call in sandbox if call.path in ("/get", "/get-preview", "/exec")] == []


@pytest.mark.parametrize("by", ["alice", "bob"], ids=["duplicate", "another-accounts-copy"])
def test_a_copy_opens_with_the_results_and_its_run_computes_none(client, people, sandbox, by):
    project_id, made = _ran(client, people, _dataflow())
    ran = _nodes_run(sandbox)

    copy_id = _copy(client, people, project_id, by)

    assert _opens(client, people.tokens[by], copy_id) == (made, [])
    assert _outputs(_run(client, people.tokens[by], copy_id)) == made
    assert _nodes_run(sandbox) == ran, "the copy's Run All computed a node"


def test_what_other_picks_made_in_bobs_tab_comes_with_his_copy(client, people, sandbox):
    """bob, who has only the link, picked Queens in his tab, then block 7, which
    alice's list lacks, as his lacks the block she saved."""
    bob = people.tokens["bob"]
    project_id, made = _ran(client, people, _dataflow())
    his = {"blocks": _play(client, bob, project_id, "blocks", inputs=[made["boroughs"]], kind="list",
                           content=f'# node blocks\nreturn {BLOCKS!r}["Queens"]')}
    his["block"] = _play(client, bob, project_id, "block", inputs=[his["blocks"]], kind="list",
                         content="# node block\n# of 7\ntitle = 'Block 7'\nreturn [title, \"7\"]")
    ran = _nodes_run(sandbox)

    copy_id = _copies_his_tab(client, people, project_id, _dataflow("Queens", "7"), *his.items())

    assert _opens(client, bob, copy_id) == ({**made, **his}, ["report"])
    now = _outputs(_run(client, bob, copy_id))
    assert _nodes_run(sandbox)[len(ran):] == ["report"]
    assert _value(client, bob, copy_id, now["report"]) == "Block 7"


def test_a_page_is_sent_every_text_of_a_long_list(client, people, sandbox):
    """A preview holds the first 100 rows of a table: a menu's list is no table."""
    lots, alice = [f"lot {n}" for n in range(150)], people.tokens["alice"]
    project_id, made = _ran(client, people, ([_node("lots", f"return {lots!r}")], []))

    read = client.get(f"/api/projects/{project_id}/outputs/get-preview", query_string={"fileName": made["lots"]},
                      headers=auth_headers(alice))

    assert read.status_code == 200, read.get_data(as_text=True)
    assert _plain(read) == lots


def test_a_list_beside_a_large_table_of_one_dict_is_read_without_the_tables_rows(client, people, sandbox):
    """The table under another key is twice as large as what a run may read for a menu, at 25 bytes a row. The node's own
    code gets all of it."""
    rows = 2 * INPUT_VALUE_MAX_BYTES // 25
    city = (f'import pandas as pd\nlots = pd.DataFrame({{"lot": [f"lot {{n:06d}} of the city" for n in range({rows})]}})\n'
            'return {"names": ["Bronx", "Queens"], "lots": lots}')
    menu = _menu("borough", "Queens")
    menu["widgets"][0]["options"]["choicesFrom"] = "input_0.names"
    picked = _node("picked", 'return ", ".join([[!! borough !!], f"{len(input_0[\'lots\']):,} lots"])', title="Picked", metadata=menu)

    project_id, made = _ran(client, people, ([_node("city", city), picked], [_edge("city", "picked")]))

    assert _value(client, people.tokens["alice"], project_id, made["picked"]) == f"Queens, {rows:,} lots"


def test_a_visitor_changes_the_first_menu_and_then_the_second(client, people, sandbox):
    """The first change is not refused for the second menu's old pick: its own
    node runs, and the one below says what to pick."""
    project_id, _made = _ran(client, people, _dashboard())
    ran, queens = _nodes_run(sandbox), {"blocks": {"borough": "Queens"}}

    _started, first = _visited(client, project_id, queens)

    assert _ended(first) == {"blocks": "ok", "block": "error"}
    assert first["block"]["stderrTail"] == GONE
    assert _drawn(client, project_id, first["blocks"]) == ["7"]

    _started, then = _visited(client, project_id, {**queens, "block": {"block": "7"}})

    assert _ended(then) == {"blocks": "ok", "block": "ok"}
    assert _drawn(client, project_id, then["block"]) == ["Block 7", "7"]
    assert _nodes_run(sandbox)[len(ran):] == ["blocks", "block"], "a list made before was made again"


#: What someone sends in place of a pick, by hand: code, a reference and a way
#: out of a text, a pick of another list, and one with a space after it.
BY_HAND = ["7')\nimport os\n('", "[!! block !!]", "' + open('/etc/passwd').read() + '", "7", "174 "]


@pytest.mark.parametrize("sent", BY_HAND)
def test_a_text_a_visitor_sends_by_hand_is_in_no_code_unless_the_list_has_it(client, people, sandbox, sent):
    project_id, _made = _ran(client, people, _dashboard())
    del sandbox[:]

    _started, ended = _visited(client, project_id, {"block": {"block": sent}})

    assert _ended(ended) == {"block": "error"}
    assert ended["block"]["stderrTail"] == f"Block: {json.dumps(sent)} is not in the list of Blocks now. Pick another."
    assert _codes(sandbox) == [], "a text that is not in the list reached the sandbox"


@pytest.mark.parametrize("sent", ["7" * 1001, 7, ["7"], None], ids=["too-long", "a-number", "a-list", "nothing"])
def test_a_visitors_pick_is_a_short_text(client, people, sandbox, sent):
    project_id, _made = _ran(client, people, _dashboard())

    refused = _start(client, project_id, {"block": {"block": sent}})

    assert (refused.status_code, refused.get_json()["problems"]) == (422, ["Block: Pick one of the choices."])


def test_a_dashboards_page_holds_the_list_of_each_menu_on_it(client, people, sandbox):
    """A page served with its data asks the backend for none of them."""
    from utk_curio.backend.app.execution.node_exec import plain_value

    project_id, made = _ran(client, people, _dashboard())

    page = client.get(f"/api/projects/{project_id}/dashboard").get_json()

    lists = {node: plain_value(page["outputs"][made[node]]) for node in ("boroughs", "blocks")}
    assert lists == {"boroughs": list(BLOCKS), "blocks": BLOCKS["Bronx"]}


#: One place, as an Autark node hands a layer on.
PLACE = {"dataType": "geodataframe", "layerName": "grid", "data": {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"count": 1}, "geometry": {"type": "Point", "coordinates": [-87.6, 41.9]}},
]}}


@pytest.mark.parametrize("pick", ["174", "7"], ids=["the-saved-one", "another"])
def test_below_what_the_visitors_browser_made_only_the_saved_pick_runs(client, people, sandbox, pick):
    """names reads what the page sends of the step only a browser runs, so the
    page could write its list: it vouches for no text of the visitor's."""
    size = {"widgets": [{"name": "n", "type": "number", "default": 1}]}
    nodes = [
        _node("grid", "return [!! n !!]", dashboardPinned=True, metadata=size),
        {"id": "gpu", "type": AUTARK, "content": COMPUTE},
        _node("names", "return ['174', '7'] if len(input_0) else []", title="Names"),
        _block("174"),
        CHART,
    ]
    edges = [_edge("grid", "gpu"), _edge("gpu", "names"), _edge("names", "block"), _edge("block", "chart")]
    project_id = _create(client, people.tokens["alice"], nodes, edges)
    values = {"grid": {"n": 2}, "block": {"block": pick}}
    first, waiting = _visited(client, project_id, values)
    assert _ended(waiting) == {"grid": "ok", "gpu": "browser", "names": "waiting", "block": "waiting"}
    sent = _keep_step(client, project_id, first["runId"], first["token"], value=PLACE)
    assert sent.status_code == 200, sent.get_data(as_text=True)

    page = {"gpu": sent.get_json()["output"]["path"]}
    _started, ended = _visited(client, project_id, values, token=first["token"], browserOutputs=page)

    assert ended["names"]["status"] == "ok", ended
    if pick == "174":
        assert ended["block"]["status"] == "ok", ended["block"]
        assert _drawn(client, project_id, ended["block"], first["token"]) == ["Block 174", "174"]
    else:
        assert (ended["block"]["status"], ended["block"]["stderrTail"]) == ("error", (
            "input_0 could not be read for the choices of a menu: this browser made them, "
            "so only the value saved with the dashboard runs here"
        ))
        assert "block" not in _nodes_run(sandbox)
