"""The guide recorder's scenes: each recorded in two takes on the recorder's
X display, every on-camera move, click, key, drag and scroll a real X event.

It has no test_ name, so no suite collects it: only the guide-media job of
.github/workflows/docker-compose.yml runs it, by its path, on a dispatch
whose guide_media names scenes (``scenes canvas autark shadows``, run 1's
``datacatalog build lineage agentcatalog agentattach``, or the names alone;
``gate`` and ``probe`` are the gate's), in the recorder's own
image beside the job's stack. Each named scene is one test case
(guide_media/takes.py): its folder in CURIO_GUIDE_MEDIA_OUT holds its
actions, scores, clips and stills, and summary.json its numbers, written
pass or fail. A value that names no scene, or a scene there is not, is one
case that fails and says so.

A value that starts with ``dry`` (``dry scenes build lineage``, ``dry build
lineage``, or ``dry all`` for every scene the recorder registers) is a dry
run: each named scene in one take from its code, which goes on past a
failed step and collects every problem it meets (guide_media/problems.py).
Its case fails when it met any. Its folder holds its problems.json and
problems/ beside take-1/, and the root's problems.json and problems.md,
written after each scene, hold every scene's problems and name the scenes
that did not run.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from .utils import REPO_ROOT

#: The scenes, in the order a dispatch that names several records them.
SCENES = ("canvas", "autark", "shadows", "datacatalog", "build", "lineage", "agentcatalog", "agentattach")
# Batch A's drafts, runs 2 to 6 (guide_media/scenes_a.py).
SCENES += ("signup", "projects", "jupyter", "notebook", "nodecatalog", "saveload", "libraries", "linkedviews",
           "dashboard", "interaction", "quickstart")
#: Runs 7 to 9 (guide_media/scenes_b.py).
SCENES += ("apisettings", "discovery", "modelcatalog", "monitor", "agentresearcher", "agentnodebuilder",
           "agentdataflowbuilder", "agentsourcepick", "agentskills", "userskills", "agentbuildstogether",
           "collaboration", "collaborationremove")
#: Runs 10, 11 and 13 (guide_media/scenes_c.py).
SCENES += ("provenance-graph-navigation", "provenance-reverting-to-a-previous-version", "provenancestills",
           "heat", "catalogs", "scenarios", "scenariocatalog", "scenariodrawer", "selectiontag", "nodefromfunction",
           "crown-heights-build-first-version", "crown-heights-build-scenarios", "crown-heights-build-map-editor",
           "crown-heights-build-plot-and-map", "crown-heights-build-dashboard")
# Batch D's drafts, runs 15 to 17 (guide_media/scenes_d.py).
SCENES += ("sideseeingobjects", "sideseeingblocks", "idotcrossings", "examplesstorage", "examplespytorch",
           "examplesautark", "catalogscenarios", "catalogscenariosscout", "catalogmodels", "catalogdatasets",
           "catalogdev")
#: The first word of a dry run's guide_media.
DRY = "dry"
#: How long the scenes of one run may take in all: the job stops the
#: container 30 minutes in, and a take needs time after its last step to
#: score and encode.
BUDGET_S = float(os.environ.get("CURIO_GUIDE_MEDIA_BUDGET_S") or 1620)
_STARTED: list[float] = []


def _out() -> Path:
    return Path(os.environ.get("CURIO_GUIDE_MEDIA_OUT") or Path(REPO_ROOT) / "guide-media")


def _work() -> Path:
    """Where the lossless recordings stay: never in the uploaded folder."""
    return Path(os.environ.get("CURIO_GUIDE_MEDIA_WORK") or "/tmp/guide-media-work")


def _record(part: str, numbers: dict) -> None:
    """One part's numbers into summary.json, beside the parts before it."""
    path = _out() / "summary.json"
    try:
        summary = json.loads(path.read_text())
    except (OSError, ValueError):
        summary = {}
    summary[part] = numbers
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n")


def dry_scenes() -> tuple[str, ...]:
    """The scenes a dry run may name: SCENES, in its order, then any other
    scene the recorder registers (guide_media/scenes.py's SCENES)."""
    from .guide_media.scenes import SCENES as REGISTERED

    return SCENES + tuple(name for name in REGISTERED if name not in SCENES)


def is_dry(value: str) -> bool:
    """Whether *value* asks for a dry run: its first word is DRY."""
    return value.split()[:1] == [DRY]


def requested(value: str) -> tuple[list[str], str | None]:
    """The scenes *value* names, and what is wrong with it, if anything. A
    dry run's value (``dry`` first) may name any scene dry_scenes holds, and
    ``all`` names every one."""
    words = value.split()
    known = SCENES
    if is_dry(value):
        words, known = words[1:], dry_scenes()
        if words in (["all"], ["scenes", "all"]):
            return list(known), None
    if words and words[0] == "scenes":
        words = words[1:]
    if not words:
        return [], f"guide_media={value!r} names no scene; name some of {', '.join(known)}"
    unknown = [word for word in words if word not in known]
    if unknown:
        return [], f"guide_media={value!r} names {unknown}, which are not scenes; the scenes are {', '.join(known)}"
    return [scene for scene in known if scene in words], None


_VALUE = os.environ.get("CURIO_GUIDE_MEDIA", "")
_DRY = is_dry(_VALUE)
_NAMED, _PROBLEM = requested(_VALUE)


@pytest.mark.parametrize("scene", _NAMED or ["no-scene"])
def test_scene(scene, frontend_server, current_server):
    """The scene in two takes: every step done, every frame score passed, and
    the two takes' step times within 0.1 s of each other outside cuts. In a
    dry run, the scene in one take that met no problem."""
    if _PROBLEM:
        _record("scenes", {"error": _PROBLEM})
        pytest.fail(_PROBLEM)
    from .guide_media import check, takes

    if not _STARTED:
        _STARTED.append(time.monotonic())
    deadline = _STARTED[0] + BUDGET_S
    if _DRY:
        _dry_run(scene, frontend_server, current_server, deadline)
        return
    result: dict = {}
    try:
        takes.run_scene(scene, _out(), _work(), frontend_server, current_server, deadline, result)
    finally:
        _record(scene, takes.numbers(result))
        check.hand_back(_out())
    failing = result.get("failing", ["the scene did not finish"])
    assert not failing, (
        f"the {scene} scene failed {failing}; {scene}/scores.json and summary.json have every number: "
        f"{json.dumps(takes.numbers(result), default=str)[:6000]}"
    )


def _dry_run(scene: str, frontend: str, backend: str, deadline: float) -> None:
    """The scene's dry take; its numbers into summary.json and the run's
    problems into the root's problems.json and problems.md, pass or fail."""
    from .guide_media import check, problems, takes

    result: dict = {}
    try:
        takes.run_dry_scene(scene, _out(), _work(), frontend, backend, deadline, result)
    finally:
        _record(scene, problems.numbers(result))
        problems.write_root(_out(), _NAMED, _VALUE)
        check.hand_back(_out())
    failing = problems.verdict(result)
    assert not failing, (
        f"the dry {scene} scene met problems {failing}; problems.md, problems.json and {scene}/problems.json "
        f"say each: {json.dumps(problems.numbers(result), default=str)[:6000]}"
    )
