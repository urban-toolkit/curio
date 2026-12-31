"""torch on a runner's share of the processors, for a test that trains.

A CI runner on a lab machine sees all of its 192 processors, which 44 runners
share, and torch starts a thread for each. The view field's small steps then took
some 50 times as long as on a laptop (run 52918497904). The limit is of the tests
that ask for it alone: what an onnxruntime model answers can turn on the count of
threads, so the unit job sets none for all.
"""
from __future__ import annotations

import contextlib


@contextlib.contextmanager
def at_most(count: int = 8):
    """torch on *count* threads or fewer while the block runs."""
    import torch

    before = torch.get_num_threads()
    torch.set_num_threads(min(before, count))
    try:
        yield
    finally:
        torch.set_num_threads(before)
