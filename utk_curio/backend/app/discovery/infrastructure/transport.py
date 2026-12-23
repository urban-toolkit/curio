"""The only code in this package that speaks HTTP, and the only code that
materialises a credential.

Two implementations behind one protocol:

- :class:`HttpDiscoveryTransport` - the real one, over ``common/egress_policy`` via
  ``agents.egress``. Same default-deny address policy every other outbound
  request in Curio passes through.
- :class:`FixtureDiscoveryTransport` - reads a recorded corpus from disk. Selected
  only under ``CURIO_TESTING``, so the whole backend stack can be driven end to
  end without a socket.

The second is the same move ``agents/testing_provider.py`` makes for the LLM,
and for the same reason its docstring gives: pointing the one non-deterministic
leg at a script "keeps the WHOLE backend loop under test while making the model
the one part that cannot vary". Here HTTP is that leg. Routes, provider
parsing, the federated fan-out, format detection, the caps, the download and
the hand-off to the Data Catalog all run for real; only the socket is replaced.

**A transport is never defaulted.** Every provider takes one as a constructor
argument and ``build_provider`` requires it, so forgetting to inject a fake in
a test is a ``TypeError`` at construction rather than a silent real request.
"""

from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path
from typing import Any, Callable, Protocol

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import safe_archive, sink_keys
from utk_curio.backend.app.common.egress_policy import url_host, url_origin
from utk_curio.common import redaction
from utk_curio.backend.app.discovery.domain.errors import (
    DiscoveryError,
    DownloadTooLarge,
    ProviderError,
)
from utk_curio.backend.app.discovery.domain.limits import max_download_bytes

#: Portal metadata is not prompt text, so it does not take the agent-shaped
#: 256 KiB bound. A CKAN ``package_search?rows=20`` routinely exceeds it, and
#: GeoSampa's WFS capabilities document is 425 KB.
MAX_METADATA_BYTES = 1024 * 1024

#: The server's hard ceiling (``curio.py --discovery-max-download-mb``, 1 GiB
#: by default). A manifest may lower it, never raise it.
MAX_DISCOVERY_DOWNLOAD_BYTES = max_download_bytes()

METADATA_TIMEOUT_S = 15

#: The status of a recorded answer that came from another host: the corpus
#: keeps where the answer came from (``finalUrl``), not the redirects on the
#: way.
REDIRECTED = 302

ENV_FIXTURES = "CURIO_DISCOVERY_FIXTURES"


class DiscoveryTransportError(ProviderError):
    """The portal could not be reached, or did not answer usefully.

    *unanswered* when it gave no answer this time: it could not be reached,
    or it answered 408, 429 or a 5xx (:func:`_unanswered`). *portal_status*
    is the status of a portal's answer that is not a 2xx, and *timed_out*
    says no answer came before the request's deadline: what a source's check
    reads (``application/source_checks.py``), never this error's text.
    *retry_after* is what such an answer's ``Retry-After`` said, as the portal
    wrote it, seconds or a date; None when it had none.
    *not_opened_now* is the number of the error of an open this process
    could not make now that a download met
    (:meth:`HttpDiscoveryTransport.download`), out of open files or memory
    (``reads.cannot_open_now``), which holds no words of it, and so outlasts
    a source's key taken out of the failure; None for any other."""

    def __init__(self, message: str = "", *, unanswered: bool = False, portal_status: int | None = None,
                 timed_out: bool = False, not_opened_now: int | None = None, retry_after: str | None = None) -> None:
        super().__init__(message)
        self.unanswered = unanswered
        self.portal_status = portal_status
        self.timed_out = timed_out
        self.not_opened_now = not_opened_now
        self.retry_after = retry_after


def answered(url: str, status: int, headers: dict | None = None) -> DiscoveryTransportError:
    """What a portal's answer to *url* that is not a 2xx raises, with what
    *headers*, the answer's, say of when to ask again."""
    after = next((str(value) for name, value in (headers or {}).items() if str(name).lower() == "retry-after"), None)
    return DiscoveryTransportError(
        f"{_host(url)} answered {status}", unanswered=_unanswered(status), portal_status=status, retry_after=after,
    )


def given(**asked) -> dict:
    """What a download was asked beyond the ordinary, for a transport that
    asks another: only what was given, so one written before an argument
    existed still takes every download that does not name it."""
    return {name: value for name, value in asked.items() if value}


def _unanswered(status: int) -> bool:
    """Whether a portal's answer of *status* is no answer this time, which
    asking again later may get: a request it timed out (408), too many
    requests (429), or a server error (5xx)."""
    return status in (408, 429) or status >= 500


class FixtureMissing(DiscoveryTransportError):
    """No recorded response for this URL. Names it, and how to record one."""


class DiscoveryTransport(Protocol):
    def json_get(self, url: str, *, credential: str | None = None,
                 headers: dict[str, str] | None = None) -> Any:
        """The body of *url*: a JSON document, as text."""

    def get_page(self, url: str, *, credential: str | None = None,
                 headers: dict[str, str] | None = None) -> tuple[str, dict]:
        """The body and the response headers, with no key in them, for a
        paginated listing."""

    def download(self, url: str, sink: Callable[[bytes], None], *, max_bytes: int,
                 credential: str | None = None, headers: dict[str, str] | None = None,
                 progress=None, ceiling: int | None = None,
                 before_body: Callable[[dict, str], None] | None = None,
                 deadline_s: float | None = None, own_host: bool = False,
                 ) -> "egress.DownloadResult":
        """Stream *url* to *sink*. ``before_body(headers, final_url)`` runs on
        the response headers before any body byte is read, with what the
        transport hands back: the headers with no key in them, and the final
        URL, which holds no key when *url*, the URL the caller passed in,
        holds none. What it raises ends the download there, with no key in
        what it says or carries. The result's headers and content type hold
        no key either, and its final URL none when *url* holds none.

        *deadline_s* is how long it may take in all, its redirects and its
        body included; egress's own when None. With *own_host*, a redirect to
        another host is not followed: it is the portal's answer, raised with
        its status as any other that is not a 2xx."""


class HttpDiscoveryTransport:
    """Real HTTP, under the full address policy.

    ``trusted_host`` is never passed. That exemption exists for a host an
    operator configured deliberately (a local search provider); a public data
    portal has no claim on it, and allowing one would let a manifest declare
    ``169.254.169.254`` a "portal".
    """

    def __init__(self, *, budget: "egress.CallBudget | None" = None) -> None:
        self.budget = budget

    def json_get(self, url, *, credential=None, headers=None):
        return self.get_page(url, credential=credential, headers=headers)[0]

    def get_page(self, url, *, credential=None, headers=None):
        keys = _keys(credential)
        failure = None
        try:
            result = egress.fetch(
                url,
                params=_query_key(credential),
                max_bytes=MAX_METADATA_BYTES,
                budget=self.budget,
                request_fn=_metadata_request,
                headers=headers,
                secret_headers=_merge(None, credential),
                key_mark=KEY_MARK,
            )
        except egress.EgressDeadlinePassed as exc:
            # No answer came in time: none this time, as a portal not reached.
            failure = DiscoveryTransportError(f"could not reach {_host(url)}: {_redact(str(exc), keys)}",
                                              unanswered=True, timed_out=True)
        except egress.EgressRefused as exc:
            if not keys:
                raise
            failure = egress.EgressRefused(_redact(str(exc), keys), not_opened_now=exc.not_opened_now)
        except Exception as exc:  # transport: unreachable, never a policy claim
            if not keys:
                raise DiscoveryTransportError(f"could not reach {_host(url)}: {exc}", unanswered=True) from exc
            failure = DiscoveryTransportError(
                f"could not reach {_host(url)}: {_redact(str(exc), keys)}", unanswered=True
            )
        if failure is not None:
            # Raised outside the handler, so it holds no original exception:
            # that one names the URL that carried the key.
            raise failure
        if not (200 <= result.status < 300):
            raise answered(url, result.status, _redact_headers(result.headers, keys))
        if result.truncated:
            raise DiscoveryTransportError(
                f"{_host(url)} returned more than {MAX_METADATA_BYTES} bytes of metadata"
            )
        return result.body, _redact_headers(result.headers, keys)

    def download(self, url, sink, *, max_bytes, credential=None, headers=None, progress=None,
                 ceiling=None, before_body=None, deadline_s=None, own_host=False):
        bound = min(int(max_bytes), int(ceiling or MAX_DISCOVERY_DOWNLOAD_BYTES))
        sent = _keyed(url, credential)[0]
        keys = _keys(credential)
        failure = None
        raised: list[BaseException] = []

        def _sink(chunk: bytes) -> None:
            try:
                sink(chunk)
            except BaseException as exc:
                raised.append(exc)
                raise

        from utk_curio.common.redaction import Budget

        # One budget of the redactor's work for this answer's texts, and its
        # headers redacted once, for the caller's look and for the result.
        work = Budget()
        handed: dict = {}

        def _handed_headers(response_headers: dict) -> dict:
            if "headers" not in handed:
                handed["headers"] = _redact_headers(response_headers, keys, work)
            return dict(handed["headers"])

        def _before_body(response_headers: dict, final_url: str) -> None:
            # The caller's look at the answer, at its headers and its final
            # URL as the transport hands them back: with the keys taken out.
            before_body(
                _handed_headers(response_headers),
                url if final_url == sent else _redact(final_url, keys, whole=url, budget=work),
            )

        try:
            result = egress.download(
                url,
                params=_query_key(credential),
                sink=_sink,
                max_bytes=bound,
                budget=self.budget,
                headers=headers,
                secret_headers=_merge(None, credential),
                progress=progress,
                before_body=_before_body if before_body is not None and keys else before_body,
                deadline_s=deadline_s,
                own_host=own_host,
                key_mark=KEY_MARK,
            )
        except DiscoveryError as exc:
            # The caller's own refusal from ``before_body``: its answer as it
            # is, but for the keys taken out of what it says and of each text
            # it carries. Made anew, with no notes and no cause, as the
            # transport's other failures are.
            if not keys:
                raise
            failure = failure_without(exc, lambda text: _redact(text, keys), always=True)
        except egress.EgressDeadlinePassed as exc:
            # No answer came in time: none this time, as a portal not reached.
            failure = DiscoveryTransportError(f"could not download from {_host(url)}: {_redact(str(exc), keys)}",
                                              unanswered=True, timed_out=True)
        except egress.EgressTooLarge as exc:
            if not keys:
                raise DownloadTooLarge(str(exc)) from exc
            failure = DownloadTooLarge(_redact(str(exc), keys))
        except egress.EgressRefused as exc:
            if own_host and isinstance(exc, egress.EgressRedirectRefused):
                # The portal did answer: with a redirect this request does
                # not follow.
                failure = answered(url, exc.status)
            elif not keys:
                raise
            else:
                # Made anew without the key, keeping the number of a lookup
                # that could not be made now (``not_opened_now``).
                failure = egress.EgressRefused(_redact(str(exc), keys), not_opened_now=exc.not_opened_now)
        except Exception as exc:
            if raised and exc is raised[-1]:
                # The caller's own sink stopped it (a cancelled job): its
                # exception, as it is, so the job ends the way it asked.
                raise
            from utk_curio.backend.app import reads

            # An open this process could not make now, kept as its number:
            # the failure made without the key holds no chain to it.
            unopened = reads.cannot_open_now(exc)
            not_opened_now = None if unopened is None else unopened.errno
            if not keys:
                raise DiscoveryTransportError(
                    f"could not download from {_host(url)}: {exc}", unanswered=True, not_opened_now=not_opened_now,
                ) from exc
            failure = DiscoveryTransportError(
                f"could not download from {_host(url)}: {_redact(str(exc), keys)}", unanswered=True,
                not_opened_now=not_opened_now,
            )
        if failure is not None:
            raise failure  # outside the handler: see get_page
        if not (200 <= result.status < 300):
            # An error page is not the file, whatever the sink was handed: the
            # caller discards what it wrote, as the recorded transport has
            # always refused one.
            raise answered(url, result.status, _handed_headers(result.headers))
        if keys:
            # What a dataset records as where it came from, and the audit:
            # the URL as the provider built it, or the final one with the
            # keys taken out, or the provider's again when no key can be
            # taken out of it where it stands. The answer's headers and
            # content type, which name the file, with the keys taken out.
            result.url = url
            # Egress hands its URLs back without the keys it sent.
            sent_back = egress.without_sent_keys(sent, params=_query_key(credential),
                                                 secret_headers=_merge(None, credential), key_mark=KEY_MARK)
            result.final_url = (
                url if result.final_url in (sent, sent_back)
                else _redact(result.final_url, keys, whole=url, budget=work)
            )
            result.audit = {**result.audit, "url": url, "finalUrl": result.final_url}
            result.headers = _handed_headers(result.headers)
            result.content_type = _redact(result.content_type, keys, budget=work)
        return result


#: Every URL a recorded corpus was asked for in this process, in order. Each
#: request of the backend's builds a transport of its own
#: (:func:`build_transport`), so no transport's ``calls`` hold what the others
#: were asked. ``/api/testing/discovery-requests`` hands it to a test.
RECORDED_CALLS: list[str] = []


class FixtureDiscoveryTransport:
    """Recorded responses, read from disk. Test rigs only.

    The corpus is an index plus files, so a lookup is exact and a miss is loud:

    .. code-block:: json

        {"https://portal/api?q=bike": {"file": "socrata/bike.json",
                                       "status": 200,
                                       "headers": {"Content-Type": "application/json"}},
         "https://portal/busy":       {"status": 429, "headers": {"Retry-After": "60"}},
         "https://portal/slow":       {"error": "timeout"}}

    An ``error`` entry raises what the real transport would, which is how the
    federated partial-failure path and the oversized-download path get tested
    deterministically instead of being mocked at a higher level. So does an
    entry whose ``status`` is not a 2xx, with what its headers say.

    Many small files, such as the map tiles of a photo, are kept in one zip:
    an entry whose ``file`` is a zip and that names a ``member`` of it is
    downloaded as that member, and a zip or a member that is not there is as
    loud a miss.
    """

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        index_path = self.root / "index.json"
        if not index_path.is_file():
            raise DiscoveryTransportError(f"no fixture index at {index_path}")
        self.index: dict[str, dict] = json.loads(index_path.read_text(encoding="utf-8"))
        #: Every URL asked for, in order. Lets a test assert that a cached
        #: search issued ZERO requests, which is otherwise unobservable.
        self.calls: list[str] = []

    def _entry(self, url: str) -> dict:
        self.calls.append(url)
        RECORDED_CALLS.append(url)
        entry = self.index.get(url)
        if entry is None:
            raise FixtureMissing(
                f"no recorded response for {url!r}. Record one with "
                f"scripts/record_discovery_fixtures.py, or add it to "
                f"{self.root / 'index.json'}."
            )
        error = entry.get("error")
        if error == "too-large":
            raise DownloadTooLarge(f"recorded as oversized: {url}")
        if error:
            raise DiscoveryTransportError(f"recorded as {error}: {url}", unanswered=True,
                                          timed_out=error == "timeout")
        return entry

    def _bytes(self, url: str, entry: dict) -> bytes:
        """What *entry*, *url*'s, says the portal answered: its file, or the
        member it names of its file, a zip."""
        path, member = self.root / entry["file"], entry.get("member")
        if member is None:
            return path.read_bytes()
        try:
            with safe_archive.open_zip(path) as answers:
                return answers.read(member)
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            raise FixtureMissing(
                f"no recorded response for {url!r}: {member} could not be read from {path} ({exc}). Record one with "
                f"scripts/record_discovery_fixtures.py."
            ) from exc

    def json_get(self, url, *, credential=None, headers=None):
        return self.get_page(url, credential=credential, headers=headers)[0]

    def get_page(self, url, *, credential=None, headers=None):
        entry = self._entry(url)
        status = int(entry.get("status", 200))
        if not (200 <= status < 300):
            raise answered(url, status, entry.get("headers"))
        body = (self.root / entry["file"]).read_text(encoding="utf-8")
        return body, dict(entry.get("headers") or {})

    def download(self, url, sink, *, max_bytes, credential=None, headers=None, progress=None,
                 ceiling=None, before_body=None, deadline_s=None, own_host=False):
        # No deadline can pass here: an answer that came too late is recorded
        # as the error "timeout".
        import hashlib

        # A Range request is recorded under its own key, so a probe of a file's
        # header and a download of the whole file are separate entries.
        byte_range = (headers or {}).get("Range")
        entry = self._entry(f"{url} {byte_range}" if byte_range else url)
        status = int(entry.get("status", 200))
        if own_host and url_host(entry.get("finalUrl", url)) != url_host(url):
            raise answered(url, REDIRECTED)
        if not (200 <= status < 300):
            raise answered(url, status, entry.get("headers"))
        recorded = dict(entry.get("headers") or {})
        # The headers are seen before the body, as the real transport sees them.
        if before_body is not None:
            before_body(dict(recorded), entry.get("finalUrl", url))
        blob = self._bytes(url, entry)
        bound = min(int(max_bytes), int(ceiling or MAX_DISCOVERY_DOWNLOAD_BYTES))
        declared = recorded.get("Content-Length")
        # The real transport refuses on Content-Length BEFORE reading a body,
        # so the fixture one must too or that branch is never exercised.
        if declared is not None and int(declared) > bound:
            raise DownloadTooLarge(
                f"the response declares {declared} bytes, over the {bound}-byte bound"
            )
        if len(blob) > bound:
            raise DownloadTooLarge(
                f"the response exceeded the {bound}-byte bound while streaming"
            )
        sink(blob)
        if progress is not None:
            progress(len(blob), len(blob))
        return egress.DownloadResult(
            url=url,
            final_url=entry.get("finalUrl", url),
            status=status,
            content_type=recorded.get("Content-Type", ""),
            bytes_written=len(blob),
            sha256=hashlib.sha256(blob).hexdigest(),
            headers=recorded,
        )


class CredentialedTransport:
    """Binds one source's credential to a transport.

    Providers call ``json_get(url)`` and know nothing about credentials - that
    is deliberate, and it is what keeps a token out of provider code, out of
    the URLs providers build, and out of anything a provider might log. Binding
    it here means the one place that materialises a secret stays the one place,
    while every provider stays ignorant of it.

    *origins* are where the credential may go: the source's own base URL,
    compared as scheme, host and port (a URL without a port is on its scheme's
    default one). A request anywhere else (a Mapillary thumbnail on a CDN, a
    file a portal links to elsewhere, the same host over plain http or on
    another port) is sent without it. Required, so a binding cannot forget it.
    """

    def __init__(self, inner: DiscoveryTransport, credential: str | None, *, origins) -> None:
        self._inner = inner
        self._credential = credential
        self._origins = frozenset(o for o in map(url_origin, origins) if o)

    @classmethod
    def for_source(cls, inner: DiscoveryTransport, credential: str | None, manifest):
        """*inner* with *credential* bound to *manifest*'s own origin, its base
        URL, or *inner* itself when there is no credential. The service and
        the scripts that ask a source with a key of their own bind it here."""
        if credential is None:
            return inner
        return cls(inner, credential, origins=(manifest.provider.base_url,))

    # Exposed for tests that assert on what was requested; carries no secret.
    @property
    def calls(self):
        return getattr(self._inner, "calls", [])

    def without_keys(self, text: str | None) -> str | None:
        """*text*, a name Curio makes of what the source answered, such as a
        downloaded file's, with the source's key taken out (:func:`_redact`),
        however the name was made: the answer's texts hold no key as the
        transport hands them back, but a name made of them can spell one."""
        return _redact(text, _keys(self._credential))

    def holds_a_key_in_any_case(self, text: str | None) -> bool:
        """Whether *text*, a name Curio makes of what the source answered,
        holds the source's key once its letters and the key's are folded
        to one case, by the one redactor's rule (``redaction.holds``): for a
        name Curio writes in small letters, such as a GTFS feed's table."""
        from utk_curio.common.redaction import holds

        keys = _keys(self._credential)
        return bool(text and keys) and holds(text.casefold(), [key.casefold() for key in keys])

    def _for(self, url: str, credential: str | None) -> str | None:
        if credential:
            return credential
        return self._credential if url_origin(url) in self._origins else None

    def _keys_kept_out(self, call, credential: str | None):
        """What *call*, a request sending *credential*, returns or raises,
        holding none of its keys, whole, before anything cuts it, each as
        :data:`KEY_MARK`: a text or what holds texts as it is, a result's
        URLs, content type, headers and audit."""
        sent = redaction.Scrubber(((f"key{at}", key) for at, key in enumerate(_keys(credential))), template=KEY_MARK)
        try:
            answer = call(credential)
        except Exception as exc:
            if not sent:
                raise
            raise sink_keys.failure_without(exc, sent) from None
        if not sent or isinstance(answer, (str, bytes, dict, list, tuple)):
            return sent(answer)
        for name in ("url", "final_url", "content_type", "headers", "audit"):
            if hasattr(answer, name):
                setattr(answer, name, sent(getattr(answer, name)))
        return answer

    def json_get(self, url, *, credential=None, headers=None):
        return self._keys_kept_out(
            lambda sent: self._inner.json_get(url, credential=sent, headers=headers), self._for(url, credential),
        )

    def get_page(self, url, *, credential=None, headers=None):
        return self._keys_kept_out(
            lambda sent: self._inner.get_page(url, credential=sent, headers=headers), self._for(url, credential),
        )

    def download(self, url, sink, *, max_bytes, credential=None, headers=None, progress=None,
                 ceiling=None, before_body=None, deadline_s=None, own_host=False):
        extra = given(before_body=before_body, deadline_s=deadline_s, own_host=own_host)
        return self._keys_kept_out(
            lambda sent: self._inner.download(
                url,
                sink,
                max_bytes=max_bytes,
                credential=sent,
                headers=headers,
                progress=progress,
                ceiling=ceiling,
                **extra,
            ),
            self._for(url, credential),
        )


def fixture_root() -> str | None:
    """The recorded-response corpus this process should answer from, or None.

    Double-gated exactly as ``app/testing/routes.py`` is: a fixture corpus is
    honoured only when the process declares itself a test rig AND is not a
    production deployment. Checked at call time rather than import, so a stray
    env var on a real deployment cannot quietly start serving stale fixtures.
    The OpenStreetMap loader, which sends its requests from Node, asks the same
    question.
    """
    from utk_curio.backend import config

    fixtures = os.environ.get(ENV_FIXTURES)
    if fixtures and fixtures.strip():
        if not config._is_testing() or not config._is_dev():
            raise DiscoveryTransportError(
                f"{ENV_FIXTURES} is set but this process is not a test rig - "
                "refusing to serve recorded responses"
            )
        return fixtures.strip()
    return None


def build_transport(*, budget=None) -> DiscoveryTransport:
    """The transport this process should use: the corpus ``fixture_root`` names,
    or the network."""
    fixtures = fixture_root()
    if fixtures:
        return FixtureDiscoveryTransport(fixtures)
    return HttpDiscoveryTransport(budget=budget)


def _merge(headers: dict[str, str] | None, credential: str | None) -> dict[str, str]:
    """Request headers, with the credential added if there is one.

    The one place a token becomes a value. Providers hand over a header NAME
    and the slot; they never see what is in it.
    """
    out = dict(headers or {})
    if credential and not credential.startswith("?"):
        name, _, value = credential.partition(":")
        if name and value:
            out[name] = value
    return out


def _query_key(credential: str | None) -> dict[str, str] | None:
    """``{name: key}`` for a ``query`` key (``?name=key``), else None.

    The one place a query key is read out of a credential. ``egress`` joins
    it to the URL it sends, and to nothing it hands back, and sends it only
    to the URL's origin: a redirect to another origin whose URL carries it is
    refused, as a header key's."""
    if not credential or not credential.startswith("?"):
        return None
    name, _, value = credential[1:].partition("=")
    return {name: value} if name and value else None


def _keyed(url: str, credential: str | None) -> tuple[str, str | None]:
    """The URL ``egress`` sends, with a ``query`` key added
    (:func:`_query_key`), and the key (or None). Every URL, header and
    message the transport hands back is the provider's own or
    :func:`_redact`-ed.
    """
    params = _query_key(credential)
    if not params:
        return url, None
    return egress.with_params(url, params), next(iter(params.values()))


def _keys(credential: str | None) -> list[str]:
    """The keys *credential* sends: its query key's value
    (:func:`_query_key`) or its header's (:func:`_merge`)."""
    return [*(_query_key(credential) or {}).values(), *_merge(None, credential).values()]


#: What stands where :func:`_redact` took a key out.
KEY_MARK = "<key>"


def _redact(text: str | None, keys: list[str], *, whole: str = KEY_MARK, budget=None) -> str | None:
    """*text* with each of *keys* (:func:`_keys`) taken out by the one
    redactor's rule for a text that is kept (``redaction.redact_text``), the
    rule a probe's evidence is redacted by: where it stands, as written and
    as a URL or JSON writes it, or *whole* in its place when it still holds
    one once its escapes are read to their end (escaped twice, say, or in
    JSON's escapes), or needs more work than *budget*, a
    ``redaction.Budget`` the texts of one answer share, allows. A key
    shorter than the redactor's floor is taken out where it stands whole: a
    URL's part, a header's value, a word."""
    if not text or not keys:
        return text
    from utk_curio.common.redaction import redact_text

    return redact_text(
        text, {f"key{at}": key for at, key in enumerate(keys)}, template=KEY_MARK, whole=whole, budget=budget,
    )


def _redact_headers(headers, keys: list[str], budget=None) -> dict:
    """*headers*, an answer's, as the transport hands them back: each name
    and each value with *keys* taken out (:func:`_redact`), within one
    ``redaction.Budget`` for them all (*budget*, or one of their own)."""
    if not keys:
        return dict(headers or {})
    from utk_curio.common.redaction import Budget

    budget = budget or Budget()
    return {
        _redact(str(name), keys, budget=budget): _redact(str(value), keys, budget=budget)
        for name, value in (headers or {}).items()
    }


def failure_without(exc: BaseException, without: Callable[[str], str], *, always: bool = False):
    """*exc*, a failure, or one of its kind made anew, with no notes and no
    cause, when what it says or anything it carries changes once *without*
    is made of each text it holds (``redaction.map_texts``: however deep in
    dicts, lists, tuples, sets and frozen sets, and in bytes), or *always*:
    what it says *without* of its words, and each other thing it carries
    *without* of each text it holds, kept of its kind. The transport's own
    refusals and a Discovery download's failures go through it."""
    from utk_curio.common.redaction import map_texts

    said = str(exc)
    kept = without(said)
    held = dict(vars(exc))
    carried = {name: map_texts(value, without) for name, value in held.items()}
    if not always and kept == said and all(carried[name] == value for name, value in held.items()):
        return exc
    failure = type(exc).__new__(type(exc))
    failure.args = (kept,)
    vars(failure).update({name: value for name, value in carried.items() if name != "__notes__"})
    return failure


def _metadata_request(method: str, url: str, *, trusted_host=None, headers=None):
    """An ``egress.fetch`` transport for metadata: the catalog's timeout, an
    unencoded body read to :data:`MAX_METADATA_BYTES`, and the headers ``fetch``
    sends on this hop (a source's key only while the hop is on its origin).
    Sent, and its body read, as every egress request is (``egress.send``,
    ``egress.read_body``), within the deadline of the ``fetch`` it runs in."""
    with egress.deadline_of(egress.DEADLINE_S) as deadline:
        resp = egress.send(
            method, url, deadline=deadline, trusted_host=trusted_host, timeout=METADATA_TIMEOUT_S,
            headers={**(headers or {}), "Accept-Encoding": "identity"},
        )
        try:
            body = egress.read_body(resp, MAX_METADATA_BYTES, deadline)
            return resp.status_code, dict(resp.headers), body, resp.headers.get("Location")
        finally:
            resp.close()


def _host(url: str) -> str:
    from urllib.parse import urlparse

    try:
        return urlparse(url).hostname or url
    except ValueError:
        return url
