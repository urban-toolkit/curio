"""Curio takes every Autark package from npm, each at one exact release, but
autk-compute, autk-db, autk-map, autk-plot and autk-grammar, which it takes
from the tarballs in ``utk_curio/frontend/urban-workflows/vendor/autark/``
(whose README says how each was packed) until their releases hold their
changes.

The frontend's tree takes autk-grammar, autk-compute, autk-core, autk-db,
autk-map and autk-plot; the repo root's tree, which the sandbox's Node and the
Discovery Catalog's OpenStreetMap downloads load autk-db from, takes autk-db
and autk-grammar, whose data entry imports autk-db alone, and with them the
Autark packages autk-grammar depends on. Each tree's lockfile holds one copy
of each, from the registry, but those the tree vendors, each from its tarball.
Both trees vendor autk-db 5.0.0-curio.1, release 5.0.0 with
urban-toolkit/autark#161 (``destroy()`` ends a database's DuckDB-Wasm worker at
once), which autk-grammar's data adapter uses too. The frontend's vendors four
more:

- autk-compute 5.0.0-curio.2, release 5.0.0 whose render pipeline also takes
  the looks themselves (``viewpoints.samples``), a class a layer's pixels count
  under (``countAs``) and a count of each object's pixels (``coverage``), and
  with what Autark's main draws a city from the sun with and sends rays through
  it (``ComputeRender.prepare``, ``ComputeRaycast``, ``GpuWorkspace``);
- autk-map 5.0.0-curio.6, release 5.0.0 with urban-toolkit/autark#162 (a map's
  tiles can be selected), urban-toolkit/autark#163 (a tile's address can name
  the tile by its edges, ``{bbox-epsg-3857}``), urban-toolkit/autark#164 (no
  dark line beside the empty parts of a map tile or a raster),
  urban-toolkit/autark#174 (a raster is colored once, as it is drawn, each of
  its distinct values once) and urban-toolkit/autark#175 (the map draws its
  arrows itself, thin lines stay whole on terrain, the ground shows through a
  lit area, and ``idle`` waits for the last map tiles to be drawn), and with a
  lens people drag over a map (``setLens``, ``isLens``);
- autk-plot 5.0.0-curio.1, release 5.0.0 with autk-plot's changes of
  urban-toolkit/autark#175 (axis titles in their place at any scale of the
  page, and brushes on parallel coordinates that take what they cover);
- autk-grammar 5.7.5-curio.5, release 5.7.5 with urban-toolkit/autk-grammar#55
  (a density plot of groups titles its axes by its numbers and their density)
  and the keys of a view: the ``impact`` pass, a render pass's looks by the
  columns of its rows and its count by class, a windows pass by the height of a
  row, a layer of windows, a camera that stands at a row and a plot's ``axis``
  by the start of its columns' names; the ``shade`` pass, the minutes
  buildings keep the sun off a place and which of them do; and a map's
  ``lens``. Its passes, maps and
  plots use that autk-compute, that autk-map and that autk-plot.

The repo root's tree runs no pass and draws no map and no plot: it takes
autk-grammar 5.7.5 from npm, and holds the 5.0.0 of autk-compute, autk-map and
autk-plot from npm that autk-grammar depends on. An npm override in each tree
gives autk-grammar the copies the tree vendors. No package.json installs another package from a file or overrides
another Autark package, and the frontend keeps no other Autark package of its
own.

The Autark packages, all but autk-grammar, which is released on its own, are
one release, 5.0.0, and 4.1.0 or later: from 4.1.0 on, autk-map draws a
map on demand (adapters/node/autkMapDrawing). autk-grammar is one exact
release, 5.7.5, which drives autk-map and autk-db by their Autark 5 names
(``setSelection``, ``activeClickLayer``, ``MapEvent.CLICK``, a workspace's
``crs``), takes 5.0.0 through its range, ``^5.0.0``, and whose maps'
``showUi`` takes an object, which hides a map's legend or its layer menu
alone. It is also 4.1.0 or later, which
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
layer (``mapLayer``'s ``collection``); 5.7.4 or later, in both trees, whose
map layers draw three bands of a raster in true color (``rgbBands``), whose
camera reads a ``zoom`` as a web map's zoom level, and whose ``osm`` sources
read their tag sets from an extract too; and 5.7.5 or later, in both trees,
whose basemaps hand autk-map a layer's selection keys (``isPick``,
``pickedComps``) and the zoom of the tiles a pick selects (``pickZoom``).
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import tarfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
FRONTEND = REPO_ROOT / "utk_curio" / "frontend" / "urban-workflows"
#: Where the frontend keeps the Autark packages Curio installs from tarballs.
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
AUTARK_VERSION = "5.0.0"

#: The one release of autk-grammar, in both trees, the frontend's a build of it
#: with changes of its own (``VENDORED``): it drives autk-map and autk-db by their
#: Autark 5 names, takes ``AUTARK_VERSION`` through its range (``^5.0.0``), and
#: its maps' ``showUi`` takes an object.
GRAMMAR_VERSION = "5.7.5"

#: The Autark packages Curio vendors until their releases hold their changes:
#: autk-compute 5.0.0-curio.2, release 5.0.0 with three options more of its
#: render pipeline and with its main's pictures from the sun and rays; autk-db
#: 5.0.0-curio.1, release 5.0.0 with
#: urban-toolkit/autark#161; autk-map 5.0.0-curio.6, release 5.0.0 with
#: urban-toolkit/autark#162, urban-toolkit/autark#163,
#: urban-toolkit/autark#164, urban-toolkit/autark#174,
#: urban-toolkit/autark#175 and a lens; autk-plot 5.0.0-curio.1, release 5.0.0 with
#: autk-plot's changes of urban-toolkit/autark#175; and autk-grammar
#: 5.7.5-curio.5, release 5.7.5 with urban-toolkit/autk-grammar#55, the keys of
#: a view, the ``shade`` pass and a map's ``lens``. For each its tarball in ``VENDOR``, its
#: version, its npm integrity, and the dependencies of its release on npm, which
#: it keeps.
VENDORED = {
    "autk-compute": {
        "tarball": "urban-toolkit-autk-compute-5.0.0-curio.2.tgz",
        "version": "5.0.0-curio.2",
        "integrity": "sha512-V08z4npsy/U2x/uac1GXe69k+DS9qCXOIEfsdLB8tW9T/KJiFroR1VwUVgaGYDEvAzAK1nRvDv4v/o2+hQNb7w==",
        "dependencies": {
            "@types/geojson": "^7946.0.16",
            "@urban-toolkit/autk-core": "5.0.0",
        },
    },
    "autk-db": {
        "tarball": "urban-toolkit-autk-db-5.0.0-curio.1.tgz",
        "version": "5.0.0-curio.1",
        "integrity": "sha512-kxITywMVIvD5LC7HNqKjFbDwE80HHkhiHM2WgwSfAe1upnZdaNpH0O4h4IS2ASumD7QR3Ux7k9Y8neaGOxiW/w==",
        "dependencies": {
            "@duckdb/duckdb-wasm": "1.33.1-dev57.0",
            "@osmix/pbf": "^0.0.10",
            "@turf/turf": "^7.4.0",
            "@types/emscripten": "^1.41.6",
            "@types/geojson": "^7946.0.16",
            "@urban-toolkit/autk-core": "5.0.0",
            "apache-arrow": "^17.0.0",
            "geotiff": "^3.0.5",
        },
    },
    "autk-map": {
        "tarball": "urban-toolkit-autk-map-5.0.0-curio.6.tgz",
        "version": "5.0.0-curio.6",
        "integrity": "sha512-1u/xKufujHje38MAPIhGOZuWcIoOYttm3NA9l6Pfy9m1MYz0tBZYb+QgQqQqgMU1glXXVTvtdA2aDcGpB3hNvQ==",
        "dependencies": {
            "@kninnug/constrainautor": "^4.1.0",
            "@types/geojson": "^7946.0.16",
            "@urban-toolkit/autk-core": "5.0.0",
            "d3": "^7.9.0",
        },
    },
    "autk-plot": {
        "tarball": "urban-toolkit-autk-plot-5.0.0-curio.1.tgz",
        "version": "5.0.0-curio.1",
        "integrity": "sha512-LL4nWIDHwHPVnxVKtiDj0NIclSG7ATN0vqLUGExmUJyHay6k4BpyEYJvQg1arEh5KSljiEL3hNmL6kjGXoFAyQ==",
        "dependencies": {
            "@types/d3": "^7.4.3",
            "@types/geojson": "^7946.0.16",
            "@urban-toolkit/autk-core": "5.0.0",
            "d3": "^7.9.0",
        },
    },
    "autk-grammar": {
        "tarball": "urban-toolkit-autk-grammar-5.7.5-curio.5.tgz",
        "version": "5.7.5-curio.5",
        "integrity": "sha512-x/6UhZ8MxIHlcVnpkZAvamZVngeADADWXgbLM129frKmNYaM3xo5StZOTCB2lLxhH8i+LKdToiwK+zoQPCkO/Q==",
        "dependencies": {
            "@types/geojson": "^7946.0.16",
            "@urban-toolkit/autk-compute": "^5.0.0",
            "@urban-toolkit/autk-core": "^5.0.0",
            "@urban-toolkit/autk-db": "^5.0.0",
            "@urban-toolkit/autk-map": "^5.0.0",
            "@urban-toolkit/autk-plot": "^5.0.0",
        },
    },
}

#: The vendored packages each tree installs. The repo root's runs no pass and
#: draws no map and no plot, and of autk-grammar it reads the data entry alone.
VENDORED_IN = {
    "frontend": ("autk-compute", "autk-db", "autk-grammar", "autk-map", "autk-plot"),
    "repo root": ("autk-db",),
}

#: Where each tree's package.json names ``VENDOR`` from.
VENDOR_FROM = {
    "frontend": "vendor/autark",
    "repo root": "utk_curio/frontend/urban-workflows/vendor/autark",
}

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

#: The first autk-grammar release whose map layers draw three bands of a
#: raster in true color, and an image of class colors as its classes
#: (``rgbBands``), whose camera reads a ``zoom`` as a web map's zoom level, at
#: the distance Curio's zoom e2e tests measure, and whose ``osm`` sources read
#: their tag sets from a ``.osm.pbf`` extract as well as from Overpass.
GRAMMAR_TRUE_COLOR_RELEASE = (5, 7, 4)

#: The first autk-grammar release whose basemaps take the keys people select a
#: map's tiles by, and hand them to autk-map: ``isPick``, ``pickedComps`` and
#: ``pickZoom``.
GRAMMAR_TILE_PICKS_RELEASE = (5, 7, 5)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _version(name: str) -> str:
    """The one release of the Autark package *name* both trees take."""
    return GRAMMAR_VERSION if name == GRAMMAR else AUTARK_VERSION


def _spec(tree: str, name: str) -> str:
    """How *tree*'s package.json names the vendored package *name*: its
    tarball, by its path from that package.json."""
    return f"file:{VENDOR_FROM[tree]}/{VENDORED[name]['tarball']}"


def _taken(tree: str, name: str) -> str:
    """The spec *tree*'s package.json names the Autark package *name* by."""
    return _spec(tree, name) if name in VENDORED_IN[tree] else _version(name)


def _manifest_in(tarball: Path) -> dict:
    """The package.json an npm tarball holds."""
    with tarfile.open(tarball) as archive:
        return json.load(archive.extractfile("package/package.json"))


def _release(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("-")[0].split("."))


def _grammar_in(tree: str) -> tuple[str, str]:
    """The autk-grammar *tree*'s package.json takes and the one its lockfile
    takes, each by its release: the tarball a tree vendors, and its version,
    stand for the release they are a build of. Any other reads as written."""
    root, _packages = TREES[tree]
    spec = _read(root / "package.json")["dependencies"].get(f"@urban-toolkit/{GRAMMAR}", "")
    entries = _read(root / "package-lock.json")["packages"]
    version = entries.get(f"node_modules/@urban-toolkit/{GRAMMAR}", {}).get("version", "")
    if GRAMMAR not in VENDORED_IN[tree]:
        return spec, version
    build = VENDORED[GRAMMAR]["version"]
    release = build.split("-")[0]
    return release if spec == _spec(tree, GRAMMAR) else spec, release if version == build else version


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
def test_package_json_pins_each_release_from_npm_but_those_it_vendors(tree):
    """Each tree's package.json names its Autark packages, and no other, each
    at its one exact release: no range, no file, no tag, but those the tree
    vendors, each of which it names by its vendored tarball's path."""
    root, packages = TREES[tree]
    dependencies = _read(root / "package.json")["dependencies"]
    taken = {name: spec for name, spec in dependencies.items() if name.startswith("@urban-toolkit/")}
    expected = {f"@urban-toolkit/{name}": _taken(tree, name) for name in packages}
    assert taken == expected, f"the {tree} package.json takes {taken}, not {expected}"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_nothing_but_the_vendored_packages_installs_from_a_file_or_overrides_an_autark_package(tree):
    """npm installs every package of each tree from the registry but those the
    tree vendors: no package.json names another ``file:`` spec, none overrides
    another Autark package, and the override of each gives autk-grammar the
    copy the tree names. autk-grammar's own takes none, since no package depends
    on it. No lockfile entry is a link, and none but theirs is a file."""
    root, _packages = TREES[tree]
    vendored = sorted(f"@urban-toolkit/{name}" for name in VENDORED_IN[tree])
    given = [name for name in vendored if name != f"@urban-toolkit/{GRAMMAR}"]
    manifest = _read(root / "package.json")
    from_files = {
        name: spec
        for key in DEPENDENCY_KEYS
        for name, spec in (manifest.get(key) or {}).items()
        if str(spec).startswith("file:")
    }
    assert from_files == {f"@urban-toolkit/{name}": _spec(tree, name) for name in VENDORED_IN[tree]}, (
        f"the {tree} package.json installs {from_files} from files"
    )
    overridden = sorted(
        name for name in _override_keys(manifest.get("overrides")) if name.startswith("@urban-toolkit/")
    )
    assert overridden == given, f"the {tree} package.json overrides {overridden}, not {given}"
    for name in given:
        assert manifest["overrides"][name] == f"${name}", (
            f"the {tree} package.json overrides {name} with {manifest['overrides'][name]!r}, not the copy it names"
        )
    entries = _read(root / "package-lock.json")["packages"]
    local = sorted(
        path for path, entry in entries.items()
        if entry.get("link") or str(entry.get("resolved", "")).startswith("file:")
    )
    assert local == [f"node_modules/{name}" for name in vendored], (
        f"the {tree} lockfile installs these from files or links: {local}"
    )


@pytest.mark.parametrize("tree", sorted(TREES))
def test_the_lockfile_takes_one_copy_of_each_from_the_registry_but_those_it_vendors(tree):
    """Each tree's lockfile was made from its package.json, and holds one copy
    of each Autark package, its package.json's and the ones autk-grammar
    depends on, at its one release, from the registry, but those the tree
    vendors, each of which it takes from its vendored tarball, with that
    tarball's integrity."""
    root, packages = TREES[tree]
    entries = _read(root / "package-lock.json")["packages"]
    named = {
        name: spec for name, spec in entries[""].get("dependencies", {}).items() if name.startswith("@urban-toolkit/")
    }
    assert named == {f"@urban-toolkit/{name}": _taken(tree, name) for name in packages}, (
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
        if name in VENDORED_IN[tree]:
            assert (version, entry.get("resolved"), entry.get("integrity")) == (
                VENDORED[name]["version"], _spec(tree, name), VENDORED[name]["integrity"],
            ), f"the {tree} lockfile takes {name} as {version} from {entry.get('resolved')!r}"
            continue
        assert version == _version(name), f"the {tree} lockfile has {name} {version}, not {_version(name)}"
        assert entry.get("resolved") == f"{REGISTRY}/@urban-toolkit/{name}/-/{name}-{version}.tgz", (
            f"the {tree} lockfile resolves {name} to {entry.get('resolved')!r}"
        )
        assert str(entry.get("integrity", "")).startswith("sha512-"), f"{name} has no integrity in the {tree} lockfile"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_the_autark_packages_are_one_release_whose_maps_draw_on_demand(tree):
    """Every Autark package but autk-grammar is one release, each vendored one
    that release with changes of its own, as the vendored autk-grammar is its
    own release."""
    root, _packages = TREES[tree]
    entries = _read(root / "package-lock.json")["packages"]
    versions = {
        path: entries[path].get("version", "")
        for name, paths in _autark_copies(entries).items()
        if name != GRAMMAR
        for path in paths
    }
    assert versions, f"the {tree} lockfile holds no Autark package but autk-grammar"
    assert VENDORED[GRAMMAR]["version"].split("-")[0] == GRAMMAR_VERSION
    for name in VENDORED_IN[tree]:
        if name == GRAMMAR:
            continue
        path, version = f"node_modules/@urban-toolkit/{name}", VENDORED[name]["version"]
        assert versions.get(path) == version, f"the {tree} lockfile has {name} {versions.get(path)}, not {version}"
        versions[path] = version.split("-")[0]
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
    spec, version = _grammar_in(tree)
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
    spec, version = _grammar_in(tree)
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
    spec, version = _grammar_in(tree)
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
    spec, version = _grammar_in(tree)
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
    spec, version = _grammar_in("frontend")
    for what, held in (("package.json", spec), ("lockfile", version)):
        assert re.fullmatch(r"\d+\.\d+\.\d+", held) and _release(held) >= GRAMMAR_HOST_CALLS_RELEASE, (
            f"the frontend {what} takes autk-grammar {held!r}, which takes no adapters of a host's own "
            f"(wrapComputeAdapter, wrapDataAdapter) and gives no createComputeSteps or mapLayer collection: "
            f"5.6.0 is the first that does"
        )
    assert spec == version, f"the frontend package.json takes autk-grammar {spec}, its lockfile {version}"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_the_grammar_draws_true_color_and_reads_a_zoom_as_a_web_maps(tree):
    """Both trees take autk-grammar 5.7.4 or later, the same release: a
    node's map draws a raster's three bands in true color (``rgbBands``) and
    stands its eye where a web map's zoom level puts it, and an ``osm`` source
    reads its tag sets from an extract too."""
    spec, version = _grammar_in(tree)
    for what, held in (("package.json", spec), ("lockfile", version)):
        assert re.fullmatch(r"\d+\.\d+\.\d+", held) and _release(held) >= GRAMMAR_TRUE_COLOR_RELEASE, (
            f"the {tree} {what} takes autk-grammar {held!r}, which draws no raster in true color (rgbBands), reads "
            f"a camera's zoom otherwise than a web map's zoom level, and refuses tag sets with an extract: 5.7.4 "
            f"is the first that does"
        )
    assert spec == version, f"the {tree} package.json takes autk-grammar {spec}, its lockfile {version}"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_the_grammar_takes_the_keys_people_select_a_basemaps_tiles_by(tree):
    """Both trees take autk-grammar 5.7.5 or later, the same release: a node's
    basemap says that people select its tiles (``isPick``), which are selected
    as the map is drawn (``pickedComps``), and their zoom (``pickZoom``)."""
    spec, version = _grammar_in(tree)
    for what, held in (("package.json", spec), ("lockfile", version)):
        assert re.fullmatch(r"\d+\.\d+\.\d+", held) and _release(held) >= GRAMMAR_TILE_PICKS_RELEASE, (
            f"the {tree} {what} takes autk-grammar {held!r}, whose basemaps take no isPick, pickedComps or pickZoom: "
            f"5.7.5 is the first whose do"
        )
    assert spec == version, f"the {tree} package.json takes autk-grammar {spec}, its lockfile {version}"


def test_the_grammar_draws_with_the_one_copy_of_autk_map_whose_tiles_can_be_selected():
    """autk-grammar's own range of autk-map, ``^5.0.0``, takes the 5.0.0 on
    npm, whose tiles cannot be selected and which has no lens: with it a run
    refuses ``isPick`` on a basemap and every ``lens``. The copy the frontend's lockfile gives the grammar, one in the
    grammar's own ``node_modules`` before the tree's, is the vendored one, and
    the tree holds no other."""
    entries = _read(FRONTEND / "package-lock.json")["packages"]
    trees = "node_modules/@urban-toolkit/autk-map"
    grammars = f"node_modules/@urban-toolkit/{GRAMMAR}/{trees}"
    taken = entries.get(grammars) or entries.get(trees) or {}
    vendored = VENDORED["autk-map"]
    assert (taken.get("version"), taken.get("integrity")) == (vendored["version"], vendored["integrity"]), (
        f"the frontend lockfile gives autk-grammar autk-map {taken.get('version')}, not the vendored {vendored['version']}: "
        f"the grammar would refuse isPick on a basemap, and every lens"
    )
    assert _autark_copies(entries)["autk-map"] == [trees]


def test_the_grammar_computes_with_the_one_copy_of_autk_compute_that_looks_and_counts_as_its_passes_ask():
    """autk-grammar's own range of autk-compute, ``^5.0.0``, takes the 5.0.0
    on npm, which knows no looks of a row's own, no class and no count of a
    building's pixels, and draws nothing from the sun: with it a run refuses
    ``viewpoints.direction``, ``aggregation.by`` ``class``, an ``impact`` pass
    that counts objects and every ``shade`` pass. The copy the frontend's
    lockfile gives the grammar is the vendored one, and the tree holds no
    other."""
    entries = _read(FRONTEND / "package-lock.json")["packages"]
    trees = "node_modules/@urban-toolkit/autk-compute"
    grammars = f"node_modules/@urban-toolkit/{GRAMMAR}/{trees}"
    taken = entries.get(grammars) or entries.get(trees) or {}
    vendored = VENDORED["autk-compute"]
    assert (taken.get("version"), taken.get("integrity")) == (vendored["version"], vendored["integrity"]), (
        f"the frontend lockfile gives autk-grammar autk-compute {taken.get('version')}, not the vendored "
        f"{vendored['version']}: the grammar would refuse every shade pass, and every pass that looks each row's own way or "
        f"counts by class"
    )
    assert _autark_copies(entries)["autk-compute"] == [trees]


def test_the_frontend_keeps_only_the_vendored_packages_and_their_readme():
    """``VENDOR`` holds the tarball of each package Curio vendors and the
    README that says what each is, and nothing else: every other Autark
    package comes from npm."""
    tarballs = [package["tarball"] for package in VENDORED.values()]
    assert sorted(path.name for path in VENDOR.iterdir()) == sorted(["README.md", *tarballs]), (
        f"{VENDOR} holds {sorted(path.name for path in VENDOR.iterdir())}: Curio vendors {sorted(VENDORED)} alone, "
        f"and takes every other Autark package from npm, at the release each package.json pins"
    )
    readme = (VENDOR / "README.md").read_text(encoding="utf-8")
    for package in VENDORED.values():
        for named in (package["tarball"], package["integrity"]):
            assert named in readme, f"vendor/autark/README.md does not name {named}"


@pytest.mark.parametrize("name", sorted(VENDORED))
def test_a_vendored_tarball_is_the_package_and_integrity_the_lockfiles_name(name):
    """Each tarball in ``VENDOR`` is, byte for byte, the one the lockfiles of
    the trees that vendor it name: npm ci refuses any other."""
    package = VENDORED[name]
    tarball = VENDOR / package["tarball"]
    digest = "sha512-" + base64.b64encode(hashlib.sha512(tarball.read_bytes()).digest()).decode("ascii")
    assert digest == package["integrity"], f"{tarball.name} is {digest}, not {package['integrity']}"
    manifest = _manifest_in(tarball)
    assert (manifest["name"], manifest["version"]) == (f"@urban-toolkit/{name}", package["version"])


@pytest.mark.parametrize("name", sorted(VENDORED))
def test_a_vendored_package_keeps_the_dependencies_of_its_release(name):
    """A vendored package is its release with changes of its code alone, so it
    depends on what that release depends on, autk-db on the same DuckDB-Wasm,
    and each tree's lockfile installs those, for the repo root's autk-map,
    autk-plot and autk-grammar as npm's own releases name them."""
    dependencies = VENDORED[name]["dependencies"]
    assert _manifest_in(VENDOR / VENDORED[name]["tarball"])["dependencies"] == dependencies
    for tree, (root, _packages) in TREES.items():
        entry = _read(root / "package-lock.json")["packages"][f"node_modules/@urban-toolkit/{name}"]
        assert entry.get("dependencies") == dependencies, f"the {tree} lockfile's {name} depends on {entry}"
