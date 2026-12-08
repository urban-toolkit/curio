"""What /monitor's status row shows, and how each of its items is checked;
``status.py`` runs the checks every hour and keeps what they found.

The row's first items are Curio's own services, this module's list; the rest
are the Discovery sources Curio ships, one item per host, which the Discovery
Catalog lists (``discovery/application/source_checks.py``), so no code names
a source. A shipped source on the host of one of Curio's own services joins
that service's item: the Overpass instance OpenStreetMap's loads ask,
Nominatim, and Hugging Face, whose host is the one a shipped model package
downloads its weights from (``packages``' ``fetched_weights_probe_url``).

- **Language models** (``llm``): each endpoint of ``--llm-endpoint-file``
  asked for its models, all at once, with no retry and no token spent
  (``agents``' ``model_listing_outcome``), on one listing thread per
  endpoint at most (:func:`check_language_models`). With several, Offline
  says how many are offline. Not set up without the file.
- **Web search** (``web_search``): one search, as the agents' web.search asks
  and reads it. Not set up when web.search can ask no URL.
- **OpenStreetMap Overpass** (``overpass``): its status page.
- **OpenStreetMap Nominatim** (``nominatim``): its status endpoint, in the
  place search's one-per-second slot.
- **Hugging Face** (``hugging_face``): a HEAD of one file a shipped model
  package names, with no token, following no redirect (:func:`check_hugging_face`).
  Left out when no shipped package downloads weights.

The page's AI row, under the status row, lists each model of
``--llm-endpoint-file`` (:func:`models`), whose check is one short reply,
asked as an agent's turn asks it, with no retry (``agents``'
``model_reply_outcome``), on one thread per model at most
(:func:`check_model`): an endpoint's listing tells only that the endpoint
answers, and a gateway lists the models its settings name whether or not
their servers answer. Each model's outcome is kept with the items', under the
model's id.

Every check sends Curio's user agent and says what it found in the codes of
``common/service_checks.py``. An item's requests, with their redirects and
the reads of their answers, end within ``service_checks.CHECK_SECONDS`` from
when they may go; the listings of Language models and each model's check
give each wait of their SDK at most that long instead, and one not done in
20 seconds, that limit and :data:`LISTING_GRACE_SECONDS` together, reads
timed out. :func:`plan` is the only way to the network's checks, and it
refuses under ``--testing``, so no CI stack and no test reaches an outside
site; every check takes its transport or its requests as an argument, which
a test fills with fakes.
"""

from __future__ import annotations

import functools
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlsplit

from utk_curio.backend.app.agents import service as agents_service
from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import service_checks
from utk_curio.backend.app.common.service_checks import Outcome
from utk_curio.backend.app.discovery import service as discovery_service
from utk_curio.backend.app.monitor import llm_performance
from utk_curio.backend.app.packages import service as packages_service

log = logging.getLogger(__name__)

LANGUAGE_MODELS = "llm"
WEB_SEARCH = "web_search"
OVERPASS = "overpass"
NOMINATIM = "nominatim"
HUGGING_FACE = "hugging_face"
#: Curio's own services, in the row's order.
CORE = (LANGUAGE_MODELS, WEB_SEARCH, OVERPASS, NOMINATIM, HUGGING_FACE)

#: The row's two groups: Curio's own services, and the Discovery sources.
CURIO = "curio"
DISCOVERY = "discovery"

#: What a model's id begins with: ``llm:`` and its name (:func:`models`).
MODEL_ID_PREFIX = "llm:"

#: What an endpoint's listing, or a model's reply, is given on top of its
#: limit, counted from when it is asked: one not done in both, 20 seconds at
#: ``service_checks.CHECK_SECONDS``, is let go, as timed out. An SDK's
#: timeout bounds each of its waits, not the whole request, which several
#: pages or an answer that trickles in can make longer.
LISTING_GRACE_SECONDS = 5

#: Each endpoint's listing thread, by the endpoint's place in the endpoint
#: file, and each model's check thread, by the model's id, never by a key. A
#: request past its wait is let go, not stopped: while it runs, its endpoint
#: or model reads timed out and no round starts another, so one whose
#: connection hangs holds one thread, not one more each hour.
_listings: dict[int | str, threading.Thread] = {}
_listings_lock = threading.Lock()

#: Hugging Face's answers to a request with no token that say it answers:
#: a gated or private repository's.
_REFUSED_WITHOUT_A_TOKEN = (401, 403)


class ChecksRefused(RuntimeError):
    """Checks asked for under ``--testing``, whose stacks and tests reach no
    outside site."""


@dataclass(frozen=True)
class Item:
    """One item of the row: its id, its group, the name it shows (a
    Discovery item's, its source's or its host; the page names Curio's own
    by their ids), the shipped sources it stands for, and whether it is set
    up."""

    id: str
    group: str
    name: str | None = None
    sources: tuple[str, ...] = ()
    set_up: bool = True
    #: A Discovery item's sources, which its check asks.
    source_item: object = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Model:
    """One model of the AI row: its id (:data:`MODEL_ID_PREFIX` and its
    name, then ``#2`` and on for a name listed already), the name it shows,
    and whether it is Curio's default, the model guests and new accounts
    answer with."""

    id: str
    name: str
    default: bool = False
    #: The model's endpoint and key, which its check asks; never shown.
    config: object = field(default=None, repr=False, compare=False)


def roster() -> list[Item]:
    """The row's items, in order: Curio's own services, then the Discovery
    items by name. Reads the shipped manifests and this Curio's settings;
    sends nothing."""
    probe = packages_service.fetched_weights_probe_url()
    core_hosts = {
        OVERPASS: _host(discovery_service.overpass_base()),
        NOMINATIM: _host(discovery_service.place_search_base()),
        HUGGING_FACE: _host(probe) if probe else "",
    }
    discovery = discovery_service.status_roster(core_hosts)
    items = [
        Item(LANGUAGE_MODELS, CURIO, set_up=bool(agents_service.deployment_endpoint_configs())),
        Item(WEB_SEARCH, CURIO, set_up=agents_service.search_provider() is not None),
        Item(OVERPASS, CURIO, sources=discovery.joined.get(OVERPASS, ())),
        Item(NOMINATIM, CURIO, sources=discovery.joined.get(NOMINATIM, ())),
    ]
    if probe:
        items.append(Item(HUGGING_FACE, CURIO, sources=discovery.joined.get(HUGGING_FACE, ())))
    items.extend(
        Item(each.host, DISCOVERY, name=each.name, sources=each.sources, source_item=each)
        for each in discovery.items
    )
    return items


def models() -> list[Model]:
    """The AI row's models: each model of ``--llm-endpoint-file``, in the
    file's order, each endpoint's models in turn, the first Curio's default.
    Each is named as LLM performance names it
    (``llm_performance.public_model_name``: a name that reads as an address
    or a key shows as ``other``), never by its endpoint's name, address or
    key. Empty without the file. Reads this Curio's settings; sends
    nothing."""
    seen: dict[str, int] = {}
    listed = []
    for number, config in enumerate(agents_service.deployment_model_configs()):
        name = llm_performance.public_model_name(config.model)
        seen[name] = seen.get(name, 0) + 1
        again = "" if seen[name] == 1 else f"#{seen[name]}"
        listed.append(Model(f"{MODEL_ID_PREFIX}{name}{again}", name, default=number == 0, config=config))
    return listed


def plan(items: list[Item]) -> list[tuple[Item | Model, Callable[[], Outcome]]]:
    """Each item of *items* that is set up, with the check that asks its
    service on the network, then each model of the AI row (:func:`models`)
    with its check (:func:`check_model`). Raises :class:`ChecksRefused`
    under ``--testing``."""
    from utk_curio.backend.config import _is_testing

    if _is_testing():
        raise ChecksRefused("the status row's checks never run under --testing")
    seconds = service_checks.CHECK_SECONDS
    transport = discovery_service.status_transport()
    probe = packages_service.fetched_weights_probe_url()
    checks: dict[str, Callable[[], Outcome]] = {
        LANGUAGE_MODELS: lambda: check_language_models(
            agents_service.deployment_endpoint_configs(), listing=agents_service.model_listing_outcome,
            seconds=seconds,
        ),
        WEB_SEARCH: lambda: agents_service.web_search_outcome(seconds=seconds, request_fn=None, resolver=None),
        OVERPASS: lambda: discovery_service.check_overpass(transport),
        NOMINATIM: lambda: discovery_service.check_place_search(transport),
    }
    if probe:
        checks[HUGGING_FACE] = lambda: check_hugging_face(probe, seconds=seconds, request_fn=None, resolver=None)
    planned: list[tuple[Item | Model, Callable[[], Outcome]]] = []
    for item in items:
        if not item.set_up:
            continue
        if item.group == DISCOVERY:
            planned.append((item, functools.partial(discovery_service.check_status_item, item.source_item, transport)))
        elif item.id in checks:
            planned.append((item, checks[item.id]))
    planned.extend(
        (model, functools.partial(check_model, model, reply=agents_service.model_reply_outcome, seconds=seconds))
        for model in models()
    )
    return planned


def check_language_models(configs, *, listing: Callable[..., Outcome], seconds: float) -> Outcome:
    """Each endpoint of *configs* asked for its models through *listing*
    (``model_listing_outcome``), all at once, each wait of each listing at
    most *seconds*. With one
    endpoint, its outcome; with several, Offline when any is offline, saying
    how many of how many, else the worst of them. An endpoint whose listing
    is not done in *seconds* and :data:`LISTING_GRACE_SECONDS` together,
    counted from when the listings are asked, reads timed out, and so does
    one whose listing of an earlier round still runs: it is not asked again
    until that listing ends (:data:`_listings`)."""
    outcomes: list[Outcome | None] = [None] * len(configs)

    def ask(number: int, config) -> None:
        try:
            outcomes[number] = listing(config, seconds=seconds)
        except Exception as exc:  # noqa: BLE001 - its kind alone is logged, never its text
            log.warning("An LLM endpoint's status check failed with %s", type(exc).__name__)
            outcomes[number] = service_checks.offline(service_checks.NO_ANSWER)

    started: list[threading.Thread] = []
    with _listings_lock:
        for number, config in enumerate(configs):
            running = _listings.get(number)
            if running is not None and running.is_alive():
                # Still asking since an earlier round: timed out, and no
                # second thread for it.
                continue
            thread = threading.Thread(target=ask, args=(number, config), name="monitor-llm-check", daemon=True)
            _listings[number] = thread
            thread.start()
            started.append(thread)
    until = time.monotonic() + seconds + LISTING_GRACE_SECONDS
    for thread in started:
        thread.join(max(0.0, until - time.monotonic()))
    found = [outcome or service_checks.offline(service_checks.TIMED_OUT) for outcome in outcomes]
    if len(found) == 1:
        return found[0]
    failed = sum(1 for outcome in found if outcome.state == service_checks.OFFLINE)
    if failed:
        return service_checks.offline(service_checks.ENDPOINTS, failed=failed, of=len(found))
    return service_checks.worst(found)


def check_model(model: Model, *, reply: Callable[..., Outcome], seconds: float) -> Outcome:
    """*model* asked for one short reply through *reply*
    (``model_reply_outcome``), each of its waits at most *seconds*, on a
    thread of its own, as an endpoint's listing is asked (:data:`_listings`,
    by the model's id): a reply not done in *seconds* and
    :data:`LISTING_GRACE_SECONDS` together, counted from when it is asked,
    reads timed out, and so does a model whose check of an earlier round
    still runs, which is not asked again until that check ends. What *reply*
    raises in that time, such as a page of its words that cannot be read, is
    raised again here once its thread is joined, so the round leaves the
    model as it was and logs the kind alone, as it does for an item whose
    check raises. What it raises once that wait has given up, when the
    round has read the model timed out, such as a connection that hung and
    then failed, its thread logs as the round would: the model's id and the
    kind alone."""
    found: list[Outcome | None] = [None]
    raised: list[Exception] = []
    # Set once the round goes on without the reply, under handing_over,
    # which the thread holds while it hands a failure over: so a failure is
    # either raised again here or logged by the thread, never both.
    let_go = threading.Event()
    handing_over = threading.Lock()

    def ask() -> None:
        try:
            found[0] = reply(model.config, seconds=seconds)
        except Exception as exc:  # noqa: BLE001 - its kind alone is logged, by the round or below
            with handing_over:
                if not let_go.is_set():
                    raised.append(exc)
                    return
            log.warning("The status check of %s failed with %s", model.id, type(exc).__name__)

    with _listings_lock:
        running = _listings.get(model.id)
        if running is not None and running.is_alive():
            # Still asking since an earlier round: timed out, and no second
            # thread for it.
            return service_checks.offline(service_checks.TIMED_OUT)
        thread = threading.Thread(target=ask, name="monitor-model-check", daemon=True)
        _listings[model.id] = thread
        thread.start()
    thread.join(seconds + LISTING_GRACE_SECONDS)
    with handing_over:
        if not raised:
            let_go.set()
    if raised:
        raise raised[0]
    return found[0] or service_checks.offline(service_checks.TIMED_OUT)


def reset() -> None:
    """Forget the endpoints' listing threads and the models' check threads.
    For tests only: a request one test let go is no other test's."""
    with _listings_lock:
        _listings.clear()


def check_hugging_face(url: str, *, seconds: float, request_fn, resolver) -> Outcome:
    """A HEAD of *url*, one file a model package Curio ships names, within
    *seconds*, with no token and following no redirect. Online when Hugging
    Face answers with a 2xx, a redirect, or 401 or 403, which a gated or
    private repository answers a request with no token: the host answers all
    the same, so a gate never reads Offline. Offline for no answer or any
    other status. *request_fn* and *resolver* are ``egress.fetch``'s, None
    for the network."""
    try:
        result = egress.fetch(
            url,
            method="HEAD",
            headers={"User-Agent": service_checks.USER_AGENT},
            deadline_s=seconds,
            follow_redirects=False,
            request_fn=request_fn,
            resolver=resolver,
        )
    except Exception as exc:  # noqa: BLE001 - every failure is an outcome, read by its kind alone
        return service_checks.network_outcome(exc)
    if 200 <= result.status < 400 or result.status in _REFUSED_WITHOUT_A_TOKEN:
        return service_checks.online()
    return service_checks.offline(service_checks.HTTP_STATUS, http_status=result.status)


def _host(url: str) -> str:
    """*url*'s host, lowercase, or "" for none."""
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
