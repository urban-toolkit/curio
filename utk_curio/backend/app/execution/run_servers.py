"""The runs a node's code loads with ``curio_load_runs``, asked of the server its
input names and brought before the code runs.

Node code has no network, so which setups it asks about is read out of its text
(:func:`circles_in`), and each setup out of the stored output that comes in on
that circle (``server_runs.SETUP``). The server answers with the runs of the
setup and the files they have so far (:func:`ask`), those that are not here are
downloaded (:func:`bring`), and the run's request hands all of it to the
sandbox. Whoever runs Curio says which servers it may ask
(``common/run_servers.py``): an address that none of them has is never looked up.

A run that may send (``node_exec.sends_runs``) has the server take the runs it does
not have, and one that answers with a stored result still says which runs it
points at (:func:`point`). Every other run, and every lookup, only asks what there
is.

A result made from an answer is kept under what the answer said
(:func:`stamp`), so a node is out of date once its server has something new
(:func:`seen`). The files and what a run asked about are kept in
``server_runs_store.py``.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import http.client
import json
import logging
import os
import queue
import secrets
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from utk_curio.backend import config
from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import shared_budgets, sink_keys
from utk_curio.backend.app.datasets.infrastructure import left_out_files
from utk_curio.backend.app.execution import run_tiles, server_runs_store, tile_calls
from utk_curio.common import run_servers, server_runs
from utk_curio.common.run_servers import Server
from utk_curio.common.server_runs import FUNCTION, UNKNOWN

log = logging.getLogger(__name__)

#: How long a server has for one ask, and for all the files of one run, in
#: seconds: the lookup of its name, the connection and every byte together.
ASK_S = 20.0
DOWNLOADS_S = 10 * 60.0
#: How long it may keep a connection waiting for its next bytes.
QUIET_S = 30.0
#: How long all the lookups of a dataflow that opens may take together, and those
#: of a run before it asks for itself, which it has the whole of :data:`ASK_S` for.
OPEN_S = 2.0
#: How long no lookup asks a server that gave no answer, and the least time the
#: ask must have had: the last lookup of an open may have next to none.
SILENT_S = 30.0
FAIR_S = 1.0
#: How many files of a run are downloaded at once, and the most bytes of an
#: answer that are read at a time.
ABREAST = 4
_PIECE = 64 * 1024

#: The lookups that ask a server at once, in all of this Curio's processes. One
#: that finds no place goes without an answer.
_LOOKUPS = shared_budgets.Semaphore("run-server-lookups", 8)
#: Until when no lookup asks a server that gave no answer, by its name.
_silent: dict[str, float] = {}

#: Where the lookups that share their answers count the time they took.
_TOOK = ("runs", "took")


class _OutOfTime(Exception):
    """A lookup has no time left for what nobody has looked up yet."""


class NoAnswer(Exception):
    """A server gave no answer to go on with. Its words are the node's output."""


@dataclass(frozen=True)
class Brought:
    """What came of the runs a node's code loads: what its request hands the
    sandbox (*handed*, ``server_runs.handed``), what its result is kept under
    (*stamps*, as :func:`seen` tells them), or why the run goes no further
    (*refused*)."""

    handed: dict = field(default_factory=dict)
    stamps: dict = field(default_factory=dict)
    refused: str | None = None


class _Stopped(Exception):
    """The run was stopped while its files came."""


def circles_in(code: str) -> list[int]:
    """The circles whose inputs *code* loads runs by, each as
    ``curio_load_runs(input_<k>)``. Any other argument is the function's to
    refuse."""
    calls, given, _ = tile_calls.found_in(code, FUNCTION)
    names = {call.args[0].id for call in calls
             if len(call.args) == 1 and not call.keywords and isinstance(call.args[0], ast.Name)}
    inputs = [tile_calls.INPUT_RE.fullmatch(name) for name in names if not given[name]]
    return sorted(int(found[1]) for found in inputs if found)


def stamp(answer: dict) -> str:
    """What stands for an *answer* in the key of a result: what each run is, how
    far it has come and its files. Not the time that is left or whether a run is
    new, which say nothing of the runs themselves, nor why a run was not taken,
    which a server says only to who asked it to take one."""
    told = [
        [run["name"], run["id"], run["state"], run["step"], run["done"],
         None if run["state"] == UNKNOWN else run["says"], run["files"]]
        for run in answer["runs"]
    ]
    return hashlib.sha256(json.dumps(told, sort_keys=True).encode("ascii")).hexdigest()


def seen(code, input_ref, slots, found: dict, *, sends: bool, within: float) -> dict:
    """What the servers have now of the runs *code* loads, for the key of its
    result (``kept.datasets_read``): ``{"runs:<digest of the setup>": stamp}``,
    with *input_ref* and *slots* as its run sends them. A random value, which no
    result has, stands for what is not known, and, for a run that *sends*, for an
    answer with a run the server does not have: that run is there to send it.

    *found* holds what one open, one copy or one run has looked up so far: the
    calls of a text, the setup of an input and the answer about a setup, each
    once. Together they take at most *within* seconds, the reading of code and
    of notes too, since anybody can write a long one: past them, only what is
    found already tells anything. It never answers an ask that sends. This
    never raises."""
    if not isinstance(code, str) or FUNCTION not in code:
        return {}
    told, ends = {}, time.monotonic() + within - found.get(_TOOK, 0.0)

    def once(key: tuple, look: Callable[[], object]):
        if key not in found:
            if time.monotonic() >= ends:
                raise _OutOfTime
            found[key] = look()
        return found[key]

    def setup_of(name: str | None) -> str | None:
        """The digest of the setup noted of the output *name*, whose answer is
        then found too; None for an output without a note."""
        asked = server_runs_store.noted(name)
        if asked is None:
            return None
        digest = server_runs.digest(asked["server"], asked["ensemble"])
        once(("runs", digest), lambda: _looked_up(asked, ends - time.monotonic()))
        return digest

    try:
        from utk_curio.backend.app.execution.node_exec import parse_input_ref

        ref = parse_input_ref(input_ref)
        for circle in once(("calls", code), lambda: circles_in(code)):
            name = run_tiles.stored_on(circle, ref["path"], ref["dataType"], slots)
            digest = once(("asked", name), lambda name=name: setup_of(name))
            if digest is None:
                told[f"runs:input_{circle}"] = secrets.token_hex(16)
                continue
            answer = found["runs", digest]
            known = answer is not None and not (sends and any(run["state"] == UNKNOWN for run in answer["runs"]))
            told[f"runs:{digest}"] = stamp(answer) if known else secrets.token_hex(16)
    except _OutOfTime:
        told["runs"] = secrets.token_hex(16)
    except Exception:  # noqa: BLE001 - whoever asks goes on, with a result that is out of date
        log.exception("could not tell what the servers of a node have")
        told["runs"] = secrets.token_hex(16)
    found[_TOOK] = within - (ends - time.monotonic())
    return told


def _looked_up(asked: dict, left: float) -> dict | None:
    """What the server has of the setup a run *asked* about, or None for no
    answer in the *left* seconds."""
    server = run_servers.typed(asked["server"], config.RUN_SERVERS)
    if (
        server is None or left <= 0 or time.monotonic() < _silent.get(server.name, 0.0)
        or not _LOOKUPS.acquire(blocking=False)
    ):
        return None
    try:
        return ask(server, asked["ensemble"], package=asked["package"], version=asked["version"], within=left)
    except NoAnswer:
        return None
    finally:
        _LOOKUPS.release()


def bring(
    code: str, read: Callable[[int], tuple[str | None, dict]], *, package: str, version: str,
    asker: Callable[[int], dict] | None = None, unsent: str | None = None, stopped: Callable[[], bool] = lambda: False,
) -> Brought:
    """Ask about every setup *code* loads runs by, and have each file here.

    *read* gives the name of the stored output on a circle, None for none, and
    what it holds of a setup. *package* and *version* are of the package whose
    node asks. With *asker*, which says who asks by a circle, the server takes
    the runs it does not have; without it, *unsent* is said of each of them.
    *stopped* says whether the run was stopped, which is looked at between two
    files. How far they are is told as a download's bytes are
    (``left_out_files.downloading``)."""
    handed, stamps = {}, {}
    until = time.monotonic() + DOWNLOADS_S
    try:
        for circle in circles_in(code):
            name, setup = read(circle)
            if name is None:
                return Brought(refused=server_runs.NO_INPUT)
            address, document = setup.get("server"), setup.get("ensemble")
            if not isinstance(address, str) or not address.strip():
                return Brought(refused=server_runs.NO_SERVER)
            if not isinstance(document, dict):
                return Brought(refused="The node above names a server, and no runs to ask it for.")
            asked = {"server": address, "ensemble": document, "package": package, "version": version}
            digest = server_runs.digest(address, document)
            if digest in handed:
                _note(name, asked)
                continue
            server = run_servers.typed(address, config.RUN_SERVERS)
            if server is None:
                return Brought(refused=(
                    f"This Curio sends no runs to {server_runs.words(address, 100)}. Its administrator names the "
                    "servers that it may use."
                ))
            answer = ask(
                server, document, package=package, version=version, asker=asker and asker(circle), within=ASK_S,
            )
            _note(name, asked)
            _bring_files(server, answer, until, stopped)
            stamps[f"runs:{digest}"] = stamp(answer)
            handed[digest] = {
                "answer": {**answer, "runs": [_with(run, unsent) for run in answer["runs"]], "server": address},
                "document": document, "files": server_runs.files_of(answer),
            }
    except NoAnswer as none:
        return Brought(refused=str(none))
    except _Stopped:
        return Brought()
    return Brought(handed, stamps)


def point(code: str, input_ref, slots, asker: Callable[[int], dict]) -> None:
    """Tell the servers which runs a node points at that answers with a stored
    result: ask about each setup noted of its inputs as a run of it would
    (*asker* as in :func:`bring`). A server keeps the runs that each asker named
    last, so one that a changed setup brought goes from hold again once its
    setup is as before. Whatever it answers, or that it does not, changes
    nothing of the result. This never raises."""
    try:
        from utk_curio.backend.app.execution.node_exec import parse_input_ref

        ref = parse_input_ref(input_ref)
        for circle in circles_in(code):
            asked = server_runs_store.noted(run_tiles.stored_on(circle, ref["path"], ref["dataType"], slots))
            server = asked and run_servers.typed(asked["server"], config.RUN_SERVERS)
            if server:
                with contextlib.suppress(NoAnswer):
                    ask(server, asked["ensemble"], package=asked["package"], version=asked["version"],
                        asker=asker(circle), within=ASK_S)
    except Exception:  # noqa: BLE001 - the result stands
        log.exception("could not tell the servers of a node which runs it points at")


def _note(name: str, asked: dict) -> None:
    """Write down what a run *asked* about by its input, the output *name*, once
    the server has answered it (``server_runs_store.note``): the lookups of every
    node on that input ask with the package named there, and a server refuses
    one that is not its own. Without a note the node is out of date the next
    time, and nothing else."""
    try:
        server_runs_store.note(name, asked)
    except OSError:
        log.exception("could not write down what a node asks its server about")


def _with(run: dict, unsent: str | None) -> dict:
    return {**run, "says": unsent} if run["state"] == UNKNOWN and run["says"] is None else run


def asked_by(user, dataflow_id: str, node_id: str) -> Callable[[int], dict]:
    """Who a server is told asks, by the circle of the call: the account's name,
    and a word each for the dataflow and the call."""
    def word(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    return lambda circle: {
        "name": user.username, "dataflow": word(dataflow_id), "node": word(f"{node_id}:{circle}"),
    }


# -- between this Curio and a server ------------------------------------------


def ask(
    server: Server, document: dict, *, package: str, version: str, asker: dict | None = None, within: float = ASK_S,
) -> dict:
    """What *server* has of the runs of *document*, checked
    (``server_runs.checked``); with *asker*, once it took those it did not have.
    Raises :class:`NoAnswer`."""
    told = {"protocol": server_runs.PROTOCOL, "package": package, "version": version, "document": document,
            "send": asker is not None, **({"asker": asker} if asker is not None else {})}
    body = json.dumps(told).encode("ascii")
    too_large = NoAnswer(f"The setup of the node above is too large for {server.name}.")
    if len(body) > server_runs.MOST_REQUEST:
        raise too_large
    status, text = _told_by(server, "POST", "/runs", server_runs.MOST_ANSWER, within, body)
    if status == 401:
        raise NoAnswer(f"{server.name} does not know this Curio: the key it is shown is not one of its own.")
    if status == 413:
        raise too_large
    try:
        if len(text) > server_runs.MOST_ANSWER:
            raise server_runs.Unreadable
        answer = json.loads(text)
        if status == 200:
            return server_runs.checked(answer)
        refused = answer["refused"] if status in (422, 503) else None
        words = server_runs.words(refused, server_runs.MOST_REFUSED) if isinstance(refused, str) else None
    except (ValueError, RecursionError, LookupError, TypeError):
        words = None
    raise NoAnswer(words or _unreadable(server))


def _bring_files(server: Server, answer: dict, until: float, stopped: Callable[[], bool]) -> None:
    """Have every file of *answer* here, :data:`ABREAST` at a time, each once,
    in the room they take (``server_runs_store.take_room``). Raises
    :class:`NoAnswer`, and :class:`_Stopped` for a run that was."""
    sizes = {file["sha256"]: file["size"] for run in answer["runs"] for file in run["files"]}
    left = [(sha256, size) for sha256, size in sizes.items() if not server_runs_store.use(sha256, size)]
    if not left:
        return
    try:
        give_back = server_runs_store.take_room(sum(size for _sha256, size in left))
    except server_runs_store.NoRoom:
        raise NoAnswer(
            f"Curio has no room for the files of these runs: it keeps at most {server_runs_store.MOST_HELD >> 30} GiB of "
            "such files, and others are in use now. Run this node again later."
        ) from None
    except OSError as problem:
        raise _not_kept(server, problem) from problem
    total, came, over, workers = len(left), queue.SimpleQueue(), threading.Event(), []

    def work() -> None:
        while not over.is_set():
            try:
                sha256, size = left.pop()
            except IndexError:
                return
            try:
                _bring_file(server, sha256, size, until - time.monotonic())
                came.put(None)
            except BaseException as problem:  # noqa: BLE001 - raised on the run's own thread
                came.put(problem)

    def ended() -> None:
        """Give the room back once no file is still written."""
        for worker in workers:
            worker.join()
        try:
            give_back()
        except OSError:
            log.exception("could not give back the room of a server's files")

    try:
        for _ in range(min(ABREAST, total)):
            worker = threading.Thread(target=sink_keys.carrying(work), name="server-runs", daemon=True)
            worker.start()
            workers.append(worker)
        for count in range(total):
            if stopped():
                raise _Stopped
            if count * 100 // total != (count - 1) * 100 // total:
                left_out_files.say(f"Getting {count} of {total} files from {server.name}")
            problem = came.get()
            if problem is not None:
                raise problem
    except BaseException:
        # Nobody waits for the files that are under way.
        over.set()
        threading.Thread(target=ended, name="server-runs-ended", daemon=True).start()
        raise
    ended()


def _bring_file(server: Server, sha256: str, size: int, within: float) -> None:
    status, data = _told_by(server, "GET", f"/files/{sha256}", size, within)
    if status != 200 or len(data) != size or hashlib.sha256(data).hexdigest() != sha256:
        raise NoAnswer(f"{server.name} did not give a file that it named. Run this node again.")
    try:
        server_runs_store.keep(sha256, data)
    except OSError as problem:
        raise _not_kept(server, problem) from problem


def _not_kept(server: Server, problem: OSError) -> NoAnswer:
    said = os.strerror(problem.errno) if problem.errno else type(problem).__name__
    return NoAnswer(f"Curio could not keep a file of {server.name} ({said}). Run this node again.")


def _unreadable(server: Server) -> str:
    return f"{server.name} gave an answer that Curio cannot read."


class _Connection(http.client.HTTPSConnection):
    """A connection to *server* and to no other, each step of which ends with
    *deadline*."""

    def __init__(self, server: Server, deadline: egress.Deadline) -> None:
        self._trusts = run_servers.trusting(server.certificate)
        super().__init__(server.name, server.port, context=self._trusts)
        self._deadline = deadline

    def connect(self) -> None:
        answers = egress._looked_up(
            lambda: socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM), self._deadline,
        )
        failed: Exception = OSError("the name has no address")
        for family, kind, protocol, _, address in answers:
            sock = socket.socket(family, kind, protocol)
            try:
                sock.settimeout(max(min(self._deadline.remaining(), QUIET_S), 0.001))
                sock.connect(address)
                self._deadline.watch(sock)
                self.sock = self._trusts.wrap_socket(sock, server_hostname=self.host)
                return
            except (OSError, egress.EgressRefused) as problem:
                sock.close()
                failed = problem
                if isinstance(problem, ssl.SSLError):
                    break
        raise failed


def _told_by(
    server: Server, method: str, path: str, most: int, within: float, body: bytes | None = None,
) -> tuple[int, bytearray]:
    """What *server* answers to one request: its status and its body, of which
    no more than one byte past *most* is read, in as much memory as it has
    bytes. All of it ends *within* seconds, whatever the server does. It follows
    no redirect and knows no proxy. Raises :class:`NoAnswer`."""
    deadline = egress.Deadline(within)
    connection = _Connection(server, deadline)
    try:
        headers = {"Authorization": f"Bearer {server.key}", "Content-Type": "application/json", "Connection": "close"}
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        told = bytearray()
        while len(told) <= most and (part := response.read1(min(most + 1 - len(told), _PIECE))):
            deadline.check()
            told += part
        deadline.check()
    except ssl.SSLCertVerificationError:
        raise NoAnswer(
            f"What answers at {server.name} is not the server this Curio knows: it shows another certificate."
        ) from None
    except (OSError, http.client.HTTPException, egress.EgressRefused) as problem:
        log.info("%s gave no answer: %s", server.name, type(problem).__name__)
        if isinstance(problem, http.client.HTTPException) and not isinstance(problem, OSError) and not deadline.passed:
            raise NoAnswer(_unreadable(server)) from None
        if within >= FAIR_S:
            _silent[server.name] = time.monotonic() + SILENT_S
        raise NoAnswer(
            f"{server.name} does not answer. Its runs go on without Curio. Run this node again later."
        ) from None
    finally:
        connection.close()
        deadline.stop()
    _silent.pop(server.name, None)
    return response.status, told
