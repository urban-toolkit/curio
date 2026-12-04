"""The guide recorder's dry take (test_frontend/guide_media/problems.py): a
step that fails is a problem and the scene's next step runs, the third in a
row ends the scene, the soft checks say what they see, and the files name
each problem and the scenes that did not run. Stand-ins for the page, the
pointer and the scene: no browser and no display."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests.test_frontend import guide_media_scenes as gms
from utk_curio.backend.tests.test_frontend.guide_media import driver as drv
from utk_curio.backend.tests.test_frontend.guide_media import problems as pr
from utk_curio.backend.tests.test_frontend.guide_media import take_scores
from utk_curio.backend.tests.test_frontend.guide_media.scenes import menu_item


class Page:
    """A page that takes no screenshot and finds nothing."""

    def screenshot(self, **_):
        raise RuntimeError("no browser here")

    def evaluate(self, *_, **__):
        return []


class Overlaid(Page):
    """A page whose target lies under another control's tooltip card, the
    cursor resting on an icon-only control that no tooltip names."""

    BOX = {"x": 100.0, "y": 40.0, "w": 80.0, "h": 24.0}

    def locator(self, _selector):
        return self

    @property
    def first(self):
        return self

    def evaluate(self, js, *_, **__):
        if js == pr.OVER_JS:
            return {"box": self.BOX, "covered": [],
                    "tooltips": [{"text": "Dataflow Builder", "box": {"x": 90.0, "y": 30.0, "w": 140.0, "h": 30.0}}]}
        if js == pr.ICON_REST_JS:
            return {"control": "button.close", "text": "", "icon_only": True, "aria_label": "Close",
                    "data_tooltip": None, "named": False, "on_screen": []}
        if js == pr.BOX_JS:
            return self.BOX
        return []


class Pointer:
    def __init__(self):
        self.log: list = []
        self.buttons: list = []

    def position(self):
        return 200, 100

    def release(self, button=1):
        self.buttons.append([time.monotonic(), "release", button])
        return time.monotonic()


class Checks:
    """The scene's checks: ``holds`` holds, ``fails`` has seen what cannot
    change, and any other is the job's time limit."""

    ids: dict = {}

    def check(self, name, page, args):
        if name == "holds":
            return True
        if name == "fails":
            raise drv.TakeFailed("the node's run ended in an error")
        raise KeyboardInterrupt


class FourFailing:
    """A scene's code: four steps that fail."""

    def record(self, d):
        for name in ("one", "two", "three", "four"):
            d.cut("fails", name=name)


class RaisesBetweenSteps:
    """A scene's code that raises between two steps, as build's does when
    its drop failed and no node holds the role it reads next."""

    def record(self, d):
        d.cut("holds", name="the drop")
        raise KeyError("loader")


def dry(tmp_path, *, deadline=None, page=None):
    problems = pr.Problems("scene", tmp_path, work=tmp_path / "work", deadline=deadline)
    d = drv.Driver(page or Page(), Pointer(), None, scene=Checks(), mode="record", origin=(10, 20), scale=2,
                   css_size=(1280, 752), video=False, stills=tmp_path / "stills", work=tmp_path / "work",
                   problems=problems)
    return d, problems


def test_a_failed_step_is_a_problem_and_the_next_step_runs(tmp_path):
    d, problems = dry(tmp_path)
    d.cut("fails", name="the load")
    d.wait("holds", name="the table")
    assert [rec["name"] for rec in d.records] == ["the load", "the table"]
    assert "error" in d.records[0] and "error" not in d.records[1]
    [item] = problems.items
    assert (item["kind"], item["phase"], item["step"], item["step_name"], item["step_kind"]) == (
        "error", "step", 0, "the load", "cut")
    assert "the node's run ended in an error" in item["message"]
    assert item["pointer"] == {"screen": [200, 100], "css": [95.0, 40.0]}
    assert item["screenshot"] is None and "screenshot" in item["evidence_errors"]
    assert problems.in_a_row == [] and problems.ended is None


def test_any_exception_a_step_raises_is_a_problem(tmp_path):
    d, problems = dry(tmp_path)
    d.still("map", {}, name="the map's still")
    [item] = problems.items
    assert (item["kind"], item["step_kind"]) == ("error", "still")
    assert item["message"] == "RuntimeError('no browser here')"


def test_the_third_failed_step_in_a_row_ends_the_scene(tmp_path):
    d, problems = dry(tmp_path)
    d.cut("fails", name="one")
    d.cut("fails", name="two")
    with pytest.raises(pr.SceneEnded, match=r"3 failed steps in a row, steps \[0, 1, 2\]"):
        d.cut("fails", name="three")
    assert [item["step"] for item in problems.items] == [0, 1, 2]


def test_a_step_that_passes_breaks_the_row(tmp_path):
    d, problems = dry(tmp_path)
    for check in ("fails", "fails", "holds", "fails", "fails", "holds"):
        d.cut(check)
    assert [item["step"] for item in problems.items] == [0, 1, 3, 4]
    assert problems.in_a_row == []


def test_the_jobs_time_limit_is_no_problem(tmp_path):
    d, problems = dry(tmp_path)
    with pytest.raises(KeyboardInterrupt):
        d.cut("stops", name="the run")
    problems.take_stopped(KeyboardInterrupt(), d.page, d)
    assert problems.items == []
    assert problems.ended == {"why": "the job's time limit interrupted it", "after_step": {"index": 0, "name": "the run"}}


def test_the_runs_deadline_ends_the_scene_before_its_next_step(tmp_path):
    d, problems = dry(tmp_path, deadline=time.monotonic() - 1)
    with pytest.raises(pr.SceneEnded, match=r"the run's time ran out before step 0 \(first\)"):
        d.cut("holds", name="first")
    assert d.records == []


def test_a_scene_ends_at_its_third_failed_step_in_a_row(tmp_path):
    d, problems = dry(tmp_path)
    problems.record(FourFailing(), d)
    assert [rec["name"] for rec in d.records] == ["one", "two", "three"]
    assert problems.ended == {"why": "3 failed steps in a row, steps [0, 1, 2]",
                              "after_step": {"index": 2, "name": "three"}}
    problems.at_end(d)
    assert len(problems.items) == 3


def test_scene_code_that_raises_between_steps_is_a_problem_and_ends_the_scene(tmp_path):
    d, problems = dry(tmp_path)
    problems.record(RaisesBetweenSteps(), d)
    [item] = problems.items
    assert (item["kind"], item["phase"], item["step"]) == ("error", "scene code", None)
    assert item["step_name"] == "between steps, after step 0 (the drop)"
    assert item["message"] == "the scene's own code raised after step 0 (the drop): KeyError('loader')"
    assert problems.ended == {"why": "the scene's own code raised after step 0 (the drop)",
                              "after_step": {"index": 0, "name": "the drop"}}


def test_a_setup_that_fails_is_a_problem(tmp_path):
    problems = pr.Problems("scene", tmp_path)
    problems.take_stopped(AssertionError("no copy of example 11"), Page(), None)
    [item] = problems.items
    assert (item["kind"], item["phase"], item["step_name"]) == ("error", "setup", "setup")
    assert item["message"] == "the setup off camera failed: no copy of example 11"
    assert problems.ended == {"why": "the setup off camera failed", "after_step": None}


def test_a_wait_over_three_seconds_is_soft_and_a_cut_is_not(tmp_path):
    d, problems = dry(tmp_path)
    rec = {"index": 4, "name": "the table", "kind": "wait", "marks": {"wait": [10.0, 14.5]}, "cut": True}
    problems.passed(d, {"kind": "wait", "wait": {"check": "table_shown"}}, rec)
    problems.passed(d, {"kind": "cut", "wait": {"check": "run_done"}}, dict(rec, index=5, kind="cut"))
    [item] = problems.items
    assert (item["kind"], item["step"]) == ("soft", 4)
    assert item["message"] == "the wait for table_shown took 4.5 s, over 3 s: a take would cut it"


def test_a_target_under_a_tooltip_card_and_an_icon_no_tooltip_names_are_soft(tmp_path):
    d, problems = dry(tmp_path, page=Overlaid())
    step = {"kind": "click", "name": "click Browse all", "target": drv.target("#browse-all", "Browse all")}
    problems.arrived(d, step, {"index": 3, "kind": "click", "name": "click Browse all", "marks": {}}, {"x": 140, "y": 52})
    assert [item["kind"] for item in problems.items] == ["soft", "soft"]
    card, icon = (item["message"] for item in problems.items)
    assert card.startswith("a tooltip card saying 'Dataflow Builder' is over Browse all as the pointer rests on it")
    assert icon.startswith("the cursor rests on button.close, an icon-only control (aria-label 'Close'")
    assert problems.items[0]["target"] == {"name": "Browse all", "selector": "#browse-all", "box": Overlaid.BOX}
    # A step that waited for its tooltip has been named: only the card.
    problems.arrived(d, dict(step, tooltip={}), {"index": 4, "kind": "click", "name": "again", "marks": {}},
                     {"x": 140, "y": 52})
    assert len(problems.items) == 3 and problems.items[2]["message"] == card


def test_the_scores_problems_name_their_steps_and_times(tmp_path):
    problems = pr.Problems("build", tmp_path)
    records = [
        {"index": 0, "kind": "move", "name": "rest on the tile", "start": 10.0, "marks": {"glide": [10.0, 10.8]}},
        {"index": 1, "kind": "drag", "name": "drag the tile", "start": 11.0,
         "marks": {"glide": [11.0, 11.5], "drag": [11.7, 13.0], "drag_glide": [11.9, 12.8]}},
    ]
    times = [10.0 + i / 30 for i in range(120)]
    scores = {
        "failing": ["glide_pace", "gaps", "drags"],
        "glide_pace": {"min": 25.0, "each": [
            {"t0": 10.0, "seconds": 0.8, "frames": 24, "distinct_frames": 12, "distinct_per_second": 15.0,
             "longest_still_ms": 210.0},
            {"t0": 11.0, "seconds": 0.5, "frames": 15, "distinct_frames": 15, "distinct_per_second": 30.0,
             "longest_still_ms": 33.3}]},
        "gaps": {"frames": 120, "largest_ms": 260.0, "max_ms": 200.0, "passes": False,
                 "over": [{"t": 11.2, "ms": 260.0}]},
        "drags": [{"step": 1, "name": "drag the tile", "how": "dnd", "frames_read": 20, "misses": 2,
                   "missed_frames": [60, 61], "base_found": True, "landed": True, "passes": False}],
    }
    d = SimpleNamespace(records=records, shots={}, began=10.0)
    problems.after_take({"scores": scores, "errors": []}, d, 9.5, times, tmp_path / "raw.mp4", True)
    assert [(item["step"], item["phase"], item["kind"]) for item in problems.items] == [
        (1, "scores", "soft"), (0, "scores", "soft"), (1, "scores", "soft")]
    drag, glide, gap = (item["message"] for item in problems.items)
    assert drag == "the drag image is missing from 2 of the 20 frames read (frames [60, 61])"
    assert glide.startswith("a glide shows 15.0 distinct frames a second, under 25: 12 of 24 frames in 0.8 s")
    assert gap == "a gap of 260 ms between two frames, over 200 ms"
    assert [item["at_s"] for item in problems.items] == pytest.approx([2.5, 0.9, 1.7])
    assert all("_t" not in item for item in problems.items)


def test_a_recorder_part_that_failed_after_the_take_is_an_error(tmp_path):
    problems = pr.Problems("build", tmp_path)
    info = {"errors": [{"phase": "take", "error": "TakeFailed('x')"}, {"phase": "clip", "error": "RuntimeError('ffmpeg')"}]}
    problems.after_take(info, None, None, [], tmp_path / "raw.mp4", True)
    [item] = problems.items
    assert (item["kind"], item["phase"]) == ("error", "recorder")
    assert item["message"] == "the take's clip failed: RuntimeError('ffmpeg')"


def test_the_roots_files_hold_every_scene_and_name_those_that_did_not_run(tmp_path):
    ran = pr.Problems("build", tmp_path)
    ran.add("error", "File > Save dataflow: the pointer is on span, not on Save dataflow",
            rec={"index": 7, "name": "File > Save dataflow", "kind": "click"})
    ran.add("soft", "a gap of 260 ms between two frames, over 200 ms", phase="scores", step_name="the take")
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "problems.json").write_text(
        json.dumps(ran.document({"takes": [{"steps_done": 9}], "seconds": 80.0})))
    late = pr.Problems("lineage", tmp_path)
    late.not_run = "100 s left of the run's time, and a lineage take needs 240 s"
    (tmp_path / "lineage").mkdir()
    (tmp_path / "lineage" / "problems.json").write_text(json.dumps(late.document({})))

    out = pr.write_root(tmp_path, ["build", "lineage", "agentattach"], "dry scenes build lineage agentattach")
    assert [doc["scene"] for doc in out["scenes"]] == ["build"]
    assert out["counts"] == {"error": 1, "soft": 1}
    assert out["not_run"] == [
        {"scene": "lineage", "why": "100 s left of the run's time, and a lineage take needs 240 s"},
        {"scene": "agentattach", "why": "not reached: the run stopped before this scene"}]
    assert json.loads((tmp_path / "problems.json").read_text())["not_run"] == out["not_run"]
    md = (tmp_path / "problems.md").read_text()
    assert "## build" in md and "## lineage" not in md
    assert "1. step 7, File > Save dataflow (error): File > Save dataflow: the pointer is on span" in md
    assert "2. the take (soft): a gap of 260 ms between two frames, over 200 ms" in md
    assert "- lineage: 100 s left of the run's time" in md
    assert "- agentattach: not reached: the run stopped before this scene" in md


def test_a_dry_scene_fails_when_it_met_a_problem_or_did_not_run():
    assert pr.verdict({}) == ["the dry take did not finish"]
    assert pr.verdict({"problems": []}) == []
    assert pr.verdict({"problems": [{"kind": "soft"}, {"kind": "error"}]}) == ["errors: 1", "soft problems: 1"]
    assert pr.verdict({"problems": [], "not_run": "10 s left"}) == ["not run: 10 s left"]
    numbers = pr.numbers({"problems": [{"kind": "soft"}], "takes": [{"steps_done": 4, "errors": []}], "errors": []})
    assert (numbers["mode"], numbers["passes"], numbers["problems"], numbers["steps_done"]) == (
        "dry", False, {"error": 0, "soft": 1}, 4)


def test_a_dry_takes_gaps_list_each_gap_over_the_most_and_leave_out_its_captures():
    times = [0.0, 0.1, 0.4, 0.5, 0.9, 1.0]
    plain = take_scores.gaps(times, (0.0, 1.0), [])
    assert "over" not in plain and plain["largest_ms"] == 400.0
    detail = take_scores.gaps(times, (0.0, 1.0), [[0.45, 0.95]], detail=True)
    assert detail["over"] == [{"t": 0.1, "ms": 300.0}]
    assert detail["largest_ms"] == 300.0


def test_a_dry_value_names_scenes_or_all_and_a_plain_value_reads_as_before():
    assert gms.dry_scenes()[:len(gms.SCENES)] == gms.SCENES
    assert gms.requested("dry scenes build lineage") == (["build", "lineage"], None)
    assert gms.requested("dry lineage build") == (["build", "lineage"], None)
    assert gms.requested("dry all") == (list(gms.dry_scenes()), None)
    assert gms.is_dry("dry all") and not gms.is_dry("scenes build") and not gms.is_dry("")
    named, problem = gms.requested("dry")
    assert named == [] and "names no scene" in problem
    named, problem = gms.requested("dry scenes nothing")
    assert named == [] and "['nothing']" in problem
    assert gms.requested("scenes canvas autark") == (["canvas", "autark"], None)
    assert gms.requested("lineage build") == (["build", "lineage"], None)
    assert gms.requested("all")[0] == [] and gms.requested("scenes dry")[0] == []


def test_menu_item_finds_the_open_menus_item_by_its_whole_name():
    # A button, or a link as Share > Open dashboard is, each inside the open
    # menu, joined as Locator.or_ joins two locators.
    menu = 'button[aria-label$=" menu"][aria-expanded="true"] + div'
    for label, name in (("Save dataflow", "Save dataflow"), ("Open dashboard", "Open dashboard"),
                        ('Say "hi" \\ here', 'Say \\"hi\\" \\\\ here')):
        button = f'{menu} >> internal:role=button[name="{name}"s]'
        link = f'{menu} >> internal:role=link[name="{name}"s]'
        assert menu_item(label) == f"{button} >> internal:or={json.dumps(link)}"
