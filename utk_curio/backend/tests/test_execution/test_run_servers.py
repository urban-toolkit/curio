"""What Curio asks a server about a setup's runs, what it takes for an answer, and
what it keeps of one (``execution/run_servers.py``, ``common/server_runs.py``,
``execution/server_runs_store.py``). The runs of nodes that ask are in
``test_runs/test_servers_runs.py``.

- Only the servers of ``--run-servers-file`` are looked up or called, each over
  TLS to its one certificate and under its name, past every redirect and proxy.
- Every ask ends in time, whatever the server does.
- An answer is data: one of another shape, or past a limit, is none, and a file
  counts only when its digest is the one that was named.
- What a server has is asked once for all the lookups that share their answers,
  and a lookup that gets none is a value no stored result has.

The server is the tests' own, on 127.0.0.1, and its model is made up
(``_support/run_server.py``).
"""

from __future__ import annotations

import copy
import errno
import hashlib
import json
import os
import socket
import threading
import time
import tracemalloc
from dataclasses import replace
from types import SimpleNamespace

import pytest

from utk_curio.backend import config
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.datasets.infrastructure import left_out_files
from utk_curio.backend.app.execution import run_servers, server_runs_store as store
from utk_curio.backend.app.runs import kept
from utk_curio.backend.tests._support.run_server import (
    RunServer,
    asked_by_this_curio,
    dripping,
    in_single_bytes,
    saying,
    silent,
)
from utk_curio.common import server_runs

LOADS = "    return curio_load_runs(input_0)\n"
DOCUMENT = {"hours": 3, "runs": [{"name": "root", "rain": 1}, {"name": "wet", "from": "root", "rain": 2}]}
SETUP = {"server": "localhost", "ensemble": DOCUMENT}
#: The stored output that holds the setup, by its name.
OUTPUT = "1700000000000_0123abcd"
MODEL = {"package": "example.model", "version": "2.0.0"}
ANA = run_servers.asked_by(SimpleNamespace(username="ana"), "a dataflow", "a node")

UNREADABLE = "localhost gave an answer that Curio cannot read."
NO_ANSWER = "localhost does not answer. Its runs go on without Curio. Run this node again later."


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    """The state folder of a Curio of this test's own."""
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))


@pytest.fixture()
def server(monkeypatch):
    with asked_by_this_curio(monkeypatch) as listens:
        yield listens


def _ask(**how) -> dict:
    return run_servers.ask(config.RUN_SERVERS["localhost"], DOCUMENT, **MODEL, **how)


def _bring(setup=None, *, code=LOADS, output=OUTPUT, **how) -> run_servers.Brought:
    return run_servers.bring(code, lambda _circle: (output, setup or SETUP), **MODEL, **how)


def _refused(call, *, within: float = 30.0) -> str:
    """Why *call* got no answer, in words. It must end *within* so many seconds:
    one that goes on fails the test, and holds no later one."""
    said: list = []

    def ends():
        try:
            call()
            said.append("an answer")
        except run_servers.NoAnswer as none:
            said.append(str(none))
        except BaseException as problem:  # noqa: BLE001 - the test's to show
            said.append(f"{type(problem).__name__}: {problem}")

    asking = threading.Thread(target=ends, daemon=True)
    asking.start()
    asking.join(within)
    assert said, f"still waiting for the server after {within} seconds"
    return said[0]


# ---------------------------------------------------------------------------
# What a node's code asks about
# ---------------------------------------------------------------------------

CALLS = {
    "an-input": ("return curio_load_runs(input_0)", [0]),
    "several": ("return [curio_load_runs(input_2), curio_load_runs(input_0), curio_load_runs(input_2)]", [0, 2]),
    "in-an-argument": ("return shown(curio_load_runs(input_0), domain=1)", [0]),
    "in-a-comment": ("# curio_load_runs(input_0)\nreturn 1", []),
    "in-a-text": ("return 'curio_load_runs(input_0)'", []),
    "another-name-of-it": ("setup = input_0\nreturn curio_load_runs(setup)", []),
    "a-part-of-it": ("return curio_load_runs(input_0['setup'])", []),
    "by-its-argument": ("return curio_load_runs(setup=input_0)", []),
    "two-arguments": ("return curio_load_runs(input_0, 1)", []),
    "none": ("return curio_load_runs()", []),
    "an-input-it-changed": ("input_0 = {}\nreturn curio_load_runs(input_0)", []),
    "a-function-of-its-own": ("def curio_load_runs(x): return x\nreturn curio_load_runs(input_0)", []),
    "no-python": ("return curio_load_runs(input_0", []),
    "too-long": ("return curio_load_runs(input_0)\n" + "#" * 200_000, []),
    "too-many": ("curio_load_runs(input_0)\n" * 21, []),
}


@pytest.mark.parametrize("indent", ["", "    "], ids=["as-written", "as-a-play-posts-it"])
@pytest.mark.parametrize("code, circles", CALLS.values(), ids=CALLS)
def test_the_circles_whose_setups_the_code_loads(code, circles, indent):
    assert run_servers.circles_in("\n".join(indent + line for line in code.split("\n"))) == circles


# ---------------------------------------------------------------------------
# What a server is asked
# ---------------------------------------------------------------------------

def test_a_lookup_names_nobody_and_who_sends_says_who_asks(server):
    _ask()
    _ask(asker=ANA(0))

    looks, sends = server.asked
    assert looks == {"protocol": 1, **MODEL, "document": DOCUMENT, "send": False}

    def word(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    assert sends == {**looks, "send": True,
                     "asker": {"name": "ana", "dataflow": word("a dataflow"), "node": word("a node:0")}}
    assert ANA(1)["node"] == word("a node:1")


def test_a_setup_a_server_cannot_take_is_told_in_words(server):
    large = {**DOCUMENT, "notes": "x" * server_runs.MOST_REQUEST}
    too_large = "The setup of the node above is too large for localhost."

    assert _bring({"server": "localhost", "ensemble": large}).refused == too_large and server.asked == []
    for status, body, said in (
        (413, b"", too_large),
        (401, b"", "localhost does not know this Curio: the key it is shown is not one of its own."),
        (422, {"refused": "These runs would leave\x07 <b>3.1 GB</b>."}, "These runs would leave <b>3.1 GB</b>."),
        (503, {"refused": "Not now."}, "Not now."),
        (422, {"refused": "x" * 4_500}, "x" * 4_500), (422, {"refused": "x" * 6_000}, "x" * 5_000),
        *((status, {"refused": "Not for people."}, UNREADABLE) for status in (400, 404, 500)),
        *((422, body, UNREADABLE) for body in (b"", b"[]", b"{}", {"refused": 7}, {"refused": "\x07"})),
    ):
        server.instead = saying(status, body)
        assert _bring().refused == said, (status, body)


@pytest.mark.parametrize("setup, said", [
    ({}, server_runs.NO_SERVER),
    ({"server": "", "ensemble": DOCUMENT}, server_runs.NO_SERVER),
    ({"server": " \n", "ensemble": DOCUMENT}, server_runs.NO_SERVER),
    ({"server": 7, "ensemble": DOCUMENT}, server_runs.NO_SERVER),
    ({"server": "localhost"}, "The node above names a server, and no runs to ask it for."),
    ({"server": "localhost", "ensemble": [1]}, "The node above names a server, and no runs to ask it for."),
], ids=["nothing", "an-empty-server", "a-blank-one", "a-number", "no-document", "a-list"])
def test_an_input_that_is_no_setup_stops_the_node_and_asks_nobody(server, setup, said):
    assert run_servers.bring(LOADS, lambda _circle: (OUTPUT, setup), **MODEL) == run_servers.Brought(refused=said)
    assert server.asked == []


def test_a_circle_nothing_is_wired_to_stops_the_node(server):
    assert _bring(output=None).refused == server_runs.NO_INPUT and server.asked == []


# ---------------------------------------------------------------------------
# Only named servers, each by its own certificate
# ---------------------------------------------------------------------------

ADDRESSES = [
    "other.example.test", "localhost:22", "localhost.", "x.localhost", "http://localhost", "https://localhost/runs",
    "someone@localhost", "127.0.0.1", "0.0.0.0", "[::1]", "169.254.169.254", "file:///etc/passwd", "localhost\x00",
    "//localhost", "localhost localhost",
]


@pytest.mark.parametrize("address", ADDRESSES)
def test_an_address_no_server_has_is_never_looked_up_or_called(server, monkeypatch, address):
    def never(*_args, **_how):
        raise AssertionError(f"{address!r} was looked up or called")

    monkeypatch.setattr(run_servers, "socket", SimpleNamespace(
        getaddrinfo=never, socket=never, create_connection=never, SOCK_STREAM=socket.SOCK_STREAM,
    ))

    refused = _bring({"server": address, "ensemble": DOCUMENT}).refused

    assert refused == (
        f"This Curio sends no runs to {address.replace(chr(0), '')}. "
        "Its administrator names the servers that it may use."
    )
    # Nor as a dataflow opens, whatever is written down of that input.
    assert store.noted(OUTPUT) is None
    _noted(server=address)
    assert len(_seen()) == 1 and server.asked == []


@pytest.mark.parametrize("address", ["localhost", " LocalHost ", "https://localhost/"])
def test_a_server_is_called_by_its_name_however_it_is_typed(server, address):
    [held] = _bring({"server": address, "ensemble": DOCUMENT}).handed.values()

    assert held["answer"]["server"] == address and len(server.asked) == 1


def test_a_server_that_shows_another_certificate_gets_no_request(server, monkeypatch):
    with RunServer() as another:
        monkeypatch.setattr(config, "RUN_SERVERS", {"localhost": replace(
            config.RUN_SERVERS["localhost"], port=another.port)})

        assert _bring().refused == (
            "What answers at localhost is not the server this Curio knows: it shows another certificate."
        )
        assert another.asked == [] and server.asked == []


def test_a_servers_certificate_is_taken_under_its_own_name_alone(monkeypatch):
    with asked_by_this_curio(monkeypatch, RunServer("runs.example.test")) as server:
        monkeypatch.setattr(config, "RUN_SERVERS", {"localhost": replace(
            config.RUN_SERVERS["runs.example.test"], name="localhost")})

        assert "it shows another certificate" in _bring().refused
        assert server.asked == []


def test_a_redirect_is_not_followed(server):
    with RunServer() as elsewhere:
        for status in (301, 302, 303, 307, 308):
            server.instead = saying(status, Location=f"https://localhost:{elsewhere.port}/runs")
            assert _bring().refused == UNREADABLE
        assert elsewhere.asked == []


def test_a_proxy_of_the_environment_is_not_asked(server, monkeypatch):
    with RunServer() as proxy:
        for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.port}")
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)

        assert _ask()["runs"] and proxy.asked == []


# ---------------------------------------------------------------------------
# Every ask ends in time
# ---------------------------------------------------------------------------

def _says_nothing(server, _monkeypatch):
    server.instead = silent


def _drips_its_answer(server, _monkeypatch):
    server.instead = dripping(0.5)


def _drips_its_first_line(server, _monkeypatch):
    server.instead = dripping(0.5, body=False)


def _shakes_no_hands(server, _monkeypatch):
    server.shakes_hands = False


def _has_a_name_that_hangs(server, monkeypatch):
    lookup = socket.getaddrinfo

    def hangs(*args, **how):
        server.over.wait()
        return lookup(*args, **how)

    monkeypatch.setattr(run_servers, "socket", SimpleNamespace(
        getaddrinfo=hangs, socket=socket.socket, SOCK_STREAM=socket.SOCK_STREAM,
    ))


@pytest.mark.parametrize("does", [
    _says_nothing, _drips_its_answer, _drips_its_first_line, _shakes_no_hands, _has_a_name_that_hangs,
], ids=lambda does: does.__name__.strip("_"))
def test_an_ask_ends_at_its_deadline_whatever_the_server_does(server, monkeypatch, does):
    does(server, monkeypatch)

    started = time.monotonic()
    assert _refused(lambda: _ask(within=2.0)) == NO_ANSWER

    assert 1.5 < time.monotonic() - started < 12


def test_a_file_that_drips_ends_with_the_downloads_time(server, monkeypatch):
    _started(server, hours=1)
    answer = _ask()
    monkeypatch.setattr(run_servers, "ask", lambda *_args, **_how: answer)
    monkeypatch.setattr(run_servers, "DOWNLOADS_S", 2.0)
    server.instead = dripping(0.5)

    assert _refused(lambda: _says(_bring())) == NO_ANSWER


def test_a_body_that_comes_byte_by_byte_takes_as_much_memory_as_it_has_bytes(server):
    """A server sets how its answer is cut, and four files of a run come at once."""
    body = b"0123456789abcdef" * 12_500
    server.instead = in_single_bytes(body)

    tracemalloc.start()
    try:
        status, told = run_servers._told_by(config.RUN_SERVERS["localhost"], "GET", "/files/any", len(body), 120)
        _now, most = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert (status, bytes(told)) == (200, body)
    assert most < 15 * len(body), f"{len(body):,} bytes took {most:,}"


def _says(brought: run_servers.Brought) -> None:
    raise run_servers.NoAnswer(brought.refused)


def test_a_server_that_is_not_there(server):
    server.close()

    assert _refused(_ask) == NO_ANSWER


# ---------------------------------------------------------------------------
# What is an answer
# ---------------------------------------------------------------------------

def _run(**words) -> dict:
    return {"name": "root", "from": None, "id": "0" * 16, "state": "running", "new": False, "step": "model", "hours": 3,
            "done": 1, "left_s": 60, "says": None, "files": [_file()], **words}


def _file(**words) -> dict:
    return {"name": "d01/00.txt", "sha256": "ab" * 32, "size": 10, **words}


def _answer(*runs, **words) -> dict:
    return {"protocol": 1, "version": "1.0.0", "runs": list(runs) or [_run()], **words}


def _with_files(*files) -> dict:
    return _answer(_run(files=list(files)))


def _files(count: int, size: int) -> list[dict]:
    return [_file(name=f"{n}.txt", sha256=f"{n:064x}", size=size) for n in range(count)]


#: Answers Curio does not take.
NO_ANSWERS = {
    "no-object": [], "null": None, "a-text": "runs", "no-runs": {"protocol": 1}, "runs-by-name": _answer(runs={}),
    "another-protocol": _answer(protocol=2), "no-protocol": {"runs": []},
    "41-runs": _answer(*(_run(id=f"{n:016x}", files=[]) for n in range(41))),
    "a-run-that-is-none": _answer(7), "no-id": _answer({"name": "root", "state": "done"}),
    "a-short-id": _answer(_run(id="0" * 15)), "an-id-that-climbs": _answer(_run(id="../../etc/passwd")),
    "an-id-and-a-line": _answer(_run(id="0" * 16 + "\n")), "an-id-in-capitals": _answer(_run(id="A" * 16)),
    "another-state": _answer(_run(state="asleep")), "a-state-that-is-a-list": _answer(_run(state=["done"])),
    "no-name": _answer({"id": "0" * 16, "state": "done"}), "a-name-that-is-none": _answer(_run(name=None)),
    "says-a-list": _answer(_run(says=["<b>"])), "a-step-that-is-a-number": _answer(_run(step=1)),
    "hours-in-words": _answer(_run(hours="3")), "done-is-true": _answer(_run(done=True)),
    "fewer-than-no-hours": _answer(_run(done=-1)), "more-than-any-number": _answer(_run(left_s=1e300)),
    "new-in-words": _answer(_run(new="yes")), "a-version-that-is-a-number": _answer(version=1),
    "files-by-name": _answer(_run(files={})), "a-file-that-is-a-text": _with_files("d01/00.txt"),
    **{f"a-file-called-{name!r}": _with_files(_file(name=name)) for name in (
        "../up.txt", "d01/../../up.txt", "/etc/passwd", "d01//00.txt", "d01/", "", ".hidden", "d01/.hidden", "a\\b.txt",
        "C:/a.txt", "a/b/c/d/e.txt", "a b.txt", "a\x00.txt", "a.txt\n", "x" * 201, None, 7,
    )},
    "a-name-twice": _with_files(_file(), _file(sha256="cd" * 32)),
    "a-name-in-two-cases": _with_files(_file(name="a.txt"), _file(name="A.txt", sha256="cd" * 32)),
    "a-file-that-is-a-folder-too": _with_files(_file(name="d01"), _file(name="D01/00.txt", sha256="cd" * 32)),
    "a-short-digest": _with_files(_file(sha256="ab" * 31)), "a-digest-that-climbs": _with_files(_file(sha256="../" * 21 + "a")),
    "a-digest-in-capitals": _with_files(_file(sha256="AB" * 32)), "no-size": _with_files({"name": "a", "sha256": "ab" * 32}),
    "an-empty-file": _with_files(_file(size=0)), "a-size-in-words": _with_files(_file(size="10")),
    "a-file-of-33-MiB": _with_files(_file(size=33 * 1024 ** 2)),
    "one-digest-of-two-sizes": _with_files(_file(), _file(name="b.txt", size=11)),
    "20,001-files": _answer(_run(files=_files(20_001, 1))),
    "more-than-2-GiB": _answer(_run(files=_files(65, 32 * 1024 ** 2))),
    "one-run-with-two-lists-of-files": _answer(_run(), _run(name="again", files=[])),
}


@pytest.mark.parametrize("answer", NO_ANSWERS.values(), ids=NO_ANSWERS)
def test_an_answer_of_another_shape_is_none(answer):
    with pytest.raises(server_runs.Unreadable):
        server_runs.checked(copy.deepcopy(answer))


@pytest.mark.parametrize("body", [
    b"", b"<html>", b"\xff\xfe", b"[" * 200_000 + b"]" * 200_000, b'{"protocol": 1, "runs": []}' + b" " * 4 * 1024 ** 2,
    json.dumps(NO_ANSWERS["a-file-called-'../up.txt'"]).encode(),
], ids=["nothing", "a-page", "no-text", "nested-deep", "over-4-MiB", "a-path-that-climbs"])
def test_what_a_server_sends_in_place_of_an_answer_stops_the_node(server, body):
    server.instead = saying(200, body)

    assert _bring() == run_servers.Brought(refused=UNREADABLE)


def test_an_answer_within_every_limit_is_taken():
    whole = _answer(*(_run(id=f"{n:016x}", files=[]) for n in range(39)), _run(id="f" * 16, files=_files(20_000, 100_000)))

    assert server_runs.checked(whole)["runs"][39] == whole["runs"][39]


def test_what_an_answer_says_is_text_and_only_what_curio_knows_is_kept():
    """Markup stays the letters it is made of, control characters go, and a text
    is cut at its limit."""
    said = "<img src=x onerror=alert(1)>\x1b[2J\x00\r\n\tThe last lines:\n" + "x" * 3_000
    run = _run(says=said, step="a\x07step", name="ro\x00ot", secret="kept out")
    run.pop("new")

    told = server_runs.checked(_answer(run, run_by="nobody"))

    assert sorted(told) == ["protocol", "runs", "version"]
    [kept_of_it] = told["runs"]
    assert "secret" not in kept_of_it and kept_of_it["new"] is False
    assert (kept_of_it["step"], kept_of_it["name"]) == ("astep", "root")
    clean = "<img src=x onerror=alert(1)>[2J\n\tThe last lines:\n"
    assert kept_of_it["says"] == clean + "x" * (2_000 - len(clean))


# ---------------------------------------------------------------------------
# The files of an answer
# ---------------------------------------------------------------------------

def _started(server, *, hours: int) -> None:
    """Have the server run the document's runs, each with so many hours so far."""
    _ask(asker=ANA(0))
    server.start()
    server.compute(hours)
    server.asked.clear()


def _here() -> list[str]:
    return sorted(path.name for path in (server_runs.root() / "files").rglob("*") if path.is_file())


def test_each_file_comes_once_whole_and_under_its_digest(server):
    _started(server, hours=2)

    first = _bring()
    again = _bring()
    server.compute(3)
    more = _bring()

    assert [len(files) for [held] in map(dict.values, (first.handed, again.handed, more.handed))
            for files in held["files"].values()] == [2, 2, 2, 2, 3, 3]
    assert first.handed == again.handed and first.stamps == again.stamps != more.stamps
    assert len(server.sent) == len(set(server.sent)) == 6 and sorted(server.sent) == _here()
    for sha256 in _here():
        assert hashlib.sha256(server_runs.file_at(sha256).read_bytes()).hexdigest() == sha256


def test_what_is_handed_on_is_the_answer_with_the_address_as_it_was_typed(server):
    _started(server, hours=1)

    brought = _bring({"server": " LocalHost/", "ensemble": DOCUMENT})

    [(digest, held)] = brought.handed.items()
    answer = server.answer({"document": DOCUMENT, "send": False})
    assert digest == server_runs.digest(" LocalHost/", DOCUMENT)
    assert held == {
        "answer": {**answer, "server": " LocalHost/"}, "document": DOCUMENT,
        "files": {run["id"]: {file["name"]: file["sha256"] for file in run["files"]} for run in answer["runs"]},
    }
    assert brought.stamps == {f"runs:{digest}": run_servers.stamp(server_runs.checked(answer))}


@pytest.mark.parametrize("instead", [saying(200, b"another"), saying(200, b""), saying(404), saying(302, Location="/")],
                         ids=["another", "nothing", "not-there", "a-redirect"])
def test_a_file_that_does_not_fit_its_digest_is_not_kept(server, monkeypatch, instead):
    _started(server, hours=1)
    answer = _ask()
    monkeypatch.setattr(run_servers, "ask", lambda *_args, **_how: answer)
    server.instead = instead

    assert _bring().refused == "localhost did not give a file that it named. Run this node again."
    assert _here() == []


def test_a_file_that_cannot_be_written_says_so_in_the_systems_words_and_leaves_nothing(server, monkeypatch):
    def full(_fd):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), "/srv/curio/.curio/server-runs")

    _started(server, hours=1)
    monkeypatch.setattr(os, "fsync", full)

    assert _bring().refused == "Curio could not keep a file of localhost (No space left on device). Run this node again."
    assert _here() == []


class _GivesTwoFiles(RunServer):
    """Each file after the second takes until the server stops."""

    def __init__(self) -> None:
        super().__init__()
        self._may = threading.Semaphore(2)

    def file(self, sha256):
        given = super().file(sha256)
        while not self._may.acquire(blocking=False) and not self.over.wait(0.05):
            pass
        return given


def test_a_run_that_is_stopped_between_two_files_ends_and_asks_for_no_other(monkeypatch):
    with asked_by_this_curio(monkeypatch, _GivesTwoFiles()) as server:
        _started(server, hours=3)
        asked = []

        def stopped() -> bool:
            asked.append(True)
            return len(asked) == 3

        assert _bring(stopped=stopped) == run_servers.Brought()

        # The two that came, and those that were under way.
        assert len(asked) == 3 and 2 <= len(server.sent) <= 2 + run_servers.ABREAST
        assert len(_here()) == 2


def test_a_node_says_how_many_files_are_here(server):
    _started(server, hours=3)
    said = []

    with left_out_files.reporting(lambda progress: said.append(progress and progress.message)), \
         left_out_files.downloading():
        _bring()

    assert said == [*(f"Getting {count} of 6 files from localhost" for count in range(6)), None]


def test_what_is_new_is_handed_on_and_said_once(server):
    def told() -> list:
        [held] = _bring(asker=ANA).handed.values()
        return [(run["name"], run["state"], run["new"]) for run in held["answer"]["runs"]]

    assert told() == [("root", "on hold", True), ("wet", "on hold", True)]
    assert told() == [("root", "on hold", False), ("wet", "on hold", False)]


def test_two_setups_of_one_node_are_two_askers_who_drop_no_run_of_each_other(server):
    """A server forgets a run on hold that its asker's last request does not
    name, so a node that asks twice has to be two."""
    other = {"hours": 2, "runs": [{"name": "root", "rain": 7}]}
    code = "    return [curio_load_runs(input_0), curio_load_runs(input_1)]\n"

    def both() -> run_servers.Brought:
        return run_servers.bring(
            code, lambda circle: (f"{OUTPUT[:-1]}{circle}", {"server": "localhost", "ensemble": [DOCUMENT, other][circle]}),
            **MODEL, asker=ANA)

    for _run_of_the_node in range(2):
        assert len(both().handed) == 2
        assert server.has(DOCUMENT) == {"root": "on hold", "wet": "on hold"}
        assert server.has(other) == {"root": "on hold"}


# ---------------------------------------------------------------------------
# What a stored result is told by
# ---------------------------------------------------------------------------

def _noted(document=None, output=OUTPUT, server="localhost") -> None:
    store.note(output, {"server": server, "ensemble": document or DOCUMENT, **MODEL})


def _seen(found=None, *, code=LOADS, output=OUTPUT, sends=False, within=20.0) -> dict:
    return run_servers.seen(code, {"path": output, "dataType": "dict"}, (0,), {} if found is None else found,
                            sends=sends, within=within)


@pytest.mark.parametrize("words, same", [
    ({"left_s": 5}, True), ({"new": True}, True),
    ({"state": "done"}, False), ({"done": 2}, False), ({"step": "reading"}, False), ({"says": "It failed."}, False),
    ({"files": []}, False), ({"id": "1" * 16}, False), ({"name": "wet"}, False),
], ids=lambda value: next(iter(value)) if isinstance(value, dict) else "")
def test_a_result_is_told_by_what_the_runs_are_and_not_by_what_is_left(words, same):
    before, after = (server_runs.checked(_answer(_run(**more))) for more in ({}, words))

    assert (run_servers.stamp(before) == run_servers.stamp(after)) is same


def test_why_a_run_was_not_taken_tells_nothing_since_a_lookup_does_not_hear_it():
    taken, asked = (server_runs.checked(_answer(_run(state="unknown", files=[], says=says)))
                    for says in ("You have 20 runs waiting.", None))

    assert run_servers.stamp(taken) == run_servers.stamp(asked)


def test_a_lookup_finds_what_a_run_was_given_until_the_server_has_more(server):
    _started(server, hours=1)
    brought = _bring()

    assert _seen() == brought.stamps
    server.compute(2)
    assert _seen().keys() == brought.stamps.keys() and _seen() != brought.stamps


def test_who_gets_no_answer_about_a_setup_leaves_what_another_node_is_looked_up_by(server):
    """Somebody else's node, or a second one of the same dataflow, asks about the
    same input with a package that the server does not go by."""
    _started(server, hours=1)
    brought = _bring()

    server.instead = saying(422, {"refused": "This server runs example.model alone."})
    for other in ({"package": "", "version": ""}, {"package": "example.other", "version": "1.0.0"}):
        refused = run_servers.bring(LOADS, lambda _circle: (OUTPUT, SETUP), **other)
        assert refused.refused == "This server runs example.model alone."
    server.instead = None

    assert store.noted(OUTPUT) == {**SETUP, **MODEL} and _seen() == brought.stamps


def test_each_input_that_brings_the_same_setup_is_written_down(server):
    first, second = OUTPUT, "1700000000001_0123abcd"
    code = "    return [curio_load_runs(input_0), curio_load_runs(input_1)]\n"

    brought = run_servers.bring(code, lambda circle: ([first, second][circle], SETUP), **MODEL)

    assert len(brought.handed) == len(server.asked) == 1
    assert store.noted(first) == store.noted(second) == {**SETUP, **MODEL}


def test_an_input_nobody_asked_about_is_like_no_other(server):
    first, second = _seen(), _seen()

    assert list(first) == list(second) == ["runs:input_0"] and first != second and server.asked == []


def test_the_lookups_that_share_their_answers_ask_once_and_an_ask_that_sends_asks_anew(server):
    _started(server, hours=1)
    found: dict = {}
    _noted()
    _noted(output="1700000000001_0123abcd")

    shared = _seen(found)
    server.compute(2)
    assert _seen(found, output="1700000000001_0123abcd") == shared and len(server.asked) == 1

    sent = _bring(asker=ANA)
    assert [asked["send"] for asked in server.asked] == [False, True] and sent.stamps != shared
    assert _seen(found) == shared, "a lookup took the answer of a run that sent"


def test_a_lookup_for_who_may_send_finds_nothing_while_a_run_is_not_there(server):
    _noted()

    assert _seen() == _seen(), "a run that is not there is out of date for who cannot send it"
    assert _seen(sends=True) != _seen(sends=True)
    _started(server, hours=1)
    assert _seen(sends=True) == _seen()


def test_a_lookup_never_raises(server, monkeypatch, caplog):
    _noted()
    monkeypatch.setattr(run_servers, "ask", lambda *_args, **_how: 1 / 0)

    first, second = _seen(), _seen()

    assert list(first) == ["runs"] and first != second
    assert "could not tell what the servers of a node have" in caplog.text
    (server_runs.root() / "asked" / f"{OUTPUT}.json").write_text("{", encoding="utf-8")
    assert list(_seen()) == ["runs"]


class _Untouched:
    """Nothing may be asked of this."""

    def __getattribute__(self, name):
        raise AssertionError(f"{name} was asked for")


def test_code_without_the_call_costs_one_search_of_a_text(monkeypatch):
    nothing = _Untouched()
    for name in ("tile_calls", "run_tiles", "server_runs_store", "config"):
        monkeypatch.setattr(run_servers, name, nothing)

    assert run_servers.seen("return input_0", nothing, nothing, nothing, sends=True, within=0) == {}
    assert run_servers.seen(None, nothing, nothing, nothing, sends=True, within=0) == {}


def test_a_hundred_lookups_of_a_server_that_says_nothing_take_two_seconds(server):
    """All those of one open together, and none of the next open's for a while."""
    outputs = [f"17000000000{n:02d}_0123abcd" for n in range(100)]
    for hours, output in enumerate(outputs, 1):
        _noted({**DOCUMENT, "hours": hours}, output)
    server.instead = silent

    def opens() -> float:
        started, found = time.monotonic(), {}
        values = [_seen(found, output=output, within=run_servers.OPEN_S) for output in outputs]
        assert all(len(value) == 1 for value in values)
        return time.monotonic() - started

    assert run_servers.OPEN_S == 2 <= opens() + 0.1 < 6
    assert opens() < 1, "a server that gave no answer was asked again at once"

    server.instead = None
    _ask()
    assert _seen(within=run_servers.OPEN_S) == _seen(), "a server that answers again was not asked"


def _nested(deep: int) -> dict:
    """A document of few bytes that nests *deep* levels."""
    document: dict = {}
    for _ in range(deep):
        document = {"a": document, "b": [1, 2, 3]}
    return {**DOCUMENT, "nested": document}


def test_a_note_has_no_more_bytes_than_the_setup_it_is_of():
    """Somebody's node can nest a setup as it likes, and every lookup reads it."""
    document = _nested(800)
    _noted(document)

    written = server_runs.root() / "asked" / f"{OUTPUT}.json"
    assert written.stat().st_size < len(json.dumps(document)) + 200
    assert store.noted(OUTPUT)["ensemble"] == document


def test_the_time_of_an_open_covers_the_notes_that_its_lookups_read(server, monkeypatch):
    """Each of its nodes has a note of its own, which takes a while, and a server
    this Curio does not ask."""
    outputs = [f"17000000000{n:02d}_0123abcd" for n in range(40)]
    for output in outputs:
        _noted(output=output, server="other.example.test")
    noted, read, found = store.noted, [], {}

    def slowly(name):
        read.append(name)
        time.sleep(0.2)
        return noted(name)

    monkeypatch.setattr(store, "noted", slowly)
    values = [_seen(found, output=output, within=1.0) for output in outputs]

    assert all(len(value) == 1 for value in values) and len({next(iter(value.values())) for value in values}) == 40
    assert 1 <= len(read) <= 6, f"{len(read)} notes were read in a second of 0.2 seconds each"


def test_a_node_on_an_input_that_was_looked_up_needs_no_more_time(server):
    """What is found already tells of it, whatever the other nodes of the open took."""
    _started(server, hours=1)
    brought, found = _bring(), {}
    assert _seen(found, within=2.0) == brought.stamps
    _noted(output="1700000000001_0123abcd", server="other.example.test")

    found[run_servers._TOOK] = 2.0

    assert _seen(found, within=2.0) == brought.stamps and len(server.asked) == 2
    other = _seen(found, output="1700000000001_0123abcd", within=2.0)
    assert list(other) == ["runs"], "a note was read after the time of the open"


def test_an_open_that_ran_out_of_time_says_nothing_of_the_server(server):
    """Its last lookup had no time for any answer. The next one asks."""
    _noted()
    server.instead = silent
    assert _seen(within=0.05) != _seen(within=0.05) and run_servers._silent == {}
    server.instead = None

    assert _seen(within=run_servers.OPEN_S) == _seen()


def test_a_lookup_that_finds_no_place_goes_without_an_answer(server):
    _noted()
    places = [run_servers._LOOKUPS.acquire(blocking=False) for _ in range(8)]
    try:
        assert places == [True] * 8 and _seen() != _seen() and server.asked == []
    finally:
        for _ in places:
            run_servers._LOOKUPS.release()
    assert _seen() == _seen()


# ---------------------------------------------------------------------------
# What is kept
# ---------------------------------------------------------------------------

DAY = 24 * 60 * 60


def _kept_file(number: int, *, ago: float, size: int = 100) -> str:
    """A file no run read for *ago* seconds: its digest."""
    data = str(number).encode().ljust(size, b"x")
    sha256 = hashlib.sha256(data).hexdigest()
    store.keep(sha256, data)
    then = time.time() - ago
    os.utime(server_runs.file_at(sha256), (then, then))
    return sha256


def test_the_sweep_removes_the_files_no_run_read_for_the_days_of_a_result():
    gone, stays, read_again = (_kept_file(n, ago=ago * DAY) for n, ago in enumerate((8, 6, 8)))
    assert store.use(read_again, 100) and not store.use(read_again, 99)

    assert store.sweep(lambda: 1 / 0) == 1, "with no note, the outputs there are were asked for"

    assert _here() == sorted([stays, read_again]) and kept.KEPT_DAYS == 7 and not store.use(gone, 100)


def test_a_file_that_a_run_asks_for_as_the_sweep_goes_stays(monkeypatch):
    """The sweep looks at all of them first, which takes a while."""
    older, newer = (_kept_file(n, ago=ago * DAY) for n, ago in enumerate((9, 8)))
    remove = store._removed

    def asked_for_meanwhile(path, *how):
        if path.name == older:
            assert store.use(newer, 100)
        return remove(path, *how)

    monkeypatch.setattr(store, "_removed", asked_for_meanwhile)

    assert store.sweep(list) == 1 and _here() == [newer]


def _held() -> int:
    return sum(path.stat().st_size for path in (server_runs.root() / "files").rglob("*") if path.is_file())


def _bytes_of(answer: dict) -> int:
    return sum(file["size"] for run in answer["runs"] for file in run["files"])


def _nothing_is_under_way() -> None:
    """Every run has given its room back, which one that failed does once no file of it is still written."""
    ends = time.monotonic() + 20
    while True:
        with store._COMING.held() as coming:
            if not coming:
                return
        assert time.monotonic() < ends, "the room of a run that ended is still taken"
        time.sleep(0.05)


NO_ROOM = (
    "Curio has no room for the files of these runs: it keeps at most 0 GiB of such files, and others are in use now. Run "
    "this node again later."
)


def test_what_comes_makes_room_of_the_files_unread_the_longest_or_does_not_come(server, monkeypatch):
    _started(server, hours=2)
    old, older, just_now = (_kept_file(n, ago=ago) for n, ago in enumerate((2 * DAY, 3 * DAY, 60)))
    monkeypatch.setattr(store, "MOST_HELD", _bytes_of(_ask()) + 200)

    assert len(_bring().handed) == 1

    assert older not in _here() and {old, just_now} < set(_here()) and _held() == store.MOST_HELD
    _nothing_is_under_way()
    # A third hour has no room beside what was read in the last one, and no file of it is asked for.
    server.compute(3)
    monkeypatch.setattr(store, "MOST_HELD", _held() - 100)
    sent = list(server.sent)
    assert _bring().refused == NO_ROOM
    assert server.sent == sent and just_now in _here() and _held() <= store.MOST_HELD
    _nothing_is_under_way()


class _GivesWhenTold(RunServer):
    """Gives its files once the test says so."""

    def __init__(self) -> None:
        super().__init__()
        self.begun, self.may = threading.Event(), threading.Event()

    def file(self, sha256):
        self.begun.set()
        while not self.may.wait(0.05) and not self.over.is_set():
            pass
        return super().file(sha256)


def test_the_room_of_files_under_way_is_no_other_runs(monkeypatch):
    other = {"server": "localhost", "ensemble": {"hours": 3, "runs": [{"name": "root", "rain": 7}]}}
    with asked_by_this_curio(monkeypatch, _GivesWhenTold()) as server:
        run_servers.ask(config.RUN_SERVERS["localhost"], other["ensemble"], **MODEL, asker=ANA(1))
        _started(server, hours=1)
        monkeypatch.setattr(store, "MOST_HELD", _bytes_of(_ask()) + 10)
        first: list = []
        bringing = threading.Thread(target=lambda: first.append(_bring()), daemon=True)
        bringing.start()
        assert server.begun.wait(30), "no file was asked for"

        assert _here() == [] and _bring(other).refused == NO_ROOM

        server.may.set()
        bringing.join(30)
        assert len(first[0].handed) == 1 and len(_here()) == 2 and _held() <= store.MOST_HELD
        for sha256 in _here():
            os.utime(server_runs.file_at(sha256), (time.time() - DAY,) * 2)
        assert len(_bring(other).handed) == 1 and _held() <= store.MOST_HELD


def test_a_run_that_fails_gives_its_room_back(server, monkeypatch):
    _started(server, hours=1)
    answer, ask = _ask(), run_servers.ask
    monkeypatch.setattr(store, "MOST_HELD", _bytes_of(answer) + 10)
    monkeypatch.setattr(run_servers, "ask", lambda *_args, **_how: answer)
    server.instead = saying(200, b"another")
    assert "did not give a file that it named" in _bring().refused

    _nothing_is_under_way()

    server.instead = None
    monkeypatch.setattr(run_servers, "ask", ask)
    assert len(_bring().handed) == 1


def test_past_the_most_it_holds_the_files_unread_the_longest_go_and_none_of_the_last_hour(monkeypatch):
    oldest, older, newer, just_now = (_kept_file(n, ago=ago) for n, ago in enumerate((3 * DAY, 2 * DAY, DAY, 60)))
    monkeypatch.setattr(store, "MOST_HELD", 250)

    store.sweep(list)
    assert _here() == sorted([newer, just_now])

    monkeypatch.setattr(store, "MOST_HELD", 10)
    store.sweep(list)
    assert _here() == [just_now] and not {oldest, older} & set(_here())


def test_what_a_write_left_behind_goes_after_an_hour():
    sha256 = _kept_file(1, ago=0)
    folder = server_runs.file_at(sha256).parent
    for name, ago in ((".a.part", 2 * 60 * 60), (".b.part", 60)):
        (folder / name).write_bytes(b"half")
        os.utime(folder / name, (time.time() - ago,) * 2)

    store.sweep(list)

    assert sorted(path.name for path in folder.iterdir()) == sorted([".b.part", sha256])


def test_a_note_goes_once_no_output_has_its_name():
    outputs = [f"170000000000{n}_0123abcd" for n in range(3)]
    for output in outputs:
        _noted(output=output)
    for output in outputs[:2]:
        os.utime(server_runs.root() / "asked" / f"{output}.json", (time.time() - 2 * 60 * 60,) * 2)

    assert store.sweep(lambda: {outputs[0]}) == 1

    assert [store.noted(output) is not None for output in outputs] == [True, False, True]


def test_only_an_outputs_name_names_a_note():
    for name in ("../../users/1/connection-keys", "art-1", "", None, 7):
        store.note(name, {"server": "localhost"})
        assert store.noted(name) is None
    assert not (server_runs.root() / "asked").exists()


def test_the_store_is_closed_to_all_but_the_servers_and_its_files_are_not(server):
    """A run reads a file through a name of its own, by its account's rights."""
    _started(server, hours=1)
    _bring()

    assert (server_runs.root().stat().st_mode & 0o777) == 0o700
    assert {server_runs.file_at(sha256).stat().st_mode & 0o777 for sha256 in _here()} == {0o644}
    [note] = (server_runs.root() / "asked").iterdir()
    assert note.stat().st_mode & 0o777 == 0o600


def test_no_text_that_leaves_the_server_holds_the_key(server):
    assert sink_keys.scrub({"said": f"Bearer {server.key}"}) == {"said": "Bearer «redacted:run-server-key»"}
    assert server.key not in repr(config.RUN_SERVERS)
