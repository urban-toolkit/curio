"""The guide's scenes of runs 7 to 9, first drafts for a dry run: each a
setup off camera, the steps the camera sees (driver.Driver) and the named
checks their waits read, as scenes.py writes its own. Importing this module
adds them to scenes.SCENES.

Run 7, settings and catalog pages (stills only, 1280x752 at 2x):

* apisettings: API Settings from the canvas's top bar, on a stack given a
  stand-in endpoint file (a made-up address and key); a Custom configuration
  added with the editor, its Fetch models answered by the scene itself;
  stills of the API keys tab and of the Agent configuration tab.
* discovery: the Discovery Catalog page from the top bar, its grid wheeled
  down to SideSeeing and SAGE-IDOT; one still.
* modelcatalog: the Model Catalog page from the top bar, SAM 3's card first;
  one still.
* monitor: dev.urbantk.org/monitor, opened off camera from the runner,
  signed out; stills of its Status tab and its Usage tab. It reads nothing
  of the job's stack.

Run 8, the agents on scripted answers (Curio's scripted model, each reply
queued off camera for its attachment), most on a fresh copy of example 17
run off camera and framed left of the chat:

* agentresearcher, agentnodebuilder, agentdataflowbuilder, agentsourcepick,
  agentskills (with the Skill Catalog's stills), userskills (an own skill
  imported from a zip; stills only), agentbuildstogether.

Run 9, collaboration: two people on one dataflow, only the owner's screen
recorded, the editor's browser a headless Chrome of the scene's own, driven
from the checks (SecondBrowser):

* collaboration: Share > Invite editors, the editor joins, points and types
  in the node the owner types in; stills of the people in the dock and of
  the two typing together.
* collaborationremove (stills only): the question the owner is asked before
  removing the node the editor types in, and the owner told the editor
  removed the node the owner was typing in.

Each scene's docstring says its steps, its clip windows and stills, and what
the draft is unsure of: the dry run's questions.
"""

from __future__ import annotations

import json
import time
import weakref

from . import scenes as _scenes
from .driver import BARE, HOLD_OPENED, HOLD_RESULT, REST, TOASTS_JS, NotYet, TakeFailed
from .driver import target as T
from .scenes import (DRAWER_JS, SCENES, SHOWN_JS, Scene, account, fill, node_box, open_dataflow, project_id, run_all,
                     sign_in)

#: The top bar every signed-in page shows (GlobalPageHeader).
MENU_BAR = '[data-curio-menu-bar="true"]'


def section_link(path: str) -> str:
    """A section page's top-bar link to *path* (its Main sections)."""
    return f'nav[aria-label="Main sections"] a[href="{path}"]'


def menu_item(label: str) -> dict:
    """The top bar's menu item *label*, as scenes.menu_item names it: called
    at record time, so this module imports before that helper is merged."""
    return _scenes.menu_item(label)


def text_shown(page, selector: str, text: str) -> bool:
    """Whether an element *selector* finds shows *text*."""
    return page.evaluate(r"""([sel, text]) => [...document.querySelectorAll(sel)].some((el) =>
        el.getClientRects().length > 0 && (el.innerText || '').includes(text))""", [selector, text])


# --- run 7: API Settings, the catalog pages, the monitor ---------------------

#: The stack's stand-in endpoint file (``/api/testing/llm-deployment``), read
#: as ``--llm-endpoint-file`` reads one: made-up names, hosts, keys and model
#: ids, never real ones. Nothing is ever asked of these endpoints.
STAND_IN_ENDPOINTS = """\
[Lab]
base_url=https://llm.example.org/v1
api_key=made-up-key-not-real-1111
models=gemma-3-27b,llama-3.3-70b

[Campus]
base_url=https://campus.example.org/v1
api_key=made-up-key-not-real-2222
models=qwen-3-32b
"""
#: The Custom configuration typed on camera: a made-up endpoint and key.
CUSTOM_LABEL = "My lab server"
CUSTOM_BASE_URL = "https://llm.example.org/v1"
CUSTOM_KEY = "made-up-key"
CUSTOM_MODEL = "gemma-3-27b"
#: What the scene answers Fetch models with, in place of the endpoint.
FETCHED_MODELS = ("gemma-3-27b", "llama-3.3-70b", "qwen-3-32b")
SETTINGS = '[data-curio-settings-drawer="true"]'
SETTINGS_PANEL = f"{SETTINGS} aside"
LLM_EDITOR = f'{SETTINGS} [data-testid="llm-config-editor"]'


def _restore_deployment(backend: str, token: str) -> None:
    """The launch's LLM endpoints back, once a take is over."""
    from ..utils import api_json

    try:
        api_json(f"{backend}/api/testing/llm-deployment", token, method="DELETE")
    except Exception:  # the next reset-db puts them back too
        pass


class ApiSettings(Scene):
    """API Settings, stills only.

    Setup: a fresh account and a saved empty dataflow, opened; the stack's
    stand-in endpoint file posted (``/api/testing/llm-deployment``, two
    made-up endpoints, Lab and Campus, which give the Curio rows); the
    page's ``/api/agents/provider-models`` answered by the scene with three
    made-up model ids. A finalizer puts the launch's endpoints back.

    Steps: the top bar's API Settings pill opens the drawer on API keys; "+"
    (Add configuration, named by its tooltip) opens the editor; Label typed;
    Custom picked; Base URL and API key typed; Fetch models, its "From this
    endpoint" line in; the model typed into Model (a plain field with a
    datalist: nothing in a list is clicked); Add configuration; the new row
    reads My default. Still ai-agents/api-keys. The Agent configuration tab;
    still ai-agents/agent-configuration. The drawer closed with its own
    button.

    Windows: none (stills only). Stills: ai-agents/api-keys,
    ai-agents/agent-configuration (box ``drawer``: the drawer's panel).

    Open questions: the close button (``Close API Settings``) is icon-only
    with no data-tooltip, unlike every other icon-only control: a suspected
    app flaw (the tooltip rule), so the step waits for no tooltip. Typing in
    Model opens Chrome's datalist popup, which a page screenshot does not
    show; the still is taken after the save, when it is gone. Whether the
    API key field is masked on screen (the still shows it before the save
    only on camera, never in a still).
    """

    name = "apisettings"
    video = False
    take_seconds = 300.0

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts
        from .scenes import open_dataflow

        project = account(page, ctx, dataflow="Street trees")
        api_json(f"{ctx.backend}/api/testing/llm-deployment", ctx.token, method="POST",
                 payload={"file": STAND_IN_ENDPOINTS})
        weakref.finalize(self, _restore_deployment, ctx.backend, ctx.token)
        body = json.dumps({"models": list(FETCHED_MODELS), "source": "endpoint"})
        page.route("**/api/agents/provider-models",
                   lambda route: route.fulfill(status=200, content_type="application/json", body=body))
        open_dataflow(page, ctx, project, [])
        dismiss_toasts(page)

    def record(self, d) -> None:
        d.click(T(f'{MENU_BAR} button:text-is("API Settings")', "API Settings"), name="open API Settings",
                wait=("settings_open", {"tab": "api-keys-tab"}), hold=HOLD_OPENED)
        d.click(T(f'{SETTINGS} button[aria-label="Add configuration"]', "Add configuration"),
                name="add a configuration", wait=("shown", {"sel": "#llm-config-new-label"}), hold=HOLD_OPENED)
        d.click(T("#llm-config-new-label", "the Label field"), name="click into Label", hold=REST)
        d.type(CUSTOM_LABEL, name="type its label", hold=REST)
        d.click(T(f'{LLM_EDITOR} button[aria-pressed]:text-is("Custom")', "Custom"), name="pick Custom",
                wait=("shown", {"sel": "#llm-config-new-base-url"}), hold=HOLD_RESULT)
        d.click(T("#llm-config-new-base-url", "the Base URL field"), name="click into Base URL", hold=REST)
        d.type(CUSTOM_BASE_URL, name="type the base URL", hold=REST)
        d.click(T("#llm-config-new-api-key", "the API key field"), name="click into API key", hold=REST)
        d.type(CUSTOM_KEY, name="type a made-up key", hold=REST)
        d.click(T(f'{LLM_EDITOR} button:text-is("Fetch models")', "Fetch models"), name="Fetch models",
                wait="models_fetched", hold=HOLD_RESULT)
        d.click(T("#llm-config-new-model", "the Model field"), name="click into Model", hold=REST)
        d.type(CUSTOM_MODEL, name="type the model", hold=HOLD_RESULT)
        d.click(T(f'{LLM_EDITOR} button:text-is("Add configuration")', "the editor's Add configuration"),
                name="save the configuration", wait="configuration_added", hold=HOLD_RESULT)
        d.move(T("#api-settings-drawer-title", "the drawer's title"), name="rest on the drawer's title", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still("ai-agents/api-keys", {"drawer": SETTINGS_PANEL}, name="still of the API keys")
        d.click(T("#api-settings-tab-agents", "Agent configuration"), name="the Agent configuration tab",
                wait=("settings_open", {"tab": "agent-config-tab"}), hold=HOLD_OPENED)
        d.move(T("#api-settings-drawer-title", "the drawer's title"), name="rest on the drawer's title", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still("ai-agents/agent-configuration", {"drawer": SETTINGS_PANEL}, name="still of the agent configuration")
        d.click(T(f'{SETTINGS} button[aria-label="Close API Settings"]', "close API Settings"),
                name="close API Settings", wait="settings_closed", hold=HOLD_RESULT)

    def check_shown(self, page, args):
        return self.steady(page, args["sel"], args["sel"])

    def check_settings_open(self, page, args):
        """The drawer presented on *tab*, nothing in it still loading, its
        panel still."""
        got = page.evaluate(DRAWER_JS, SETTINGS)
        if not got or got["hidden"] or not got["presented"]:
            return NotYet(f"the drawer reads {got}")
        if not page.evaluate(SHOWN_JS, f'{SETTINGS} [data-testid="{args["tab"]}"]'):
            return NotYet(f"no {args['tab']} shown")
        if page.evaluate(SHOWN_JS, f'{SETTINGS} [aria-busy="true"]'):
            return NotYet("the tab is still loading")
        if args["tab"] == "api-keys-tab" and page.locator(f'{SETTINGS} tr[data-testid="llm-curio-row"]').count() < 2:
            return NotYet("the Curio rows of the stand-in endpoints are not listed")
        return self.steady(page, "panel", SETTINGS_PANEL)

    def check_models_fetched(self, page, args):
        if not text_shown(page, LLM_EDITOR, "From this endpoint"):
            return NotYet("no 'From this endpoint' line in the editor")
        return self.steady(page, "editor", LLM_EDITOR)

    def check_configuration_added(self, page, args):
        """The editor gone and the new row listed as My default."""
        if page.evaluate(SHOWN_JS, LLM_EDITOR):
            return NotYet("the editor still shows")
        row = page.locator(f'{SETTINGS} tr[data-key-row^="llm:"]').filter(has_text=CUSTOM_LABEL)
        if row.count() != 1 or "My default" not in (row.first.inner_text() or ""):
            return NotYet(f"{row.count()} rows say {CUSTOM_LABEL!r}, not one marked My default")
        return self.steady(page, "panel", SETTINGS_PANEL)

    def check_settings_closed(self, page, args):
        got = page.evaluate(DRAWER_JS, SETTINGS)
        return (not got or got["hidden"]) or NotYet(f"the drawer reads {got}")


class CatalogPage(Scene):
    """A catalog's page from a section page's top bar, as a still. Its
    subclasses name the link, the cards and the still."""

    video = False
    take_seconds = 240.0
    LINK = ""
    LINK_NAME = ""
    CARDS = ""
    LEAST = 1
    STILL = ""

    def setup(self, page, ctx) -> None:
        from ..utils import wait_for_projects_page
        from ..utils.capture_waits import _wait_for_webfont

        account(page, ctx)
        page.goto(f"{ctx.frontend}/projects", wait_until="load")
        wait_for_projects_page(page, timeout=60000)
        _wait_for_webfont(page)

    def open_page(self, d) -> None:
        d.click(T(section_link(self.LINK), self.LINK_NAME), name=f"open the {self.LINK_NAME}",
                wait="cards_listed", hold=HOLD_OPENED)

    def check_cards_listed(self, page, args):
        """At least LEAST cards, as many as the read before, the first
        still."""
        count = page.locator(self.CARDS).count()
        last, self.state["cards"] = self.state.get("cards"), count
        if count < self.LEAST or last != count:
            return NotYet(f"{count} cards, {last} the read before, {self.LEAST} needed")
        return self.steady(page, "first card", self.CARDS)


SIDESEEING = '[data-discovery-source="source.sideseeing.street-captures@1"]'
SAGE_IDOT = '[data-discovery-source="source.sage.idot-crossings@1"]'


class Discovery(CatalogPage):
    """The Discovery Catalog page, a still.

    Setup: a fresh account on its Projects page.

    Steps: the top bar's Discovery Catalog link; every source's card in;
    the grid wheeled down (the driver's reveal) until SideSeeing's and
    SAGE-IDOT's cards are whole in view; the pointer on a bare spot; the
    still.

    Windows: none. Still: discovery/catalog (boxes ``sideseeing`` and
    ``sage``, the two cards).

    Open questions: both cards are in the grid's fifth row at 1280x752, so
    the wheel takes the page's header and the first rows out of the still;
    if the guide wants the header, the still needs a taller window or a
    rail filter, which shows only some sources. Nothing is typed in the
    search, which would start live portal searches.
    """

    name = "discovery"
    LINK = "/catalog/discovery"
    LINK_NAME = "Discovery Catalog"
    CARDS = "article[data-discovery-source]"
    LEAST = 12
    STILL = "discovery/catalog"

    def record(self, d) -> None:
        self.open_page(d)
        d.reveal(T(SIDESEEING, "SideSeeing's card"), at=(0.5, 1.0, 0, -6), name="wheel down to SideSeeing")
        d.reveal(T(SAGE_IDOT, "SAGE-IDOT's card"), at=(0.5, 1.0, 0, -6), name="wheel down to SAGE-IDOT")
        d.wait("both_in_view", name="both cards whole in view", hold=HOLD_RESULT)
        d.move(BARE, name="rest on a bare spot", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still(self.STILL, {"sideseeing": SIDESEEING, "sage": SAGE_IDOT}, name="still of the Discovery Catalog")

    def check_both_in_view(self, page, args):
        boxes = [page.evaluate(_scenes.BOX_OF_JS, sel) for sel in (SIDESEEING, SAGE_IDOT)]
        height = page.evaluate("() => innerHeight")
        if any(b is None or b[1] < 0 or b[1] + b[3] > height for b in boxes):
            return NotYet(f"the cards at {boxes}, the window {height} px high")
        return self.steady(page, "sideseeing", SIDESEEING)


class ModelCatalog(CatalogPage):
    """The Model Catalog page, a still.

    Setup: a fresh account on its Projects page.

    Steps: the top bar's Model Catalog link; the four model cards in, SAM
    3's among them; the pointer on a bare spot; the still.

    Windows: none. Still: model-catalog/catalog (box ``sam3``, SAM 3's
    card).

    Open questions: SAM 3 is expected first (the newest); the still is
    taken wherever the page lists it.
    """

    name = "modelcatalog"
    LINK = "/catalog/models"
    LINK_NAME = "Model Catalog"
    CARDS = "article[data-model-id]"
    LEAST = 4
    STILL = "model-catalog/catalog"
    SAM3 = '[data-pkg-dir="model.curio.sam3@1"]'

    def record(self, d) -> None:
        self.open_page(d)
        d.wait("shown", args={"sel": self.SAM3}, name="SAM 3's card shown", hold=REST)
        d.move(BARE, name="rest on a bare spot", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still(self.STILL, {"sam3": self.SAM3}, name="still of the Model Catalog")

    def check_shown(self, page, args):
        return self.steady(page, args["sel"], args["sel"])


DEV = "https://dev.urbantk.org"
#: The take points every page of its browser at the job's backend
#: (``window.__CURIO_BACKEND_URL__``, which the page reads first); dev's own
#: page must read dev's.
DEV_READS_DEV = """\
if (location.hostname === 'dev.urbantk.org') {
    try { delete window.__CURIO_BACKEND_URL__; } catch (e) { window.__CURIO_BACKEND_URL__ = undefined; }
}"""
#: ``() => {updated, loading, host}``: the monitor page's "Last updated"
#: line, and every element still saying it is loading.
MONITOR_JS = r"""() => {
    const text = document.body ? document.body.innerText || '' : '';
    const loading = [...document.querySelectorAll('body *')].filter((el) => el.children.length === 0
        && el.getClientRects().length > 0 && /^(Loading|Reading)/.test((el.textContent || '').trim()))
        .map((el) => (el.textContent || '').trim().slice(0, 60));
    return {updated: /Last updated/.test(text), loading, host: location.host,
            usage: !!document.querySelector('#monitor-tab-usage[aria-selected="true"]')};
}"""


class Monitor(Scene):
    """dev.urbantk.org/monitor from the runner, stills only.

    Setup: an init script that lets dev's page read dev's backend (the take
    points every page at the job's); dev's /monitor opened, signed out.
    Nothing of the job's stack is used.

    Steps: wait for "Last updated" and no section still loading; the
    pointer on a bare spot; still of the Status tab; the Usage tab clicked;
    the same wait; still of the Usage tab.

    Windows: none. Stills: self-hosting/monitor and
    self-hosting/monitor-usage (box ``page``).

    Open questions: dev may be mid-deploy (each deploy wipes it), and its
    errors section shows dev's log lines as they are: check the still for
    paths or addresses before it is published. The take's backend address
    script reaching other origins is a recorder issue to name: a scene that
    opens another site must undo it, as this one does.
    """

    name = "monitor"
    video = False
    take_seconds = 240.0

    def setup(self, page, ctx) -> None:
        from ..utils.capture_waits import _wait_for_webfont

        page.context.add_init_script(DEV_READS_DEV)
        page.goto(f"{DEV}/monitor", wait_until="load", timeout=120000)
        _wait_for_webfont(page)
        ctx.notes["dev"] = page.evaluate(MONITOR_JS)

    def record(self, d) -> None:
        d.wait("monitor_loaded", args={"usage": False}, name="the Status tab read", limit=120)
        d.move(BARE, name="rest on a bare spot", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still("self-hosting/monitor", {"page": "body"}, name="still of the Status tab")
        d.click(T("#monitor-tab-usage", "Usage"), name="the Usage tab", wait=("monitor_loaded", {"usage": True}),
                hold=HOLD_OPENED)
        d.move(BARE, name="rest on a bare spot", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still("self-hosting/monitor-usage", {"page": "body"}, name="still of the Usage tab")

    def check_monitor_loaded(self, page, args):
        """Dev's monitor on the tab asked for, read and nothing loading, its
        page's box unchanged for a second."""
        got = page.evaluate(MONITOR_JS)
        if got["host"] != "dev.urbantk.org" or not got["updated"] or got["loading"] or got["usage"] != args["usage"]:
            return NotYet(f"the monitor reads {got}")
        return self.steady(page, "page", "body", held=1.0)


# --- run 8: agents with scripted answers ---------------------------------------

EXAMPLE_17 = "Autark GeoDataFrame maps"
#: Example 17's nodes the agent scenes use: its loader of the downtown ZIP
#: codes, the Autark map of them (shapes that can be picked), the Python node
#: that makes them a plain DataFrame, and that node's Autark map and Vega-Lite
#: chart.
E17_LOADER = "b4bf489f-0c68-5c14-9461-ba8bfa2bb5c0"
E17_MAP = "eb39411d-d742-52c8-93aa-1424997ead25"
E17_PYTHON = "7651188c-d864-5de0-acde-54376c0be3a0"
E17_MAP2 = "82f3f32b-33f8-5ead-abdf-d3fc43edd0cc"
E17_CHART = "b5bf05fa-42ff-577f-9b2e-ca62a0e625cc"
#: What Run All waits for on example 17, as scenes.run_all settles it.
E17_SETTLE = ((E17_MAP, "autk-grammar"), (E17_MAP2, "autk-grammar"), (E17_CHART, "vis-vega"))
RESEARCHER = ("agent.curio.researcher@1", "Researcher")
NODE_BUILDER = ("agent.curio.node-builder@1", "Node Builder")
DATAFLOW_BUILDER = ("agent.curio.dataflow-builder@1", "Dataflow Builder")
DATASET_FINDER = ("agent.curio.dataset-finder@1", "Dataset Finder")
CHAT = '[role="dialog"][aria-label^="Chat with"]'
SEND = f'{CHAT} button[aria-label="Send"]'
MORE = f'{CHAT} button[aria-label^="More: "]'
CHAT_MENU = f'{CHAT} [role="menu"][aria-label="Chat menu"]'
RUN_DETAILS = f"{CHAT} [data-curio-run-details]"
CHANGE_CARD = f'{CHAT} [role="group"][aria-label^="Change: "]'
PLAN_CARD = f'{CHAT} [role="group"][aria-label^="Change: Plan"]'
PLAN_WORDS = f"{CHAT} [data-curio-plan-words]"
PLAN_ROWS = f"{CHAT} li[data-curio-plan-row]"
PROVENANCE = '[data-curio-provenance-drawer="true"]'
VIEW_MENU = 'button[aria-label="View menu"]'


def badge(name: str) -> str:
    """The badge that opens *name*'s chat, on its node or in the dock."""
    return f'button[aria-label^="Open chat with {name}"]'


def composer(name: str) -> str:
    return f'{CHAT} textarea[aria-label="Message {name}"]'


def strip(name: str) -> str:
    """*name*'s plan line, in its chat (AgentBuilderStrip)."""
    return f'{CHAT} [role="group"][aria-label="{name}"]'


def plan_reply(text: str, plan: dict) -> str:
    """The Dataflow Builder's reply: its plan, which lands with it."""
    return f"{text}\n```curio.v1\n{json.dumps({'dataflowPlan': plan})}\n```"


def write_reply(text: str, node_id: str, content: str) -> str:
    """The Node Builder's reply: the node's new content, which lands with it."""
    request = {"toolRequest": {"tool": "node.content.write", "params": {"nodeId": node_id, "content": content}}}
    return f"{text}\n\n```curio.v1\n{json.dumps(request)}\n```"


def attach(ctx, project: str, agent: tuple, target: dict) -> str:
    """*agent* added to the dataflow and attached to *target*; its
    attachment's id."""
    from ..utils import api_json

    base = f"{ctx.backend}/api/agents/projects/{project}"
    try:
        api_json(f"{base}/install", ctx.token, method="POST", payload={"coord": agent[0]})
    except Exception as exc:  # already in the dataflow
        ctx.notes.setdefault("installs", []).append(f"{agent[0]}: {exc!r}"[:300])
    got = api_json(f"{base}/attachments", ctx.token, method="POST", payload={"coord": agent[0], "target": target})
    return got.get("attachmentId")


#: ``(ids) => [x0, y0, x1, y1] | null``: the part of the dataflow *ids* fill.
AREA_JS = r"""(ids) => {
    const rf = window.__curio_reactFlow;
    const nodes = rf ? rf.getNodes().filter((n) => ids.includes(n.id)) : [];
    if (!nodes.length || nodes.length !== ids.length) return null;
    const w = (n) => n.width || (n.measured && n.measured.width) || 525;
    const h = (n) => n.height || (n.measured && n.measured.height) || 350;
    return [Math.min(...nodes.map((n) => n.position.x)), Math.min(...nodes.map((n) => n.position.y)),
            Math.max(...nodes.map((n) => n.position.x + w(n))), Math.max(...nodes.map((n) => n.position.y + h(n)))];
}"""

#: ``() => {nodes, edges}``: how many the canvas holds.
COUNTS_JS = r"""() => {
    const rf = window.__curio_reactFlow;
    return rf ? {nodes: rf.getNodes().length, edges: rf.getEdges().length} : null;
}"""


def frame_left_of_chat(page, *, ids=None, area=None, max_zoom: float = 1.0, chat: float | None = None) -> dict:
    """Off camera: the canvas framed so *ids* (or the dataflow's *area*) fill
    the part of it left of an open chat, clear of the tool rail and the top
    bar, as the agent probe frames a plan (probe_agent.FRAME_JS). *chat*: the
    width kept clear on the right, the chat panel's unless given (0 for a
    scene with no chat)."""
    from ..utils import settled_viewport
    from .probe_agent import CHAT_PANEL_CSS, FRAME_JS, FRAME_PAD_CSS, MIN_ZOOM, STRIP_CSS

    if area is None:
        area = page.evaluate(AREA_JS, list(ids))
        assert area, f"the canvas does not hold all of {ids}"
    got = page.evaluate(FRAME_JS, {"area": list(area), "chat": CHAT_PANEL_CSS if chat is None else chat,
                                   "strip": STRIP_CSS, "pad": FRAME_PAD_CSS, "minZoom": MIN_ZOOM, "maxZoom": max_zoom})
    assert not got.get("error"), f"the canvas could not be framed: {got}"
    got["viewport"] = settled_viewport(page)
    return got


def example_17(page, ctx, scene, agents=(), *, run: bool = True) -> str:
    """A fresh account's copy of example 17, the scripted model its LLM,
    *agents* ((agent, target)) attached, opened and, with *run*, run, off
    camera; its id."""
    from ..utils import use_scripted_llm

    sign_in(page, ctx)
    project = project_id(ctx, EXAMPLE_17)
    use_scripted_llm(ctx.backend, ctx.token)
    scene.state["api"] = (ctx.backend, ctx.token, project)
    for agent, target in agents:
        scene.state.setdefault("attachments", {})[agent[0]] = attach(ctx, project, agent, target)
    open_dataflow(page, ctx, project, [node_id for node_id, _ in E17_SETTLE])
    if run:
        run_all(page, E17_SETTLE, timeout_ms=300000)
    return project


class AgentScene(Scene):
    """What the agent scenes share: their checks of a chat, which fail the
    take at once when the chat shows the scripted model's fallback reply (a
    call that no reply was scripted for), never recording it."""

    take_seconds = 600.0

    def said_only_what_was_scripted(self, page) -> None:
        from utk_curio.backend.app.agents.infrastructure.testing_provider import FALLBACK_REPLY

        if text_shown(page, CHAT, FALLBACK_REPLY):
            raise TakeFailed(f"the chat shows the scripted model's fallback reply ({FALLBACK_REPLY!r}): a call came "
                             "that no reply was scripted for")

    def check_shown(self, page, args):
        """*sel* shown and still; with *says*, holding that text; with
        *gone*, once that shows no more."""
        self.said_only_what_was_scripted(page)
        sel = fill(args["sel"], self.ids)
        if args.get("gone") and page.evaluate(SHOWN_JS, fill(args["gone"], self.ids)):
            return NotYet(f"{args['gone']} still shows")
        if not page.evaluate(SHOWN_JS, sel):
            return NotYet(f"{sel} shows nothing")
        if args.get("says") and not text_shown(page, sel, args["says"]):
            return NotYet(f"{sel} does not say {args['says']!r}")
        return self.steady(page, args["sel"], args["sel"], held=args.get("held", 0.0))

    def check_chat_open(self, page, args):
        """*agent*'s chat open, its composer there, the panel still."""
        sel = f'[role="dialog"][aria-label^="Chat with {args["agent"]}"]'
        if not page.evaluate(SHOWN_JS, f'{sel} textarea[aria-label^="Message "]'):
            return NotYet(f"no chat with {args['agent']} and its composer shows")
        if args.get("says") and not text_shown(page, sel, args["says"]):
            return NotYet(f"the chat does not say {args['says']!r}")
        return self.steady(page, "chat", sel)

    def check_reply_done(self, page, args):
        """The turn over: the chat says *says*, has no Stop, and is titled
        *title* when given."""
        self.said_only_what_was_scripted(page)
        if not text_shown(page, CHAT, args["says"]):
            return NotYet(f"the chat does not say {args['says']!r} yet")
        if page.evaluate(SHOWN_JS, f"{CHAT} [data-agent-turn-stop]"):
            return NotYet("the turn goes on: its Stop shows")
        label = page.evaluate("(sel) => { const el = document.querySelector(sel);"
                              " return el ? el.getAttribute('aria-label') || '' : ''; }", CHAT)
        if args.get("title") and args["title"] not in (label or ""):
            return NotYet(f"the chat is labelled {label!r}, not titled {args['title']!r}")
        return self.steady(page, "chat", CHAT, held=0.3)

    def check_change_landed(self, page, args):
        """The agent's change card with its Undo; with *node* and *code*, the
        node's editor holding *code*."""
        self.said_only_what_was_scripted(page)
        cards = page.locator(CHANGE_CARD)
        if cards.count() == 0 or cards.last.locator('button:text-is("Undo")').count() == 0:
            return NotYet("no change card with its Undo")
        if args.get("node"):
            got = page.evaluate(_scenes.EDITOR_JS, args["node"]) or {}
            if args["code"] not in (got.get("value") or ""):
                return NotYet(f"the node's editor holds {(got.get('value') or '')[:200]!r}")
        return self.steady(page, "change", CHANGE_CARD, held=0.3)

    def check_counts(self, page, args):
        """The canvas holds at least *nodes* nodes and *edges* edges."""
        self.said_only_what_was_scripted(page)
        got = page.evaluate(COUNTS_JS) or {}
        if got.get("nodes", 0) < args.get("nodes", 0) or got.get("edges", 0) < args.get("edges", 0):
            return NotYet(f"the canvas holds {got}")
        return got

    def check_rerun_done(self, page, args):
        """Each node of *nodes* (ids or roles) done again: it left done after
        the click, or it reads done 4 s after the wait began (a run too quick
        to be seen leaving it)."""
        began = self.state.setdefault(f"rerun:{args['key']}", time.monotonic())
        for node_id in args["nodes"]:
            node_id = self.ids.get(node_id, node_id)
            got = page.evaluate(_scenes.STATUS_JS, node_id) or {}
            if got.get("status") == "error":
                raise TakeFailed(f"node {node_id}'s run ended in an error: {(got.get('error') or '')[:600]}")
            if got.get("status") != "done":
                self.state[f"left:{node_id}"] = True
                return NotYet(f"node {node_id} reads {got}")
            if not self.state.get(f"left:{node_id}") and time.monotonic() - began < 4.0:
                return NotYet(f"node {node_id} still reads the run before's done")
        return self.steady(page, f"rerun {args['key']}", node_box(self.ids.get(args["nodes"][-1], args["nodes"][-1])))

    def check_provenance_lists(self, page, args):
        """The provenance drawer presented, saying *says*, its panel still."""
        got = page.evaluate(DRAWER_JS, PROVENANCE)
        if not got or got["hidden"] or not got["presented"]:
            return NotYet(f"the provenance drawer reads {got}")
        if not text_shown(page, f"{PROVENANCE} aside", args["says"]):
            return NotYet(f"the provenance drawer does not say {args['says']!r}")
        return self.steady(page, "provenance", f"{PROVENANCE} aside")

    def check_provenance_closed(self, page, args):
        got = page.evaluate(DRAWER_JS, PROVENANCE)
        return (not got or got["hidden"]) or NotYet(f"the provenance drawer reads {got}")

    def check_chat_menu_open(self, page, args):
        return self.steady(page, "chat menu", CHAT_MENU)

    def open_chat(self, d, agent: tuple, *, says: str | None = None) -> None:
        d.click(T(badge(agent[1]), f"{agent[1]}'s badge"), name=f"open {agent[1]}'s chat from its badge",
                wait=("chat_open", {"agent": agent[1], **({"says": says} if says else {})}), hold=HOLD_OPENED)

    def ask(self, d, agent: tuple, text: str, *, wait) -> None:
        d.click(T(composer(agent[1]), f"Message {agent[1]}"), name=f"click into Message {agent[1]}", hold=REST)
        d.prompt(text, T(SEND, "Send"), name="send it", wait=wait)

    def run_details_on(self, d) -> None:
        d.click(T(MORE, "More"), name="open the chat's More menu", wait="chat_menu_open", hold=HOLD_RESULT)
        d.click(T(f'{CHAT_MENU} [role="menuitemcheckbox"]:has-text("Show run details")', "Show run details"),
                name="More > Show run details", wait=("shown", {"sel": RUN_DETAILS, "gone": CHAT_MENU}),
                hold=HOLD_OPENED)


RESEARCHER_QUESTION = "What does this map show?"
RESEARCHER_ANSWER = (
    "This map draws the ten downtown Chicago ZIP codes, the Loop and its neighbours, each coloured by its "
    "area in square kilometres on the Viridis scale: dark purple for the smallest, yellow for the largest. "
    "Its shapes can be picked, and a pick lights the same ZIP code in the views linked to the map.")
RESEARCHER_TITLE = "What the ZIP code map shows"


class AgentResearcher(AgentScene):
    """The Researcher answers a question about example 17's first Autark map.

    Setup: a fresh account's copy of example 17, the scripted model, the
    Researcher attached to the map, Run All; the replies scripted (the
    answer, then the conversation's title); the map framed left of where
    the chat opens.

    Steps: the Researcher's badge on the map opens its chat (agents rail,
    Goal line); "What does this map show?" typed into Message Researcher and
    sent with Send (named by its tooltip); the reply in, the chat titled;
    More > Show run details adds the line under the reply (skills, time,
    tokens); the pointer rests on it.

    Windows: ai-agents/agent-researcher (~18 s, the whole take). Stills:
    none.

    Open questions: whether a Researcher turn makes only those two calls
    (any other shows the fallback reply, which fails the take and names
    itself); whether the reply is streamed or lands at once with the
    scripted model; whether the badge sits on the map's node where the
    framing leaves it in view.
    """

    name = "agentresearcher"
    windows = (("ai-agents/agent-researcher", 18.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts, script_agent_replies

        project = example_17(page, ctx, self, [(RESEARCHER, {"kind": "node", "targetId": E17_MAP})])
        script_agent_replies(ctx.backend, RESEARCHER_ANSWER, RESEARCHER_TITLE, dataflow=project)
        ctx.notes["frame"] = frame_left_of_chat(page, ids=[E17_MAP])
        dismiss_toasts(page)

    def record(self, d) -> None:
        self.open_chat(d, RESEARCHER)
        self.ask(d, RESEARCHER, RESEARCHER_QUESTION,
                 wait=("reply_done", {"says": RESEARCHER_ANSWER[-40:], "title": RESEARCHER_TITLE}))
        self.run_details_on(d)
        d.move(T(RUN_DETAILS, "the run details line"), name="rest on the run details line", hold=HOLD_OPENED)


NODE_BUILDER_ASK = "Keep only the ZIP codes smaller than 2 km2."
NODE_BUILDER_CODE = (
    "import pandas as pd\n\n"
    "# A plain DataFrame of the downtown ZIP codes smaller than 2 km2,\n"
    "# still holding its column of shapely geometries.\n"
    "df = pd.DataFrame(input_0)\n"
    'return df[df["area_km2"] < 2]')
NODE_BUILDER_REPLY = write_reply("I keep the ZIP codes smaller than 2 km2 and leave the rest of the node as it was.",
                                 E17_PYTHON, NODE_BUILDER_CODE)
NODE_BUILDER_FOLLOW_UP = "The node keeps the ZIP codes smaller than 2 km2. Run it to redraw its map and its chart."
NODE_BUILDER_TITLE = "Fewer ZIP codes"
PYTHON_PLAY = f'.react-flow__node[data-id="{E17_PYTHON}"] {_scenes.PLAY}'
PYTHON_PROVENANCE_TAB = f'.react-flow__node[data-id="{E17_PYTHON}"] .nav-link[data-rr-ui-event-key="provenance"]'


class AgentNodeBuilder(AgentScene):
    """The Node Builder rewrites example 17's Python node, and its change is
    in the dataflow's provenance.

    Setup: example 17 as agentresearcher has it, with the Node Builder
    attached to the Python node; the replies scripted (the write, its
    follow-up, the title); the Python node, its map and its chart framed
    left of where the chat opens.

    Steps: the Node Builder's badge on the node opens its chat; "Keep only
    the ZIP codes smaller than 2 km2." sent; its lock chip on the node and
    the code written; the change's card (Replaced the code of the node, Ran
    in the sandbox) with Undo, rested on; the node's Play; the node, its map
    and its chart done again; View > Provenance, the version "Node Builder,
    asked by" the owner rested on; the drawer closed. Then, for the still:
    the node's Provenance tab (named by its tooltip) opens its Node
    provenance, which lists Node Builder.

    Windows: ai-agents/agent-node-builder (~24 s, from the first step to the
    provenance drawer's close). Still: ai-agents/agent-entry (box
    ``drawer``).

    Open questions: the guide's caption of agent-entry names "a Python node
    named Years, with one entry, Node Builder"; this still is example 17's
    Python node, whose history also holds its runs, so the caption no
    longer matches. Three nodes left of the chat show at about zoom 0.3.
    Whether the Play reruns the map and the chart downstream or only the
    node. ``menu_item("Provenance")`` is assumed to be the View menu's item
    (scenes.menu_item, merged by the runs 2 to 6 draft).
    """

    name = "agentnodebuilder"
    windows = (("ai-agents/agent-node-builder", 24.0, None, "close the provenance drawer"),)

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts, script_agent_replies

        project = example_17(page, ctx, self, [(NODE_BUILDER, {"kind": "node", "targetId": E17_PYTHON})])
        script_agent_replies(ctx.backend, NODE_BUILDER_REPLY, NODE_BUILDER_FOLLOW_UP, NODE_BUILDER_TITLE,
                             dataflow=project)
        ctx.notes["frame"] = frame_left_of_chat(page, ids=[E17_PYTHON, E17_MAP2, E17_CHART])
        dismiss_toasts(page)

    def record(self, d) -> None:
        self.open_chat(d, NODE_BUILDER)
        self.ask(d, NODE_BUILDER, NODE_BUILDER_ASK,
                 wait=("change_landed", {"node": E17_PYTHON, "code": 'df["area_km2"] < 2'}))
        d.move(T(CHANGE_CARD, "the change's card"), name="rest on the change's card", at=(0.5, 0.3),
               hold=HOLD_OPENED)
        d.wait("reply_done", args={"says": NODE_BUILDER_FOLLOW_UP[-30:], "title": NODE_BUILDER_TITLE},
               name="the turn over and titled")
        d.click(T(PYTHON_PLAY, "the Python node's Play"), name="play the Python node",
                wait={"check": "rerun_done", "args": {"key": "play", "nodes": [E17_PYTHON, E17_MAP2, E17_CHART]},
                      "limit": 180}, hold=HOLD_OPENED)
        d.click(T(VIEW_MENU, "View menu"), name="open the View menu", wait=("menu_open", {"label": "View"}),
                hold=HOLD_RESULT)
        d.click(menu_item("Provenance"), name="View > Provenance",
                wait=("provenance_lists", {"says": "Node Builder, asked by"}), hold=HOLD_OPENED)
        d.move(T(f'{PROVENANCE} [data-provenance-item]:has-text("Node Builder, asked by")',
                 "the Node Builder's version"), name="rest on the Node Builder's version", hold=HOLD_OPENED)
        d.click(T(f'{PROVENANCE} aside button[aria-label^="Close"]', "close the provenance drawer"),
                name="close the provenance drawer", wait="provenance_closed", hold=HOLD_RESULT)
        d.click(T(PYTHON_PROVENANCE_TAB, "the Python node's Provenance tab"), name="the node's Provenance tab",
                wait=("provenance_lists", {"says": "Node Builder"}), hold=HOLD_OPENED)
        d.move(T(f"{PROVENANCE} aside :is(h1, h2, h3)", "the drawer's title", nth=0),
               name="rest on the drawer's title", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still("ai-agents/agent-entry", {"drawer": f"{PROVENANCE} aside"}, name="still of the node's provenance")


LOOP_BUILDINGS = "data.scout.loop-buildings"
GREEN_ROOFS = "data.cityofchicago.green-roofs"
LOADER_TYPE = "curio.builtin/data-loading"
PYTHON_TYPE = "curio.builtin/python-computation"
VEGA_TYPE = "curio.builtin/vis-vega"
#: The Dataflow Builder's plan of the tallest buildings: each node's intent
#: starts differently in its first 48 characters, by which Solve's call for
#: it is answered (``by_intent``); the loader's names the dataset it reads.
TALLEST_PLAN = {
    "goal": "A bar chart of the ten tallest buildings of the Chicago Loop.",
    "nodes": [
        {"ref": "load", "nodeType": LOADER_TYPE, "title": "Loop buildings",
         "intent": f"Load SCOUT's Chicago Loop buildings, with their heights in metres. It reads {LOOP_BUILDINGS}."},
        {"ref": "tallest", "nodeType": PYTHON_TYPE, "title": "Ten tallest",
         "intent": "Keep the ten tallest buildings, with their ids and heights."},
        {"ref": "chart", "nodeType": VEGA_TYPE, "title": "Tallest buildings",
         "intent": "Draw a bar chart of the ten tallest buildings by height."},
    ],
    "edges": [{"from": "load", "to": "tallest", "toHandle": "in"}, {"from": "tallest", "to": "chart", "toHandle": "in"}],
}
TALLEST_CONTENT = {
    "load": f'gdf = curio_load_data("{LOOP_BUILDINGS}")\nreturn gdf',
    "tallest": ('# The ten tallest buildings of the Loop, with their heights in metres.\n'
                'df = input_0[["building_id", "height"]].copy()\n'
                'df["building_id"] = df["building_id"].astype(str)\n'
                'return df.nlargest(10, "height")'),
    "chart": json.dumps({
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "mark": "bar",
        "encoding": {"x": {"field": "height", "type": "quantitative", "title": "Height (m)"},
                     "y": {"field": "building_id", "type": "nominal", "sort": "-x", "title": "Building"}},
    }, indent=2),
}
TALLEST_PROMPT = "Chart the ten tallest buildings of the Chicago Loop."
TALLEST_TEXT = ("Three nodes: a loader of SCOUT's Loop buildings, a Python node that keeps the ten tallest, and a "
                "Vega-Lite bar chart of them.")
TALLEST_TITLE = "Tallest buildings of the Loop"


def by_intent(plan: dict, content: dict) -> dict:
    """What Solve's call for each planned node is answered, by the start of
    the node's intent, as crown_heights scripts it."""
    return {node["intent"][:48]: content[node["ref"]] for node in plan["nodes"]}


#: ``(type) => [ids]``: the canvas's nodes of *type*, unversioned.
IDS_OF_TYPE_JS = r"""(type) => (window.__curio_reactFlow ? window.__curio_reactFlow.getNodes() : [])
    .filter((n) => String((n.data && n.data.nodeType) || '').replace(/@\d+$/, '') === type).map((n) => n.id)"""


class PlanScene(AgentScene):
    """What the Dataflow Builder's scenes share: the plan's nodes found by
    type, its rows' ticks, a node's run done."""

    #: The role of each node a plan lands, by its type.
    ROLES = ((LOADER_TYPE, "loader"), (PYTHON_TYPE, "python"), (VEGA_TYPE, "chart"))

    def find_roles(self, page) -> None:
        for node_type, role in self.ROLES:
            ids = page.evaluate(IDS_OF_TYPE_JS, node_type) or []
            if ids and role not in self.ids:
                self.ids[role] = ids[-1]

    def check_counts(self, page, args):
        got = super().check_counts(page, args)
        if got:
            self.find_roles(page)
        return got

    def check_rows_ticked(self, page, args):
        """Each of the plan's *rows* rows ticked and none building."""
        self.said_only_what_was_scripted(page)
        rows = page.locator(PLAN_ROWS).count()
        ticks = page.locator(f'{PLAN_ROWS} span[role="img"]').count()
        building = page.locator(f'{PLAN_ROWS}[data-curio-row-view="building"]').count()
        if rows < args["rows"] or ticks < args["rows"] or building:
            return NotYet(f"{rows} rows, {ticks} ticked, {building} building")
        return self.steady(page, "plan card", PLAN_CARD)

    def check_node_done(self, page, args):
        """The node of *role* done, its box still."""
        self.find_roles(page)
        node_id = self.ids.get(args["role"])
        got = page.evaluate(_scenes.STATUS_JS, node_id) if node_id else None
        if (got or {}).get("status") == "error":
            raise TakeFailed(f"the {args['role']} node's run ended in an error: {(got.get('error') or '')[:600]}")
        if (got or {}).get("status") != "done":
            return NotYet(f"the {args['role']} node ({node_id}) reads {got}")
        return self.steady(page, f"node {args['role']}", node_box(node_id))

    def check_enabled(self, page, args):
        loc = page.locator(fill(args["sel"], self.ids))
        return (loc.count() > 0 and loc.first.is_enabled()) or NotYet(f"{args['sel']} is not enabled")


class AgentDataflowBuilder(PlanScene):
    """The Dataflow Builder plans and builds a dataflow on a new canvas.

    Setup: a fresh account's saved empty dataflow, SCOUT's Loop buildings in
    its Data Catalog, the scripted model, the Dataflow Builder attached to
    the canvas; its replies scripted (the plan, the title) and Solve's
    calls answered by intent; the plan's drop area (plans._plan_positions)
    framed left of where the chat opens; the sandbox warmed.

    Steps: the Builder's badge in the dock opens its empty chat with its
    planning templates; the prompt typed and sent; the plan lands, its three
    nodes dragged in one after another, then the connections (each a wait
    of its own, so none is cut unless it runs past 3 s); the card "Plan: 3
    nodes, 2 connections" and the Goal it filled; the plan line "Planned · 3
    nodes" rested on; Solve, its wait cut, until each row ticks; the card
    rested on; Run workflow draws the bar chart; the chart rested on.

    Windows: ai-agents/agent-dataflow-builder (~32 s, the whole take).
    Stills: none.

    Open questions: whether the drags of three nodes each come within 3 s
    (a longer one is cut out of the clip); whether a plan's Solve answers
    the loader without the Dataset Finder when its intent names the dataset
    (crown_heights relies on it); the chart's node is found by its type.
    """

    name = "agentdataflowbuilder"
    windows = (("ai-agents/agent-dataflow-builder", 32.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts, script_agent_replies, use_scripted_llm
        from .probe_agent import plan_area
        from .scenes import warm_sandbox

        project = account(page, ctx, dataflow="Tallest buildings")
        api_json(f"{ctx.backend}/api/dataflows/{project}/datasets/install", ctx.token, method="POST",
                 payload={"datasetId": LOOP_BUILDINGS}, timeout=120)
        use_scripted_llm(ctx.backend, ctx.token)
        attach(ctx, project, DATAFLOW_BUILDER, {"kind": "canvas"})
        script_agent_replies(ctx.backend, plan_reply(TALLEST_TEXT, TALLEST_PLAN), TALLEST_TITLE,
                             by_intent=by_intent(TALLEST_PLAN, TALLEST_CONTENT), dataflow=project)
        open_dataflow(page, ctx, project, [])
        ctx.notes["warm"] = warm_sandbox(ctx)
        area = plan_area(TALLEST_PLAN, [])
        ctx.notes["plan_area"] = area
        ctx.notes["frame"] = frame_left_of_chat(page, area=area["area"])
        dismiss_toasts(page)

    def record(self, d) -> None:
        name = DATAFLOW_BUILDER[1]
        self.open_chat(d, DATAFLOW_BUILDER, says="Ask for a dataflow")
        self.ask(d, DATAFLOW_BUILDER, TALLEST_PROMPT, wait=("counts", {"nodes": 1}))
        d.wait("counts", args={"nodes": 2}, name="the second node dragged in")
        d.wait("counts", args={"nodes": 3}, name="the third node dragged in")
        d.wait("counts", args={"nodes": 3, "edges": 2}, name="the connections drawn")
        d.wait("reply_done", args={"says": TALLEST_TEXT[-30:], "title": TALLEST_TITLE}, name="the turn over")
        d.move(T(PLAN_CARD, "the plan's card"), name="rest on the plan's card", at=(0.5, 0.2),
               wait=("shown", {"sel": PLAN_CARD, "says": "3 nodes"}), hold=HOLD_OPENED)
        d.move(T(PLAN_WORDS, "the plan line"), name="rest on the plan line",
               wait=("shown", {"sel": PLAN_WORDS, "says": "Planned · 3 nodes"}), hold=HOLD_OPENED)
        d.click(T(f'{strip(name)} button:text-is("Solve")', "Solve"), name="Solve", hold=REST)
        d.cut("rows_ticked", args={"rows": 3}, name="Solve fills the code", limit=480)
        d.move(T(PLAN_CARD, "the plan's card"), name="rest on the ticked rows", at=(0.5, 0.6), hold=HOLD_OPENED)
        d.click(T(f'{strip(name)} button:text-is("Run workflow")', "Run workflow"), name="Run workflow",
                wait={"check": "node_done", "args": {"role": "chart"}, "limit": 240}, hold=HOLD_RESULT)
        d.move(T(node_box("%%chart%%"), "the bar chart"), name="rest on the bar chart", hold=HOLD_OPENED)


PICK_LOADER_TITLE = "Green roofs"
PICK_PLAN = {
    "goal": "Map Chicago's green roofs.",
    "nodes": [{"ref": "load", "nodeType": LOADER_TYPE, "title": PICK_LOADER_TITLE,
               "intent": "load Chicago's green roofs, with each roof's planted area"}],
    "edges": [],
}
PICK_PROMPT = "Load Chicago's green roofs."
PICK_PLAN_TEXT = "One loader for the green roofs."
PICK_TITLE = "Chicago's green roofs"
#: The loader's builder, asked before any source is picked: a one-line answer
#: that names what is missing, which ends its attempts and asks the Finder
#: (test_handoff_in_the_builders_chat_e2e's order of calls).
PICK_DECLINE = "No source names the green roofs yet: a dataset of them must be picked first"
PICK_CANDIDATES = json.dumps({"datasetCandidates": {"lanes": {"external": [], "catalog": [{
    "name": "Chicago Green Roofs", "sourceType": "catalog", "datasetId": GREEN_ROOFS,
    "fit": {"score": 95, "rationale": "the city's inventory of green roofs, with each roof's planted square feet"},
}]}}})
PICK_LOADER = f'import pandas as pd\nreturn pd.read_csv(curio_data_path("{GREEN_ROOFS}"))'
SOURCES_CARD = f'{CHAT} [role="group"][aria-label="Sources for {PICK_LOADER_TITLE}"]'


class AgentSourcePick(PlanScene):
    """A plan's loader waits for its source, picked from its Dataset
    Finder's candidates.

    Setup: a fresh account's saved empty dataflow, Chicago Green Roofs in
    its Data Catalog, the scripted model, the Dataflow Builder on the
    canvas; every call scripted in order (the plan, the title, the loader's
    builder declining, the Finder's candidates, the loader once picked); then,
    off camera through the page as the e2e test does: the chat opened, the
    prompt sent, the plan landed, Build & validate plan from the plan line's
    menu, until the card "Sources for Green roofs" shows and the plan line
    reads Paused; the loader framed left of the chat.

    Steps: the plan line "Paused · Green roofs needs a source" rested on;
    the Dataset Finder's badge, with its waiting dot, rested on; Show its
    sources; the card "Pick a source for" the loader rested on (the
    candidate and why it fits); its checkbox; Use this source; the card
    reads Recorded; the Builder builds the loader (the wait is cut) until the
    plan line reads "Ready · 1 node built"; the plan line rested on.

    Windows: ai-agents/agent-source-pick (~25 s, the whole take). Stills:
    none.

    Open questions: one candidate only (the e2e test's path); the clip
    opens on the paused chat rather than showing the pause arrive, since
    Build & validate runs off camera; whether Show its sources scrolls the
    chat when the card is already in view.
    """

    name = "agentsourcepick"
    windows = (("ai-agents/agent-source-pick", 25.0),)

    def setup(self, page, ctx) -> None:
        import re

        from ..utils import api_json, dismiss_toasts, script_agent_replies, use_scripted_llm
        from ..utils.dialogs import open_plan_actions

        project = account(page, ctx, dataflow="Green roofs")
        api_json(f"{ctx.backend}/api/dataflows/{project}/datasets/install", ctx.token, method="POST",
                 payload={"datasetId": GREEN_ROOFS}, timeout=120)
        use_scripted_llm(ctx.backend, ctx.token)
        attach(ctx, project, DATAFLOW_BUILDER, {"kind": "canvas"})
        script_agent_replies(ctx.backend, plan_reply(PICK_PLAN_TEXT, PICK_PLAN), PICK_TITLE, PICK_DECLINE,
                             PICK_CANDIDATES, PICK_LOADER, dataflow=project)
        open_dataflow(page, ctx, project, [])
        name = DATAFLOW_BUILDER[1]
        page.locator(badge(name)).first.click()
        panel = page.get_by_role("dialog", name=re.compile(rf"^Chat with {re.escape(name)}"))
        panel.wait_for(state="visible", timeout=20000)
        panel.get_by_role("textbox", name=re.compile(r"^Message ")).fill(PICK_PROMPT)
        panel.get_by_role("button", name="Send", exact=True).click()
        page.locator(PLAN_CARD).first.wait_for(state="visible", timeout=90000)
        # The title is the turn's last call: the build's calls come after it.
        page.wait_for_function("([sel, t]) => { const el = document.querySelector(sel);"
                               " return !!el && (el.getAttribute('aria-label') || '').includes(t); }",
                               arg=[CHAT, PICK_TITLE], timeout=30000)
        open_plan_actions(panel).get_by_role("menuitem", name=re.compile(r"^Build & validate plan")).click()
        page.locator(SOURCES_CARD).wait_for(state="visible", timeout=240000)
        page.wait_for_function("(sel) => ((document.querySelector(sel) || {}).innerText || '').startsWith('Paused')",
                               arg=PLAN_WORDS, timeout=60000)
        self.find_roles(page)
        ctx.notes["ids"] = dict(self.ids)
        ctx.notes["frame"] = frame_left_of_chat(page, ids=[self.ids["loader"]])
        dismiss_toasts(page)

    def record(self, d) -> None:
        name = DATAFLOW_BUILDER[1]
        d.move(T(PLAN_WORDS, "the plan line"), name="rest on the plan line: Paused",
               wait=("shown", {"sel": PLAN_WORDS, "says": f"{PICK_LOADER_TITLE} needs a source"}), hold=HOLD_OPENED)
        d.move(T(badge("Dataset Finder"), "the Dataset Finder's badge"), name="rest on the Finder's waiting badge",
               hold=HOLD_OPENED)
        d.click(T(f'{strip(name)} button:text-is("Show its sources")', "Show its sources"), name="Show its sources",
                wait=("shown", {"sel": SOURCES_CARD}), hold=HOLD_RESULT)
        d.move(T(SOURCES_CARD, "the card of its sources"), name="rest on the candidates and why each fits",
               at=(0.5, 0.35), hold=HOLD_OPENED)
        d.click(T(f'{SOURCES_CARD} [aria-label="Select Chicago Green Roofs"]', "Select Chicago Green Roofs"),
                name="pick Chicago Green Roofs",
                wait=("enabled", {"sel": f'{SOURCES_CARD} button:text-is("Use this source")'}), hold=REST)
        d.click(T(f'{SOURCES_CARD} button:text-is("Use this source")', "Use this source"), name="Use this source",
                wait=("shown", {"sel": f'{SOURCES_CARD} [role="status"]', "says": "Recorded"}), hold=HOLD_OPENED)
        d.cut("shown", args={"sel": PLAN_WORDS, "says": "Ready · 1 node built"}, name="the Builder builds the loader",
              limit=240)
        d.move(T(PLAN_WORDS, "the plan line"), name="rest on the plan line: Ready", hold=HOLD_OPENED)


MODAL = '[data-curio-modal-shell="true"]'
SKILL_DETAILS = f'{MODAL}[aria-label="Skill details"]'
BROWSE_DRAWER = '[data-curio-browse-drawer="true"]'
AGENT_DRAWER = '[data-curio-agent-catalog-drawer="true"]'
SKILL_CARDS = "article[data-skill-name]"
SKILLS_RAIL = 'aside[aria-label="Filter skills"]'
#: What agentskills adds to the Dataset Finder and takes out of it.
ADDED_SKILL = "research-notes"
REMOVED_SKILL = "data-sources"
SKILL_LIST = f'{CHAT} [role="listbox"][aria-label="Skills"]'
REPLY_SKILLS = f"{CHAT} [data-curio-reply-skills]"


class AgentSkills(AgentScene):
    """Skills: the Skill Catalog, an agent's skills changed in its details,
    and a chat's skills.

    Setup: a fresh account, the scripted model, the Researcher attached to
    example 17's first map, its replies scripted (an answer, a title); the
    Projects page.

    Steps: the top bar's Skill Catalog link (still skill-catalog/skills-rail);
    map-edits' card, its drawer's Used by rested on; its View details (still
    skill-catalog/skill-details), closed; the logo back to Projects,
    example 17's card, Open dataflow; the Agent Catalog, the Dataset
    Finder's details wheeled down to its skills; Add skill, research-notes
    (still ai-agents/agent-skills-added); Remove data-sources; Restore; the
    name catalogs opens its details over the agent's, closed; the details
    and the drawer closed; the Researcher's chat from its badge on the map;
    "/" typed lists its skills (still ai-agents/slash-list); the first
    picked; the question typed after it and sent; the reply in; More > Show
    run details; the reply's skills line (still ai-agents/reply-skills).

    Windows: ai-agents/agent-skills (planned ~25 s; the take as drafted runs
    longer, so the coordinator picks its span). Stills: the five above.

    Open questions: the chat is the Researcher's, since the Dataset Finder
    attaches to no node of example 17 here; the plan names the Finder's
    chat. Restore puts back the Finder's list, research-notes included, so
    the slash list shows the Researcher's own skills. Example 17 is opened
    through Projects and not run on camera, so its maps show unrun. The
    stacked skill details close with their own button (no tooltip).
    """

    name = "agentskills"
    take_seconds = 720.0
    windows = (("ai-agents/agent-skills", 25.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import script_agent_replies, wait_for_projects_page
        from ..utils.capture_waits import _wait_for_webfont

        project = example_17(page, ctx, self, [(RESEARCHER, {"kind": "node", "targetId": E17_MAP})], run=False)
        script_agent_replies(ctx.backend, RESEARCHER_ANSWER, RESEARCHER_TITLE, dataflow=project)
        self.ids["project"] = project
        page.goto(f"{ctx.frontend}/projects", wait_until="load")
        wait_for_projects_page(page, timeout=60000)
        _wait_for_webfont(page)

    def record(self, d) -> None:
        finder, finder_coord = DATASET_FINDER[1], DATASET_FINDER[0]
        details = f'{MODAL}:has([data-curio-agent-skills="true"])'
        skills = f'{details} [data-curio-agent-skills="true"]'
        # The Skill Catalog page.
        d.click(T(section_link("/catalog/skills"), "Skill Catalog"), name="open the Skill Catalog",
                wait=("cards", {"sel": SKILL_CARDS, "least": 10}), hold=HOLD_OPENED)
        d.move(BARE, name="rest on a bare spot", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still("skill-catalog/skills-rail", {"rail": SKILLS_RAIL}, name="still of the Skill Catalog and its rail")
        card = 'article[data-skill-name="map-edits"]'
        d.click(T(card, "map-edits' card"), name="select map-edits", at=(0.5, 0.3),
                wait=("shown", {"sel": BROWSE_DRAWER, "says": "Used by"}), hold=HOLD_OPENED)
        d.move(T(f"{BROWSE_DRAWER} :text-is('Used by')", "Used by"), name="rest on the agents that use it",
               hold=HOLD_OPENED)
        d.click(T(f'{card} button:text-is("View details")', "map-edits' View details"), name="map-edits' details",
                wait=("shown", {"sel": SKILL_DETAILS}), hold=HOLD_OPENED)
        d.still("skill-catalog/skill-details", {"modal": SKILL_DETAILS}, name="still of map-edits' details")
        d.click(T(f'{SKILL_DETAILS} > button[aria-label="Close"]', "close the details"), name="close the details",
                wait=("gone", {"sel": SKILL_DETAILS}), hold=HOLD_RESULT)
        # Back to Projects, and example 17 opened from its card.
        d.click(T(f'{MENU_BAR} a[href="/projects"]:has(img[alt="Curio"])', "the Curio logo"), name="back to Projects",
                wait=("cards", {"sel": f'[data-project-id="{self.ids["project"]}"]', "least": 1}), hold=HOLD_RESULT)
        d.click(T(f'[data-curio-projects-scroll="true"] [data-project-id="{self.ids["project"]}"]', "example 17's card"),
                name="select example 17", hold=REST)
        d.click(T('button:text-is("Open dataflow")', "Open dataflow"), name="Open dataflow",
                wait=("shown", {"sel": badge(RESEARCHER[1])}), hold=HOLD_OPENED)
        # The Dataset Finder's skills, in the Agent Catalog.
        d.click(T(_scenes.CATALOGS.format("Agent Catalog"), "Agent Catalog"), name="open the Agent Catalog",
                wait=("drawer_open", {"root": AGENT_DRAWER}), hold=HOLD_OPENED)
        d.click(T(f'{AGENT_DRAWER} article[data-agent-coord="{finder_coord}"] button[aria-label="View {finder} details"]',
                  f"{finder}'s details"), name=f"open the {finder}'s details", wait=("shown", {"sel": skills}),
                hold=HOLD_OPENED)
        d.reveal(T(skills, f"the {finder}'s skills"), at=(0.5, 0, 0, 16), name="wheel down to its skills")
        d.click(T(f'{skills} button:text-is("Add skill")', "Add skill"), name="Add skill",
                wait=("shown", {"sel": f'{skills} ul[aria-label="Skills to add to {finder}"]'}), hold=HOLD_RESULT)
        d.click(T(f'{skills} ul[aria-label="Skills to add to {finder}"] button:has-text("{ADDED_SKILL}")', ADDED_SKILL),
                name=f"add {ADDED_SKILL}", wait=("shown", {"sel": f'{skills} [data-curio-skill-row="{ADDED_SKILL}"]',
                                                           "gone": f'{skills} ul[aria-label^="Skills to add"]'}),
                hold=HOLD_OPENED)
        d.move(T(f'{skills} [data-curio-skill-row="{ADDED_SKILL}"]', f"{ADDED_SKILL}'s row"),
               name=f"rest on {ADDED_SKILL}'s row", at=(0.8, 0.5), hold=REST)
        d.still("ai-agents/agent-skills-added", {"skills": skills}, name="still of the skill added")
        d.click(T(f'{skills} button[aria-label="Remove {REMOVED_SKILL} from {finder}"]', f"Remove {REMOVED_SKILL}"),
                name=f"remove {REMOVED_SKILL}", wait=("gone", {"sel": f'{skills} [data-curio-skill-row="{REMOVED_SKILL}"]'}),
                hold=HOLD_RESULT)
        d.click(T(f'{skills} button:text-is("Restore")', "Restore"), name="Restore",
                wait=("shown", {"sel": f'{skills} [data-curio-skill-row="{REMOVED_SKILL}"]',
                                "gone": f'{skills} [data-curio-skill-row="{ADDED_SKILL}"]'}), hold=HOLD_OPENED)
        d.click(T(f'{skills} [data-curio-skill-row="catalogs"] button[aria-haspopup="dialog"]', "catalogs"),
                name="open catalogs' details from its name", wait=("shown", {"sel": SKILL_DETAILS}), hold=HOLD_OPENED)
        d.click(T(f'{SKILL_DETAILS} > button[aria-label="Close"]', "close catalogs' details"),
                name="close catalogs' details", wait=("gone", {"sel": SKILL_DETAILS}), hold=HOLD_RESULT)
        d.click(T(f'{details} > button[aria-label="Close"]', f"close the {finder}'s details"),
                name=f"close the {finder}'s details", wait=("gone", {"sel": details}), hold=HOLD_RESULT)
        d.click(T(f'{AGENT_DRAWER} button[aria-label="Close Agent Catalog drawer"]', "close the Agent Catalog"),
                name="close the Agent Catalog", wait=("drawer_closed", {"root": AGENT_DRAWER}), hold=HOLD_RESULT)
        # A chat's skills.
        self.open_chat(d, RESEARCHER)
        d.click(T(composer(RESEARCHER[1]), "Message Researcher"), name="click into Message Researcher", hold=REST)
        d.type("/", name="type /", wait=("shown", {"sel": f'{SKILL_LIST} [role="option"]'}), hold=HOLD_OPENED)
        d.still("ai-agents/slash-list", {"chat": CHAT, "list": SKILL_LIST}, name="still of the skills a / lists")
        d.click(T(f'{SKILL_LIST} [role="option"]', "the first skill", nth=0), name="pick the first skill",
                wait=("gone", {"sel": SKILL_LIST}), hold=REST)
        d.prompt(RESEARCHER_QUESTION, T(SEND, "Send"), name="send it",
                 wait=("reply_done", {"says": RESEARCHER_ANSWER[-40:], "title": RESEARCHER_TITLE}))
        self.run_details_on(d)
        d.move(T(REPLY_SKILLS, "the reply's skills"), name="rest on the reply's skills",
               wait=("shown", {"sel": REPLY_SKILLS}), hold=HOLD_OPENED)
        d.still("ai-agents/reply-skills", {"chat": CHAT, "skills": REPLY_SKILLS}, name="still of the reply's skills")

    def check_cards(self, page, args):
        """At least *least* of *sel*, as many as the read before."""
        count = page.locator(args["sel"]).count()
        last, self.state[f"cards:{args['sel']}"] = self.state.get(f"cards:{args['sel']}"), count
        if count < args["least"] or last != count:
            return NotYet(f"{count} of {args['sel']}, {last} the read before")
        return self.steady(page, args["sel"], args["sel"])

    def check_gone(self, page, args):
        return not page.evaluate(SHOWN_JS, fill(args["sel"], self.ids)) or NotYet(f"{args['sel']} still shows")


STREET_TREES = "street-trees"
#: The worked example's frontmatter as another client might write it
#: (test_user_skills_e2e): a colon in a plain value and an author field the
#: format does not define, which the review names as warnings.
STREET_TREES_FRONTMATTER = (
    "---\n"
    f"name: {STREET_TREES}\n"
    "description: Use this skill when: a dataflow counts or maps the city's street trees\n"
    "author: parks-team\n"
    "---\n"
)
SKILL_REVIEW = f'{MODAL} [data-curio-skill-review="true"]'


def street_trees_zip() -> bytes:
    """docs/examples/skills/street-trees, zipped as street-trees.zip, its
    SKILL.md under STREET_TREES_FRONTMATTER (the e2e test's zip)."""
    import io
    import zipfile
    from pathlib import Path

    from ..utils import REPO_ROOT

    folder = Path(REPO_ROOT, "docs", "examples", "skills", STREET_TREES)
    body = (folder / "SKILL.md").read_text(encoding="utf-8").split("\n---\n", 1)[1]
    sink = io.BytesIO()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{STREET_TREES}/SKILL.md", STREET_TREES_FRONTMATTER + body)
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.name != "SKILL.md":
                archive.writestr(f"{STREET_TREES}/{path.relative_to(folder).as_posix()}", path.read_text(encoding="utf-8"))
    return sink.getvalue()


class UserSkills(AgentScene):
    """A skill of one's own imported on the Skill Catalog page, stills only.

    Setup: a fresh account on the Skill Catalog page; Import skill opened
    and street-trees.zip (docs/examples/skills/street-trees, zipped in
    memory with the e2e test's frontmatter) given to its Files or a zip
    field, until the review shows: its format warnings, its files and the
    agents that use it, each ticked.

    Steps: the Researcher unticked, as the e2e test does; still
    skills-and-agents/skill-import-review; Import; the skill in the grid and
    in its drawer; its card wheeled into view; still
    skill-catalog/own-skill-drawer; its View details, resting on Export
    (not pressed: a download would show Chrome's download bubble).

    Windows: none. Stills: skills-and-agents/skill-import-review (box
    ``modal``), skill-catalog/own-skill-drawer (boxes ``drawer`` and
    ``card``).

    Open questions: the file is given off camera (set_input_files), since a
    real file dialog would be a window of its own; whether the guide wants
    the Researcher unticked.
    """

    name = "userskills"
    video = False
    take_seconds = 300.0

    def setup(self, page, ctx) -> None:
        account(page, ctx)
        page.goto(f"{ctx.frontend}/catalog/skills", wait_until="load")
        page.locator(SKILL_CARDS).first.wait_for(state="visible", timeout=60000)
        page.get_by_role("button", name="Import skill").click()
        page.locator(f'{MODAL} input[aria-label="Skill files"]').set_input_files(
            files=[{"name": f"{STREET_TREES}.zip", "mimeType": "application/zip", "buffer": street_trees_zip()}])
        page.locator(SKILL_REVIEW).wait_for(state="visible", timeout=30000)

    def record(self, d) -> None:
        researcher = f'{SKILL_REVIEW} label:has-text("Researcher") input[type="checkbox"]'
        d.wait("shown", args={"sel": SKILL_REVIEW, "says": "not in the format"}, name="the review in")
        d.click(T(researcher, "the Researcher's box"), name="untick the Researcher",
                wait=("unchecked", {"sel": researcher}), hold=REST)
        d.move(T("#skill-import-title", "the dialog's title"), name="rest on the dialog's title", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still("skills-and-agents/skill-import-review", {"modal": MODAL}, name="still of the import's review")
        d.click(T(f'{MODAL} button:text-is("Import")', "Import"), name="Import",
                wait=("shown", {"sel": BROWSE_DRAWER, "says": "You imported it", "gone": MODAL}), hold=HOLD_RESULT)
        card = f'article[data-skill-name="{STREET_TREES}"]'
        d.reveal(T(card, "street-trees' card"), name="wheel to street-trees' card")
        d.move(BARE, name="rest on a bare spot", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still("skill-catalog/own-skill-drawer", {"drawer": BROWSE_DRAWER, "card": card},
                name="still of the skill's own drawer")
        d.click(T(f'{card} button:text-is("View details")', "View details"), name="street-trees' details",
                wait=("shown", {"sel": SKILL_DETAILS}), hold=HOLD_RESULT)
        d.move(T(f'{SKILL_DETAILS} button:text-is("Export")', "Export"), name="rest on Export", tooltip=True,
               hold=HOLD_RESULT)

    def check_unchecked(self, page, args):
        loc = page.locator(args["sel"])
        return (loc.count() == 1 and not loc.first.is_checked()) or NotYet(f"{args['sel']} is still ticked")


TOGETHER_PROMPT = "Keep the roofs with more than 10,000 sq ft planted and chart how much each plants."
TOGETHER_TEXT = ("Two nodes after your loader: a Python node that keeps the larger green roofs, and a Vega-Lite "
                 "histogram of their planted area.")
TOGETHER_TITLE = "Larger green roofs"
TOGETHER_RENAME = ", city inventory"


def together_plan(loader: str) -> dict:
    """The Builder's plan after the owner's loader *loader*: a filter, then a
    chart, wired from the loader by its id."""
    return {
        "goal": "Chart how much Chicago's larger green roofs plant.",
        "nodes": [
            {"ref": "filter", "nodeType": PYTHON_TYPE, "title": "Larger green roofs",
             "intent": "Keep the green roofs with more than 10,000 square feet planted."},
            {"ref": "chart", "nodeType": VEGA_TYPE, "title": "Planted area",
             "intent": "Draw a histogram of the planted square feet of those roofs."},
        ],
        "edges": [{"from": loader, "to": "filter", "toHandle": "in"},
                  {"from": "filter", "to": "chart", "toHandle": "in"}],
    }


TOGETHER_CONTENT = {
    "filter": ("# The green roofs with more than 10,000 square feet planted.\n"
               'df = input_0\nreturn df[df["VEGETATED_SQFT"] > 10000]'),
    "chart": json.dumps({
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "mark": "bar",
        "encoding": {"x": {"field": "VEGETATED_SQFT", "type": "quantitative", "bin": {"maxbins": 20},
                           "title": "Planted area (sq ft)"},
                     "y": {"aggregate": "count", "type": "quantitative", "title": "Roofs"}},
    }, indent=2),
}
GREEN_ROOFS_GRIP = f'#datasets-palette [data-dataset-id="{GREEN_ROOFS}"] > div[draggable="true"]'
#: ``() => {dx, dy}``: where the dataflow's origin is on the canvas's pane.
ORIGIN_ON_PANE_JS = r"""() => {
    const rf = window.__curio_reactFlow;
    const s = rf.flowToScreenPosition({x: 0, y: 0});
    const r = document.querySelector('.react-flow__pane').getBoundingClientRect();
    return {dx: Math.round(s.x - r.left), dy: Math.round(s.y - r.top)};
}"""


class AgentBuildsTogether(PlanScene):
    """The owner and the Dataflow Builder build one dataflow at once.

    Setup: a fresh account's saved empty dataflow, Chicago Green Roofs in
    its Data Catalog, the scripted model, the Dataflow Builder on the
    canvas; the area the loader and the plan land in framed left of where
    the chat opens (the plan laid out by plans._plan_positions beside a
    loader at the dataflow's origin); the sandbox warmed.

    Steps: the Data Catalog palette; Chicago Green Roofs dragged to the
    dataflow's origin, a Data Loading node (its check scripts the Builder's
    replies then: the plan, wired from that loader's id, and the title, with
    Solve's calls answered by intent); the palette closed; the Builder's
    chat from its badge; the ask sent; its cursor drags a Python node, then
    a Vega-Lite node, and wires them (a wait each); the plan line "Planned ·
    2 nodes"; Solve; while it builds, the owner clicks the loader's title
    and types after it, then clicks the canvas; the rows tick (cut when
    long); Run workflow draws the chart; View > Provenance lists "Dataflow
    Builder, asked by" the owner and the owner's own changes.

    Windows: ai-agents/agent-builds-with-you (~35 s, the whole take).
    Stills: none.

    Open questions: Solve on the scripted model may end before the rename,
    so the rename may not overlap the build; the title is typed after the
    old one, since no key on camera selects it; "set its widget" is not
    drafted: a dropped loader holds no widget to set that the draft could
    name. The loader's own code is the palette's.
    """

    name = "agentbuildstogether"
    take_seconds = 720.0
    windows = (("ai-agents/agent-builds-with-you", 35.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, dismiss_toasts, use_scripted_llm
        from .probe_agent import plan_area
        from .scenes import warm_sandbox

        project = account(page, ctx, dataflow="Green roofs together")
        api_json(f"{ctx.backend}/api/dataflows/{project}/datasets/install", ctx.token, method="POST",
                 payload={"datasetId": GREEN_ROOFS}, timeout=120)
        use_scripted_llm(ctx.backend, ctx.token)
        attach(ctx, project, DATAFLOW_BUILDER, {"kind": "canvas"})
        self.state["api"] = (ctx.backend, ctx.token, project)
        open_dataflow(page, ctx, project, [])
        ctx.notes["warm"] = warm_sandbox(ctx)
        laid = plan_area(together_plan("loader"), [{"id": "loader", "x": 0, "y": 0}])
        x0, y0, x1, y1 = laid["area"]
        area = [min(x0, 0), min(y0, 0), max(x1, 525), max(y1, 350)]
        ctx.notes["frame"] = frame_left_of_chat(page, area=area)
        self.state["drop"] = ctx.notes["drop"] = page.evaluate(ORIGIN_ON_PANE_JS)
        dismiss_toasts(page)

    def record(self, d) -> None:
        name = DATAFLOW_BUILDER[1]
        drop = self.state["drop"]
        d.click(T(_scenes.TRIGGER.format("datasets"), "Data Catalog palette"), name="open the Data Catalog palette",
                wait=("region_open", {"region": "Dataset palette", "has": GREEN_ROOFS_GRIP}), hold=HOLD_OPENED)
        d.drag(T(GREEN_ROOFS_GRIP, "Chicago Green Roofs' handle"), T(_scenes.PANE, "the canvas"),
               name="drag Chicago Green Roofs onto the canvas", drop_at=(0, 0, drop["dx"], drop["dy"]), how="dnd",
               wait={"check": "loader_dropped", "limit": 30})
        d.click(T(_scenes.TRIGGER.format("datasets"), "Data Catalog palette"), name="close the Data Catalog palette",
                wait=("region_closed", {"region": "Dataset palette"}), hold=HOLD_RESULT)
        self.open_chat(d, DATAFLOW_BUILDER)
        self.ask(d, DATAFLOW_BUILDER, TOGETHER_PROMPT, wait=("counts", {"nodes": 2}))
        d.wait("counts", args={"nodes": 3}, name="the Vega-Lite node dragged in")
        d.wait("counts", args={"nodes": 3, "edges": 2}, name="the connections drawn")
        d.wait("reply_done", args={"says": TOGETHER_TEXT[-30:], "title": TOGETHER_TITLE}, name="the turn over")
        d.move(T(PLAN_WORDS, "the plan line"), name="rest on the plan line",
               wait=("shown", {"sel": PLAN_WORDS, "says": "Planned · 2 nodes"}), hold=HOLD_OPENED)
        d.click(T(f'{strip(name)} button:text-is("Solve")', "Solve"), name="Solve", hold=REST)
        d.click(T(node_box("%%loader%%") + ' button[data-curio-node-title="true"]', "the loader's title"),
                name="click the loader's title", wait=("shown", {"sel": node_box("%%loader%%") +
                                                                 ' input[aria-label="Node title"]'}), hold=REST)
        d.type(TOGETHER_RENAME, name="type after the loader's title", hold=REST)
        d.click(BARE, name="click the canvas, which keeps the title", hold=HOLD_RESULT)
        d.wait("rows_ticked", args={"rows": 2}, name="the rows ticked", limit=480)
        d.click(T(f'{strip(name)} button:text-is("Run workflow")', "Run workflow"), name="Run workflow",
                wait={"check": "node_done", "args": {"role": "chart"}, "limit": 240}, hold=HOLD_RESULT)
        d.click(T(VIEW_MENU, "View menu"), name="open the View menu", wait=("menu_open", {"label": "View"}),
                hold=HOLD_RESULT)
        d.click(menu_item("Provenance"), name="View > Provenance",
                wait=("provenance_lists", {"says": "Dataflow Builder, asked by"}), hold=HOLD_OPENED)
        d.move(T(f'{PROVENANCE} [data-provenance-item]:has-text("Dataflow Builder, asked by")',
                 "the Builder's version", nth=0), name="rest on the Builder's version", hold=HOLD_OPENED)

    def check_loader_dropped(self, page, args):
        """The dataset's Data Loading node on the canvas; at the first read
        that finds it, the Builder's replies are scripted, wired from it."""
        from ..utils import script_agent_replies

        ids = page.evaluate(IDS_OF_TYPE_JS, LOADER_TYPE) or []
        if len(ids) != 1:
            return NotYet(f"the canvas holds {len(ids)} Data Loading nodes")
        if self.ids.get("loader") != ids[0]:
            self.ids["loader"] = ids[0]
            backend, _token, project = self.state["api"]
            plan = together_plan(ids[0])
            script_agent_replies(backend, plan_reply(TOGETHER_TEXT, plan), TOGETHER_TITLE,
                                 by_intent=by_intent(plan, TOGETHER_CONTENT), dataflow=project)
        return self.steady(page, "loader", node_box(ids[0]))


# --- run 9: collaboration, two people, the owner's screen recorded -----------

#: The editor the owner invites: an account of its own, the same in every
#: take (stub-login re-uses it), whose username starts with the initials of
#: its name, so the letters of the node's lock chip (a username's first two)
#: and of its chip in the dock agree.
EDITOR_USERNAME = "bpatel"
EDITOR_NAME = "Ben Patel"
INVITE = '[data-testid="invite-editors-dialog"]'
PEOPLE = '[role="group"][aria-label="People here"]'
EDITOR_CHIP = f'{PEOPLE} button[data-collab-participant][aria-label*="{EDITOR_NAME}"]'
SHARE_MENU = _scenes.MENU.format("Share")
PYTHON_LINES = f"{node_box(E17_PYTHON)} .monaco-editor .view-lines"
TOAST = '[aria-label="Notifications"] .toast'
#: Example 17's Python node holds four lines: its import, an empty line, a
#: comment and its return. The editor types on the empty line and the owner
#: after the return, at the same time; neither needs a Return.
EDITOR_LINE, EDITOR_TYPES = 2, "# Ben checked the shapes"
OWNER_LINE, OWNER_TYPES = 4, "  # one row per ZIP"
#: What the owner's tab says once the editor removed the node the owner was in.
REMOVED_SAYS = f"{EDITOR_NAME} removed this node while you were editing it."
#: The page's canvas bound to the dataflow's doc: it then colors everyone
#: else's caret (test_collaboration_doc_e2e's open).
BOUND_JS = "() => !!document.querySelector('style#curio-remote-cursors')"
ATTACHED_JS = "(sel) => !!document.querySelector(sel)"

#: ``({nodeId, line}) => {dx, dy, k} | {...}``: a point just past the end of
#: *line* in the node's code, from the top-left of its ``.view-lines``, in
#: CSS pixels at the canvas's zoom (*k*); without dx, what is wrong.
LINE_END_JS = r"""({nodeId, line}) => {
    const nodeEl = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    const el = nodeEl && nodeEl.querySelector('.monaco-editor');
    const lines = el && el.querySelector('.view-lines');
    const editors = (window.monaco && window.monaco.editor && window.monaco.editor.getEditors()) || [];
    const editor = el && editors.find((e) => el.contains(e.getDomNode()));
    if (!editor || !lines) return {editor: !!editor, lines: !!lines};
    const model = editor.getModel();
    if (!model || model.getLineCount() < line) return {lineCount: model ? model.getLineCount() : 0};
    const at = editor.getScrolledVisiblePosition({lineNumber: line, column: model.getLineMaxColumn(line)});
    if (!at) return {hidden: line};
    const dom = editor.getDomNode().getBoundingClientRect(), box = lines.getBoundingClientRect();
    const k = dom.width / ((editor.getLayoutInfo() || {}).width || dom.width);
    const x = Math.min(dom.left + (at.left + 16) * k, box.right - 4), y = dom.top + (at.top + at.height / 2) * k;
    return {dx: Math.round(x - box.left), dy: Math.round(y - box.top), k, text: model.getLineContent(line)};
}"""


class SecondBrowser:
    """The editor's own browser: the system Chrome, headless, in a thread of
    its own with its own Playwright (a Playwright belongs to its thread, and
    the take's is on this one), at the owner's window size. Its page is
    driven by jobs, each a callable of the page, run in order; the take never
    records it.

    The scenes have no teardown, so whoever starts one keeps a finalizer that
    stops it when the take's scene is let go."""

    def __init__(self, backend: str, *, size=_scenes.SCREEN_CSS, limit: float = 120.0):
        import queue
        import threading

        self.jobs: queue.Queue = queue.Queue()
        self.started = threading.Event()
        self.error = None
        self.launched = None
        self.thread = threading.Thread(target=self._run, args=(backend, size), daemon=True,
                                       name="guide-second-browser")
        self.thread.start()
        if not self.started.wait(limit) or self.error:
            raise TakeFailed(f"the editor's browser did not start: {self.error or f'nothing in {limit:.0f} s'}")

    def _run(self, backend: str, size) -> None:
        from playwright.sync_api import sync_playwright

        from .chrome import find_chrome

        try:
            with sync_playwright() as pw:
                try:
                    browser = pw.chromium.launch(executable_path=find_chrome(), headless=True, timeout=90000)
                    self.launched = "the system Chrome, headless"
                except Exception as exc:  # Playwright's own Chromium, where that Chrome does not start
                    browser = pw.chromium.launch(headless=True, timeout=90000)
                    self.launched = f"Playwright's Chromium; the system Chrome: {exc!r}"[:400]
                context = browser.new_context(viewport={"width": size[0], "height": size[1]}, device_scale_factor=2)
                context.add_init_script(f"window.__CURIO_BACKEND_URL__ = {json.dumps(backend)};")
                page = context.new_page()
                self.started.set()
                while True:
                    job = self.jobs.get()
                    if job is None:
                        break
                    fn, done = job
                    try:
                        done["value"] = fn(page)
                    except Exception as exc:  # handed to whoever waits on the job
                        done["error"] = exc
                    finally:
                        done["event"].set()
                context.close()
                browser.close()
        except Exception as exc:  # said by the constructor, or by the next job's wait
            self.error = repr(exc)[:500]
            self.started.set()

    def submit(self, fn) -> dict:
        """*fn* queued; its record, whose ``event`` is set once it ran."""
        import threading

        done = {"event": threading.Event()}
        self.jobs.put((fn, done))
        return done

    def call(self, fn, limit: float = 120.0):
        done = self.submit(fn)
        if not done["event"].wait(limit):
            raise TakeFailed(f"a job of the editor's browser did not end in {limit:.0f} s")
        if "error" in done:
            raise done["error"]
        return done.get("value")

    def stop(self) -> None:
        self.jobs.put(None)
        self.thread.join(timeout=30)


def show_code(page, node_id: str) -> None:
    """Off camera, in either person's page: the node on its Code tab, if it
    has tabs, and its code editor shown."""
    tab = page.locator(f'{node_box(node_id)} .nav-link[data-rr-ui-event-key="code"]')
    if tab.count() and "active" not in (tab.first.get_attribute("class") or ""):
        tab.first.dispatch_event("click")
    page.locator(f"{node_box(node_id)} .monaco-editor .view-lines").first.wait_for(state="visible", timeout=30000)


def editor_opens(frontend: str, token: str, project: str):
    """The editor's job: signed in, the dataflow's page open, its Python
    node's code shown, the canvas bound to the dataflow's doc, and the node
    framed alone as the owner's is (a dataflow opens on a view that may
    leave it below the window, where the editor's jobs could not reach it)."""

    def job(page):
        from ..utils import install_session_cookie

        install_session_cookie(page, frontend, token)
        page.goto(f"{frontend}/dataflow/{project}", wait_until="load", timeout=120000)
        page.wait_for_function("() => !!window.__curio_reactFlow", timeout=60000)
        page.locator(node_box(E17_PYTHON)).wait_for(state="attached", timeout=60000)
        show_code(page, E17_PYTHON)
        page.wait_for_function(BOUND_JS, timeout=60000)
        return frame_left_of_chat(page, ids=[E17_PYTHON], chat=0)

    return job


def editor_points(page) -> bool:
    """The editor's job: its pointer glides over the Python node, toward its
    code, in a dozen moves."""
    box = page.locator(node_box(E17_PYTHON)).bounding_box()
    if not box:
        raise AssertionError("the editor's page shows no Python node")
    for k in range(12):
        f = k / 11
        page.mouse.move(box["x"] + box["width"] * (0.2 + 0.4 * f), box["y"] + box["height"] * (0.15 + 0.35 * f))
        time.sleep(0.12)
    return True


def editor_types(line: int, text: str, delay_ms: int = 90):
    """The editor's job: *text* typed at the end of *line* of the Python
    node's code, a key at a time, as test_collaboration_doc_e2e types (a
    click on the code, then keys to the line)."""

    def job(page):
        page.locator(PYTHON_LINES).first.click()
        page.keyboard.press("Control+Home")
        for _ in range(line - 1):
            page.keyboard.press("ArrowDown")
        page.keyboard.press("End")
        page.keyboard.type(text, delay=delay_ms)
        return True

    return job


def editor_removes(page) -> str:
    """The editor's job: the Python node removed with its Delete node tool,
    and Remove answered when its tab asks first (someone else is in it)."""
    node = page.locator(node_box(E17_PYTHON))
    node.locator('[data-curio-node-title="true"]').first.hover()
    node.locator('button[aria-label="Delete node"]').first.click()
    ask = page.locator(_scenes.confirm("Remove"))
    try:
        ask.wait_for(state="visible", timeout=8000)
    except Exception:  # this tab saw nobody else in the node, so it removed it at once
        return "removed with no question"
    ask.click()
    return "asked, then removed"


class Collaboration(Scene):
    """Two people on one dataflow; only the owner's screen is recorded.

    Setup: the editor's account (``bpatel``, Ben Patel) made over HTTP; a
    fresh owner's copy of example 17 opened (not run: the scene is about its
    Python node's code), the node on its Code tab, framed alone at zoom 1,
    the canvas bound to the dataflow's doc; the editor's own headless Chrome
    started (SecondBrowser), which a finalizer stops.

    Steps (owner): Share > Invite editors; a click into Username, the
    editor's username typed; Add, the editor listed; Done. The editor opens
    the dataflow in its browser (a check starts it; the wait is cut): its
    chip joins the people in the dock, rested on until its tooltip names it
    (still collaboration/people-in-dock). The owner's pointer goes to the
    canvas; the editor's pointer glides over the Python node, named. The
    owner clicks just past the end of the node's return line; the editor
    starts typing on the node's empty line, and the owner types after the
    return at once, each with the other's named caret in view (still
    collaboration/typing-together, once both edits are in and the editor's
    caret shows). A click on the editor's chip centers the view on the
    editor's pointer.

    Windows: collaboration/collaboration (~30 s, the whole take). Stills:
    collaboration/people-in-dock (box ``people``),
    collaboration/typing-together (box ``node``).

    Open questions: the editor's pointer and keys come over the network, so
    the waits on them (planned, with the driver's margin) may differ between
    the takes by more than 0.1 s; a second Chrome, headless, runs beside the
    recorded one and may cost the recording frames; the people chip's
    tooltip is on its wrapper, so the rest waits for one saying the editor's
    name rather than reading the button's data-tooltip; the last click keeps
    the zoom, so the view may barely move when the editor's pointer is near
    the middle already.

    Suspected app flaw the editor's username hides: a node's lock chip shows
    the first two letters of the username (UniversalNode.tsx, lockingLetters)
    while the dock's chip and COLLABORATION.md say initials, so an editor
    "doc_editor_e2e" named Doc Editor shows DO on the node and DE in the
    dock; ``bpatel`` (Ben Patel) gives BP on both.
    """

    name = "collaboration"
    take_seconds = 600.0
    windows = (("collaboration/collaboration", 30.0),)

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts, stub_db_user

        editor = stub_db_user(ctx.backend, username=EDITOR_USERNAME, name=EDITOR_NAME)
        sign_in(page, ctx)
        project = project_id(ctx, EXAMPLE_17)
        self.state["editor"] = (ctx.frontend, editor["token"], project)
        open_dataflow(page, ctx, project, [E17_PYTHON])
        show_code(page, E17_PYTHON)
        page.wait_for_function(BOUND_JS, timeout=60000)
        ctx.notes["frame"] = frame_left_of_chat(page, ids=[E17_PYTHON], chat=0)
        self.browser = SecondBrowser(ctx.backend)
        weakref.finalize(self, self.browser.stop)
        self.notes["editor_browser"] = self.browser.launched
        dismiss_toasts(page)

    def record(self, d) -> None:
        d.click(T(SHARE_MENU, "Share menu"), name="open the Share menu", wait=("menu_open", {"label": "Share"}),
                hold=HOLD_RESULT)
        d.click(menu_item("Invite editors"), name="Share > Invite editors", wait=("shown", {"sel": INVITE}),
                hold=HOLD_OPENED)
        d.click(T(f"{INVITE} input", "the Username field"), name="click into Username", hold=REST)
        d.type(EDITOR_USERNAME, name="type the editor's username", hold=REST)
        d.click(T(f'{INVITE} button:text-is("Add")', "Add"), name="Add",
                wait=("shown", {"sel": f'{INVITE} li[data-editor="{EDITOR_USERNAME}"]'}), hold=HOLD_RESULT)
        d.click(T(f'{INVITE} button:text-is("Done")', "Done"), name="Done", wait=("gone", {"sel": INVITE}),
                hold=HOLD_RESULT)
        d.cut("editor_joined", name="the editor opens the dataflow", limit=180)
        d.move(T(EDITOR_CHIP, f"{EDITOR_NAME}'s chip"), name=f"rest on {EDITOR_NAME}'s chip", tooltip=EDITOR_NAME,
               hold=HOLD_OPENED)
        d.still("collaboration/people-in-dock", {"people": PEOPLE}, name="still of the people in the dock")
        d.move(BARE, name="rest on the canvas", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.wait("editor_pointing", name="the editor's pointer over the node", limit=30, hold=HOLD_RESULT)
        end = self.return_line_end(d)
        d.click(T(PYTHON_LINES, "the Python node's code"), name="click past the end of its return line",
                at=(0, 0, end["dx"], end["dy"]), wait="owner_caret", hold=REST)
        d.wait("editor_typing", name="the editor starts typing", limit=30)
        d.type(OWNER_TYPES, name="type in the same node", hold=REST)
        d.wait("both_typed", name="both edits in the node", limit=60, hold=HOLD_RESULT)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still("collaboration/typing-together", {"node": node_box(E17_PYTHON)}, name="still of typing together")
        # The chip's tooltip is on its wrapper and its only text hidden
        # initials: named here, the driver never reads the button's own.
        d.click(T(EDITOR_CHIP, f"{EDITOR_NAME}'s chip"), name="go to the editor from its chip", tooltip=EDITOR_NAME,
                wait="viewport_settled", hold=HOLD_OPENED)

    def return_line_end(self, d) -> dict:
        """Where the owner clicks to be past the end of the Python node's
        return line (OWNER_LINE), read off camera; a model that holds other
        lines than the example's fails the take."""
        end = d.page.evaluate(LINE_END_JS, {"nodeId": E17_PYTHON, "line": OWNER_LINE}) or {}
        self.notes["line_end"] = end
        if "dx" not in end or not str(end.get("text") or "").startswith("return"):
            raise TakeFailed(f"line {OWNER_LINE} of the Python node's code is not its return, on screen: {end}")
        return end

    def check_shown(self, page, args):
        sel = fill(args["sel"], self.ids)
        if not page.evaluate(SHOWN_JS, sel):
            return NotYet(f"{sel} shows nothing")
        if args.get("says") and not text_shown(page, sel, args["says"]):
            return NotYet(f"{sel} does not say {args['says']!r}")
        return self.steady(page, args["sel"], args["sel"])

    def check_gone(self, page, args):
        return not page.evaluate(SHOWN_JS, fill(args["sel"], self.ids)) or NotYet(f"{args['sel']} still shows")

    def job(self, key: str, fn) -> dict:
        """The editor's job *key*, queued at the first read that asks for it."""
        if key not in self.state:
            self.state[key] = self.browser.submit(fn)
        done = self.state[key]
        if done["event"].is_set() and "error" in done:
            raise TakeFailed(f"the editor's {key}: {done['error']!r}"[:600])
        return done

    def check_editor_joined(self, page, args):
        """The editor's page open on the dataflow, and the editor's chip
        among the owner's people."""
        done = self.job("join", editor_opens(*self.state["editor"]))
        if not done["event"].is_set():
            return NotYet("the editor's page is still opening")
        if not page.evaluate(SHOWN_JS, EDITOR_CHIP):
            return NotYet(f"no chip of {EDITOR_NAME} among the people here")
        return self.steady(page, "people", PEOPLE)

    def check_editor_pointing(self, page, args):
        """The editor's glide done, and someone else's pointer on the
        owner's canvas."""
        done = self.job("point", editor_points)
        if not page.evaluate(SHOWN_JS, "[data-canvas-cursor] svg"):
            return NotYet("no one else's pointer drawn on the canvas")
        return done["event"].is_set() or NotYet("the editor's pointer still moving")

    def check_owner_caret(self, page, args):
        got = page.evaluate(_scenes.EDITOR_JS, E17_PYTHON) or {}
        return got.get("focus") or NotYet(f"the node's code editor reads {got}")

    def check_editor_typing(self, page, args):
        """The editor's typing begun (queued at the first read) and its first
        keys in the owner's tab."""
        self.job("type", editor_types(EDITOR_LINE, EDITOR_TYPES))
        value = (page.evaluate(_scenes.EDITOR_JS, E17_PYTHON) or {}).get("value") or ""
        return EDITOR_TYPES[:6] in value or NotYet("none of the editor's keys has come yet")

    def check_both_typed(self, page, args):
        """Both edits in the owner's tab, the editor's typing over, its
        caret in the node, and the node still."""
        done = self.job("type", editor_types(EDITOR_LINE, EDITOR_TYPES))
        value = (page.evaluate(_scenes.EDITOR_JS, E17_PYTHON) or {}).get("value") or ""
        if OWNER_TYPES not in value or EDITOR_TYPES not in value or not done["event"].is_set():
            return NotYet(f"the node holds {value!r}"[:300])
        if not page.evaluate(ATTACHED_JS, f"{node_box(E17_PYTHON)} .yRemoteSelectionHead"):
            return NotYet("no caret of the editor's in the node's code")
        return self.steady(page, "node", node_box(E17_PYTHON))


class CollaborationRemove(Collaboration):
    """Removing a node someone else is in, both ways, stills only.

    Setup: as collaboration, the editor invited over HTTP; the editor's
    browser opens the dataflow and types on the Python node's empty line, so
    the owner's tab shows the node's lock chip.

    Steps (owner): the pointer on the node's title (its header tools show);
    Delete node, named by its tooltip; the question "Ben Patel is editing
    this node. Remove it anyway?", the pointer on its title (still
    collaboration/removal-question); Keep. Then the owner clicks past the end
    of the node's return line, so the owner is in it; the editor removes the
    node in its browser (its Delete node, and Remove when its tab asks; the
    wait is cut), and the owner's tab says "Ben Patel removed this node while
    you were editing it." with Put it back (still
    collaboration/removed-while-editing).

    Windows: none. Stills: collaboration/removal-question (box ``dialog``),
    collaboration/removed-while-editing (box ``toast``).

    Both stills are the owner's screen, as COLLABORATION.md's rows say them
    from the viewer's side ("You remove a node someone is typing in",
    "Someone removes a node while you type in it"); the 1x frame of the
    second, from test_collaboration_doc_e2e, was the editor's screen.

    Open questions: the toast names the remover only when the remover's note
    comes within a second (REMOVER_WAIT_MS), else it says Someone and the
    check never passes.
    """

    name = "collaborationremove"
    video = False
    take_seconds = 480.0
    windows = ()

    def setup(self, page, ctx) -> None:
        from ..utils import api_json

        super().setup(page, ctx)
        frontend, token, project = self.state["editor"]
        api_json(f"{ctx.backend}/api/projects/{project}/editors", ctx.token, method="POST",
                 payload={"username": EDITOR_USERNAME})
        self.browser.call(editor_opens(frontend, token, project))
        self.browser.call(editor_types(EDITOR_LINE, EDITOR_TYPES))
        page.locator(f"{node_box(E17_PYTHON)} .collab-lock-chip").wait_for(state="visible", timeout=30000)

    def record(self, d) -> None:
        d.move(T(f'{node_box(E17_PYTHON)} [data-curio-node-title="true"]', "the Python node's title", nth=0),
               name="rest on the node's title", hold=REST)
        d.click(T(f'{node_box(E17_PYTHON)} button[aria-label="Delete node"]', "Delete node"),
                name="Delete node", wait=("confirm_open", {"label": "Remove"}), hold=HOLD_OPENED)
        d.move(T(f"{_scenes.MODAL} h2", "the question's title"), name="rest on the question's title", hold=REST)
        d.wait("no_tooltip", name="no tooltip on screen")
        d.still("collaboration/removal-question", {"dialog": _scenes.MODAL}, name="still of the removal question")
        d.click(T(_scenes.confirm("Keep"), "the dialog's Keep"), name="Keep",
                wait=("gone", {"sel": _scenes.MODAL}), hold=HOLD_RESULT)
        end = self.return_line_end(d)
        d.click(T(PYTHON_LINES, "the Python node's code"), name="click past the end of its return line",
                at=(0, 0, end["dx"], end["dy"]), wait="owner_caret", hold=REST)
        d.cut("editor_removed", name="the editor removes the node", limit=60)
        d.still("collaboration/removed-while-editing", {"toast": TOAST}, name="still of the node removed")

    def check_editor_removed(self, page, args):
        """The editor's removal (queued at the first read) done, the node off
        the owner's canvas, and the one toast on screen naming the editor,
        still."""
        done = self.job("remove", editor_removes)
        if page.evaluate(SHOWN_JS, node_box(E17_PYTHON)):
            return NotYet("the Python node is still on the owner's canvas")
        toasts = page.evaluate(TOASTS_JS) or []
        if len(toasts) != 1 or REMOVED_SAYS not in toasts[0]:
            return NotYet(f"the owner's toasts: {toasts}")
        if not done["event"].is_set():
            return NotYet("the editor's removal still running")
        self.notes["editor_removed"] = done.get("value")
        return self.steady(page, "toast", TOAST)


SCENES.update({scene.name: scene for scene in (ApiSettings, Discovery, ModelCatalog, Monitor, AgentResearcher,
                                               AgentNodeBuilder, AgentDataflowBuilder, AgentSourcePick, AgentSkills,
                                               UserSkills, AgentBuildsTogether, Collaboration, CollaborationRemove)})
