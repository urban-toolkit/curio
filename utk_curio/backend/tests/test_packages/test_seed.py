"""Tests for the dev seeder + seed-state tombstone protocol.

The regressions these tests guard against:

* The dev seeder used to copy any fixture package whose runtime dest was
  missing — meaning a user-uninstalled package came right back the next
  time Werkzeug's reloader fired. That's the "I can't uninstall my
  package" UX bug the marker file (see ``seed_state.py``) exists to fix.
* The seeder used to re-copy the built-in package on EVERY call by deleting
  the live directory and rebuilding it in place (memo dev/93 D1). Four
  request handlers call it, so passes overlap: readers caught the store
  mid-rebuild and silently lost every built-in template, and one observed
  store was left holding a single file. Seeding is now serialized per user,
  each package lands atomically, and only a broken built-in is re-copied.

The matrix exercised here:

* fresh fixture set → seeder copies once, then is idempotent
* uninstall + restart → package stays uninstalled
* uninstall + fixture-mtime advance + restart → tombstone is overridden
* uninstall + user reinstall → tombstone is cleared
* ``CURIO_RESEED_PACKAGES=1`` → escape hatch overrides everything
* healthy store → no writes at all
* truncated / unreadable built-in → self-healed on the next pass
* concurrent passes + concurrent readers → never a partial store
"""
from __future__ import annotations

import json
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from utk_curio.backend.app.packages.repositories import seed_state
from utk_curio.backend.app.packages.application.store_install import (
    install_package_from_directory,
    uninstall_package,
)
from utk_curio.backend.app.packages.application.seeding import seed_dev_packages
from utk_curio.backend.app.packages.repositories.store import user_packages_dir
from utk_curio.backend.tests._support.ui_test_package import UI_TEST_PACKAGE, ui_test_package_in


REAL_CATALOG = Path(__file__).resolve().parents[4] / "packages"


def _installed_names(user_key: str = "guest") -> list[str]:
    base = user_packages_dir(user_key)
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.iterdir() if p.is_dir() and "@" in p.name)


def _state(user_key: str = "guest") -> dict[str, dict]:
    return {k: v.to_json() for k, v in seed_state.load(user_key).items()}


@pytest.fixture()
def real_fixtures_root() -> Path:
    """Pin the seeder to the committed catalog under ``<repo_root>/packages``.

    All the production seeding paths read from there; we don't bother
    re-pointing :func:`seed._catalog_root` because it already returns
    that path. The pytest fixture simply asserts the source exists so a
    structural regression in the catalog tree fails this file rather
    than the dozens of tests that depend on the seeder shape.
    """
    assert REAL_CATALOG.is_dir(), f"missing catalog root {REAL_CATALOG}"
    return REAL_CATALOG


# ---------------------------------------------------------------------------
# Happy path: only the built-in package is auto-seeded; third-party catalog
# packages stay in <repo_root>/packages/ and install on demand.
# ---------------------------------------------------------------------------

def test_seeds_only_builtin_on_first_run(tmp_curio, real_fixtures_root):
    seeded = seed_dev_packages(user_key="guest")
    assert seeded, "expected the built-in package to seed"
    installed = _installed_names()
    assert any(name.startswith("curio.builtin@") for name in installed)
    assert "curio.weather@1" not in installed, (
        "third-party catalog packages must not auto-install"
    )


def test_seed_after_uninstall_of_third_party_remains_no_op(tmp_curio, real_fixtures_root):
    """A third-party package that the user never installed (no auto-seed)
    must continue not to install on subsequent boots."""
    seed_dev_packages(user_key="guest")
    assert "curio.weather@1" not in _installed_names()
    # Second seed: still not installed.
    second = seed_dev_packages(user_key="guest")
    assert "curio.weather@1" not in second
    assert "curio.weather@1" not in _installed_names()

    # Now uninstall and confirm the tombstone is sticky across restarts.
    uninstall_package("guest", "curio.weather@1")
    seed_dev_packages(user_key="guest")
    assert "curio.weather@1" not in _installed_names()


def test_uninstall_without_prior_state_is_still_sticky(tmp_curio, real_fixtures_root):
    """Worst-case upgrade path: user has a runtime copy *and* uninstalls
    on the same backend cycle that introduced the tombstone protocol
    (so the seeder never had a chance to adopt the copy). The
    tombstone's fixture_mtime is ``None`` but the seeder still respects
    the uninstall — the user's intent wins over silent re-seeding."""
    src = real_fixtures_root / "curio.weather@1"
    dest = user_packages_dir("guest") / src.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)

    uninstall_package("guest", "curio.weather@1")
    rec = _state()["curio.weather@1"]
    assert rec.get("uninstalledAt") is not None
    assert "fixtureMtime" not in rec, (
        "no prior seeded record means we cannot anchor the tombstone"
    )

    seed_dev_packages(user_key="guest")
    assert "curio.weather@1" not in _installed_names()


# ---------------------------------------------------------------------------
# Marker file robustness
# ---------------------------------------------------------------------------

def test_corrupt_state_file_does_not_block_startup(tmp_curio, real_fixtures_root):
    seed_dev_packages(user_key="guest")
    state_path = user_packages_dir("guest") / seed_state.STATE_FILENAME
    state_path.write_text("{not valid json", encoding="utf-8")

    # ``load`` swallows the parse error and returns an empty dict so a
    # corrupt marker can never block startup.
    assert seed_state.load("guest") == {}
    # The seeder runs cleanly against a corrupt state file — the
    # important property is that startup does not raise.
    seed_dev_packages(user_key="guest")

    # Forcing a re-seed (uninstall + CURIO_RESEED_PACKAGES) restores a
    # well-formed marker on disk, proving the corrupt file is recoverable
    # without manual intervention.
    uninstall_package("guest", "curio.weather@1")
    from utk_curio.backend.app.packages.application import seeding as packages_seed
    original = packages_seed.CURIO_RESEED_PACKAGES
    packages_seed.CURIO_RESEED_PACKAGES = True
    try:
        seed_dev_packages(user_key="guest")
    finally:
        packages_seed.CURIO_RESEED_PACKAGES = original
    assert json.loads(state_path.read_text(encoding="utf-8"))["version"] == 1


# ---------------------------------------------------------------------------
# Example-dep packages (CURIO_SEED_EXAMPLES): seeded alongside builtin so
# their python deps persist via the launcher's user-store walk, but an
# explicit uninstall still sticks (unlike builtin's force path).
# ---------------------------------------------------------------------------

@pytest.fixture()
def seed_examples_flag():
    from utk_curio.backend.app.packages.application import seeding as packages_seed
    original = packages_seed.CURIO_SEED_EXAMPLES
    packages_seed.CURIO_SEED_EXAMPLES = True
    yield
    packages_seed.CURIO_SEED_EXAMPLES = original


def test_example_dep_package_ids_derived_from_lockfiles():
    """The example-dep package set is derived from the bundled examples'
    ``dataflow.packages`` lockfiles — example 09 declares curio.weather, so
    curio.weather is provisioned."""
    from utk_curio.backend.app.packages.application.seeding import example_dep_package_ids

    ids = example_dep_package_ids()
    assert "curio.weather" in ids
    assert "curio.builtin" not in ids  # always-installed, never an example dep


def test_example_10s_model_package_is_declared_and_reaches_the_boot_install():
    """Example 10 declares the package its Image Segmentation needs (#233):
    with nothing declaring the dependency, and the example's node types written
    unversioned, the backend's backfill had no way to name the package the
    dataflow needed, so its nodes rendered "Loading node…" forever.

    It is DDRNet23-Slim's model package, whose node runs the segmentation, with
    the Segmentation package its node's code calls, which DDRNet23-Slim names
    in ``dependencies.packages``. It needs only onnxruntime, the boot install
    brings both as it brings every package a shipped dataflow declares, and
    the examples' seeding puts them in each store, where its model runs from.
    """
    from pathlib import Path

    from utk_curio.backend.app.packages.application import seeding

    repo_root = Path(__file__).resolve().parents[4]
    example = repo_root / "docs" / "examples" / "10-street-vision-cv-analysis.json"
    declared = json.loads(example.read_text(encoding="utf-8"))["dataflow"]["packages"]
    assert declared == ["curio.segmentation@1", "model.curio.ddrnet23-slim@1"], (
        "example 10 must declare the package its nodes need, and the package "
        "their code imports, or nothing can resolve them (#233)"
    )

    ddrnet = json.loads(
        (repo_root / "packages" / "model.curio.ddrnet23-slim@1" / "manifest.json").read_text(encoding="utf-8")
    )
    assert ddrnet["kind"] == "model"
    assert set(ddrnet["dependencies"]["python"]) == {"onnxruntime"}
    assert ddrnet["dependencies"]["packages"] == {"curio.segmentation@1": "*"}
    assert {"model.curio.ddrnet23-slim", "curio.segmentation"} <= set(seeding.example_dep_package_ids())


def test_examples_flag_seeds_weather(tmp_curio, real_fixtures_root, seed_examples_flag):
    with ui_test_package_in(real_fixtures_root) as planted:
        assert (planted / "manifest.json").is_file()
        seed_dev_packages(user_key="guest")
    installed = _installed_names()
    assert "curio.weather@1" in installed
    assert any(name.startswith("curio.builtin@") for name in installed)
    # Still an allowlist, not a full-catalog walk: a package in the catalog
    # that no shipped dataflow declares stays out.
    assert UI_TEST_PACKAGE not in installed


def test_no_examples_flag_keeps_weather_out(tmp_curio, real_fixtures_root):
    seed_dev_packages(user_key="guest")
    assert "curio.weather@1" not in _installed_names()


def _builtin_dir(user_key: str = "guest") -> Path:
    base = user_packages_dir(user_key)
    matches = [p for p in base.iterdir() if p.name.startswith("curio.builtin@")]
    assert len(matches) == 1, f"expected exactly one built-in copy, got {matches}"
    return matches[0]


def _template_count(user_key: str = "guest") -> int:
    """Templates the backend would actually offer — the value that silently
    went to zero while the store was truncated."""
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    return len(load_package_manifest(_builtin_dir(user_key)).templates)


# ---------------------------------------------------------------------------
# dev/93 D1: no per-request destruction, atomic swaps, self-heal
# ---------------------------------------------------------------------------

def test_healthy_builtin_is_not_recopied(tmp_curio, real_fixtures_root, monkeypatch):
    """The defect in one assertion: a second pass over a healthy store must
    not touch the filesystem. The built-in used to be force-re-seeded on
    every call — ``rmtree`` + ``copytree`` into the live directory — which is
    both pointless work on four request paths and the window that corrupted
    the store."""
    seed_dev_packages(user_key="guest")
    assert _template_count() > 0

    from utk_curio.backend.app.packages.application import seeding as packages_seed

    def _fail(*args, **kwargs):
        raise AssertionError("a healthy store must not be re-copied")

    monkeypatch.setattr(packages_seed.shutil, "copytree", _fail)
    monkeypatch.setattr(packages_seed.shutil, "rmtree", _fail)

    assert seed_dev_packages(user_key="guest") == []


def test_truncated_builtin_self_heals(tmp_curio, real_fixtures_root):
    """The exact observed corruption: a built-in package directory holding
    only ``integrity.json``, its manifest gone, so ``available_templates``
    silently offered nothing. The next pass must restore it with no manual
    filesystem surgery."""
    seed_dev_packages(user_key="guest")
    expected = _template_count()

    builtin = _builtin_dir()
    (builtin / "manifest.json").unlink()
    for stray in builtin.iterdir():
        if stray.name == "integrity.json":
            continue
        if stray.is_dir():
            shutil.rmtree(stray)
        else:
            stray.unlink()
    assert [p.name for p in builtin.iterdir()] == ["integrity.json"]

    assert builtin.name in seed_dev_packages(user_key="guest")
    assert (builtin / "manifest.json").is_file()
    assert (builtin / "sources" / "data-loading.py").is_file()
    assert _template_count() == expected


def test_builtin_missing_a_file_integrity_names_self_heals(
    tmp_curio, real_fixtures_root
):
    """A subtler truncation: the manifest still loads, but a file
    ``integrity.json`` names is gone. Health is defined by the manifest AND
    the integrity listing, so this is repaired too."""
    seed_dev_packages(user_key="guest")
    builtin = _builtin_dir()
    listed = json.loads((builtin / "integrity.json").read_text(encoding="utf-8"))
    victim = next(name for name in listed["sha256"] if name != "manifest.json")
    (builtin / victim).unlink()

    assert builtin.name in seed_dev_packages(user_key="guest")
    assert (builtin / victim).is_file()


def test_builtin_without_integrity_file_is_left_alone(
    tmp_curio, real_fixtures_root, monkeypatch
):
    """A package that ships no ``integrity.json`` must not be judged
    unhealthy — treating a missing listing as corruption would re-seed on
    every request, reinstating the very behaviour this change removes."""
    seed_dev_packages(user_key="guest")
    (_builtin_dir() / "integrity.json").unlink()

    from utk_curio.backend.app.packages.application import seeding as packages_seed

    def _fail(*args, **kwargs):
        raise AssertionError("a loadable package must not be re-copied")

    monkeypatch.setattr(packages_seed.shutil, "copytree", _fail)
    assert seed_dev_packages(user_key="guest") == []


def test_builtin_reseeds_when_missing_despite_tombstone(
    tmp_curio, real_fixtures_root
):
    """Users cannot opt out of the default node kinds: a stray built-in
    tombstone (only reachable from an older build — ``uninstall`` refuses the
    built-in) must not leave a canvas with no node types."""
    seed_dev_packages(user_key="guest")
    builtin_name = _builtin_dir().name
    shutil.rmtree(user_packages_dir("guest") / builtin_name)
    seed_state.mark_uninstalled("guest", builtin_name)

    assert builtin_name in seed_dev_packages(user_key="guest")
    assert _template_count() > 0


def test_failed_swap_keeps_the_previous_tree(tmp_curio, real_fixtures_root, monkeypatch):
    """A refresh that dies mid-swap must not become a deletion. The old tree
    is moved aside, so if the move-into-place fails it goes back."""
    seed_dev_packages(user_key="guest")
    builtin = _builtin_dir()
    expected = _template_count()

    from utk_curio.backend.app.packages.application import seeding as packages_seed

    real_replace = packages_seed.os.replace
    calls = {"n": 0}

    def _replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:  # the move-into-place, after the move-aside
            raise OSError("simulated crash mid-swap")
        return real_replace(src, dst)

    monkeypatch.setattr(packages_seed.os, "replace", _replace)
    monkeypatch.setattr(packages_seed, "CURIO_RESEED_PACKAGES", True)
    assert seed_dev_packages(user_key="guest") == []

    monkeypatch.undo()
    assert builtin.is_dir()
    assert _template_count() == expected, "the package must survive a failed refresh"


def test_seed_staging_leftovers_are_swept(tmp_curio, real_fixtures_root):
    """A staging tree from a killed swap is cleaned up by the next pass, and
    never mistaken for a package."""
    from utk_curio.backend.app.packages.application.seeding import _SEED_STAGING_PREFIX
    from utk_curio.backend.app.packages.repositories.store import list_user_packages

    seed_dev_packages(user_key="guest")
    orphan = user_packages_dir("guest") / f"{_SEED_STAGING_PREFIX}dead"
    orphan.mkdir()
    (orphan / "half-copied.json").write_text("{}", encoding="utf-8")

    assert orphan not in list_user_packages("guest")
    seed_dev_packages(user_key="guest")
    assert not orphan.exists()


def _read_builtin_templates(user_key: str = "guest") -> int | None:
    """How many templates the backend would offer from the built-in package.

    ``None`` means the directory is momentarily absent — the gap between the
    swap's two renames, since POSIX cannot replace a non-empty directory in
    one. Anything else that goes wrong is raised: a package that is *present
    but unreadable* is the corruption this change exists to prevent.
    """
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    base = user_packages_dir(user_key)
    matches = [p for p in base.iterdir() if p.name.startswith("curio.builtin@")]
    if not matches:
        return None
    package = matches[0]
    try:
        inode_before = package.stat().st_ino
    except FileNotFoundError:
        return None
    try:
        return len(load_package_manifest(package).templates)
    except Exception:
        # Identity, not mere existence: by the time we look again a later
        # swap may have put a *different* tree at the same path, which would
        # make a lost race look like corruption. Only a directory that stayed
        # the same inode throughout and still could not be read is a real
        # broken store.
        try:
            if package.stat().st_ino != inode_before:
                return None
        except FileNotFoundError:
            return None
        raise


_STRESS_SEEDERS = 8
_STRESS_PASSES = 4
_STRESS_READERS = 8
_STRESS_DEADLINE_S = 60.0


@dataclass
class _StressReport:
    failures: list[str]
    #: Every read, by outcome: ``complete`` or ``absent``.
    outcomes: dict[str, int]
    #: Per reader: complete reads that overlapped a seed pass.
    complete_while_seeding: list[int]
    #: Threads still running after the joins.
    alive: list[str]

    def readers_that_missed_the_seeding(self) -> list[int]:
        return [i for i, n in enumerate(self.complete_while_seeding) if n == 0]


def _seed_under_readers(read, *, readers_start_late: bool) -> _StressReport:
    """Force seed passes from several threads while others call ``read()``.

    ``read()`` returns ``"complete"`` or ``"absent"``; any other string is a
    failure. A read overlapped a seed pass when a pass started before the read
    ended and had not finished when it began.

    Each seeder makes its passes and then keeps going until every reader has
    made a complete read that overlapped one, or the deadline passes; the
    readers read until the last seeder stops. So how the runner schedules the
    threads decides how long the test takes, never whether the readers saw
    the seeding.

    ``readers_start_late`` starts the readers only once one seeder has made
    all its passes: the order a loaded runner can give the threads, since the
    seeders are started first.
    """
    lock = threading.Lock()
    passes = {"started": 0, "finished": 0}
    failures: list[str] = []
    outcomes = {"complete": 0, "absent": 0}
    complete_while_seeding = [0] * _STRESS_READERS
    a_seeder_made_its_passes = threading.Event()
    seeding_done = threading.Event()
    deadline = time.monotonic() + _STRESS_DEADLINE_S

    def one_pass():
        with lock:
            passes["started"] += 1
        try:
            seed_dev_packages(user_key="guest")
        finally:
            with lock:
                passes["finished"] += 1

    def read_once(index):
        with lock:
            finished_before = passes["finished"]
        try:
            outcome = read()
        except Exception as exc:  # noqa: BLE001 - recorded, not raised, in a thread
            outcome = f"reader raised {exc!r}"
        with lock:
            if outcome not in outcomes:
                failures.append(outcome)
                return
            outcomes[outcome] += 1
            if outcome == "complete" and passes["started"] > finished_before:
                complete_while_seeding[index] += 1

    def every_reader_saw_the_seeding():
        with lock:
            return min(complete_while_seeding) > 0

    def seeder():
        made = 0
        try:
            while True:
                if made >= _STRESS_PASSES:
                    a_seeder_made_its_passes.set()
                    if every_reader_saw_the_seeding() or time.monotonic() > deadline:
                        return
                one_pass()
                made += 1
        except Exception as exc:  # noqa: BLE001 - recorded, not raised, in a thread
            failures.append(f"seeder raised {exc!r}")
        finally:
            a_seeder_made_its_passes.set()

    def reader(index):
        # The readers stop once the last seeder has stopped.
        while not seeding_done.is_set():
            read_once(index)

    seeders = [
        threading.Thread(target=seeder, name=f"seeder-{i}") for i in range(_STRESS_SEEDERS)
    ]
    readers = [
        threading.Thread(target=reader, args=(i,), name=f"reader-{i}")
        for i in range(_STRESS_READERS)
    ]
    for t in seeders:
        t.start()
    if readers_start_late:
        a_seeder_made_its_passes.wait(timeout=_STRESS_DEADLINE_S)
    for t in readers:
        t.start()
    for t in seeders:
        t.join(timeout=_STRESS_DEADLINE_S + 60)
    seeding_done.set()
    for t in readers:
        t.join(timeout=60)
    return _StressReport(
        failures=list(failures),
        outcomes=dict(outcomes),
        complete_while_seeding=list(complete_while_seeding),
        alive=[t.name for t in seeders + readers if t.is_alive()],
    )


@pytest.mark.parametrize("readers_start_late", [False, True], ids=["idle", "loaded"])
def test_concurrent_passes_never_expose_a_broken_store(
    tmp_curio, real_fixtures_root, monkeypatch, readers_start_late
):
    """The test that would have caught the reported outage.

    Eight threads seed the same user while eight more read the built-in
    manifest the way ``available_templates`` does. The invariant: a reader
    never sees the package *present but unreadable or short of templates*.
    Under the old ``rmtree``-then-``copytree`` that failed immediately: the
    live tree was deleted and rebuilt file by file, so readers walked a
    half-populated package, and a copy that lost the race left one behind
    permanently.

    A reader may still find the directory briefly absent while the swap does
    its two renames; that state is transient by construction (the new tree is
    complete before either rename) and self-corrects within microseconds,
    where a truncated tree did not. Every reader must make a complete read
    that overlaps a seed pass, also when the readers start late.

    ``CURIO_RESEED_PACKAGES`` keeps every pass doing real work, so the swap
    machinery runs under genuine contention instead of short-circuiting on
    the healthy-store check.
    """
    from utk_curio.backend.app.packages.application import seeding as packages_seed

    seed_dev_packages(user_key="guest")
    expected = _template_count()
    assert expected > 0
    monkeypatch.setattr(packages_seed, "CURIO_RESEED_PACKAGES", True)

    def read():
        try:
            count = _read_builtin_templates()
        except Exception as exc:  # noqa: BLE001
            return f"reader saw a present-but-broken package: {exc!r}"
        if count is None:
            return "absent"
        if count != expected:
            return f"reader saw {count} templates, expected {expected}"
        return "complete"

    seen = _seed_under_readers(read, readers_start_late=readers_start_late)

    assert not seen.alive, f"threads still running: {seen.alive}"
    assert not seen.failures, seen.failures[:5]
    missed = seen.readers_that_missed_the_seeding()
    assert not missed, (
        f"readers {missed} never observed a usable store while it was being seeded "
        f"(reads: {seen.outcomes})"
    )
    assert _read_builtin_templates() == expected


def test_weather_uninstall_is_sticky_under_examples_flag(
    tmp_curio, real_fixtures_root, seed_examples_flag
):
    seed_dev_packages(user_key="guest")
    assert "curio.weather@1" in _installed_names()

    uninstall_package("guest", "curio.weather@1")
    seed_dev_packages(user_key="guest")
    assert "curio.weather@1" not in _installed_names(), (
        "an explicit uninstall must not be resurrected by example seeding"
    )

    # CURIO_RESEED_PACKAGES=1 stays the documented escape hatch.
    from utk_curio.backend.app.packages.application import seeding as packages_seed
    original = packages_seed.CURIO_RESEED_PACKAGES
    packages_seed.CURIO_RESEED_PACKAGES = True
    try:
        seed_dev_packages(user_key="guest")
    finally:
        packages_seed.CURIO_RESEED_PACKAGES = original
    assert "curio.weather@1" in _installed_names()


# ---------------------------------------------------------------------------
# dev/99: readers share the seeder's lock, so the two-renames interval stops
# being observable
# ---------------------------------------------------------------------------

def _production_template_ids(user_key: str) -> set[str]:
    """Read through a real production path — the same call an agent's roster,
    plan mint and node.create all sit on."""
    from utk_curio.backend.app.packages.application import store_reads
    from utk_curio.backend.app.packages import service as packages_services

    return {
        t["id"] for t in packages_services.available_templates(user_key, "no-such-project")
    }


def _lockfile_dirs(user_key: str) -> set[str]:
    from utk_curio.backend.app.packages.application.resolution import lockfile_for_user

    return {e["dirName"] for e in lockfile_for_user(user_key)["installedPackages"]}


def _starter_ids(user_key: str) -> set[str]:
    from utk_curio.backend.app.packages.application.starters import generate_package_starters

    # The builtin ships no ``source`` files, so the roster is legitimately
    # empty; the count sentinel keeps the probe non-empty — the load-bearing
    # assertion for this reader is that it BLOCKS during the window.
    return {f"starters:{len(generate_package_starters(user_key))}"}


def _library_sources(user_key: str) -> set[str]:
    from utk_curio.backend.app.packages.application.libraries import package_derived

    # The builtin declares no libraries; enumeration is still the snapshot.
    from utk_curio.backend.app.packages.builder.deps import installed_manifests

    return set(installed_manifests(user_key)) | {e.source for e in package_derived(user_key)}


def _installed_majors(user_key: str) -> dict:
    from utk_curio.backend.app.packages.application import store_reads
    from utk_curio.backend.app.packages import service as packages_services

    return store_reads._installed_majors_by_pkg(user_key)


_PRODUCTION_READERS = {
    "available_templates": _production_template_ids,
    "resolver.lockfile_for_user": _lockfile_dirs,
    "starters": _starter_ids,
    "libraries+build_deps": _library_sources,
    "installed_majors": _installed_majors,
}


@pytest.mark.parametrize("reader_name", sorted(_PRODUCTION_READERS))
def test_reader_waits_out_the_swap_window_instead_of_seeing_nothing(
    tmp_curio, real_fixtures_root, monkeypatch, reader_name
):
    """The gap dev/93 left and dev/99 closes, pinned deterministically — for
    every production reader the §2 audit migrated, not only the template roster.

    `_swap_in_package` moves the old tree aside and then moves the staged tree
    in; POSIX cannot do that in one rename. Parked between those two renames,
    the package path does not exist. Before this change a production reader
    overlapping that instant saw a healthy package as missing — downstream, a
    false "not an available template for this project" refusal. Now it blocks
    on the seeder's lock and returns a complete snapshot.
    """
    from utk_curio.backend.app.packages.application import seeding as packages_seed

    read = _PRODUCTION_READERS[reader_name]
    seed_dev_packages(user_key="guest")
    expected = read("guest")
    assert expected, "fixture should give the reader something to see"

    builtin_name = _builtin_dir_name()
    moved_aside = threading.Event()
    release = threading.Event()
    real_replace = packages_seed.os.replace

    def _parking_replace(src, dst):
        result = real_replace(src, dst)
        # Park on the MOVE-ASIDE specifically (`<pkg>.displaced`), not on the
        # first os.replace to run: patching the module patches it globally, and
        # seed_state's atomic marker write gets there first.
        if str(dst).endswith(".displaced"):
            moved_aside.set()
            release.wait(timeout=10)
        return result

    monkeypatch.setattr(packages_seed.os, "replace", _parking_replace)
    monkeypatch.setattr(packages_seed, "CURIO_RESEED_PACKAGES", True)

    seeder = threading.Thread(target=seed_dev_packages, kwargs={"user_key": "guest"})
    seeder.start()
    assert moved_aside.wait(timeout=10), "seeder never reached the swap window"

    # The package really is absent on disk right now — this is the window.
    assert not (user_packages_dir("guest") / builtin_name).exists()

    result: dict = {}
    reader = threading.Thread(target=lambda: result.update(ids=read("guest")))
    reader.start()
    reader.join(timeout=0.5)
    assert reader.is_alive(), (
        "the reader returned DURING the swap window — it must wait for the lock"
    )

    release.set()
    reader.join(timeout=10)
    seeder.join(timeout=10)
    assert not reader.is_alive() and not seeder.is_alive()
    assert result["ids"] == expected, "the reader must see a complete snapshot"


def _builtin_dir_name() -> str:
    base = user_packages_dir("guest")
    return next(p.name for p in base.iterdir() if p.name.startswith("curio.builtin@"))


@pytest.mark.parametrize("readers_start_late", [False, True], ids=["idle", "loaded"])
def test_production_readers_never_see_an_absent_package_under_stress(
    tmp_curio, real_fixtures_root, monkeypatch, readers_start_late
):
    """dev/99 §7.3: the same 8-seeder/8-reader forced-reseed stress as the
    dev/93 test, but through a PRODUCTION reader, and now requiring zero
    absent reads, not merely zero broken ones. The dev/93 test deliberately
    tolerated absence because nothing shared the lock; that tolerance is what
    this change removes. Every reader must read while the store is being
    seeded, also when the readers start late."""
    from utk_curio.backend.app.packages.application import seeding as packages_seed

    seed_dev_packages(user_key="guest")
    expected = _production_template_ids("guest")
    monkeypatch.setattr(packages_seed, "CURIO_RESEED_PACKAGES", True)

    def read():
        try:
            ids = _production_template_ids("guest")
        except Exception as exc:  # noqa: BLE001
            return f"reader raised {exc!r}"
        if ids != expected:
            return f"reader saw {len(ids)} templates, expected {len(expected)}"
        return "complete"

    seen = _seed_under_readers(read, readers_start_late=readers_start_late)

    assert not seen.alive, f"threads still running: {seen.alive}"
    assert not seen.failures, seen.failures[:5]
    missed = seen.readers_that_missed_the_seeding()
    assert not missed, (
        f"readers {missed} never read the store while it was being seeded "
        f"(reads: {seen.outcomes})"
    )
    assert _production_template_ids("guest") == expected


def test_fixture_catalog_reads_happen_before_the_lock_is_taken(
    tmp_curio, real_fixtures_root, monkeypatch
):
    """dev/99 R1.3: the writer's critical section is store work only. The
    fixture rglob (`_max_mtime`), the builtin lookup and the docs/examples scan
    (`example_dep_package_ids`) are catalog reads — every reader now waits on
    this lock, so they must not be inside it. Asserted by recording whether the
    per-user thread lock is held when each catalog read runs."""
    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.packages.application import seeding as packages_seed

    thread_lock = file_locks.keyed_thread_lock("package-seed", "guest")
    held_during: dict[str, bool] = {}

    def _spy(name, real):
        def _wrapped(*a, **k):
            held_during[name] = held_during.get(name, False) or thread_lock.locked()
            return real(*a, **k)
        return _wrapped

    monkeypatch.setattr(packages_seed, "_max_mtime", _spy("_max_mtime", packages_seed._max_mtime))
    monkeypatch.setattr(
        packages_seed, "_latest_builtin_dir",
        _spy("_latest_builtin_dir", packages_seed._latest_builtin_dir),
    )
    monkeypatch.setattr(
        packages_seed, "example_dep_package_ids",
        _spy("example_dep_package_ids", packages_seed.example_dep_package_ids),
    )
    monkeypatch.setattr(packages_seed, "CURIO_SEED_EXAMPLES", True)

    assert seed_dev_packages(user_key="guest"), "the pass should seed something"
    assert set(held_during) == {"_max_mtime", "_latest_builtin_dir", "example_dep_package_ids"}
    assert not any(held_during.values()), (
        f"catalog reads ran INSIDE the seed lock: "
        f"{[k for k, v in held_during.items() if v]}"
    )


# ---------------------------------------------------------------------------
# An upgrade reaches a package the user already installed (#194), and never
# replaces a change the user made to it (#564).
#
# A fix can ship inside a package at an unchanged version — the catalog under
# <repo_root>/packages moves, the coordinate does not. Installing is copy-once,
# so before #194 the user kept whatever they first copied, indefinitely. The
# refresh cannot tell that apart from the user changing their copy, because
# both make the two differ, so the seed-state record says where the copy came
# from. These tests pin the rule and its limits: a copy nobody changed
# refreshes, a copy the user changed is kept, a copy with no origin on record
# refreshes only when it is provably an earlier catalog copy, and a copy the
# user removed does not come back.
# ---------------------------------------------------------------------------

PROBE_DIR = "curio.weather@1"


def _probe_file(user_key: str, dir_name: str, rel: str = "manifest.json") -> Path:
    return user_packages_dir(user_key) / dir_name / rel


def _store_digest(user_key: str, dir_name: str) -> str:
    raw = json.loads(_probe_file(user_key, dir_name, "integrity.json").read_text(encoding="utf-8"))
    return seed_state.copy_digest(raw["sha256"])


def _diverge_store_copy(probe: Path) -> None:
    """Change the store copy and leave it internally consistent.

    An older copy's files and its own ``integrity.json`` agree with each other,
    they are simply an older pair than the catalog's. Editing the file alone
    would leave the store's map still quoting the original hash: a damaged
    copy, not an out-of-date one, and the refresh is right to decline that.
    Getting this wrong made an earlier version of these tests pass for the
    wrong reason.
    """
    from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity

    probe.write_bytes(probe.read_bytes() + b"\n")
    refresh_package_integrity(probe.parent)


@pytest.fixture()
def movable_catalog(tmp_path, monkeypatch, real_fixtures_root) -> Path:
    """The probe package in a catalog this test may change, the way a release does."""
    from utk_curio.backend.app.packages.repositories import catalog_dir

    root = tmp_path / "catalog"
    shutil.copytree(real_fixtures_root / PROBE_DIR, root / PROBE_DIR)
    monkeypatch.setattr(catalog_dir, "catalog_root", lambda: root)
    return root


def _ship_an_upgrade(catalog_root: Path) -> bytes:
    """The catalog's manifest changes at an unchanged version, and the release
    refreshes its committed integrity map with it. Answers the new bytes."""
    from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity

    manifest = catalog_root / PROBE_DIR / "manifest.json"
    manifest.write_bytes(manifest.read_bytes() + b"\n")
    refresh_package_integrity(manifest.parent)
    return manifest.read_bytes()


def test_a_stale_installed_package_is_refreshed_from_the_catalog(
    tmp_curio, movable_catalog,
):
    """The #194 delivery bug, at the unit layer: the catalog moves, and the
    copy nobody changed follows it."""
    install_package_from_directory("guest", movable_catalog / PROBE_DIR)
    probe = _probe_file("guest", PROBE_DIR)
    assert probe.read_bytes() == (movable_catalog / PROBE_DIR / "manifest.json").read_bytes(), (
        "install did not copy faithfully"
    )

    upgraded = _ship_an_upgrade(movable_catalog)
    assert probe.read_bytes() != upgraded

    seed_dev_packages(user_key="guest")

    assert probe.read_bytes() == upgraded, (
        "a stale installed package was not refreshed, so a fix shipped inside "
        "a package at an unchanged version never reaches an existing install"
    )
    assert _state()[PROBE_DIR]["catalogCopy"] == _store_digest("guest", PROBE_DIR)


_LEGACY_RECORDS = pytest.mark.parametrize(
    "legacy_record", [None, {"seededAt": 1.0, "fixtureMtime": 1.0}],
    ids=["no-record", "old-seeder-record"],
)


def _catalog_once_shipped(monkeypatch, dir_name: str, digest: str) -> None:
    """Make *digest* one the catalog shipped for *dir_name* in an earlier release."""
    known = {**seed_state.legacy_catalog_digests(), dir_name: frozenset({digest})}
    monkeypatch.setattr(seed_state, "legacy_catalog_digests", lambda: known)


@_LEGACY_RECORDS
def test_an_untouched_copy_from_before_the_record_is_refreshed_once_then_recorded(
    tmp_curio, movable_catalog, monkeypatch, legacy_record,
):
    """#194 for a copy with no origin on record: it is byte for byte an earlier
    release's catalog copy, so an upgrade reaches it. The pass that refreshes
    it records it, so later passes follow the ordinary catalog track."""
    install_package_from_directory("guest", movable_catalog / PROBE_DIR)
    _catalog_once_shipped(monkeypatch, PROBE_DIR, _store_digest("guest", PROBE_DIR))
    seed_state.put("guest", PROBE_DIR, legacy_record)

    upgraded = _ship_an_upgrade(movable_catalog)
    seed_dev_packages(user_key="guest")

    assert _probe_file("guest", PROBE_DIR).read_bytes() == upgraded
    assert _state()[PROBE_DIR]["catalogCopy"] == _store_digest("guest", PROBE_DIR)


@_LEGACY_RECORDS
def test_a_changed_copy_with_no_origin_on_record_is_kept_as_the_users(
    tmp_curio, movable_catalog, legacy_record,
):
    """The audit's P1: a copy with no origin on record that differs from the
    catalog and is not a catalog copy may be the user's work. A record from
    before #564 looks like this, and so does one that was lost: a corrupt or
    missing state file, or a record write that failed. It is kept, recorded as
    the user's, and still kept after the catalog moves."""
    install_package_from_directory("guest", movable_catalog / PROBE_DIR)
    probe = _probe_file("guest", PROBE_DIR)
    _diverge_store_copy(probe)
    changed = probe.read_bytes()
    seed_state.put("guest", PROBE_DIR, legacy_record)

    seed_dev_packages(user_key="guest")

    assert probe.read_bytes() == changed, "the catalog's copy replaced a copy that may be the user's"
    rec = _state()[PROBE_DIR]
    assert rec.get("installedAt") is not None and "catalogCopy" not in rec

    _ship_an_upgrade(movable_catalog)
    seed_dev_packages(user_key="guest")

    assert probe.read_bytes() == changed


@_LEGACY_RECORDS
def test_a_copy_from_before_the_record_edited_in_place_is_kept(
    tmp_curio, movable_catalog, monkeypatch, legacy_record,
):
    """A metadata edit before #564 rewrote ``manifest.json`` and left
    ``integrity.json`` alone, so the copy's map is still a catalog map. Its
    files no longer match that map, and that is what shows the edit."""
    install_package_from_directory("guest", movable_catalog / PROBE_DIR)
    _catalog_once_shipped(monkeypatch, PROBE_DIR, _store_digest("guest", PROBE_DIR))
    probe = _probe_file("guest", PROBE_DIR)
    edited = json.loads(probe.read_text(encoding="utf-8"))
    edited["description"] = "My own notes"
    probe.write_text(json.dumps(edited, indent=2), encoding="utf-8")
    seed_state.put("guest", PROBE_DIR, legacy_record)

    _ship_an_upgrade(movable_catalog)
    seed_dev_packages(user_key="guest")

    assert json.loads(probe.read_text(encoding="utf-8"))["description"] == "My own notes"


def test_the_shipped_catalog_digest_history_is_well_formed():
    """The frozen history the rule above reads. Not tied to the current
    catalog: a copy whose digest postdates the file is kept, which is safe."""
    import re

    history = seed_state.legacy_catalog_digests()
    for dir_name in (
        "curio.media@1",
        "curio.streetvision@1", "curio.weather@1",
    ):
        assert history.get(dir_name), f"no catalog digests for {dir_name}"
        assert all(re.fullmatch(r"[0-9a-f]{64}", d) for d in history[dir_name])


@pytest.mark.parametrize("writer", ["install", "uninstall", "metadata-edit"])
def test_store_writers_wait_for_the_store_lock(tmp_curio, real_fixtures_root, writer):
    """Installs, uninstalls and metadata edits change the store under the lock
    the seeder swaps under (memo dev/99). Without it, a seeding pass could
    decide to refresh a copy and then swap the catalog's over a change that
    landed in between, and a reader could see the package missing."""
    from utk_curio.backend.app.packages.application.metadata import patch_package_metadata
    from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock

    if writer != "install":
        install_package_from_directory("guest", real_fixtures_root / PROBE_DIR)
    run = {
        "install": lambda: install_package_from_directory("guest", real_fixtures_root / PROBE_DIR),
        "uninstall": lambda: uninstall_package("guest", PROBE_DIR),
        "metadata-edit": lambda: patch_package_metadata("guest", PROBE_DIR, {"description": "mine"}),
    }[writer]
    done = threading.Event()
    errors: list[BaseException] = []

    def _snapshot() -> list[tuple[str, int, int]]:
        base = user_packages_dir("guest")
        return sorted(
            (str(p.relative_to(base)), p.stat().st_mtime_ns, p.stat().st_size)
            for p in base.rglob("*") if p.is_file() and p.name != ".seed.lock"
        )

    def _write():
        try:
            run()
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)
        finally:
            done.set()

    with package_seed_lock("guest"):
        before = _snapshot()
        worker = threading.Thread(target=_write)
        worker.start()
        finished_early = done.wait(2.0)
        during = _snapshot()
    worker.join(60)

    assert not errors, errors
    assert not finished_early, f"the {writer} finished while the store lock was held"
    assert during == before, f"the {writer} changed the store while the lock was held"
    assert done.is_set()


def test_a_copy_from_before_the_record_that_matches_the_catalog_is_adopted(
    tmp_curio, real_fixtures_root,
):
    """Identical to the catalog, so it is the catalog's copy: recorded as one in
    place, and from then on a catalog change reaches it."""
    install_package_from_directory("guest", real_fixtures_root / PROBE_DIR)
    seed_state.clear("guest", PROBE_DIR)

    seeded = seed_dev_packages(user_key="guest")

    assert PROBE_DIR not in seeded, "adoption re-copied the package"
    assert _state()[PROBE_DIR]["catalogCopy"] == _store_digest("guest", PROBE_DIR)


def test_a_copy_the_user_replaced_is_kept_when_the_catalog_moves(
    tmp_curio, movable_catalog, tmp_path,
):
    """An upload, a factory install or a promotion over a catalog copy writes
    the user's own content, and the next catalog change must not undo it."""
    from utk_curio.backend.app.packages.application.store_install import (
        install_package_from_archive,
    )
    from utk_curio.backend.app.packages.repositories.archive import zip_package_tree

    install_package_from_directory("guest", movable_catalog / PROBE_DIR)
    mine = tmp_path / "mine" / PROBE_DIR
    shutil.copytree(movable_catalog / PROBE_DIR, mine)
    (mine / "README.md").write_text("my own notes\n", encoding="utf-8")
    install_package_from_archive("guest", zip_package_tree(mine), replace=True)

    _ship_an_upgrade(movable_catalog)
    seed_dev_packages(user_key="guest")

    readme = _probe_file("guest", PROBE_DIR, "README.md")
    assert readme.is_file() and readme.read_text(encoding="utf-8") == "my own notes\n", (
        "the catalog's copy replaced the user's"
    )


def test_a_catalog_copy_changed_in_place_is_kept_when_the_catalog_moves(
    tmp_curio, movable_catalog,
):
    """Whatever changed it, a catalog copy whose map no longer has the recorded
    digest is not the catalog's any more."""
    install_package_from_directory("guest", movable_catalog / PROBE_DIR)
    probe = _probe_file("guest", PROBE_DIR)
    _diverge_store_copy(probe)
    changed = probe.read_bytes()

    _ship_an_upgrade(movable_catalog)
    seed_dev_packages(user_key="guest")

    assert probe.read_bytes() == changed


def test_a_failed_dependency_install_leaves_no_record_behind(
    tmp_curio, real_fixtures_root, monkeypatch,
):
    """The rollback deletes the copy, so it deletes the record that describes it."""
    from utk_curio.backend.app.packages.application import provisioning
    from utk_curio.backend.app.packages.application.store_install import (
        _ensure_user_store_install,
    )
    from utk_curio.backend.app.packages.domain.errors import PackageServiceError
    from utk_curio.backend.app.packages.infrastructure.pip_runner import PipInstallError

    def _fail(*_a, **_kw):
        raise PipInstallError("ERROR: No matching distribution found")

    monkeypatch.setattr(provisioning, "provision_python_deps", _fail)

    with pytest.raises(PackageServiceError):
        _ensure_user_store_install("guest", PROBE_DIR)

    assert PROBE_DIR not in _installed_names()
    assert PROBE_DIR not in _state()


def test_an_uninstalled_package_is_not_resurrected_by_the_refresh(
    tmp_curio, real_fixtures_root,
):
    """The limit that matters: refreshing must not undo an uninstall.

    The refresh only ever looks at packages the store already holds, so a
    tombstoned one is not a candidate — but that is the property worth pinning,
    because the obvious implementation (widen the seed plan to the whole
    catalog) would resurrect it.
    """
    dir_name = "curio.weather@1"
    install_package_from_directory("guest", real_fixtures_root / dir_name)
    uninstall_package("guest", dir_name)
    assert dir_name not in _installed_names()

    seed_dev_packages(user_key="guest")

    assert dir_name not in _installed_names(), (
        "the refresh brought back a package the user uninstalled"
    )


# ---------------------------------------------------------------------------
# A refresh pins the backend entry of the copy it puts in place: each call of
# a handler checks its entry against that pin.
# ---------------------------------------------------------------------------

COUNTER_DIR = "ai.test.counter@1"

#: The counter's handler, and the same handler as a republish changes it: its
#: count goes by another name.
_COUNT = (
    "def _count(payload):\n"
    "    return {'words': len(str(payload.get('text', '')).split())}\n"
    "HANDLERS = {'word-count': _count}\n"
)
_COUNT_CHANGED = _COUNT.replace("'words'", "'count'")


def _counter_archive(manifest_dict, make_archive, handler: str | None) -> bytes:
    """The counter's archive: with a backend part whose entry is *handler*,
    or with none when *handler* is None."""
    manifest = manifest_dict(package_id="ai.test.counter")
    if handler is None:
        return make_archive(manifest=manifest)
    manifest["permissions"] = ["server-code"]
    manifest["backend"] = {
        "entry": "backend/handler.py",
        "handlers": [{"name": "word-count", "timeoutClass": "quick"}],
    }
    return make_archive(manifest=manifest, extra_files={"backend/handler.py": handler.encode()})


@pytest.fixture()
def publish_counter(tmp_path, monkeypatch, manifest_dict, make_archive):
    """Publishes the counter to a catalog of the test's own, the one the seed
    pass reads: with a backend part whose entry is the handler it is given,
    or with none, and again over the copy there, as a republish does."""
    from utk_curio.backend.app.packages.repositories import catalog_dir

    catalog = tmp_path / "catalog"
    catalog.mkdir()
    monkeypatch.setattr(catalog_dir, "catalog_root", lambda: catalog)

    def publish(handler: str | None, *, replace: bool = False) -> None:
        archive = _counter_archive(manifest_dict, make_archive, handler)
        catalog_dir.publish_package_archive_to_catalog_dir(archive, catalog, replace=replace)

    return publish


def _account_key(client, user) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    with client.application.app_context():
        return _user_dir_key(user)


def test_a_refresh_of_a_catalog_copy_pins_its_new_entry_and_its_changed_handler_runs(
    client, user_and_token, tmp_curio, publish_counter,
):
    """A publisher republishes a package with a backend part, its handler
    changed, and the seed pass refreshes the copy an account added from the
    catalog: a call of the handler runs the new code, checked against a pin
    of the new entry."""
    from utk_curio.backend.app.packages.application.store_install import install_from_catalog
    from utk_curio.backend.app.packages.infrastructure import backend_runtime

    user, bearer = user_and_token
    key = _account_key(client, user)
    publish_counter(_COUNT)
    install_from_catalog(key, COUNTER_DIR, replace=False)
    assert backend_runtime.pinned_entry_digest(key, COUNTER_DIR) == backend_runtime.entry_digest(_COUNT.encode())
    publish_counter(_COUNT_CHANGED, replace=True)
    seeded = seed_dev_packages(user_key=key)
    assert COUNTER_DIR in seeded

    r = client.post(f"/api/packages/{COUNTER_DIR}/backend/word-count",
                    json={"payload": {"text": "a b"}}, headers={"Authorization": f"Bearer {bearer}"})

    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["reply"]["result"] == {"count": 2}
    assert backend_runtime.pinned_entry_digest(key, COUNTER_DIR) == backend_runtime.entry_digest(
        _COUNT_CHANGED.encode()
    )


def test_a_refresh_that_adds_a_backend_part_pins_its_entry(tmp_curio, publish_counter):
    """A republish adds a backend part to a package, and the seed pass
    refreshes the store's copy from the catalog: the new entry is pinned, so
    each call of its handlers checks it."""
    from utk_curio.backend.app.packages.application.store_install import install_from_catalog
    from utk_curio.backend.app.packages.infrastructure import backend_runtime

    publish_counter(None)
    install_from_catalog("guest", COUNTER_DIR, replace=False)
    assert backend_runtime.pinned_entry_digest("guest", COUNTER_DIR) is None
    publish_counter(_COUNT, replace=True)

    seeded = seed_dev_packages(user_key="guest")

    assert COUNTER_DIR in seeded
    assert backend_runtime.pinned_entry_digest("guest", COUNTER_DIR) == backend_runtime.entry_digest(
        _COUNT.encode()
    )
