"""``scripts/ci_never_run.py``: a test no job ran fails the run, and so does
a test that skipped.

The ci-report job runs it over every job's JUnit results and the records of
the tests each run deselected (test_frontend/stacks.py for the e2e suite,
places.py for every other test). These build those by hand. Its
``--compare`` mode lists what differs between two runs' results, test by
test, and the tests at the end build two runs for it.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load():
    path = REPO_ROOT / "scripts" / "ci_never_run.py"
    spec = importlib.util.spec_from_file_location("_scripts_ci_never_run", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


ci_never_run = _load()


def _case(classname, name, skipped=None, kind="pytest.skip"):
    """A test case of a JUnit file: passed, or skipped (or, with kind pytest.xfail, xfailed) for *skipped*."""
    if skipped is None:
        return f'<testcase classname="{classname}" name="{name}" time="0.1"/>'
    return (f'<testcase classname="{classname}" name="{name}" time="0">'
            f'<skipped type="{kind}" message="{skipped}"/></testcase>')


def _job(root, job, *cases, file="results.xml"):
    folder = root / f"ci-inputs-{job}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / file).write_text(
        '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">'
        + "".join(cases) + "</testsuite></testsuites>",
        encoding="utf-8",
    )


def _record(root, job, deselected, file="e2e.deselected.json"):
    """An e2e run's record of the tests it deselected, as stacks.py writes it."""
    folder = root / f"ci-inputs-{job}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / file).write_text(json.dumps({"stack": "", "runner": None, "part": None,
                                           "deselected": deselected}), encoding="utf-8")


def _place_record(root, job, deselected, file="results.deselected.json"):
    """Another run's record of the tests it deselected, as places.py writes it."""
    folder = root / f"ci-inputs-{job}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / file).write_text(json.dumps({"place": "image", "unit_part": None,
                                           "deselected": deselected}), encoding="utf-8")


def _check(root, capsys, *jobs):
    code = ci_never_run.main([str(root), *jobs])
    return code, capsys.readouterr().out


def test_a_test_another_job_ran_passes(tmp_path, capsys):
    _job(tmp_path, "unit", _case("tests.test_a", "test_y"))
    _place_record(tmp_path, "unit", {"tests.test_a::test_x": ["marker preview_runner"]})
    _job(tmp_path, "gpu", _case("tests.test_a", "test_x"))
    code, out = _check(tmp_path, capsys, "unit", "gpu")
    assert code == 0, out


def test_a_test_every_job_skipped_fails_and_is_named(tmp_path, capsys):
    _job(tmp_path, "unit", _case("tests.test_a", "test_x", skipped="needs a checkout"))
    _job(tmp_path, "gpu", _case("tests.test_a", "test_x", skipped="needs a checkout"),
         _case("tests.test_a", "test_y"))
    code, out = _check(tmp_path, capsys, "unit", "gpu")
    assert code == 1
    assert "::error::ran in no job: tests.test_a::test_x (needs a checkout)" in out
    assert "test_y" not in out


def test_ids_match_across_the_gpu_suffix_and_the_long_class_name(tmp_path, capsys):
    """The GPU runner appends ``@<module>``; a run from the repository root
    names the class from ``utk_curio.backend``."""
    _job(tmp_path, "unit", _case("tests.test_c", "test_w"))
    _place_record(tmp_path, "unit", {"tests.test_a::test_x[chromium]": ["marker cuda"],
                                     "tests.test_b::test_z": ["marker checkout"]})
    _job(tmp_path, "gpu", _case("tests.test_a", "test_x[chromium]@test_a"))
    _job(tmp_path, "host", _case("utk_curio.backend.tests.test_b", "test_z"))
    code, out = _check(tmp_path, capsys, "unit", "gpu", "host")
    assert code == 0, out
    assert "ran in no job" not in out


def test_a_known_test_is_a_notice(tmp_path, capsys):
    """Two known e2e tests that every e2e job deselected by its markers ran
    nowhere, as KNOWN says."""
    no_project = ("tests.test_frontend.test_no_project_menu::"
                  "test_file_menu_hides_project_entries_in_no_project_mode[chromium]")
    tour = "tests.test_frontend.test_feature_tour_video::test_record_feature_tour[chromium]"
    assert {no_project, tour} <= ci_never_run.KNOWN
    _job(tmp_path, "test-gpu", _case("tests.test_frontend.test_a", "test_x[chromium]"), file="e2e.xml")
    _record(tmp_path, "test-gpu", {no_project: ["marker no_project", "runner desktop"], tour: ["marker tour"]})
    _job(tmp_path, "test-isolated", _case("tests.test_frontend.test_a", "test_x[chromium]"), file="e2e.xml")
    _record(tmp_path, "test-isolated", {no_project: ["marker no_project"], tour: ["marker tour"]})
    code, out = _check(tmp_path, capsys, "test-gpu", "test-isolated")
    assert code == 0, out
    assert f"::notice::ran in no job: {no_project} (deselected: marker no_project, runner desktop)" in out
    assert f"::notice::ran in no job: {tour} (deselected: marker tour)" in out
    assert "::error::" not in out
    assert "OK: every test ran in some job, except 2 known" in out


def test_a_test_that_skipped_fails_the_run_though_another_job_ran_it(tmp_path, capsys):
    """A unit or sandbox test is deselected where its place cannot run it, and
    a Jest test passes or fails: a skip of either fails the run, and is
    counted apart from the e2e suite's."""
    _job(tmp_path, "unit-backend-2", _case("tests.test_a", "test_x", skipped="no chromium"), file="backend-2.xml")
    _place_record(tmp_path, "unit-backend-2", {}, file="backend-2.deselected.json")
    _job(tmp_path, "preview-runner", _case("tests.test_a", "test_x"), file="preview-runner.xml")
    _jest(tmp_path, "jest", ("opens", "passed"), ("closes", "skipped"))
    code, out = _check(tmp_path, capsys, "unit-backend-2", "preview-runner")
    assert code == 1, out
    assert ("::error::tests.test_a::test_x skipped in unit-backend-2 (no chromium): a test is deselected "
            "where its place cannot run it, and fails where it runs, never skipped (places.py)") in out
    assert ("::error::src/tests/a.test.ts::the panel > closes skipped in jest (skipped): a Jest test "
            "passes or fails, never skipped") in out
    assert "2 other skip(s)" in out
    assert "e2e skip(s)" not in out
    assert "ran in no job: tests.test_a::test_x" not in out


def test_an_e2e_test_that_skips_fails_the_run_whatever_its_reason(tmp_path, capsys):
    """A browser that gives no WebGPU adapter, a store a run left warm, a
    layout that missed: an e2e test fails there, never skips, even when
    another job ran it. An xfail is a skip in the JUnit file, and fails too."""
    _job(tmp_path, "e2e-desktop-2",
         _case("tests.test_frontend.test_webgpu_view", "test_p[chromium]",
               skipped="no WebGPU adapter: the browser offered none"),
         _case("tests.test_frontend.test_layout_e2e", "test_q[chromium]",
               skipped="a layout that missed", kind="pytest.xfail"),
         file="e2e.xml")
    _record(tmp_path, "e2e-desktop-2", {})
    _job(tmp_path, "test-gpu", _case("tests.test_frontend.test_webgpu_view", "test_p[chromium]"),
         _case("tests.test_frontend.test_layout_e2e", "test_q[chromium]"), file="e2e.xml")
    _record(tmp_path, "test-gpu", {})
    code, out = _check(tmp_path, capsys, "e2e-desktop-2", "test-gpu")
    assert code == 1, out
    assert ("::error::tests.test_frontend.test_webgpu_view::test_p[chromium] skipped in e2e-desktop-2 "
            "(no WebGPU adapter: the browser offered none)") in out
    assert ("::error::tests.test_frontend.test_layout_e2e::test_q[chromium] skipped in e2e-desktop-2 "
            "(a layout that missed)") in out
    assert "2 e2e skip(s)" in out
    assert "ran in no job" not in out


def test_a_test_every_e2e_job_deselected_fails_when_one_gave_a_reason_of_its_stack(tmp_path, capsys):
    """Only a test that every job left out for a reason outside every CI run
    is outside the check: one job's such reason does not excuse the markers
    that left it out of the others, and it ran nowhere it could."""
    test = "tests.test_frontend.test_workflows.TestWorkflowCanvas::test_node_and_edge_count[07-autark.json-chromium]"
    _job(tmp_path, "test-gpu", _case("tests.test_frontend.test_a", "test_x[chromium]"), file="e2e.xml")
    _record(tmp_path, "test-gpu", {test: ["marker no_accounts"]})
    _job(tmp_path, "e2e-desktop-1", _case("tests.test_frontend.test_a", "test_y[chromium]"), file="e2e.xml")
    _record(tmp_path, "e2e-desktop-1", {test: ["marker no_accounts", "runner utk"]})
    _job(tmp_path, "test-isolated", _case("tests.test_frontend.test_a", "test_x[chromium]"), file="e2e.xml")
    _record(tmp_path, "test-isolated", {test: ["only_workflows"]})
    code, out = _check(tmp_path, capsys, "test-gpu", "e2e-desktop-1", "test-isolated")
    assert code == 1, out
    assert f"::error::ran in no job: {test} (deselected: marker no_accounts, runner utk)" in out


def test_a_test_every_job_deselected_by_design_is_outside_the_check(tmp_path, capsys):
    """A walkthrough video (the root conftest's video mark) and a workflow a
    test does not name run in no CI job, as no job collected them before."""
    video = "tests.test_frontend.test_walkthrough_videos::test_record_walkthrough[chromium-scene]"
    unnamed = "tests.test_frontend.test_workflows.TestWorkflowCanvas::test_node_interaction[01-vega.json-chromium]"
    _job(tmp_path, "test-gpu", _case("tests.test_frontend.test_a", "test_x[chromium]"), file="e2e.xml")
    _record(tmp_path, "test-gpu", {video: ["video", "runner desktop"], unnamed: ["only_workflows"]})
    _job(tmp_path, "test-isolated", _case("tests.test_frontend.test_a", "test_x[chromium]"), file="e2e.xml")
    _record(tmp_path, "test-isolated", {video: ["video", "marker accounts"], unnamed: ["only_workflows"]})
    code, out = _check(tmp_path, capsys, "test-gpu", "test-isolated")
    assert code == 0, out
    assert "test_walkthrough_videos" not in out
    assert "test_node_interaction" not in out
    assert "OK: every test ran in some job, except 0 known" in out


def test_an_e2e_job_without_its_record_fails_the_run(tmp_path, capsys):
    """Without the record, a test that job deselected would look like one no
    job runs, or vanish: e2e.xml and e2e.run2.xml each need theirs."""
    _job(tmp_path, "test-gpu", _case("tests.test_frontend.test_a", "test_x[chromium]"), file="e2e.xml")
    _job(tmp_path, "test-gpu", _case("tests.test_frontend.test_a", "test_x[chromium]"), file="e2e.run2.xml")
    _record(tmp_path, "test-gpu", {})
    _job(tmp_path, "test-gpu", _case("tests.sandbox_cuda", "test_mlp"), file="cuda.xml")
    _job(tmp_path, "unit", _case("tests.test_b", "test_z"), file="e2e.xml")
    code, out = _check(tmp_path, capsys, "test-gpu", "unit")
    assert code == 1, out
    assert "::error::test-gpu/e2e.run2.xml has no .deselected.json beside it" in out
    assert "test-gpu/e2e.xml" not in out
    assert "cuda.xml" not in out
    assert "unit/" not in out


def test_a_record_speaks_only_for_its_own_suites_tests(tmp_path, capsys):
    """An e2e run's record says where an e2e test runs, and any other run's
    where any other test runs. An entry of the other suite's, as a collection
    a test made with its job's --junitxml would write, is left alone."""
    e2e = "tests.test_frontend.test_a::test_gone[chromium]"
    _job(tmp_path, "unit-backend-3", _case("tests.test_b", "test_z"), file="backend-3.xml")
    _place_record(tmp_path, "unit-backend-3",
                  {e2e: ["marker accounts"], "tests.test_b::test_elsewhere": ["marker checkout"]},
                  file="backend-3.deselected.json")
    _job(tmp_path, "test-gpu", _case("tests.test_frontend.test_a", "test_x[chromium]"), file="e2e.xml")
    _record(tmp_path, "test-gpu", {"tests.test_b::test_unread": ["marker checkout"]})
    assert list(ci_never_run.deselections(tmp_path)) == [
        ("unit-backend-3", "tests.test_b::test_elsewhere", ["marker checkout"])]
    code, out = _check(tmp_path, capsys, "unit-backend-3", "test-gpu")
    assert code == 1, out
    assert "::error::ran in no job: tests.test_b::test_elsewhere (deselected: marker checkout)" in out
    assert "test_gone" not in out
    assert "test_unread" not in out


def test_a_unit_job_without_its_record_fails_the_run(tmp_path, capsys):
    """A unit job deselects the tests only another job can run: each of its
    JUnit files needs its record, a repeated run's too. Another job's needs
    none."""
    _job(tmp_path, "unit-backend-3", _case("tests.test_b", "test_z"), file="backend-3.xml")
    _place_record(tmp_path, "unit-backend-3", {}, file="backend-3.deselected.json")
    _job(tmp_path, "unit-backend-3", _case("tests.test_b", "test_z"), file="backend-3.run2.xml")
    _job(tmp_path, "unit-sandbox", _case("tests.test_s", "test_s"), file="sandbox.xml")
    _job(tmp_path, "preview-runner", _case("tests.test_p", "test_p"), file="preview-runner.xml")
    code, out = _check(tmp_path, capsys, "unit-backend-3", "unit-sandbox", "preview-runner")
    assert code == 1, out
    assert "::error::unit-backend-3/backend-3.run2.xml has no .deselected.json beside it" in out
    assert "::error::unit-sandbox/sandbox.xml has no .deselected.json beside it" in out
    assert "unit-backend-3/backend-3.xml" not in out
    assert "preview-runner/" not in out


def test_it_names_the_reasons_outside_every_ci_run_as_stacks_does():
    """The script cannot import selection.py or stacks.py (it runs where
    pytest may not be), so it names the same reasons and record itself."""
    from utk_curio.backend.tests import selection
    from utk_curio.backend.tests.test_frontend import stacks

    assert tuple(ci_never_run.NOT_APPLICABLE) == tuple(stacks.NOT_APPLICABLE)
    assert tuple(ci_never_run.NOT_APPLICABLE) == tuple(selection.NOT_APPLICABLE)
    assert ci_never_run.RECORD == selection.RECORD == ".deselected.json"


def test_a_skip_for_an_outside_site_fails_the_run(tmp_path, capsys):
    """No test reaches PyPI or any other outside site: what a test needs is
    made or recorded before the run. A test that skips because one did not
    answer ran nowhere, and fails the run."""
    _job(tmp_path, "unit", _case("tests.test_frontend.test_library_install_integration", "test_i",
                                 skipped="no PyPI access from the backend: Could not find a version"))
    code, out = _check(tmp_path, capsys, "unit")
    assert code == 1, out
    assert ("::error::ran in no job: tests.test_frontend.test_library_install_integration::test_i "
            "(no PyPI access from the backend: Could not find a version)") in out


def test_nothing_is_checked_without_every_jobs_results(tmp_path, capsys):
    _job(tmp_path, "unit", _case("tests.test_a", "test_x", skipped="needs a checkout"))
    code, out = _check(tmp_path, capsys, "unit", "gpu")
    assert code == 0
    assert "not checked: no results from gpu" in out


def test_an_at_sign_inside_the_parameters_stays_in_the_id(tmp_path, capsys):
    """Only xdist's trailing ``@<group>`` goes: ``[curio.builtin@1]`` and
    ``[curio.builtin@2]`` are two tests, and the second one ran nowhere."""
    _job(tmp_path, "unit", _case("tests.test_a", "test_x[curio.builtin@1]"),
         _case("tests.test_a", "test_x[curio.builtin@2]", skipped="needs a checkout"))
    _job(tmp_path, "gpu", _case("tests.test_a", "test_x[curio.builtin@2]@test_a", skipped="needs a checkout"))
    code, out = _check(tmp_path, capsys, "unit", "gpu")
    assert code == 1
    assert "::error::ran in no job: tests.test_a::test_x[curio.builtin@2] (needs a checkout)" in out
    assert "curio.builtin@1" not in out


def _jest(root, job, *assertions, file="jest.json"):
    """Jest's --json output for one file, as a runner's checkout names it."""
    folder = root / f"ci-inputs-{job}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / file).write_text(json.dumps({"testResults": [{
        "name": "/home/runner/work/curio/curio/utk_curio/frontend/urban-workflows/src/tests/a.test.ts",
        "assertionResults": [{"ancestorTitles": ["the panel"], "title": title, "status": status}
                             for title, status in assertions],
    }]}), encoding="utf-8")


def test_a_jest_test_every_run_skipped_fails_the_run(tmp_path, capsys):
    _job(tmp_path, "unit", _case("tests.test_a", "test_x"))
    _jest(tmp_path, "jest", ("opens", "passed"), ("closes", "pending"))
    code, out = _check(tmp_path, capsys, "unit")
    assert code == 1
    assert "::error::ran in no job: src/tests/a.test.ts::the panel > closes (pending)" in out
    assert "opens" not in out


def _compare(capsys, before, after):
    code = ci_never_run.main(["--compare", str(before), str(after)])
    return code, capsys.readouterr().out


def _section(out, number):
    """The lines of one numbered list in the comparison."""
    start = out.index(f"\n{number}. ")
    end = out.find(f"\n{number + 1}. ", start + 1)
    return out[start:end if end > 0 else len(out)]


def test_the_same_tests_in_other_parts_compare_clean(tmp_path, capsys):
    """Ten e2e parts against fourteen, and two backend parts against four, with
    the same tests: no difference. A later run of a repeated suite is not read."""
    before, after = tmp_path / "before", tmp_path / "after"
    _job(before, "unit-backend-1", _case("tests.test_a", "test_x"), _case("tests.test_b", "test_y"))
    _job(before, "unit-backend-2", _case("tests.test_c", "test_z", skipped="needs auth"))
    _job(before, "e2e-desktop-10", _case("tests.test_frontend.test_e", "test_e[chromium]"))
    _job(before, "test-gpu", _case("tests.test_frontend.test_g", "test_g[chromium]@test_g"))
    _jest(before, "jest", ("opens", "passed"))
    _job(after, "unit-backend-4", _case("tests.test_a", "test_x"))
    _job(after, "unit-backend-3", _case("tests.test_b", "test_y"))
    _job(after, "unit-backend-1", _case("tests.test_c", "test_z", skipped="needs auth"))
    _job(after, "e2e-desktop-14", _case("tests.test_frontend.test_e", "test_e[chromium]"))
    _job(after, "e2e-desktop-14", _case("tests.test_frontend.test_e", "test_e[chromium]",
                                        skipped="a repeat's second run"), file="e2e.run2.xml")
    _job(after, "test-gpu", _case("tests.test_frontend.test_g", "test_g[chromium]@test_g"))
    _jest(after, "jest", ("opens", "passed"))
    _jest(after, "jest", ("opens", "failed"), file="jest.run2.json")
    code, out = _compare(capsys, before, after)
    assert code == 0, out
    assert "Same tests in both runs, with the same outcomes, skip reasons and runners." in out


def test_a_comparison_lists_the_four_differences(tmp_path, capsys):
    before, after = tmp_path / "before", tmp_path / "after"
    _job(before, "unit-backend-1",
         _case("tests.test_a", "test_gone"),
         _case("tests.test_a", "test_now_skips"),
         _case("tests.test_a", "test_reason", skipped="no checkout"),
         _case("tests.test_a", "test_x[curio.builtin@1]"),
         _case("tests.test_a", "test_x[curio.builtin@2]"))
    _job(before, "test-gpu", _case("tests.test_frontend.test_m", "test_m[chromium]@test_m"))
    _jest(before, "jest", ("opens", "passed"))
    _job(after, "unit-backend-2",
         _case("tests.test_a", "test_new"),
         _case("tests.test_a", "test_now_skips", skipped="no WebGPU adapter"),
         _case("tests.test_a", "test_reason", skipped="no auth"),
         _case("tests.test_a", "test_x[curio.builtin@1]"),
         _case("tests.test_a", "test_x[curio.builtin@2]", skipped="needs auth"))
    _job(after, "e2e-desktop-3", _case("tests.test_frontend.test_m", "test_m[chromium]"))
    _jest(after, "jest", ("opens", "pending"))
    code, out = _compare(capsys, before, after)
    assert code == 1
    only = _section(out, 1)
    assert "1. In one run only: 2" in only
    assert "only before [unit-backend] tests.test_a::test_gone (passed)" in only
    assert "only after  [unit-backend] tests.test_a::test_new (passed)" in only
    changed = _section(out, 2)
    assert "2. Outcome changed: 3" in changed
    # No skip reason excuses a difference here.
    assert "[unit-backend] tests.test_a::test_now_skips: passed -> skipped (no WebGPU adapter)" in changed
    assert "[unit-backend] tests.test_a::test_x[curio.builtin@2]: passed -> skipped (needs auth)" in changed
    assert "[jest] src/tests/a.test.ts::the panel > opens: passed -> skipped (pending)" in changed
    assert "curio.builtin@1" not in out
    reasons = _section(out, 3)
    assert "3. Skip reason changed: 1" in reasons
    assert "[unit-backend] tests.test_a::test_reason\n      before: no checkout\n      after:  no auth" in reasons
    moved = _section(out, 4)
    assert "4. Moved between the GPU job and a CPU job: 1" in moved
    assert "tests.test_frontend.test_m::test_m[chromium]: GPU -> CPU" in moved


def test_a_comparison_names_a_job_with_no_results_and_a_test_run_twice(tmp_path, capsys):
    before, after = tmp_path / "before", tmp_path / "after"
    _job(before, "e2e-desktop-1", _case("tests.test_frontend.test_e", "test_e[chromium]"))
    _job(before, "test-isolated", _case("tests.test_frontend.test_e", "test_e[chromium]"))
    _job(after, "e2e-desktop-1", _case("tests.test_frontend.test_e", "test_e[chromium]"))
    _job(after, "e2e-desktop-2", _case("tests.test_frontend.test_e", "test_e[chromium]"))
    code, out = _compare(capsys, before, after)
    assert code == 1
    assert "::warning::no test-isolated results in the after run" in out
    assert "only before [test-isolated] tests.test_frontend.test_e::test_e[chromium] (passed)" in out
    assert ("after: [e2e] tests.test_frontend.test_e::test_e[chromium] in e2e-desktop-1, e2e-desktop-2"
            in out)


def test_a_skip_that_became_a_deselection_by_a_marker_is_listed_apart(tmp_path, capsys):
    """A test its stack could not run skipped before and is deselected by its
    marker after, in the same job: no difference. One that the job deselected
    for another reason is still one."""
    before, after = tmp_path / "before", tmp_path / "after"
    accounts = "tests.test_frontend.test_auth_flow::test_signin[chromium]"
    stress = "tests.test_frontend.test_stress_browser.TestBrowserStressTier::test_concurrent_autark_users[chromium]"
    elsewhere = "tests.test_frontend.test_e::test_e[chromium]"
    _job(before, "test-isolated", _case("tests.test_frontend.test_auth_flow", "test_signin[chromium]",
                                        skipped="needs auth"),
         _case("tests.test_frontend.test_e", "test_e[chromium]", skipped="needs auth"))
    _job(before, "test-gpu", _case("tests.test_frontend.test_stress_browser.TestBrowserStressTier",
                                   "test_concurrent_autark_users[chromium]", skipped="CURIO_STRESS is not 1"),
         _case("tests.test_frontend.test_g", "test_g[chromium]"))
    _job(after, "test-isolated", _case("tests.test_frontend.test_f", "test_f[chromium]"), file="e2e.xml")
    _record(after, "test-isolated", {accounts: ["marker accounts"], elsewhere: ["part"]})
    _job(after, "test-gpu", _case("tests.test_frontend.test_g", "test_g[chromium]"), file="e2e.xml")
    _record(after, "test-gpu", {stress: ["marker stress"]})
    code, out = _compare(capsys, before, after)
    assert code == 1, out
    apart = out[out.index("\nNot a difference: 2 test(s)"):]
    assert f"[test-isolated] {accounts}: skipped (needs auth) -> deselected (marker accounts)" in apart
    assert f"[e2e] {stress}: skipped (CURIO_STRESS is not 1) -> deselected (marker stress)" in apart
    only = _section(out, 1)
    assert "1. In one run only: 2" in only
    assert f"only before [test-isolated] {elsewhere} (skipped)" in only
    assert "only after  [test-isolated] tests.test_frontend.test_f::test_f[chromium] (passed)" in only
