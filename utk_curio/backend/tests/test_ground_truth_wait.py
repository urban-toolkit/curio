"""The ground-truth run waits for the sandbox to end each node itself, and
sends it no node that reads what only a browser makes.

``test_node_execution`` (test_frontend/test_workflows.py) first runs an
example's Python nodes through the sandbox's ``/exec``
(``execute_workflow_programmatically``). The sandbox sends nothing while a node
runs and stops one at its own limit (``CURIO_EXEC_TIMEOUT``, 300 s unless set),
but the call gave up after 120 s. On run 42230248452, example 28's training ran
past 120 s on a loaded arcade runner: the test failed on a ConnectionError, and
the run it left went on to the sandbox's limit, beside example 29's nodes. A
call that waits out the sandbox's limit leaves no run behind it.

A Python node below an Autark compute step reads what a graphics card made. The
run has none of that, so it leaves the node out, as it does one below an Autark
node that loads: handed the step's own inputs in its place, the node would fail,
as example 06's Sunlight change below its two Measure Shade nodes would.

Browser-free, so it lives in the unit sweep, as test_artifact_snapshots.py
does.
"""
from __future__ import annotations

import os

import requests

from utk_curio.backend.tests.test_frontend.utils import REPO_ROOT
from utk_curio.backend.tests.test_frontend.utils import sandbox as sandbox_utils

EXAMPLE = os.path.join(REPO_ROOT, "docs", "examples", "28-pytorch-training-on-the-gpu.json")


class _Answer:
    """What ``/exec`` answers for a node that ran."""

    status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return {"stdout": [], "stderr": "", "output": {"path": "1700000000000_ran", "dataType": "str"}}


def _ground_truth(monkeypatch, example: str) -> tuple[dict, list]:
    """What the run expects of *example*'s nodes, by node, and the wait each call to ``/exec`` had."""
    from utk_curio.backend.tests.test_frontend.workflow_spec import parse_workflow

    waits = []

    def post(url, **kwargs):
        waits.append(kwargs.get("timeout"))
        return _Answer()

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(sandbox_utils, "_catalog_resolution", lambda *args, **kwargs: {
        "paths": {}, "formats": {}, "collections": {}, "mediaDir": None, "models": {}, "packageModules": None,
    })
    monkeypatch.setattr(sandbox_utils, "snapshot_artifact", lambda path: {"path": path})
    return sandbox_utils.execute_workflow_programmatically(parse_workflow(example)), waits


def test_the_ground_truth_call_waits_out_the_sandboxs_node_limit(monkeypatch):
    from utk_curio.sandbox.isolation.supervisor import DEFAULT_WALL_TIMEOUT_SECONDS

    _expected, waits = _ground_truth(monkeypatch, EXAMPLE)

    limit = int(os.environ.get("CURIO_EXEC_TIMEOUT") or DEFAULT_WALL_TIMEOUT_SECONDS)
    assert waits, "the ground-truth run sent no node to /exec"
    assert all(wait > limit for wait in waits), (
        f"the ground-truth call gave /exec {waits} s, but the sandbox lets a node run {limit} s"
    )


def test_a_python_node_below_a_compute_step_has_no_ground_truth(monkeypatch):
    """Example 06's Sunlight change reads two Measure Shade nodes, each with the
    city on one circle and the sun's steps on another. It has no ground truth,
    and nor has any other node of the example, since an Autark node loads all of
    it: the run sends nothing to the sandbox."""
    expected, waits = _ground_truth(monkeypatch, os.path.join(REPO_ROOT, "docs", "examples", "06-back-bay-road-sunlight.json"))
    assert (expected, waits) == ({}, [])
