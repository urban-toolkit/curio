"""Worked examples: which shipped dataflows a run gets, and where they land.

``turns/examples.py`` picks the "Used" dataflows of the base entry's
``examples.md`` closest to what a run knows and renders them as one runtime block, bounded in
size. These tests pin the choice for fixed questions, the bound, the
exclusion, the missing-folder case, the agents that opt in, and that the block
reaches an attached run's system turn and a delegated run's.
"""

from __future__ import annotations

import json
import logging

from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application.turns import examples
from utk_curio.backend.app.agents.domain import builtin
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support.agent_routes import _auth

# Imported for its helpers. conftest.py runs each class only in the file that
# defines it, never again here.
from utk_curio.backend.tests.test_agents.test_routes_proposals import TestDataflowPlanMint

MILAN = "Milan heat and thermal comfort"
IMAGES = "How do I show images in a table?"
NINE = "09-heterogeneous-data-linked-views"
SIXTEEN = "16-simple-view-tables-and-images"
LAYOUT = {"x", "y", "width", "height", "dashboardX", "dashboardY", "dashboardWidth", "dashboardHeight"}
#: The lines the canvas's Autark starter writes in a layer it colors by a
#: column, whatever the input, as its JSON text holds them: the column's type,
#: then the color map, last in the layer (utils/autkDefaultSpec.ts, from
#: autkGrammar.json's starterColoring).
AUTARK_COLORING = frozenset({
    '"getFnvType": "quantitative",', '"colorMapInterpolator": "interpolateViridis"',
    '"getFnvType": "categorical",', '"colorMapInterpolator": "schemeTableau10"',
})


def _keys(chosen) -> list[str]:
    return [example.key for example in chosen]


def _pool() -> dict:
    return {example.key: example for example in examples.used_examples()}


def _schema_line() -> str:
    """The "$schema" line the canvas starts a Vega-Lite spec with, as its JSON
    text holds it: the shared contract's URL (visDefaults' vegaSchemaUrl),
    before the spec's other keys."""
    from utk_curio.backend.app.agents.domain import contracts

    return f'"$schema": {json.dumps(contracts.VEGA_SCHEMA_URL)},'


def _starter_lines() -> dict[str, set[str]]:
    """The code lines of SHARED_LINE_CHARS or more a node of each template of
    the package catalog starts with, by template: its template's source
    file's, or, for a model package's template without one, the cell Curio
    writes for its model; for a template whose grammar is Vega-Lite, the
    "$schema" line the canvas starts its spec with (:func:`_schema_line`); and
    for one whose grammar is Autark's, the lines the canvas colors a layer
    with (:data:`AUTARK_COLORING`)."""
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.app.execution.code_references import VEGA_LITE
    from utk_curio.backend.app.packages import service as packages_services

    starters: dict[str, set[str]] = {}
    for folder in sorted(packages_services.catalog_root().iterdir()):
        if not (folder / "manifest.json").is_file():
            continue
        manifest = packages_services.load_package_manifest(folder)
        for template in manifest.templates:
            canonical = f"{manifest.package_id}/{template.template_id}"
            if canonical in starters:
                continue
            lines: set[str] = set()
            if template.source:
                lines |= _long_lines((folder / template.source).read_text(encoding="utf-8"))
            elif manifest.kind == "model" and manifest.model is not None:
                lines |= _long_lines(packages_services.model_default_cell(manifest, folder))
            if template.grammar_id == VEGA_LITE:
                lines.add(_schema_line())
            if template.grammar_id == contracts.AUTK_GRAMMAR_ID:
                lines |= AUTARK_COLORING
            if lines:
                starters[canonical] = lines
    return starters


def _loader_lines() -> set[str]:
    """The lines the Data Catalog's loader snippet writes whatever the
    dataset is: those its code holds alike for two datasets of a format, by
    path and by id, for each format of its table and a collection."""
    from utk_curio.backend.app.datasets.domain import catalog_item

    lines: set[str] = set()
    for fmt in (*catalog_item.LOADED_VARIABLES, "collection"):
        for one, two in ((("a/one.data", None), ("b/two.data", None)), ((None, "one"), (None, "two"))):
            first = catalog_item.loader_snippet(fmt, one[0], dataset_id=one[1])["code"]
            second = catalog_item.loader_snippet(fmt, two[0], dataset_id=two[1])["code"]
            lines |= _long_lines(first) & _long_lines(second)
    return lines


def _code_lines(spec: dict, starters: dict | None = None) -> set[str]:
    """The code lines of SHARED_LINE_CHARS or more *spec*'s nodes hold; with
    *starters* (:func:`_starter_lines`), but those a node holds because its
    template starts it with them."""
    from utk_curio.backend.app.packages import service as packages_services

    lines: set[str] = set()
    for node in spec["dataflow"]["nodes"]:
        own = (starters or {}).get(packages_services.canonical_template_id(node.get("type")), set())
        lines |= _long_lines(node.get("content")) - own
    return lines


def _long_lines(code: object) -> set[str]:
    if not isinstance(code, str):
        return set()
    return {line.strip() for line in code.splitlines() if len(line.strip()) >= examples.SHARED_LINE_CHARS}


class TestTheChoice:
    def test_a_milan_heat_and_thermal_comfort_question_picks_example_09(self):
        assert _keys(examples.select(MILAN))[:1] == [NINE]

    def test_a_question_about_images_in_a_table_picks_example_16(self):
        assert _keys(examples.select(IMAGES))[:1] == [SIXTEEN]

    def test_an_empty_query_picks_nothing(self):
        assert examples.select("") == []
        assert examples.select("  ") == []
        assert examples.block_for("") is None

    def test_at_most_two_are_picked(self):
        chosen = examples.select("a map and a bar chart of points per zip code over time")
        assert 0 < len(chosen) <= examples.TOP_K == 2

    def test_an_example_too_long_for_a_block_takes_no_others_place(self):
        """A long example shares the most words with any question. With
        seventeen of them, 44% of the questions of the skills' evaluations got
        no example at all."""
        too_long = {key for key, example in _pool().items() if examples.render([example]) is None}
        assert too_long and len(too_long) < len(_pool()), "the pool no longer has both kinds"
        assert {key for key, example in _pool().items() if not example.fits} == too_long
        # Asked in its own words, a long one brings in the closest that can be shown.
        for key in sorted(too_long):
            asked = f"{_pool()[key].entry.line} {_pool()[key].spec['dataflow'].get('task') or ''}"
            chosen = examples.select(asked)
            assert len(chosen) == examples.TOP_K and not too_long & set(_keys(chosen)), key
            assert chosen[0].entry.line in examples.block_for(asked), key

    def test_a_question_about_copies_of_photos_is_shown_the_example_that_writes_some(self):
        asked = ("In a Python node, make a black-and-white copy of each Lincoln Park street photo, "
                 "and return the copies as rows a Simple View can show as cards.")
        assert _keys(examples.select(asked))[:1] == ["29-pytorch-street-photos"]
        assert "curio_derived_file(" in examples.block_for(asked)

    def test_the_choice_is_the_same_every_time(self):
        assert _keys(examples.select(IMAGES)) == _keys(examples.select(IMAGES))

    def test_the_bonuses_rank_but_never_choose_alone(self):
        # No shared word, so neither the node's type nor a shared dataset
        # brings an example in.
        assert examples.select("zzzz", dataset_ids={"data.utk.chicago-boundary"}) == []
        # Among examples that share a word, the node's template type ranks first.
        for node_type in ("curio.builtin/autk-grammar", "curio.builtin/vis-vega"):
            top = examples.select("a map", node_type=node_type)[0]
            assert node_type in top.node_types, node_type

    def test_a_dataset_the_dataflow_uses_ranks_its_examples_first(self):
        boundary = "data.utk.chicago-boundary"
        assert boundary not in examples.select("bar chart")[0].dataset_ids
        chosen = examples.select("bar chart", dataset_ids={boundary})
        assert chosen and boundary in chosen[0].dataset_ids


class TestTheBlock:
    def test_the_size_cap_holds(self):
        pool = list(_pool().values())
        block = examples.render(pool)
        assert block is not None and len(block) <= examples.MAX_BLOCK_CHARS
        for query in (MILAN, IMAGES, "bar chart of green roofs per zip code",
                      "a map of buildings coloured by height", "sensor readings over time"):
            block = examples.block_for(query)
            assert block is None or len(block) <= examples.MAX_BLOCK_CHARS, query

    def test_the_milan_question_shows_example_09(self):
        block = examples.block_for(MILAN)
        assert block is not None
        assert _pool()["09-heterogeneous-data-linked-views"].entry.line in block

    def test_an_example_past_the_cap_is_left_out_and_the_next_one_still_fits(self):
        pool = list(_pool().values())
        too_big = [e for e in pool if examples.render([e]) is None]
        fits = [e for e in pool if examples.render([e]) is not None]
        assert too_big and len(fits) >= 2, "the pool no longer has both kinds; this test would be vacuous"
        block = examples.render([too_big[0], fits[0]])
        assert fits[0].entry.line in block and too_big[0].entry.line not in block
        # The ones that fit keep their rank order.
        smallest, next_smallest = sorted(fits, key=lambda e: len(examples.render([e])))[:2]
        pair = examples.render([next_smallest, smallest])
        assert pair.index(next_smallest.entry.line) < pair.index(smallest.entry.line)

    def test_the_block_is_the_heading_then_each_line_and_its_trill(self):
        sixteen = _pool()[SIXTEEN]
        block = examples.render([sixteen])
        assert block.startswith(examples.heading())
        assert f"{sixteen.entry.line}\n```json\n" in block
        # The line is shown without its link.
        assert "](" not in block.split("```json")[0]

    def test_the_trill_shown_is_valid_json_without_layout(self):
        for example in _pool().values():
            shown = json.loads(examples.trill_text(example.spec))["dataflow"]
            assert "categories" not in shown and "datasets" not in shown, example.key
            assert len(shown["nodes"]) == len(example.spec["dataflow"]["nodes"]), example.key
            assert len(shown["edges"]) == len(example.spec["dataflow"]["edges"]), example.key
            for node in shown["nodes"]:
                assert not LAYOUT & set(node), (example.key, node.get("id"))
                assert node["id"] and node["type"]

    def test_a_widget_a_node_holds_as_its_template_declares_it_is_shown_by_name_type_and_value(self):
        """As a plan or a node.create sets a template's widget: the rest of it,
        a Spatial Join's choices, a loader's label and default, is the
        template's, which a new node of it gets. A widget its node declares
        itself, or holds otherwise than its template declares it, is shown
        whole."""
        from utk_curio.backend.tests.test_agents.test_node_settings_write import JOIN_CODE, OPERATION, OUTPUT

        photos = {"name": "data", "type": "dataset", "label": "Photos", "default": ""}
        factor = {"name": "factor", "type": "number", "default": 2}
        spec = {"dataflow": {"nodes": [
            {"id": "join", "type": "curio.builtin/spatial-join@1", "content": JOIN_CODE,
             "metadata": {"widgets": [{**OPERATION, "value": "within"}, OUTPUT]}},
            {"id": "load", "type": "curio.builtin/data-loading",
             "metadata": {"widgets": [{"name": "data", "type": "dataset", "label": "Data", "default": "", "value": "data.x"}]}},
            {"id": "photos", "type": "curio.builtin/data-loading", "metadata": {"widgets": [photos]}},
            {"id": "calc", "type": "curio.builtin/python-computation", "metadata": {"widgets": [factor]}},
        ], "edges": []}}
        shown = {n["id"]: n for n in json.loads(examples.trill_text(spec))["dataflow"]["nodes"]}
        assert shown["join"]["metadata"]["widgets"] == [
            {"name": "operation", "type": "choice", "value": "within"}, {"name": "output", "type": "choice"},
        ]
        assert shown["join"]["content"] == JOIN_CODE
        assert shown["load"]["metadata"]["widgets"] == [{"name": "data", "type": "dataset", "value": "data.x"}]
        assert shown["photos"]["metadata"]["widgets"] == [photos]
        assert shown["calc"]["metadata"]["widgets"] == [factor]

    def test_the_street_vision_example_fits_the_block(self):
        """The largest example a run's block holds: its Spatial Joins' widgets,
        shown by name, type and value, keep it within the bound."""
        block = examples.render([_pool()["10-street-vision-cv-analysis"]])
        assert block is not None and len(block) <= examples.MAX_BLOCK_CHARS

    def test_exclude_leaves_an_example_out(self):
        assert NINE in _keys(examples.select(MILAN))
        for name in (NINE, f"{NINE}.json", f"docs/examples/{NINE}.json"):
            assert NINE not in _keys(examples.select(MILAN, exclude={name})), name
        # A test dataflow by its shipped key or its stem.
        query = "lane histogram of roads"
        assert "dataflows/regression" in _keys(examples.select(query))
        for name in ("dataflows/regression", "regression"):
            assert "dataflows/regression" not in _keys(examples.select(query, exclude={name})), name


class TestAnEvaluationNeverSeesItsExample:
    """An evaluation marks the project it builds (``dataflow.evaluation``); the
    marker's fixture id keeps the example under test out of every run there."""

    PLAIN = {"dataflow": {"nodes": [], "edges": []}}

    def _marked(self, fixture_id: str) -> dict:
        from utk_curio.backend.app.agents.evaluation import authorization

        return authorization.mark_spec(self.PLAIN, authorization.new_marker("run-1", fixture_id))

    def test_the_marker_names_the_example_to_leave_out(self):
        excluded = examples.excluded_by(self._marked(NINE))
        assert NINE in excluded
        assert examples.excluded_by(self.PLAIN) == set()
        assert NINE not in _keys(examples.select(MILAN, exclude=excluded))

    def test_an_evaluation_is_shown_no_part_of_its_answer(self):
        # Exactly the examples that hold a node or edge id, or a code line of
        # SHARED_LINE_CHARS or more, of the scored dataflow are left out.
        answer = examples._answer_parts(_pool()[NINE].spec)
        assert answer, "example 09 has no answer parts; this test would be vacuous"
        excluded = examples.excluded_by(self._marked(NINE))
        for example in _pool().values():
            shares = bool(examples._shown_parts(example.spec) & answer)
            assert (example.key in excluded) == shares, example.key
        block = examples.block_for(MILAN, exclude=excluded) or ""
        assert not [part for part in answer if part in block]

    def test_a_line_a_node_holds_because_its_template_starts_it_with_it_gives_nothing_away(self):
        """Every node of a template starts with its template's code, such as a
        Data Loading node's loader line or a Spatial Join's call, a Vega-Lite
        node's spec with the "$schema" line the canvas writes and an Autark
        layer with the coloring it writes, and a node that loads a dataset
        through its loader snippet holds the lines the snippet writes whatever
        the dataset, so a line a node holds for that alone is no part of an
        answer. An example
        is left out of an evaluation's runs when it holds one of the scored
        dataflow's ids or one of its other code lines of SHARED_LINE_CHARS or
        more, and is shown when it shares only such lines. Before, every long
        line counted: an evaluation scored against example 06 was shown none
        of the examples whose Vega-Lite specs hold the "$schema" line its
        Vega-Lite package's nodes start with."""
        starters, loader = _starter_lines(), _loader_lines()
        pool = list(_pool().values())
        held = {e.key: examples._ids(e.spec) | _code_lines(e.spec) for e in pool}
        shown_though_sharing = []
        for scored in pool:
            answer = examples._ids(scored.spec) | (_code_lines(scored.spec, starters) - loader)
            excluded = examples.excluded_by(self._marked(scored.key), pool)
            for example in pool:
                if example.key == scored.key:
                    continue
                assert (example.key in excluded) == bool(held[example.key] & answer), (scored.key, example.key)
                if example.key not in excluded and _code_lines(example.spec) & _code_lines(scored.spec):
                    shown_though_sharing.append((scored.key, example.key))
        assert shown_though_sharing, "no example shares only starter lines with an answer; this test would be vacuous"

    def test_the_schema_line_the_canvas_starts_a_vega_lite_spec_with_gives_nothing_away(self):
        """The canvas starts every Vega-Lite spec with the "$schema" line it
        writes from the shared contract (visDefaults' vegaSchemaUrl), so a
        Vega-Lite node holds it whether or not its template has a starter: an
        evaluation whose answer holds it is shown the examples that share
        nothing else with that answer. Before, it was shown none of them: an
        evaluation scored against one of the 27 "Used" examples with a
        Vega-Lite spec was shown none of the 26 others."""
        schema = _schema_line()
        starters, loader = _starter_lines(), _loader_lines()
        pool = list(_pool().values())
        held = {e.key: examples._ids(e.spec) | _code_lines(e.spec) for e in pool}
        shown = []
        for scored in pool:
            if schema not in _code_lines(scored.spec):
                continue
            answer = examples._ids(scored.spec) | (_code_lines(scored.spec, starters) - loader)
            excluded = examples.excluded_by(self._marked(scored.key), pool)
            for example in pool:
                if example.key != scored.key and schema in held[example.key] and not held[example.key] & answer:
                    assert example.key not in excluded, (scored.key, example.key)
                    shown.append((scored.key, example.key))
        assert shown, "no evaluation's answer holds the schema line alone; this test would be vacuous"

    def test_the_coloring_the_canvas_starts_an_autark_layer_with_gives_nothing_away(self):
        """The canvas's Autark starter colors a layer by a column with that
        column's type and a color map it writes whatever the input
        (:data:`AUTARK_COLORING`), so an Autark node holds those lines
        whatever its data: an evaluation is shown the examples that share
        nothing but them with its answer. The lines that name the node's own
        layers and tables stay part of it. Before, every long line counted:
        an evaluation scored against 07 was shown none of the examples whose
        Autark maps color a layer by a quantitative column."""
        pool = list(_pool().values())
        held = {e.key: examples._ids(e.spec) | _code_lines(e.spec) for e in pool}
        shown = []
        for scored in pool:
            excluded = examples.excluded_by(self._marked(scored.key), pool)
            for example in pool:
                shared = held[example.key] & held[scored.key]
                if example.key != scored.key and shared and shared <= AUTARK_COLORING:
                    assert example.key not in excluded, (scored.key, example.key)
                    shown.append((scored.key, example.key))
        assert shown, "no two examples share only the coloring; this test would be vacuous"
        # The lines are the shared contract's, which the canvas writes them from.
        from utk_curio.backend.app.agents.domain import contracts

        written = {line for coloring in contracts.AUTK_STARTER_COLORING.values()
                   for line in _long_lines(json.dumps(coloring, indent=2))}
        assert written == AUTARK_COLORING

    def test_the_lines_a_loader_snippet_writes_whatever_the_dataset_give_nothing_away(self):
        """The Data Catalog's loader snippet writes the same lines for every
        dataset of a format past the one that names it (``loader_snippet``),
        such as a parquet dataset's try of gpd.read_parquet, then
        pd.read_parquet: an example whose node loads another dataset through
        the snippet shares nothing but those lines with an answer that loads
        one so, and is shown. One that holds the line naming the answer's
        dataset is left out. Before, every long line counted: an evaluation
        scored against 20 was shown no example that loads a parquet dataset
        so."""
        from utk_curio.backend.app.datasets.domain.catalog_item import loader_snippet

        scored = _pool()["20-storage-folder-of-csv-files"]
        named = [line for line in _code_lines(scored.spec) if "curio_data_path(" in line]
        assert len(named) == 1, named

        def example(key: str, code: str):
            spec = {"dataflow": {"nodes": [
                {"id": f"{key}-loader", "type": "curio.builtin/data-loading", "content": code},
            ], "edges": []}}
            entry = examples.IndexEntry(examples.USED, key, f"{key}.json", "loads a dataset")
            return examples.Example(key=key, entry=entry, spec=spec, words=frozenset(),
                                    node_types=frozenset(), dataset_ids=frozenset())

        another = example("another-parquet", loader_snippet("parquet", "elsewhere/other.parquet")["code"])
        same = example("the-same-dataset", named[0])
        assert _code_lines(another.spec) & _code_lines(scored.spec), "20 holds no line of the snippet; vacuous"
        excluded = examples.excluded_by(self._marked(scored.key), [another, same])
        assert another.key not in excluded
        assert same.key in excluded

    def test_every_fixture_id_names_its_example(self):
        from utk_curio.backend.app.agents.evaluation.fixtures import load_fixtures

        pool = list(_pool().values())
        named = 0
        for fixture in load_fixtures(validate=False):
            source = fixture.source_path.resolve()
            matches = [e for e in pool if e.is_named_by(fixture.fixture_id)]
            if source in {e.entry.path for e in pool}:
                assert [e.entry.path for e in matches] == [source], fixture.fixture_id
                named += 1
            else:
                assert matches == [], fixture.fixture_id
        assert named, "no fixture is tied to a Used example; this test would be vacuous"

    def test_attached_and_delegated_runs_in_an_evaluation_project_leave_it_out(self):
        line = _pool()[SIXTEEN].entry.line
        marked = self._marked(SIXTEEN)
        dfb = "agent.curio.dataflow-builder@1"
        assert line in examples.attached_block(dfb, self.PLAIN, {"kind": "canvas"}, IMAGES)
        assert line not in (examples.attached_block(dfb, marked, {"kind": "canvas"}, IMAGES) or "")
        nb, capability = "agent.curio.node-builder@1", "node.content.generate"
        assert line in examples.delegated_block(nb, capability, self.PLAIN, {"subtask": IMAGES})
        assert line not in (examples.delegated_block(nb, capability, marked, {"subtask": IMAGES}) or "")

    def test_the_live_tool_marks_the_project_it_creates(self):
        """The project a build starts in, as ``run_fixture`` posts it: Curio
        answers that post and nothing after it, so no agent is asked."""
        from utk_curio.backend.app.agents.evaluation import authorization
        from utk_curio.backend.app.agents.evaluation import live as live_mod
        from utk_curio.backend.app.agents.evaluation.fixtures import load_fixtures

        posted = []

        class _Client(live_mod.HttpClient):
            def json(self, path, *, method="GET", payload=None):
                posted.append((path, method, payload))
                if len(posted) > 1:
                    raise ConnectionError("Curio answers no more")
                return {"id": "p1"}

        run = live_mod.LiveRun(
            client=_Client(base_url="http://x", token="t"), templates={},
            report=live_mod.RunReport(run_id="r-1"),
        )
        fixture = next(f for f in load_fixtures(validate=False) if f.fixture_id == SIXTEEN)
        record = run.run_fixture(fixture, example={})
        assert "Curio answers no more" in record.error, record.error
        path, method, payload = posted[0]
        assert (path, method) == ("/api/projects", "POST")
        marker = authorization.marker_of(payload["spec"])
        assert (marker.run_id, marker.fixture_id) == ("r-1", SIXTEEN)
        # Example 32 draws its frames with PIL as 16 draws its pictures: its
        # line ``from PIL import Image, ImageDraw`` is a piece of 16's answer.
        assert examples.excluded_by(payload["spec"]) == {SIXTEEN, "32-sage-idot-rail-crossings"}


class TestADataflowIsNeverItsOwnExample:
    """A project made from a shipped dataflow keeps its node and edge ids, and
    an example that shares one is that dataflow, which a run in the project
    reads already: no run there is shown it, attached, delegated or through
    examples.read. A dataflow made from a shipped one used to be handed it
    back as a worked example, about 9,500 characters for example 26."""

    TWENTY_SIX = "26-several-inputs"

    def _made_from_it(self) -> dict:
        return json.loads(_pool()[self.TWENTY_SIX].entry.path.read_text(encoding="utf-8"))

    def test_an_example_that_shares_a_node_or_an_edge_id_with_the_dataflow_is_left_out(self):
        spec = self._made_from_it()
        own = examples._ids(spec)
        assert own, "example 26 has no ids; this test would be vacuous"
        excluded = examples.excluded_by(spec)
        assert self.TWENTY_SIX in excluded
        for example in _pool().values():
            assert (example.key in excluded) == bool(examples._ids(example.spec) & own), example.key
        assert examples.excluded_by(TestAnEvaluationNeverSeesItsExample.PLAIN) == set()

    def test_attached_and_delegated_runs_in_the_dataflow_leave_it_out(self):
        spec = self._made_from_it()
        task = spec["dataflow"]["task"]
        line = _pool()[self.TWENTY_SIX].entry.line
        plain = TestAnEvaluationNeverSeesItsExample.PLAIN
        dfb, nb, capability = "agent.curio.dataflow-builder@1", "agent.curio.node-builder@1", "node.content.generate"
        # Its own task chooses it, so a dataflow of other ids is shown it.
        assert line in (examples.attached_block(dfb, plain, {"kind": "canvas"}, task) or "")
        assert line in (examples.delegated_block(nb, capability, plain, {"subtask": task}) or "")
        assert line not in (examples.attached_block(dfb, spec, {"kind": "canvas"}, task) or "")
        assert line not in (examples.delegated_block(nb, capability, spec, {"subtask": task}) or "")

    def test_the_builder_cannot_read_it_by_its_key_there(self, tmp_curio):
        from utk_curio.backend.app.agents.application import tools
        from utk_curio.backend.app.agents.domain import agent_text
        from utk_curio.backend.app.projects import storage as projects_storage

        projects_storage.write_spec("4242", "p-made-from-26", self._made_from_it())
        status, text = tools.execute_read_tool(
            "examples.read", user_key="4242", project_id="p-made-from-26", target=None,
            params={"key": self.TWENTY_SIX},
        )
        assert (status, text) == ("error", agent_text.message("turn.example-excluded", key=repr(self.TWENTY_SIX)))
        status, text = tools.execute_read_tool(
            "examples.read", user_key="4242", project_id="p-made-from-26", target=None, params={},
        )
        assert status == "ok" and self.TWENTY_SIX not in [row["key"] for row in json.loads(text)["examples"]]


class TestWithoutTheExamplesFolder:
    def test_there_is_no_block_and_one_warning(self, monkeypatch, tmp_path, caplog):
        # An install whose shipped dataflows are missing.
        from utk_curio.backend.app.projects import shipped

        monkeypatch.setattr(shipped, "examples_dir", lambda: tmp_path / "missing")
        monkeypatch.setattr(examples, "_warned_missing", False)
        with caplog.at_level(logging.WARNING, logger=examples.log.name):
            assert examples.block_for(MILAN) is None
            assert examples.block_for(IMAGES) is None
        warnings = [r for r in caplog.records if "no worked examples" in r.getMessage()]
        assert len(warnings) == 1


class TestWhoTakesThem:
    def test_the_builders_and_workflow_suggest_take_them_and_no_one_else(self):
        taking = set()
        for m in builtin.list_builtin_manifests():
            coord = m.dir_name
            if builtin.gets_worked_examples(coord):
                taking.add((m.agent_id, None))
            for mode in (c for c in m.capabilities if c.instruction):
                if builtin.gets_worked_examples(coord, mode.id):
                    taking.add((m.agent_id, mode.id))
        assert taking == {
            ("agent.curio.dataflow-builder", None),
            ("agent.curio.node-builder", None),
            ("agent.curio.node-builder", "node.content.generate"),
            ("agent.curio.dataflow-reader", "workflow.suggest"),
        }
        # The Autark variant replaces the instruction of the same content
        # mode, so a run under it takes them too.
        nb = "agent.curio.node-builder@1"
        assert builtin.gets_worked_examples(nb, "node.content.generate")
        assert not builtin.gets_worked_examples("agent.test.someone-else@1")

    def test_a_manifest_holds_only_the_worked_examples_flag(self):
        """Whether a run takes worked examples is a flag in the agent's
        shipped manifest, the agent's and a mode's, never example text; and
        the flags are the takers above. The base entry beside the agents
        holds the pages they share and is no agent: its manifest holds no
        flag and no example text either."""
        from pathlib import Path

        agents = Path(__file__).resolve().parents[4] / "agents"
        # The agents as the roster lists them, so the base entry never counts as one.
        folders = sorted(agents / m.dir_name for m in builtin.list_builtin_manifests())
        assert len(folders) == 9, folders
        base = agents / "agent.curio.builtin@1"
        assert sorted(path.parent for path in agents.glob("*/manifest.json")) == sorted([*folders, base])
        raw = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
        assert raw["kind"] == "base"
        assert "worked" not in json.dumps(raw).lower(), base.name
        flagged = set()
        for folder in folders:
            raw = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            flags = {None: raw.pop("workedExamples", None)}
            for capability in raw["capabilities"]:
                flags[capability["id"]] = capability.pop("workedExamples", None)
            for capability, flag in flags.items():
                assert flag is None or isinstance(flag, bool), (folder.name, capability, flag)
            flagged |= {(raw["id"], capability) for capability, flag in flags.items() if flag}
            assert "worked" not in json.dumps(raw).lower(), folder.name
        assert flagged == {
            ("agent.curio.dataflow-builder", None),
            ("agent.curio.node-builder", None),
            ("agent.curio.node-builder", "node.content.generate"),
            ("agent.curio.dataflow-reader", "workflow.suggest"),
        }


class TestTheBuilderReadsAnyExample:
    """examples.read in a scripted Dataflow Builder run: the list, one example
    by key, and an evaluation project's own example refused."""

    @staticmethod
    def _read_tail(**params) -> str:
        return "```curio.v1\n" + json.dumps({"toolRequest": {"tool": "examples.read", "params": params}}) + "\n```"

    @staticmethod
    def _results(messages) -> list[tuple[str, str]]:
        """``(status, text)`` of each examples.read result, in order. The loop
        extends one message list, so the last call's holds every result."""
        prefix = "[tool result] examples.read: "
        out = []
        for message in messages:
            content = message.get("content") or ""
            if message.get("role") == "user" and content.startswith(prefix):
                status, _, text = content[len(prefix):].partition("\n")
                out.append((status, text.split("\nNo further")[0]))
        return out

    def test_the_builder_lists_the_examples_and_reads_one(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        helper = TestDataflowPlanMint()
        user, token = user_and_token
        att_id, calls = helper._setup(
            client, user, token, alice_project, monkeypatch,
            replies=[self._read_tail(), self._read_tail(key=SIXTEEN), "Read two."],
        )
        r = helper._run(client, token, alice_project, att_id, message=IMAGES)
        assert r.status_code == 200, r.get_data(as_text=True)
        # The grant reaches the run: the tail's tool list offers it.
        assert "- examples.read: " in calls[0][0]["content"]
        (listed_status, listed), (read_status, read) = self._results(calls[-1])
        assert listed_status == "ok" and read_status == "ok"
        assert [row["key"] for row in json.loads(listed)["examples"]] == list(_pool())
        assert read == examples.shown(_pool()[SIXTEEN])

    def test_an_evaluation_project_never_reads_its_own_example(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        from utk_curio.backend.app.agents.evaluation import authorization
        from utk_curio.backend.app.projects import storage as projects_storage

        helper = TestDataflowPlanMint()
        user, token = user_and_token
        att_id, calls = helper._setup(
            client, user, token, alice_project, monkeypatch,
            replies=[self._read_tail(key=NINE), self._read_tail(), "Planned without it."],
        )
        key = _user_dir_key(user)
        spec = projects_storage.read_spec(key, alice_project)
        projects_storage.write_spec(
            key, alice_project, authorization.mark_spec(spec, authorization.new_marker("run-1", NINE)),
        )
        r = helper._run(client, token, alice_project, att_id, message=MILAN)
        assert r.status_code == 200, r.get_data(as_text=True)
        (refused_status, refused), (listed_status, listed) = self._results(calls[-1])
        nine = _pool()[NINE].entry
        assert refused_status == "error" and "call examples.read with no key" in refused
        assert nine.title not in refused and nine.text not in refused
        assert listed_status == "ok"
        assert NINE not in [row["key"] for row in json.loads(listed)["examples"]]
        # The per-run block leaves it out by the same rule.
        assert nine.line not in calls[0][0]["content"]


class TestTheBlockReachesRuns:
    def test_an_attached_run_carries_it_in_its_runtime_slot(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        helper = TestDataflowPlanMint()
        user, token = user_and_token
        att_id, calls = helper._setup(client, user, token, alice_project, monkeypatch, replies=["noted"])
        r = helper._run(client, token, alice_project, att_id, message=IMAGES)
        assert r.status_code == 200, r.get_data(as_text=True)
        system = calls[0][0]
        runtime = [s["text"] for s in system["slots"] if s["kind"] == "runtime"]
        block = next((text for text in runtime if text.startswith(examples.heading())), None)
        assert block is not None, [text[:60] for text in runtime]
        assert "Simple View: tables and images: " in block
        assert block in system["content"]
        # The cached preamble stays fixed: the block is never in it.
        assert system["slots"][0]["kind"] == "preamble"
        assert examples.heading() not in system["slots"][0]["text"]

    def test_an_agent_that_does_not_take_them_gets_none(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        helper = TestDataflowPlanMint()
        user, token = user_and_token
        att_id, calls = helper._setup(
            client, user, token, alice_project, monkeypatch,
            replies=["chatting"], coord="agent.curio.researcher@1",
        )
        helper._run(client, token, alice_project, att_id, message=IMAGES)
        assert examples.heading() not in calls[0][0]["content"]

    def _delegate(self, client, token, user, monkeypatch, coord, capability, inputs) -> dict:
        from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig

        pid = client.post("/api/projects", json={
            "name": "p", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": [],
        }, headers=_auth(token)).get_json()["id"]
        calls = []

        def _fake_run(config, messages, **kwargs):
            calls.append(messages)
            return "{}"

        monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _fake_run)
        status, _text, _record = delegation.run_delegate(
            _user_dir_key(user), pid, coord, capability, inputs,
            ProviderConfig(api_key="k", api_type="openai_compatible", base_url="http://x", model="m"),
            parent_execution_id="parent", parent_coord="agent.curio.dataflow-builder@1", attachment_id=None,
        )
        assert status == "ok"
        (messages,) = calls
        return messages[0]

    def test_a_delegated_run_carries_it_after_its_configuration(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        system = self._delegate(client, token, user, monkeypatch, "agent.curio.node-builder@1",
                                "node.content.generate", {"subtask": IMAGES})
        kinds = [slot["kind"] for slot in system["slots"]]
        assert kinds[-1] == "runtime" and "tool-protocol" not in kinds
        assert system["slots"][-1]["text"].startswith(examples.heading())
        assert "Simple View: tables and images: " in system["content"]

    def test_a_delegated_mode_takes_them_only_when_it_opts_in(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        reader = "agent.curio.dataflow-reader@1"
        suggest = self._delegate(client, token, user, monkeypatch, reader, "workflow.suggest",
                                 {"workflowGoal": IMAGES})
        explain = self._delegate(client, token, user, monkeypatch, reader, "dataflow.explain",
                                 {"workflowGoal": IMAGES})
        assert examples.heading() in suggest["content"]
        assert examples.heading() not in explain["content"]
        assert "runtime" not in [slot["kind"] for slot in explain["slots"]]
