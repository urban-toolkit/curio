"""Playwright E2E: an agent calls the tools of a package its dataflow uses.

The dataflow uses the test package (``_support/tools_test_package.py``). A
loader hands six sidewalks, each named by its ``segment_id``, to a Map Editor
whose one edit draws a seventh, and the Map Editor feeds a map of them. Only the
loader ran, so the drawn line is one the tool alone puts there.

On Curio's scripted model the View Analyst counts the rows of what the loader
gave with the package's ``count``, finds the lines shorter than 45 m with its
``short-lines``, and selects two of the three with ``view.select``. The chat
shows the card the package's function gave, with the package's name, and the
change of the selection. The next message's request says what the call found,
and holds none of its rows.

Asked to take the short lines out but one, it calls ``drop-short``, whose edits
go into the Map Editor's list after the line drawn there. The chat shows them on
one card, under the title the package's function gave, with the package's name,
what it left and an Undo for each line, which brings that line back.

Asked for three things at once, it selects the short lines in the map with
``pick-short``, has ``drop-short`` save the lines, which turns on the Map Editor's
Save output, and sets a number of the loader to its rows with ``set-to-count``.
Each has a card with the package's name, whose Undo takes that change back.

Those run on the stack without accounts too, for its one local user, whose
sandbox makes each call in a process of its own. The last one goes over the
backend's routes, with no page: Bob, an editor Ana invited, asks the agent on her
dataflow, which calls the tools of the package she added on what he ran. The
history names the change after him, and she undoes it.
"""

from __future__ import annotations

import json
import re
import uuid

import pytest
from playwright.sync_api import expect

from utk_curio.backend.tests._support import tools_test_package as line_tools

from .test_agent_view_select_e2e import AGENT, AGENT_NAME, _edge, _node, open_chat
from .test_map_edits_e2e import EDIT_TYPE, MAP_TYPE, NOTE, _edits_of, _wait_for_count_of_edits
from .test_map_network_tools_e2e import _at
from .test_package_export_import import uninstall_packages  # noqa: F401 - a fixture of this test
from .utils import (
    SESSION_COOKIE_NAME,
    api_json,
    auth_enabled_env,
    captured_agent_prompts,
    catalog_test_package,
    node_locator,
    run_node_and_wait,
    script_agent_replies,
    stub_db_login,
    stub_db_user,
    use_scripted_llm,
)

NAME = "The View Analyst finds short sidewalks"
WALKS, EDIT, MAP = "tools-walks", "tools-edit", "tools-map"
KEY, LAYER = "segment_id", "input_0"
#: The sidewalks by their corners on the grid: a step east is about 41 m and a
#: step north about 44 m.
CORNERS = {
    "w1": ((0, 0), (6, 0)), "w2": ((6, 0), (6, 6)), "w3": ((0, 0), (0, 6)), "w4": ((0, 6), (1, 6)),
    "w5": ((6, 6), (6.1, 6)), "w6": ((1, 6), (6, 6)),
}
#: The line the Map Editor draws, about 22 m.
DRAWN, DRAWN_LINE = "new-1", [_at(3, 0), _at(3, 0.5)]
#: The lines shorter than 45 m, with their kinds, in the order the tool lists
#: them; and the two an agent selects by their kind.
SHORT = [("w4", "short"), ("w5", "tiny"), (DRAWN, "short")]
PICKED = ["w4", DRAWN]

#: A number of the loader's, which its code does not read.
MOST = {"name": "most", "type": "number", "label": "Most", "default": 2}
WALKS_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import LineString\n"
    f"lines = {({name: [_at(*corner) for corner in corners] for name, corners in CORNERS.items()})!r}\n"
    f'return gpd.GeoDataFrame({{"{KEY}": list(lines)}}, geometry=[LineString(line) for line in lines.values()], crs=4326)\n'
)
EDIT_CODE = NOTE + "return curio_edit_features(input_0, [\n    " + json.dumps({
    "op": "add", "id": DRAWN, "geometry": {"type": "LineString", "coordinates": DRAWN_LINE}, "crs": "EPSG:4326",
    "values": {},
}) + f',\n], key="{KEY}", layer="{LAYER}")\n'
MAP_SPEC = json.dumps({"map": {"layerRefs": [
    {"dataRef": f"[!! input_0:{LAYER} !!]", "title": "Sidewalks", "isPick": True, "selectFields": [KEY]},
]}}, indent=2)

ASKED, SAID = "Which sidewalks are short?", "Three of the seven sidewalks are short, and I selected the two longer than 4.5 m."
#: What the agent is asked to change, and what it says of it.
TAKE, TAKEN = "Take the short ones out, but keep w4.", "Two of the three are out, and w4 stays."
MAKE, MADE = "Select the short ones, save the lines and note how many I loaded.", "All three are done, and Most is 6 now."


def _spec() -> dict:
    return {"dataflow": {
        "name": NAME, "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": [
            {**_node(WALKS, "curio.builtin/data-loading", 0, 0, WALKS_CODE), "title": "Sidewalks",
             "metadata": {"keywords": [], "widgets": [MOST]}},
            {**_node(EDIT, EDIT_TYPE, 700, 0, EDIT_CODE), "title": "Map Editor"},
            {**_node(MAP, MAP_TYPE, 1400, 0, MAP_SPEC), "title": "Sidewalk map"},
        ],
        "edges": [_edge(WALKS, EDIT), _edge(EDIT, MAP)],
    }}


def _signed_in(page, base: str, backend: str) -> tuple[str, str]:
    """The username and the token of whoever opens the dataflow in *page*: an
    account of the test's own, or the one local user of a stack without."""
    if auth_enabled_env():
        username = f"package_tools_{uuid.uuid4().hex[:8]}"
        login = stub_db_login(page, frontend_url=base, backend_url=backend, username=username, name="Ana")
        return username, login["token"]
    signed_in = api_json(f"{backend}/api/auth/signin/auto-guest", "", method="POST", payload={})
    return signed_in["user"]["username"], signed_in["token"]


def _call(tool: str, params: dict) -> str:
    """The model's reply that calls *tool* with *params*, as the fenced protocol carries it."""
    return "```curio.v1\n" + json.dumps({"toolRequest": {"tool": tool, "params": params}}) + "\n```"


def _last_request(backend: str, dataflow: str) -> list[tuple[str, str]]:
    """The messages the model read last in the turn, each its role and its
    text: the most of any request, since the chat's title is asked for alone."""
    messages = max(captured_agent_prompts(backend, dataflow=dataflow), key=len)
    return [(message["role"], str(message.get("content"))) for message in messages]


def _answer(request: list[tuple[str, str]], tool: str, status: str = "ok") -> str:
    """What the one call of *tool* that ended *status* answered, as *request* holds it."""
    frame = f"[tool result] {tool}: {status}\n"
    [answer] = [text[len(frame):] for _role, text in request if text.startswith(frame)]
    return answer


@pytest.fixture()
def dataflow(app_frontend, current_server: str, page, uninstall_packages):  # noqa: F811 - a fixture's name
    """The dataflow with the package and the agent on it, open in *page*: its id."""
    base, backend = app_frontend.base_url, current_server
    page.emulate_media(reduced_motion="reduce")
    with catalog_test_package(backend, line_tools.LINE_TOOLS):
        username, token = _signed_in(page, base, backend)
        project = api_json(f"{backend}/api/testing/stub-project", token, method="POST",
                           payload={"username": username, "name": NAME, "spec": _spec()})["id"]
        uninstall_packages(token, line_tools.LINE_TOOLS, project)
        api_json(f"{backend}/api/packages/projects/{project}/install", token, method="POST",
                 payload={"dirName": line_tools.LINE_TOOLS})
        use_scripted_llm(backend, token)
        agents = f"{backend}/api/agents/projects/{project}"
        api_json(f"{agents}/install", token, method="POST", payload={"coord": AGENT})
        api_json(f"{agents}/attachments", token, method="POST", payload={"coord": AGENT, "target": {"kind": "canvas"}})
        page.goto(f"{base}/dataflow/{project}", timeout=120000)
        for node_id in (WALKS, EDIT, MAP):
            node_locator(page, node_id).wait_for(timeout=45000)
        page.locator('[data-curio-room-role="owner"]').wait_for(state="attached", timeout=30000)
        yield project


def _ask(page, message: str, answer: str):
    """Ask the agent *message* in its chat, and wait for the words *answer*; return the chat."""
    panel = open_chat(page, AGENT_NAME)
    panel.get_by_role("textbox", name=re.compile(r"^Message ")).fill(message)
    panel.get_by_role("button", name="Send", exact=True).click()
    expect(panel.get_by_text(answer, exact=True)).to_be_visible(timeout=90000)
    return panel


def test_an_agent_calls_a_packages_tools_and_the_chat_shows_what_they_found(dataflow, current_server, page):
    run_node_and_wait(page, WALKS)
    script_agent_replies(
        current_server, _call(line_tools.COUNT, {"nodeId": WALKS}), _call(line_tools.SHORT_LINES, {"nodeId": MAP, "under": 45}),
        _call("view.select", {"nodeId": MAP, "problems": {"tool": line_tools.SHORT_LINES, "under": 45, "kinds": ["short"]}}),
        SAID, dataflow=dataflow)
    panel = _ask(page, ASKED, SAID)

    # The one call that gave a card has it, and the selection its change.
    card = panel.locator("[data-curio-package-tool]")
    expect(card).to_have_count(1)
    for text in ("3 short lines of 7", f"from {line_tools.LINE_TOOLS_NAME}"):
        expect(card.get_by_text(text, exact=True)).to_be_visible()
    expect(card.get_by_role("listitem")).to_have_text(["ShortUnder 45 m.2", "TinyUnder 4.5 m.1"])
    change = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
    expect(change.get_by_text(re.compile(rf"^Selected {len(PICKED)} segments in "))).to_be_visible(timeout=60000)

    # What the model read: the loader's rows, and the layer's with the drawn line.
    request = _last_request(current_server, dataflow)
    assert json.loads(_answer(request, line_tools.COUNT)) == {
        "summary": f"{len(CORNERS)} rows. Read from the dataflow's last results.", "nodeId": WALKS, "source": "last"}
    found = json.loads(_answer(request, line_tools.SHORT_LINES))
    assert found["summary"] == ("3 of 7 lines are shorter than 45 metres. Read from the dataflow's last results, with the "
                                "edits switched on in Map Editor (1).")
    assert {key: found[key] for key in ("nodeId", "layer", "key", "selects", "next")} == {
        "nodeId": MAP, "layer": LAYER, "key": KEY, "selects": KEY, "next": None}
    assert [(row["line"], row["kind"]) for row in found["found"]] == SHORT
    selected = _answer(request, "view.select", "applied")
    assert ", ".join(json.dumps(line) for line in PICKED) in selected, selected

    # The next message's request says what the call found, and holds none of its rows.
    script_agent_replies(current_server, "Any time.", dataflow=dataflow)
    _ask(page, "Thank you.", "Any time.")
    [said] = [text for role, text in _last_request(current_server, dataflow) if role == "assistant"]
    assert said.startswith(SAID) and f"[This turn called {line_tools.SHORT_LINES} with " in said, said
    assert "It found 3 lines shorter than 45 metres, of 7." in said and '"metres"' not in said, said


def _listed(page, count: int, what: str) -> list[tuple]:
    """What each edit of the Map Editor's list does, to which lines, once it
    holds *count* of them."""
    code, _keywords = _wait_for_count_of_edits(page, EDIT, count, what)
    return [(edit["op"], edit["ids"] if "ids" in edit else edit["id"]) for edit in _edits_of(code)[0]]


def test_an_agent_changes_lines_with_a_packages_tool_and_its_card_brings_each_back(dataflow, current_server, page):
    run_node_and_wait(page, WALKS)
    script_agent_replies(
        current_server, _call(line_tools.DROP_SHORT, {"nodeId": MAP, "under": 45, "keep": ["w4"]}), TAKEN, dataflow=dataflow)
    panel = _ask(page, TAKE, TAKEN)

    title = "2 short lines taken out of Map Editor"
    card = panel.get_by_role("group", name=f"Change: {title}", exact=True)
    for text in (title, f"from {line_tools.LINE_TOOLS_NAME}", f"2 edits in its list, each labelled {AGENT_NAME}.",
                 "Left as they are: w4 kept, as asked."):
        expect(card.get_by_text(text, exact=True)).to_be_visible(timeout=60000)
    rows = card.get_by_role("listitem")
    expect(rows).to_have_text(["Took out w5Undo", f"Took out {DRAWN}Undo"])
    drawn, first, second = ("add", DRAWN), ("remove", ["w5"]), ("remove", [DRAWN])
    assert _listed(page, 3, "the change") == [drawn, first, second]
    answer = json.loads(_answer(_last_request(current_server, dataflow), line_tools.DROP_SHORT, "applied"))
    assert answer["summary"].startswith("2 of 2 lines shorter than 45 metres taken out. "), answer
    assert answer["left"] == [{"lines": ["w4"], "why": "kept, as asked"}]

    card.get_by_role("button", name=f"Undo: Took out {DRAWN}", exact=True).click()
    expect(rows).to_have_text(["Took out w5Undo", f"Took out {DRAWN}Undone"], timeout=30000)
    assert _listed(page, 2, "the Undo of one line") == [drawn, first]

    card.get_by_role("button", name="Undo: Took out w5", exact=True).click()
    expect(rows).to_have_text(["Took out w5Undone", f"Took out {DRAWN}Undone"], timeout=30000)
    assert _listed(page, 1, "the Undo of the other") == [drawn]


def _held(page, backend: str, dataflow: str) -> tuple:
    """What an agent changes with the other tools, as *dataflow* holds it now
    for whoever opened it in *page*: the lines selected in the map, whether the
    Map Editor saves its output, and the loader's number."""
    from utk_curio.backend.app.collaboration import shared_selections

    [token] = [cookie["value"] for cookie in page.context.cookies() if cookie["name"] == SESSION_COOKIE_NAME]
    spec = api_json(f"{backend}/api/projects/{dataflow}", token)["spec"]
    nodes = {node["id"]: node for node in spec["dataflow"]["nodes"]}
    selected = [value for entry in shared_selections.entries(nodes[MAP].get("metadata")).values() for value in entry["values"]]
    [widget] = nodes[WALKS]["metadata"]["widgets"]
    return selected, bool(nodes[EDIT].get("saveOutputDataset")), widget.get("value", widget["default"])


def test_a_packages_tools_select_save_and_set_and_each_card_takes_its_change_back(dataflow, current_server, page):
    run_node_and_wait(page, WALKS)
    before = _held(page, current_server, dataflow)
    script_agent_replies(
        current_server, _call(line_tools.PICK_SHORT, {"nodeId": MAP, "under": 45}),
        _call(line_tools.DROP_SHORT, {"nodeId": MAP, "save": True}),
        _call(line_tools.SET_TO_COUNT, {"nodeId": WALKS, "widget": MOST["name"]}), MADE, dataflow=dataflow)
    panel = _ask(page, MAKE, MADE)

    short = [line for line, _kind in SHORT]
    assert (before, _held(page, current_server, dataflow)) == (([], False, 2), (short, True, len(CORNERS)))
    request = _last_request(current_server, dataflow)
    for tool, said in ((line_tools.PICK_SHORT, "3 lines shorter than 45 metres selected. "),
                       (line_tools.SET_TO_COUNT, "most is 6 now. ")):
        assert json.loads(_answer(request, tool, "applied"))["summary"].startswith(said), request

    cards = panel.get_by_role("group", name=re.compile(r"^Change: "))
    expect(cards).to_have_count(3, timeout=60000)
    for title in ("Selected 3 segments in Sidewalk map", "Turned on Save output of Map Editor",
                  "Changed the settings of Sidewalks"):
        card = cards.filter(has=page.get_by_text(title, exact=True))
        expect(card.get_by_text(f"from {line_tools.LINE_TOOLS_NAME}", exact=True)).to_be_visible()
        card.get_by_role("button", name="Undo", exact=True).click()
        expect(card.get_by_text("Undone", exact=True)).to_be_visible(timeout=30000)
    assert _held(page, current_server, dataflow) == before


@pytest.mark.accounts
def test_an_editors_agent_calls_the_tools_of_the_package_the_owner_added(current_server, uninstall_packages):  # noqa: F811
    backend, suffix = current_server, uuid.uuid4().hex[:8]
    with catalog_test_package(backend, line_tools.LINE_TOOLS):
        ana, bob = (stub_db_user(backend, username=f"package_tools_{name.lower()}_{suffix}", name=name)
                    for name in ("Ana", "Bob"))
        hers, his = ana["token"], bob["token"]
        project = api_json(f"{backend}/api/testing/stub-project", hers, method="POST",
                           payload={"username": ana["user"]["username"], "name": NAME, "spec": _spec()})["id"]
        agents = f"{backend}/api/agents/projects/{project}"
        uninstall_packages(hers, line_tools.LINE_TOOLS, project)
        api_json(f"{backend}/api/packages/projects/{project}/install", hers, method="POST",
                 payload={"dirName": line_tools.LINE_TOOLS})
        use_scripted_llm(backend, hers)
        api_json(f"{agents}/install", hers, method="POST", payload={"coord": AGENT})
        attached = api_json(f"{agents}/attachments", hers, method="POST",
                            payload={"coord": AGENT, "target": {"kind": "canvas"}})["attachmentId"]
        api_json(f"{backend}/api/projects/{project}/editors", hers, method="POST",
                 payload={"username": bob["user"]["username"]})
        played = api_json(f"{backend}/processPythonCode", his, method="POST", dataflow=project, timeout=180, payload={
            "code": "".join(f"    {line}\n" for line in WALKS_CODE.split("\n")), "nodeType": "curio.builtin/data-loading",
            "nodeId": WALKS, "dataflowId": project, "input": None})
        assert played.get("output", {}).get("path"), played

        script_agent_replies(
            backend, _call(line_tools.COUNT, {"nodeId": WALKS}),
            _call(line_tools.DROP_SHORT, {"nodeId": MAP, "under": 45, "keep": ["w4"]}), TAKEN, dataflow=project)
        turn = api_json(f"{agents}/attachments/{attached}/run", his, method="POST", timeout=180, payload={"message": TAKE})

        [card] = [part for part in turn["content"] if part["type"] == "change"]
        assert (card["package"], [fix["title"] for fix in card["network"]["fixes"]]) == (
            line_tools.LINE_TOOLS_NAME, ["Took out w5", f"Took out {DRAWN}"])
        assert json.loads(_answer(_last_request(backend, project), line_tools.COUNT))["summary"] == (
            f"{len(CORNERS)} rows. Read from the dataflow's last results.")

        def listed() -> list[str]:
            nodes = api_json(f"{backend}/api/projects/{project}", hers)["spec"]["dataflow"]["nodes"]
            [code] = [node["content"] for node in nodes if node["id"] == EDIT]
            return [edit["op"] for edit in _edits_of(code)[0]]

        assert listed() == ["add", "remove", "remove"]
        versions = api_json(f"{backend}/api/projects/{project}/history", hers)["versions"]
        assert versions[-1]["what"] == f"{AGENT_NAME}, asked by Bob"
        undone = api_json(f"{agents}/attachments/{attached}/changes/{card['changeId']}/undo", hers, method="POST", payload={})
        assert (undone["status"], listed()) == ("undone", ["add"])
