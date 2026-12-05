"""Curio takes every Autark package from npm, each at one exact release.

The frontend's tree takes autk-grammar, autk-compute, autk-core, autk-db,
autk-map and autk-plot; the repo root's tree, which the sandbox's Node and the
Discovery Catalog's OpenStreetMap downloads load autk-db from, takes autk-db
and autk-grammar, whose data entry imports autk-db alone, and with them the
Autark packages autk-grammar depends on. Each tree's lockfile holds one copy
of each, from the registry. No package.json installs a package from a file or
overrides an Autark package, and the frontend keeps no Autark package of its
own (``utk_curio/frontend/urban-workflows/vendor/autark/``).

The Autark packages, all but autk-grammar, which is released on its own, are
one release, 5.0.0-rc.3, and 4.1.0 or later: from 4.1.0 on, autk-map draws a
map on demand (adapters/node/autkMapDrawing). autk-grammar is one exact
release, 5.7.2, which drives autk-map and autk-db by their Autark
5.0.0-rc.2 names (``setSelection``, ``activeClickLayer``, ``MapEvent.CLICK``,
a workspace's ``crs``), takes 5.0.0-rc.3 through its range, ``^5.0.0-rc.2``,
and whose maps' ``showUi`` takes an object: the shipped dataflows' maps hide
their legend with ``{ legend: false }``. It is also 4.1.0 or later, which
lists the maps a run drew (`AutkGrammar.maps`), where Curio takes a node's
maps from (`grammarMaps`); 4.5.0 or later, whose map layers take
``pointSize``; 5.0.0 or later, whose keys Curio's documents and loaders
use (``wgslFunction``, a join's ``dataRef`` and ``joinDataRef``); 5.2.0
or later, in both trees, whose data adapter loads every source Curio's
loaders hand it and sets up a document's ``workspaces``, whose plots take the
keys of their colors, ticks, titles and selection, and whose compute reads a
pass's ``fromFeature`` table as the run's GeoJSON source gave it; 5.4.0
or later, in both trees, whose maps take the map keys of autk-map, whose
camera takes a center and a tour, and whose compute runs windows and
clusters passes; 5.5.1 or later, in both trees, whose passes keep their
results in autk-db (``writeBack``), whose sources run after compute
(``after``, its ``dataPhases``), whose heatmap without ``groupBy`` counts its
rows and whose heatmap entry without ``aggregateFn`` is refused; and 5.6.0 or
later, in both trees, whose batched passes pack every polygon of a building
part, so a shadow pass's ring reads each of them, and in the
frontend for the public calls Curio's map node and compute step use in place
of the grammar's private fields: a host's own adapters around a run's
(``wrapComputeAdapter``, ``wrapDataAdapter``), the steps of a run on a
database the host owns (``createComputeSteps``) and what a run handed each map
layer (``mapLayer``'s ``collection``).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
FRONTEND = REPO_ROOT / "utk_curio" / "frontend" / "urban-workflows"
#: Where the frontend kept the Autark packages it installed from tarballs.
VENDOR = FRONTEND / "vendor" / "autark"
REGISTRY = "https://registry.npmjs.org"

#: Each npm tree, and the Autark packages its package.json names.
TREES = {
    "frontend": (FRONTEND, ("autk-grammar", "autk-compute", "autk-core", "autk-db", "autk-map", "autk-plot")),
    "repo root": (REPO_ROOT, ("autk-db", "autk-grammar")),
}

#: Every Autark package: the only ones a lockfile may hold.
AUTARK = ("autk-compute", "autk-core", "autk-db", "autk-grammar", "autk-map", "autk-plot")

#: The package released apart from the others.
GRAMMAR = "autk-grammar"

#: The one release of every Autark package but autk-grammar, in both trees.
AUTARK_VERSION = "5.0.0-rc.3"

#: The one release of autk-grammar, in both trees: it drives autk-map and
#: autk-db by their Autark 5.0.0-rc.2 names, takes ``AUTARK_VERSION`` through
#: its range (``^5.0.0-rc.2``), and its maps' ``showUi`` takes an object, as
#: the shipped dataflows' ``{ legend: false }``.
GRAMMAR_VERSION = "5.7.2"

#: The keys of a package.json that name packages to install.
DEPENDENCY_KEYS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")

#: The first Autark release whose maps draw on demand.
ON_DEMAND_RELEASE = (4, 1, 0)

#: The first autk-grammar release that lists the maps a run drew.
GRAMMAR_MAPS_RELEASE = (4, 1, 0)

#: The first autk-grammar release whose map layers take ``pointSize``.
GRAMMAR_POINT_SIZE_RELEASE = (4, 5, 0)

#: The first autk-grammar release with the keys Curio's documents and loaders
#: use: ``wgslFunction``, and a join's ``dataRef`` and ``joinDataRef``.
GRAMMAR_KEYS_RELEASE = (5, 0, 0)

#: The first autk-grammar release whose data adapter loads the sources Curio's
#: loaders hand it (``sql``, ``update``, ``drop``, ``tagSets``) and sets up a
#: document's ``workspaces``, whose plots take the keys Curio's documents write
#: (``colorMapInterpolator``, ``axisLabels``, ``selection``, ...), and whose
#: compute reads a ``fromFeature`` table as the run's GeoJSON source gave it,
#: which Curio's map nodes rely on.
GRAMMAR_SOURCES_AND_PLOTS_RELEASE = (5, 2, 0)

#: The first autk-grammar release whose maps take every key Curio's documents
#: and agents write of autk-map (``terrain``, ``pickedComps``, ``skippedComps``,
#: ``widthBy``, ``legend``, ``layerType``, ``showUi``, a style's colors, ...),
#: whose camera takes a ``center`` and a ``motion`` and exports the player Curio
#: plays a tour with (``playCameraMotion``), and whose compute runs ``windows``
#: and ``clusters`` passes.
GRAMMAR_MAPS_CAMERA_AND_COMPUTE_RELEASE = (5, 4, 0)

#: The first autk-grammar release whose passes keep their results in autk-db
#: (``writeBack``), whose sources run after compute (``after: 'compute'``) and
#: whose two entries export the split a node runs them by (``dataPhases``),
#: whose heatmap without ``groupBy`` counts its rows, whose heatmap entry without
#: ``aggregateFn`` is refused, and whose map that starts with a raster is placed
#: at the raster.
GRAMMAR_WRITE_BACK_RELEASE = (5, 5, 1)

#: The first autk-grammar release whose batched entries that read the geometry
#: pack each polygon of a MultiPolygon or a GeometryCollection as a feature of
#: its own, so a shadow pass's ``ring``, its buildings' batched
#: ``geometry.coordinates.0``, reads every polygon of a building part. The
#: passes bind each road by the geometry itself (``seg: "geometry"``), which
#: autk-compute reads line by line, so the ring alone needs this release.
GRAMMAR_EVERY_POLYGON_RELEASE = (5, 6, 0)

#: The first autk-grammar release with the public calls Curio's map node and
#: compute step make in place of the grammar's private fields: ``AutkGrammar``'s
#: options (``wrapComputeAdapter``, which checks each pass, and
#: ``wrapDataAdapter``, which hands a run the node's own database and loads its
#: rasters), ``createComputeSteps`` and ``mapLayer``'s ``collection``. A build
#: before it takes no options and says nothing, so a node's passes would run
#: unchecked.
GRAMMAR_HOST_CALLS_RELEASE = (5, 6, 0)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _version(name: str) -> str:
    """The one release of the Autark package *name* both trees take."""
    return GRAMMAR_VERSION if name == GRAMMAR else AUTARK_VERSION


def _release(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("-")[0].split("."))


def _autark_copies(entries: dict) -> dict[str, list[str]]:
    """Each Autark package a lockfile's *entries* hold, with the path of each
    copy, wherever npm put it: an entry is a package's copy when its path ends
    in ``@urban-toolkit/<name>``, so a package nested under an Autark package
    (``node_modules/@urban-toolkit/autk-db/node_modules/apache-arrow``) is not."""
    copies: dict[str, list[str]] = {}
    for path in entries:
        installed = path.rsplit("node_modules/", 1)[-1]
        if installed.startswith("@urban-toolkit/"):
            copies.setdefault(installed.removeprefix("@urban-toolkit/"), []).append(path)
    return {name: sorted(paths) for name, paths in copies.items()}


def _override_keys(overrides) -> list[str]:
    """Every package an npm ``overrides`` block names, at any depth."""
    if not isinstance(overrides, dict):
        return []
    names = []
    for name, value in overrides.items():
        names += [name, *_override_keys(value)]
    return names


@pytest.mark.parametrize("tree", sorted(TREES))
def test_package_json_pins_each_release_from_npm(tree):
    """Each tree's package.json names its Autark packages, and no other, each
    at its one exact release: no range, no file, no tag."""
    root, packages = TREES[tree]
    dependencies = _read(root / "package.json")["dependencies"]
    taken = {name: spec for name, spec in dependencies.items() if name.startswith("@urban-toolkit/")}
    expected = {f"@urban-toolkit/{name}": _version(name) for name in packages}
    assert taken == expected, f"the {tree} package.json takes {taken}, not {expected}"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_nothing_installs_from_a_file_or_overrides_an_autark_package(tree):
    """npm installs every package of each tree from the registry: no
    package.json names a ``file:`` spec, none overrides an Autark package, so
    autk-grammar gets the copy the tree names, and no lockfile entry is a link
    or a file."""
    root, _packages = TREES[tree]
    manifest = _read(root / "package.json")
    from_files = {
        name: spec
        for key in DEPENDENCY_KEYS
        for name, spec in (manifest.get(key) or {}).items()
        if str(spec).startswith("file:")
    }
    assert from_files == {}, f"the {tree} package.json installs {from_files} from files"
    overridden = sorted(
        name for name in _override_keys(manifest.get("overrides")) if name.startswith("@urban-toolkit/")
    )
    assert overridden == [], f"the {tree} package.json overrides {overridden}"
    entries = _read(root / "package-lock.json")["packages"]
    local = sorted(
        path for path, entry in entries.items()
        if entry.get("link") or str(entry.get("resolved", "")).startswith("file:")
    )
    assert local == [], f"the {tree} lockfile installs these from files or links: {local}"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_the_lockfile_takes_one_copy_of_each_from_the_registry(tree):
    """Each tree's lockfile was made from its package.json, and holds one copy
    of each Autark package, its package.json's and the ones autk-grammar
    depends on, at its one release, from the registry."""
    root, packages = TREES[tree]
    entries = _read(root / "package-lock.json")["packages"]
    named = {
        name: spec for name, spec in entries[""].get("dependencies", {}).items() if name.startswith("@urban-toolkit/")
    }
    assert named == {f"@urban-toolkit/{name}": _version(name) for name in packages}, (
        f"the {tree} lockfile was made from another package.json, which takes {named}"
    )
    copies = _autark_copies(entries)
    assert {*packages, "autk-core"} <= set(copies), f"the {tree} lockfile holds only {sorted(copies)}"
    assert set(copies) <= set(AUTARK), f"the {tree} lockfile holds {sorted(set(copies) - set(AUTARK))}"
    for name, paths in copies.items():
        top = f"node_modules/@urban-toolkit/{name}"
        assert paths == [top], f"the {tree} lockfile holds these copies of {name}: {paths}"
        entry = entries[top]
        version = entry.get("version", "")
        assert version == _version(name), f"the {tree} lockfile has {name} {version}, not {_version(name)}"
        assert entry.get("resolved") == f"{REGISTRY}/@urban-toolkit/{name}/-/{name}-{version}.tgz", (
            f"the {tree} lockfile resolves {name} to {entry.get('resolved')!r}"
        )
        assert str(entry.get("integrity", "")).startswith("sha512-"), f"{name} has no integrity in the {tree} lockfile"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_the_autark_packages_are_one_release_whose_maps_draw_on_demand(tree):
    root, _packages = TREES[tree]
    entries = _read(root / "package-lock.json")["packages"]
    versions = {
        path: entries[path].get("version", "")
        for name, paths in _autark_copies(entries).items()
        if name != GRAMMAR
        for path in paths
    }
    assert versions, f"the {tree} lockfile holds no Autark package but autk-grammar"
    assert len(set(versions.values())) == 1, f"the {tree} lockfile mixes Autark releases: {versions}"
    release = next(iter(versions.values()))
    assert _release(release) >= ON_DEMAND_RELEASE, (
        f"the {tree} lockfile takes Autark {release}, whose maps do not draw on demand: 4.1.0 is the first that does"
    )


def test_the_grammar_lists_the_maps_a_run_drew():
    entries = _read(FRONTEND / "package-lock.json")["packages"]
    version = entries.get(f"node_modules/@urban-toolkit/{GRAMMAR}", {}).get("version", "")
    assert version, "the frontend lockfile has no autk-grammar"
    assert _release(version) >= GRAMMAR_MAPS_RELEASE, (
        f"the frontend lockfile takes autk-grammar {version}, which does not list the maps a run drew "
        f"(AutkGrammar.maps): 4.1.0 is the first that does"
    )


def test_the_grammars_map_layers_take_a_point_size():
    entries = _read(FRONTEND / "package-lock.json")["packages"]
    version = entries.get(f"node_modules/@urban-toolkit/{GRAMMAR}", {}).get("version", "")
    assert version, "the frontend lockfile has no autk-grammar"
    assert _release(version) >= GRAMMAR_POINT_SIZE_RELEASE, (
        f"the frontend lockfile takes autk-grammar {version}, whose map layers take no pointSize: "
        f"4.5.0 is the first whose do"
    )


def test_the_grammar_takes_the_keys_curio_writes():
    entries = _read(FRONTEND / "package-lock.json")["packages"]
    version = entries.get(f"node_modules/@urban-toolkit/{GRAMMAR}", {}).get("version", "")
    assert version, "the frontend lockfile has no autk-grammar"
    assert _release(version) >= GRAMMAR_KEYS_RELEASE, (
        f"the frontend lockfile takes autk-grammar {version}, which does not read the keys Curio's documents "
        f"use (wgslFunction, a join's dataRef and joinDataRef): 5.0.0 is the first that does"
    )


@pytest.mark.parametrize("tree", sorted(TREES))
def test_the_grammar_loads_the_sources_and_draws_the_plot_keys_curio_uses(tree):
    """Both trees take autk-grammar 5.2.0 or later: the frontend's loader and
    plots, and the sandbox's loader of a run on the server, which imports its
    data entry."""
    root, _packages = TREES[tree]
    spec = _read(root / "package.json")["dependencies"].get(f"@urban-toolkit/{GRAMMAR}", "")
    version = _read(root / "package-lock.json")["packages"].get(f"node_modules/@urban-toolkit/{GRAMMAR}", {}).get("version", "")
    for what, held in (("package.json", spec), ("lockfile", version)):
        assert re.fullmatch(r"\d+\.\d+\.\d+", held) and _release(held) >= GRAMMAR_SOURCES_AND_PLOTS_RELEASE, (
            f"the {tree} {what} takes autk-grammar {held!r}, which does not load sql, update and drop sources or "
            f"workspaces, draw a plot's colors, ticks, titles and selection, or read a pass's fromFeature table as "
            f"its source gave it: 5.2.0 is the first that does"
        )
    assert spec == version, f"the {tree} package.json takes autk-grammar {spec}, its lockfile {version}"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_the_grammar_draws_the_map_keys_and_runs_the_camera_and_compute_keys_curio_uses(tree):
    """Both trees take autk-grammar 5.4.0 or later: its map, camera and compute
    keys, which a node's run draws and its agents write, and the sandbox's
    loader, which imports its data entry, of the same release."""
    root, _packages = TREES[tree]
    spec = _read(root / "package.json")["dependencies"].get(f"@urban-toolkit/{GRAMMAR}", "")
    version = _read(root / "package-lock.json")["packages"].get(f"node_modules/@urban-toolkit/{GRAMMAR}", {}).get("version", "")
    for what, held in (("package.json", spec), ("lockfile", version)):
        assert re.fullmatch(r"\d+\.\d+\.\d+", held) and _release(held) >= GRAMMAR_MAPS_CAMERA_AND_COMPUTE_RELEASE, (
            f"the {tree} {what} takes autk-grammar {held!r}, which does not draw a map's terrain, its picked and hidden "
            f"features, its line widths, legend, layer types, colors and controls, play a camera's center and tour, "
            f"or run windows and clusters passes: 5.4.0 is the first that does"
        )
    assert spec == version, f"the {tree} package.json takes autk-grammar {spec}, its lockfile {version}"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_the_grammar_keeps_pass_results_and_runs_sources_after_compute(tree):
    """Both trees take autk-grammar 5.5.1 or later: a node's run keeps a pass's
    result in autk-db and runs its sources after compute, and both loaders, the
    sandbox's of the same release, load a section's sources after compute after
    the others, through its ``dataPhases``."""
    root, _packages = TREES[tree]
    spec = _read(root / "package.json")["dependencies"].get(f"@urban-toolkit/{GRAMMAR}", "")
    version = _read(root / "package-lock.json")["packages"].get(f"node_modules/@urban-toolkit/{GRAMMAR}", {}).get("version", "")
    for what, held in (("package.json", spec), ("lockfile", version)):
        assert re.fullmatch(r"\d+\.\d+\.\d+", held) and _release(held) >= GRAMMAR_WRITE_BACK_RELEASE, (
            f"the {tree} {what} takes autk-grammar {held!r}, which does not keep a pass's result in autk-db "
            f"(writeBack), run a source after compute (after, dataPhases), count a heatmap's rows without groupBy "
            f"or refuse a heatmap entry without aggregateFn: 5.5.1 is the first that does"
        )
    assert spec == version, f"the {tree} package.json takes autk-grammar {spec}, its lockfile {version}"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_the_grammar_packs_every_polygon_of_a_building_part(tree):
    """Both trees take autk-grammar 5.6.0 or later: the shadow passes of
    examples 06, 07 and 38 read the ring of every polygon of a building part
    OpenStreetMap maps as one element of several polygons (their batched
    ``ring``, ``geometry.coordinates.0``). Their roads are bound by the
    geometry itself (``seg: "geometry"``), which autk-compute reads line by
    line, so the ring alone needs 5.6.0."""
    root, _packages = TREES[tree]
    spec = _read(root / "package.json")["dependencies"].get(f"@urban-toolkit/{GRAMMAR}", "")
    version = _read(root / "package-lock.json")["packages"].get(f"node_modules/@urban-toolkit/{GRAMMAR}", {}).get("version", "")
    for what, held in (("package.json", spec), ("lockfile", version)):
        assert re.fullmatch(r"\d+\.\d+\.\d+", held) and _release(held) >= GRAMMAR_EVERY_POLYGON_RELEASE, (
            f"the {tree} {what} takes autk-grammar {held!r}, whose batched passes pack a building part of several "
            f"polygons as a box of zeros: 5.6.0 is the first that packs every polygon"
        )
    assert spec == version, f"the {tree} package.json takes autk-grammar {spec}, its lockfile {version}"


def test_the_grammar_gives_the_host_calls_curio_makes():
    """The frontend takes autk-grammar 5.6.0 or later: a map node hands its
    grammar adapters of its own (``wrapComputeAdapter``, ``wrapDataAdapter``),
    a compute step runs a document's steps on its own database
    (``createComputeSteps``), and the e2e tests read what a run handed each map
    layer (``mapLayer``'s ``collection``)."""
    spec = _read(FRONTEND / "package.json")["dependencies"].get(f"@urban-toolkit/{GRAMMAR}", "")
    version = _read(FRONTEND / "package-lock.json")["packages"].get(f"node_modules/@urban-toolkit/{GRAMMAR}", {}).get("version", "")
    for what, held in (("package.json", spec), ("lockfile", version)):
        assert re.fullmatch(r"\d+\.\d+\.\d+", held) and _release(held) >= GRAMMAR_HOST_CALLS_RELEASE, (
            f"the frontend {what} takes autk-grammar {held!r}, which takes no adapters of a host's own "
            f"(wrapComputeAdapter, wrapDataAdapter) and gives no createComputeSteps or mapLayer collection: "
            f"5.6.0 is the first that does"
        )
    assert spec == version, f"the frontend package.json takes autk-grammar {spec}, its lockfile {version}"


def test_the_frontend_keeps_no_autark_package_of_its_own():
    """No folder of the frontend holds an Autark package: every one comes
    from npm."""
    assert not VENDOR.exists(), (
        f"{VENDOR} is back: Curio takes every Autark package from npm, at the release each package.json pins"
    )
