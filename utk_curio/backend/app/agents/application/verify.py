"""Deterministic external-source validators (memo dev/67-4, DEC-053) —
model-free, over the egress policy.

**Provider-agnostic by design (the owner's scope directive): the Socrata
hallucination fix generalizes to ANY dataset API connection.** The generic
endpoint probe is the universal gate every external source passes through
(reachability, HTTP status, content type, response-shape sample); provider-
specific validators — Socrata today — are REFINEMENTS in ``_VALIDATORS``,
keyed by recognizable URL shapes, each adding richer evidence (dataset name,
columns) on top of the generic verdict. Adding a provider (CKAN, ArcGIS,
Data.gov, …) is one registry entry, never a new gate.

Outcomes are honest data:
- ``verified``: the endpoint answered 2xx; evidence carries what was seen, and
  ``webPage`` says the answer was a web page, which answered but is no data,
  or that the link is a page of a portal whose metadata confirmed its dataset
  though the page itself answered no probe (``linkUnchecked``);
- ``http-error``: it answered with an error status, which ``httpStatus`` names;
- ``unreachable``: no answer came, the transport failed, with ``notMadeNow``
  because this process could not make its connection now, out of open files
  or memory or with a socket it holds no longer connected;
- ``refused``: the egress policy refused the URL (SSRF shapes, schemes), or,
  with ``budgetSpent``, the probe's budget ran out before the URL answered,
  or, with ``notMadeNow``, this process could not make the lookup of the
  URL's host now, or the duplicate of its connection's socket that watches
  its deadline, out of open files or memory or with a socket it holds no
  longer connected;
- ``unverified``: nothing probeable (no URL), stated loudly, never implied.

The probe says who it is and what it takes (:data:`PROBE_HEADERS`), as a
portal's usage policy asks of a client and as Curio's own Overpass client does.
"""

from __future__ import annotations

import posixpath
import re
import time
from urllib.parse import urlparse

from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.common.redaction import cut_at_space, kept_cut, redact_cut, redact_text, redact_tree
from utk_curio.common import json_text

_SAMPLE_KEYS_MAX = 12
_DETAIL_MAX = 200

VERIFIED = "verified"
HTTP_ERROR = "http-error"
UNREACHABLE = "unreachable"
#: The outcomes of a link that gave nothing a node can load: an error answer,
#: or none at all. A pick of such a link resolves nothing.
FAILED_STATUSES = (HTTP_ERROR, UNREACHABLE)

#: What the probe sends with every request: who it is and what it accepts.
#: A keyed probe's own headers are sent beside them.
PROBE_HEADERS = {
    "User-Agent": egress.USER_AGENT,
    "Accept": "application/json, application/geo+json, text/csv, */*;q=0.8",
}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _sample_shape(body: str, content_type: str) -> dict:
    """A bounded response-shape sample: top-level keys of a JSON object, the
    first row's keys of a JSON list — never the data itself."""
    if "json" not in (content_type or "").lower():
        return {}
    try:
        payload = json_text.loads(body)
    except (ValueError, TypeError):
        return {}
    if isinstance(payload, dict):
        return {"sampleKeys": sorted(payload.keys())[:_SAMPLE_KEYS_MAX]}
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return {
            "sampleKeys": sorted(payload[0].keys())[:_SAMPLE_KEYS_MAX],
            "rows": len(payload),
        }
    return {}


_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_PAGE_TITLE_MAX = 80
_BODY_SAMPLE_MAX = 120


def _body_evidence(body: str, content_type: str, keys: dict | None = None) -> dict:
    """What a NON-data answer looked like, bounded and tag-free: the page title
    of an HTML answer (a "Missing Key" page, a login page), the head of a
    plain-text one (an API's error sentence). JSON answers are described by
    :func:`_sample_shape` instead. Never the data itself — a short, stripped
    fragment the correction and the card can name (dev/115 field fix). The
    head is read and kept by the one rule for a kept text
    (``redaction.kept_cut``), holding none of *keys*, those the probe sent."""
    lowered = (content_type or "").lower()
    if "json" in lowered or not body:
        return {}
    if "html" in lowered or body.lstrip()[:1] == "<":
        match = _TITLE_RE.search(body)
        title = " ".join(_TAG_RE.sub(" ", match.group(1)).split()) if match else ""
        return {"pageTitle": labels.fit(title, _PAGE_TITLE_MAX)} if title else {}
    sample = " ".join(_TAG_RE.sub(" ", cut_at_space(body, _BODY_SAMPLE_MAX * 4)).split())
    sample = kept_cut(sample, keys, _BODY_SAMPLE_MAX)
    return {"bodySample": sample} if sample else {}


def _redirect_evidence(url: str, final, keys: dict) -> dict:
    if not isinstance(final, str) or not final or final == url:
        return {}
    return {"finalUrl": _cut(final, _DETAIL_MAX, keys)}


def _sent_keys(headers, params) -> dict:
    """The keys a keyed probe sends (dev/116), by the header or parameter
    that carries each, as ``egress`` names them where it takes them out of
    what it hands back (``egress.keys_sent``): every value of *headers* and
    *params* is a saved key's, which no text the probe keeps may hold."""
    return egress.keys_sent(params, headers)


def _cut(text: str, limit: int, keys: dict) -> str:
    """*text* with *keys* redacted, then cut to *limit*
    (``redaction.redact_cut``): never cut first, which could leave part of a
    key no redaction recognises, and no key standing whole where it ends."""
    return redact_cut(text, keys, limit)


def verify_endpoint(url: str, *, request_fn=None, resolver=None, budget=None,
                    headers=None, params=None) -> dict:
    """The GENERIC probe — the universal gate for any dataset API URL.
    ``headers``/``params`` (dev/116): a keyed probe sends a saved connection
    key the way the API expects it. Both go only to *url*'s origin, on every
    hop (``egress.fetch``'s ``secret_headers`` and ``params``), and every text
    the outcome keeps of the answer (its body, its content type, its final
    URL, a transport's error) has their values redacted before it is cut or
    read (:func:`_sent_keys`). Every probe sends :data:`PROBE_HEADERS` too."""
    keys = _sent_keys(headers, params)
    try:
        result = egress.fetch(url, request_fn=request_fn, resolver=resolver, budget=budget,
                              headers=PROBE_HEADERS, secret_headers=headers or None, params=params)
    except egress.EgressDeadlinePassed as exc:
        # No answer came in time: unreachable, as a probe that got none.
        return {"status": UNREACHABLE, "detail": _cut(str(exc), _DETAIL_MAX, keys), "checkedAt": _now()}
    except egress.EgressBudgetSpent as exc:
        # Its budget cut the probe off before the URL answered: refused, as
        # any refusal, and marked so, since it found nothing of the URL.
        return {"status": "refused", "budgetSpent": True, "detail": _cut(str(exc), _DETAIL_MAX, keys),
                "checkedAt": _now()}
    except egress.EgressRefused as exc:
        # A lookup, or a connection's watch, this process could not make now
        # (``not_opened_now``) found nothing of the URL either, and is marked so.
        unmade = {"notMadeNow": True} if getattr(exc, "not_opened_now", None) is not None else {}
        return {"status": "refused", **unmade, "detail": _cut(str(exc), _DETAIL_MAX, keys), "checkedAt": _now()}
    except Exception as exc:  # transport: unreachable, never a policy claim
        from utk_curio.backend.app import reads

        # A connection this process could not make now (``reads.cannot_open_now``)
        # found nothing of the URL either, and is marked so.
        unmade = {"notMadeNow": True} if reads.cannot_open_now(exc) is not None else {}
        return {
            "status": UNREACHABLE,
            **unmade,
            "detail": _cut(str(exc), _DETAIL_MAX, keys),
            "checkedAt": _now(),
        }
    # Whole texts, before anything is read or cut out of them.
    body = redact_text(result.body, keys) or ""
    content_type = redact_text(result.content_type, keys) or ""
    if 200 <= result.status < 300:
        return {
            "status": VERIFIED,
            "httpStatus": result.status,
            "contentType": content_type[:100],
            # A page answered, but it is about the data, never the data: no
            # card reads it as verified data.
            **({"webPage": True} if _content_type_kind(content_type) == "page" else {}),
            **_sample_shape(body, content_type),
            **_body_evidence(body, content_type, keys),
            **_redirect_evidence(result.url, result.final_url, keys),
            "checkedAt": _now(),
            # The body the probe already read. Private (stripped before the
            # outcome reaches a card) and present so a refinement can enrich
            # from it instead of fetching the same URL a second time.
            "_body": body,
        }
    return {
        "status": HTTP_ERROR,
        "httpStatus": result.status,
        "contentType": content_type[:100],
        "detail": f"the endpoint answered {result.status}",
        **_body_evidence(body, content_type, keys),
        **_redirect_evidence(result.url, result.final_url, keys),
        "checkedAt": _now(),
    }


def _refine_with(provider_module):
    """Build the refinement for one provider family.

    The shape is always the same - recognise the id, probe that provider's
    metadata endpoint, read evidence out of the body the probe already
    fetched - so it is written once here rather than once per provider. What
    varies (the URL shape, the metadata endpoint, what counts as evidence)
    lives in the provider module, which is the only place that knows it.

    The verdict is what the LINK answered (DISCOVERY-CATALOG.md part 6:
    Verified for data, Web page for a page about the data). The metadata
    endpoint's answer stands for it when the link is the family's own data
    or metadata endpoint (its ``DATA_LINK_RE``), which serves the dataset the
    metadata describes. Any other link of the family, such as the dataset's
    page on the portal (a Hub ``/about``, a Socrata ``/d/<id>``), is probed
    itself once its dataset is confirmed, and its answer is the verdict, with
    the metadata's evidence on top: a page reads Web page, never Verified,
    and is no link code can fetch. That probe spends *page_budget*, the run's
    allowance for its rows' pages (``budgets.RUN_PAGE_PROBE_CALLS``), never
    *budget*, whose later rows' describes come after the rows' probes; a
    caller with a budget and no allowance gives each probe its own
    (:data:`_PAGE_PROBE_CALLS`). A page that answers no 2xx (it refuses
    robots, times out, its probe cannot be made now, or the allowance is
    spent) leaves the verdict the metadata gave, with ``linkUnchecked``
    saying why, a link no code fetches (:func:`classify_access`), and reads
    Web page all the same (``webPage``): its link is a page by its URL,
    unless it names a data file (:func:`_names_a_data_file`), which keeps
    the metadata's verdict. That verdict carries no ``notMadeNow``, so the
    grounding gate keeps it for the run, as it keeps one whose page probe
    the allowance cut off.
    """

    def _refine(url: str, *, request_fn=None, resolver=None, budget=None, page_budget=None,
                headers=None, params=None) -> dict:
        resource_id = provider_module.recognize(url)
        meta_url = provider_module.metadata_url(url, resource_id) if resource_id else None
        if not meta_url:
            return verify_endpoint(
                url, request_fn=request_fn, resolver=resolver, budget=budget,
                headers=headers, params=params
            )
        # A keyed probe's keys go only to *url*'s origin, the metadata's
        # included: on another origin it is asked without them.
        origin = egress.url_origin(url)
        keyed = origin is not None and egress.url_origin(meta_url) == origin
        outcome = verify_endpoint(
            meta_url, request_fn=request_fn, resolver=resolver, budget=budget,
            headers=headers if keyed else None, params=params if keyed else None
        )
        outcome["provider"] = provider_module.PROVIDER_TYPE
        outcome["datasetId"] = resource_id
        if outcome["status"] != "verified":
            return outcome
        evidence: dict = {}
        try:
            # Reuse the probe's body. This used to re-fetch the identical URL
            # and throw the first response away, doubling the request count for
            # every Socrata row and its whole redirect chain with it.
            body = outcome.get("_body") or ""
            # Each text as the family's format reads it (JSON, or a WFS
            # capabilities document's XML), redacted before the provider
            # cuts any.
            document = provider_module.metadata_document(body)
            evidence = provider_module.metadata_evidence(redact_tree(document, _sent_keys(headers, params)))
        except Exception:
            pass  # the generic verdict stands; the refinement is best-effort
        if meta_url != url and not _answers_for_its_link(provider_module, url):
            if page_budget is None and budget is not None:
                page_budget = egress.CallBudget(_PAGE_PROBE_CALLS)
            page = verify_endpoint(
                url, request_fn=request_fn, resolver=resolver, budget=page_budget,
                headers=headers, params=params
            )
            if page["status"] == "verified":
                outcome = {**page, "provider": provider_module.PROVIDER_TYPE, "datasetId": resource_id}
            else:
                # A page by its URL all the same, unless it names a data file:
                # it reads Web page, never Verified, which says the link
                # answered with data.
                outcome["linkUnchecked"] = str(page.get("detail") or page["status"])[:_DETAIL_MAX]
                if not _names_a_data_file(url):
                    outcome["webPage"] = True
        if outcome["status"] == "verified":
            outcome.update(evidence)
        return outcome

    return _refine


#: The calls the probe of a row's page may make, its redirects among them,
#: for a caller with a budget that gives no allowance for pages
#: (:func:`_refine_with`).
_PAGE_PROBE_CALLS = egress.MAX_REDIRECTS + 1


def _names_a_data_file(url: str) -> bool:
    """Whether *url*'s path names a data file by its suffix: a format the
    Discovery Catalog reads (``formats.link_format``, such as ``.geojson`` or
    ``.csv``) or an archive (``.zip``). Such a link is the data, never a page
    about it, though its probe answered no 2xx."""
    from utk_curio.backend.app.discovery.domain import formats

    name = posixpath.basename(urlparse(url or "").path or "")
    return formats.link_format(url) is not None or formats.archive_kind_of_name(name) is not None


def _answers_for_its_link(provider_module, url: str) -> bool:
    """Whether *url* is its provider family's own data or metadata endpoint
    (the module's ``DATA_LINK_RE``), whose dataset the metadata endpoint
    describes, so that the metadata's answer is what the link answers. A
    family that declares none is read through its metadata, as before."""
    shape = getattr(provider_module, "DATA_LINK_RE", None)
    return shape is None or bool(shape.search(url))


def _validators() -> list[tuple]:
    """URL-shape recogniser → refinement, one entry per provider family.

    Imported lazily so ``agents`` does not pull the discovery package in at
    import time. The dependency direction (agents → discovery.providers) is the
    right way round: agents already reaches into ``packages`` and ``datasets``
    the same way, per ADR-AG-007.
    """
    from utk_curio.backend.app.discovery.providers import RECOGNISERS

    return [(module.recognize, _refine_with(module)) for module in RECOGNISERS]


class _LazyValidators(list):
    """``_VALIDATORS`` stayed a module-level list for the sake of anything that
    reads it; it fills itself on first use so the import stays lazy."""

    def _ensure(self):
        if not list.__len__(self):
            self.extend(_validators())
        return self

    def __iter__(self):
        return list.__iter__(self._ensure())

    def __len__(self):
        return list.__len__(self._ensure())


# The registry: URL-shape recogniser → refinement. The GENERIC probe is the
# fallback for everything - the gate covers ANY dataset API connection, and a
# provider only ever adds richer evidence on top of the same verdict.
_VALIDATORS: list = _LazyValidators()


def verify_external_source(url: str | None, *, request_fn=None, resolver=None, budget=None,
                           page_budget=None, headers=None, params=None) -> dict:
    """The one entry the Dataset Finder gate and the researcher enrichment
    call: dispatch to the matching refinement, else the generic probe; no
    URL at all is an honest ``unverified``. *page_budget* is the run's
    allowance for its rows' pages, which a refinement's probe of a page link
    spends instead of *budget* (:func:`_refine_with`)."""
    if not isinstance(url, str) or not url.strip():
        return {
            "status": "unverified",
            "detail": "no probeable URL, so the identifier was never checked",
            "checkedAt": _now(),
        }
    url = url.strip()
    outcome = None
    for recognize, validator in _VALIDATORS:
        try:
            # A recogniser returns the provider-native id, or None. Truthiness
            # is the predicate.
            if recognize(url):
                outcome = validator(
                    url, request_fn=request_fn, resolver=resolver, budget=budget, page_budget=page_budget,
                    headers=headers, params=params,
                )
                break
        except Exception:
            continue  # a broken refinement never blocks the generic gate
    if outcome is None:
        outcome = verify_endpoint(
            url, request_fn=request_fn, resolver=resolver, budget=budget,
            headers=headers, params=params,
        )
    # ``_body`` is an internal handoff between the probe and its refinement.
    # It is raw remote content and must not ride the outcome into a card.
    outcome.pop("_body", None)
    # What the answer's JSON or a refinement's evidence holds, decoded: a
    # keyed probe's outcome keeps no text that holds its keys.
    return redact_tree(outcome, _sent_keys(headers, params))


# --- dev/132: what a verified row actually gives you --------------------------
#
# The owner's instruction splits the external lane in two: a row the runtime can
# FETCH (delegate the code) and a row a human must DOWNLOAD from a portal
# (teach the steps, then import). That split is not a guess — it is read from
# what the probe above already observed: the content type it got back, the HTTP
# status, and the page title of a non-data answer. Nothing here issues a
# request; `classify_access` is a pure function of one observation.

#: Content types a loader can parse directly. Archives are told apart before
#: these (``_archive_kind``): the Discovery Catalog unpacks a zip and a gzip
#: when it downloads one, and refuses every other archive, which a person
#: unpacks and imports the file of.
_DATA_CONTENT_TYPES = (
    "json", "geo+json", "csv", "text/csv", "xml", "octet-stream",
    "spreadsheet", "excel", "parquet", "x-netcdf", "geopackage", "shapefile",
)
#: Content types that are a PAGE about the data, never the data.
_PAGE_CONTENT_TYPES = ("html", "xhtml")
#: Statuses whose page-shaped answer means "a human must go through the portal".
_GATED_STATUSES = (401, 403, 451)

ACCESS_FETCHABLE = "fetchable"
ACCESS_MANUAL = "manual-download"
ACCESS_UNKNOWN = "unknown"

_ACCESS_WHY_MAX = 160
_STEP_MAX_CHARS = 200
_STEPS_MAX = 6


def _archive_kind(content_type: str, url: str | None) -> str | None:
    """The kind of archive the answer is (``zip``, ``gzip``, ``tar``...), by the
    Discovery Catalog's own tables: the URL's suffix, then the content type
    (parameters such as ``charset`` stripped). None when it is not one."""
    from utk_curio.backend.app.discovery.domain import formats

    path = urlparse(url or "").path
    return formats.archive_kind(content_type or "", path)


def is_unpacked_archive(content_type: str, url: str | None) -> bool:
    """Whether the answer is an archive the Discovery Catalog unpacks."""
    from utk_curio.backend.app.discovery.domain import formats

    return _archive_kind(content_type, url) in formats.UNPACKED_ARCHIVES


def _is_refused_archive(content_type: str, url: str | None) -> bool:
    """Whether the answer is an archive the Discovery Catalog refuses."""
    kind = _archive_kind(content_type, url)
    return kind is not None and not is_unpacked_archive(content_type, url)


def _content_type_kind(content_type: str, url: str | None = None) -> str:
    lowered = (content_type or "").lower()
    if any(marker in lowered for marker in _PAGE_CONTENT_TYPES):
        return "page"
    if _is_refused_archive(content_type, url):
        return "archive"
    if is_unpacked_archive(content_type, url):
        return "unpacked-archive"
    if any(marker in lowered for marker in _DATA_CONTENT_TYPES):
        return "data"
    return "unknown"


def classify_access(observation: dict | None, url: str | None = None) -> dict:
    """``{"access": …, "why": …}`` — whether code can fetch this row's URL.

    dev/132: the three answers of memo §3A, each traceable to the probe's own
    evidence (`DEC-053` — a verdict the runtime recorded, never a claim the
    model made):

    - ``fetchable``: 2xx with a data body (a JSON/CSV/GeoJSON content type, a
      zip or a gzip, which the Discovery Catalog unpacks when it downloads it,
      or a JSON shape sample the probe read);
    - ``manual-download``: the data URL answered with a PAGE (``text/html``),
      or refused with a gated status (401/403/451): a portal a person passes
      through, not an endpoint code can read; or with an archive Curio does
      not unpack (a tar, 7z, bzip2 or RAR), which a person unpacks before
      importing the file;
    - ``unknown``: nothing was probed, the policy refused the URL, or the
      answer was neither (a 404, a transport failure, an unrecognized type).
      The row says so; nothing downstream may upgrade it silently.
    """
    obs = observation if isinstance(observation, dict) else {}
    status = str(obs.get("status") or "")
    http_status = obs.get("httpStatus")
    kind = _content_type_kind(str(obs.get("contentType") or ""), obs.get("finalUrl") or url)
    title = str(obs.get("pageTitle") or "").strip()
    if status == "verified" and obs.get("linkUnchecked"):
        # Its portal's metadata confirmed the dataset; the link itself, a
        # page of the portal, answered no probe, so what it serves is not known.
        why = f"the portal's metadata confirms the dataset, but its link answered no probe: {obs['linkUnchecked']}"
        return {"access": ACCESS_UNKNOWN, "why": why[:_ACCESS_WHY_MAX]}
    if status == "verified":
        if kind == "archive":
            why = (
                f"the URL serves an archive ({obs.get('contentType') or 'by its suffix'}), "
                "which Curio does not unpack"
            )
            return {"access": ACCESS_MANUAL, "why": why[:_ACCESS_WHY_MAX]}
        if kind == "unpacked-archive":
            why = (
                f"the endpoint answered {http_status or 200} with "
                f"{obs.get('contentType') or 'an archive, by its suffix'}, which Curio "
                "unpacks when it downloads it"
            )
            return {"access": ACCESS_FETCHABLE, "why": why[:_ACCESS_WHY_MAX]}
        if kind == "data" or obs.get("sampleKeys"):
            detail = (
                f"the endpoint answered {http_status or 200} with "
                f"{obs.get('contentType') or 'a data body'}"
            )
            return {"access": ACCESS_FETCHABLE, "why": detail[:_ACCESS_WHY_MAX]}
        if kind == "page":
            why = "the data URL answered with a web page"
            if title:
                why += f' titled "{title}"'
            return {"access": ACCESS_MANUAL, "why": why[:_ACCESS_WHY_MAX]}
        return {
            "access": ACCESS_UNKNOWN,
            "why": (
                f"answered {http_status or 200} with "
                f"{obs.get('contentType') or 'no content type'}, which is not recognized as data"
            )[:_ACCESS_WHY_MAX],
        }
    # An observation recorded before error answers had their own status says
    # ``unreachable`` with the status it answered.
    if status in FAILED_STATUSES and http_status in _GATED_STATUSES:
        why = f"the data URL answered {http_status}: the portal gates it"
        if title:
            why += f' ("{title}")'
        return {"access": ACCESS_MANUAL, "why": why[:_ACCESS_WHY_MAX]}
    if status == "refused":
        return {
            "access": ACCESS_UNKNOWN,
            "why": (
                "the egress policy refused the URL, or the probe could not be made now, "
                "or the run's calls were spent, so nothing was observed"
            )[:_ACCESS_WHY_MAX],
        }
    detail = str(obs.get("detail") or "the URL was never checked")
    return {"access": ACCESS_UNKNOWN, "why": detail[:_ACCESS_WHY_MAX]}


def download_steps(row: dict | None, observation: dict | None) -> list[str]:
    """The steps for a ``manual-download`` row — the portal's own description.

    dev/132 (R4): every line comes from the row's metadata or from what the
    probe observed. Nothing invents a click path: when the page title is all
    the portal gave, that is what the step says, and the framing is explicit
    about it. Bounded (6 steps, 200 chars each) like every other minted field.
    """
    row = row if isinstance(row, dict) else {}
    obs = observation if isinstance(observation, dict) else {}
    url = str(obs.get("finalUrl") or row.get("url") or "").strip()
    steps: list[str] = []
    title = str(obs.get("pageTitle") or "").strip()
    fmt = str(row.get("format") or "").strip()
    if url and _is_refused_archive(str(obs.get("contentType") or ""), url):
        steps.append(f"Download the archive: {url}")
        steps.append(
            "Unpack it and keep the data file inside (Curio unpacks zip and gzip "
            "archives, not this kind)."
        )
    else:
        if url:
            steps.append(f"Open the portal page in your browser: {url}")
        if title:
            steps.append(
                f'The page answered as "{title}"; use its own download control '
                "(the portal describes the click path, not Curio)."
            )
        elif url:
            steps.append(
                "Use the page's own download control; the portal describes the "
                "click path, not Curio."
            )
        if fmt:
            steps.append(f"Save the {fmt} file the portal offers.")
    requirement = str(row.get("requirement") or "").strip()
    if requirement:
        steps.append(f"The row states this requirement: {requirement}")
    steps.append(
        "Then use Import dataset below: it registers the file in this "
        "project's Data Catalog, and the node is built from it."
    )
    return [step[:_STEP_MAX_CHARS] for step in steps[:_STEPS_MAX]]
