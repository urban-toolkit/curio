"""A hosted guest's own copy of one of Curio's dataflows shows Curio's stored
results, where they are, for each node the guest has not changed, and the
guest's runs use them (``kept.shown_entry``, ``reopen._Under``,
``node_exec._shown_by_link``).

- A guest who only presses Run All computes nothing and makes no copy, also
  once the folder every account's results used to share is gone. A step only a
  browser runs, whose rows are the ones Curio's browser made, is one of them.
- A node the guest changed shows Curio's result out of date until they run it,
  computes on Curio's results whatever their kind, and is kept in the guests'
  account for 7 days. Curio's stay as they were, and another guest sees them
  alone.
- What the guest computed again shows over Curio's.
- What a saved key of Curio's account made is no guest's to see or to use.
- Their dashboard, their agents and their Data Catalog read them too.

The kinds of result are ``test_results_in_account_folders.py``'s, on the
sandbox's own routes. The finer rules run on the fake sandbox of
``test_run_all_reuses_kept.py``."""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.tests._support.curio_account import (
    curios_key,
    guest_writes,
    hosted_guests,
    signed_in_as_curio,
)
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_datasets.test_derived_files_per_run import survey  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_execution.test_runner import in_process_sandbox  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import (
    AROUND,
    PASSES,
    _drew,
    _gpu,
    _opens,
    _play,
    _swept_later,
)
from utk_curio.backend.tests.test_runs.test_results_in_account_folders import (  # noqa: F401 - computed and every_kind
    LOOKS_AGAIN,
    SEEN,
    _lose_the_common_store,
    _value,
    computed,
    every_kind,
)
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - sandbox is a fixture
    AUTARK,
    CHAIN,
    JS,
    ROADS,
    _chain,
    _create,
    _edge,
    _kept,
    _load,
    _node,
    _outputs,
    _run,
    sandbox,
)

VISITOR_A, VISITOR_B = "in-place-visitor-a", "in-place-visitor-b"


@pytest.fixture()
def hosted(db, monkeypatch) -> str:
    """A Curio started with ``--deploy``, with two hosted guests signed in to
    it: a sign-in of Curio's own account."""
    from utk_curio.backend import config

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    hosted_guests(VISITOR_A, VISITOR_B)
    _account, token = signed_in_as_curio()
    return token


def _curio_ran(client, token, spec) -> tuple[str, dict]:
    """A dataflow of Curio's, *spec*, that Curio's account ran: its id and
    ``{node: its output}``."""
    project_id = _create(client, token, *spec)
    run = _run(client, token, project_id)
    assert run["status"] == "succeeded", run
    return project_id, _outputs(run)


@pytest.fixture()
def curios(client, hosted, computed, every_kind):  # noqa: F811 - the fixtures above
    """One with a node of each kind of result, and one that reads them all."""
    return _curio_ran(client, hosted, every_kind())


@pytest.fixture()
def chain(client, hosted, sandbox):  # noqa: F811 - the fixture above
    """One of load, draw and read, on the fake sandbox."""
    return _curio_ran(client, hosted, _chain())


def _has_a_copy(token: str, project_id: str) -> bool:
    from utk_curio.backend.app.projects import visitor_copies

    return visitor_copies.is_copy(visitor_copies.copy_id(token, project_id))


def _results_in(key: str) -> set:
    """The folders of results in the account *key*."""
    from utk_curio.backend.app.common.user_storage import users_base

    return {record.parent for record in (users_base() / key / "results").glob("*/record.json")}


def _as_kept(project_id: str) -> set:
    """Each result kept on *project_id*, with when it was last used."""
    return {(entry.id, entry.node_id, entry.output_path, entry.used_at) for entry in _kept(project_id)}


def _page_runs_every_node(client, token, project_id, nodes) -> dict:
    """``{node: its output}`` once the page of *token* ran each of *nodes*, as
    a hosted guest's Run All asks for each: in order, using a stored result."""
    made: dict = {}
    for node in nodes:
        if node["type"] == JS:
            answer = client.post("/processJavaScriptCode", headers=auth_headers(token), data=json.dumps({
                "code": node["content"], "nodeType": f"{JS}@1", "nodeId": node["id"], "dataflowId": project_id,
                "input": "", "saveOutputDataset": False, "reuseKept": True,
            }))
            assert answer.status_code == 200, answer.get_data(as_text=True)
            made[node["id"]] = answer.get_json()["output"]["path"]
        else:
            made[node["id"]] = _play(
                client, token, project_id, node["id"], content=node["content"], reuseKept=True,
                inputs=list(made.values()) if node["id"] == "looks" else (),
            )
    return made


def _notes_a_run(client, token: str, project_id: str, node: dict) -> list:
    """The page of *token* notes a run of *node*, as it does for each chart,
    table or map it draws: the code of each run the node's history then
    lists."""
    path = f"/api/projects/{project_id}/history/nodes/{node['id']}"
    noted = client.post(f"{path}/runs", headers=auth_headers(token), data=json.dumps({
        "code": node["content"], "inputs": ["DATAFRAME"], "outputs": ["DATAFRAME"],
    }))
    assert noted.status_code == 201, noted.get_data(as_text=True)
    listed = client.get(path, headers=auth_headers(token)).get_json()["entries"]
    return [entry["code"] for entry in listed if entry["outputs"] == ["DATAFRAME"]]


# -- Run All, and a node the guest changed -----------------------------------

@pytest.mark.parametrize("lost", [False, True], ids=["as-stored", "with-no-common-store"])
def test_a_guests_run_all_uses_curios_results_and_makes_no_copy(
    client, curios, computed, every_kind, lost,  # noqa: F811
):
    project_id, made = curios
    ran, stored = computed(), _as_kept(project_id)
    if lost:
        _lose_the_common_store()

    nodes = every_kind()[0]
    assert _opens(client, VISITOR_A, project_id) == (made, [])
    assert _page_runs_every_node(client, VISITOR_A, project_id, nodes) == made
    assert _notes_a_run(client, VISITOR_A, project_id, nodes[-1]) == []

    assert computed() == ran, "a guest's run computed a node nothing changed"
    assert not _has_a_copy(VISITOR_A, project_id)
    assert _as_kept(project_id) == stored, "a guest's run marked a result of Curio's"


def test_a_node_a_guest_changed_computes_on_curios_results_and_is_kept_in_the_guests_account(
    client, curios, computed, every_kind, monkeypatch,  # noqa: F811
):
    project_id, made = curios
    ran, stored, curio = computed(), _as_kept(project_id), curios_key()
    folders = _results_in(curio)
    own = guest_writes(VISITOR_A, project_id, looks=f"# node looks\n{LOOKS_AGAIN}")
    assert _opens(client, VISITOR_A, project_id) == (made, ["looks"]), "the copy opened without Curio's results"

    changed = {node["id"]: node for node in every_kind(LOOKS_AGAIN)[0]}
    now = _page_runs_every_node(client, VISITOR_A, project_id, changed.values())

    assert computed()[len(ran):] == ["looks"]
    assert now == {**made, "looks": now["looks"]} and now["looks"] != made["looks"]
    assert _value(client, VISITOR_A, project_id, now["looks"]) == ["again", *SEEN]
    assert _notes_a_run(client, VISITOR_A, project_id, changed["looks"]) == [changed["looks"]["content"]]
    assert _opens(client, VISITOR_A, project_id) == (now, [])
    assert [entry.node_id for entry in _kept(own)] == ["looks"] and len(_results_in(GUEST_KEY)) == 1
    assert (_as_kept(project_id), _results_in(curio)) == (stored, folders)
    assert _opens(client, VISITOR_B, project_id) == (made, [])
    assert client.get(f"/api/projects/{project_id}/outputs/get", query_string={"fileName": now["looks"]},
                      headers=auth_headers(VISITOR_B)).status_code != 200

    _swept_later(monkeypatch, days=8)

    assert (_results_in(GUEST_KEY), _results_in(curio)) == (set(), folders)
    assert _opens(client, VISITOR_A, project_id) == (made, ["looks"])


def test_what_a_guest_computed_again_shows_over_curios(client, chain, sandbox):  # noqa: F811
    """Shift+click on Run this node. The nodes below show Curio's results
    still, which were made from the same, and are made again on the new one."""
    project_id, made = chain

    again = _play(client, VISITOR_A, project_id, "load", content="# node load\nreturn 1")

    assert again != made["load"]
    assert _opens(client, VISITOR_A, project_id) == ({**made, "load": again}, [])
    assert _play(client, VISITOR_A, project_id, "load", content="# node load\nreturn 1", reuseKept=True) == again
    _play(client, VISITOR_A, project_id, "draw", inputs=[again], content="# node draw\n# derive\nreturn input_0",
          reuseKept=True)
    assert sandbox.sent() == [*CHAIN, "load", "draw"]
    assert _opens(client, VISITOR_B, project_id) == (made, [])


def test_an_autark_loader_a_guest_changed_is_kept_with_the_servers_code_and_curios_is_used_until_then(
    client, hosted, sandbox,  # noqa: F811
):
    """The page compiles the document with a bundle of its own, to a text no
    run on the server posts: kept under that one, it would open out of date."""
    from utk_curio.common.autk_data_compiler import compile_data_spec

    document = json.dumps(ROADS)
    changed = json.dumps({"data": [{**ROADS["data"][0], "autoLoadLayers": {"layers": ["water"]}}]})
    project_id, made = _curio_ran(client, hosted, ([{"id": "a", "type": AUTARK, "content": document}], []))

    assert _load(client, VISITOR_A, project_id, document)["output"]["path"] == made["a"]
    assert len(sandbox.sent()) == 1 and not _has_a_copy(VISITOR_A, project_id)

    guest_writes(VISITOR_A, project_id, a=changed)
    theirs = [_load(client, VISITOR_A, project_id, changed)["output"]["path"] for _ in range(2)]

    assert len(sandbox.sent()) == 2 and sandbox.bodies["autk-grammar"]["code"] == compile_data_spec(changed)
    assert theirs[0] == theirs[1] != made["a"]
    assert _opens(client, VISITOR_A, project_id) == ({"a": theirs[0]}, [])
    assert _opens(client, VISITOR_B, project_id) == (made, [])


def test_a_guest_who_names_another_guests_copy_uses_none_of_its_results_nor_curios(
    client, chain, sandbox,  # noqa: F811
):
    """The copy's id is no dataflow of B's: nothing answers, and B's run of a
    node on it reads what neither of them handed B."""
    project_id, made = chain
    own = guest_writes(VISITOR_A, project_id, read="# node read\nreturn input_0 * 2")

    _play(client, VISITOR_B, own, "draw", inputs=[made["load"]], content="# node draw\n# derive\nreturn input_0",
          reuseKept=True)

    assert sandbox.sent() == [*CHAIN, "draw"], "a guest was answered through another's copy"
    assert not sandbox.bodies["draw"].get("saved_paths"), "a guest's run read a result through another's copy"
    assert _kept(own) == []


# -- What Curio's own saved key made -----------------------------------------

@pytest.mark.parametrize("copied", [False, True], ids=["no-copy", "a-copy"])
def test_what_curios_own_saved_key_made_is_no_guests_to_see_or_to_use(client, hosted, computed, copied):  # noqa: F811
    from utk_curio.backend.app.users import connection_keys
    from utk_curio.backend.tests._support.curio_account import curio_account

    curio = connection_keys.storage_key_for(curio_account())
    connection_keys.default_store().put(curio, "pin", "api.example.org", "4711")
    nodes = [_node("keyed", "return len(curio_secret('pin'))"), _node("below"), _node("open", "return 'elm'")]
    project_id, made = _curio_ran(client, hosted, (nodes, [_edge("keyed", "below")]))
    assert {entry.node_id for entry in _kept(project_id) if entry.private_to is not None} == {"keyed", "below"}
    if copied:
        guest_writes(VISITOR_A, project_id, open="# node open\nreturn 'oak'")
    ran = computed()

    assert _opens(client, VISITOR_A, project_id) == ({"open": made["open"]}, ["open"] if copied else [])
    for name in (made["keyed"], made["below"]):
        read = client.get(f"/api/projects/{project_id}/outputs/get", query_string={"fileName": name},
                          headers=auth_headers(VISITOR_A))
        assert read.status_code != 200, read.get_data(as_text=True)
    # Computed as the guest, who has no such key, and on no input.
    assert _play(client, VISITOR_A, project_id, "keyed", content=nodes[0]["content"], reuseKept=True) == ""
    assert _play(client, VISITOR_A, project_id, "below", inputs=[made["keyed"]], kind="int", reuseKept=True) == ""
    assert computed()[len(ran):] == ["keyed", "below"]


# -- A step only a browser runs ----------------------------------------------

@pytest.fixture()
def around_the_gpu(client, hosted, sandbox):  # noqa: F811 - the fixture above
    """One of ``a``, a step only a browser runs, and ``b``, each run by
    Curio's account, whose browser made the rows ``[1, 2]``."""
    project_id = _create(client, hosted, [_node("a"), _gpu(), _node("b")], AROUND)
    made = {"a": _play(client, hosted, project_id, "a")}
    made["gpu"] = _drew(client, hosted, project_id, made["a"])
    made["b"] = _play(client, hosted, project_id, "b", inputs=[made["gpu"]])
    return project_id, made


def test_the_rows_curios_browser_made_are_curios_output_when_a_guests_makes_them(
    client, around_the_gpu, sandbox,  # noqa: F811
):
    """Its page sends the rows it made, or says it holds that output already."""
    project_id, made = around_the_gpu
    ran, stored = sandbox.sent(), _as_kept(project_id)
    assert _opens(client, VISITOR_A, project_id) == (made, [])

    assert _drew(client, VISITOR_A, project_id, made["a"]) == made["gpu"]
    assert _drew(client, VISITOR_A, project_id, made["a"], storedAs=made["gpu"]) == made["gpu"]
    assert _play(client, VISITOR_A, project_id, "b", inputs=[made["gpu"]], reuseKept=True) == made["b"]

    assert sandbox.sent() == ran and not _has_a_copy(VISITOR_A, project_id)
    assert _as_kept(project_id) == stored


@pytest.mark.parametrize("theirs", [
    {"rows": "[1, 3]"}, {"document": {**PASSES, "map": {"zoom": 9}}},
], ids=["other-rows", "a-document-they-changed"])
def test_what_else_a_guests_browser_makes_is_kept_on_their_copy(client, around_the_gpu, sandbox, theirs):  # noqa: F811
    """The rows of a changed document are its own, though they are the same."""
    project_id, made = around_the_gpu
    stored = _as_kept(project_id)
    if "document" in theirs:
        guest_writes(VISITOR_A, project_id, gpu=json.dumps(theirs["document"]))

    drew = _drew(client, VISITOR_A, project_id, made["a"], **theirs)

    assert drew not in made.values() and sandbox.sent()[-1] == "gpu"
    assert _opens(client, VISITOR_A, project_id) == ({**made, "gpu": drew}, ["b"] if "document" in theirs else [])
    assert (_as_kept(project_id), _opens(client, VISITOR_B, project_id)) == (stored, (made, []))


# -- Their dashboard, their agents and their Data Catalog --------------------

def test_the_dashboard_of_a_guests_copy_uses_curios_results(client, hosted, computed, every_kind):  # noqa: F811
    """The tile's chart draws the node the guest changed, which reads every
    kind of result: that node alone computes, as a guest's run, and is kept on
    their copy."""
    from utk_curio.backend.app.execution.node_exec import plain_value
    from utk_curio.backend.app.runs import kept, viewer
    from utk_curio.backend.extensions import db

    nodes, edges = every_kind()
    nodes.append({"id": "chart", "type": "curio.builtin/vis-vega", "content": "{}", "dashboardPinned": True})
    edges.append(_edge("looks", "chart"))
    project_id, _made = _curio_ran(client, hosted, (nodes, edges))
    own = guest_writes(VISITOR_A, project_id, looks=f"# node looks\n{LOOKS_AGAIN}")
    ran, stored = computed(), _as_kept(project_id)

    started = client.post(f"/api/projects/{project_id}/dashboard/runs", data=json.dumps({"values": {}}),
                          headers=auth_headers(VISITOR_A))
    assert started.status_code == 202, started.get_data(as_text=True)
    viewer.REGISTRY.get_job(started.get_json()["runId"]).thread.join(timeout=60)
    db.session.rollback()

    assert computed()[len(ran):] == ["looks"], "the copy's dashboard computed a node nothing changed"
    [entry] = _kept(own)
    assert (entry.node_id, entry.made_by) == ("looks", kept.MADE_BY_VIEWER)
    shown = client.get(f"/api/projects/{project_id}/dashboard/outputs/get", headers=auth_headers(VISITOR_A),
                       query_string={"fileName": entry.output_path})
    assert shown.status_code == 200, shown.get_data(as_text=True)
    assert plain_value(shown.get_json()) == ["again", *SEEN]
    assert _as_kept(project_id) == stored


def test_a_guests_agents_read_curios_results_on_their_copy(client, chain):
    """A node the guest changed and has not run shows an agent nothing."""
    from utk_curio.backend.app.projects import output_reads, visitor_copies

    project_id, made = chain
    own = guest_writes(VISITOR_A, project_id, read="# node read\nreturn input_0 * 2")

    with client.application.test_request_context(headers=auth_headers(VISITOR_A)):
        guest, spec = visitor_copies.guest_account(), visitor_copies.spec_of(own)
        shown = {node: output_reads.node_output(guest, GUEST_KEY, own, spec, node) for node in CHAIN}
        read = output_reads.output_read(guest, project_id, made["draw"], sign_in=VISITOR_A)

    assert {node: (each.ref or {}).get("path") for node, each in shown.items()} == {**made, "read": None}
    assert {each.dataflow for each in shown.values()} == {project_id}
    assert (read.last, read.made_by) == (True, curios_key())


@pytest.mark.parametrize("load", ["a-result", "a-saved-output"])
def test_an_agents_try_on_a_guests_copy_reads_curios_results_and_the_guests(
    client, hosted, computed, load,  # noqa: F811
):
    """It tries mix with Period set to Month: draw runs again on what load
    made, Curio's result, or its saved output once that result is gone, then
    on what the guest's load made. The answer holds mix's first three rows:
    the two that came through draw, then the first of load's own."""
    from utk_curio.backend.app.agents.application import dataflow_tries
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.tests.test_runs.test_runs_on_a_copy import CODES, MONTH, ORIGINALS, _spec

    dataflow = _spec()["dataflow"]
    for node in dataflow["nodes"]:
        if node["id"] in CODES:
            node["content"] = f"# node {node['id']}\n{node['content']}"
    project_id, made = _curio_ran(client, hosted, (dataflow["nodes"], dataflow["edges"]))
    if load == "a-saved-output":
        saved = client.put(f"/api/projects/{project_id}", headers=auth_headers(hosted), data=json.dumps({
            "outputs": [{"node_id": "load", "filename": made["load"], "data_type": "dataframe"}],
        }))
        assert saved.status_code == 200, saved.get_data(as_text=True)
        assert kept.forget_node(project_id, "load") == 1
    own = guest_writes(VISITOR_A, project_id, below="# node below\nreturn len(input_0)")
    theirs = "# node load\nreturn pd.DataFrame({'n': [7, 8]})"

    def tried() -> list:
        with client.application.test_request_context(headers=auth_headers(VISITOR_A)):
            asks = {"asker": visitor_copies.guest_account(), "target": None, "attachment_id": "evaluator-1"}
            status, text = dataflow_tries.run(GUEST_KEY, own, asks, {"nodeIds": ["mix"], "values": MONTH})
        assert status == "ok", text
        [draw, mix] = json.loads(text)["nodes"]
        assert (draw["nodeId"], mix["nodeId"]) == ("draw", "mix"), text
        return [row["n"] for row in mix["output"]["sampleRows"]]

    assert tried() == [*ORIGINALS, ORIGINALS[0]]
    guest_writes(VISITOR_A, project_id, load=theirs)
    _play(client, VISITOR_A, project_id, "load", content=theirs)
    assert tried() == [7, 8, 7]


def test_a_guest_adds_a_result_of_curios_to_their_dataflow_as_a_dataset(client, curios, every_kind):  # noqa: F811
    """Its node's result is Curio's, and the dataset is the guest's own."""
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.tests.test_projects.test_guest_store_leaks import _listing, _live

    project_id, made = curios
    named = computed_dataset_id("table", visitor_copies.copy_id(VISITOR_A, project_id))
    listed = _listing(client, VISITOR_A, dataflowId=project_id, liveOutputs=_live("table", made["table"]))
    live = next((item for item in listed if item.get("producerNodeId") == "table"), None)
    assert live is not None, "the Data Catalog lists no result the canvas shows"

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", headers=auth_headers(VISITOR_A),
                        data=json.dumps({"datasetId": live["id"], "sourceItem": live, "nodeTitle": "table"}))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert added.get_json()["id"] == named
    rows = client.get(f"/api/datasets/{named}/preview", query_string={"dataflowId": project_id},
                      headers=auth_headers(VISITOR_A))
    assert rows.status_code == 200, rows.get_data(as_text=True)
    assert client.get(f"/api/datasets/{named}", headers=auth_headers(VISITOR_B)).status_code == 404
