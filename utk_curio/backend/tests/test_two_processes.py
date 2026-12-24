"""What the two-process helper (``_support/two_processes.py``) says of a child
that does not end: where it stood, which is all that a run on CI leaves to tell
why."""
from __future__ import annotations

import threading

from utk_curio.backend.tests._support import two_processes


def test_a_child_that_does_not_end_is_killed_and_says_where_it_stood(monkeypatch):
    monkeypatch.setattr(two_processes, "PATIENCE_S", 1.0)

    def waits_for_good():
        threading.Event().wait()

    failed = two_processes.in_another_process(waits_for_good)

    assert failed.startswith("the child did not end within 1 s and was killed. It stood at:\n  File "), failed
    assert "in waits_for_good\n" in failed
