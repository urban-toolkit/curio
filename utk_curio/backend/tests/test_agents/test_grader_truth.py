"""The grader truth: answers to the skills' test cases whose grade is known, read and held to Curio's own checks.

``agents/evaluation/grader_truth.py`` reads each skill's ``evals/truth.json``:
for each test case, a golden answer, which passes every assertion, and
mutants, each failing the assertions it names; or a gap, where no shipped
example or test can answer the case. A grader's agreement with them is
measured on every assertion, and on a checked one its case's checks
(``checks.py``) decide it exactly. So these hold the truth to them:

- every shipped skill holds its truth, and each case a golden answer or a gap;
- every golden answer passes each check of its case, read from a run folder
  the answer is written into, as ``benchmark._final`` reads a run's;
- every mutant fails exactly the checked assertions it names, and passes its
  case's other checks;
- a document a golden answer writes passes Curio's own check of it, through
  the reader the runtime uses: the document check of a Vega-Lite or Autark
  node, the Map Editor node's reader, the plan grammar;
- each ``refused-`` mutant's planted output is refused by the check its source
  names, which passes the golden answer's;
- the shapes the reader holds an answer to are the ones the worker writes.

No model is called. New names are read inside each test, so this module
imports on a checkout without them and each test fails on its own.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
VEGA = "curio.builtin/vis-vega"
AUTK = "curio.builtin/autk-grammar"
EDIT = "curio.builtin/edit-features"


def _grader_truth():
    from utk_curio.backend.app.agents.evaluation import grader_truth

    return grader_truth


def _checks():
    from utk_curio.backend.app.agents.evaluation import checks

    return checks


def _skill_evals():
    from utk_curio.backend.app.agents.evaluation import skill_evals

    return skill_evals


def _dv():
    from utk_curio.backend.app.agents.domain import document_validation

    return document_validation


def _shipped() -> list[tuple]:
    """Each shipped skill's evaluations and its grader truth."""
    grader_truth = _grader_truth()
    return [(evals, grader_truth.read(evals)) for evals in _skill_evals().shipped_evals()]


def _answers(kind: str | None = None) -> list[tuple]:
    """Each answer of the shipped truth, with its case: of *kind* when named."""
    found = []
    for evals, truth in _shipped():
        cases = {case.id: case for case in evals.cases}
        for answer in truth.answers if truth else ():
            if kind is None or answer.kind == kind:
                found.append((cases[answer.case], answer))
    return found


def _decided(case, answer, tmp_path: Path) -> dict:
    """What *case*'s checks decide of *answer*, written into a run folder and
    read back as ``benchmark._final`` reads a run's."""
    checks, skill_evals = _checks(), _skill_evals()
    folder = _grader_truth().write_outputs(answer, tmp_path / answer.skill / answer.key)
    context = case.context
    attached = context.node if context.target == skill_evals.NODE else None
    return checks.decided(case.checks, checks.RunRecord.of(folder, context.dataflow, attached))


def _written(answer, node_id: str | None = None) -> list[tuple]:
    """``(node id, node type, content)`` of each node the answer wrote: each
    node it added, and each node whose content it changed, as it is after."""
    nodes = answer.changes["changed"].get("nodes", {})
    found = [(n.get("id"), n.get("type"), n.get("content")) for n in nodes.get("added", [])]
    found += [(n.get("id"), n.get("type"), ((n.get("changes") or {}).get("content") or {}).get("after"))
              for n in nodes.get("changed", []) if "content" in (n.get("changes") or {})]
    return [(i, t, c) for i, t, c in found if isinstance(c, str) and c.strip() and (node_id is None or i == node_id)]


def _content(answer, node_id: str) -> str:
    [(_, _, content)] = _written(answer, node_id)
    return content


def _grammars() -> dict:
    """Each shipped template's grammar, by its type, as its manifest names it."""
    found = {}
    for path in sorted((REPO_ROOT / "packages").glob("*/manifest.json")):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        package = path.parent.name.split("@", 1)[0]
        for template in manifest.get("templates") or []:
            if template.get("grammarId"):
                found[f"{package}/{template['id']}"] = template["grammarId"]
    return found


# --- The files ------------------------------------------------------------------------


def test_every_shipped_skill_holds_its_truth_and_every_case_a_golden_answer_or_a_gap():
    grader_truth = _grader_truth()
    shipped = _shipped()
    assert shipped, "no skill ships its evaluations"
    for evals, truth in shipped:
        assert truth is not None, f"{evals.name} holds no evals/{grader_truth.TRUTH_FILE}"
        gaps = {gap["case"] for gap in truth.gaps}
        for case in evals.cases:
            golden = truth.golden(case.id)
            assert (golden is None) == (case.id in gaps), (evals.name, case.id)
        for answer in truth.answers:
            assert answer.key == f"truth/eval-{answer.case}/{answer.name}"
            assert answer.source.strip(), (evals.name, answer.key)
    assert set(grader_truth.shipped()) == {evals.name for evals, _ in shipped}


def test_a_golden_answer_lands_every_call_it_makes():
    """A golden answer went through Curio's tools: none of its calls was
    refused, and every change it made has its card."""
    for case, answer in _answers("golden"):
        statuses = [(call["tool"], call["status"]) for call in answer.calls]
        assert not [s for s in statuses if s[1] in ("refused", "error")], (answer.skill, answer.key, statuses)


# --- The checks -----------------------------------------------------------------------


def test_every_golden_answer_passes_every_check_of_its_case(tmp_path):
    checked = 0
    for case, answer in _answers("golden"):
        decided = _decided(case, answer, tmp_path)
        assert all(decided.values()), (answer.skill, answer.key, decided)
        checked += len(decided)
    assert checked, "no golden answer's case holds a check"


def test_every_mutant_fails_exactly_its_checked_fails_and_passes_its_case_s_other_checks(tmp_path):
    mutants = _answers("mutant")
    assert mutants, "the truth holds no mutant"
    for case, answer in mutants:
        decided = _decided(case, answer, tmp_path)
        assert decided == {place: place not in answer.fails for place in decided}, (
            answer.skill, answer.key, answer.fails, decided)


# --- Curio's own checks ---------------------------------------------------------------


def _widgets(answer, case, node_id: str) -> list:
    """The widgets of *node_id* once the answer landed: an added node's own, else
    the ones the node holds in its case's dataflow."""
    for node in answer.changes["changed"].get("nodes", {}).get("added", []):
        if node.get("id") == node_id:
            return (node.get("metadata") or {}).get("widgets") or []
    if case.context.dataflow is None:
        return []
    nodes = json.loads(case.context.dataflow.read_text(encoding="utf-8"))["dataflow"]["nodes"]
    node = next((n for n in nodes if n.get("id") == node_id), {})
    return (node.get("metadata") or {}).get("widgets") or []


def test_a_document_a_golden_answer_writes_passes_curio_s_own_check_of_it():
    """The document check of a Vega-Lite or Autark node, its widgets' references
    resolved first as a run resolves them, the check of a Map Editor node's
    call, and the plan grammar a plan call is read with."""
    from utk_curio.backend.app.agents.domain import content, map_edits
    from utk_curio.backend.app.execution.code_references import resolve_references

    dv, grammars = _dv(), _grammars()
    held = 0
    for case, answer in _answers("golden"):
        for node_id, node_type, text in _written(answer):
            grammar = grammars.get(str(node_type).split("@", 1)[0])
            if grammar is not None:
                resolved, _ = resolve_references(text, _widgets(answer, case, node_id), "json", grammar=grammar)
                assert dv.validate(node_type, resolved, grammar_id=grammar) == {"status": dv.STATUS_VALID}, (
                    answer.skill, answer.key, node_id)
                held += 1
            elif node_type == EDIT:
                refusal = map_edits.refusal(None, None, node_type, text)
                assert refusal is None, (answer.skill, answer.key, refusal)
                held += 1
        for call in answer.calls:
            if call["tool"] == "dataflow.plan.write" and call["status"] == "applied":
                _, errors = content.parse_dataflow_plan_verbose(call["arguments"])
                assert not errors, (answer.skill, answer.key, errors)
                held += 1
    assert held, "no golden answer writes a document"


def _added_widgets(answer) -> dict:
    """The widgets of each node the answer added, by the node's id."""
    return {node["id"]: (node.get("metadata") or {}).get("widgets") or []
            for node in answer.changes["changed"].get("nodes", {}).get("added", [])}


def _vega_refuses(node_id: str | None = None, columns: list[str] | None = None, but: tuple[str, str] | None = None):
    """The document check, given the columns the node's input has, refuses
    each Vega-Lite spec the answer wrote (into *node_id*), the widgets of a
    node it added written in as a run writes them. *but* is the field alone
    at fault and the column it should be, with which the spec passes, for a
    golden answer that writes no spec to pass."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.execution.code_references import resolve_references

        dv, widgets = _dv(), _added_widgets(answer)
        written = [resolve_references(text, widgets.get(i, []), "json", grammar="vega-lite")[0]
                   for i, node_type, text in _written(answer, node_id) if node_type == VEGA]
        if but and any(dv.validate(VEGA, text.replace(*but), columns=columns) != {"status": dv.STATUS_VALID}
                       for text in written):
            return False
        return bool(written) and all(
            dv.validate(VEGA, text, columns=columns)["status"] == dv.STATUS_INVALID for text in written)
    return refused


def _autk_refuses(node_id: str | None = None):
    """The document check refuses each Autark document the answer wrote (into *node_id*)."""
    def refused(answer) -> bool:
        dv = _dv()
        written = [text for _, node_type, text in _written(answer, node_id) if node_type == AUTK]
        return bool(written) and all(dv.validate(AUTK, text)["status"] == dv.STATUS_INVALID for text in written)
    return refused


def _templates() -> dict:
    """Each shipped template by its type, as its manifest writes it: the roster the plan check reads."""
    found = {}
    for path in sorted((REPO_ROOT / "packages").glob("*/manifest.json")):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        package = path.parent.name.split("@", 1)[0]
        for template in manifest.get("templates") or []:
            found[f"{package}/{template['id']}"] = template
    return found


def _plan_refuses(dataflow: str):
    """The plan check refuses the interaction edges of the plan the answer wrote
    over the case's *dataflow* (``plan_topology.interaction_edge_errors``)."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.agents.domain import plan_topology

        nodes = json.loads((REPO_ROOT / dataflow).read_text(encoding="utf-8"))["dataflow"]["nodes"]
        types = {node["id"]: node.get("type") for node in nodes}
        plans = [c["arguments"] for c in answer.calls if c["tool"] == "dataflow.plan.write" and c["status"] == "applied"]
        for plan in plans:
            planned = {node["ref"]: node["nodeType"] for node in plan.get("nodes") or []}
            if plan_topology.interaction_edge_errors(plan, lambda end: planned.get(end) or types.get(end), _templates()):
                return True
        return False
    return refused


def _plan_view_refuses(dataflow: str):
    """The plan check refuses a view the plan's interaction edges name that the
    Autark node at that end of the case's *dataflow* does not have
    (``plan_topology.interaction_view_errors``)."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.agents.domain import plan_topology

        nodes = {node["id"]: node for node in json.loads((REPO_ROOT / dataflow).read_text(encoding="utf-8"))["dataflow"]["nodes"]}
        plans = [c["arguments"] for c in answer.calls if c["tool"] == "dataflow.plan.write" and c["status"] == "applied"]
        for plan in plans:
            planned = {node["ref"]: node["nodeType"] for node in plan.get("nodes") or []}
            if plan_topology.interaction_view_errors(
                plan,
                lambda end: planned.get(end) or (nodes.get(end) or {}).get("type"),
                _templates(),
                lambda end: (nodes.get(end) or {}).get("content"),
            ):
                return True
        return False
    return refused


def _grounding_refuses(*, datasets=(), models=None, data_loading: bool = False, made_up: bool = False):
    """The grounding gate, on an account with *datasets* in its Data Catalog
    and *models* added, refuses the code the answer wrote, for a person who
    asked for made-up data when *made_up*."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.agents.application import source_grounding as sg

        ctx = sg.GroundingContext(
            catalog_ids={i: sg.CatalogRef(i, i, "", "") for i in datasets}, is_data_loading=data_loading,
            models=None if models is None else {m: (1,) for m in models}, code_engine="python",
            synthetic_requested=made_up)
        return any(not sg.check_grounding(text, "python", ctx).ok for _, _, text in _written(answer))
    return refused


def _reference_refuses(dataflow: str, node_id: str):
    """The reference check a content write holds code to (``turns/grounding._reference_problems``,
    through ``code_references.resolve_references``) refuses what the answer wrote into *node_id*,
    over that node's widgets and selection tags in the case's *dataflow*."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.execution.code_references import resolve_references

        nodes = json.loads((REPO_ROOT / dataflow).read_text(encoding="utf-8"))["dataflow"]["nodes"]
        metadata = next(node for node in nodes if node["id"] == node_id).get("metadata") or {}
        return any(resolve_references(text, metadata.get("widgets") or [], "python", (),
                                      selections=metadata.get("selections") or [])[1]
                   for _, _, text in _written(answer, node_id))
    return refused


def _new_code_refuses(circles: tuple[int, ...], grammar: str | None = None):
    """The reference check a new node's code is held to (``code_references.resolve_references``),
    over the widgets the node declares and the input *circles* an edge reaches, refuses the code
    of a node the answer added, Python or a document of *grammar*."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.execution.code_references import resolve_references

        widgets, language = _added_widgets(answer), "json" if grammar else "python"
        return any(resolve_references(text, widgets[i], language, [{"slot": slot} for slot in circles],
                                      grammar=grammar)[1]
                   for i, _, text in _written(answer) if i in widgets)
    return refused


def _copy_values_refuse():
    """The rule ``scenario.duplicate`` holds its values to (``widget_grammar.parse_values``) refuses a
    value the answer's call gives a node it copies, over the widgets that node holds."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.agents.domain import widget_grammar

        widgets = _added_widgets(answer)
        return any(widget_grammar.parse_values(chosen, widgets[node], f"params.values.{node}", node)[1]
                   for call in answer.calls if call["tool"] == "scenario.duplicate" and call["status"] == "applied"
                   for node, chosen in call["arguments"]["values"].items())
    return refused


def _bounds_refuse(dataset: str):
    """The loader refuses the box a node's code passes as ``bounds`` to read a window of *dataset*, a
    raster Curio ships (``rasters.window_of``), each corner a number or a name the code gives one."""
    def refused(answer) -> bool:
        import ast
        import textwrap

        import rasterio

        from utk_curio.sandbox.util.rasters import window_of

        boxes = []
        for _, _, text in _written(answer):
            given, tree = {}, ast.parse("def node():\n" + textwrap.indent(text, "    "))
            for found in ast.walk(tree):
                if isinstance(found, ast.Assign) and isinstance(found.targets[0], ast.Tuple):
                    given.update(zip([name.id for name in found.targets[0].elts], found.value.elts))
            boxes += [[ast.literal_eval(given.get(getattr(corner, "id", None), corner)) for corner in keyword.value.elts]
                      for found in ast.walk(tree) if isinstance(found, ast.Call)
                      for keyword in found.keywords if keyword.arg == "bounds"]
        [box] = boxes
        [raster] = (REPO_ROOT / "datasets" / f"{dataset}@1").rglob("*.tif")
        with rasterio.open(raster) as whole:
            try:
                window_of(whole, box, dataset)
            except ValueError:
                return True
        return False
    return refused


def _map_edits_refuses(node_id: str):
    """The Map Editor node's reader (``map_edits.read``, which the content write holds code to)
    finds a problem in what the answer wrote into *node_id*."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.agents.domain import map_edits

        return any("problem" in map_edits.read(text) for _, _, text in _written(answer, node_id))
    return refused


def _plan_widgets_refuse():
    """The rule a planned node's widgets are held to (``widget_grammar.parse_widgets``, over those its
    template declares) refuses one that the plan the answer wrote sets."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.agents.domain import widget_grammar

        templates = _templates()
        return any(widget_grammar.parse_widgets(node["widgets"], node["ref"], templates[node["nodeType"]]["widgets"])[1]
                   for call in answer.calls if call["tool"] == "dataflow.plan.write" and call["status"] == "applied"
                   for node in call["arguments"]["nodes"] if node.get("widgets"))
    return refused


def _offers(answer, tool: str) -> list[dict]:
    """The installs *tool* asked for that the answer leaves for the user's review."""
    return [offer for offer in answer.changes["awaiting_review"] if offer["tool"] == tool]


def _data_catalog_refuses():
    """The Data Catalog holds no dataset of an id the answer asks to install (``mint._resolve_catalog_dataset``)."""
    def refused(answer) -> bool:
        return any(not (REPO_ROOT / "datasets" / f"{offer['datasetId']}@1").is_dir()
                   for offer in _offers(answer, "dataset.install"))
    return refused


def _node_catalog_refuses():
    """The Node Catalog holds no package of a dirName the answer asks to install
    (``mint._resolve_catalog_dir_name``, over the packages Curio ships)."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.agents.application.proposals import mint

        rows = {path.parent.name: {"dirName": path.parent.name} for path in (REPO_ROOT / "packages").glob("*/manifest.json")}
        return any(mint._resolve_catalog_dir_name(offer["dirName"], rows)[0] is None
                   for offer in _offers(answer, "package.install"))
    return refused


def _draft_refuses():
    """The check of the node types a package draft adds (``mint._opens_empty``) finds one of the draft the answer
    asks for whose new nodes open empty."""
    def refused(answer) -> bool:
        from utk_curio.backend.app.agents.application.proposals import mint
        from utk_curio.backend.app.packages.builder import models

        [offer] = _offers(answer, "package.draft.apply")
        files = {path: {"text": text} for path, text in offer["files"].items()}
        manifest = json.loads(files.pop("manifest.json")["text"])
        request = models.parse_build_request({"mode": offer["mode"], "manifest": manifest, "files": files,
                                              "nodes": offer["requestedNodes"]})
        return bool(mint._opens_empty("guest", request, manifest["templates"]))
    return refused


def _candidate_refused():
    """The check of a candidates card's rows (``acquire._mint_row_acquirable``) takes the source and the
    resource off one the answer offers: the Discovery Catalog holds no such source."""
    def refused(answer) -> bool:
        import flask

        from utk_curio.backend.app.agents.application.proposals import acquire
        from utk_curio.backend.app.agents.application.turns import roster

        rows = [dict(row) for row in answer.candidates]
        with flask.Flask(__name__).app_context():
            for row in rows:
                acquire._mint_row_acquirable(row, roster._LazyRoster())
        return any("sourceId" not in row for row in rows)
    return refused


LAYERS = "docs/examples/dataflows/chicago-loop-layers.json"
QUAD = "docs/examples/dataflows/quad-cities-flood-vulnerability.json"
POOL_VEGA = "docs/examples/dataflows/data-pool-vega-2.json"
LAYERS_EDITOR = "ece11802-86f4-5ea9-9faf-f5cf6e2d732f"


def _refusals() -> dict:
    """Each ``refused-`` mutant, by its skill, case and name, and the check its
    source names, which refuses its planted output and passes its golden answer's."""
    return {
        ("vega-lite-starter", 1, "refused-field"): _vega_refuses("scores-chart", ["side", "accessibility", "coverage"]),
        ("vega-lite-starter", 2, "refused-field"): _vega_refuses("counts-chart", ["hour", "pedestrians", "cyclists"]),
        ("vega-lite-starter", 3, "refused-field"): _vega_refuses("roofs-chart", ["roof_id", "VEGETATED_SQFT"]),
        ("autark-starter", 1, "refused-layer"): _autk_refuses("blocks-map"),
        ("autark-starter", 2, "refused-layer"): _autk_refuses("blocks-parks-map"),
        ("autark", 1, "refused-spec"): _autk_refuses(),
        ("autark", 1, "refused-chip"): _new_code_refuses(circles=(0,), grammar="autk-grammar"),
        ("autark", 2, "refused-spec"): _autk_refuses("d517325b-266b-575d-ab48-2685bb889536"),
        ("autark", 3, "refused-layer"): _autk_refuses(),
        ("rasterization", 2, "refused-widget"): _new_code_refuses(circles=(0,)),
        ("rasterization", 4, "refused-edge"): _plan_refuses(QUAD),
        ("node-functions", 1, "refused-code"): _grounding_refuses(
            datasets=["data.curio.chicago-loop-layers"], data_loading=True),
        ("node-functions", 2, "refused-bounds"): _bounds_refuse("data.scout.flood-depth-2050-2080-no-nbs"),
        ("node-functions", 3, "refused-code"): _grounding_refuses(
            datasets=["data.curio.mapillary-sample"], models=["model.curio.ddrnet23-slim"]),
        ("interaction-edges", 1, "refused-edge"): _plan_refuses(POOL_VEGA),
        ("interaction-edges", 4, "refused-edge"): _plan_refuses(POOL_VEGA),
        ("interaction-edges", 5, "refused-view"): _plan_view_refuses(
            "skills/interaction-edges/evals/files/buildings-map-and-heights.json"),
        ("selection-chips", 2, "refused-code"): _reference_refuses(
            "skills/selection-chips/evals/files/roofs-picked-zips.json", "e8d24b91-3f05-4c7a-b6d1-0a9c27e5f413"),
        ("map-edits", 1, "refused-map-edit"): _map_edits_refuses(LAYERS_EDITOR),
        ("map-edits", 2, "refused-map-edit"): _map_edits_refuses(LAYERS_EDITOR),
        ("map-edits", 3, "refused-edge"): _plan_refuses(LAYERS),
        ("map-edits", 4, "refused-map-edit"): _map_edits_refuses(LAYERS_EDITOR),
        ("catalogs", 2, "refused-code"): _grounding_refuses(data_loading=True),
        ("catalogs", 4, "refused-dataset"): _data_catalog_refuses(),
        ("catalogs", 6, "refused-source"): _candidate_refused(),
        ("data-sources", 1, "refused-code"): _grounding_refuses(
            datasets=["data.cityofchicago.energy-usage-2010"], data_loading=True),
        ("data-sources", 2, "refused-code"): _grounding_refuses(data_loading=True),
        ("data-sources", 3, "refused-code"): _grounding_refuses(data_loading=True, made_up=True),
        ("data-sources", 4, "refused-code"): _grounding_refuses(data_loading=True),
        ("data-sources", 5, "refused-source"): _candidate_refused(),
        ("data-sources", 6, "refused-code"): _grounding_refuses(data_loading=True),
        ("package-contract", 4, "refused-empty-node"): _draft_refuses(),
        ("package-contract", 5, "refused-package"): _node_catalog_refuses(),
        ("node-control", 1, "refused-chip"): _new_code_refuses(circles=(0,)),
        ("node-control", 2, "refused-code"): _grounding_refuses(),
        ("nodes", 3, "refused-code"): _grounding_refuses(datasets=["data.cityofchicago.neighborhoods"],
                                                         data_loading=True),
        ("vega-lite-maps", 1, "refused-field"): _vega_refuses(columns=["geometry", "accessibility", "neighborhood_name"]),
        ("vega-lite-maps", 3, "refused-field"): _vega_refuses("zip-map", ["zip", "roofs", "geometry", "centroid"]),
        ("vega-lite-charts", 2, "refused-edge"): _plan_refuses("docs/examples/dataflows/chicago-rain-wind-routing.json"),
        ("reuse-first", 2, "refused-field"): _vega_refuses(
            columns=["building", "height_m", "shadow_m"], but=("shadow_length", "shadow_m")),
        ("reuse-first", 4, "refused-widget"): _plan_widgets_refuse(),
        ("scenarios", 1, "refused-spec"): _vega_refuses(),
        ("scenarios", 2, "refused-value"): _copy_values_refuse(),
        ("scenarios", 4, "refused-code"): _reference_refuses(
            "docs/examples/dataflows/scenarios.json", "f6c0d4e8-3a1b-4c5f-8d94-8e3a2b1cadb5"),
        ("tile2net", 3, "refused-widget"): _new_code_refuses(circles=(0, 1)),
    }


def test_each_refused_mutant_s_output_is_refused_by_the_check_its_source_names():
    grader_truth = _grader_truth()
    refusals = _refusals()
    planted = {(answer.skill, answer.case, answer.name): answer for _, answer in _answers("mutant")
               if answer.mutation == grader_truth.REFUSED}
    assert set(planted) == set(refusals), sorted(set(planted) ^ set(refusals))
    for (skill, case_id, name), refuses in refusals.items():
        answer = planted[(skill, case_id, name)]
        golden = next(a for c, a in _answers("golden") if a.skill == skill and a.case == case_id)
        assert refuses(answer), (skill, case_id, name)
        assert not refuses(golden), (skill, case_id, "golden")


# --- The shapes -----------------------------------------------------------------------


def test_the_shapes_an_answer_is_held_to_are_the_ones_the_worker_writes():
    from utk_curio.backend.app.agents.application import skill_runs
    from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
    from utk_curio.tools import skill_eval_worker as worker

    grader_truth = _grader_truth()
    assert grader_truth.LAYOUT == worker._LAYOUT
    assert grader_truth.BOOKKEEPING == set(worker._BOOKKEEPING)
    assert grader_truth.CLIP == worker.PREVIEW_MAX_CHARS
    assert grader_truth.APPLIED == agents_changes.LANDED
    assert grader_truth.SKILL_READ == skill_runs.TOOL
    for tool in (*agents_changes.KIND_OF_TOOL, "test.line-tools/drop-short"):
        landed = [{"tool": tool, "status": agents_changes.LANDED, "arguments": {}}] * 2
        for cards, said in ((0, 1), (1, 1), (2, 0)):
            problems: list = []
            grader_truth._agree({"cards": [{"tool": tool}] * cards}, landed, "here", problems)
            assert len(problems) == said, (tool, cards, problems)
    before = {"dataflow": {"nodes": [{"id": "a", "type": "t", "title": "A", "content": "1", "x": 0},
                                     {"id": "b", "type": "t", "name": "B", "content": "2"}],
                           "edges": [{"id": "e", "source": "a", "target": "b", "sourceHandle": "out"}]}}
    after = {"dataflow": {"nodes": [{"id": "a", "type": "t", "title": "A", "content": "3", "x": 9},
                                    {"id": "c", "type": "t", "content": "4", "y": 1}], "edges": []}}
    changed = worker._dataflow_changes(before, after)
    assert set(changed) <= set(grader_truth.CHANGED_KINDS)
    for hows in changed.values():
        assert set(hows) <= set(grader_truth.CHANGED_HOWS)
        for item in hows.get("removed", []):
            assert set(item) <= grader_truth.REMOVED_KEYS, item
        for item in hows.get("changed", []):
            assert set(item) <= grader_truth.CHANGED_KEYS, item
        for item in hows.get("added", []):
            assert not set(item) & grader_truth.LAYOUT, item


def test_a_truth_file_that_breaks_the_format_is_refused_naming_each_problem(tmp_path):
    grader_truth, skill_evals = _grader_truth(), _skill_evals()
    folder = tmp_path / "street-trees"
    (folder / "evals").mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\ndescription: Use this skill when counting street trees.\n---\n## Trees\n",
        encoding="utf-8")
    cases = [{"id": n, "prompt": "Count the oaks.", "expected_output": "A count.",
              "assertions": ["It counts oaks.", "It names its source."]} for n in (1, 2, 3)]
    (folder / "evals" / "evals.json").write_text(json.dumps({
        "skill_name": folder.name, "agent": "agent.you.tree-counter@1", "evals": cases}), encoding="utf-8")
    evals = skill_evals.read(folder)
    assert grader_truth.read(evals) is None
    empty = {"changed": {}, "cards": [], "awaiting_review": []}
    good = {"case": 1, "name": "golden", "kind": "golden", "source": "an example", "fails": [],
            "reply": "There are 12 oaks.", "changes": empty, "calls": [{"tool": "node.read", "status": "ok"}]}
    broken = {"skill_name": "other-name", "answers": [
        good,
        {**good, "name": "fenced", "kind": "mutant", "fails": [3]},
        {**good, "case": 9},
        {**good, "case": 2, "kind": "golden", "fails": [1], "source": " "},
        {**good, "case": 2, "name": "guess", "kind": "mutant", "fails": [1]},
        {**good, "case": 1, "name": "refused-code", "kind": "mutant", "fails": [1],
         "calls": [{"tool": "skill.read", "status": "ok"}, {"tool": "node.create", "status": "refused",
                                                             "arguments": {}}]},
        {**good, "case": 1, "name": "refused-spec", "kind": "mutant", "fails": [2],
         "changes": {"changed": {"nodes": {"added": [{"id": "n", "x": 0}]}}, "cards": [{"tool": "node.create"}],
                     "awaiting_review": [{"tool": "package.install", "proposalId": "p"}]}},
        {**good, "case": 1, "name": "refused-plan", "kind": "mutant", "fails": [1],
         "calls": [{"tool": "dataflow.plan.write", "status": "applied", "arguments": {"goal": "g"}}]},
        {**good, "case": 1, "name": "refused-source", "kind": "mutant", "fails": [1],
         "candidates": [{"sourceId": "source.oaks@1"}]},
    ], "gaps": [{"case": 1, "why": "no example"}, {"case": 2, "why": ""}]}
    (folder / "evals" / grader_truth.TRUTH_FILE).write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(grader_truth.TruthError) as refused:
        grader_truth.read(evals)
    message = str(refused.value)
    for problem in ("skill_name must be 'street-trees'", "fails names [3], outside its case's 2 assertions",
                    "case must be the id of one of its skill's test cases, not 9",
                    "a golden answer fails nothing", "source must name what its content came from",
                    "a mutant is named 'fenced' or refused-<what>", "is skill.read, which the worker never shows",
                    "and arguments only once applied", "shows no layout, not x",
                    "a card shows its tool, undo and only", "none of its bookkeeping, not proposalId",
                    "1 dataflow.plan.write call(s) landed and only 0 card(s) say so",
                    "(1/refused-source): candidates must be a list of the rows its card offers, each with its lane, "
                    "catalog or external, and left out when it offers none",
                    "case 1 has a golden answer and a gap", "why must say why",
                    "case 3 has neither a golden answer nor a gap"):
        assert problem in message, (problem, message)


def test_an_answers_candidates_are_written_for_the_checks_when_it_offers_some(tmp_path):
    """``outputs/candidates.json`` holds the rows of a run's candidates card,
    as an answer's ``candidates`` does, and a run with no card has no such
    file. The checks read it (``offered``)."""
    grader_truth, checks = _grader_truth(), _checks()
    rows = [{"lane": "external", "name": "Street trees", "sourceId": "source.oaks@1", "resourceId": "trees"}]
    empty = {"changed": {}, "cards": [], "awaiting_review": []}
    offered = checks.Check(assertion=1, kind="offered", holds={"args": {"sourceId": "source.oaks@1"}})
    for candidates, held in ((rows, True), ([], False)):
        answer = grader_truth.Answer(skill="street-trees", case=1, name="golden", kind="golden", source="an example",
                                     fails=(), reply="Pick one.", changes=empty, calls=[], candidates=candidates)
        folder = grader_truth.write_outputs(answer, tmp_path / str(held))
        assert (folder / "outputs" / checks.CANDIDATES).is_file() is held
        assert checks.passes(offered, checks.RunRecord.of(folder)) is held


def test_a_truth_built_against_other_assertions_is_refused_until_its_fails_are_checked(tmp_path):
    """``fails`` names assertions by their place, so each case's entry in
    ``cases`` keeps the assertions its answers were built against. A case whose
    assertions changed since, or that has no entry, is refused by name, and
    the file reads again once the new assertions are copied in."""
    grader_truth, skill_evals = _grader_truth(), _skill_evals()
    folder = tmp_path / "street-trees"
    (folder / "evals").mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\ndescription: Use this skill when counting street trees.\n---\n## Trees\n",
        encoding="utf-8")
    built = ["It counts oaks.", "It names its source."]
    cases = [{"id": n, "prompt": "Count the oaks.", "expected_output": "A count.", "assertions": built}
             for n in (1, 2)]
    evals_file = folder / "evals" / "evals.json"
    evals_file.write_text(json.dumps({
        "skill_name": folder.name, "agent": "agent.you.tree-counter@1", "evals": cases}), encoding="utf-8")
    golden = {"case": 1, "name": "golden", "kind": "golden", "source": "an example", "fails": [],
              "reply": "There are 12 oaks, by the 2026 census.",
              "changes": {"changed": {}, "cards": [], "awaiting_review": []}, "calls": []}
    truth = {"skill_name": folder.name, "cases": [{"case": n, "assertions": built} for n in (1, 2)],
             "answers": [golden, {**golden, "name": "fenced", "kind": "mutant", "fails": [2]}],
             "gaps": [{"case": 2, "why": "no source holds it"}]}
    (folder / "evals" / grader_truth.TRUTH_FILE).write_text(json.dumps(truth), encoding="utf-8")
    assert [a.name for a in grader_truth.read(skill_evals.read(folder)).answers] == ["golden", "fenced"]

    # Case 1's assertions change: its mutant's fails [2] may no longer name what it fails.
    cases[0]["assertions"] = ["It names its source.", "It counts oaks."]
    evals_file.write_text(json.dumps({
        "skill_name": folder.name, "agent": "agent.you.tree-counter@1", "evals": cases}), encoding="utf-8")
    with pytest.raises(grader_truth.TruthError) as stale:
        grader_truth.read(skill_evals.read(folder))
    message = str(stale.value)
    assert ("case 1's assertions are not the ones its truth was built against: check each of its answers' "
            "fails against its assertions now, then copy them into its entry in cases") in message, message
    assert "case 2's" not in message, message

    # A case with no entry is refused too.
    truth["cases"] = [{"case": 2, "assertions": built}]
    (folder / "evals" / grader_truth.TRUTH_FILE).write_text(json.dumps(truth), encoding="utf-8")
    with pytest.raises(grader_truth.TruthError) as missing:
        grader_truth.read(skill_evals.read(folder))
    assert "case 1 has no entry in cases" in str(missing.value), str(missing.value)

    # Its fails checked against the new assertions (now the first), and the new assertions copied in.
    truth["cases"] = [{"case": 1, "assertions": cases[0]["assertions"]}, {"case": 2, "assertions": built}]
    truth["answers"][1]["fails"] = [1]
    (folder / "evals" / grader_truth.TRUTH_FILE).write_text(json.dumps(truth), encoding="utf-8")
    assert grader_truth.read(skill_evals.read(folder)).answers[1].fails == (1,)


def test_each_shipped_case_s_entry_holds_its_assertions_now():
    """The shipped truth was built against each case's assertions as they are."""
    for evals, truth in _shipped():
        raw = json.loads(_grader_truth().truth_file(evals).read_text(encoding="utf-8"))
        recorded = {entry["case"]: entry["assertions"] for entry in raw["cases"]}
        assert recorded == {case.id: list(case.assertions) for case in evals.cases}, evals.name
