"""The saved keys no text that leaves the server may hold: those of every
member of a dataflow (its owner and its editors) and this Curio's own.

A member's keys are each kind an account saves: its Node code keys
(``users/connection_keys.py``), each named as node code reads it with
``curio_secret``; its Data source keys (``users/source_keys.py``); and the
keys of its LLM configurations (``agents/infrastructure/llm_configs.py``).
This Curio's own are its LLM endpoints' (``--llm-endpoint-file``) and the
Discovery Catalog's operator keys (``CURIO_DEFAULT_<id>``). A file is read
again only once it changed, and a dataflow's members are asked again after
:data:`MEMBERS_SECONDS`.

Every place a text leaves the server, a choke, takes them out with
:func:`scrub`, each as ``«redacted:<name>»``, a unit at a time
(``redaction.Scrubber``): a line of a text, of a JSON leaf or of a message's
part, never the whole. A place that does not know its dataflow, such as a
model's request or a log line, reads the keys of the scope its caller opened
(:func:`scope`): every job opens one for its dataflow
(``common/job_registry.py``), and a thread started under one carries it
(:func:`carrying`). ``tests/test_key_sink_guard.py`` holds every new place a
text leaves the server to a choke.
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping

from utk_curio.backend.app.agents.infrastructure import llm_configs
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.users import connection_keys, source_keys
from utk_curio.common import redaction

log = logging.getLogger(__name__)

#: How long a dataflow's members are kept before they are asked again.
MEMBERS_SECONDS = 2.0
#: The most sets of keys whose scrubbers are kept (:func:`keys`).
_SCRUBBERS = 64

#: What a Data source key and an LLM configuration's key are marked as: node
#: code reads neither, so neither is named by what it is saved as.
SOURCE_KEY = "data-source-key"
LLM_KEY = "llm-api-key"
DEPLOYMENT_LLM_KEY = "llm-deployment-key"

_lock = threading.Lock()
_files: dict[str, tuple[tuple[int, int, int], tuple[tuple[str, str], ...]]] = {}
_members: dict[str, tuple[float, tuple[str, ...]]] = {}
_scrubbers: dict[tuple[tuple[str, str], ...], redaction.Scrubber] = {}


@dataclass(frozen=True)
class _Scope:
    dataflow: str | None
    accounts: tuple[str, ...]
    also: tuple[tuple[str, str], ...]


_scope: contextvars.ContextVar[_Scope | None] = contextvars.ContextVar("curio_sink_keys", default=None)


def _pairs(values: Mapping[str, str] | None) -> tuple[tuple[str, str], ...]:
    return tuple((str(name), value) for name, value in (values or {}).items() if isinstance(value, str) and value)


def _node_code_keys(doc) -> Iterable[tuple[str, str]]:
    keys = doc.get("keys") if isinstance(doc, dict) else None
    for name, entry in (keys or {}).items():
        if isinstance(entry, dict) and isinstance(entry.get("value"), str):
            yield str(name), entry["value"]


def _source_keys(doc) -> Iterable[tuple[str, str]]:
    keys = doc.get("keys") if isinstance(doc, dict) else None
    for entry in (keys or {}).values():
        if isinstance(entry, dict) and isinstance(entry.get("value"), str):
            yield SOURCE_KEY, entry["value"]


def _llm_keys(doc) -> Iterable[tuple[str, str]]:
    configs = doc.get("configs") if isinstance(doc, dict) else None
    for entry in (configs or {}).values():
        if isinstance(entry, dict) and isinstance(entry.get("apiKey"), str):
            yield LLM_KEY, entry["apiKey"]


def _read(path: Path, keys_of: Callable[[object], Iterable[tuple[str, str]]]) -> tuple[tuple[str, str], ...]:
    """The keys of the file at *path*, read again only once it changed (its
    inode, modification time and size). A file that is not there, or cannot
    be read, holds none: no store reads a key out of it either."""
    try:
        stat = path.stat()
    except OSError:
        return ()
    stamp = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
    where = str(path)
    with _lock:
        held = _files.get(where)
    if held is not None and held[0] == stamp:
        return held[1]
    try:
        with open(path, encoding="utf-8") as handle:
            found = tuple(pair for pair in keys_of(json.load(handle)) if pair[1])
    except (OSError, ValueError):
        found = ()
    with _lock:
        _files[where] = (stamp, found)
    return found


def account_keys(account: str) -> tuple[tuple[str, str], ...]:
    """Every key the account whose folder is *account* saved, by name. None
    for what names no account's folder: only an id or the guest's does."""
    if not isinstance(account, str) or not (account == GUEST_KEY or account.isdigit()):
        return ()
    return (
        *_read(connection_keys.default_store().path(account), _node_code_keys),
        *_read(source_keys.default_store().path(account), _source_keys),
        *_read(llm_configs.default_store().path(account), _llm_keys),
    )


_own: tuple[tuple[str, str], ...] = ()


def own_keys() -> tuple[tuple[str, str], ...]:
    """This Curio's own keys: its LLM endpoints' and the Discovery Catalog's
    operator keys, read at call time, as their readers read them."""
    from utk_curio.backend import config
    from utk_curio.backend.app.discovery.domain.manifest import DEFAULT_VARIABLE_PREFIX, is_own_setting

    global _own
    found = [(DEPLOYMENT_LLM_KEY, endpoint.api_key)
             for endpoint in (getattr(config, "DEFAULT_LLM_ENDPOINTS", None) or ())
             if isinstance(getattr(endpoint, "api_key", None), str)]
    found += [(SOURCE_KEY, value) for variable, value in os.environ.items()
              if variable.startswith(DEFAULT_VARIABLE_PREFIX) and not is_own_setting(variable) and value.strip()]
    _own = tuple(found)
    return _own


def account_of(user) -> str | None:
    """The folder under ``.curio/users/`` of *user*'s keys: its id, or
    ``guest`` for the shared guest. None for any other guest: it holds none."""
    from utk_curio.backend import config

    if user is None:
        return None
    if getattr(user, "is_guest", False):
        return GUEST_KEY if getattr(user, "username", None) == config.CURIO_SHARED_GUEST_USERNAME else None
    user_id = getattr(user, "id", None)
    return str(user_id) if isinstance(user_id, int) and not isinstance(user_id, bool) else None


def _ask_members(dataflow: str) -> tuple[str, ...]:
    """The folders of *dataflow*'s owner and editors, asked on a connection
    of its own, so a caller's transaction is left as it is."""
    from sqlalchemy import select

    from utk_curio.backend import config
    from utk_curio.backend.app.projects.models import Project, ProjectEditor
    from utk_curio.backend.app.users.models import User
    from utk_curio.backend.extensions import db

    with db.engine.connect() as connection:
        owner = connection.execute(select(Project.user_id).where(Project.id == dataflow)).scalar()
        if owner is None:
            return ()
        ids = {owner, *connection.execute(
            select(ProjectEditor.user_id).where(ProjectEditor.project_id == dataflow)).scalars()}
        rows = connection.execute(select(User.id, User.is_guest, User.username).where(User.id.in_(ids))).all()
    accounts = []
    for user_id, is_guest, username in rows:
        if not is_guest:
            accounts.append(str(user_id))
        elif username == config.CURIO_SHARED_GUEST_USERNAME:
            accounts.append(GUEST_KEY)
    return tuple(sorted(accounts))


def members(dataflow: str | None, *, ask: bool = True) -> tuple[str, ...]:
    """The folders of *dataflow*'s members' keys: its owner's and each
    editor's, asked again after :data:`MEMBERS_SECONDS`. With *ask* false,
    as a log line reads them, the last answer alone, however old."""
    if not dataflow:
        return ()
    with _lock:
        held = _members.get(dataflow)
    if held is not None and (not ask or time.monotonic() - held[0] < MEMBERS_SECONDS):
        return held[1]
    if not ask:
        return ()
    try:
        found = _ask_members(dataflow)
    except Exception:
        # No application or database here: the last answer stands.
        log.debug("the members of a dataflow could not be read", exc_info=True)
        return held[1] if held is not None else ()
    with _lock:
        _members[dataflow] = (time.monotonic(), found)
    return found


def _scrubber(pairs: tuple[tuple[str, str], ...]) -> redaction.Scrubber:
    with _lock:
        held = _scrubbers.get(pairs)
    if held is not None:
        return held
    made = redaction.Scrubber(pairs)
    with _lock:
        while len(_scrubbers) >= _SCRUBBERS:
            _scrubbers.pop(next(iter(_scrubbers)))
        _scrubbers[pairs] = made
    return made


def keys(
    *, dataflow: str | None = None, accounts: Iterable[str | None] = (), also: Mapping[str, str] | None = None,
    ask: bool = True,
) -> redaction.Scrubber:
    """The scrubber of every key a text that leaves the server here must not
    hold: those of *dataflow*'s members, of *accounts*, *also* (a call's own,
    by name), this Curio's own, and those of the scope a caller opened
    (:func:`scope`)."""
    opened = _scope.get()
    folders = set(members(dataflow, ask=ask)) | {account for account in accounts if account}
    if opened is not None:
        folders |= set(members(opened.dataflow, ask=ask)) | set(opened.accounts)
    # A saved key first, so a value saved and sent too is marked by the
    # name it is saved as (``redaction.Scrubber`` keeps a value's first name).
    pairs = [pair for folder in sorted(folders) for pair in account_keys(folder)]
    pairs += _pairs(also)
    if opened is not None:
        pairs += opened.also
    # A log line, made anywhere, imports nothing: this Curio's own keys as
    # they were last read.
    pairs += own_keys() if ask else _own
    return _scrubber(tuple(dict.fromkeys(pairs)))


def scrub(value, *, dataflow: str | None = None, accounts: Iterable[str | None] = (),
          also: Mapping[str, str] | None = None):
    """*value* with every key of :func:`keys` taken out of each text it
    holds, however deep, a unit at a time. The one way a choke scrubs."""
    return keys(dataflow=dataflow, accounts=accounts, also=also)(value)


@contextmanager
def scope(*, dataflow: str | None = None, accounts: Iterable[str | None] = (),
          also: Mapping[str, str] | None = None, app_context: Callable | None = None):
    """While it is open, every text that leaves the server on this thread
    without naming its dataflow is scrubbed of the keys of *dataflow*'s
    members, of *accounts* and *also* too (:func:`keys`). Its members are
    asked as it opens, for the log lines made in it: in *app_context*, the
    context of the app a caller in none works for, when given."""
    token = _scope.set(_Scope(dataflow, tuple(account for account in accounts if account), _pairs(also)))
    if app_context is None:
        members(dataflow)
    else:
        with app_context():
            members(dataflow)
    try:
        yield
    finally:
        _scope.reset(token)


def failure_without(exc: Exception, scrubber: redaction.Scrubber) -> Exception:
    """*exc*, raised by a call that sent keys, holding none of *scrubber*'s:
    its arguments and the texts of its attributes scrubbed, and none of the
    failures it was raised in, whose words can hold what the call sent too.
    The same exception, of its own type and with its other attributes, to
    raise again."""
    if scrubber:
        exc.args = tuple(_without(arg, scrubber) for arg in exc.args)
        for name, value in list(getattr(exc, "__dict__", {}).items()):
            if isinstance(value, (str, bytes, dict, list, tuple)):
                try:
                    setattr(exc, name, scrubber(value))
                except Exception:  # an attribute that cannot be set again stays as it is
                    pass
        exc.__cause__ = exc.__context__ = None
        exc.__suppress_context__ = True
    return exc


def _without(arg, scrubber: redaction.Scrubber):
    """*arg*, a failure's argument, holding none of *scrubber*'s keys: a text,
    or what holds texts, scrubbed; anything else as it is, or as its words,
    scrubbed, when those hold a key."""
    if isinstance(arg, (str, bytes, dict, list, tuple)):
        return scrubber(arg)
    try:
        words = str(arg)
    except Exception:  # an argument with no words of its own: its type's name
        return type(arg).__name__
    scrubbed = scrubber.text(words)
    return arg if scrubbed == words else scrubbed


def carrying(target: Callable) -> Callable:
    """*target*, a thread's work, run in the scope open where it is made
    (:func:`scope`), and in nothing else of the context it is made in."""
    opened = _scope.get()

    def run(*args, **kwargs):
        token = _scope.set(opened)
        try:
            return target(*args, **kwargs)
        finally:
            _scope.reset(token)

    return run


#: What a reading changes, or a ``%`` whose escape has not come whole yet:
#: where a held text is cut only at a line's start (:class:`Held`).
_MAY_READ = re.compile(redaction._READ_OTHERWISE + r"|%[0-9A-Fa-f]?\Z")


class Held:
    """A text that comes a piece at a time, as a model's reply streams, sent
    on scrubbed. Its last characters are held back, as many as the longest
    form of a key less one, so a key whose last piece has not come yet is
    never cut; a line that a reading could change, or that ends in a part of
    an escape, is held whole until it ends. What is held depends on the text
    and that length alone, never on whether the text holds a key. A line
    held whole is read once, as it is sent."""

    def __init__(self, scrubber: redaction.Scrubber):
        self._keys = scrubber
        self._hold = max(scrubber.longest - 1, 0)
        #: What is not sent yet, every long form that came whole taken out.
        self._pending = ""

    def push(self, piece: str) -> str:
        """What of the text so far may be sent now, scrubbed; ``""`` for none."""
        if not self._keys:
            return piece
        # A long form that came whole with *piece* ends in it, so it starts
        # at most a hold before it.
        start = max(len(self._pending) - self._hold, 0)
        pending = self._pending[:start] + self._keys.anywhere(self._pending[start:] + piece)
        if len(pending) <= self._hold:
            self._pending = pending
            return ""
        cut = self._whole_line_at(pending)
        if cut is None:
            # Where it is cut no reading changes the line: its short keys
            # are taken out as they stand now, and then it is cut.
            pending = self._keys.text(pending)
            cut = self._whole_line_at(pending)
            cut = max(len(pending) - self._hold, 0) if cut is None else cut
            sent = pending[:cut]
        else:
            sent = self._keys.text(pending[:cut])
        self._pending = pending[cut:]
        return sent

    def _whole_line_at(self, pending: str) -> int | None:
        """Where the line a cut of *pending* falls in starts, when that line
        is held whole (:data:`_MAY_READ`); None when it is not, or when
        nothing is cut."""
        cut = len(pending) - self._hold
        if cut <= 0:
            return None
        line = pending.rfind("\n", 0, cut) + 1
        end = pending.find("\n", cut)
        if line < cut and _MAY_READ.search(pending, line, len(pending) if end < 0 else end):
            return line
        return None

    def flush(self) -> str:
        """What is held, scrubbed: at the text's end, or before anything else is sent."""
        sent, self._pending = self._pending, ""
        return self._keys.text(sent) if sent and self._keys else sent


def _named_dataflow() -> str | None:
    """The dataflow a request names: in its path, its header or its query."""
    from flask import request

    from utk_curio.common.backend_processes import ROUTE_HEADER, ROUTE_QUERY

    named = (request.view_args or {}).get("project_id") or request.headers.get(ROUTE_HEADER) \
        or request.args.get(ROUTE_QUERY)
    return named if isinstance(named, str) and named else None


def scrubbed_response(response):
    """A blueprint's ``after_request``: its JSON answer with every key of the
    account that asked taken out, a JSON leaf at a time, and every key of
    the members of the dataflow the request names when that account is one
    of them, and this Curio's own. A stream and a file pass as they are:
    what a stream sends is scrubbed where each event is made."""
    from flask import current_app, g

    if response.is_streamed or response.direct_passthrough or not response.is_json:
        return response
    data = response.get_json(silent=True)
    if data is None:
        return response
    account = account_of(getattr(g, "user", None))
    dataflow = _named_dataflow()
    if dataflow is not None and (account is None or account not in members(dataflow)):
        dataflow = None  # no one outside a dataflow learns which of its keys a text holds
    scrubbed = keys(dataflow=dataflow, accounts=(account,))(data)
    if scrubbed != data:
        response.set_data(current_app.json.dumps(scrubbed))
    return response


_installed = False


def _log_record_factory(previous: Callable) -> Callable:
    def make(*args, **kwargs):
        record = previous(*args, **kwargs)
        try:
            scrubber = keys(ask=False)
            if not scrubber:
                return record
            message = record.getMessage()
            scrubbed = scrubber.text(message)
            if scrubbed != message:
                record.msg, record.args = scrubbed, ()
            if record.exc_info and not record.exc_text:
                text = logging.Formatter().formatException(record.exc_info)
                scrubbed = scrubber.text(text)
                if scrubbed != text:
                    record.exc_info, record.exc_text = None, scrubbed
        except Exception:
            # A record whose message cannot be made is logged as it is.
            pass
        return record

    return make


def install_log_scrub() -> None:
    """Scrub every log record of the keys of the scope it is made in and of
    this Curio's own, as it is made, so every handler gets it scrubbed."""
    global _installed
    own_keys()
    with _lock:
        if _installed:
            return
        _installed = True
    logging.setLogRecordFactory(_log_record_factory(logging.getLogRecordFactory()))
