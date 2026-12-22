"""What a stop of a run does on a thread of its own (``execution/run_stop.py``),
waited for.
"""
from __future__ import annotations

import threading

#: The longest a stop takes to tell the sandbox, asked again each time it
#: fails.
TOLD_S = 60.0


def every_stop_told() -> None:
    """Return once every stop set by now has told the sandbox all it had to.

    A test that counts what the sandbox is told waits here twice: before it
    puts its own sandbox in place, for the stops of the tests before it, and
    before it reads the count."""
    for thread in threading.enumerate():
        if thread.name == "run-stop":
            thread.join(TOLD_S)
            assert not thread.is_alive(), f"a stop still told the sandbox of itself {TOLD_S:g} s later"
