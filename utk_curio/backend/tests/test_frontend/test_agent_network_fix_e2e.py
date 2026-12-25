"""Playwright E2E: the Network Fixer fixes a network of sidewalks from the chat,
the maps of both tabs draw it fixed, one fix is undone, and the network is
committed, saved, and loaded in another dataflow.

The dataflow is test_agent_network_check_e2e.py's: sixteen sidewalks from a
loader, a Map Editor whose one edit is a line Ana drew, and an Autark map it is
linked to. Here the Map Editor is named "Sidewalk network, fixed", and its Save
output is off. Ana owns the dataflow and does the asking; Bob, an editor she
invited, has it open and only looks.

On Curio's scripted model the Network Fixer checks the network, selects the ten
lines of its five problems, then mends four of them in one call of
``network.fix``: the end of Ana's line moves onto the line it stopped short of,
two paths are cut where they cross, a line gets a corner where a path ends on
it, and a line drawn twice goes. It leaves the two paths of a park. The card in
Ana's chat has a row for each fix. The fixes are edits in the Map Editor of both
tabs, after Ana's own and labelled with the agent's name, and both maps draw the
lines they leave. Ana undoes the last fix from its row: both maps draw its line
again, and the other fixes stay as they were.

Commit edits hands those lines on. The agent checks the network again, and finds
only the fix Ana took back and the park's paths. It then turns on the Map
Editor's Save output, which both tabs show. The node's next run keeps the
network in Ana's Data Catalog under the node's name, by which another dataflow
of hers finds it, and the loader there hands on the same lines.

In a scene of its own the agent names the four kinds of those problems and no
line: one call mends them all, both maps draw the lines it leaves, and Undo all
brings back those they drew before.

It fails without a WebGPU adapter, so it runs on test-gpu (runner_split.py).
"""

from __future__ import annotations

import re
import time

import pytest
from playwright.sync_api import expect

from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

from .test_agent_network_check_e2e import (
    AGENT,
    AGENT_NAME,
    DRAWN,
    EDIT,
    KEY,
    LAYER,
    LINES,
    MAP,
    WALKS,
    WRONG,
    _call,
)
from .test_agent_network_check_e2e import _spec as _check_spec
from .test_agent_view_select_e2e import EDITOR_NAME, OWNER_NAME, Dataflow
from .test_computed_dataset_persists_e2e import _install_save_response
from .test_map_edits_e2e import (
    _DRAWN_PARTS_JS,
    EDIT_TYPE,
    RUN_MS,
    _assert_framed,
    _commit,
    _edits_of,
    _map,
    _wait_for_count_of_edits,
    _wait_for_edits,
    _wait_for_lit,
    _wait_for_redraw,
)
from .test_map_network_tools_e2e import _handed_lines
from .test_widget_tags_e2e import _open_tab
from .utils import (
    CARD,
    DRAWER_ROOT,
    accept_confirm_dialog,
    api_json,
    captured_agent_prompts,
    close_tools_palette,
    data_catalog_drawer,
    drag_to_canvas,
    keep_drawing,
    node_locator,
    open_tools_palette,
    play_node_and_wait_for_its_run,
    require_owner_view,
    require_webgpu,
    run_all_and_wait,
    run_node_and_wait,
    save_workflow_test_screenshot,
)

pytestmark = pytest.mark.accounts

FRAMES = "agent-network-fix"
#: The Map Editor's name, by which its saved output is kept.
NETWORK = "Sidewalk network, fixed"
#: The line drawn twice, whose removal Ana undoes.
TWICE = "w14"

#: The fixes the agent asks for in one call, and the places it leaves.
FIXES = [
    {"fix": "snap", "line": DRAWN, "to": "w10"},
    {"fix": "split", "line": "w11", "to": "w12"},
    {"fix": "snap", "to": "w07"},
    {"fix": "remove", "line": TWICE, "to": "w04"},
]
LEFT = [{"lines": ["w15", "w16"], "why": "are paths of a park"}]
#: The card's rows, one for each fix, in its order.
TITLES = [
    f"Snapped the end of {DRAWN} onto w10",
    "Split w11 and w12 where they cross",
    "w07: a corner where 1 line ends on it",
    f"Removed {TWICE}, drawn twice with w04",
]
#: How many edits those fixes are: Ana's line and w10 redrawn, w11 and w12
#: redrawn and a new line from each, w07 redrawn, and w14 removed.
EDITS = 8

FIXES_CARD = f"Change: {len(FIXES)} fixes in {NETWORK}"
SAVE_CARD = f"Change: Turned on Save output of {NETWORK}"

CHECKED = "The sidewalks do not join in five places, and I selected their ten lines on the map."
FIXED = "I fixed four of the five places, and left the paths of the park as they are."
SAVED = "The network has two problems left, and its next run keeps it in your Data Catalog."


def _spec() -> dict:
    """The check scene's dataflow, its Map Editor under the name its network is
    kept by, with its Save output off."""
    spec = _check_spec()
    spec["dataflow"]["name"] = "The Network Fixer fixes a network"
    (editor,) = [node for node in spec["dataflow"]["nodes"] if node["id"] == EDIT]
    editor.update(title=NETWORK, saveOutputDataset=False)
    return spec


def _save_output(page):
    """The toggle of the Map Editor's Save output, in its header."""
    return node_locator(page, EDIT).locator(f"input#save-output-{EDIT}")


def _wait_for_lines(page, lines, what: str) -> None:
    """Wait until *page*'s map draws *lines*, each of them a sidewalk, and no other."""
    expected = sorted(([line, "sidewalk"] for line in lines), key=str)
    drawn = None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        drawn = page.evaluate(_DRAWN_PARTS_JS, {"id": MAP, "table": LAYER, "key": KEY, "part": "f_type"})
        drawn = drawn and sorted(drawn, key=str)
        if drawn == expected:
            return
        page.wait_for_timeout(250)
    raise AssertionError(f"{what}: the map draws {drawn}, not {expected}")


def _shapes(handed: dict) -> dict:
    """Each line a run handed on, by its id: its kind and its shape."""
    return {line: (feature["properties"]["f_type"], feature["geometry"]) for line, feature in handed.items()}


@pytest.fixture()
def dataflow(app_frontend, current_server: str, browser):
    opened = Dataflow(app_frontend.base_url, current_server, browser, "network_fix", AGENT, AGENT_NAME)
    try:
        yield opened
    finally:
        opened.close()


def _open_in_two_tabs(dataflow) -> tuple:
    """The dataflow run in Ana's tab and in Bob's, each map drawing the lines
    as they are before any fix: ``(ana, bob, tabs)``, *tabs* each page with its
    role there and whose tab it is."""
    ana = dataflow.person(dataflow.owner, OWNER_NAME, spec=_spec())
    dataflow.attach_agent()
    bob = dataflow.person(dataflow.editor, EDITOR_NAME)
    dataflow.invite(dataflow.editor)
    tabs = ((ana, "owner", "Ana's tab"), (bob, "editor", "Bob's tab"))
    for page, role, whose in tabs:
        dataflow.open(page, role, (WALKS, EDIT, MAP))
        require_webgpu(page)
        run_all_and_wait(page, timeout_ms=RUN_MS)
        _assert_framed(page, MAP)
        _wait_for_lines(page, [*LINES, DRAWN], f"{whose}, before the fixes")
        expect(_save_output(page)).not_to_be_checked()
    return ana, bob, tabs


def test_the_network_fixer_fixes_a_network_that_is_undone_in_part_committed_saved_and_loaded_elsewhere(dataflow):
    ana, bob, tabs = _open_in_two_tabs(dataflow)

    # 1. Check, then select the lines that need work.
    panel = dataflow.ask(
        ana, "Check the network of sidewalks and select the lines that need work.",
        _call("network.check", {"nodeId": MAP}), _call("view.select", {"nodeId": MAP, "values": WRONG}), CHECKED,
    )
    expect(panel.get_by_text(CHECKED, exact=True)).to_be_visible(timeout=90000)
    for page, _role, whose in tabs:
        _wait_for_lit(page, MAP, WRONG, f"{whose}, after the agent's selection", LAYER, KEY)
        keep_drawing(page, _map(MAP))

    # 2. Fix: the card has a row for each fix, in the call's order, with its own Undo.
    panel = dataflow.ask(
        ana, "Fix them, and leave what is real.",
        _call("network.fix", {"nodeId": MAP, "fixes": FIXES, "left": LEFT}), FIXED,
    )
    card = panel.get_by_role("group", name=FIXES_CARD, exact=True)
    expect(card).to_be_visible(timeout=90000)
    expect(card.get_by_role("listitem")).to_have_text([re.compile(rf"^{re.escape(title)}\s*Undo$") for title in TITLES])
    expect(card.get_by_text(f"{EDITS} edits in its list, each labelled {AGENT_NAME}.", exact=True)).to_be_visible()
    expect(card.get_by_text("Left as they are: w15 and w16 are paths of a park.", exact=True)).to_be_visible()
    expect(panel.get_by_text(FIXED, exact=True)).to_be_visible(timeout=60000)

    # Both tabs' Map Editors hold the same fixes after Ana's own edit, and
    # both maps draw the lines they leave.
    edits = _edits_of(_wait_for_count_of_edits(ana, EDIT, 1 + EDITS, "the fixes, in Ana's tab")[0])[0]
    own, fixes = edits[0], edits[1:]
    assert (own["op"], own["id"]) == ("add", DRAWN) and "label" not in own, own
    assert all(edit["label"].startswith(f"{AGENT_NAME}, ") for edit in fixes), fixes
    _wait_for_edits(bob, EDIT, edits, "the fixes, in Bob's tab")
    cut = [edit["id"] for edit in fixes if edit["op"] == "add"]
    assert len(cut) == 2, fixes
    network = {*LINES, DRAWN, *cut}
    for page, _role, whose in tabs:
        _wait_for_redraw(page, MAP, f"the fixes, in {whose}")
        _wait_for_lines(page, network - {TWICE}, f"{whose}, after the fixes")
        keep_drawing(page, _map(MAP))

    # 3. Undo one fix: its row says so, its edit goes and no other, and its line is back on both maps.
    removal = card.get_by_role("listitem").filter(has_text=TITLES[-1])
    removal.get_by_role("button", name=f"Undo: {TITLES[-1]}", exact=True).click()
    expect(removal).to_have_text(re.compile(rf"^{re.escape(TITLES[-1])}\s*Undone$"), timeout=30000)
    expect(card.get_by_role("button", name=f"Undo all {len(FIXES) - 1}", exact=True)).to_be_visible()
    expect(card.get_by_text(f"{EDITS - 1} edits in its list, each labelled {AGENT_NAME}.", exact=True)).to_be_visible()
    for page, _role, whose in tabs:
        _wait_for_edits(page, EDIT, edits[:-1], f"the Undo, in {whose}")
        _wait_for_redraw(page, MAP, f"the Undo, in {whose}")
        _wait_for_lines(page, network, f"{whose}, after the Undo")
    card.scroll_into_view_if_needed()
    save_workflow_test_screenshot(ana, FRAMES, test_name="fixes-card", fit_reactflow=False, sweep_toasts=True,
                                  clip_selector=f'[role="group"][aria-label="{FIXES_CARD}"]')

    # 4. Commit edits hands those lines on.
    panel.get_by_role("button", name="Close chat").click()
    expect(panel).to_be_hidden(timeout=10000)
    _open_tab(ana, EDIT, "output")
    _commit(ana, EDIT, [EDIT], [MAP], below=1)
    committed = _shapes(_handed_lines(ana, EDIT))
    assert set(committed) == network, sorted(committed)

    # 5. Checked again, the network has the two problems nobody fixed. Saved,
    # both tabs show the Map Editor's Save output on.
    panel = dataflow.ask(
        ana, "Check it again, then save it.",
        _call("network.check", {"nodeId": MAP}), _call("network.fix", {"nodeId": MAP, "save": True}), SAVED,
    )
    saved = panel.get_by_role("group", name=SAVE_CARD, exact=True)
    expect(saved).to_contain_text("the Data Catalog, under Saved outputs", timeout=90000)
    expect(panel.locator("[data-curio-network-check]").last).to_contain_text("Network check: 2 problems in 4 lines")
    expect(panel.get_by_text(SAVED, exact=True)).to_be_visible(timeout=60000)
    for page, _role, _whose in tabs:
        expect(_save_output(page)).to_be_checked(timeout=30000)
    saved.scroll_into_view_if_needed()
    save_workflow_test_screenshot(ana, FRAMES, test_name="save-card", fit_reactflow=False, sweep_toasts=True,
                                  clip_selector=f'[role="group"][aria-label="{SAVE_CARD}"]')

    # The node's next run keeps the network.
    with ana.expect_response(_install_save_response(dataflow.project_id, EDIT), timeout=180000) as record:
        status = play_node_and_wait_for_its_run(ana, EDIT, node_type=EDIT_TYPE)
    assert status == "done", f"the Map Editor ended {status!r}"
    assert record.value.ok, f"the copy was not recorded: {record.value.status} {record.value.url}"
    assert record.value.json().get("dataset_install_warnings") == [], record.value.text()

    # 6. In another dataflow of Ana's, the Data Catalog finds it by the
    # node's name, and the loader it makes hands on the same lines.
    name = "Uses the fixed network"
    empty = {"name": name, "task": "", "description": "", "packages": [], "datasets": [], "nodes": [], "edges": []}
    other = api_json(f"{dataflow.backend}/api/projects", dataflow.tokens[dataflow.owner], method="POST",
                     payload={"name": name, "spec": {"dataflow": empty}, "outputs": []})["id"]
    ana.goto(f"{dataflow.base}/dataflow/{other}", timeout=120000)
    require_owner_view(ana)
    copy = computed_dataset_id(EDIT, dataflow.project_id)
    palette = open_tools_palette(ana, "datasets")
    palette.get_by_role("button", name="Browse Data Catalog +").click(force=True)
    drawer = data_catalog_drawer(ana)
    drawer.get_by_placeholder(re.compile(r"^Search datasets")).fill(NETWORK)
    found = drawer.locator(f'{CARD}[data-dataset-id="{copy}"]')
    expect(found).to_contain_text(NETWORK, timeout=20000)
    found.get_by_role("button", name="Add to project", exact=True).click()
    accept_confirm_dialog(ana, title=f"Add {NETWORK}?", button="Add to project")
    expect(found.get_by_role("button", name="Remove from project", exact=True)).to_be_visible(timeout=30000)
    # This drawer has no Escape handler, so close it through its header's button.
    drawer.locator("header").get_by_role("button", name="Close Data Catalog drawer").click()
    expect(ana.locator(DRAWER_ROOT)).to_have_count(0, timeout=5000)
    loader = drag_to_canvas(ana, ana.locator(f'#datasets-palette [data-dataset-id="{copy}"]'), at=(760, 150))
    close_tools_palette(ana, "datasets")
    run_node_and_wait(ana, loader, node_type="curio.builtin/data-loading")
    assert _shapes(_handed_lines(ana, loader)) == committed


def test_the_network_fixer_mends_every_place_of_the_kinds_asked_and_undo_all_brings_the_lines_back(dataflow):
    ana, _bob, tabs = _open_in_two_tabs(dataflow)
    for page, _role, _whose in tabs:
        keep_drawing(page, _map(MAP))

    # 1. The call names four kinds and no line to mend. The card has a row for
    # each fix all the same, and the model reads one set of numbers.
    panel = dataflow.ask(
        ana, "Fix them, but leave the parts that are cut off.",
        _call("network.fix", {"nodeId": MAP, "kinds": ["end", "crossing", "touch", "duplicate"], "left": LEFT}), FIXED,
    )
    card = panel.get_by_role("group", name=FIXES_CARD, exact=True)
    expect(card).to_be_visible(timeout=90000)
    rows, titles = card.get_by_role("listitem"), [TITLES[0], TITLES[2], TITLES[1], TITLES[3]]
    expect(rows).to_have_text([re.compile(rf"^{re.escape(title)}\s*Undo$") for title in titles])
    expect(card.get_by_text("Left as they are: w15 and w16 are paths of a park.", exact=True)).to_be_visible()
    expect(panel.get_by_text(FIXED, exact=True)).to_be_visible(timeout=60000)
    read = [message["content"] for messages in captured_agent_prompts(dataflow.backend, dataflow=dataflow.project_id)
            for message in messages if str(message.get("content")).startswith("[tool result] network.fix: ")]
    assert read and read[0].startswith(
        f'[tool result] network.fix: applied\n{{"summary": "4 fixes in {NETWORK}, in {EDITS} edits: 1 moved a line\'s end onto '
        "another line, 1 gave a line a corner where others end, 1 cut two lines where they cross, 1 removed a line drawn twice. "
        "That mended the 4 places of this sort that the check found. The network has 18 lines now, where it had 17: 2 more from "
        "the cuts and 1 fewer from the removals. Nothing of this sort remains. Cut off from the rest, as before: 1 part. "), read
    edits = _edits_of(_wait_for_count_of_edits(ana, EDIT, 1 + EDITS, "the fixes, in Ana's tab")[0])[0]
    network = {*LINES, DRAWN, *(edit["id"] for edit in edits[1:] if edit["op"] == "add")} - {TWICE}
    assert len(network) == 18, edits
    for page, _role, whose in tabs:
        _wait_for_redraw(page, MAP, f"the fixes, in {whose}")
        _wait_for_lines(page, network, f"{whose}, after the fixes")
        keep_drawing(page, _map(MAP))

    # 2. Undo all: every row says so, Ana's own edit alone is left, and both maps draw the lines they drew before.
    card.get_by_role("button", name=f"Undo all {len(titles)}", exact=True).click()
    expect(rows).to_have_text([re.compile(rf"^{re.escape(title)}\s*Undone$") for title in titles], timeout=30000)
    for page, _role, whose in tabs:
        _wait_for_edits(page, EDIT, edits[:1], f"the Undo of all, in {whose}")
        _wait_for_redraw(page, MAP, f"the Undo of all, in {whose}")
        _wait_for_lines(page, [*LINES, DRAWN], f"{whose}, after the Undo of all")
