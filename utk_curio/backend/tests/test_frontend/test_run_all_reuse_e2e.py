"""Playwright E2E: a run with nothing changed uses the results the last one
kept, whoever made them, in the dataflow and in a copy of it (dataflow audit
step 6, step 9).

A signed-in owner's Run All runs on the server, and each step asks what a
dashboard visitor's step asks: whether an output is kept under its key. The
first Run All of a loader and a node that prints runs both, and the printing
node shows its print. The second, with nothing changed, sends the sandbox
nothing: each node shows Done with the first run's result, and its output
panel says the result was reused, and when it was made, in place of its
logs. So does Run this node. A Shift+click on it computes the node again, and
its print comes back.

Run this node computes a node, and the nodes above it, only once something
that made their results changed: the loader computed again as it was leaves
the printing node's result in use for a run of the node below, after a reopen
too, and the loader run with other code has that run make it again.

A dataflow opened again shows each node the result it was left with, and runs
nothing: one whose loader ran again as it was, and one whose code changed
since, whose result is not marked as run. So does one opened by someone who
has only its link, and by an invited editor, whose Run All then runs nothing.

Ana draws bars from what a node computes, and saves nothing to the Data
Catalog. Ben has only her link: his page opens with her bars, and his Run All
and Run this node compute nothing until he changes the code, which changes
nothing of hers. The copy he saves opens with her bars too and computes
nothing, and once either of them changes the code, each dataflow shows its
own bars.

Each result is in the account that owns the dataflow, so Ben's copy goes on
showing her bars once she deleted hers, with no file of theirs in the
sandbox's common store. What Ben computed in his own page, with Save output
dataset off, comes with the copy he saves, unless he changed the code again
since.

A dataflow of Curio's that Curio's account ran opens with its bars for a
hosted guest too, whose Run All and Run this node compute nothing. Neither
these nor anything else their page sends makes a copy of it for them: their
first change does.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_run_all_reuse_e2e.py -v
"""

from __future__ import annotations

import json
import re
import time
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .utils import (
    _OUTPUT_ARTIFACT_JS,
    KEEP_VEGA_VIEWS_INIT,
    SandboxRuns,
    allow_guest_login_env,
    api_json,
    assert_vega_canvas_rendered,
    frame_nodes,
    lose_from_the_common_store,
    named_dataflow,
    node_execution_timeout_ms,
    node_locator,
    play_node,
    read_node_output_text,
    require_owner_view,
    run_all_and_wait,
    set_node_code,
    stub_db_login,
    stub_login_and_enter_workflow,
    wait_for_changes_kept,
    wait_for_node_done,
    wait_for_node_run_to_end,
    wait_for_run_guard_released,
    watch_node_run,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

LOADER_ID = "reuse-loader"
SAYER_ID = "reuse-sayer"
READER_ID = "reuse-reader"
CHART_ID = "reuse-chart"
NODE_TYPE = "curio.builtin/python-computation"
LOADER_CODE = "import pandas as pd\n\nreturn pd.DataFrame({'n': [1, 2, 3]})\n"
SAYER_CODE = "print(f'<<said {len(input_0)}>>')\nreturn input_0\n"
SAID = "<<said 3>>"
CHART_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "mark": "bar",
    "encoding": {"x": {"field": "n", "type": "ordinal"}, "y": {"field": "n", "type": "quantitative"}},
}, indent=2)
#: How a reused result's output panel begins.
REUSED = "Reused the result of"


def _node(node_id: str, x: int, content: str) -> dict:
    return {
        "id": node_id, "type": NODE_TYPE, "x": x, "y": 0, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _edge(source: str, target: str) -> dict:
    return {"id": f"reactflow__edge-{source}out-{target}in", "source": source, "target": target}


def _spec() -> dict:
    return {
        "dataflow": {
            "name": "Run All reuse",
            "task": "",
            "timestamp": 1789193389280,
            "provenance_id": "Run All reuse",
            "nodes": [_node(LOADER_ID, 0, LOADER_CODE), _node(SAYER_ID, 650, SAYER_CODE)],
            "edges": [_edge(LOADER_ID, SAYER_ID)],
        }
    }


def _spec_with_a_reader() -> dict:
    spec = _spec()
    spec["dataflow"]["nodes"].append(_node(READER_ID, 1300, "return input_0\n"))
    spec["dataflow"]["edges"].append(_edge(SAYER_ID, READER_ID))
    return spec


def _spec_with_a_chart() -> dict:
    spec = _spec_with_a_reader()
    spec["dataflow"]["nodes"].append({**_node(CHART_ID, 1950, CHART_SPEC), "type": "curio.builtin/vis-vega"})
    spec["dataflow"]["edges"].append(_edge(READER_ID, CHART_ID))
    return spec


def _open_and_run_all(page, app_frontend, current_server, *, name: str, username: str, spec: dict) -> dict:
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name=name,
        username=username,
        project_name=name,
        project_spec=spec,
    )
    require_owner_view(page)
    node_locator(page, READER_ID).wait_for(state="visible", timeout=45000)
    run_all_and_wait(page, timeout_ms=180000)
    return session


def _reopen(page, app_frontend, project_id: str) -> None:
    page.goto(f"{app_frontend.base_url}/projects")
    page.wait_for_load_state("domcontentloaded")
    page.goto(f"{app_frontend.base_url}/dataflow/{project_id}")


def _run_this_node(page, node_id: str, *, again: bool = False) -> None:
    """Press Run this node on *node_id*, with Shift held when *again*, wait
    for the run it started, on the server or in the page, to end, and check the
    node ended Done. A node that uses its stored result may show no run."""
    with page.expect_response(
        lambda reply: reply.request.method == "POST" and reply.url.endswith(("/runs", "/processPythonCode")),
        timeout=node_execution_timeout_ms(NODE_TYPE),
    ) as started:
        play_node(page, node_id, again=again)
    assert started.value.ok, f"the run of {node_id} was refused: {started.value.status}"
    wait_for_run_guard_released(page, timeout_ms=node_execution_timeout_ms(NODE_TYPE))
    wait_for_node_done(page, node_id, node_type=NODE_TYPE, timeout_ms=60000)


def _wait_for_output(page, node_id: str, needle: str, what: str) -> None:
    try:
        page.wait_for_function(
            """([nodeId, needle]) => {
                const box = document.querySelector(
                    `.react-flow__node[data-id="${nodeId}"] [data-curio-node-output]`);
                return !!box && (box.textContent || "").includes(needle);
            }""",
            arg=[node_id, needle],
            timeout=node_execution_timeout_ms(NODE_TYPE),
        )
    except Exception:
        raise AssertionError(
            f"{what}: the node's output never read {needle!r}; it reads "
            f"{read_node_output_text(page, node_id)!r}"
        ) from None


def test_a_second_run_all_with_nothing_changed_reuses_what_the_first_kept(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Run All reuse",
        username="run_all_reuse_e2e",
        project_name="Run All reuse",
        project_spec=_spec(),
    )
    require_owner_view(page)
    project_id = session["project"]["id"]
    for node_id in (LOADER_ID, SAYER_ID):
        node_locator(page, node_id).wait_for(state="visible", timeout=45000)

    run_all_and_wait(page, timeout_ms=180000)
    _wait_for_output(page, SAYER_ID, SAID, "After the first Run All")

    runs = SandboxRuns(page, session["token"], project_id)
    run_all_and_wait(page, timeout_ms=180000)
    _wait_for_output(page, SAYER_ID, REUSED, "After a second Run All with nothing changed")
    sent = runs.stop()

    assert sent == [], f"the second Run All sent the sandbox {sent}"
    for node_id in (LOADER_ID, SAYER_ID):
        shown = read_node_output_text(page, node_id)
        assert REUSED in shown and SAID not in shown, f"{node_id} shows {shown!r}"

    runs = SandboxRuns(page, session["token"], project_id)
    _run_this_node(page, SAYER_ID)
    assert runs.stop() == [], "Run this node with nothing changed computed the node"
    shown = read_node_output_text(page, SAYER_ID)
    assert REUSED in shown and SAID not in shown, f"after Run this node the printing node shows {shown!r}"

    # With Shift held, the same click computes the node again: its print comes back.
    frame_nodes(page, [SAYER_ID])
    wait_for_run_guard_released(page, timeout_ms=60000)
    watch_node_run(page, SAYER_ID)
    node_locator(page, SAYER_ID).locator("svg.fa-circle-play").click(modifiers=["Shift"])
    status = wait_for_node_run_to_end(
        page, SAYER_ID, node_type=NODE_TYPE, timeout_ms=node_execution_timeout_ms(NODE_TYPE),
    )
    assert status == "done", f"the node computed again ended {status!r}"
    _wait_for_output(page, SAYER_ID, SAID, "After a Shift+click on the printing node's Run this node")


def test_a_play_reuses_the_results_above_its_node_until_what_made_them_changes(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    session = _open_and_run_all(
        page, app_frontend, current_server,
        name="Play reuse", username="play_reuse_e2e", spec=_spec_with_a_reader(),
    )
    project_id = session["project"]["id"]

    def ran_by_playing(*node_ids: str, again: bool = False) -> list[str]:
        """The nodes that ran as each of *node_ids* was played, in order, with
        *again* each by a Shift+click, which computes it though nothing changed."""
        runs = SandboxRuns(page, session["token"], project_id)
        for node_id in node_ids:
            _run_this_node(page, node_id, again=again)
        return runs.stop()

    assert ran_by_playing(LOADER_ID, READER_ID) == [], "with nothing changed, a Play computed its node"
    assert ran_by_playing(LOADER_ID, READER_ID, again=True) == [LOADER_ID, READER_ID], (
        "with nothing changed, the reader's Play ran a node above it again"
    )

    set_node_code(page, LOADER_ID, LOADER_CODE.replace("[1, 2, 3]", "[1, 2]"))
    assert ran_by_playing(LOADER_ID, READER_ID) == [LOADER_ID, SAYER_ID, READER_ID], (
        "the reader's Play did not make again, and once, the result made from the loader's old code"
    )

    _reopen(page, app_frontend, project_id)
    wait_for_node_done(page, READER_ID, node_type=NODE_TYPE, timeout_ms=60000)
    assert ran_by_playing(LOADER_ID, READER_ID) == [], "reopened, with nothing changed, a Play computed its node"
    assert ran_by_playing(LOADER_ID, READER_ID, again=True) == [LOADER_ID, READER_ID], (
        "reopened, with nothing changed, the reader's Play ran a node above it again"
    )


def test_a_reopened_dataflow_shows_each_node_its_last_result_and_runs_nothing(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    session = _open_and_run_all(
        page, app_frontend, current_server, name="Reopened results", username="reopened_results_e2e",
        spec=_spec_with_a_chart(),
    )
    project_id = session["project"]["id"]

    # Computed again as it was, the loader names its result anew. The reader's code changes and does not run.
    _run_this_node(page, LOADER_ID, again=True)
    set_node_code(page, READER_ID, "return input_0.head(1)\n")
    wait_for_changes_kept(page)
    left = {node_id: page.evaluate(_OUTPUT_ARTIFACT_JS, node_id) for node_id in (LOADER_ID, SAYER_ID, READER_ID)}
    assert all(left.values()), f"a node shows no result before the dataflow is left: {left}"

    runs = SandboxRuns(page, session["token"], project_id)
    _reopen(page, app_frontend, project_id)
    for node_id, name in left.items():
        _wait_for_output(page, node_id, name, "The dataflow opened again")
    assert_vega_canvas_rendered(page, CHART_ID, timeout=90000)
    for node_id, marks in ((LOADER_ID, 1), (SAYER_ID, 1), (READER_ID, 0)):
        expect(node_locator(page, node_id).locator('[data-curio-node-icon] [data-tooltip="Executed"]')).to_have_count(marks, timeout=30000)
    assert runs.stop() == [], "opening the dataflow again ran a node"


def test_whoever_opens_the_dataflow_sees_its_results_and_an_editors_run_all_runs_nothing(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
    browser,
):
    """guard, the owner's rule: a dataflow's results are read by anyone who
    opens it, though none was saved, and an editor's Run All reuses them."""
    session = _open_and_run_all(
        page, app_frontend, current_server, name="Shared results", username="shared_results_e2e",
        spec=_spec_with_a_chart(),
    )
    project_id = session["project"]["id"]
    made = {node_id: page.evaluate(_OUTPUT_ARTIFACT_JS, node_id) for node_id in (LOADER_ID, SAYER_ID, READER_ID)}
    assert all(made.values()), f"a node shows no result after the owner's Run All: {made}"

    for username, invited in (("shared_results_link_e2e", False), ("shared_results_editor_e2e", True)):
        context = browser.new_context(reduced_motion="reduce")
        try:
            theirs = context.new_page()
            token = stub_db_login(
                theirs, frontend_url=app_frontend.base_url, backend_url=current_server, username=username, name=username,
            )["token"]
            if invited:
                api_json(f"{current_server}/api/projects/{project_id}/editors", session["token"],
                         method="POST", payload={"username": username})
            theirs.goto(f"{app_frontend.base_url}/projects")
            theirs.wait_for_load_state("domcontentloaded")
            runs = SandboxRuns(theirs, token, project_id) if invited else SandboxRuns(theirs)
            theirs.goto(f"{app_frontend.base_url}/dataflow/{project_id}")
            for node_id, name in made.items():
                _wait_for_output(theirs, node_id, name, f"{username} opened the dataflow")
            assert_vega_canvas_rendered(theirs, CHART_ID, timeout=90000)
            if invited:
                theirs.locator('[data-curio-room-role="editor"]').wait_for(state="attached", timeout=30000)
                run_all_and_wait(theirs, timeout_ms=180000)
                _wait_for_output(theirs, SAYER_ID, REUSED, "After the editor's first Run All")
            assert runs.stop() == [], f"{username} ran a node that the owner ran and nothing changed since"
        finally:
            context.close()


# -- Ana's bars, on her dataflow, from its link and in Ben's copy ----------------

BARS_ID = "reuse-bars"
SQUARES = "v ** 2"
BARS_CODE = f"import pandas as pd\n\nn = [1, 2, 3]\nreturn pd.DataFrame({{'n': n, 'bar': [{SQUARES} for v in n]}})\n"
#: What each version of the node's code has the chart draw.
ANAS, BENS, ANAS_NEXT = [1, 4, 9], [1, 8, 27], [2, 3, 4]
BENS_CODE, ANAS_NEXT_CODE = BARS_CODE.replace(SQUARES, "v ** 3"), BARS_CODE.replace(SQUARES, "v + 1")
#: The bars the chart draws now: null while it has drawn none.
_BARS_JS = """(chart) => {
    const view = (window.__curioVegaViews || {})["vega" + chart];
    try { return view.data("input_0").map((row) => row.bar); } catch { return null; }
}"""


def _spec_of_bars() -> dict:
    chart = json.loads(CHART_SPEC)
    chart["encoding"]["y"]["field"] = "bar"
    spec = _spec()
    spec["dataflow"]["nodes"] = [
        {**_node(BARS_ID, 0, BARS_CODE), "saveOutputDataset": False},
        {**_node(CHART_ID, 650, json.dumps(chart, indent=2)), "type": "curio.builtin/vis-vega"},
    ]
    spec["dataflow"]["edges"] = [_edge(BARS_ID, CHART_ID)]
    return spec


def _wait_for_bars(page, bars: list, what: str) -> None:
    try:
        page.wait_for_function(
            f"([chart, bars]) => JSON.stringify(({_BARS_JS})(chart)) === JSON.stringify(bars)",
            arg=[CHART_ID, bars], timeout=90000, polling=200,
        )
    except Exception:
        drawn = page.evaluate(_BARS_JS, CHART_ID)
        raise AssertionError(f"{what}: the chart draws the bars {drawn}, not {bars}") from None


def _anas_bars(page, app_frontend, current_server, *, username: str) -> tuple[str, str]:
    """Ana's dataflow, which she ran with Run All: its id and her sign-in."""
    page.add_init_script(KEEP_VEGA_VIEWS_INIT)
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page, frontend_url=app_frontend.base_url, backend_url=current_server, name="Ana", username=username,
        project_name="Ana's bars", project_spec=_spec_of_bars(),
    )
    require_owner_view(page)
    node_locator(page, BARS_ID).wait_for(state="visible", timeout=45000)
    run_all_and_wait(page, timeout_ms=180000)
    _wait_for_bars(page, ANAS, "After Ana's Run All")
    return session["project"]["id"], session["token"]


def _ben_opens(theirs, app_frontend, current_server, project_id: str, *, username: str) -> str:
    """Ben, who has only its link, opens Ana's dataflow: his sign-in."""
    theirs.add_init_script(KEEP_VEGA_VIEWS_INIT)
    token = stub_db_login(
        theirs, frontend_url=app_frontend.base_url, backend_url=current_server, username=username, name="Ben",
    )["token"]
    _reopen(theirs, app_frontend, project_id)
    theirs.get_by_test_id("shared-view-banner").wait_for(timeout=30000)
    _wait_for_bars(theirs, ANAS, "Ana's dataflow, opened from its link")
    return token


def _saves_a_copy(theirs, project_id: str) -> str:
    """File > Save dataflow on someone else's dataflow: the id of the copy."""
    theirs.get_by_role("button", name=re.compile("File")).click(force=True)
    theirs.get_by_role("button", name="Save dataflow", exact=True).click()
    theirs.wait_for_url(re.compile(rf".*/dataflow/(?!{re.escape(project_id)}$)[0-9a-f-]{{36}}$"), timeout=20000)
    return theirs.url.rsplit("/", 1)[1]


def test_someone_with_only_the_link_uses_the_owners_results_until_they_change_the_code(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
    browser,
):
    project_id, _anas_token = _anas_bars(page, app_frontend, current_server, username="linked_bars_ana_e2e")
    context = browser.new_context(reduced_motion="reduce")
    try:
        theirs = context.new_page()
        _ben_opens(theirs, app_frontend, current_server, project_id, username="linked_bars_ben_e2e")

        runs = SandboxRuns(theirs)
        run_all_and_wait(theirs, timeout_ms=180000)
        _run_this_node(theirs, BARS_ID)
        _wait_for_bars(theirs, ANAS, "After Ben's Run All and Run this node")
        assert runs.stop() == [], "Ben's runs computed a node that Ana ran and nothing changed since"

        set_node_code(theirs, BARS_ID, BENS_CODE)
        runs = SandboxRuns(theirs)
        run_all_and_wait(theirs, timeout_ms=180000)
        _wait_for_bars(theirs, BENS, "After Ben changed the code in his page")
        assert runs.stop() == [BARS_ID]

        _reopen(page, app_frontend, project_id)
        _wait_for_bars(page, ANAS, "Ana's dataflow, opened again after Ben's run")
    finally:
        context.close()


def test_a_copy_opens_with_the_results_and_each_dataflow_keeps_its_own(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
    browser,
):
    project_id, anas_token = _anas_bars(page, app_frontend, current_server, username="copied_bars_ana_e2e")
    context = browser.new_context(reduced_motion="reduce")
    try:
        theirs = context.new_page()
        token = _ben_opens(theirs, app_frontend, current_server, project_id, username="copied_bars_ben_e2e")
        copy_id = _saves_a_copy(theirs, project_id)

        _reopen(theirs, app_frontend, copy_id)
        _wait_for_bars(theirs, ANAS, "Ben's copy, opened")
        require_owner_view(theirs)
        runs = SandboxRuns(theirs, token, copy_id)
        run_all_and_wait(theirs, timeout_ms=180000)
        _run_this_node(theirs, BARS_ID)
        _wait_for_bars(theirs, ANAS, "After Ben's Run All and Run this node on his copy")
        assert runs.stop() == [], "a run on the copy computed a node that Ana ran and nothing changed since"

        set_node_code(theirs, BARS_ID, BENS_CODE)
        runs = SandboxRuns(theirs, token, copy_id)
        for what in ("After Ben changed the code of his copy", "After his next Run All"):
            run_all_and_wait(theirs, timeout_ms=180000)
            _wait_for_bars(theirs, BENS, what)
        assert runs.stop() == [BARS_ID], "Ben's changed node did not compute once, and its result serve his next run"

        runs = SandboxRuns(page, anas_token, project_id)
        _wait_for_bars(page, ANAS, "Ana's open page after Ben's run")
        _reopen(page, app_frontend, project_id)
        _wait_for_bars(page, ANAS, "Ana's dataflow, opened again after Ben's run")
        spec = api_json(f"{current_server}/api/projects/{project_id}", anas_token)["spec"]
        assert [n["content"] for n in spec["dataflow"]["nodes"] if n["id"] == BARS_ID] == [BARS_CODE]
        assert runs.stop() == []

        require_owner_view(page)
        set_node_code(page, BARS_ID, ANAS_NEXT_CODE)
        run_all_and_wait(page, timeout_ms=180000)
        _wait_for_bars(page, ANAS_NEXT, "After Ana changed the code of hers")
        _reopen(theirs, app_frontend, copy_id)
        _wait_for_bars(theirs, BENS, "Ben's copy, opened again after Ana's run")
    finally:
        context.close()


def test_a_copy_works_once_its_original_is_deleted_and_the_common_store_has_none_of_it(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
    browser,
):
    project_id, anas_token = _anas_bars(page, app_frontend, current_server, username="gone_bars_ana_e2e")
    made = page.evaluate(_OUTPUT_ARTIFACT_JS, BARS_ID)
    assert made, "Ana's node shows no output"
    context = browser.new_context(reduced_motion="reduce")
    try:
        theirs = context.new_page()
        token = _ben_opens(theirs, app_frontend, current_server, project_id, username="gone_bars_ben_e2e")
        copy_id = _saves_a_copy(theirs, project_id)

        page.goto(f"{app_frontend.base_url}/projects")
        api_json(f"{current_server}/api/projects/{project_id}", anas_token, method="DELETE")
        lose_from_the_common_store(made)

        _reopen(theirs, app_frontend, copy_id)
        _wait_for_bars(theirs, ANAS, "Ben's copy, opened once Ana's dataflow is gone")
        require_owner_view(theirs)
        runs = SandboxRuns(theirs, token, copy_id)
        run_all_and_wait(theirs, timeout_ms=180000)
        _run_this_node(theirs, BARS_ID)
        _wait_for_bars(theirs, ANAS, "After Ben's Run All and Run this node")
        assert runs.stop() == [], "a run on the copy computed a node nothing changed"
    finally:
        context.close()


@pytest.mark.parametrize("changed_since", [False, True], ids=["up-to-date", "out-of-date"])
def test_what_ben_computed_in_his_page_comes_with_the_copy_he_saves_when_it_is_up_to_date(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
    browser,
    changed_since,
):
    """Ben runs his own code on Ana's dataflow, with Save output dataset off.
    Once he changes the code again, that result is not of what his copy holds:
    the copy opens with Ana's, marked out of date, and its Run All computes."""
    project_id, _anas_token = _anas_bars(page, app_frontend, current_server, username=f"tab_bars_ana_{changed_since}_e2e")
    context = browser.new_context(reduced_motion="reduce")
    try:
        theirs = context.new_page()
        token = _ben_opens(theirs, app_frontend, current_server, project_id, username=f"tab_bars_ben_{changed_since}_e2e")
        set_node_code(theirs, BARS_ID, BENS_CODE)
        run_all_and_wait(theirs, timeout_ms=180000)
        _wait_for_bars(theirs, BENS, "After Ben ran his own code")
        if changed_since:
            set_node_code(theirs, BARS_ID, ANAS_NEXT_CODE)

        copy_id = _saves_a_copy(theirs, project_id)

        _reopen(theirs, app_frontend, copy_id)
        _wait_for_bars(theirs, ANAS if changed_since else BENS, "Ben's copy, opened")
        require_owner_view(theirs)
        runs = SandboxRuns(theirs, token, copy_id)
        run_all_and_wait(theirs, timeout_ms=180000)
        _wait_for_bars(theirs, ANAS_NEXT if changed_since else BENS, "After the copy's Run All")
        assert runs.stop() == ([BARS_ID] if changed_since else [])
    finally:
        context.close()


# -- The same bars on a dataflow of Curio's, as a hosted guest meets them --------

def _ran_as_curio(backend: str, name: str, spec: dict) -> tuple[str, dict]:
    """A dataflow of Curio's, *spec*, that Curio's account ran on the server,
    with no page, as the ones a deploy computes are: its id, and each node's
    output."""
    from utk_curio.backend.app.users.services import CURIO_USERNAME

    def post(path: str, token: str = "", **payload) -> dict:
        return api_json(f"{backend}{path}", token, method="POST", payload=payload)

    guest = post("/api/auth/signin/guest")["user"]["username"]
    dataflow = post("/api/testing/stub-project", username=guest, name=name, spec=spec)["id"]
    curio = post("/api/testing/stub-login", username=CURIO_USERNAME)["token"]
    run = post(f"/api/projects/{dataflow}/runs", curio)
    deadline = time.monotonic() + 120
    while run["status"] in ("queued", "running"):
        assert time.monotonic() < deadline, f"Curio's run did not end within 120 s: {run['status']}"
        time.sleep(0.5)
        run = api_json(f"{backend}/api/runs/{run['id']}", curio, dataflow=dataflow)
    assert run["status"] == "succeeded", run
    return dataflow, {step["nodeId"]: step["outputPath"] for step in run["steps"]}


def _curios_bars(backend: str) -> str:
    """The id of Curio's bars, which Curio's account ran."""
    return _ran_as_curio(backend, "Curio's bars", _spec_of_bars())[0]


def test_a_hosted_guests_run_all_uses_curios_results_and_makes_no_copy(
    app_frontend: "FrontendPage",
    current_server: str,
    browser,
):
    """The page notes each run of the chart in the dataflow's history, which
    is the guest's copy's: it makes none for that either."""
    assert allow_guest_login_env(), "this stack turns guest login off, so it has no hosted guest"
    dataflow = _curios_bars(current_server)
    context = browser.new_context(reduced_motion="reduce")
    try:
        theirs = context.new_page()
        theirs.add_init_script(KEEP_VEGA_VIEWS_INIT)
        runs = SandboxRuns(theirs)
        with theirs.expect_response(
            lambda answer: answer.request.method == "POST" and answer.url.endswith(f"/history/nodes/{CHART_ID}/runs"),
            timeout=300000,
        ) as noted:
            theirs.goto(f"{app_frontend.base_url}/dataflow/{dataflow}", timeout=120000)
            theirs.locator('[data-curio-room-role="owner"]').wait_for(state="attached", timeout=60000)
            _wait_for_bars(theirs, ANAS, "Curio's dataflow, opened by a guest")
            run_all_and_wait(theirs, timeout_ms=180000)
        _run_this_node(theirs, BARS_ID)
        _wait_for_bars(theirs, ANAS, "After the guest's Run All and Run this node")
        wait_for_changes_kept(theirs)
        token = next(cookie["value"] for cookie in context.cookies() if cookie["name"] == "session_token")
        own = named_dataflow(current_server, token, dataflow)

        def has_a_copy() -> bool:
            return api_json(f"{current_server}/api/projects/{dataflow}/history", token, dataflow=own)["kept"]

        assert own != dataflow and noted.value.status == 201
        assert runs.stop() == [], "the guest's page computed a node that Curio ran and nothing changed since"
        assert not has_a_copy(), "a guest who changed nothing has a copy of the dataflow"

        set_node_code(theirs, BARS_ID, BENS_CODE)
        runs = SandboxRuns(theirs)
        run_all_and_wait(theirs, timeout_ms=180000)
        _wait_for_bars(theirs, BENS, "After the guest changed the code")
        assert runs.stop() == [BARS_ID] and has_a_copy()
    finally:
        context.close()
