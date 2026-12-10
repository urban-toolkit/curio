#!/usr/bin/env python3
"""Fail a CI run in which some test ran in no job at all, or compare two runs.

    python scripts/ci_never_run.py <downloaded ci-inputs-* artifacts dir> <job>...
    python scripts/ci_never_run.py --compare <before dir> <after dir>

Each job leaves out the tests it cannot run, and another job runs them: the
isolated stack boots without auth, the unit container has no checkout around
it, and so on. A test that no job ran was checked nowhere, however green the
run looks. This reads every job's results (JUnit, and Jest's JSON) and lists
the tests no job ran.

A job deselects the tests it cannot run and writes, beside its JUnit, every
test it deselected and why: an e2e job by the kind of stack it is against
(the markers and -m rule of utk_curio/backend/tests/test_frontend/stacks.py),
whose e2e.xml's record is e2e.deselected.json, and every other pytest run by
where it is (utk_curio/backend/tests/places.py), as unit-backend-3's
backend-3.deselected.json. A record speaks for the tests of its own suite:
an e2e record (e2e*.deselected.json) for the e2e tests, every other record for
every other test. A test no job ran is one some job skipped, or one every job
that collected it deselected while at least one of them gave only reasons of
its own (a marker, the GPU or CPU runner, another part). A test every job
deselected for a reason outside every CI run (NOT_APPLICABLE: a root opt-in
mark, a workflow its test does not name, a pick) is outside the check, as a
test no job collects is. It exits 1:

1. for an e2e job's e2e JUnit, or a unit job's JUnit, without that record;
2. for any test that skipped or xfailed in any job that sends its results to
   the report, Jest's among them (test-gpu-stress's browser tier sends none):
   a test is deselected where its job cannot run it, and fails where it runs;
3. for a test that ran in no job and is not in KNOWN.

KNOWN holds the tests that still run nowhere, each under the reason it gives.
Make one run and delete its line; never add a line. No test reaches an
outside site or PyPI, so no skip waits on one.

The check needs every job's results: a job that sent none would make every
test only it runs look unrun. So each <job> named on the command line must
have its ci-inputs-<job> results, or nothing is checked (a re-mint run, a
scheduled run, or a job that died before uploading). A filtered run, which
starts only the jobs that hold a selected test, is checked by
scripts/ci_selected_tests.py instead.

--compare reads two runs' downloaded ci-inputs-* folders (main's run and a
PR's run, say; issue-audit/backlog-triage-v15/fetch_run.sh downloads one) and
lists, test by test, what differs between them. A main run that passed by a
link (its `tested-by` artifact) has no ci-inputs of its own: download those of
the run it names, which tested the same tree.

1. tests that ran in one run and not the other;
2. tests whose outcome changed (passed, failed, error, skipped, xfail);
3. tests skipped in both runs, for a different reason;
4. e2e tests that moved between the GPU job (test-gpu) and a CPU job
   (e2e-desktop-*).

The parts of a split suite count as one job, so a test that moved from
e2e-desktop-3 to e2e-desktop-11, or from unit-backend-1 to unit-backend-4, is
no difference. Only each job's first run is read, not the .runN files of a
`repeat` dispatch. It exits 1 when any list has an entry. A test the before
run skipped and the after run's same job deselected by a marker is not in
list 1: it is listed apart, as what a job that cannot run a test does now.
"""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from utk_curio.backend.tests.parts import case_key  # noqa: E402

#: The e2e suite's tests, by the start of their ids.
_E2E = "tests.test_frontend."
KNOWN = {
    # Recordings and the browser stress tier: CURIO_STRESS=1.
    *(f"{_E2E}test_stress_tour_video.TestCurioStressTour::test_chapter_{chapter}[chromium]"
      for chapter in ("access", "agents", "canvas", "data", "nodes", "views")),
    f"{_E2E}test_user_stress_video.TestSessionAbuse::test_abuse[chromium]",
    f"{_E2E}test_user_stress_video.TestSessionExtending::test_extending[chromium]",
    f"{_E2E}test_user_stress_video.TestSessionFirstHour::test_first_hour[chromium]",
    f"{_E2E}test_user_stress_video.TestSessionMapsAndInteraction::test_maps_and_interaction[chromium]",
    f"{_E2E}test_user_stress_video.TestSessionRealData::test_real_data[chromium]",
    f"{_E2E}test_stress_browser.TestBrowserStressTier::test_concurrent_autark_users[chromium]",
    # The feature tour (CURIO_TOUR=1) and the screenshot gallery (CURIO_UI_GALLERY=1).
    f"{_E2E}test_feature_tour_video::test_record_feature_tour[chromium]",
    f"{_E2E}test_ui_surface_gallery::test_gallery_canvas_and_drawers[chromium]",
    f"{_E2E}test_ui_surface_gallery::test_gallery_modals[chromium]",
    f"{_E2E}test_ui_surface_gallery::test_gallery_pages[chromium]",
    # A stack started with --no-project (CURIO_E2E_STACK=no-project, stacks.py).
    f"{_E2E}test_no_project_menu::test_file_menu_has_no_orphan_divider_in_no_project_mode[chromium]",
    f"{_E2E}test_no_project_menu::test_file_menu_hides_project_entries_in_no_project_mode[chromium]",
}

#: The record of the tests a run deselected, beside its JUnit (selection.py).
RECORD = ".deselected.json"

#: Deselection reasons outside every CI run, as selection.py's NOT_APPLICABLE
#: names them: the root conftest's opt-in marks (video, examples, live_eval),
#: a test_workflows test's workflow it does not name, and a pick of an opt-in
#: suite's recordings.
NOT_APPLICABLE = ("video", "examples", "live_eval", "only_workflows", "picked")

#: A later run of a repeated suite (scripts/ci_repeat.sh): e2e.run2.xml, jest.run3.json.
REPEAT_RUN = re.compile(r"\.run\d+$")

#: Outcomes from best to worst. A test written twice in one job (a failure,
#: then an error in teardown) keeps the worse.
RANK = {"passed": 0, "xfail": 1, "skipped": 2, "error": 3, "failed": 4}

#: Jest's statuses that are not a pass or a failure.
JEST_PASSED = {"passed", "focused"}


def _key(case) -> str:
    """One id per test across jobs (parts.case_key)."""
    return case_key(case.get("classname") or "", case.get("name") or "")


def _junit_results(path: Path):
    """(test id, outcome, skip reason) for each test case in one JUnit file."""
    for case in ET.parse(path).getroot().iter("testcase"):
        reason = ""
        skipped = case.find("skipped")
        if case.find("failure") is not None:
            outcome = "failed"
        elif case.find("error") is not None:
            outcome = "error"
        elif skipped is not None:
            outcome = "xfail" if skipped.get("type") == "pytest.xfail" else "skipped"
            lines = (skipped.get("message") or skipped.text or "").strip().splitlines()
            reason = lines[0][:200] if lines else ""
        else:
            outcome = "passed"
        yield _key(case), outcome, reason


def _jest_results(path: Path):
    """The same for Jest's --json output, a test named by its file and titles.

    The file is named from the frontend's folder, since the checkout's root
    differs between GitHub-hosted and self-hosted runners.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    for result in data.get("testResults") or []:
        file = (result.get("name") or "").split("/urban-workflows/", 1)[-1]
        for assertion in result.get("assertionResults") or []:
            status = assertion.get("status") or ""
            title = " > ".join([*(assertion.get("ancestorTitles") or []), assertion.get("title") or ""])
            if status in JEST_PASSED:
                yield f"{file}::{title}", "passed", ""
            elif status == "failed":
                yield f"{file}::{title}", "failed", ""
            else:
                yield f"{file}::{title}", "skipped", status


def results(root: Path, first_run_only: bool = False):
    """(job, test id, outcome, skip reason) for every test in every job's results."""
    for path in sorted(root.glob("ci-inputs-*/*")):
        if first_run_only and REPEAT_RUN.search(path.stem):
            continue
        if path.suffix == ".xml":
            read = _junit_results
        elif path.suffix == ".json" and path.name.startswith("jest"):
            read = _jest_results
        else:
            continue
        try:
            rows = list(read(path))
        except (ET.ParseError, ValueError, OSError):
            continue
        job = path.parent.name[len("ci-inputs-"):]
        for test, outcome, reason in rows:
            yield job, test, outcome, reason


def outcomes(root: Path, first_run_only: bool = False):
    """test id -> {"ran": set of jobs, "skipped": {job: reason}, "outcome": {job: outcome}}.

    An xfail counts as skipped, under its reason.
    """
    seen = defaultdict(lambda: {"ran": set(), "skipped": {}, "outcome": {}})
    for job, test, outcome, reason in results(root, first_run_only):
        entry = seen[test]
        if outcome in ("skipped", "xfail"):
            entry["skipped"][job] = reason
        else:
            entry["ran"].add(job)
        known = entry["outcome"].get(job)
        if known is None or RANK[outcome] > RANK[known]:
            entry["outcome"][job] = outcome
    return seen


def is_e2e_job(job: str) -> bool:
    """Whether *job* runs the e2e suite, and so records what it deselected."""
    return job in ("test-gpu", "test-isolated") or job.startswith("e2e-desktop-")


def is_e2e_test(test: str) -> bool:
    """Whether the test of id *test* is an e2e test (stacks.py judges those)."""
    return test.startswith(_E2E)


def is_jest_test(test: str) -> bool:
    """Whether the test of id *test* is a Jest test, named by its file's path."""
    return "/" in test.partition("::")[0]


def deselections(root: Path, first_run_only: bool = False):
    """(job, test id, reasons) for every test a run recorded as deselected.

    A record speaks for the tests of its own suite: an e2e run's record
    (e2e*.deselected.json, stacks.py) for the e2e tests, any other
    (places.py) for every other test. An entry of the other suite's, as a
    collection a test made with its job's --junitxml would write, says
    nothing of where that test runs.
    """
    for path in sorted(root.glob(f"ci-inputs-*/*{RECORD}")):
        stem = path.name[:-len(RECORD)]
        if first_run_only and REPEAT_RUN.search(stem):
            continue
        job = path.parent.name[len("ci-inputs-"):]
        e2e = stem.startswith("e2e")
        try:
            recorded = json.loads(path.read_text(encoding="utf-8")).get("deselected") or {}
        except (ValueError, OSError):
            continue
        for test, reasons in recorded.items():
            if is_e2e_test(test) == e2e:
                yield job, test, list(reasons)


def unrecorded(root: Path, jobs) -> list[str]:
    """The JUnit files among *jobs*' results that have no record beside them:
    an e2e job's e2e*.xml (stacks.py), and every one of a unit job's
    (places.py), which deselects the tests only other jobs can run."""
    missing = []
    for job in jobs:
        if is_e2e_job(job):
            pattern = "e2e*.xml"
        elif job.startswith("unit-"):
            pattern = "*.xml"
        else:
            continue
        for junit in sorted((root / f"ci-inputs-{job}").glob(pattern)):
            if not junit.with_name(f"{junit.stem}{RECORD}").is_file():
                missing.append(f"{job}/{junit.name}")
    return missing


def skips(seen) -> list[tuple[str, str, str]]:
    """(test, job, reason) for every test a job skipped or xfailed, Jest's among them."""
    return sorted((test, job, reason) for test, entry in seen.items()
                  for job, reason in entry["skipped"].items())


def never_skipped(test: str) -> str:
    """What becomes of *test* where it cannot run, for the error a skip of it is."""
    if is_e2e_test(test):
        return ("an e2e test is deselected where its stack cannot run it, and fails where it "
                "runs, never skipped (stacks.py)")
    if is_jest_test(test):
        return "a Jest test passes or fails, never skipped"
    return ("a test is deselected where its place cannot run it, and fails where it runs, "
            "never skipped (places.py)")


def outside_every_ci_run(records) -> bool:
    """Whether every job that deselected a test gave a reason outside every CI
    run (NOT_APPLICABLE); *records* maps each such job to its reasons."""
    return all(set(reasons) & set(NOT_APPLICABLE) for reasons in records.values())


def never_ran(seen, deselected) -> dict[str, dict[str, str]]:
    """test id -> {job: why} for each test no job ran, by the module doc's rule.

    *deselected* maps a test to {job: reasons} (``deselections``). A test no
    JUnit holds is left out when every job that deselected it gave a reason
    outside every CI run (``outside_every_ci_run``).
    """
    never = {}
    for test in sorted(set(seen) | set(deselected)):
        entry = seen.get(test)
        if entry and entry["ran"]:
            continue
        records = deselected.get(test, {})
        if not entry and outside_every_ci_run(records):
            continue
        why = dict(entry["skipped"]) if entry else {}
        for job, reasons in sorted(records.items()):
            why.setdefault(job, "deselected: " + ", ".join(reasons))
        never[test] = why
    return never


def kind_of(job: str) -> str:
    """The job a part belongs to: every e2e job is "e2e", unit-backend-3 is "unit-backend"."""
    if job == "test-gpu" or job.startswith("e2e-desktop-"):
        return "e2e"
    return re.sub(r"-\d+$", "", job)


def _by_kind(seen) -> dict:
    """(kind, test id) -> {"jobs", "outcome", "reason", "runners"} for one run."""
    table = {}
    for test, entry in seen.items():
        for job in sorted(entry["outcome"]):
            outcome = entry["outcome"][job]
            row = table.setdefault((kind_of(job), test),
                                   {"jobs": [], "outcome": outcome, "reason": "", "runners": set()})
            row["jobs"].append(job)
            if RANK[outcome] > RANK[row["outcome"]]:
                row["outcome"] = outcome
            if job in entry["skipped"] and not row["reason"]:
                row["reason"] = entry["skipped"][job]
            if kind_of(job) == "e2e":
                row["runners"].add("GPU" if job == "test-gpu" else "CPU")
    return table


def _deselected_by_kind(root: Path) -> dict:
    """(kind, test id) -> the reasons a run's jobs of that kind deselected it for."""
    table = {}
    for job, test, reasons in deselections(root, first_run_only=True):
        table.setdefault((kind_of(job), test), set()).update(reasons)
    return table


def compare(before: Path, after: Path) -> dict:
    """What differs between two runs' results, test by test (see the module doc)."""
    old = _by_kind(outcomes(before, first_run_only=True))
    new = _by_kind(outcomes(after, first_run_only=True))
    both = sorted(set(old) & set(new))
    old_kinds, new_kinds = {kind for kind, _ in old}, {kind for kind, _ in new}
    dropped = _deselected_by_kind(after)
    # Skipped before, and deselected by a marker in the same job after.
    deselected = sorted(key for key in set(old) - set(new) if old[key]["outcome"] == "skipped"
                        and any(reason.startswith("marker ") for reason in dropped.get(key, ())))
    return {
        "only_before": sorted((key, old[key]["outcome"]) for key in set(old) - set(new) - set(deselected)),
        "only_after": sorted((key, new[key]["outcome"]) for key in set(new) - set(old)),
        "deselected": [(key, old[key]["reason"], sorted(dropped[key])) for key in deselected],
        "outcome": [(key, old[key]["outcome"], new[key]["outcome"], old[key]["reason"] or new[key]["reason"])
                    for key in both if old[key]["outcome"] != new[key]["outcome"]],
        "reason": [(key, old[key]["reason"], new[key]["reason"]) for key in both
                   if old[key]["outcome"] == new[key]["outcome"] and old[key]["reason"] != new[key]["reason"]],
        "moved": [(key[1], old[key]["runners"], new[key]["runners"]) for key in both
                  if key[0] == "e2e" and old[key]["runners"] != new[key]["runners"]],
        # Not one of the four lists, but what explains them: a job with no
        # results in one run, and a test one run ran in two parts of a job.
        "no_results": [("before", kind) for kind in sorted(new_kinds - old_kinds)]
                      + [("after", kind) for kind in sorted(old_kinds - new_kinds)],
        "twice": [(run, key, table[key]["jobs"]) for run, table in (("before", old), ("after", new))
                  for key in sorted(table) if len(table[key]["jobs"]) > 1],
        "counts": (len(old), len(new)),
    }


def _runners(runners) -> str:
    return " and ".join(sorted(runners)) or "nowhere"


def print_comparison(before: Path, after: Path) -> int:
    found = compare(before, after)
    print(f"before: {before} ({found['counts'][0]} tests by job)")
    print(f"after:  {after} ({found['counts'][1]} tests by job)")
    for run, kind in found["no_results"]:
        print(f"::warning::no {kind} results in the {run} run: its tests show as in one run only")
    only = [("before", key, outcome) for key, outcome in found["only_before"]]
    only += [("after", key, outcome) for key, outcome in found["only_after"]]
    print(f"\n1. In one run only: {len(only)}")
    for run, (kind, test), outcome in only:
        print(f"   only {run:<6} [{kind}] {test} ({outcome})")
    print(f"\n2. Outcome changed: {len(found['outcome'])}")
    for (kind, test), was, now, reason in found["outcome"]:
        print(f"   [{kind}] {test}: {was} -> {now}" + (f" ({reason})" if reason else ""))
    print(f"\n3. Skip reason changed: {len(found['reason'])}")
    for (kind, test), was, now in found["reason"]:
        print(f"   [{kind}] {test}\n      before: {was}\n      after:  {now}")
    print(f"\n4. Moved between the GPU job and a CPU job: {len(found['moved'])}")
    for test, was, now in found["moved"]:
        print(f"   {test}: {_runners(was)} -> {_runners(now)}")
    if found["twice"]:
        print(f"\nAlso: {len(found['twice'])} test(s) ran in more than one part of a job")
        for run, (kind, test), jobs in found["twice"]:
            print(f"   {run}: [{kind}] {test} in {', '.join(jobs)}")
    if found["deselected"]:
        print(f"\nNot a difference: {len(found['deselected'])} test(s) skipped before, "
              "deselected by a marker after (stacks.py, places.py)")
        for (kind, test), reason, reasons in found["deselected"]:
            print(f"   [{kind}] {test}: skipped ({reason}) -> deselected ({', '.join(reasons)})")
    differences = len(only) + len(found["outcome"]) + len(found["reason"]) + len(found["moved"])
    if differences or found["twice"] or found["no_results"]:
        print(f"\n{differences} difference(s)")
        return 1
    print("\nSame tests in both runs, with the same outcomes, skip reasons and runners"
          + (", but those deselected above." if found["deselected"] else "."))
    return 0


def main(argv) -> int:
    if len(argv) == 3 and argv[0] == "--compare":
        return print_comparison(Path(argv[1]), Path(argv[2]))
    if len(argv) < 2 or argv[0].startswith("--"):
        print(__doc__, file=sys.stderr)
        return 2
    root, jobs = Path(argv[0]), argv[1:]
    missing = [job for job in jobs if not any((root / f"ci-inputs-{job}").glob("*.xml"))]
    if missing:
        print(f"not checked: no results from {', '.join(missing)}")
        return 0

    failed = False
    for name in unrecorded(root, jobs):
        print(f"::error::{name} has no {RECORD} beside it (selection.py): the tests that job "
              "deselected cannot be told from tests no job runs")
        failed = True
    seen = outcomes(root)
    skipped = skips(seen)
    for test, job, reason in skipped:
        print(f"::error::{test} skipped in {job} ({reason}): {never_skipped(test)}")
    e2e = sum(1 for test, _, _ in skipped if is_e2e_test(test))
    deselected = defaultdict(dict)
    for job, test, reasons in deselections(root):
        deselected[test][job] = reasons
    never = never_ran(seen, deselected)
    unknown = sorted(test for test in never if test not in KNOWN)
    for test in sorted(never):
        reason = next(iter(never[test].values()))
        level = "error" if test in unknown else "notice"
        print(f"::{level}::ran in no job: {test} ({reason})")
    stale = sorted(KNOWN - set(never))
    if stale:
        print(f"{len(stale)} test(s) in KNOWN now run or are gone; delete their lines:")
        for test in stale:
            print(f"  {test}")
    if unknown:
        print(f"{len(unknown)} test(s) ran in no job. Make each one run in a job "
              "that can run it, or delete it.")
        failed = True
    if e2e:
        print(f"{e2e} e2e skip(s). Mark the test with what its stack needs, or make it "
              "fail (utk_curio/backend/tests/test_frontend/stacks.py).")
        failed = True
    if len(skipped) > e2e:
        print(f"{len(skipped) - e2e} other skip(s). Mark the test with what its job needs, or make "
              "it fail (utk_curio/backend/tests/places.py); a Jest test passes or fails.")
        failed = True
    if failed:
        return 1
    print(f"OK: every test ran in some job, except {len(never)} known")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
