"""/monitor's status row: whether each outside service Curio relies on
answers, and since when it does not.

The row's items and their checks are ``checks.py``'s. This module runs them
and keeps what they found:

- **When.** One round an hour, each item's check in turn, in the home process
  alone, on a timer thread ``serve()`` arms (:func:`start`). Every start, a
  deployment's too, sends nothing until ``/api/monitor`` is first asked
  (:func:`mark_visit`), and its first round runs then: a local Curio's when
  someone opens its monitor page, a deployment's when its deploy asks the
  route, as ``deploy.yml`` does after each deploy of dev and stable. So a
  stack that starts ``--deploy`` without ``--testing`` and never asks the
  route, as a CI job's does, sends nothing. Under ``--testing`` nothing is
  armed, and ``checks.plan`` refuses what asks it.
- **What is kept.** Each item's state, why it is not online, when it was
  last online, last checked and first checked, and when the last round
  ended: ``status.json`` in the monitor folder (``history.py``'s), written
  as each check ends, under its lock, so a restart keeps "last online". The
  route reads the file at every request and never waits on a check. A file
  of another format reads as empty and the next write replaces it; one that
  does not parse is set aside by the next write and named in the errors, as
  a history's is (``history.set_aside``).
- **What is shown.** Codes and ISO times only (:func:`payload`): the page
  says them in words (``pages/monitor/statusWords.ts``). A value the file
  holds that is not one of the codes is shown as no value, so nothing but
  the codes reaches the public payload.
- **The AI row.** The page's row under this one: each model of the endpoint
  file (``checks.models``), its check's outcome kept with the items', under
  the model's id (``llm:`` and its name), and its requests, failed requests,
  input and output tokens over the last 7 days, read from LLM performance's
  7-day view (``llm_performance.snapshot``, cached as that route's body is).
  Its names are the only free text :func:`payload` gives, this Curio's own
  models as LLM performance names them.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from utk_curio.backend.app.common import file_locks, service_checks
from utk_curio.backend.app.monitor import history, llm_performance
from utk_curio.common import json_text

log = logging.getLogger(__name__)

#: The store: ``status.json`` in the monitor folder, and its lock.
NAME = "status"
FORMAT = 1

#: How often the round runs.
CHECK_EVERY_SECONDS = 60 * 60

#: An item checked for the first time shows this until its check ends.
WAITING = "waiting"
#: Language models with no endpoint file, and web search with no URL it can ask.
NOT_SET_UP = "not_set_up"

#: How long the row's items, which the shipped manifests give, and the AI
#: row's models, which the endpoint file gives, are kept in memory for the
#: route.
ITEMS_TTL_SECONDS = 60

_ISO = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")

#: Guards the timer and the round's start.
_lock = threading.Lock()
_timer: Optional[threading.Timer] = None
#: :func:`start` ran in this process: the rounds may begin.
_armed = False
#: The rounds began.
_began = False
#: The app the rounds run in the context of.
_app = None
#: How a round is put off: ``threading.Timer``'s signature. A test's fake
#: timer goes here.
_timer_factory: Callable = threading.Timer
#: What turns the row's items into their checks: ``checks.plan`` when None.
#: A test's fake plan goes here.
_checks_of: Optional[Callable] = None

_items_lock = threading.Lock()
#: The row's items and the AI row's models, each with when it was listed.
_items_cache: dict = {"at": None, "items": None}
_models_cache: dict = {"at": None, "items": None}


# -- the rounds -------------------------------------------------------------------

def start(app=None) -> bool:
    """Arm the rounds in this process, the home process, which ``serve()``
    calls once as it serves, a deployment's start as a local one's: nothing
    is sent until the first visit (:func:`mark_visit`), and each round runs
    in *app*'s context. Off under ``--testing``. Whether it armed them."""
    from utk_curio.backend.config import _is_testing

    global _armed, _app
    if _is_testing():
        return False
    with _lock:
        if _armed:
            return False
        _armed, _app = True, app
    return True


def mark_visit() -> bool:
    """``/api/monitor`` was asked. When this process's rounds are armed and
    have not begun, the first runs now, the next an hour after it ends.
    Whether this visit began them; never under ``--testing``, nor in a
    process :func:`start` did not arm."""
    from utk_curio.backend.config import _is_testing

    if _is_testing():
        return False
    with _lock:
        if not _armed or _began:
            return False
        _begin()
    return True


def _begin() -> None:
    """The first round, now. Called with ``_lock`` held."""
    global _began
    _began = True
    _put_off(0)


def _put_off(seconds: float) -> None:
    """The next round, *seconds* from now. Called with ``_lock`` held."""
    global _timer
    timer = _timer_factory(seconds, _tick)
    timer.daemon = True
    _timer = timer
    timer.start()


def _tick() -> None:
    try:
        if _app is None:
            run_round()
        else:
            with _app.app_context():
                run_round()
    except Exception as exc:  # noqa: BLE001 - the next round checks again; its kind alone is logged
        log.warning("The status row's round failed with %s", type(exc).__name__)
    finally:
        with _lock:
            _put_off(CHECK_EVERY_SECONDS)


def run_round(checks_of: Optional[Callable] = None) -> bool:
    """One round: each item of the row, then each model of the AI row,
    checked in turn, each outcome kept as its check ends, then the round's
    end. *checks_of* turns the items into their checks (``checks.plan``, the
    network, by default, which refuses under ``--testing`` and adds the
    models' checks). Whether the round ran."""
    from utk_curio.backend.app.monitor import checks

    items = checks.roster()
    try:
        planned = (checks_of or _checks_of or checks.plan)(items)
    except checks.ChecksRefused:
        log.info("The status row's checks are off under --testing")
        return False
    for item, check in planned:
        try:
            outcome = check()
        except Exception as exc:  # noqa: BLE001 - a check that fails is left as it was; its kind alone is logged
            log.warning("The status check of %s failed with %s", item.id, type(exc).__name__)
            continue
        put_outcome(item.id, outcome, at=_now())
    finish_round(at=_now())
    return True


# -- the store --------------------------------------------------------------------

def put_outcome(item_id: str, outcome: service_checks.Outcome, *, at: datetime) -> bool:
    """*outcome* of the item *item_id*, whose check ended *at*, into the
    store: its state and why, last checked *at*, last online *at* when it is
    online and as it was otherwise, first checked as it was, else *at*.
    Whether it was written."""
    stamp = _stamp(at)

    def change(document: dict) -> None:
        before = document["items"].get(item_id) or {}
        document["items"][item_id] = {
            "state": outcome.state,
            "reason": outcome.reason,
            "httpStatus": outcome.http_status,
            "failed": outcome.failed,
            "of": outcome.of,
            "lastOnline": stamp if outcome.state == service_checks.ONLINE else before.get("lastOnline"),
            "lastChecked": stamp,
            "since": before.get("since") or stamp,
        }

    return _write(change)


def finish_round(*, at: datetime) -> bool:
    """A round that ended *at*, into the store. Whether it was written."""
    stamp = _stamp(at)

    def change(document: dict) -> None:
        document["lastRound"] = stamp

    return _write(change)


def put_items(items: dict, *, last_round: str | None) -> bool:
    """The store set to *items*, each item's entry by its id as
    :func:`payload` shows it, a model's by its id too (``llm:`` and its
    name), and *last_round*: the testing route's, which sets the rows'
    states for the e2e test. An empty *items* and no *last_round* clear it.
    Whether it was written."""

    def change(document: dict) -> None:
        document["items"] = {str(key): _entry(value) for key, value in items.items()}
        document["lastRound"] = last_round if _is_stamp(last_round) else None

    return _write(change)


def read() -> dict:
    """What the store holds, ``{"items": {...}, "lastRound": ...}``, read under
    its lock; empty when there is no store, or one this version does not
    read, or it cannot be read. A read moves nothing: the next write sets
    aside a file that does not parse (:func:`_write`)."""
    try:
        folder = history._folder()
        path = folder / f"{NAME}.json"
        if not path.is_file():
            return _fresh()
        with file_locks.shared_lock(folder / f"{NAME}.lock", namespace=history.LOCKS, key=NAME):
            data = path.read_bytes()
    except Exception as exc:  # noqa: BLE001 - the route shows the row as not checked rather than failing
        log.warning("Could not read the monitor's status file: %s", type(exc).__name__)
        return _fresh()
    document = _parsed(data)
    return _fresh() if document is None else document


def _write(change: Callable[[dict], None]) -> bool:
    """*change* applied to the store, under its lock. A file that does not
    parse is set aside first, as a history's is (``history.set_aside``),
    named in the errors, and the store begins anew."""
    try:
        folder = history._private_folder()
        path = folder / f"{NAME}.json"
        with file_locks.exclusive_lock(folder / f"{NAME}.lock", namespace=history.LOCKS, key=NAME):
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                data = b""
            document = _parsed(data)
            if document is None:
                history.set_aside(path, "The monitor's status file", "the status row's results", _now())
                document = _fresh()
            change(document)
            history._clear_leftovers(folder, NAME)
            history._replace(path, {"format": FORMAT, **document})
    except Exception as exc:  # noqa: BLE001 - the next check writes again; its kind alone is logged
        log.warning("Could not write the monitor's status file: %s", type(exc).__name__)
        return False
    return True


def _fresh() -> dict:
    return {"items": {}, "lastRound": None}


def _parsed(data: bytes) -> dict | None:
    """The store's *data*, each entry held to the codes it may carry: empty
    for no data, or a document of another format, which the next write
    replaces; None for data that does not parse as a store, which the next
    write sets aside."""
    if not data:
        return _fresh()
    try:
        document = json_text.loads(data)
    except (ValueError, RecursionError):
        return None
    if not isinstance(document, dict):
        return None
    if document.get("format") != FORMAT:
        return _fresh()
    held = document.get("items")
    if not isinstance(held, dict):
        return None
    items = {str(key): _entry(value) for key, value in held.items()}
    last_round = document.get("lastRound")
    return {"items": items, "lastRound": last_round if _is_stamp(last_round) else None}


def _entry(raw) -> dict:
    """An item's entry with every value one it may carry, else None: a state
    and a reason from ``service_checks``, whole numbers, and ISO times."""
    raw = raw if isinstance(raw, dict) else {}
    state = raw.get("state")
    reason = raw.get("reason")
    return {
        "state": state if state in service_checks.STATES else None,
        "reason": reason if reason in service_checks.REASONS else None,
        "httpStatus": _whole(raw.get("httpStatus"), 100, 599),
        "failed": _whole(raw.get("failed"), 0, 999),
        "of": _whole(raw.get("of"), 0, 999),
        "lastOnline": raw.get("lastOnline") if _is_stamp(raw.get("lastOnline")) else None,
        "lastChecked": raw.get("lastChecked") if _is_stamp(raw.get("lastChecked")) else None,
        "since": raw.get("since") if _is_stamp(raw.get("since")) else None,
    }


def _whole(value, lowest: int, highest: int) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and lowest <= value <= highest:
        return value
    return None


def _is_stamp(value) -> bool:
    return isinstance(value, str) and _ISO.fullmatch(value) is not None


# -- the route --------------------------------------------------------------------

def payload() -> dict:
    """``/api/monitor``'s ``status``: the end of the last round, every item
    of the row in order, each with its id, its group, a Discovery item's
    name, the shipped sources it stands for, its state (the store's, else
    ``waiting``; ``not_set_up`` for one that is not), why it is not online,
    and when it was last online, last checked and first checked; and the AI
    row's models (:func:`_model_entries`)."""
    kept = read()
    items = []
    for item in _items():
        entry = kept["items"].get(item.id) or {}
        if not item.set_up:
            state, entry = NOT_SET_UP, {}
        else:
            state = entry.get("state") or WAITING
        items.append({
            "id": item.id,
            "group": item.group,
            "name": item.name,
            "sources": list(item.sources),
            "state": state,
            "reason": entry.get("reason"),
            "httpStatus": entry.get("httpStatus"),
            "failed": entry.get("failed"),
            "of": entry.get("of"),
            "lastOnline": entry.get("lastOnline"),
            "lastChecked": entry.get("lastChecked"),
            "since": entry.get("since"),
        })
    return {"lastRound": kept["lastRound"], "items": items, "models": _model_entries(kept)}


def _model_entries(kept: dict) -> list[dict]:
    """The AI row: each model of the endpoint file in order
    (``checks.models``), with its id, its name, whether it is Curio's
    default, what its check found as an item's entry says it (its state, the
    store's else ``waiting``, why it is not online, its HTTP status, and when
    it was last online, last checked and first checked), and its requests,
    failed requests, input and output tokens over the last 7 days, from LLM
    performance's 7-day view by its name, 0 for a model it has none of. Two
    models of one name show that name's counts, which LLM performance keeps
    by name alone."""
    models = _models()
    week = _week_by_model() if models else {}
    entries = []
    for model in models:
        entry = kept["items"].get(model.id) or {}
        used = week.get(model.name) or {}
        entries.append({
            "id": model.id,
            "name": model.name,
            "default": model.default,
            "state": entry.get("state") or WAITING,
            "reason": entry.get("reason"),
            "httpStatus": entry.get("httpStatus"),
            "lastOnline": entry.get("lastOnline"),
            "lastChecked": entry.get("lastChecked"),
            "since": entry.get("since"),
            "requests": _count(used.get("requests")),
            "failed": _count(used.get("failed")),
            "inputTokens": _count(used.get("inputTokens")),
            "outputTokens": _count(used.get("outputTokens")),
        })
    return entries


def _week_by_model() -> dict:
    """Each model's stats over the last 7 days by its name, from LLM
    performance's cached body (``llm_performance.snapshot``), which a poll
    reads again only once the file changed or a minute passed; empty when
    it cannot be read, its kind alone logged."""
    try:
        return {entry["model"]: entry for entry in llm_performance.snapshot()["views"]["7d"]["models"]}
    except Exception as exc:  # noqa: BLE001 - the row shows no counts rather than failing; its kind alone is logged
        log.warning("Could not read the AI row's counts: %s", type(exc).__name__)
        return {}


def _count(value) -> int:
    """A count of LLM performance's, a whole number; 0 for anything else."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _items() -> list:
    """The row's items, as ``checks.roster`` lists them, kept for
    :data:`ITEMS_TTL_SECONDS`: the page asks every few seconds."""
    from utk_curio.backend.app.monitor import checks

    return _listed(_items_cache, checks.roster, "the status row's items")


def _models() -> list:
    """The AI row's models, as ``checks.models`` lists them, kept as the
    row's items are."""
    from utk_curio.backend.app.monitor import checks

    return _listed(_models_cache, checks.models, "the AI row's models")


def _listed(cache: dict, listing: Callable[[], list], what: str) -> list:
    """What *listing* lists, kept in *cache* for :data:`ITEMS_TTL_SECONDS`;
    empty, and not kept, when it raises, its kind alone logged."""
    now = time.monotonic()
    with _items_lock:
        at = cache["at"]
        if cache["items"] is not None and at is not None and now - at < ITEMS_TTL_SECONDS:
            return cache["items"]
    try:
        listed = listing()
    except Exception as exc:  # noqa: BLE001 - the route shows no row rather than failing; its kind alone is logged
        log.warning("Could not list %s: %s", what, type(exc).__name__)
        return []
    with _items_lock:
        cache.update(at=time.monotonic(), items=listed)
    return listed


def forget_lists() -> None:
    """Drop the row's items and the AI row's models kept in memory, so the
    next request lists them anew: the testing route's, which changes this
    Curio's endpoints in every process (``testing/routes.py``'s
    ``llm-deployment``)."""
    with _items_lock:
        _items_cache.update(at=None, items=None)
        _models_cache.update(at=None, items=None)


def reset() -> None:
    """Forget the timer, the visit and the items and models kept in memory.
    For tests only: the store is a file in the monitor folder, which each
    test has its own of."""
    global _timer, _armed, _began, _app
    with _lock:
        if _timer is not None:
            _timer.cancel()
        _timer, _armed, _began, _app = None, False, False, None
    forget_lists()


def _stamp(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime(history.STAMP)


def _now() -> datetime:
    return datetime.now(timezone.utc)
