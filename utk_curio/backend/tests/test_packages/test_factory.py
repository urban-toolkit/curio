"""Tests for :mod:`utk_curio.backend.app.packages.builder.factory`."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from utk_curio.backend.app.packages.builder.factory import (
    FactoryError,
    build_package_archive,
    preserve_unedited_sources,
    _STARTER_CODE_SENTINEL,
)
from utk_curio.backend.app.packages.application.store_install import install_package_from_archive
from utk_curio.backend.app.packages.repositories.archive import InstallerError
from utk_curio.backend.app.packages.repositories.catalog_dir import publish_package_archive_to_catalog_dir
from utk_curio.backend.app.packages.repositories.store import package_dir


def _draft(**overrides):
    manifest = {
        "id": "ai.test.demo",
        "version": "1.2.3",
        "name": "Demo",
        "publisher": "Test",
        "description": "Test package",
        "license": "MIT",
        "compatibility": {"curioRuntime": ">=0.5.0", "major": 1},
        "createdAt": "2000-01-01T00:00:00Z",
        "permissions": [],
        "dependencies": {"packages": {}, "python": {}, "js": {}},
        "templates": [
            {
                "id": "demo-kind",
                "label": "Demo",
                "category": "computation",
                "engine": "python",
                "editor": "code",
                "hasCode": True,
                "hasWidgets": False,
                "hasGrammar": False,
                "inputPorts": [],
                "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
                "source": "sources/demo-kind.py",
            }
        ],
    }
    draft = {
        "manifest": manifest,
        "sources": {
            "demo-kind": {"filename": "demo-kind.py", "code": "def run():\n    return {}\n"},
        },
    }
    draft.update(overrides)
    return draft


def test_build_produces_installable_archive(tmp_curio):
    result = build_package_archive(_draft())
    assert result.filename == "ai.test.demo@1-1.2.3.curio.zip"
    install_result = install_package_from_archive("guest", result.archive)
    assert install_result.manifest.package_id == "ai.test.demo"
    assert install_result.manifest.version == "1.2.3"


def test_build_accepts_optional_lineage(tmp_curio):
    draft = _draft()
    draft["manifest"]["lineage"] = {
        "forkedFrom": {"packageId": "ai.upstream.origin", "major": 1},
        "root": {"packageId": "ai.upstream.origin", "major": 1},
    }
    result = build_package_archive(draft)
    assert result.manifest.lineage is not None
    assert result.manifest.lineage.forked_from.package_id == "ai.upstream.origin"
    install_result = install_package_from_archive("guest", result.archive)
    assert install_result.manifest.lineage is not None
    assert install_result.manifest.lineage.root.major == 1


def test_build_is_deterministic(tmp_curio):
    a = build_package_archive(_draft()).archive
    b = build_package_archive(_draft()).archive
    assert a == b


def test_build_rejects_unknown_template_in_sources():
    draft = _draft()
    draft["sources"]["other-template"] = {"filename": "X.py", "code": "pass"}
    with pytest.raises(FactoryError, match="unknown template id"):
        build_package_archive(draft)


def test_build_rejects_bad_filename():
    draft = _draft()
    draft["sources"]["demo-kind"] = {"filename": "../escape.py", "code": "pass"}
    with pytest.raises(FactoryError, match="single safe"):
        build_package_archive(draft)


def test_build_rejects_missing_source():
    draft = _draft()
    draft["sources"]["demo-kind"] = {"filename": "Different.py", "code": "pass"}
    with pytest.raises(FactoryError, match="source references"):
        build_package_archive(draft)


def test_build_rejects_bad_manifest():
    draft = _draft()
    draft["manifest"]["id"] = "not valid"
    with pytest.raises(FactoryError):
        build_package_archive(draft)


def test_build_includes_readme_and_license():
    draft = _draft()
    draft["readme"] = "# Demo\n"
    draft["license_text"] = "MIT"
    result = build_package_archive(draft)
    with zipfile.ZipFile(io.BytesIO(result.archive), "r") as zf:
        names = set(zf.namelist())
    assert "README.md" in names
    assert "LICENSE" in names


def test_preserve_unedited_sources_restores_real_source_for_placeholder_kind(tmp_curio):
    """Regression: Save-As into an existing package must not clobber unedited templates.

    When ``NodeSaveAsModal`` rebuilds a package, the frontend only carries the
    real edited source for the one canvas template; every other template in
    the target package comes through with the ``STARTER_CODE`` placeholder
    because ``_manifest_to_payload`` does not surface source bodies. Without
    the preservation hook in ``factory_install``, the rebuild would overwrite
    every unedited template with that placeholder, silently destroying real
    code.
    """
    # 1. Install a two-kind package with distinctive source for each kind.
    distinctive_foo = "import numpy\n\ndef run():\n    return 'foo-original'\n"
    distinctive_bar = "import pandas\n\ndef run():\n    return 'bar-original'\n"
    install_draft = _draft()
    install_draft["manifest"]["templates"] = [
        {
            "id": "foo-kind",
            "label": "Foo",
            "category": "computation",
            "engine": "python",
            "editor": "code",
            "hasCode": True,
            "hasWidgets": False,
            "hasGrammar": False,
            "inputPorts": [],
            "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
            "source": "sources/foo-kind.py",
        },
        {
            "id": "bar-kind",
            "label": "Bar",
            "category": "computation",
            "engine": "python",
            "editor": "code",
            "hasCode": True,
            "hasWidgets": False,
            "hasGrammar": False,
            "inputPorts": [],
            "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
            "source": "sources/bar-kind.py",
        },
    ]
    install_draft["sources"] = {
        "foo-kind": {"filename": "foo-kind.py", "code": distinctive_foo},
        "bar-kind": {"filename": "bar-kind.py", "code": distinctive_bar},
    }
    built = build_package_archive(install_draft)
    install_package_from_archive("guest", built.archive)
    installed_dir = package_dir("guest", "ai.test.demo@1")
    assert (installed_dir / "sources" / "foo-kind.py").read_text() == distinctive_foo
    assert (installed_dir / "sources" / "bar-kind.py").read_text() == distinctive_bar

    # 2. Simulate a Save-As rebuild: foo gets a real edit, bar carries placeholder.
    edited_foo = "import numpy\n\ndef run():\n    return 'foo-edited'\n"
    rebuild_draft = dict(install_draft)
    rebuild_draft["sources"] = {
        "foo-kind": {"filename": "foo-kind.py", "code": edited_foo},
        "bar-kind": {"filename": "bar-kind.py", "code": _STARTER_CODE_SENTINEL},
    }

    # 3. Preserve should swap the placeholder back to the real on-disk body.
    merged = preserve_unedited_sources(rebuild_draft, installed_dir)
    assert merged["sources"]["foo-kind"]["code"] == edited_foo
    assert merged["sources"]["bar-kind"]["code"] == distinctive_bar


def test_preserve_unedited_sources_noop_for_fresh_install():
    """Without an existing package directory, the draft passes through unchanged."""
    draft = _draft()
    assert preserve_unedited_sources(draft, None) is draft


def test_build_auto_detects_python_dependencies_from_source(tmp_curio):
    """``build_package_archive`` populates ``dependencies.python`` from source imports.

    The Node Factory wizard is gone (no UI for manual dep entry), so dependency
    declarations are derived from each template's source file. Test that a draft
    whose body imports ``numpy`` and ``sklearn`` produces a manifest whose
    ``dependencies.python`` contains ``numpy`` and the alias-mapped
    ``scikit-learn``, with stdlib filtered out.
    """
    draft = _draft()
    draft["sources"]["demo-kind"]["code"] = (
        "import os\n"  # stdlib — filtered
        "import numpy\n"  # straight pass-through
        "import sklearn\n"  # alias-mapped → scikit-learn
        "def run():\n"
        "    return {}\n"
    )
    result = build_package_archive(draft)
    assert result.manifest.python_deps == {"numpy": "*", "scikit-learn": "*"}
    assert result.manifest.js_deps == {}


def test_saving_into_curio_weather_scans_the_sources_that_read_their_inputs_through_chips(tmp_curio):
    """#707: since #706, ``utci-compute`` and ``utci-zonal`` read their inputs
    through chips. Saved into ``curio.weather@1``, the package is rebuilt from
    every source it has, and the scan found nothing in those two: a library
    added to one of them was never listed. What the package declares, numpy's
    floor among it, keeps its range."""
    weather = Path(__file__).resolve().parents[4] / "packages" / "curio.weather@1"
    manifest = json.loads((weather / "manifest.json").read_text(encoding="utf-8"))
    code = (weather / "sources" / "utci-compute.py").read_text(encoding="utf-8")
    assert "[!! input_0 !!]" in code, "utci-compute no longer holds a chip; this test needs a source that does"
    # Its import of the package's own module, weather_utci, which no scan
    # takes for a library.
    imported = "from weather_utci import utci_grid\n"
    edited = code.replace(imported, imported + "from scipy import ndimage\n", 1)
    assert edited != code
    draft = {
        "manifest": manifest,
        "sources": {"utci-compute": {"filename": "utci-compute.py", "code": edited}},
    }

    result = build_package_archive(draft, onto=weather)

    deps = result.manifest.python_deps
    assert deps.get("scipy") == "*", deps
    # The library the edit adds is the only one left unpinned: the package
    # declares every other library its sources import.
    assert sorted(name for name, rng in deps.items() if rng == "*") == ["scipy"], deps
    # What the package declares keeps its range.
    assert deps.get("numpy") == ">=1.26", deps
    assert deps["pythermalcomfort"] == "^3.9" and deps["rasterstats"] == "^0.20", deps


#: What a draft says of every template (``toApiPayload``).
_ALWAYS_SAID = {
    "id", "label", "category", "engine", "editor", "description",
    "hasCode", "hasWidgets", "hasGrammar", "inputPorts", "outputPorts",
}
#: What stays the package's where a draft leaves it out: what no node on a canvas
#: holds, and the icon, since a node whose own type names none says none.
_OF_THE_PACKAGE = {"badge", "iconRef", "paletteOrder", "dataflowCategories"}


def _installed(root, manifest, files):
    """The package folder of *manifest*, as an install leaves it, with *files*."""
    folder = root / "ai.test.demo@1"
    for name, body in {"manifest.json": json.dumps(manifest), **files}.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return folder


def _built_onto(installed, draft):
    """The manifest and the files of *draft* saved into *installed*, as the
    install builds them (``factory_install._build_into``)."""
    built = build_package_archive(preserve_unedited_sources(draft, installed), onto=installed)
    with zipfile.ZipFile(io.BytesIO(built.archive)) as zf:
        files = {name: zf.read(name).decode("utf-8") for name in zf.namelist()}
    return json.loads(files.pop("manifest.json")), files


def _chart():
    """A draft whose one template is a chart that says all a template can."""
    chart = _draft()
    chart["manifest"]["templates"][0].update(
        editor="grammar", hasCode=False, hasGrammar=True, behavior="vega", grammarId="vega-lite",
        bidirectional=True, view={"keyFields": ["/params/*/select/fields"]}, hasProvenance=True,
        containerStyle={"nodeWidth": 460, "nodeHeight": 300}, starterIsContent=True,
        loadsDataset=True, dataIconRefs={"csv": "fa-solid:file-csv"}, summary="Draws the demo", opensOnControls=True, widgets=[{"name": "limit", "type": "number"}],
        badge="VEGA", iconRef="fa-solid:chart-line", paletteOrder=7,
        dataflowCategories={"tags": ["Charts"]},
    )
    return chart


def test_a_code_node_saved_over_a_chart_takes_none_of_its_document_over(tmp_path):
    """A node saved into a package takes the place of the template of its name.
    A chart's behavior and grammar would have the page draw a code node's code
    as a chart's document, so the node the draft names as ``saved`` is all of
    itself: only what the package says of the template stays (#432)."""
    chart = _chart()
    was = chart["manifest"]["templates"][0]
    installed = _installed(tmp_path, chart["manifest"], {"sources/demo-kind.py": "{}"})

    manifest, _files = _built_onto(installed, _draft(saved="demo-kind"))
    of_the_package = {key: was[key] for key in ("badge", "iconRef", "paletteOrder", "dataflowCategories")}
    assert manifest["templates"] == [{**_draft()["manifest"]["templates"][0], **of_the_package}]

    # The chart as another node joins its package: it keeps what a draft that
    # only names it leaves out.
    again = _draft()
    again["manifest"]["templates"][0].update(editor="grammar", hasCode=False, hasGrammar=True)
    manifest, _files = _built_onto(installed, again)
    assert manifest["templates"] == [was]


def test_a_node_saved_over_a_template_brings_its_own_icon(tmp_path):
    """The icon says what a node is, so a code node saved over a chart is not
    left with the chart's."""
    installed = _installed(tmp_path, _chart()["manifest"], {"sources/demo-kind.py": "{}"})
    draft = _draft(saved="demo-kind")
    draft["manifest"]["templates"][0]["iconRef"] = "fa-solid:tree"
    manifest, _files = _built_onto(installed, draft)
    assert manifest["templates"][0]["iconRef"] == "fa-solid:tree"


def test_a_node_saved_empty_leaves_nothing_of_the_code_it_replaces(tmp_path):
    """A Simple View or a Data Pool holds no code, so its draft names no
    source. The template it replaces keeps neither its ``source`` nor its
    file, and the files no template ever named stay."""
    code_node = _draft()["manifest"]
    kept = {"sources/helpers.py": "def area(row):\n    return 1\n", "README.md": "# Demo\n"}
    installed = _installed(tmp_path, code_node, {"sources/demo-kind.py": "return 'old'\n", **kept})

    pool = _draft(saved="demo-kind", sources={})
    template = pool["manifest"]["templates"][0]
    template.update(editor="none", hasCode=False, behavior="data-pool", bidirectional=True)
    del template["source"]
    manifest, files = _built_onto(installed, pool)
    assert manifest["templates"] == [template]
    assert files == kept


def test_a_saved_nodes_old_file_goes_when_its_new_one_has_another_name(tmp_path):
    """A chart saved over a code node keeps its document in a ``.json`` file."""
    installed = _installed(tmp_path, _draft()["manifest"], {"sources/demo-kind.py": "return 'old'\n"})
    chart = _draft(saved="demo-kind", sources={"demo-kind": {"filename": "demo-kind.json", "code": '{"mark": "bar"}'}})
    chart["manifest"]["templates"][0].update(editor="grammar", behavior="vega", source="sources/demo-kind.json")
    manifest, files = _built_onto(installed, chart)
    assert manifest["templates"][0]["source"] == "sources/demo-kind.json"
    assert files == {"sources/demo-kind.json": '{"mark": "bar"}'}


def test_a_node_saved_with_its_starter_code_keeps_it(tmp_path):
    """The starter code stands for "not edited" in the package's other
    templates alone: in the node just saved it is the node's own code."""
    both = _draft()
    [first] = both["manifest"]["templates"]
    both["manifest"]["templates"].append({**first, "id": "other-kind", "source": "sources/other-kind.py"})
    installed = _installed(tmp_path, both["manifest"], {
        "sources/demo-kind.py": "return 'old'\n", "sources/other-kind.py": "return 'other'\n",
    })
    draft = _draft(manifest=both["manifest"], saved="demo-kind", sources={
        name: {"filename": f"{name}.py", "code": _STARTER_CODE_SENTINEL} for name in ("demo-kind", "other-kind")
    })
    _manifest, files = _built_onto(installed, draft)
    assert files == {"sources/demo-kind.py": _STARTER_CODE_SENTINEL, "sources/other-kind.py": "return 'other'\n"}


@pytest.mark.parametrize("others_file", ["other-kind.py", "demo-kind.py"], ids=["its own file", "a file two templates name"])
def test_a_saved_node_that_names_its_file_and_sends_no_text_leaves_the_file_there(tmp_path, others_file):
    """A node with nothing in it, saved over the template it is of: its text
    may never have come to the page, so the package keeps the one it has."""
    both = _draft()["manifest"]
    [first] = both["templates"]
    both["templates"].append({**first, "id": "other-kind", "source": f"sources/{others_file}"})
    kept = {"sources/demo-kind.py": "return 'mine'\n", f"sources/{others_file}": "return 'mine'\n"}
    installed = _installed(tmp_path, both, kept)

    draft = _draft(manifest=both, saved="demo-kind", sources={
        "other-kind": {"filename": others_file, "code": _STARTER_CODE_SENTINEL},
    })
    manifest, files = _built_onto(installed, draft)
    assert manifest["templates"] == both["templates"]
    assert files == kept


@pytest.mark.parametrize("saved, other", [("demo-kind", "other-kind"), ("other-kind", "demo-kind")])
def test_a_node_saved_over_a_file_two_templates_name_keeps_its_code_and_leaves_the_others(tmp_path, saved, other):
    """Two templates of a package may name one file. The code of a node saved
    over one of them is in a file of its own, and the other keeps what the
    file held, whichever of the two comes first in the package."""
    both = _draft()["manifest"]
    [first] = both["templates"]
    both["templates"] = [{**first, "id": name, "source": "sources/shared.py"} for name in ("demo-kind", "other-kind")]
    installed = _installed(tmp_path, both, {"sources/shared.py": "return 'old'\n"})

    draft = _draft(manifest=both, saved=saved, sources={
        saved: {"filename": "shared.py", "code": "return 'mine'\n"},
        other: {"filename": "shared.py", "code": _STARTER_CODE_SENTINEL},
    })
    manifest, files = _built_onto(installed, draft)
    assert files == {"sources/shared.py": "return 'old'\n", "sources/shared-2.py": "return 'mine'\n"}
    assert {template["id"]: template["source"] for template in manifest["templates"]} == {
        saved: "sources/shared-2.py", other: "sources/shared.py",
    }


def test_a_handler_of_the_packages_backend_is_the_nodes_that_names_it(tmp_path):
    """The backend runs a node of a template that names a handler. A code node
    saved in its place runs its own code, and the backend stays the package's."""
    counter = _draft(sources={})
    counter["manifest"].update(
        permissions=["server-code"],
        backend={"entry": "backend/handler.py", "handlers": [{"name": "word-count", "timeoutClass": "quick"}]},
    )
    template = counter["manifest"]["templates"][0]
    template.update(editor="none", hasCode=False, backendHandler="word-count")
    del template["source"]
    handler = {"backend/handler.py": "def handle(payload):\n    return {'ok': True}\n"}
    installed = _installed(tmp_path, counter["manifest"], handler)

    # A node of it, saved again.
    manifest, files = _built_onto(installed, {**counter, "saved": "demo-kind"})
    assert manifest["templates"] == [template]
    assert files == handler

    code = _draft(saved="demo-kind")
    code["manifest"]["permissions"] = ["server-code"]
    manifest, files = _built_onto(installed, code)
    assert manifest["templates"] == _draft()["manifest"]["templates"]
    assert manifest["backend"] == counter["manifest"]["backend"]
    assert files == {**handler, "sources/demo-kind.py": code["sources"]["demo-kind"]["code"]}


def test_every_key_of_a_template_is_the_nodes_or_the_packages():
    """A key added to a template's schema says which it is: one a draft always
    says, one it says where the node has it (``_OF_A_NODE``), which a saved
    node does not take over, or one only the package says, which stays."""
    from utk_curio.backend.app.packages.builder.factory import _OF_A_NODE

    schema = json.loads(
        (Path(__file__).resolve().parents[4] / "docs" / "schemas" / "node-package.v4.json").read_text(encoding="utf-8"),
    )
    keys = sorted([*_ALWAYS_SAID, *_OF_A_NODE, *_OF_THE_PACKAGE])
    assert keys == sorted(schema["$defs"]["template"]["properties"])


def test_publish_package_archive_to_catalog_dir(tmp_path):
    root = tmp_path / "catalog"
    archive = build_package_archive(_draft()).archive

    result = publish_package_archive_to_catalog_dir(archive, root, replace=False)
    assert result.manifest.package_id == "ai.test.demo"
    dest = root / result.manifest.dir_name
    assert dest.is_dir()

    with pytest.raises(InstallerError, match="already exists"):
        publish_package_archive_to_catalog_dir(archive, root, replace=False)

    bumped = _draft()
    bumped["manifest"]["version"] = "2.0.0"
    archive2 = build_package_archive(bumped).archive

    replaced = publish_package_archive_to_catalog_dir(archive2, root, replace=True)
    assert replaced.replaced_existing is True
    assert replaced.manifest.version == "2.0.0"


# ---------------------------------------------------------------------------
# Builder details the existing tests skip
# ---------------------------------------------------------------------------

def test_build_omits_integrity_json(tmp_curio):
    """Hashes describe files as installed, so no archive ever carries them."""
    result = build_package_archive(_draft())
    with zipfile.ZipFile(io.BytesIO(result.archive)) as zf:
        assert "integrity.json" not in set(zf.namelist())


def test_build_stamps_created_at_when_the_draft_omits_it(tmp_curio):
    """``_draft()`` pins ``createdAt``, so the stamping branch is otherwise dead.

    A Save-As draft never carries one (``makeDraft`` leaves it unset), which
    makes this the branch every real Save-As actually takes.
    """
    draft = _draft()
    del draft["manifest"]["createdAt"]
    result = build_package_archive(draft)

    with zipfile.ZipFile(io.BytesIO(result.archive)) as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    stamped = manifest["createdAt"]
    # ISO-8601 UTC, parseable - the format the manifest loader expects.
    assert stamped.endswith("Z")
    datetime.strptime(stamped, "%Y-%m-%dT%H:%M:%SZ")


def test_build_leaves_a_pinned_created_at_alone(tmp_curio):
    result = build_package_archive(_draft())
    with zipfile.ZipFile(io.BytesIO(result.archive)) as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert manifest["createdAt"] == "2000-01-01T00:00:00Z"


def test_build_accepts_license_text_camel_case_alias(tmp_curio):
    """The frontend sends ``licenseText``; the docstring documents ``license_text``."""
    draft = _draft()
    draft["licenseText"] = "MIT-ish, camelCase key"
    result = build_package_archive(draft)
    with zipfile.ZipFile(io.BytesIO(result.archive)) as zf:
        assert zf.read("LICENSE").decode("utf-8") == "MIT-ish, camelCase key"


def test_build_auto_detects_js_dependencies_from_source(tmp_curio):
    """The JS half of the dependency scanner, reached through the builder.

    Only the Python scanner was covered here, though a Save-As draft of a JS
    node goes through this path.
    """
    draft = _draft()
    draft["manifest"]["templates"][0]["engine"] = "javascript"
    draft["manifest"]["templates"][0]["source"] = "sources/demo-kind.js"
    draft["sources"] = {
        "demo-kind": {
            "filename": "demo-kind.js",
            "code": """
import cloneDeep from 'lodash/fp';
import { render } from '@scope/widget';
import fs from 'node:fs';
export default function run() { return cloneDeep({}); }
""",
        }
    }

    result = build_package_archive(draft)
    js = result.manifest.js_deps
    # Subpath collapsed to the package, scope retained, node: builtin dropped.
    assert js.get("lodash") == "*", js
    assert js.get("@scope/widget") == "*", js
    assert "node:fs" not in js and "fs" not in js, js


def test_preserve_unedited_sources_ignores_a_real_edit(tmp_curio, make_archive):
    """Only placeholder/empty bodies are substituted - a real edit always wins."""
    install_draft = _draft()
    install_draft["sources"] = {
        "demo-kind": {"filename": "demo-kind.py", "code": "ON_DISK = 1"}
    }
    built = build_package_archive(install_draft)
    install_package_from_archive("guest", built.archive)
    installed_dir = package_dir("guest", "ai.test.demo@1")

    edited = _draft()
    edited["sources"] = {
        "demo-kind": {"filename": "demo-kind.py", "code": "EDITED = 1"}
    }
    merged = preserve_unedited_sources(edited, installed_dir)
    assert merged["sources"]["demo-kind"]["code"] == "EDITED = 1"


def test_preserve_unedited_sources_returns_draft_when_sources_dir_missing(
    tmp_curio, tmp_path
):
    """Guard branches: no ``sources`` key, and an existing dir without ``sources/``."""
    draft = _draft()
    no_sources = {k: v for k, v in draft.items() if k != "sources"}
    assert preserve_unedited_sources(no_sources, tmp_path) is no_sources

    empty_pkg = tmp_path / "pkg"
    empty_pkg.mkdir()
    assert preserve_unedited_sources(draft, empty_pkg) is draft

