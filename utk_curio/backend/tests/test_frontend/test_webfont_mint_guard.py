"""The mint guard must tell a loaded webfont from a fallback (#333).

The app's fonts are Rubik for words and Source Code Pro for code, which it
ships (``src/styles/fonts.css``, with its files in ``src/assets/fonts``);
everything after them in their stacks is a system fallback. So whether they
load decides the TYPEFACE, not just the antialiasing, and a baseline minted
before they did disagrees with every later run forever, for a reason no diff
percentage explains.

This test exists because the obvious check is wrong. ``document.fonts.check(
'12px Rubik')`` answers "would this render?", and when the stylesheet never
arrived there is no ``@font-face`` for Rubik at all, so the family resolves
straight to a system font and check() reports **true**. Measured while writing
the guard, with ``fonts.googleapis.com`` blackholed (Rubik came from there
then): check() said true, the capture came out in a different typeface, and it
sat 9.05% away from the real baseline - past the budget of both scenes the
guard protects.

``_wait_for_webfont`` therefore asks whether a ``FontFace`` of each family is
actually loaded, which is the thing that is empty when its ``@font-face`` is
gone. The pages below come from a stand-in origin this test answers itself,
with Curio's own font files, so no case needs a network.
"""
from __future__ import annotations

from pathlib import Path

from utk_curio.backend.tests.test_frontend.utils import (
    REPO_ROOT,
    WEBFONT_FAMILY,
    _wait_for_webfont,
    end_routes,
)

FONT_FILES = Path(REPO_ROOT, "utk_curio", "frontend", "urban-workflows", "src", "assets", "fonts")

#: Where the pages and their fonts are served from, by the test's own route.
ORIGIN = "https://fonts.curio.test"

#: The font Curio ships for code, beside WEBFONT_FAMILY for words.
CODE_FAMILY = "Source Code Pro"

_TEXT = "<body><span>boundaries neighborhoods chicago</span> <code>return input_0</code></body></html>"
_STYLE = "body{font-family:Rubik,Arial,sans-serif} code{font-family:'Source Code Pro',monospace}"


def _face(family: str, file: str) -> str:
    return f"@font-face{{font-family:'{family}';src:url('/fonts/{file}') format('woff2');}}"


_WITH_BOTH = (
    "<!doctype html><html><head><style>"
    + _face("Rubik", "rubik-latin.woff2")
    + _face(CODE_FAMILY, "source-code-pro-latin.woff2")
    + _STYLE
    + "</style></head>"
    + _TEXT
)

# The code font's @font-face gone, as when its files or its rule are: words
# load, and code resolves straight to a system fallback, which check() calls
# rendered.
_WITHOUT_THE_CODE_FONT = (
    "<!doctype html><html><head><style>"
    + _face("Rubik", "rubik-latin.woff2")
    + _STYLE
    + "</style></head>"
    + _TEXT
)

# The failure mode reproduced without touching DNS: no stylesheet, so no
# @font-face, so nothing for the family to resolve to but a system fallback.
_WITHOUT_FONT = """<!doctype html><html><head>
<style>body{font-family:Rubik,Arial,sans-serif}</style></head>
<body><span>boundaries neighborhoods chicago</span></body></html>"""


def _open(page, html: str) -> None:
    """Open *html* at ORIGIN, its fonts answered from Curio's files and
    anything else refused."""

    def answer(route) -> None:
        path = route.request.url[len(ORIGIN):].split("?")[0]
        if path in ("", "/"):
            route.fulfill(status=200, content_type="text/html", body=html)
        elif path.startswith("/fonts/") and (FONT_FILES / path[len("/fonts/"):]).is_file():
            route.fulfill(status=200, content_type="font/woff2", body=(FONT_FILES / path[len("/fonts/"):]).read_bytes())
        else:
            route.fulfill(status=404, body="")

    page.route(f"{ORIGIN}/**", answer)
    page.goto(f"{ORIGIN}/", wait_until="load")


def test_it_reports_false_when_the_stylesheet_never_arrived(page):
    page.set_content(_WITHOUT_FONT, wait_until="load")
    assert _wait_for_webfont(page) is False, (
        f"the guard believed {WEBFONT_FAMILY} was loaded with no @font-face for "
        f"it; a baseline minted in this state would be in a fallback typeface"
    )


def test_it_reports_true_when_both_webfonts_load(page):
    try:
        _open(page, _WITH_BOTH)
        loaded = _wait_for_webfont(page)
        faces = page.evaluate("() => [...document.fonts].map((f) => `${f.family}: ${f.status}`)")
        assert loaded is True, (
            f"the guard did not see {WEBFONT_FAMILY} and {CODE_FAMILY} loaded from Curio's own files: {faces}"
        )
    finally:
        end_routes(page)


def test_it_reports_false_when_the_code_font_never_arrived(page):
    try:
        _open(page, _WITHOUT_THE_CODE_FONT)
        assert _wait_for_webfont(page) is False, (
            f"the guard believed {CODE_FAMILY} was loaded with no @font-face for it, because "
            f"{WEBFONT_FAMILY} was; a baseline minted in this state would show its code in a fallback typeface"
        )
    finally:
        end_routes(page)
