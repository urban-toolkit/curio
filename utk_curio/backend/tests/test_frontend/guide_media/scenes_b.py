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

Each scene's docstring says its steps, its clip windows and stills, and what
the draft is unsure of: the dry run's questions.
"""

from __future__ import annotations

import json
import weakref

from . import scenes as _scenes
from .driver import BARE, HOLD_OPENED, HOLD_RESULT, REST, NotYet
from .driver import target as T
from .scenes import DRAWER_JS, SCENES, SHOWN_JS, Scene, account

#: The top bar every signed-in page shows (GlobalPageHeader).
MENU_BAR = '[data-curio-menu-bar="true"]'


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
        d.click(T(f'{MENU_BAR} a[href="{self.LINK}"]', self.LINK_NAME), name=f"open the {self.LINK_NAME}",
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


SCENES.update({scene.name: scene for scene in (ApiSettings, Discovery, ModelCatalog, Monitor)})
