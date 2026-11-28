"""Playwright E2E: Curio draws every surface in its two fonts.

Rubik for words and Source Code Pro for code: the two fonts Curio ships
(``src/styles/fonts.css``), named by its two font tokens
(``--curio-font-family`` and ``--curio-font-mono``, ``src/styles/curioTokens.css``).
The owner asked on 11-28: "is everything in Curio using Rubik or something
else? This should be standardized".

The tests read what the browser draws, not what a stylesheet says:

* every text shown on a surface, element by element, by its computed font,
  which must be one of the two tokens (a code surface the code token);
* each font as loaded: a ``FontFace`` of it loaded, and ``document.fonts.check``;
* a few words of the surfaces that inherit the page's font, by the font Chrome
  drew them in (DevTools' platform fonts).

Bootstrap, which several components import, gives the page's body the system
font. Every surface that set no font of its own drew in it: a node's code card,
a Simple View's table, a widget, the agent chat, the dashboard's page.

The last test starts a code editor while Source Code Pro is still on its way,
on a stand-in wider than it, and checks that once the font lands the editor
measures it again: its column positions fall on the text it draws.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_one_font_e2e.py -v
"""

from __future__ import annotations

import base64
import glob
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from playwright.sync_api import expect

from .utils import (
    REPO_ROOT,
    _wait_for_reactflow_ready,
    activate_header_icon,
    api_json,
    dismiss_toasts,
    end_routes,
    node_locator,
    play_node,
    require_owner_view,
    require_project_page,
    require_user_auth,
    stub_db_login,
    wait_for_node_done,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

FRONTEND_SRC = os.path.join(REPO_ROOT, "utk_curio", "frontend", "urban-workflows", "src")
TOKENS_CSS = os.path.join(FRONTEND_SRC, "styles", "curioTokens.css")
FONT_FILES = os.path.join(FRONTEND_SRC, "assets", "fonts")

#: The first family of each token: the font Curio ships for it.
WORDS_FONT = "Rubik"
CODE_FONT = "Source Code Pro"

#: The example the canvas test opens: a Data Loading node, a Python node with
#: three widgets, a Simple View of its rows and a Python node that prints them.
FILTER_ROWS = os.path.join(REPO_ROOT, "docs", "examples", "dataflows", "filter-rows-with-widgets.json")
FILTER = "filter-rows"
VIEW = "show-table"
PRINT = "print-rows"

AGENT = "agent.curio.dataflow-builder@1"
AGENT_NAME = "Dataflow Builder"
CHAT_PANEL = '[role="dialog"][aria-label^="Chat with"]'

#: How long a page gets to finish loading its fonts before they are read.
FONTS_TIMEOUT_MS = 15000

# Every text shown under *selector*, by its computed font: each must be one of
# the two tokens' (for a code surface the code token's; for words the words
# token's). Each token's own computed list comes from a probe set in it, so the
# comparison is the browser's own serialization. A code editor appends its own
# fallbacks to the family it is given, so code is matched as a prefix. Text in
# an SVG is left out: a chart, a map or an icon draws its own.
_FONTS_UNDER_JS = r"""({ selector, kind }) => {
    const probe = (value) => {
        const el = document.createElement('span');
        el.style.fontFamily = value;
        document.body.appendChild(el);
        const family = getComputedStyle(el).fontFamily;
        el.remove();
        return family;
    };
    const words = probe('var(--curio-font-family)');
    const code = probe('var(--curio-font-mono)');
    const isCode = (family) => family === code || family.startsWith(code + ',');
    const allowed = (family) => kind === 'code' ? isCode(family)
        : kind === 'words' ? family === words
        : family === words || isCode(family);
    const shown = (el) => {
        if (el.closest('svg')) return false;
        const box = el.getBoundingClientRect();
        if (box.width < 1 || box.height < 1) return false;
        if (box.right <= 0 || box.bottom <= 0 || box.left >= innerWidth || box.top >= innerHeight) return false;
        return !el.checkVisibility || el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    };
    const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'OPTION', 'OPTGROUP']);
    const TYPED = new Set(['', 'text', 'search', 'email', 'password', 'number', 'url', 'tel']);
    const said = (el) => {
        if (SKIP.has(el.tagName)) return '';
        if (el instanceof HTMLInputElement) return TYPED.has(el.type) ? (el.value || el.placeholder || '').trim() : '';
        if (el instanceof HTMLTextAreaElement) return (el.value || el.placeholder || '').trim();
        if (el instanceof HTMLSelectElement) return ((el.selectedOptions[0] || {}).textContent || '').trim();
        let text = '';
        for (const child of el.childNodes) if (child.nodeType === Node.TEXT_NODE) text += child.textContent;
        return text.replace(/\s+/g, ' ').trim();
    };
    const named = (el) => {
        const first = typeof el.className === 'string' ? el.className.trim().split(/\s+/)[0] : '';
        return el.tagName.toLowerCase() + (first ? '.' + first : '');
    };
    const roots = [...document.querySelectorAll(selector)];
    let checked = 0;
    const strays = [];
    for (const root of roots) {
        for (const el of [root, ...root.querySelectorAll('*')]) {
            const text = said(el);
            if (!text || !shown(el)) continue;
            checked += 1;
            const family = getComputedStyle(el).fontFamily;
            if (!allowed(family)) strays.push({ what: named(el), text: text.slice(0, 40), family });
        }
    }
    return { found: roots.length, checked, strays, tokens: { words, code } };
}"""

# The page's own font, each token's list as computed, and whether each shipped
# font is loaded: by document.fonts.check, and by a FontFace of it that loaded
# (check() alone says yes for a family with no @font-face at all).
_PAGE_FONTS_JS = r"""(families) => {
    const probe = (value) => {
        const el = document.createElement('span');
        el.style.fontFamily = value;
        document.body.appendChild(el);
        const family = getComputedStyle(el).fontFamily;
        el.remove();
        return family;
    };
    const loaded = {};
    for (const family of families) {
        const faces = [...document.fonts].filter((f) => f.family.replace(/["']/g, '') === family);
        loaded[family] = {
            check: document.fonts.check(`12px "${family}"`),
            face: faces.some((f) => f.status === 'loaded'),
        };
    }
    return {
        body: getComputedStyle(document.body).fontFamily,
        words: probe('var(--curio-font-family)'),
        code: probe('var(--curio-font-mono)'),
        loaded,
    };
}"""


def _short(family: str) -> str:
    return family if len(family) <= 60 else family[:57] + "..."


def _fonts_settled(page) -> None:
    """Wait until the page has no font still loading. Never fails: what loaded
    is read and judged by the caller."""
    try:
        page.wait_for_function("document.fonts && document.fonts.status === 'loaded'", timeout=FONTS_TIMEOUT_MS)
    except Exception:  # noqa: BLE001
        # Still loading: the reading after it says what did load.
        return


def _check_page(page, page_name: str, failures: list[str]) -> None:
    """The page's own font is the words token, each token's first family is
    the font Curio ships for it, and both are loaded."""
    _fonts_settled(page)
    fonts = page.evaluate(_PAGE_FONTS_JS, [WORDS_FONT, CODE_FONT])
    if not fonts["words"].startswith(f"{WORDS_FONT},"):
        failures.append(f"{page_name}: the words token starts with something other than {WORDS_FONT}: {_short(fonts['words'])}")
    if not fonts["code"].startswith(f'"{CODE_FONT}",'):
        failures.append(f"{page_name}: the code token starts with something other than {CODE_FONT}: {_short(fonts['code'])}")
    if fonts["body"] != fonts["words"]:
        failures.append(f"{page_name}: the page's own font is {_short(fonts['body'])}, not the words token")
    for family, state in fonts["loaded"].items():
        if not (state["check"] and state["face"]):
            failures.append(
                f"{page_name}: {family} is not loaded (document.fonts.check: {state['check']}, "
                f"a loaded FontFace of it: {state['face']})"
            )


def _check_surface(page, surface: str, selector: str, failures: list[str], *, kind: str = "any") -> None:
    """Every text shown under *selector* in Curio's fonts: ``any`` either
    token, ``words`` the words token, ``code`` the code token."""
    reading = page.evaluate(_FONTS_UNDER_JS, {"selector": selector, "kind": kind})
    if not reading["found"]:
        failures.append(f"{surface}: nothing on the page matches {selector}")
        return
    if not reading["checked"]:
        failures.append(f"{surface}: no text shows under {selector}, so this checks nothing")
        return
    strays = reading["strays"]
    if strays:
        listed = "; ".join(f"{s['what']} {s['text']!r} in {_short(s['family'])}" for s in strays[:8])
        more = f"; and {len(strays) - 8} more" if len(strays) > 8 else ""
        wanted = {"code": "the code font", "words": "the words font"}.get(kind, "either of Curio's fonts")
        failures.append(f"{surface}: {len(strays)} of {reading['checked']} texts are not in {wanted}: {listed}{more}")


class _DrawnFonts:
    """The fonts Chrome drew an element's text in, from DevTools (the platform
    fonts its Computed pane lists), one session for the page."""

    def __init__(self, page) -> None:
        self._cdp = page.context.new_cdp_session(page)

    def check(self, surface: str, selector: str, family: str, failures: list[str]) -> None:
        """The font that drew most of *selector*'s text is *family*, shipped."""
        # Enabled again for each read, as the page may have navigated since.
        self._cdp.send("DOM.enable")
        self._cdp.send("CSS.enable")
        root = self._cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
        node = self._cdp.send("DOM.querySelector", {"nodeId": root, "selector": selector}).get("nodeId")
        if not node:
            failures.append(f"{surface}: nothing on the page matches {selector}, so no drawn font was read")
            return
        fonts = self._cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node}).get("fonts") or []
        if not fonts:
            failures.append(f"{surface}: Chrome drew no text for {selector}")
            return
        drawn = max(fonts, key=lambda font: font.get("glyphCount", 0))
        if not (drawn.get("familyName", "").lower().startswith(family.lower()) and drawn.get("isCustomFont")):
            failures.append(
                f"{surface}: {selector} is drawn in {drawn.get('familyName')!r} "
                f"({'a shipped font' if drawn.get('isCustomFont') else 'a system font'}), not {family}"
            )

    def detach(self) -> None:
        try:
            self._cdp.detach()
        except Exception:  # noqa: BLE001
            # The page may be closing, which ends the session too.
            return


def _small_spec(name: str) -> dict:
    return {
        "dataflow": {
            "name": name,
            "task": "",
            "nodes": [
                {
                    "id": "one-font-node",
                    "type": "curio.builtin/python-computation",
                    "x": 300,
                    "y": 200,
                    "content": "return 1",
                    "in": "DEFAULT",
                    "out": "DEFAULT",
                    "goal": "",
                    "metadata": {"keywords": []},
                }
            ],
            "edges": [],
        }
    }


def test_the_sign_in_page_the_projects_page_and_a_dashboard_draw_in_curios_fonts(
    app_frontend: "FrontendPage", current_server: str, page,
):
    require_project_page()
    require_user_auth()
    page.emulate_media(reduced_motion="reduce")
    failures: list[str] = []
    base = app_frontend.base_url
    drawn = _DrawnFonts(page)
    try:
        # The sign-in page, before any session.
        page.goto(f"{base}/auth/signin")
        page.get_by_label("Username or Email").wait_for(state="visible", timeout=30000)
        _check_page(page, "the sign-in page", failures)
        _check_surface(page, "the sign-in page", "body", failures)

        # The projects page, with one dataflow on it.
        login = stub_db_login(
            page, base, current_server,
            username=f"onefont_{uuid.uuid4().hex[:8]}", name="One Font",
            project_name="One font", project_spec=_small_spec("One font"),
        )
        project_id = login["project"]["id"]
        page.goto(f"{base}/projects")
        page.locator(f'[data-curio-projects-scroll="true"] [data-project-id="{project_id}"]').wait_for(
            state="visible", timeout=30000,
        )
        dismiss_toasts(page)
        _check_page(page, "the projects page", failures)
        _check_surface(page, "the projects page", "body", failures)

        # The dataflow's dashboard, with nothing pinned to it.
        page.goto(f"{base}/dashboard/{project_id}")
        page.get_by_test_id("dashboard-empty").wait_for(state="visible", timeout=45000)
        dismiss_toasts(page)
        _check_page(page, "the dashboard", failures)
        _check_surface(page, "the dashboard", "body", failures)
        _check_surface(page, "the dashboard's empty state", '[data-testid="dashboard-empty"]', failures, kind="words")
        drawn.check("the dashboard's empty state", '[data-testid="dashboard-empty"] span', WORDS_FONT, failures)
    finally:
        drawn.detach()
    assert not failures, "\n".join(failures)


def _open_tab(page, node_id: str, key: str) -> None:
    tab = node_locator(page, node_id).locator(f'.nav-link[data-rr-ui-event-key="{key}"]').first
    tab.wait_for(state="visible", timeout=15000)
    if "active" not in (tab.get_attribute("class") or ""):
        tab.dispatch_event("click")
    page.wait_for_function(
        """([nodeId, key]) => {
            const el = document.querySelector(
                `.react-flow__node[data-id="${nodeId}"] .nav-link[data-rr-ui-event-key="${key}"]`);
            return !!el && el.classList.contains("active");
        }""",
        arg=[node_id, key],
        timeout=10000,
    )


def test_a_canvas_its_nodes_widgets_code_a_dialog_and_the_agent_chat_draw_in_curios_fonts(
    app_frontend: "FrontendPage", current_server: str, page,
):
    require_project_page()
    require_user_auth()
    page.emulate_media(reduced_motion="reduce")
    with open(FILTER_ROWS, encoding="utf-8") as handle:
        spec = json.load(handle)
    login = stub_db_login(
        page, app_frontend.base_url, current_server,
        username=f"onefont_{uuid.uuid4().hex[:8]}", name="One Font Canvas",
        project_name=spec["dataflow"]["name"], project_spec=spec,
    )
    project_id = login["project"]["id"]
    # The Dataflow Builder on the canvas, so its dock and chat are there.
    agents = f"{current_server}/api/agents/projects/{project_id}"
    api_json(f"{agents}/install", login["token"], method="POST", payload={"coord": AGENT})
    api_json(f"{agents}/attachments", login["token"], method="POST",
             payload={"coord": AGENT, "target": {"kind": "canvas"}})

    page.goto(f"{app_frontend.base_url}/dataflow/{project_id}")
    require_owner_view(page)
    _wait_for_reactflow_ready(page)
    node_locator(page, PRINT).wait_for(state="visible", timeout=45000)
    dismiss_toasts(page)

    # A run, for the output under the code and the Simple View's table.
    play_node(page, PRINT)
    wait_for_node_done(page, PRINT, node_type="PYTHON_COMPUTATION", timeout_ms=120000)
    wait_for_node_settled(page, VIEW, node_type="VIS_SIMPLE", timeout_ms=120000)
    node_locator(page, VIEW).locator("tbody td").first.wait_for(state="visible", timeout=30000)
    node_locator(page, PRINT).locator(".monaco-editor .view-line").first.wait_for(state="visible", timeout=30000)
    _open_tab(page, FILTER, "widgets")
    node_locator(page, FILTER).locator("[data-widgets-panel] [data-widget-row]").first.wait_for(
        state="visible", timeout=15000,
    )
    dismiss_toasts(page)

    failures: list[str] = []
    drawn = _DrawnFonts(page)
    try:
        _check_page(page, "the canvas", failures)
        print_node = f'.react-flow__node[data-id="{PRINT}"]'
        _check_surface(page, "a node card", print_node, failures)
        _check_surface(page, "a node's title", f"{print_node} [data-curio-node-title]", failures, kind="words")
        _check_surface(page, "a code editor", f"{print_node} .monaco-editor .view-lines", failures, kind="code")
        _check_surface(page, "a node's output", f"{print_node} [data-curio-node-output]", failures, kind="code")
        _check_surface(page, "a widget", f'.react-flow__node[data-id="{FILTER}"] [data-widgets-panel]', failures)
        _check_surface(page, "a Simple View's table", f'.react-flow__node[data-id="{VIEW}"] table', failures, kind="words")
        _check_surface(page, "the canvas page", "body", failures)
        drawn.check("a code editor", f"{print_node} .monaco-editor .view-line span span", CODE_FONT, failures)
        drawn.check("a node's output", f"{print_node} [data-curio-node-output]", CODE_FONT, failures)
        drawn.check("a Simple View's table", f'.react-flow__node[data-id="{VIEW}"] tbody td', WORDS_FONT, failures)
        drawn.check(
            "a widget", f'.react-flow__node[data-id="{FILTER}"] [data-widgets-panel] [data-widget-row] span',
            WORDS_FONT, failures,
        )

        # A dialog: the node's description, from its header's info button.
        print_card = node_locator(page, PRINT)
        print_card.hover()
        info = print_card.locator('button[data-tooltip^="About"]').first
        info.wait_for(state="visible", timeout=20000)
        activate_header_icon(info)
        dialog = page.locator('[data-curio-modal-shell="true"]')
        expect(dialog.get_by_role("heading", name="Description")).to_be_visible(timeout=15000)
        _check_surface(page, "a dialog", '[data-curio-modal-shell="true"]', failures)
        dialog.get_by_role("button", name="Close", exact=True).last.click()
        expect(dialog).to_have_count(0, timeout=10000)

        # The agent chat, opened from the dock.
        page.mouse.move(2, 2)
        opener = page.get_by_role("button", name=re.compile(rf"^Open chat with {re.escape(AGENT_NAME)}")).first
        expect(opener).to_be_visible(timeout=30000)
        opener.click()
        expect(page.get_by_role("dialog", name=re.compile(rf"^Chat with {re.escape(AGENT_NAME)}"))).to_be_visible(
            timeout=20000,
        )
        _fonts_settled(page)
        _check_surface(page, "the agent chat", CHAT_PANEL, failures)
    finally:
        drawn.detach()
    assert not failures, "\n".join(failures)


# ---------------------------------------------------------------------------
# A code editor started before its font loaded
# ---------------------------------------------------------------------------

#: How much wider than Source Code Pro the stand-in draws: wide enough that a
#: width measured on it is far from one measured on the font itself.
STAND_IN_SIZE = "150%"


def _code_font_fallbacks() -> list[str]:
    """The families the code token falls back to, as curioTokens.css lists
    them, but its first and the generic ``monospace``."""
    with open(TOKENS_CSS, encoding="utf-8") as handle:
        tokens = handle.read()
    value = re.search(r"--curio-font-mono:\s*([^;]+);", tokens).group(1)
    families = [part.strip().strip("\"'") for part in value.split(",")]
    return [family for family in families[1:] if family != "monospace"]


def _code_font_files() -> set[str]:
    """The digests of the code font's files, by which its requests are told
    apart: the build names its files by a hash of their own."""
    return {
        hashlib.sha256(Path(path).read_bytes()).hexdigest()
        for path in glob.glob(os.path.join(FONT_FILES, "source-code-pro-*.woff2"))
    }


# One code line of the node's editor as Monaco has measured it and as it draws
# it, in the editor's own pixels (the canvas's zoom taken out): Monaco's width
# of a character, the width each character of the line takes as drawn, where
# Monaco puts the column after the line's last character, and where the line's
# text ends.
_EDITOR_LINE_JS = r"""(nodeId) => {
    const node = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    const monaco = window.monaco;
    if (!node || !monaco) return { ready: false, why: !node ? 'no node' : 'no window.monaco' };
    const editor = monaco.editor.getEditors().find((e) => node.contains(e.getDomNode()));
    if (!editor) return { ready: false, why: 'no code editor in the node' };
    const dom = editor.getDomNode();
    const text = editor.getModel().getLineContent(1).replace(/\s+$/, '');
    const flat = (s) => s.split(String.fromCharCode(160)).join(' ').replace(/\s+$/, '');
    const line = [...dom.querySelectorAll('.view-lines .view-line')].find((el) => flat(el.textContent) === text);
    const span = line && line.firstElementChild;
    if (!span || !text) return { ready: false, why: 'line 1 is not drawn yet' };
    const zoom = dom.getBoundingClientRect().width / dom.offsetWidth;
    const box = span.getBoundingClientRect();
    const end = editor.getScrolledVisiblePosition({ lineNumber: 1, column: text.length + 1 });
    const info = editor.getOption(monaco.editor.EditorOption.fontInfo);
    return {
        ready: true,
        chars: text.length,
        fontSize: info.fontSize,
        measured: info.typicalHalfwidthCharacterWidth,
        drawn: box.width / zoom / text.length,
        endColumn: end ? end.left : null,
        endText: (box.right - dom.getBoundingClientRect().left) / zoom,
        codeFont: [...document.fonts]
            .filter((f) => f.family.replace(/["']/g, '') === 'Source Code Pro')
            .map((f) => f.status),
    };
}"""


def _editor_line(page, node_id: str, *, timeout: float = 30) -> dict:
    deadline = time.time() + timeout
    reading = page.evaluate(_EDITOR_LINE_JS, node_id)
    while not reading.get("ready") and time.time() < deadline:
        page.wait_for_timeout(250)
        reading = page.evaluate(_EDITOR_LINE_JS, node_id)
    assert reading.get("ready"), f"the node's code editor never drew its first line: {reading.get('why')}"
    return reading


def test_a_code_editor_started_before_its_font_loaded_measures_the_font_once_it_lands(
    app_frontend: "FrontendPage", current_server: str, page,
):
    require_project_page()
    require_user_auth()
    page.emulate_media(reduced_motion="reduce")

    # The code font's files are held until the editor has started.
    code_files = _code_font_files()
    held: list = []
    asked: list[str] = []

    def hold_the_code_font(route) -> None:
        response = route.fetch()
        if hashlib.sha256(response.body()).hexdigest() in code_files:
            asked.append(route.request.url)
            held.append((route, response))
        else:
            route.fulfill(response=response)

    def release() -> list[str]:
        """Let every held request through; what could not be, and why."""
        refused = []
        while held:
            route, response = held.pop()
            try:
                route.fulfill(response=response)
            except Exception as error:  # noqa: BLE001
                # The page gave the request up, which the font's state then says.
                refused.append(f"{route.request.url}: {error}")
        return refused

    # The stand-in for the system's code font: Source Code Pro's own latin
    # file, drawn half again as wide, under every family the token falls back
    # to, from its bytes, so it is there before the page draws. A real system
    # monospace font is about as wide as Source Code Pro, so a width measured
    # on it would look right by chance.
    stand_in = Path(FONT_FILES, "source-code-pro-latin.woff2")
    stand_in_b64 = base64.b64encode(stand_in.read_bytes()).decode("ascii") if stand_in.is_file() else ""
    page.route("**/*.woff2", hold_the_code_font)
    page.add_init_script(
        "(() => {"
        f" const bytes = Uint8Array.from(atob('{stand_in_b64}'), (c) => c.charCodeAt(0));"
        f" for (const name of {json.dumps(_code_font_fallbacks())}) {{"
        f" document.fonts.add(new FontFace(name, bytes, {{ sizeAdjust: '{STAND_IN_SIZE}' }})); }}"
        " })()"
    )

    first_line = "# " + "abcdefghij" * 3
    spec = _small_spec("A late code font")
    spec["dataflow"]["nodes"][0]["content"] = f"{first_line}\nreturn 1\n"
    node_id = spec["dataflow"]["nodes"][0]["id"]
    try:
        login = stub_db_login(
            page, app_frontend.base_url, current_server,
            username=f"onefont_{uuid.uuid4().hex[:8]}", name="One Font Editor",
            project_name="A late code font", project_spec=spec,
        )
        # Not to the page's load event, which a held font holds back.
        page.goto(f"{app_frontend.base_url}/dataflow/{login['project']['id']}", wait_until="domcontentloaded")
        require_owner_view(page)
        node_locator(page, node_id).wait_for(state="visible", timeout=45000)

        before = _editor_line(page, node_id)
        assert held, (
            f"the page never asked for {CODE_FONT}'s files ({len(code_files)} in src/assets/fonts), "
            f"so the editor could not have started before it: {before}"
        )
        print(f"held {CODE_FONT}'s files: {asked}; the editor started on {before}")
        assert "loaded" not in before["codeFont"], f"{CODE_FONT} loaded while its files were held: {before}"
        assert abs(before["measured"] - before["drawn"]) <= 0.02 and before["drawn"] > 0.7 * before["fontSize"], (
            "the editor did not start on the stand-in, so this proves nothing: Monaco measured "
            f"{before['measured']:.3f} px a character and drew {before['drawn']:.3f} px at "
            f"{before['fontSize']} px: {before}"
        )

        # The font lands: its requests answered while their route still holds
        # them (taking the route off lets Playwright pass them on itself).
        refused = release()
        page.unroute("**/*.woff2", hold_the_code_font)
        try:
            page.wait_for_function(
                "() => [...document.fonts].some((f) => f.family.replace(/[\"']/g, '') === 'Source Code Pro'"
                " && f.status === 'loaded')",
                timeout=FONTS_TIMEOUT_MS,
            )
        except Exception:  # noqa: BLE001
            # Said with what the page asked for and what it holds now.
            raise AssertionError(
                f"{CODE_FONT} never loaded once its files were let through: held {asked}, "
                f"refused {refused}, now {_editor_line(page, node_id)}"
            ) from None

        # It draws the line, and the editor measures it again: its widths and
        # the column after the line's end fall on the text it draws.
        deadline = time.time() + 5
        after = _editor_line(page, node_id)
        while time.time() < deadline and not (
            after["drawn"] < before["drawn"] - 1
            and abs(after["measured"] - after["drawn"]) <= 0.02
            and after["endColumn"] is not None
            and abs(after["endColumn"] - after["endText"]) <= 1
        ):
            page.wait_for_timeout(200)
            after = _editor_line(page, node_id)
        assert after["drawn"] < before["drawn"] - 1, (
            f"the line still draws as wide as on the stand-in once {CODE_FONT} loaded: before {before}, after {after}"
        )
        assert abs(after["measured"] - after["drawn"]) <= 0.02, (
            f"the editor kept the stand-in's widths after {CODE_FONT} loaded: it measures "
            f"{after['measured']:.3f} px a character and draws {after['drawn']:.3f} px (before {before}, after {after})"
        )
        assert after["endColumn"] is not None and abs(after["endColumn"] - after["endText"]) <= 1, (
            f"the column after line 1's last character is at {after['endColumn']} px and its text ends at "
            f"{after['endText']:.1f} px: the caret would not land where the text is (before {before}, after {after})"
        )
    finally:
        release()
        end_routes(page)
