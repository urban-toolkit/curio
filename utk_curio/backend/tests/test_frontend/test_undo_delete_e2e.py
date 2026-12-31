"""Playwright E2E: a deleted node comes back with Undo, as the version before the delete.

A delete says what it took out, "Deleted "Parks"", with Undo, until the next
change of the canvas, by anyone. Undo puts back the version before it, in the
history the dataflow has:

1. A join whose code was typed loses its first input. The delete moves its
   other input up a circle and renumbers its code, all in one version. Undo
   brings back the node, its connections, the code, the circles and the
   results, with no run, and the Provenance drawer lists the version put back.
   So do the same delete, made again, and its Undo. A reload finds the results
   too.
2. Two people on one dataflow: the other tab sees the node go and come back,
   and what the other person changes next takes the message away.
3. A dataflow not saved yet: its history, the browser's, goes back to the
   version before. Its first Play saves it, and the message is still good.
4. A chat with the agent on a node is lost with it, so deleting that node asks
   first, once for all that is selected.
5. A chart draws its input by itself as its dataflow opens and as it comes back.
   Nobody ran it, so its Provenance lists the plays alone.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_undo_delete_e2e.py -v
"""
from __future__ import annotations

import json
import re
import sys
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_collaboration_doc_e2e import (  # noqa: F401 - room is a fixture
    CODE_NODE, EDITOR, OWNER, SPEC_NODE, _type_in, room,
)
from .utils import (
    api_json,
    assert_vega_canvas_rendered,
    dismiss_toasts,
    node_execution_timeout_ms,
    node_locator,
    play_node,
    read_node_code,
    read_node_output_text,
    require_owner_view,
    run_node_and_wait,
    script_agent_replies,
    select_node,
    set_node_code,
    stub_db_login,
    stub_login_and_enter_workflow,
    upload_workflow,
    use_scripted_llm,
    wait_for_changes_kept,
    wait_for_node_done,
)
from .walkthroughs.steps import (
    PROVENANCE_ITEM, PROVENANCE_PANEL, await_canvas_nodes, await_drawer_at_rest, await_provenance_history, canvas_graph,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

NODE_TYPE = "curio.builtin/python-computation"
CHART_TYPE = "curio.builtin/vis-vega"
PARKS, TREES, JOIN, CHART = "undo-parks", "undo-trees", "undo-join", "undo-chart"

#: The join's code as a person types it, and once its first input is gone.
TYPED = "a = [!! input_0 !!]\nb = [!! input_1 !!]\nprint(f'<<{a}|{b}>>')\nreturn a + b\n"
RENUMBERED = TYPED.replace("input_0", "input_?").replace("input_1", "input_0")
PRINTED = "<<11|31>>"

#: The version the Provenance drawer marks as on the canvas.
ON_THE_CANVAS = f'{PROVENANCE_ITEM}[data-provenance-current="true"]'

ASSISTANT = "agent.curio.node-builder@1"


def _spec() -> dict:
    def node(node_id: str, title: str, x: int, y: int, content: str) -> dict:
        return {"id": node_id, "type": NODE_TYPE, "x": x, "y": y, "content": content, "title": title}

    def edge(source: str, handle: str) -> dict:
        return {"id": f"{source}-{JOIN}", "source": source, "target": JOIN, "sourceHandle": "out", "targetHandle": handle}

    return {"name": "Undone delete", "dataflow": {
        "name": "Undone delete",
        "nodes": [node(PARKS, "Parks", 0, 0, "return 11\n"), node(TREES, "Trees", 0, 420, "return 31\n"),
                  node(JOIN, "Join", 700, 200, "return 0\n")],
        "edges": [edge(PARKS, "in"), edge(TREES, "in_1")],
    }}


def _spec_of_a_chart() -> dict:
    """A table of three parks' trees, and a chart of it that nobody has written:
    it draws the starter Curio chooses for the table."""
    spec = _spec()
    flow = spec["dataflow"]
    parks, _trees, join = flow["nodes"]
    table = 'import pandas as pd\nreturn pd.DataFrame({"park": ["Union", "Skinner", "Sheridan"] * 4, "trees": range(12)})\n'
    flow["nodes"] = [{**parks, "content": table},
                     {**join, "id": CHART, "type": CHART_TYPE, "title": "Trees by park", "content": ""}]
    flow["edges"] = [{**flow["edges"][0], "id": f"{PARKS}-{CHART}", "target": CHART}]
    return spec


def _message(page, words: str):
    """The delete's message, saying *words*."""
    return page.locator('[aria-label="Notifications"] [role="status"]').filter(has_text=words)


def _undo(page, words: str) -> None:
    _message(page, words).get_by_role("button", name="Undo", exact=True).click()
    _message(page, words).wait_for(state="detached", timeout=10000)


def _gone(page, *node_ids: str) -> None:
    for node_id in node_ids:
        node_locator(page, node_id).wait_for(state="detached", timeout=15000)


def _back(page, *node_ids: str) -> None:
    for node_id in node_ids:
        node_locator(page, node_id).wait_for(state="visible", timeout=15000)


def _circles(page, node_id: str) -> list[str]:
    return page.evaluate(
        """(id) => Array.from(document.querySelectorAll(
            `.react-flow__node[data-id="${id}"] .react-flow__handle.target`)).map((h) => h.getAttribute("data-handleid"))""",
        node_id,
    )


def _inputs(page, node_id: str) -> dict:
    return page.evaluate(
        """(id) => Object.fromEntries(window.__curio_reactFlow.getEdges()
            .filter((e) => e.target === id).map((e) => [e.source, e.targetHandle]))""",
        node_id,
    )


def _waits(page, read, expected, what: str, timeout_ms: int = 15000) -> None:
    found = read()
    for _ in range(timeout_ms // 100):
        if found == expected:
            break
        page.wait_for_timeout(100)
        found = read()
    assert found == expected, f"{what}: {found!r}, not {expected!r}"


def _executed(page) -> set[str]:
    """The nodes marked as holding a result of what they are now."""
    return set(page.evaluate(
        """() => Array.from(document.querySelectorAll('.react-flow__node'))
            .filter((el) => el.querySelector('[data-tooltip="Executed"]')).map((el) => el.dataset.id)"""))


def _runs_asked(page) -> list[str]:
    """The runs the page asks the server for from now on."""
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url)
            if request.method == "POST" and re.search(r"/api/runs|/process(Python|JavaScript)Code|/history/nodes/[^/]+/runs", request.url)
            else None)
    return asked


def _open_versions(page):
    page.get_by_role("button", name="View menu", exact=True).click()
    page.get_by_test_id("provenance-menu-item").click()
    panel = page.locator(PROVENANCE_PANEL)
    panel.wait_for(state="visible", timeout=20000)
    await_drawer_at_rest(page)
    await_provenance_history(page)
    return panel


def test_a_joins_first_input_comes_back_with_its_results_as_the_version_before(
    app_frontend: "FrontendPage", current_server: str, page,
):
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page, frontend_url=app_frontend.base_url, backend_url=current_server,
        name="Undone Delete", username="undo_delete_join", project_name="Undone delete", project_spec=_spec(),
    )
    require_owner_view(page)
    _back(page, PARKS, TREES, JOIN)
    set_node_code(page, JOIN, TYPED)
    run_node_and_wait(page, JOIN, node_type=NODE_TYPE)
    assert PRINTED in read_node_output_text(page, JOIN)
    _waits(page, lambda: _executed(page), {PARKS, TREES, JOIN}, "the nodes that ran")
    dismiss_toasts(page)
    wait_for_changes_kept(page)
    base, token = f"{current_server}/api/projects/{session['project']['id']}", session["token"]
    before = api_json(base, token)["spec"]["dataflow"]
    asked = _runs_asked(page)

    # Twice: the second delete rewrites the join's code to what the first did.
    for when in ("the delete", "the delete made again"):
        was = api_json(f"{base}/history", token)

        # One version, the join's code in it.
        select_node(page, PARKS)
        page.keyboard.press("Delete")
        _gone(page, PARKS)
        _message(page, 'Deleted "Parks"').wait_for(state="visible", timeout=10000)
        _waits(page, lambda: _inputs(page, JOIN), {TREES: "in"}, f"the join's one input moved up ({when})")
        _waits(page, lambda: read_node_code(page, JOIN), RENUMBERED, f"the join's code once its first input is gone ({when})")
        assert JOIN not in _executed(page), f"{when}: the join still shows a result of the two inputs it had"
        wait_for_changes_kept(page)
        made = api_json(f"{base}/history", token)["versions"][len(was["versions"]):]
        assert [(v["kind"], v["what"]) for v in made] == [("graph", "Node deleted")], (when, made)

        # Undo: everything as it was, the message gone, and nothing ran.
        _undo(page, 'Deleted "Parks"')
        _back(page, PARKS)
        _waits(page, lambda: _inputs(page, JOIN), {PARKS: "in", TREES: "in_1"}, f"the join's inputs ({when})")
        _waits(page, lambda: read_node_code(page, JOIN), TYPED, f"the join's code ({when})")
        _waits(page, lambda: _circles(page, JOIN), ["in", "in_1", "in_2"], f"the join's circles ({when})")
        _waits(page, lambda: _executed(page), {PARKS, TREES, JOIN}, f"the nodes whose results hold again ({when})")
        assert PRINTED in read_node_output_text(page, JOIN)
        wait_for_changes_kept(page)
        assert asked == [], f"{when}: its Undo ran something: {asked}"
        now = api_json(base, token)["spec"]["dataflow"]
        assert [now[part] for part in ("nodes", "edges")] == [before[part] for part in ("nodes", "edges")], when

        # The history: the version before the delete, put back, and on the canvas.
        history = api_json(f"{base}/history", token)
        made = history["versions"][len(was["versions"]):]
        assert [(v["kind"], v.get("restores")) for v in made] == [("graph", None), ("putBack", was["head"])], (when, made)
        assert (made[1]["parent"], history["head"]) == (was["head"], made[1]["id"]), when
    _open_versions(page)
    expect(page.locator(ON_THE_CANVAS)).to_contain_text(re.compile(r"Put back version \d+"))

    # A reload finds the results where they were, and runs nothing.
    page.goto(f"{app_frontend.base_url}/dataflow/{session['project']['id']}")
    _back(page, PARKS, TREES, JOIN)
    _waits(page, lambda: _executed(page), {PARKS, TREES, JOIN}, "the results after a reload",
           timeout_ms=node_execution_timeout_ms(NODE_TYPE))
    assert asked == [], f"the reload ran something: {asked}"


def test_undo_reaches_the_other_tab_and_the_other_persons_next_change_ends_it(room):  # noqa: F811 - the fixture
    owner = room.person(OWNER, "Doc Owner", owns=True)
    editor = room.person(EDITOR, "Doc Editor")
    room.invite(EDITOR)
    room.open(owner)
    room.open(editor)

    def deletes() -> None:
        node_locator(owner, SPEC_NODE).hover()
        node_locator(owner, SPEC_NODE).locator('[data-tooltip*="Delete node" i]').first.click()
        _gone(owner, SPEC_NODE)
        _message(owner, "Deleted").wait_for(state="visible", timeout=10000)
        _gone(editor, SPEC_NODE)

    deletes()
    assert _message(editor, "Deleted").count() == 0, "the other tab offers to undo what its person did not delete"
    _undo(owner, "Deleted")
    _back(owner, SPEC_NODE)
    _back(editor, SPEC_NODE)
    assert read_node_code(editor, SPEC_NODE) == "y = 2\n"

    # The editor types on: the owner's message goes, and the line stays.
    deletes()
    _type_in(editor, CODE_NODE, "# the editor's line")
    _message(owner, "Deleted").wait_for(state="detached", timeout=15000)
    _waits(owner, lambda: "# the editor's line" in read_node_code(owner, CODE_NODE), True, "the editor's line on the owner's canvas")
    assert node_locator(owner, SPEC_NODE).count() == 0


def test_a_dataflow_not_saved_yet_goes_back_to_the_version_before_the_delete(
    app_frontend: "FrontendPage", current_server: str, page, tmp_path,
):
    page.emulate_media(reduced_motion="reduce")
    stub_db_login(page, app_frontend.base_url, current_server, name="Undone Delete", username="undo_delete_unsaved")
    page.goto(f"{app_frontend.base_url}/dataflow/new", timeout=120000)
    page.locator("#tools-menu").wait_for(state="visible", timeout=45000)
    require_owner_view(page)
    spec_file = tmp_path / "undone.json"
    spec_file.write_text(json.dumps(_spec()), encoding="utf-8")
    upload_workflow(page, app_frontend, str(spec_file), 3)
    assert "/dataflow/new" in page.url, page.url
    set_node_code(page, JOIN, TYPED)
    dismiss_toasts(page)
    whole = canvas_graph(page)

    def current_version() -> str:
        panel = _open_versions(page)
        found = page.locator(ON_THE_CANVAS).get_attribute("data-provenance-item")
        page.get_by_role("button", name="Close Dataflow provenance", exact=True).click()
        panel.wait_for(state="detached", timeout=20000)
        return found

    version = current_version()
    node_locator(page, PARKS).hover()
    node_locator(page, PARKS).locator('[data-tooltip*="Delete node" i]').first.click()
    _gone(page, PARKS)
    _waits(page, lambda: read_node_code(page, JOIN), RENUMBERED, "the join's code once its first input is gone")
    _undo(page, 'Deleted "Parks"')
    _back(page, PARKS)
    await_canvas_nodes(page, whole["nodes"])
    assert canvas_graph(page) == whole
    _waits(page, lambda: _inputs(page, JOIN), {PARKS: "in", TREES: "in_1"}, "the join's inputs")
    _waits(page, lambda: read_node_code(page, JOIN), TYPED, "the join's code")
    assert current_version() == version, "the history is not on the version before the delete"
    assert "/dataflow/new" in page.url, page.url

    # The first Play saves the dataflow, which changes nothing on the canvas.
    select_node(page, PARKS)
    page.keyboard.press("Delete")
    _gone(page, PARKS)
    run_node_and_wait(page, TREES, node_type=NODE_TYPE)
    page.wait_for_url(re.compile(r".*/dataflow/[0-9a-f-]{36}$"), timeout=60000)
    wait_for_changes_kept(page)
    _undo(page, 'Deleted "Parks"')
    _back(page, PARKS)
    _waits(page, lambda: _inputs(page, JOIN), {PARKS: "in", TREES: "in_1"}, "the join's inputs in the saved dataflow")
    _waits(page, lambda: read_node_code(page, JOIN), TYPED, "the join's code in the saved dataflow")
    assert TREES in _executed(page), "the node that ran since lost its result"


def test_a_chart_comes_back_drawn_and_lists_the_plays_alone(
    app_frontend: "FrontendPage", current_server: str, page,
):
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page, frontend_url=app_frontend.base_url, backend_url=current_server,
        name="Undone Delete", username="undo_delete_chart", project_name="Undone delete", project_spec=_spec_of_a_chart(),
    )
    require_owner_view(page)
    project, token = session["project"]["id"], session["token"]

    def runs() -> list[str]:
        """When each of the chart's entries began, as its Provenance lists them."""
        listed = api_json(f"{current_server}/api/projects/{project}/history/nodes/{CHART}", token)["entries"]
        return [entry["startTime"][:19] for entry in listed]

    def plays() -> None:
        """Play the chart and wait for that run's entry, which is sent after any before it."""
        pressed = page.evaluate("() => new Date().toISOString().slice(0, 19)")
        play_node(page, CHART)
        wait_for_node_done(page, CHART, node_type=CHART_TYPE)
        assert_vega_canvas_rendered(page, CHART)
        _waits(page, lambda: any(began >= pressed for began in runs()), True, "the play's entry in the chart's Provenance")

    _back(page, PARKS, CHART)
    plays()
    played = runs()
    assert len(played) == 1, played

    # The chart draws itself as the dataflow opens.
    page.goto(f"{app_frontend.base_url}/dataflow/{project}")
    _back(page, PARKS, CHART)
    assert_vega_canvas_rendered(page, CHART, timeout=90000)

    # And as it comes back.
    dismiss_toasts(page)
    select_node(page, CHART)
    page.keyboard.press("Delete")
    _gone(page, CHART)
    _undo(page, 'Deleted "Trees by park"')
    _back(page, CHART)
    assert_vega_canvas_rendered(page, CHART, timeout=60000)

    plays()
    assert runs()[:-1] == played, f"the chart lists runs nobody made: {runs()}, played at {played} and last"


def test_deleting_a_node_whose_agent_has_a_chat_asks_once_for_all_that_is_selected(
    app_frontend: "FrontendPage", current_server: str, page,
):
    page.emulate_media(reduced_motion="reduce")
    session = stub_db_login(
        page, app_frontend.base_url, current_server, name="Undone Delete", username="undo_delete_chat",
        project_name="Undone delete", project_spec=_spec(),
    )
    token, project = session["token"], session["project"]["id"]
    agents = f"{current_server}/api/agents/projects/{project}"
    use_scripted_llm(current_server, token)
    api_json(f"{agents}/install", token, method="POST", payload={"coord": ASSISTANT})
    attached = api_json(f"{agents}/attachments", token, method="POST",
                        payload={"coord": ASSISTANT, "target": {"kind": "node", "targetId": PARKS}})
    script_agent_replies(current_server, "It returns 11.", dataflow=project)
    api_json(f"{agents}/attachments/{attached['attachmentId']}/run", token, method="POST",
             payload={"message": "What does this node do?"}, timeout=180)

    page.goto(f"{app_frontend.base_url}/dataflow/{project}")
    require_owner_view(page)
    _back(page, PARKS, TREES, JOIN)
    page.locator(f'.react-flow__node[data-id="{PARKS}"]').get_by_role("button", name=re.compile("Node Builder")).first.wait_for(
        state="visible", timeout=30000)

    def presses_delete_on_both():
        select_node(page, TREES)
        modifier = "Meta" if sys.platform == "darwin" else "Control"
        page.keyboard.down(modifier)
        select_node(page, PARKS)
        page.keyboard.up(modifier)
        page.keyboard.press("Delete")
        dialog = page.get_by_role("dialog")
        dialog.wait_for(state="visible", timeout=10000)
        return dialog

    # Kept: neither goes.
    dialog = presses_delete_on_both()
    expect(dialog).to_contain_text("Delete the chat too?")
    expect(dialog).to_contain_text("The chat with Node Builder goes with these nodes, and Undo does not bring it back.")
    dialog.get_by_role("button", name="Keep", exact=True).click()
    dialog.wait_for(state="detached", timeout=10000)
    assert canvas_graph(page) == {"nodes": 3, "edges": 2}

    # Deleted: both, in one delete, which one Undo takes back.
    presses_delete_on_both().get_by_role("button", name="Delete", exact=True).click()
    _gone(page, PARKS, TREES)
    _undo(page, "Deleted 2 nodes")
    _back(page, PARKS, TREES)
    _waits(page, lambda: _inputs(page, JOIN), {PARKS: "in", TREES: "in_1"}, "the join's inputs")

    # The chat is gone, as said: the node goes at once now.
    node_locator(page, TREES).hover()
    node_locator(page, TREES).locator('[data-tooltip*="Delete node" i]').first.click()
    _gone(page, TREES)
    assert page.get_by_role("dialog").count() == 0
