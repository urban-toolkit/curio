"""A Solve's probes that send a saved key (``solve/rounds.py``), through the
real probe (``verify.verify_external_source``) and egress (``egress.fetch``),
over a stand-in for the key's host: no request leaves the process, and every
key is fake.

A key goes only to the origin it is saved for, its host over https on the
default port, on the first request and on every redirect. The evidence a
probe gives holds no part of the key, in any form a URL or JSON writes it,
wherever the probe cuts a text short."""

from __future__ import annotations

import html
import json
import re
from urllib.parse import quote, quote_plus

import pytest

from utk_curio.backend.app.agents.application import source_grounding as sg
from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.app.agents.application.solve import rounds
from utk_curio.backend.tests._support.short_keys import SHORT
from utk_curio.backend.tests._support.short_keys import forms as short_forms
from utk_curio.backend.tests._support.url_readings import dialed

HOME = "api.census.gov"
#: The one origin a key saved for :data:`HOME` goes to.
HOME_ORIGIN = ("https", HOME, 443)
#: A fake key with characters a URL escapes: no test holds a real key.
KEY = "fAkE+k3y/V4lu3=9q8w7e6r5t"
#: The placeholder a composed request holds where its code sends the key.
PLACEHOLDER = quote_plus(sg.SECRET_SENTINEL.format(name="census"))
CANDIDATE = 'k = curio_secret("census")'
#: The probes that send the key: the composed request's, and the keyed
#: probe's with each delivery.
PROBES = ["placeholder", "keyed query", "keyed header"]
#: Origins of the key's host other than its own.
OTHER_ORIGINS = [f"http://{HOME}", f"https://{HOME}:8443"]


def _resolver(host):
    if host == HOME:
        return ["93.184.216.34"]
    raise OSError(f"unknown host {host}")


def _twice(value: str) -> str:
    """*value* escaped twice, as a sign-in redirect's ``next=`` writes the
    URL of a request that holds it escaped once."""
    return quote(quote_plus(value), safe="")


def _forms(value: str) -> set[str]:
    """*value* as written, as a URL writes it once or twice (``quote``,
    ``quote_plus``, either with its escapes in small letters), and as JSON
    may write it (``\\/`` for ``/``)."""
    forms = {value.replace("/", "\\/")}
    for encoded in (value, quote(value, safe=""), quote_plus(value), _twice(value)):
        head, *escapes = encoded.split("%")
        forms |= {encoded, head + "".join("%" + escape[:2].lower() + escape[2:] for escape in escapes)}
    return forms


#: JSON's escape of a character by its code in four hex digits.
_JSON_ESCAPE = re.compile(re.escape(chr(92)) + "u([0-9a-fA-F]{4})")


def _json_escaped(value: str) -> str:
    """*value* with each character in JSON's escape of four hex digits, in
    small letters and capitals in turn."""
    return "".join(
        chr(92) + "u" + format(ord(character), "04X" if at % 2 else "04x") for at, character in enumerate(value)
    )


def _html_referenced(value: str) -> str:
    """*value* with each character an HTML character reference."""
    return "".join(f"&#{ord(character)};" for character in value)


def _strings(value):
    """Every text *value* holds, however deep, a dict's keys among them."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key)
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _read(text: str) -> str:
    """*text* with its JSON escapes and HTML character references read."""
    return html.unescape(_JSON_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), text))


def _parts_of_the_key(entry) -> list[str]:
    """Each run of 8 characters of a form of :data:`KEY` that *entry* holds,
    as written, or once the JSON escapes and HTML references of a text of it
    are read."""
    texts = (repr(entry), json.dumps(entry, ensure_ascii=False), *(_read(text) for text in _strings(entry)))
    return sorted({
        form[start:start + 8]
        for form in _forms(KEY)
        for start in range(len(form) - 7)
        if any(form[start:start + 8] in text for text in texts)
    })


def _json(body: str) -> tuple:
    return 200, {"Content-Type": "application/json"}, body.encode(), None


def _moved(url: str) -> tuple:
    """A redirect on the key's own origin to a long path whose query holds
    the key, so the final URL is cut short inside the key."""
    if "/moved/" in url:
        return _json("{}")
    return 301, {}, b"", f"/moved/{'p' * 150}?k={quote_plus(KEY)}"


def _unreachable(url: str) -> tuple:
    """The transport's error, which names the request with the key in it,
    cut short inside the key."""
    head = f"HTTPSConnectionPool(host='{HOME}', port=443): Max retries exceeded with url: /"
    raise ConnectionError(head + "p" * (190 - len(head)) + quote_plus(KEY))


def _unreachable_twice(url: str) -> tuple:
    """The same error, naming a sign-in URL whose ``next=`` holds the key
    escaped twice, cut short inside the key."""
    head = f"HTTPSConnectionPool(host='{HOME}', port=443): Max retries exceeded with url: /login?next="
    raise ConnectionError(head + "p" * (190 - len(head)) + _twice(KEY))


def _moved_in_json_escapes(url: str) -> tuple:
    """A redirect on the key's own origin whose query holds the key in
    JSON's escapes, at a length that cuts the final URL short inside it."""
    if "/moved/" in url:
        return _json("{}")
    return 301, {}, b"", f"/moved/{'p' * 100}?k={_json_escaped(KEY)}"


def _unreachable_in_json_escapes(url: str) -> tuple:
    """The transport's error, naming the request with the key in JSON's
    escapes, cut short inside the key."""
    head = f"HTTPSConnectionPool(host='{HOME}', port=443): Max retries exceeded with url: /"
    raise ConnectionError(head + "p" * (110 - len(head)) + _json_escaped(KEY))


def _sign_in(url: str) -> tuple:
    """A sign-in redirect on the key's own origin, whose ``next=`` holds the
    request's URL, so the key escaped twice, at a length that cuts the final
    URL short inside the key."""
    if "/login?" in url:
        return 200, {"Content-Type": "text/html"}, b"<title>Sign in</title>", None
    head = f"https://{HOME}/login?next=" + quote("/data/", safe="")
    tail = quote("?k=", safe="")
    return 302, {}, b"", head + "a" * (190 - len(head) - len(tail)) + tail + _twice(KEY)


#: What the key's host answers, each echoing the key in another place of the
#: answer, as written or escaped once or twice, and the texts the probe keeps
#: of it cut short inside the key.
ANSWERS = {
    "a redirect": _moved,
    "a sign-in redirect": _sign_in,
    "an error": _unreachable,
    "an error, escaped twice": _unreachable_twice,
    "a json key": lambda url: _json(json.dumps({KEY: None})),
    "a json key, escaped": lambda url: _json(json.dumps({KEY: None}).replace("/", "\\/")),
    "a text": lambda url: (400, {"Content-Type": "text/plain"}, f"{'x' * 110}{KEY} is no key".encode(), None),
    "a text, escaped twice": lambda url: (
        400, {"Content-Type": "text/plain"}, f"{'x' * 110}{_twice(KEY)} is no key".encode(), None,
    ),
    "a page title": lambda url: (200, {"Content-Type": "text/html"}, f"<title>{'t' * 70}{KEY}</title>".encode(), None),
    "a page title, escaped twice": lambda url: (
        200, {"Content-Type": "text/html"}, f"<title>{'t' * 70}{_twice(KEY)}</title>".encode(), None,
    ),
    "a content type": lambda url: (200, {"Content-Type": f"application/json; p={'p' * 70}{KEY}"}, b"{}", None),
    "a content type, escaped twice": lambda url: (
        200, {"Content-Type": f"application/json; p={'p' * 70}{_twice(KEY)}"}, b"{}", None,
    ),
    "a redirect, in json escapes": _moved_in_json_escapes,
    "an error, in json escapes": _unreachable_in_json_escapes,
    "a text, in json escapes": lambda url: (
        400, {"Content-Type": "text/plain"}, f"{'x' * 20}{_json_escaped(KEY)} is no key".encode(), None,
    ),
    "a page title, in json escapes": lambda url: (
        200, {"Content-Type": "text/html"}, f"<title>{'t' * 10}{_json_escaped(KEY)}</title>".encode(), None,
    ),
    "a page title, in html references": lambda url: (
        200, {"Content-Type": "text/html"}, f"<title>{'t' * 10}{_html_referenced(KEY)}</title>".encode(), None,
    ),
    "a content type, in json escapes": lambda url: (
        200, {"Content-Type": f"application/json; p={'p' * 10}{_json_escaped(KEY)}"}, b"{}", None,
    ),
}


class _Portal:
    """The key's host, as the transport ``egress.fetch`` sends through: it
    keeps each request and answers as *answer* does (a JSON ``{}`` when none)."""

    def __init__(self, answer=None) -> None:
        self.answer = answer or (lambda url: _json("{}"))
        self.seen: list[tuple[str, dict]] = []

    def __call__(self, method, url, headers=None):
        self.seen.append((url, dict(headers or {})))
        return self.answer(url)

    def keyed(self) -> list:
        """Where each request that carried the key went (:func:`dialed`)."""
        return [
            dialed(url) for url, headers in self.seen
            if any(form in text for form in _forms(KEY) for text in (url, *headers.values()))
        ]


def _ctx(portal: _Portal, delivery: str = "query:k") -> sg.GroundingContext:
    return sg.GroundingContext(
        secrets={"census": sg.SecretRef("census", HOME, delivery)},
        secret_values=lambda names: {name: KEY for name in names if name == "census"},
        probe=lambda url, **kwargs: verify.verify_external_source(
            url, request_fn=portal, resolver=_resolver, **kwargs,
        ),
    )


def _probe(kind: str, portal: _Portal, base: str = f"https://{HOME}/data") -> dict | None:
    """The evidence entry of one probe of *kind* that sends the key with a
    request to *base*."""
    if kind == "placeholder":
        return rounds._placeholder_probe(f"{base}?k={PLACEHOLDER}", _ctx(portal))
    delivery = "query:k" if kind == "keyed query" else "header:X-Api-Key"
    return rounds._keyed_probe(CANDIDATE, base, "composed", _ctx(portal, delivery))


class TestTheEvidenceHoldsNoPartOfTheKey:
    """Whatever the key's host answers, and wherever it echoes the key, the
    evidence entry holds no run of 8 characters of the key in any form a URL
    or JSON writes it."""

    @pytest.mark.parametrize("answer", list(ANSWERS))
    @pytest.mark.parametrize("kind", PROBES)
    def test_the_entry_holds_no_part_of_the_key(self, kind, answer):
        portal = _Portal(ANSWERS[answer])
        entry = _probe(kind, portal)
        assert portal.keyed() and set(portal.keyed()) == {HOME_ORIGIN}, portal.seen
        assert _parts_of_the_key(entry) == [], entry

    @pytest.mark.parametrize("kind", PROBES)
    def test_a_refinements_evidence_holds_no_part_of_the_key(self, kind):
        """A Socrata view document whose name holds the key escaped twice,
        at a length its evidence cuts short inside the key."""
        def _answer(url):
            if "/api/views/" in url:
                return _json(json.dumps({"name": "n" * 110 + _twice(KEY), "columns": []}))
            return _json("[]")

        portal = _Portal(_answer)
        entry = _probe(kind, portal, f"https://{HOME}/resource/abcd-1234.json")
        assert portal.keyed() and set(portal.keyed()) == {HOME_ORIGIN}, portal.seen
        assert _parts_of_the_key(entry) == [], entry

    @pytest.mark.parametrize("kind", PROBES)
    def test_a_refinements_evidence_holds_no_part_of_a_key_in_json_escapes(self, kind):
        """A Socrata view document whose name holds the key in JSON's
        escapes, which its JSON reads as the key itself, at a length its
        evidence cuts short inside the key."""
        def _answer(url):
            if "/api/views/" in url:
                return _json('{"name": "' + "n" * 110 + _json_escaped(KEY) + '", "columns": []}')
            return _json("[]")

        portal = _Portal(_answer)
        entry = _probe(kind, portal, f"https://{HOME}/resource/abcd-1234.json")
        assert portal.keyed() and set(portal.keyed()) == {HOME_ORIGIN}, portal.seen
        assert _parts_of_the_key(entry) == [], entry

    @pytest.mark.parametrize("kind", ["keyed query", "keyed header"])
    def test_a_text_refinement_makes_its_evidence_of_a_document_with_the_key_taken_out(self, kind, monkeypatch):
        """A WFS capabilities document is text its provider parses: a layer
        name that holds the key split across two CDATA sections reads as the
        key only once parsed. The provider makes its evidence of the parsed
        document with the key taken out, before it cuts anything of it."""
        from utk_curio.backend.app.discovery.providers import wfs

        handed = []
        made = wfs.metadata_evidence
        monkeypatch.setattr(wfs, "metadata_evidence", lambda document: handed.append(document) or made(document))
        capabilities = (
            "<WFS_Capabilities><FeatureTypeList><FeatureType>"
            f"<Name><![CDATA[{KEY[:12]}]]><![CDATA[{KEY[12:]}]]></Name><Title>t</Title>"
            "</FeatureType></FeatureTypeList></WFS_Capabilities>"
        )
        portal = _Portal(lambda url: (200, {"Content-Type": "text/xml"}, capabilities.encode(), None))
        _probe(kind, portal, f"https://{HOME}/geoserver/wfs?service=WFS&request=GetFeature&typeName=a:b")
        assert portal.keyed() and set(portal.keyed()) == {HOME_ORIGIN}, portal.seen
        assert handed, "the provider made no evidence"
        assert _parts_of_the_key(handed) == [], handed


class TestAKeyGoesOnlyToItsOrigin:
    """A key saved for :data:`HOME` goes to ``https://api.census.gov`` on its
    default port and nowhere else: not over http, not to another port of its
    host, and not after a redirect there."""

    @pytest.mark.parametrize("origin", OTHER_ORIGINS)
    def test_a_placeholder_probe_sends_nothing_to_another_origin_of_its_host(self, origin):
        portal = _Portal()
        entry = _probe("placeholder", portal, f"{origin}/data")
        assert portal.seen == []
        assert entry["verification"]["status"] == "unverified"
        detail = entry["verification"]["detail"]
        assert f"saved for https://{HOME}, " in detail and f"goes to {origin}:" in detail, detail

    @pytest.mark.parametrize("kind", ["keyed query", "keyed header"])
    @pytest.mark.parametrize("origin", OTHER_ORIGINS)
    def test_a_keyed_probe_sends_no_key_to_another_origin_of_its_host(self, kind, origin):
        portal = _Portal()
        _probe(kind, portal, f"{origin}/data")
        assert portal.keyed() == [], portal.seen

    @pytest.mark.parametrize("kind", PROBES)
    @pytest.mark.parametrize("origin", OTHER_ORIGINS)
    def test_no_redirect_takes_the_key_to_another_origin_of_its_host(self, kind, origin):
        def _answer(url):
            if url.startswith(f"https://{HOME}/"):
                return 302, {}, b"", f"{origin}/next?k={quote_plus(KEY)}"
            return _json("{}")

        portal = _Portal(_answer)
        entry = _probe(kind, portal)
        assert set(portal.keyed()) == {HOME_ORIGIN}, portal.seen
        verification = entry.get("verification") or entry.get("keyedVerification")
        assert verification["status"] == "refused", entry

    @pytest.mark.parametrize("kind", PROBES)
    def test_its_host_with_the_default_port_written_out_is_its_origin(self, kind):
        portal = _Portal()
        _probe(kind, portal, f"https://{HOME}:443/data")
        assert portal.keyed() and set(portal.keyed()) == {HOME_ORIGIN}, portal.seen


#: A longer word that holds :data:`SHORT`, which no redaction blanks.
LONGER = f"x{SHORT}y"


def _short_unreachable(url: str) -> tuple:
    """The transport's error, which names the request with the short key."""
    raise ConnectionError(
        f"HTTPSConnectionPool(host='{HOME}', port=443): Max retries exceeded with url: "
        f"/data?k={quote_plus(SHORT)} ({LONGER})"
    )


#: What the key's host answers, each echoing a short key whole, and the
#: longer word that holds it, in another place of the answer.
SHORT_ANSWERS = {
    "a text": lambda url: (400, {"Content-Type": "text/plain"}, f"key {SHORT} is no key, {LONGER} is".encode(), None),
    "a page title": lambda url: (200, {"Content-Type": "text/html"}, f"<title>{SHORT} or {LONGER}</title>".encode(), None),
    "a json key": lambda url: _json(json.dumps({SHORT: None, LONGER: None})),
    "a content type": lambda url: (200, {"Content-Type": f"application/json; p={SHORT}; q={LONGER}"}, b"{}", None),
    "a redirect": lambda url: (
        _json("{}") if "/moved" in url else (301, {}, b"", f"/moved?k={quote_plus(SHORT)}&l={LONGER}")
    ),
    "an error": _short_unreachable,
}


def _short_probe(kind: str, portal: _Portal) -> dict | None:
    """The evidence entry of one probe of *kind* that sends a saved key of
    :data:`SHORT` with a request to the key's host."""
    ctx = sg.GroundingContext(
        secrets={"census": sg.SecretRef("census", HOME, "query:k" if kind != "keyed header" else "header:X-Api-Key")},
        secret_values=lambda names: {name: SHORT for name in names if name == "census"},
        probe=lambda url, **kwargs: verify.verify_external_source(url, request_fn=portal, resolver=_resolver, **kwargs),
    )
    if kind == "placeholder":
        return rounds._placeholder_probe(f"https://{HOME}/data?k={PLACEHOLDER}", ctx)
    return rounds._keyed_probe(CANDIDATE, f"https://{HOME}/data", "composed", ctx)


def _short_key_where_it_stands_whole(entry) -> list[str]:
    """The texts of *entry* that hold a form of :data:`SHORT`, once the
    longer word :data:`LONGER`, in each of its forms, is taken out."""
    held = []
    for text in _strings(entry):
        rest = text
        for form in sorted(short_forms(LONGER), key=len, reverse=True):
            rest = rest.replace(form, " ")
        if any(form in rest for form in short_forms(SHORT)):
            held.append(text)
    return held


class TestTheEvidenceHoldsNoShortKeyWhole:
    """A saved key under 8 characters: wherever the key's host echoes it,
    the evidence entry holds it nowhere it stands whole, and a longer word
    that holds it is kept as it is."""

    @pytest.mark.parametrize("answer", list(SHORT_ANSWERS))
    @pytest.mark.parametrize("kind", PROBES)
    def test_the_entry_holds_no_short_key_whole(self, kind, answer):
        portal = _Portal(SHORT_ANSWERS[answer])
        entry = _short_probe(kind, portal)
        assert portal.seen, entry
        assert _short_key_where_it_stands_whole(entry) == [], entry
        assert any(form in text for text in _strings(entry) for form in short_forms(LONGER)), entry
