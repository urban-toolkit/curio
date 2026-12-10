"""The answer of a read beside the file it made, as the backend gets it.

The sandbox's ``/read`` sends the answer of a read that made a file as JSON
in one header line, ``X-Curio-Read``, beside the file, and http.client, the
backend's reader of it, reads a line of at most 65,536 bytes. An answer
longer than that line holds beside the header's name broke off on its way,
and the backend said the sandbox could not be reached. Here an answer that
fills the line is answered, and one a byte longer
(``reads.MAX_ANSWER_BESIDE_A_FILE``) is refused in words, 400
``too-large``, over the sandbox's own HTTP as in the backend's process
with isolation off.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import threading

import pytest

#: A kind of read of this test's own: it writes a file of four bytes and
#: answers ``{"pad": "x..."}``, whose JSON takes the bytes its options ask for.
KIND = "test.answer"
#: The most bytes of an answer one header line holds beside ``X-Curio-Read: ``.
FILLS_THE_LINE = 65_520


def _answer(_values, options, folder):
    with open(os.path.join(folder, "made.txt"), "w", encoding="utf-8") as handle:
        handle.write("made")
    pad = options["length"] - len(json.dumps({"pad": ""}))
    return {"pad": "x" * pad}, [("made.txt", "text/plain")]


@pytest.fixture
def a_kind_of_this_tests_own(workspace, monkeypatch):
    """The sandbox makes :data:`KIND` for the backend, in its own process."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import kinds

    monkeypatch.setitem(kinds.KINDS, KIND, _answer)
    monkeypatch.setattr(api, "BACKEND_READS", api.BACKEND_READS | {KIND})
    monkeypatch.setattr(api, "_isolation_state", False)
    return workspace


@contextlib.contextmanager
def _asked(how, monkeypatch):
    """The backend's reads, made as *how* says: ``over-http``, by the
    sandbox's ``/read`` over its own HTTP; ``in-this-process``, with
    isolation off."""
    if how == "in-this-process":
        monkeypatch.setenv("CURIO_ISOLATION", "off")
        yield
        return
    from werkzeug.serving import make_server

    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.app import api

    server = make_server("127.0.0.1", 0, api.app, threaded=True)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    monkeypatch.setattr(sandbox_client, "api_address", "http://127.0.0.1")
    monkeypatch.setattr(sandbox_client, "api_port", server.server_port)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    try:
        yield
    finally:
        server.shutdown()
        serving.join(timeout=30)


def test_an_answer_beside_a_file_takes_at_most_what_one_header_line_holds():
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api

    assert http.client._MAXLINE == 65_536
    assert reads.MAX_ANSWER_BESIDE_A_FILE == 65_536 - len(f"{api.READ_ANSWER_HEADER}: \r\n") == FILLS_THE_LINE


@pytest.mark.parametrize("how", ["over-http", "in-this-process"])
def test_an_answer_that_fills_its_header_line_is_answered(a_kind_of_this_tests_own, monkeypatch, how):
    from utk_curio.backend.app import reads as backend_reads

    into = a_kind_of_this_tests_own / "made.txt"
    with _asked(how, monkeypatch):
        answer = backend_reads.read(KIND, [], {"length": FILLS_THE_LINE}, into=into, account=None)

    assert len(json.dumps(answer)) == FILLS_THE_LINE
    assert into.read_text(encoding="utf-8") == "made"


@pytest.mark.parametrize("how", ["over-http", "in-this-process"])
def test_an_answer_past_its_header_line_is_refused_in_words(a_kind_of_this_tests_own, monkeypatch, how):
    from utk_curio.backend.app import reads as backend_reads
    from utk_curio.sandbox.reads import ReadRefused

    into = a_kind_of_this_tests_own / "made.txt"
    with _asked(how, monkeypatch), pytest.raises(ReadRefused) as refused:
        backend_reads.read(KIND, [], {"length": FILLS_THE_LINE + 1}, into=into, account=None)

    assert (refused.value.status, refused.value.code, str(refused.value)) == (
        400, "too-large",
        "This read's answer takes more than 65,520 bytes, more than the sandbox sends beside the file it made.",
    )
    assert not into.exists()
