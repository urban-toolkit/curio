"""``scripts/ci_selected_tests.py``: what a filtered Full stack build selects, and that it ran.

A filtered run (a re-mint with a ``remint_filter``, or the ``tests`` input)
starts only the jobs and parts that hold a selected test, and ci-report checks
the selected tests instead of the whole suite. These build its inputs by hand:
the words of ``tests``, the listings a CURIO_LIST_PARTS collection writes, the
jobs' JUnit and Jest results, and the records of the tests each run deselected.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load():
    path = REPO_ROOT / "scripts" / "ci_selected_tests.py"
    spec = importlib.util.spec_from_file_location("_scripts_ci_selected_tests", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


selected = _load()

UNIT = "utk_curio/backend/tests/test_suite_parts.py::PartsTest::test_a_part_is_k_of_n"
E2E = "utk_curio/backend/tests/test_frontend/test_spa_deep_link_e2e.py"
SANDBOX = "utk_curio/sandbox/tests"
JEST = "utk_curio/frontend/urban-workflows/src/tests/ciParts.test.ts"


def _case(classname, name, skipped=None):
    if skipped is None:
        return f'<testcase classname="{classname}" name="{name}" time="0.1"/>'
    return (f'<testcase classname="{classname}" name="{name}" time="0">'
            f'<skipped type="pytest.skip" message="{skipped}"/></testcase>')


def _job(root, job, *cases, file="results.xml"):
    folder = root / f"ci-inputs-{job}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / file).write_text(
        '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">'
        + "".join(cases) + "</testsuite></testsuites>",
        encoding="utf-8",
    )


def _jest(root, *titles, status="passed"):
    folder = root / "ci-inputs-jest"
    folder.mkdir(parents=True, exist_ok=True)
    results = [{"name": "/home/runner/work/curio/curio/utk_curio/frontend/urban-workflows/src/tests/ciParts.test.ts",
                "assertionResults": [{"ancestorTitles": [], "title": title, "status": status}
                                     for title in titles]}]
    (folder / "jest.json").write_text(json.dumps({"testResults": results}), encoding="utf-8")


def _record(root, job, deselected, file):
    """A run's record of the tests it deselected, beside its JUnit (selection.py)."""
    folder = root / f"ci-inputs-{job}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / file).write_text(json.dumps({"deselected": deselected}), encoding="utf-8")


def _listing(folder, jobs):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"listed-{len(list(folder.iterdir()))}.json").write_text(json.dumps(jobs), encoding="utf-8")
    return folder


def test_each_word_goes_to_the_suite_whose_folder_holds_it():
    found = selected.by_suite([UNIT, E2E, SANDBOX, JEST, "utk_curio/backend/tests"])
    assert found == {"e2e": [E2E], "backend": [UNIT, "utk_curio/backend/tests"],
                     "sandbox": [SANDBOX], "jest": [JEST]}
    assert selected.targets("jest", [UNIT, JEST]) == ["src/tests/ciParts.test.ts"]
    assert selected.targets("e2e", [UNIT, JEST]) == []


#: A suite laid out as the backend's: its rootdir's pytest.ini, a conftest at
#: its root, and two folders with conftests of their own, all packages.
MIXED_SUITE = {
    "pytest.ini": "[pytest]\n",
    "tests/__init__.py": "",
    "tests/conftest.py": "import pytest\n\n\n@pytest.fixture\ndef root_fixture():\n    return 'root'\n",
    "tests/test_top.py": "def test_top(root_fixture):\n    assert root_fixture == 'root'\n",
    "tests/test_other_top.py": "def test_other_top(root_fixture):\n    assert root_fixture == 'root'\n",
    "tests/test_agents/__init__.py": "",
    "tests/test_agents/conftest.py": (
        "import pytest\n\n\n@pytest.fixture\ndef agents_fixture():\n    return 'agents'\n"),
    "tests/test_agents/test_first.py": "def test_first(agents_fixture):\n    assert agents_fixture == 'agents'\n",
    "tests/test_agents/test_second.py": "def test_second(agents_fixture):\n    assert agents_fixture == 'agents'\n",
    "tests/test_projects/__init__.py": "",
    "tests/test_projects/conftest.py": (
        "import pytest\n\n\n@pytest.fixture\ndef projects_fixture():\n    return 'projects'\n"),
    "tests/test_projects/test_one.py": (
        "class TestOne:\n"
        "    def test_a(self, projects_fixture):\n        assert projects_fixture == 'projects'\n\n"
        "    def test_b(self, projects_fixture, root_fixture):\n        assert projects_fixture == 'projects'\n"),
}


@pytest.mark.parametrize("words, left_out, passed", [
    pytest.param(["test_agents/test_first.py", "test_top.py", "test_agents/test_second.py",
                  "test_projects/test_one.py::TestOne::test_a", "test_other_top.py",
                  "test_projects/test_one.py::TestOne::test_b"], [], 6, id="files-and-ids-between-top-level-files"),
    pytest.param(["test_projects", "test_top.py", "test_agents/test_first.py", "test_other_top.py",
                  "test_agents/test_second.py"], [], 6, id="a-folder-files-and-top-level-files"),
    pytest.param(["test_agents", "test_top.py", "test_agents/test_first.py"], ["test_agents/test_first.py"], 3,
                 id="a-folder-a-top-level-file-and-a-file-of-that-folder"),
])
def test_any_mix_of_words_runs_each_test_with_its_folders_conftest(tmp_path, words, left_out, passed):
    """pytest collects the folder of a file named alone once more, which
    makes new nodes of the folders in it, while a folder's conftest gives
    its fixtures to the node of that folder collected first. A run whose
    words named a top-level file between two files of test_agents ran the
    second without test_agents' fixtures (68 setup errors, "fixture
    'user_and_token' not found"). A folder named with a file of its own
    is the same: the file is collected under a later node of the folder
    than the one the folder's word names. The words ``targets`` gives
    pytest run every test with the fixtures of each conftest above it,
    whatever their order, each test once: a word that names a part of
    what another word names is left out."""
    backend = tmp_path / "utk_curio" / "backend"
    for name, text in MIXED_SUITE.items():
        (backend / name).parent.mkdir(parents=True, exist_ok=True)
        (backend / name).write_text(text, encoding="utf-8")
    words = [f"{selected.BACKEND}/{word}" for word in words]
    chosen = selected.targets("backend", words, root=tmp_path)
    done = subprocess.run(
        # As scripts/test.sh runs the backend's words: from the repository
        # root, each word made absolute.
        [sys.executable, "-m", "pytest", *[str(tmp_path / word) for word in chosen],
         "-q", "-p", "no:cacheprovider"],
        cwd=tmp_path, capture_output=True, text=True,
        # PYTEST_ADDOPTS cleared: CI's own --junitxml is not this run's.
        env={**os.environ, "PYTEST_ADDOPTS": ""},
    )
    said = done.stdout[-3000:] + done.stderr[-2000:]
    assert done.returncode == 0, said
    # Every test once: the summary's count, with no error or failure in it.
    [*_, summary] = done.stdout.strip().splitlines() or [""]
    assert summary.startswith(f"{passed} passed"), said
    run = [word for word in words if word not in {f"{selected.BACKEND}/{left}" for left in left_out}]
    assert sorted(chosen) == sorted(run), "the words run are not the words given, less those another names a part of"


@pytest.mark.parametrize("word", [
    "utk_curio/backend/app/agents/service.py",       # not a test folder
    "/abs/utk_curio/backend/tests/test_suite_parts.py",
    "utk_curio/backend/tests/../tests/test_suite_parts.py",
    "utk_curio/backend/tests/test_not_there.py",      # a typo
    "utk_curio/backend/tests/test_suite_parts.py::",  # no test after ::
    "utk_curio/backend/tests::test_x",                # an id must name a file
    f"{JEST}::the parts",                              # Jest takes files only
    "utk_curio/frontend/urban-workflows/src",          # nor a folder
])
def test_a_word_no_suite_holds_is_refused(word):
    with pytest.raises(selected.Refused):
        selected.by_suite([UNIT, word])


def test_a_word_selects_its_tests_by_the_keys_the_results_use():
    assert selected.selects(UNIT, "tests.test_suite_parts.PartsTest::test_a_part_is_k_of_n")
    assert not selected.selects(UNIT, "tests.test_suite_parts.PartsTest::test_a_part_is_k_of_n_too")
    e2e_key = "tests.test_frontend.test_spa_deep_link_e2e::test_deep_link[chromium]"
    assert selected.selects(E2E, e2e_key)
    assert selected.selects(f"{E2E}::test_deep_link", e2e_key)
    assert not selected.selects(f"{E2E}::test_deep", e2e_key)
    assert not selected.selects("utk_curio/backend/tests/test_frontend/test_spa", e2e_key)
    assert selected.selects(SANDBOX, "utk_curio.sandbox.tests.test_codec.TestCodec::test_round_trip")
    assert selected.selects(JEST, "src/tests/ciParts.test.ts::the parts > split")
    assert not selected.selects(JEST, "src/tests/ciPartsOther.test.ts::x")


def test_the_jobs_that_hold_a_selected_test(tmp_path):
    listing = _listing(tmp_path / "listed", {"test-gpu": [], "e2e-desktop-1": ["tests.test_frontend.t::a"],
                                             "e2e-desktop-2": []})
    _listing(listing, {"unit-backend-3": ["tests.test_x::b"], "unit-backend-1": []})
    listed = selected.read_listings([listing])
    assert selected.holding(listed, [UNIT, SANDBOX, JEST]) == [
        "e2e-desktop-1", "jest", "unit-backend-3", "unit-sandbox"]
    assert selected.holding(None, [JEST]) == ["jest"]
    assert selected.read_listings([tmp_path / "missing"]) is None


def test_a_failed_collection_starts_every_part_of_the_selected_suites_and_no_other():
    """A misspelled test name fails the collection: its suite's parts run, no other suite's."""
    assert selected.whole_suites([UNIT]) == sorted(f"unit-backend-{k}" for k in range(1, 11))
    e2e_parts = sorted(f"e2e-desktop-{k}" for k in range(1, 15))
    assert selected.whole_suites([], remint_filter="test_x") == e2e_parts
    assert selected.whole_suites([E2E, SANDBOX, JEST]) == sorted([*e2e_parts, "jest", "unit-sandbox"])


def test_holding_prints_the_output_and_one_jobs_answer(tmp_path, capsys, monkeypatch):
    listing = _listing(tmp_path / "listed", {"test-gpu": ["tests.test_frontend.t::a"], "e2e-desktop-1": []})
    monkeypatch.setenv("CURIO_TESTS", "")
    assert selected.main(["holding", str(listing)]) == 0
    assert capsys.readouterr().out == "holding=,test-gpu,\n"
    assert selected.main(["holding", str(listing / "listed-0.json"), "--job", "test-gpu"]) == 0
    assert capsys.readouterr().out == "CURIO_CI_HOLDS=true\n"
    assert selected.main(["holding", str(listing), "--job", "e2e-desktop-1"]) == 0
    assert capsys.readouterr().out == "CURIO_CI_HOLDS=false\n"


def test_split_says_which_suites_hold_a_word_and_a_remint_takes_none(capsys, monkeypatch):
    monkeypatch.setenv("CURIO_TESTS", f"{UNIT} {JEST}")
    assert selected.main(["split"]) == 0
    assert capsys.readouterr().out == "e2e=false\nbackend=true\nsandbox=false\njest=true\n"
    assert selected.main(["split", "--remint"]) == 1
    assert "::error::" in capsys.readouterr().out
    monkeypatch.setenv("CURIO_TESTS", "")
    assert selected.main(["split", "--remint", "--remint-filter", "test_spa"]) == 0
    assert capsys.readouterr().out.startswith("e2e=true\n")
    monkeypatch.setenv("CURIO_TESTS", "utk_curio/backend/tests/test_not_there.py")
    assert selected.main(["split"]) == 1


UNIT_KEY = "tests.test_suite_parts.PartsTest::test_a_part_is_k_of_n"


def test_a_filtered_run_whose_selected_tests_ran_passes(tmp_path):
    inputs = tmp_path / "inputs"
    _job(inputs, "unit-backend-2", _case("tests.test_suite_parts.PartsTest", "test_a_part_is_k_of_n"))
    _job(inputs, "unit-sandbox", _case("utk_curio.sandbox.tests.test_codec.TestCodec", "test_round_trip"))
    _jest(inputs, "split")
    listed = {**{f"unit-backend-{k}": [] for k in (1, 3, 4, 5, 6, 7, 8, 9, 10)}, "unit-backend-2": [UNIT_KEY]}
    errors, notes = selected.check(inputs, listed, [UNIT, SANDBOX, JEST])
    assert errors == []
    assert "3 test(s) ran, in jest, unit-backend-2, unit-sandbox" in notes


def test_a_holding_job_without_results_and_a_listed_test_that_skipped_fail(tmp_path):
    inputs = tmp_path / "inputs"
    _job(inputs, "e2e-desktop-3", _case("tests.test_frontend.test_a", "test_b[chromium]", skipped="no WebGPU"))
    listed = {"test-gpu": ["tests.test_frontend.test_c::test_d[chromium]"],
              "e2e-desktop-3": ["tests.test_frontend.test_a::test_b[chromium]"]}
    errors, _ = selected.check(inputs, listed, [], remint_filter="test_b or test_d")
    assert "test-gpu holds a selected test and sent no results" in errors
    assert any("test_a::test_b[chromium], selected in e2e-desktop-3, did not run (skipped: no WebGPU)" in e
               for e in errors)
    assert any("test_c::test_d[chromium], selected in test-gpu, did not run (no result)" in e for e in errors)


def test_a_word_that_selects_nothing_that_ran_fails(tmp_path):
    inputs = tmp_path / "inputs"
    _job(inputs, "unit-sandbox", _case("utk_curio.sandbox.tests.test_codec.TestCodec", "test_round_trip"))
    word = "utk_curio/sandbox/tests/test_codec.py::TestCodec::test_other"
    errors, _ = selected.check(inputs, {}, [word])
    assert errors == [f"{word} selects no test that ran"]


def test_a_remint_filter_that_selects_nothing_fails(tmp_path):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    # A re-mint's listing names test-isolated with nothing under it (its -k lists none there).
    listed = {"test-gpu": [], "test-isolated": [], **{f"e2e-desktop-{k}": [] for k in range(1, 15)}}
    errors, _ = selected.check(inputs, listed, [], remint_filter="test_no_such_name")
    assert errors == ["the remint_filter 'test_no_such_name' selects no test"]


def test_a_known_test_is_excused_and_an_e2e_test_that_skipped_is_not(tmp_path):
    """A listed test that KNOWN names ran nowhere, as KNOWN says. An e2e test
    that skipped fails whatever its reason: its stack deselects it, or it
    fails there."""
    inputs = tmp_path / "inputs"
    known = "tests.test_frontend.test_no_project_menu::test_file_menu_has_no_orphan_divider_in_no_project_mode[chromium]"
    draw = "tests.test_frontend.test_webgpu_view::test_draw[chromium]"
    _job(inputs, "e2e-desktop-1",
         _case("tests.test_frontend.test_webgpu_view", "test_draw[chromium]", skipped="no WebGPU adapter"),
         _case("tests.test_frontend.test_webgpu_view", "test_list[chromium]"))
    listed = {"test-gpu": [], "e2e-desktop-1": [known, draw, "tests.test_frontend.test_webgpu_view::test_list[chromium]"]}
    errors, _ = selected.check(inputs, listed, [], remint_filter="test_webgpu_view or no_project")
    assert errors == [
        f"{draw}, selected in e2e-desktop-1, did not run (skipped: no WebGPU adapter)",
        f"{draw} skipped in e2e-desktop-1 (no WebGPU adapter): an e2e test is deselected where its "
        "stack cannot run it, never skipped",
    ]


def test_a_known_e2e_test_that_skipped_fails_the_run_too(tmp_path, capsys, monkeypatch):
    """KNOWN excuses a test that ran nowhere, not one that skipped: a known e2e
    test with a skipped result fails the run like any other, though it is
    still not named as a listed test that did not run."""
    classname = "tests.test_frontend.test_no_project_menu"
    name = "test_file_menu_has_no_orphan_divider_in_no_project_mode[chromium]"
    known = f"{classname}::{name}"
    other = "tests.test_frontend.test_spa_deep_link_e2e::test_deep_link[chromium]"
    assert known in selected._never_run().KNOWN
    inputs = tmp_path / "inputs"
    _job(inputs, "e2e-desktop-1", _case(classname, name, skipped="CURIO_NO_PROJECT"),
         _case("tests.test_frontend.test_spa_deep_link_e2e", "test_deep_link[chromium]"))
    listing = _listing(tmp_path / "selected", {"test-gpu": [], "e2e-desktop-1": [known, other]})
    monkeypatch.setenv("CURIO_TESTS", "")
    assert selected.main(["check", str(inputs), str(listing), "--remint-filter", "no_project or test_deep_link"]) == 1
    out = capsys.readouterr().out
    assert out.count("::error::") == 1, out
    assert (f"::error::{known} skipped in e2e-desktop-1 (CURIO_NO_PROJECT): an e2e test is deselected "
            "where its stack cannot run it, never skipped") in out


def test_a_selected_test_only_test_isolated_runs_is_named_as_one_a_filtered_run_cannot_run(tmp_path):
    """test-isolated starts on no filtered run, so a selected test that only
    its stack runs (marked no_accounts) ran nowhere: it fails, named so, and
    the job's missing results are no error of their own."""
    inputs = tmp_path / "inputs"
    view = "tests.test_frontend.test_share_link::test_share_link_view[chromium]"
    fork = "tests.test_frontend.test_share_link::test_share_link_save_fork[chromium]"
    _job(inputs, "e2e-desktop-2", _case("tests.test_frontend.test_share_link", "test_share_link_view[chromium]"))
    listed = {"test-gpu": [], "e2e-desktop-2": [view], "test-isolated": [fork]}
    errors, _ = selected.check(inputs, listed, ["utk_curio/backend/tests/test_frontend/test_share_link.py"])
    assert errors == [f"{fork}, selected, runs only in test-isolated (it is marked no_accounts), which a "
                      "filtered run does not start: run it in a Full stack build without tests"]


def test_a_selected_test_its_job_deselected_by_a_marker_and_no_job_ran_fails_named_so(tmp_path):
    """preview-runner and test-exec-user start on no filtered run, so a
    selected test that only one of them runs ran nowhere: the unit job's
    record names its marker, and it fails, named so. A selected test left out
    by its part, and a test no word selects, are no error."""
    inputs = tmp_path / "inputs"
    word = "utk_curio/backend/tests/test_packages/test_reference_preview_runner.py"
    module = "tests.test_packages.test_reference_preview_runner"
    real = f"{module}.TestRealPreview::test_renders"
    guard = f"{module}.TestToolchainGuard::test_guard"
    _job(inputs, "unit-backend-2", _case(f"{module}.TestToolchainGuard", "test_guard"), file="backend-2.xml")
    _record(inputs, "unit-backend-2", {real: ["marker preview_runner"], f"{module}::test_in_part_5": ["part"],
                                       "tests.test_b::test_unselected": ["marker checkout"]},
            file="backend-2.deselected.json")
    listed = {**{f"unit-backend-{k}": [] for k in (1, 3, 4, 5, 6, 7, 8, 9, 10)}, "unit-backend-2": [guard]}
    errors, _ = selected.check(inputs, listed, [word])
    assert errors == [f"{real}, selected, was deselected in unit-backend-2 (marker preview_runner), and no job "
                      "of this run ran it, as the job that runs it did not start: run it in a Full stack "
                      "build without tests"]


def test_a_selected_test_another_job_ran_or_known_names_is_no_error(tmp_path):
    """A sandbox test the unit job left out by its marker that test-gpu's CUDA
    step ran, and an e2e test KNOWN names that its stack left out, are no
    error."""
    inputs = tmp_path / "inputs"
    mlp = "utk_curio.sandbox.tests.test_cuda_mlp::test_mlp"
    known = "tests.test_frontend.test_no_project_menu::test_file_menu_has_no_orphan_divider_in_no_project_mode[chromium]"
    assert known in selected._never_run().KNOWN
    _job(inputs, "unit-sandbox", _case("utk_curio.sandbox.tests.test_codec.TestCodec", "test_round_trip"),
         file="sandbox.xml")
    _record(inputs, "unit-sandbox", {mlp: ["marker cuda"]}, file="sandbox.deselected.json")
    _job(inputs, "test-gpu", _case("utk_curio.sandbox.tests.test_cuda_mlp", "test_mlp"), file="cuda.xml")
    _job(inputs, "e2e-desktop-1", _case("tests.test_frontend.test_spa_deep_link_e2e", "test_deep_link[chromium]"),
         file="e2e.xml")
    _record(inputs, "e2e-desktop-1", {known: ["marker no_project"]}, file="e2e.deselected.json")
    errors, _ = selected.check(inputs, None, [SANDBOX, "utk_curio/backend/tests/test_frontend"])
    assert errors == []


def test_a_selected_test_every_job_left_out_for_a_reason_outside_every_ci_run_is_no_error(tmp_path):
    """A selected test whose record gives, beside its marker, a reason outside
    every CI run (ci_never_run.py's NOT_APPLICABLE: here the root conftest's
    examples mark) runs in no Full stack build either, so it is no error, as
    ci_never_run.py's check leaves it out. Its twin with the marker alone
    still fails, named so."""
    assert "examples" in selected._never_run().NOT_APPLICABLE
    inputs = tmp_path / "inputs"
    word = "utk_curio/backend/tests/test_packages/test_reference_preview_runner.py"
    module = "tests.test_packages.test_reference_preview_runner"
    real = f"{module}.TestRealPreview::test_renders"
    seeded = f"{module}.TestRealPreview::test_renders_an_example"
    guard = f"{module}.TestToolchainGuard::test_guard"
    _job(inputs, "unit-backend-2", _case(f"{module}.TestToolchainGuard", "test_guard"), file="backend-2.xml")
    _record(inputs, "unit-backend-2", {real: ["marker preview_runner"],
                                       seeded: ["examples", "marker preview_runner"]},
            file="backend-2.deselected.json")
    listed = {**{f"unit-backend-{k}": [] for k in (1, 3, 4, 5, 6, 7, 8, 9, 10)}, "unit-backend-2": [guard]}
    errors, _ = selected.check(inputs, listed, [word])
    assert errors == [f"{real}, selected, was deselected in unit-backend-2 (marker preview_runner), and no job "
                      "of this run ran it, as the job that runs it did not start: run it in a Full stack "
                      "build without tests"]


def test_a_unit_or_jest_test_that_skipped_fails_whatever_its_reason(tmp_path):
    """A unit job deselects what it cannot run and fails what it runs, and a
    Jest test passes or fails: a skip of either is an error of its own."""
    inputs = tmp_path / "inputs"
    _job(inputs, "unit-backend-2", _case("tests.test_suite_parts.PartsTest", "test_a_part_is_k_of_n",
                                         skipped="no chromium"))
    _jest(inputs, "split", status="pending")
    listed = {**{f"unit-backend-{k}": [] for k in (1, 3, 4, 5, 6, 7, 8, 9, 10)}, "unit-backend-2": [UNIT_KEY]}
    errors, _ = selected.check(inputs, listed, [UNIT, JEST])
    jest_key = "src/tests/ciParts.test.ts::split"
    assert errors == [
        f"{UNIT_KEY}, selected in unit-backend-2, did not run (skipped: no chromium)",
        f"{UNIT} selects no test that ran",
        f"{JEST} selects no test that ran",
        f"{jest_key} only skipped (pending)",
        f"{jest_key} skipped in jest (pending): a Jest test passes or fails, never skipped",
        f"{UNIT_KEY} skipped in unit-backend-2 (no chromium): a test is deselected where its place "
        "cannot run it, never skipped",
    ]


def test_without_a_listing_it_checks_what_ran_and_says_so(tmp_path):
    """build-image's collection failed, so every part ran with the filter."""
    inputs = tmp_path / "inputs"
    _job(inputs, "e2e-desktop-4",
         _case("tests.test_frontend.test_spa_deep_link_e2e", "test_deep_link[chromium]"),
         _case("tests.test_frontend.test_spa_deep_link_e2e", "test_other[chromium]", skipped="no reason"))
    errors, notes = selected.check(inputs, None, [E2E])
    assert any("no list of the selected tests" in note for note in notes)
    assert errors == [
        "tests.test_frontend.test_spa_deep_link_e2e::test_other[chromium] only skipped (no reason)",
        "tests.test_frontend.test_spa_deep_link_e2e::test_other[chromium] skipped in e2e-desktop-4 (no reason): "
        + "an e2e test is deselected where its stack cannot run it, never skipped",
    ]


def test_check_reads_the_downloaded_listing_and_fails_the_run(tmp_path, capsys, monkeypatch):
    inputs = tmp_path / "inputs"
    _job(inputs, "unit-backend-1", _case("tests.test_suite_parts.PartsTest", "test_a_part_is_k_of_n"))
    listing = _listing(tmp_path / "selected", {f"unit-backend-{k}": [UNIT_KEY] if k == 1 else [] for k in range(1, 11)})
    monkeypatch.setenv("CURIO_TESTS", UNIT)
    assert selected.main(["check", str(inputs), str(listing)]) == 0
    assert "OK: every selected test ran" in capsys.readouterr().out
    monkeypatch.setenv("CURIO_TESTS", f"{UNIT} {JEST}")
    assert selected.main(["check", str(inputs), str(listing)]) == 1
    out = capsys.readouterr().out
    assert "::error::jest holds a selected test and sent no results" in out
    assert f"::error::{JEST} selects no test that ran" in out
