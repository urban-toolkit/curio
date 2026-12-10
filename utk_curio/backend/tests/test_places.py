"""``places.py``: where a run is, the tests it leaves out, and its record of them.

The backend suite's root conftest and the sandbox suite's conftest register
it: a test that needs a checkout, the preview runner, the exec-user stack or a
GPU is deselected where its run cannot give it that, recorded beside the run's
JUnit (``selection.py``), and fails at its setup should it run anyway. These
drive its functions with stand-in items, and real pytest collections for the
rule as pytest reads it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from _pytest.mark.expression import Expression

from utk_curio.backend.tests import parts, places, selection
from utk_curio.backend.tests._support import collection

REPO = Path(__file__).resolve().parents[3]
MARKERS = ("checkout", "preview_runner", "exec_user_stack", "cuda")
STACK = {"CURIO_LIVE_SANDBOX_URL": "http://127.0.0.1:2040"}


def _selects(expression: str, markers: set[str]) -> bool:
    """Whether pytest's -m *expression* selects a test that carries *markers*.

    pytest applies no empty -m, so an empty rule selects every test."""
    return not expression or Expression.compile(expression).evaluate(lambda name, **_: name in markers)


def _item(*marks, nodeid="utk_curio/backend/tests/test_x.py::test_y", path=None):
    """A collected item, in the file at *path*, that carries the markers *marks*."""
    marks = [SimpleNamespace(name=name, args=()) for name in marks]
    return SimpleNamespace(nodeid=nodeid, path=path or REPO / "utk_curio" / "backend" / "tests" / "test_x.py",
                           iter_markers=lambda: iter(marks),
                           get_closest_marker=lambda name: next((m for m in marks if m.name == name), None))


def _record_of(junit: Path) -> dict:
    return json.loads(junit.with_name(f"{junit.stem}{selection.RECORD}").read_text(encoding="utf-8"))


def test_the_place_comes_from_curio_test_place_and_an_unknown_one_is_refused():
    assert places.kind({}) == ""
    assert places.kind({"CURIO_TEST_PLACE": " image "}) == "image"
    with pytest.raises(pytest.UsageError, match="'ci' is no place"):
        places.kind({"CURIO_TEST_PLACE": "ci"})


def test_each_place_adds_a_fixed_rule_to_the_callers_m():
    assert places.rule("", "", {}) == "not exec_user_stack and not cuda"
    assert places.rule("image", "", {}) == (
        "not checkout and not preview_runner and not exec_user_stack and not cuda")
    assert places.rule("image", "", STACK) == "not checkout and not preview_runner and not cuda"
    assert places.rule("", "", {"CURIO_LIVE_SANDBOX_URL": " "}) == "not exec_user_stack and not cuda"
    assert places.rule("image", "cuda", {}) == "not checkout and not preview_runner and not exec_user_stack"
    assert places.compose("slow or fast", "image", {}) == (
        f"(slow or fast) and {places.rule('image', 'slow or fast', {})}")
    assert places.compose("", "", STACK) == "not cuda"
    # Nothing left to leave out: the caller's -m alone.
    assert places.compose("cuda", "", STACK) == "cuda"


def test_cuda_is_named_only_by_a_word_of_the_callers_m():
    assert places.named("cuda", "cuda")
    assert places.named("cuda", "not cuda")
    assert places.named("cuda", "(cuda) and not slow")
    assert not places.named("cuda", "cudagraphs or my_cuda")
    assert not places.named("cuda", "")


@pytest.mark.parametrize("existing", ["", "cuda"], ids=["no-m", "m-cuda"])
@pytest.mark.parametrize("environ", [{}, STACK], ids=["no-stack", "exec-user-stack"])
@pytest.mark.parametrize("place", places.KINDS)
def test_the_rule_leaves_out_exactly_the_tests_the_record_and_the_setup_give_a_reason_for(
        place, environ, existing):
    """For every set of markers: pytest's reading of the rule, the reasons a
    run records (left_out_by) and the setup's check (why_not_here) agree."""
    for bits in range(1 << len(MARKERS)):
        markers = {name for k, name in enumerate(MARKERS) if bits >> k & 1}
        selected = _selects(places.rule(place, existing, environ), markers)
        assert selected == (not places.left_out_by(markers, place, existing, environ)), (place, markers)
        assert selected == (places.why_not_here(markers, place, existing, environ) is None), (place, markers)


def test_each_place_runs_what_it_can():
    assert _selects(places.rule("", "", {}), {"checkout", "preview_runner"})
    assert not _selects(places.rule("image", "", {}), {"checkout"})
    assert not _selects(places.rule("image", "", {}), {"preview_runner"})
    assert _selects(places.rule("image", "", {}), set())
    assert not _selects(places.rule("", "", {}), {"exec_user_stack"})
    assert _selects(places.rule("image", "", STACK), {"exec_user_stack"})
    assert not _selects(places.rule("image", "", {}), {"cuda"})
    assert _selects(places.rule("image", "cuda", {}), {"cuda"})


def test_the_reasons_name_each_marker():
    assert places.left_out_by({"checkout", "cuda"}, "image", "", {}) == ["marker checkout", "marker cuda"]
    assert places.left_out_by({"exec_user_stack"}, "", "", STACK) == []
    assert places.left_out_by({"preview_runner"}, "", "", {}) == []


def test_a_test_its_run_cannot_run_fails_its_setup_should_it_run():
    preview = _item("preview_runner")
    with pytest.raises(pytest.fail.Exception, match=r"it is marked preview_runner, which a run here "
                                                    r"\(CURIO_TEST_PLACE=image\) cannot run"):
        places.Selection("image", "", {}).pytest_runtest_setup(preview)
    places.Selection("", "", {}).pytest_runtest_setup(preview)
    live = _item("exec_user_stack")
    with pytest.raises(pytest.fail.Exception, match="runs only with CURIO_LIVE_SANDBOX_URL set"):
        places.Selection("", "", {}).pytest_runtest_setup(live)
    places.Selection("", "", STACK).pytest_runtest_setup(live)
    gpu = _item("cuda")
    with pytest.raises(pytest.fail.Exception, match="runs only when -m names cuda"):
        places.Selection("image", "", {}).pytest_runtest_setup(gpu)
    places.Selection("image", "cuda", {}).pytest_runtest_setup(gpu)


def test_the_plugin_judges_no_e2e_test():
    """test_frontend/stacks.py judges the e2e suite: its tests are none of this plugin's."""
    inside = _item("preview_runner", nodeid="utk_curio/backend/tests/test_frontend/test_x.py::test_y[chromium]",
                   path=selection.E2E_DIR / "test_x.py")
    assert selection.is_e2e(inside)
    assert not selection.is_e2e(_item("preview_runner"))
    places.Selection("image", "", {}).pytest_runtest_setup(inside)


def test_a_run_records_every_reason_it_left_a_test_out():
    config = SimpleNamespace(option=SimpleNamespace(videos=False, examples=True, live_eval=False))
    on_a_part = places.Selection("image", "", {"CURIO_UNIT_PART": "3/6"})
    assert on_a_part.reasons(config, _item("video", "checkout")) == ["video", "marker checkout"]
    assert on_a_part.reasons(config, _item("examples")) == ["part"]
    assert places.Selection("image", "", {}).reasons(config, _item()) == ["other"]


def test_a_record_is_written_beside_the_junit_by_one_process_and_adds_to_what_the_session_wrote(tmp_path):
    """A session that collects both suites writes stacks.py's and this
    plugin's records into one file: the second adds to the first."""
    junit = tmp_path / "ci-report" / "sandbox.run2.xml"
    config = SimpleNamespace(option=SimpleNamespace(xmlpath=str(junit)), stash=pytest.Stash())
    selection.write_record(config, {"place": "image"}, {"t::a": ["other"]}, {"PYTEST_XDIST_WORKER": "gw1"})
    selection.write_record(SimpleNamespace(option=SimpleNamespace(xmlpath=None)), {"place": "image"},
                           {"t::a": ["other"]}, {})
    assert not (tmp_path / "ci-report").exists()
    selection.write_record(config, {"stack": "", "part": None}, {"e2e::b": ["marker accounts"]}, {})
    selection.write_record(config, {"place": "image", "unit_part": None}, {"t::a": ["marker cuda"]},
                           {"PYTEST_XDIST_WORKER": "gw0"})
    record = _record_of(junit)
    assert record == {"stack": "", "part": None, "place": "image", "unit_part": None,
                      "deselected": {"e2e::b": ["marker accounts"], "t::a": ["marker cuda"]}}
    assert list(record["deselected"]) == ["e2e::b", "t::a"]


def test_register_adds_the_markers_and_the_rule_and_installs_the_plugin_once(monkeypatch):
    """Both suites' conftests call it, and a session that collects both loads both."""
    monkeypatch.setenv(places.PLACE, "image")
    monkeypatch.delenv("CURIO_LIVE_SANDBOX_URL", raising=False)
    lines, plugins = [], {}
    config = SimpleNamespace(option=SimpleNamespace(markexpr="not slow"),
                             addinivalue_line=lambda key, line: lines.append((key, line)),
                             pluginmanager=SimpleNamespace(
                                 register=lambda plugin, name: plugins.update({name: plugin}),
                                 has_plugin=lambda name: name in plugins))
    places.register(config)
    places.register(config)
    assert config.option.markexpr == f"(not slow) and {places.rule('image', 'not slow', {})}"
    assert [key for key, _ in lines] == ["markers"] * len(places.MARKERS)
    assert [line.split(":", 1)[0] for _, line in lines] == list(places.MARKERS)
    plugin = plugins[places.NAME]
    assert (plugin.place, plugin.existing) == ("image", "not slow")


def test_the_sandbox_suite_deselects_the_live_tests_without_the_stack_and_records_them(tmp_path):
    """A real collection of the tests under live/, as unit-sandbox and
    test-exec-user make it: without CURIO_LIVE_SANDBOX_URL each one is
    deselected and recorded as marked exec_user_stack; with it, every one is
    selected and none recorded."""
    # Not an xdist worker of this run, which would leave the record to gw0.
    environ = {key: value for key, value in os.environ.items()
               if key not in ("CURIO_LIVE_SANDBOX_URL", "PYTEST_XDIST_WORKER")}
    # PYTEST_ADDOPTS cleared: CI's own --junitxml is not this run's.
    environ.update(PYTEST_ADDOPTS="", PYTHONPATH=str(REPO))
    found = {}
    for name, extra in (("without", {}), ("with", STACK)):
        junit = tmp_path / f"{name}.xml"
        run = subprocess.run(
            [sys.executable, "-m", "pytest", "utk_curio/sandbox/tests/live", "--collect-only", "-q",
             "-p", "no:cacheprovider", f"--junitxml={junit}"],
            cwd=REPO, capture_output=True, text=True, env={**environ, **extra})
        assert junit.with_name(f"{name}{selection.RECORD}").is_file(), run.stdout[-2000:] + run.stderr[-2000:]
        found[name] = ([line for line in run.stdout.splitlines() if "::" in line], _record_of(junit))
    ids, record = found["with"]
    assert ids and record["deselected"] == {}, record
    _, record = found["without"]
    assert sorted(record["deselected"]) == sorted(parts.case_key(*parts.nodeid_address(nodeid)) for nodeid in ids)
    assert {tuple(reasons) for reasons in record["deselected"].values()} == {("marker exec_user_stack",)}


def test_a_run_in_the_image_deselects_a_checkout_test_that_a_run_in_a_checkout_selects(tmp_path, monkeypatch):
    """Real collections of a backend file, as the unit job (CURIO_TEST_PLACE=image)
    and the preview-runner job (unset) make them."""
    test = "utk_curio/backend/tests/test_scripts/test_launcher_node_version.py"
    key = "tests.test_scripts.test_launcher_node_version::test_node_version_declarations_agree"
    # Not an xdist worker of this run, which would leave the record to gw0.
    monkeypatch.delenv("PYTEST_XDIST_WORKER", raising=False)
    calls = [([sys.executable, "-m", "pytest", test, "--collect-only", "-q", "-p", "no:cacheprovider",
               f"--junitxml={tmp_path / (place or 'checkout')}.xml"],
              {"PYTHONPATH": str(REPO), "CURIO_TEST_PLACE": place, "CURIO_UNIT_PART": "", "CURIO_LIST_PARTS": ""})
             for place in places.KINDS]
    # By the keys of the results: pytest names a test from its rootdir.
    in_a_checkout, in_the_image = ([parts.case_key(*parts.nodeid_address(nodeid)) for nodeid in ids]
                                   for ids in collection.collect_each(calls, REPO))
    assert key in in_a_checkout
    assert _record_of(tmp_path / "checkout.xml")["deselected"] == {}
    assert key not in in_the_image
    assert _record_of(tmp_path / "image.xml")["deselected"] == {key: ["marker checkout"]}
