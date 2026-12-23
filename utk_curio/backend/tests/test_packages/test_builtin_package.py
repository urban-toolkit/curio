"""Smoke tests for the committed ``packages/curio.builtin@1`` catalog entry.

The built-in package is auto-installed for every user and provides the 12
default node templates. A regression in its manifest would silently strand
users with an empty palette, so we exercise the load + payload-serialize
paths against the on-disk artefact. The Raster Calculator is not one of them:
it is a node of Rasterization, ``curio.rasterization@1`` (``test_scout_rasters.py``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.schemas.responses import package_payload

# The COMMITTED catalog, named directly rather than through
# ``catalog_root()``: these assertions are about what the repository ships,
# and the runtime root is relocatable (``CURIO_PACKAGES_ROOT``) so a test
# session gets its own copy to publish into.
REAL_CATALOG = Path(__file__).resolve().parents[4] / "packages"


EXPECTED_TEMPLATE_IDS: frozenset[str] = frozenset({
    "data-loading",
    "data-export",
    "data-pool",
    "python-computation",
    "data-summary",
    "js-computation",
    "vis-vega",
    "vis-simple",
    "autk-grammar",
    "spatial-join",
    "edit-features",
    "note",
})

#: The behaviors the templates declare, each a hook ``builtinBehaviors.ts``
#: registers. The Spatial Join is a code node, of ``code``.
EXPECTED_BEHAVIORS: frozenset[str] = frozenset({
    "code", "data-export", "data-pool", "data-summary", "vega",
    "simple-vis", "autk-grammar",
    "edit-features", "note",
})


@pytest.fixture()
def builtin_package_dir() -> Path:
    root = REAL_CATALOG
    candidates = sorted(
        d for d in root.iterdir()
        if d.is_dir() and d.name.startswith("curio.builtin@")
    )
    assert candidates, f"no curio.builtin@<X> in catalog at {root}"
    return candidates[-1]


def test_builtin_package_manifest_loads(builtin_package_dir: Path):
    manifest = load_package_manifest(builtin_package_dir)
    assert manifest.package_id == "curio.builtin"
    assert manifest.major == 1
    template_ids = {t.template_id for t in manifest.templates}
    assert template_ids == EXPECTED_TEMPLATE_IDS


def test_builtin_package_every_template_has_behavior_and_icon(builtin_package_dir: Path):
    manifest = load_package_manifest(builtin_package_dir)
    for template in manifest.templates:
        assert template.behavior in EXPECTED_BEHAVIORS, (
            f"template {template.template_id} declares unknown behavior {template.behavior!r}"
        )
        assert template.icon_ref, f"template {template.template_id} is missing iconRef"
        assert template.palette_order is not None, (
            f"template {template.template_id} must declare paletteOrder"
        )


def test_the_edit_features_template_is_the_map_edits_node(builtin_package_dir: Path):
    """The node is called Map Editor, with a hand icon; its template id and
    behavior stay ``edit-features``, so saved dataflows load as they are. No
    template keeps its earlier names, Edit Features and Interaction."""
    manifest = load_package_manifest(builtin_package_dir)
    (template,) = [t for t in manifest.templates if t.template_id == "edit-features"]
    assert template.label == "Map Editor"
    assert template.icon_ref == "fa-solid:hand-pointer"
    assert template.behavior == "edit-features"
    assert not any(t.label in ("Edit Features", "Interaction") for t in manifest.templates)


def test_a_map_editor_takes_every_type_its_map_takes(builtin_package_dir: Path):
    """The canvas wires into a Map Editor every node it wires into the Autark
    map it edits, one that hands on a raster alone, as Mosaic Rasters, too."""
    manifest = load_package_manifest(builtin_package_dir)
    takes = {t.template_id: {kind for port in t.input_ports for kind in port.types} for t in manifest.templates}
    assert "RASTER" in takes["autk-grammar"]
    assert takes["edit-features"] == takes["autk-grammar"]


def test_the_note_holds_text_and_runs_nothing(builtin_package_dir: Path):
    """The Note: a title and simple markdown on a color. It has no port, so no
    edge reaches it, and no code, so a run has nothing to execute; its text is
    the content a note template carries (``note``), which the Researcher writes."""
    from utk_curio.backend.app.packages.application.templates import (
        CONTENT_KIND_NOTE,
        template_content_kind,
        template_is_executable,
    )

    manifest = load_package_manifest(builtin_package_dir)
    note = next(t for t in manifest.templates if t.template_id == "note")
    assert note.label == "Note"
    assert note.behavior == "note"
    assert note.editor == "none"
    assert note.input_ports == [] and note.output_ports == []
    assert not note.has_code and not note.has_grammar and not note.has_widgets
    assert template_is_executable(note) is False
    assert template_content_kind(note) == CONTENT_KIND_NOTE
    assert note.icon_ref == "fa-solid:note-sticky"


def test_no_raster_node_is_built_in(builtin_package_dir: Path):
    """The Raster Calculator left the built-in nodes for Rasterization,
    ``curio.rasterization@1``, and no other raster node took its place."""
    manifest = load_package_manifest(builtin_package_dir)
    assert not [t.template_id for t in manifest.templates if "raster" in t.template_id], (
        [t.template_id for t in manifest.templates]
    )
    assert not [t.label for t in manifest.templates if "Raster" in t.label]


def test_no_shipped_package_names_compare_scenarios():
    """Compare Scenarios is gone (step 6.4 of the plan answering komar41's
    review of the #914 merges): no shipped package holds a template of that
    id or that behavior, and no manifest names the node, so no palette, Node
    Catalog or agent preamble offers it."""
    import json

    manifests = sorted(REAL_CATALOG.glob("*/manifest.json"))
    assert manifests, "expected at least one package in the catalog"
    named = {}
    for path in manifests:
        text = path.read_text(encoding="utf-8")
        templates = json.loads(text).get("templates", [])
        found = [
            t.get("id") for t in templates
            if "compare-scenarios" in (t.get("id"), t.get("behavior"))
        ]
        found += [word for word in ("compare-scenarios", "Compare Scenarios") if word in text]
        if found:
            named[path.parent.name] = found
    assert named == {}, f"packages that still name Compare Scenarios: {named}"


def _node_types(value):
    """Every node type a JSON document names, as a dataflow, a plan, a fixture's
    expected graph or a recorded change writes one."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("type", "nodeType") and isinstance(item, str):
                yield item
            else:
                yield from _node_types(item)
    elif isinstance(value, list):
        for item in value:
            yield from _node_types(item)


def test_nothing_shipped_names_data_transformation():
    """Data Transformation is gone (komar41's #1327): a Python Computation node
    runs the same code. No shipped dataflow, prompt fixture, skill evaluation
    file or test dataflow holds a node of its type, and no package, agent page,
    skill page or skill evaluation names it, so no palette, example, agent or
    evaluation offers it."""
    import json

    root = REAL_CATALOG.parent
    gone = "curio.builtin/data-transformation"
    documents = [
        *root.glob("docs/examples/**/*.json"),
        *root.glob("skills/*/evals/**/*.json"),
        *root.glob("utk_curio/backend/tests/test_frontend/dataflows/*.json"),
    ]
    assert documents
    holding = sorted(
        str(path.relative_to(root)) for path in documents
        if any(t.split("@")[0] == gone for t in _node_types(json.loads(path.read_text(encoding="utf-8"))))
    )
    assert holding == [], f"files holding a Data Transformation node: {holding}"
    pages = [
        *(path for path in root.glob("packages/**/*") if path.suffix in (".json", ".md", ".py", ".js", ".tsx")),
        *root.glob("agents/**/*.md"),
        *root.glob("skills/**/*.md"),
        *root.glob("skills/*/evals/*.json"),
    ]
    naming = sorted(
        str(path.relative_to(root)) for path in pages
        if "data-transformation" in (text := path.read_text(encoding="utf-8")) or "Data Transformation" in text
    )
    assert naming == [], f"files naming Data Transformation: {naming}"


def test_map_edits_names_no_what_differs(builtin_package_dir: Path):
    """What differs went with Compare Scenarios: the Map Editor node's
    description, which its tile, the Node Catalog and the agents' preamble
    show, names neither."""
    manifest = load_package_manifest(builtin_package_dir)
    (template,) = [t for t in manifest.templates if t.template_id == "edit-features"]
    for word in ("What differs", "Compare Scenarios"):
        assert word not in template.description, template.description
    from utk_curio.backend.app.agents.domain import agent_text

    preamble = agent_text.render(REAL_CATALOG.parent / "agents" / "agent.curio.builtin@1" / "default_preamble.md")
    # The node's lines in each of the preamble's lists, as agents read it:
    # its description, its controls, its input and output types and its circles.
    lines = [line for line in preamble.splitlines() if line.startswith("- Map Editor:")]
    assert any("Edits an Autark map's layers on the map" in line for line in lines), lines
    for line in lines:
        for word in ("What differs", "Compare Scenarios"):
            assert word not in line, line


#: The built-in templates that ship a starter, and its file.
BUILTIN_STARTERS = {
    "data-loading": "sources/data-loading.py",
    "data-export": "sources/data-export.py",
    "data-summary": "sources/data-summary.py",
    "spatial-join": "sources/spatial-join.py",
}


def test_only_data_loading_data_export_data_summary_and_spatial_join_ship_a_starter(builtin_package_dir: Path):
    """Data Loading opens with the code that loads what its Data widget holds,
    Data Export with the code that writes its input to the file its File name
    widget names, Data Summary with the code that summarizes its input, and
    Spatial Join with its call of ``spatial_join``, as a starter file each, so
    the code a node runs is in the package and not in the canvas's own code.
    Every other built-in template opens empty, and ships no starter file. The
    one other file is the module the join's code imports."""
    manifest = load_package_manifest(builtin_package_dir)
    for template in manifest.templates:
        assert template.source == BUILTIN_STARTERS.get(template.template_id), (
            f"built-in template {template.template_id} declares source {template.source!r}"
        )
    shipped = sorted(p.name for p in (builtin_package_dir / "sources").iterdir())
    assert shipped == ["data-export.py", "data-loading.py", "data-summary.py", "spatial-join.py", "spatial_join.py"], (
        shipped
    )
    assert (builtin_package_dir / "sources" / "data-export.py").read_text(encoding="utf-8") == (
        "return curio_export(input_0, [!! file_name !!], part=[!! part !!])\n"
    )
    summary = (builtin_package_dir / "sources" / "data-summary.py").read_text(encoding="utf-8")
    for line in ('"shape": {"rows": int(df.shape[0]), "columns": int(df.shape[1])},',
                 '"dtypes": df.dtypes.astype(str).to_dict(),',
                 '"missing": df.isnull().sum().to_dict(),',
                 '"describe": df.describe(include="all").fillna("").to_dict(),'):
        assert line in summary, line
    assert summary.endswith("return summary\n")


def test_data_summarys_code_lives_only_in_its_starter():
    """The canvas holds no copy of Data Summary's code: its behavior opens the
    node with the template's starter, as every built-in template that ships
    one does."""
    behavior = REAL_CATALOG.parent / "utk_curio" / "frontend" / "urban-workflows" / "src" / "adapters" / "node" / (
        "dataSummaryBehavior.tsx"
    )
    text = behavior.read_text(encoding="utf-8")
    assert "describe(include=" not in text and "DEFAULT_CODE" not in text


def test_data_export_is_a_python_code_node_that_opens_on_its_file_name(builtin_package_dir: Path):
    """Data Export runs its code: it opens on its Widgets tab, which shows only
    its controls, File name and Part, and it keeps its behavior, one input and
    no output. Its input takes a table, a raster, or the several values of a
    bundle, a list or a dict."""
    manifest = load_package_manifest(builtin_package_dir)
    export = next(t for t in manifest.templates if t.template_id == "data-export")
    assert (export.editor, export.engine, export.has_code, export.has_widgets) == ("code", "python", True, True)
    assert export.behavior == "data-export"
    assert export.widgets == [
        {"name": "file_name", "type": "text", "label": "File name", "default": ""},
        {"name": "part", "type": "text", "label": "Part", "default": ""},
    ]
    assert export.opens_on_controls is True
    assert len(export.input_ports) == 1 and export.output_ports == []
    assert export.input_ports[0].types == ["DATAFRAME", "GEODATAFRAME", "RASTER", "LIST", "JSON"]


def test_spatial_join_is_a_python_code_node_that_opens_on_its_two_widgets(builtin_package_dir: Path):
    """Spatial Join runs its code, a call of the built-in package's
    ``spatial_join``: it opens on its Widgets tab, Operation and Output, the
    code being its whole content (``starterIsContent``), with its two input
    ports, input_0 and input_1, and one output."""
    import json

    manifest = load_package_manifest(builtin_package_dir)
    join = next(t for t in manifest.templates if t.template_id == "spatial-join")
    assert (join.editor, join.engine, join.has_code, join.has_widgets) == ("code", "python", True, True)
    assert join.behavior == "code"
    assert join.widgets == [
        {"name": "operation", "type": "choice", "label": "Operation", "default": "intersects",
         "options": {"choices": ["intersects", "within", "contains", "touches", "overlaps", "crosses", "nearest"],
                     "display": "dropdown"}},
        {"name": "output", "type": "choice", "label": "Output", "default": "pairs",
         "options": {"choices": ["pairs", "counts"], "display": "dropdown"}},
    ]
    assert join.opens_on_controls is True
    raw = next(t for t in json.loads((builtin_package_dir / "manifest.json").read_text(encoding="utf-8"))["templates"]
               if t["id"] == "spatial-join")
    assert raw["starterIsContent"] is True
    assert [port.types for port in join.input_ports] == [["GEODATAFRAME"], ["GEODATAFRAME"]]
    assert [port.cardinality for port in join.input_ports] == ["1", "1"]
    assert [port.types for port in join.output_ports] == [["GEODATAFRAME"]]
    assert (builtin_package_dir / "sources" / "spatial-join.py").read_text(encoding="utf-8") == (
        "from spatial_join import spatial_join\n\n"
        "return spatial_join(input_0, input_1, operation=[!! operation !!], output=[!! output !!])\n"
    )


def test_simple_view_is_set_through_its_time_column(builtin_package_dir: Path):
    """Simple View draws its input and has no code: its editor is its Widgets
    tab, which shows only its controls, one field, Time column, the column its
    player's range names in the views linked to it, t_s until set
    (``src/utils/playerSelection.ts``)."""
    manifest = load_package_manifest(builtin_package_dir)
    view = next(t for t in manifest.templates if t.template_id == "vis-simple")
    assert (view.editor, view.has_code, view.has_grammar, view.has_widgets) == ("widgets", False, False, True)
    assert view.behavior == "simple-vis"
    assert view.widgets == [{"name": "time_column", "type": "text", "label": "Time column", "default": "t_s"}]
    assert view.opens_on_controls is True


def test_simple_view_is_a_template_node_create_makes(builtin_package_dir: Path):
    """An agent's node.create makes a Simple View: the roster lists it among
    the templates it can make, a view of its input, not a note."""
    from utk_curio.backend.app.packages.application import templates

    manifest = load_package_manifest(builtin_package_dir)
    view = next(t for t in manifest.templates if t.template_id == "vis-simple")
    entry = templates._template_entry("curio.builtin", view)
    assert entry["authorable"] is True
    assert entry["presentation"] is False
    assert templates.template_content_kind(view) == "none"


def test_every_catalog_package_validates_against_schema():
    """Every manifest in ``packages/`` must satisfy ``docs/schemas/node-package.v4.json``."""
    import json
    from jsonschema import Draft202012Validator

    schema_path = REAL_CATALOG.parent / "docs" / "schemas" / "node-package.v4.json"
    assert schema_path.is_file(), f"schema not found at {schema_path}"
    validator = Draft202012Validator(json.loads(schema_path.read_text()))

    manifests = sorted(REAL_CATALOG.glob("*/manifest.json"))
    assert manifests, "expected at least one package in the catalog"
    for m in manifests:
        errors = list(validator.iter_errors(json.loads(m.read_text())))
        assert not errors, (
            f"{m} fails schema:\n"
            + "\n".join(f"  {list(e.absolute_path)}: {e.message}" for e in errors[:5])
        )


def test_builtin_package_payload_passthrough(builtin_package_dir: Path):
    """The wire payload exposes the new manifest fields per template."""
    manifest = load_package_manifest(builtin_package_dir)
    payload = package_payload(manifest)
    templates_by_id = {t["templateId"]: t for t in payload["templates"]}
    vega = templates_by_id["vis-vega"]
    assert vega["behavior"] == "vega"
    assert vega["iconRef"] == "fa-solid:chart-line"
    assert vega["badge"] == "VEGA"
    assert vega["grammarId"] == "vega-lite"
    assert vega["source"] is None

    autk_grammar = templates_by_id["autk-grammar"]
    assert autk_grammar["behavior"] == "autk-grammar"
    assert autk_grammar["badge"] == "AUTK"
    assert autk_grammar["grammarId"] == "autk-grammar"

    data_loading = templates_by_id["data-loading"]
    assert data_loading["behavior"] == "code"
    assert data_loading["iconRef"] == "fa-solid:upload"
    assert data_loading["badge"] is None
