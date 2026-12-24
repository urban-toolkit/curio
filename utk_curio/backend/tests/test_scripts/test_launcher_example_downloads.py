"""``curio.py start --with-examples`` downloads what the examples lack beside its servers
(``utk_curio/cli/example_downloads.py``).

What it downloads is ``test_packages/test_example_downloads.py``'s, and when
the launcher asks is ``test_launcher_start_order.py``'s. Here: it begins once
each server answers, on a thread that ends with the launcher; no test stack,
and no start that takes its environment as it is, downloads anything; and no
failure of it ends the start. The launcher's modules are imported inside each
test.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

SERVERS = [("0.0.0.0", "5002"), ("127.0.0.1", 2000)]


@pytest.fixture(autouse=True)
def _a_start_with_the_examples(monkeypatch):
    """The environment of a start with the examples that is no test rig's, as
    this suite's own is. The backend's code is loaded before, in that one."""
    from utk_curio.backend.app.packages import service  # noqa: F401

    monkeypatch.setenv("CURIO_SEED_EXAMPLES", "1")
    monkeypatch.delenv("CURIO_SKIP_DEP_INSTALL", raising=False)
    monkeypatch.delenv("CURIO_TESTING", raising=False)


def _start(monkeypatch, *, answers=lambda port: True, downloads=lambda say, warn: None):
    """``start_example_downloads(SERVERS)`` with its thread run in place:
    whether it began, each step it took, and each thread it made. *answers*
    says whether the server on a port ever answers, and *downloads* stands in
    for the downloads."""
    from utk_curio.backend.app.packages import service
    from utk_curio.cli import backend_group, example_downloads

    steps, threads = [], []

    def answered(_name, host, port, process):
        assert process is None
        steps.append((host, port))
        return answers(port)

    def download_for_examples(say, warn):
        steps.append("downloads")
        downloads(say, warn)

    def thread(target, args, name, daemon):
        threads.append((name, daemon))
        return SimpleNamespace(start=lambda: target(*args))

    monkeypatch.setattr(backend_group, "_answers", answered)
    monkeypatch.setattr(service, "download_for_examples", download_for_examples)
    monkeypatch.setattr(example_downloads, "threading", SimpleNamespace(Thread=thread))
    began = example_downloads.start_example_downloads(SERVERS)
    return began, steps, threads


def test_the_downloads_begin_once_each_server_answers_on_a_thread_of_their_own(monkeypatch):
    began, steps, threads = _start(monkeypatch)

    assert began is True
    assert steps == [("127.0.0.1", 5002), ("127.0.0.1", 2000), "downloads"]
    assert threads == [("example-downloads", True)], "a download must not keep the launcher from ending"


@pytest.mark.parametrize("name, word", [
    ("CURIO_SEED_EXAMPLES", "0"), ("CURIO_SKIP_DEP_INSTALL", "1"), ("CURIO_TESTING", "1"),
])
def test_a_start_that_does_without_them_downloads_nothing(monkeypatch, name, word):
    monkeypatch.setenv(name, word)

    assert _start(monkeypatch) == (False, [], [])


def test_nothing_is_downloaded_for_a_server_that_never_answers(monkeypatch):
    began, steps, _threads = _start(monkeypatch, answers=lambda port: port != 2000)

    assert began is True
    assert steps == [("127.0.0.1", 5002), ("127.0.0.1", 2000)]


def test_what_they_say_is_in_the_launchers_log_and_a_failure_is_a_warning_there(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)

    def downloads(say, warn):
        say("Downloading the weights of a model")
        warn("Curio could not download a file")
        raise RuntimeError("no such folder")

    began, steps, _threads = _start(monkeypatch, downloads=downloads)

    assert began is True and steps[-1] == "downloads"
    said = [(record.levelname, record.getMessage()) for record in caplog.records if "[Examples]" in record.getMessage()]
    assert said == [
        ("INFO", "[Examples] Downloading the weights of a model"),
        ("WARNING", "[Examples] Curio could not download a file"),
        ("WARNING", "[Examples] Could not download what the examples need ahead of their first run: no such folder"),
    ]


def test_a_server_is_waited_for_by_its_health_until_the_launcher_stops(monkeypatch):
    """The one whose process another part of the launcher watches."""
    from utk_curio.cli import backend_group

    asked = []

    class Answer:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def refuses_twice(url, timeout):
        asked.append(url)
        if len(asked) < 3:
            raise OSError("Connection refused")
        return Answer()

    flag = SimpleNamespace(is_set=lambda: False)
    monkeypatch.setattr(backend_group, "_OPENER", SimpleNamespace(open=refuses_twice))
    monkeypatch.setattr(backend_group, "shutdown_flag", flag)
    monkeypatch.setattr(backend_group, "time", SimpleNamespace(monotonic=lambda: 0.0, sleep=lambda seconds: None))

    assert backend_group._answers("", "127.0.0.1", 5002, None) is True
    assert asked == ["http://127.0.0.1:5002/health"] * 3

    flag.is_set = lambda: True
    assert backend_group._answers("", "127.0.0.1", 5002, None) is False
    assert len(asked) == 3
