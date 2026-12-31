"""dev/121 — reconstruction through the production path, deterministically.

Every test here drives the REAL Dataflow Builder: the real plan mint, the real
review card, the real apply, the real background Solve with its waves,
grounding gate and per-wave persist, and the real spec on disk. Only two things
are replaced, and both are replaced the way every agent test replaces them: the
provider (scripted) and the sandbox (faked). Package installs keep the real
service and stub only pip's subprocess. The weights a model package's ``fetch``
names, which a node's first run downloads and no test may, are a stand-in
planted where Curio reads them, as example 31's e2e plants its tiny SAM 3.

The suite's job is to prove the harness measures the MODEL. If an oracle -- a
scripted answer built from the expected graph -- can drive this path to a
perfect score for every construct the contract can express, then a later
failure is a fact about the model. And where the oracle cannot express the
expected graph it says which capability is missing, so the gap is reported and
the expectation stands.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.evaluation import attempt as attempt_mod
from utk_curio.backend.app.agents.evaluation import oracle
from utk_curio.backend.app.agents.evaluation.canonical import canonical_graph_from_spec
from utk_curio.backend.app.agents.evaluation.fixtures import (
    FIXTURE_ROOT,
    fixture_paths,
    load_fixture,
)
from utk_curio.backend.tests.test_agents._reconstruction_driver import (
    DATASET_FINDER_COORD,
    PLAN_LANDED,
    RESEARCHER_COORD,
    InProcessDriver,
    oracle_attempt,
    oracle_responder,
)
from utk_curio.backend.tests.test_agents.test_reconstruction_canonical import TEMPLATES

FIXTURES = [load_fixture(p) for p in fixture_paths()]
IDS = [f.fixture_id for f in FIXTURES]

ONE = load_fixture(FIXTURE_ROOT / "01-vega-lite-chained-transforms.prompt.json")
STREETVISION = load_fixture(FIXTURE_ROOT / "10-street-vision-cv-analysis.prompt.json")


def _by_id(fixture_id: str):
    """One fixture by id.

    By id and not by position in ``FIXTURES``: that list is a sorted glob, so
    adding an example silently repoints every index after it at a different
    fixture, and the test goes on passing (or failing) about something nobody
    chose.
    """
    return next(f for f in FIXTURES if f.fixture_id == fixture_id)


def _example(fixture):
    return json.loads(fixture.source_path.read_text(encoding="utf-8"))


def _driver(client, user_and_token, monkeypatch):
    user, token = user_and_token
    return InProcessDriver(client, user, token, monkeypatch)


#: What a Researcher or a Dataset Finder answers once the install it proposed
#: is back, waiting for review: a turn ends on its answer.
PROPOSED = "I proposed it for your review: apply it to add it to the dataflow."


def _after(tool: str, messages) -> bool:
    """Whether the request *messages* ends with the result of a *tool* call,
    which the model then answers, as a model reads its request."""
    last = list(messages)[-1:] or [{}]
    return str(last[0].get("content") or "").startswith(f"[tool result] {tool}: ")


def _ended_by(driver) -> str | None:
    """What ended the driver's attachment's last turn (its record's ``endedBy``)."""
    return (driver.session_turns()[-1].get("execution") or {}).get("endedBy")


class TestReachability:
    """Section 3.5 of the memo: for everything the contract can express, the
    production path reaches a perfect score; for the rest, a named gap."""

    @pytest.mark.parametrize("fixture", FIXTURES, ids=IDS)
    def test_reachable_or_named_gap(
        self, client, user_and_token, tmp_curio, monkeypatch, fixture
    ):
        driver = _driver(client, user_and_token, monkeypatch)
        # A plan names the datasets its loaders read: a loader reading one
        # the attempt does not install asks its Dataset Finder first
        # otherwise, which the oracle answers with no card, and is then built
        # only from a dataset tied to it.
        result = oracle_attempt(
            fixture, driver, templates=TEMPLATES, example=_example(fixture), name_uninstalled_reads=True,
        )
        if result.unrepresentable:
            assert result.unrepresentable in fixture.needs, (
                f"{fixture.fixture_id}: the oracle hit an UNDECLARED capability gap "
                f"({result.unrepresentable}); the fixture must declare it in "
                f"capability.needs, not the harness discover it"
            )
            return
        score = result.score
        assert score.total == pytest.approx(1.0), (
            f"{fixture.fixture_id}: an oracle answer scored {score.total:.3f} "
            f"{score.categories} — {json.dumps(result.scored.as_dict())[:900]}"
        )
        assert score.categories == ("pass",), result.scored.as_dict()
        assert result.scored.comparison.exact

    def test_a_planned_map_edits_node_names_the_edits_its_example_holds(self):
        """Solve makes edits in an empty Map Editor node only when its goal
        names them, and a planned node's goal is its intent, so the oracle's
        plan names the edits each example Map Editor node holds, as the
        map-edits skill asks a planner to. Without that, the
        reachability above would rebuild such a node as its call with no
        edits and still find content there."""
        from utk_curio.backend.app.agents.domain import map_edits
        from utk_curio.backend.app.agents.domain.content import _PLAN_INTENT_MAX_CHARS

        named = []
        for fixture in FIXTURES:
            example = _example(fixture)
            origins = list(canonical_graph_from_spec(example, templates=TEMPLATES).origins)
            inner = example.get("dataflow") if isinstance(example.get("dataflow"), dict) else example
            raw = inner.get("nodes") or []
            holding = [
                str(node.get("ref"))
                for index, node in enumerate(fixture.expected.get("nodes") or [])
                if index < len(origins) and origins[index] < len(raw)
                and map_edits.is_map_edits(None, None, raw[origins[index]].get("type"))
                and not map_edits.holds_no_edits(raw[origins[index]].get("content"))
            ]
            if not holding:
                continue
            goals = oracle.edit_goals_for(fixture.expected, example=example, origins=origins)
            plan = oracle.plan_for(fixture.expected, intents=fixture.intents, edit_goals=goals)
            intents = {node["ref"]: node["intent"] for node in plan.nodes}
            for ref in holding:
                named.append((fixture.fixture_id, ref))
                assert map_edits.goal_names_edits(intents[ref]), (fixture.fixture_id, ref, intents[ref])
                assert len(intents[ref]) <= _PLAN_INTENT_MAX_CHARS, (fixture.fixture_id, ref, len(intents[ref]))
        assert len(named) >= 4, named

    def test_the_interaction_edge_gap_is_closed_and_nothing_is_refused_now(self):
        """dev/125 (dev/121 F2) — the gap that named this branch is gone.

        Until dev/112's ``edges[].kind`` reached ``imp/agentcatalog``, these
        eight fixtures were the ones the oracle could not serialize, and this
        test pinned that set. It now pins the closure instead: every fixture,
        including all eight, is representable, and NONE of their ``expected``
        graphs was edited to get there -- they still declare the interaction
        edges, and the eight still declare the need, which is the record of
        what this branch once could not do.
        """
        declared = {f.fixture_id for f in FIXTURES if "interaction-edge" in f.needs}
        assert len(declared) == 8, "the eight fixtures keep their declaration"
        for fixture in FIXTURES:
            oracle.plan_for(fixture.expected, intents=fixture.intents)
        assert any(
            str(edge.get("kind")) == "interaction"
            for fixture in FIXTURES
            for edge in fixture.expected.get("edges") or []
        ), "the expected graphs still carry interaction edges — nothing was weakened"

    def test_an_unexpressible_kind_is_still_named_rather_than_scored(self):
        """The gap MACHINERY outlives the gap it was built for.

        dev/121's rule is that a construct the contract cannot express is a
        NAMED capability gap, never a lowered expectation. With the interaction
        gap closed there is no live example of that, so the mechanism is pinned
        against a synthetic kind — otherwise the next unexpressible construct
        would be discovered prompt by prompt, which is the thing the harness
        exists to prevent.
        """
        expected = {
            "nodes": [
                {"ref": "a", "type": "curio.builtin/data-loading", "role": "loader"},
                {"ref": "b", "type": "curio.builtin/vis-vega", "role": "visualization"},
            ],
            "edges": [{"from": "a", "to": "b", "kind": "telepathy"}],
        }
        with pytest.raises(oracle.Unrepresentable) as caught:
            oracle.plan_for(expected, intents=[])
        assert caught.value.need == "telepathy-edge"
        # The message names what the grammar CAN carry, so a fixture author
        # reads the answer out of the failure.
        assert "data" in caught.value.detail and "interaction" in caught.value.detail

    def test_the_widgets_gap_is_closed_and_no_fixture_needs_it(self):
        """#662: the gap that #670 named is gone. A planned node declares its
        widgets (``metadata.widgets``), so the examples with widgets are no
        longer reported as a gap: they reach a perfect score in
        ``test_reachable_or_named_gap`` like every other fixture. This pins
        the closure: no fixture declares the need, the fixture schema no
        longer knows it, the oracle has no refusal for it, and the plan it
        writes for each example with widgets declares them on the right node."""
        from utk_curio.backend.app.agents.evaluation.fixtures import FIXTURE_SCHEMA_PATH

        assert not any("widgets" in f.needs for f in FIXTURES)
        schema = json.loads(FIXTURE_SCHEMA_PATH.read_text(encoding="utf-8"))
        assert "widgets" not in json.dumps(schema["properties"]["capability"]["properties"]["needs"])
        assert not hasattr(oracle, "require_writable_widgets")
        assert not hasattr(oracle, "WIDGETS_NEED")
        with_widgets = [
            f for f in FIXTURES
            if any((n.get("metadata") or {}).get("widgets") for n in _example(f)["dataflow"]["nodes"])
        ]
        assert {f.fixture_id for f in with_widgets} == {
            "widget", "scenarios", "quad-cities-flood-vulnerability", "06-back-bay-road-sunlight",
            # The settings of their Shade nodes, and the WGSL pass that reads a slider.
            "07-autark-gpu-shader", "38-autark-solstice-sun-two-cities", "autark-grammar-wgsl-widget",
            "chicago-loop-shadow-towers", "24-scout-shadow-model-chicago-loop", "chicago-rain-wind-routing", "lower-manhattan-park-shade",
            "scenario-comparison-charts", "crown-heights-1550-bedford-shadow", "filter-rows-with-widgets",
            # Each Spatial Join's Operation and Output, and 10's Image
            # Segmentation's classes.
            "10-street-vision-cv-analysis", "15-vega-lite-spec-forms-and-catalogs", "25-spatial-join-operations",
            # Its Settings node's widgets, and its Spatial Join's.
            "32-sage-idot-rail-crossings",
            # The settings of Media's, SAM 3's and Weather's nodes.
            "09-heterogeneous-data-linked-views", "21-storage-photos-and-videos", "22-storage-audio-recordings",
            "31-sideseeing-objects-along-a-walk", "33-sideseeing-frames-segments-blocks",
            # Its Python node's Minimum height, its dashboard's control.
            "40-loop-tallest-buildings-linked-views",
            # Extract Sidewalks' windows, the walk's two places and the
            # export's file name and part.
            "41-tile2net-south-loop-sidewalks",
            # Extract Sidewalks' windows, Screen Tiles' seed and tiles left
            # out, and the export's file name and part.
            "42-west-loop-sidewalk-review",
            # The extract and its box, the passes and the seed of the training,
            # what each view shows, and the settings of the search.
            "43-view-field-lower-manhattan",
            # The same extract, how far around the tower to look, and what its
            # map shows.
            "44-views-a-tower-takes",
            # Where Sample Views looks from, and the export's file name and part.
            "views-of-a-city",
            # A CSV of one's own, the weights, what the maps show, how far is near,
            # the neighborhood, the landmark, the cameras and the blocks of each tower;
            # and, where its streets are made, how they are cut.
            "46-manhattan-new-towers", "streets-and-their-sky",
            # The days and the hours, what each Shade node measures and how, the
            # blocks of a tower, what the maps show, the scenarios to compare and
            # the weight of each month.
            "47-central-park-tower-shadows",
            # The time, the place asked about in each city, and the settings of
            # Activity Pulses' nodes and of the chart of beats.
            "48-urban-pulse-city-rhythms",
            # The two variables, what is measured and from which limit on, the time
            # and each map's scheme, most of them menus that another node fills,
            # and the scales and the colors of its maps and charts.
            "49-x-weather-heavy-rain",
            # Which trips and which place, some of them menus that the data fills, the
            # columns that Match Trips reads, what each view shows, and the export's file.
            "51-taxivis-new-york-trips",
            # What the maps and the charts show, the rule that links lots, the
            # filters, what two charts plot, a block's rank and a lot's age.
            "52-downtown-brooklyn-lots",
            # The extract and its box, how far around the park to look, the day
            # and the hours, and what each Shade node measures and how.
            "54-lunchtime-sun",
        }
        for fixture in with_widgets:
            example = _example(fixture)
            origins = canonical_graph_from_spec(example, templates=TEMPLATES).origins
            declared = oracle.widgets_for(fixture.expected, example=example, origins=origins)
            plan = oracle.plan_for(fixture.expected, intents=fixture.intents, widgets=declared)
            planned = {n["ref"]: n.get("widgets") for n in plan.nodes if n.get("widgets")}
            nodes = example["dataflow"]["nodes"]
            assert planned and planned == {
                node["ref"]: nodes[origin]["metadata"]["widgets"]
                for node, origin in zip(fixture.expected["nodes"], origins)
                if (nodes[origin].get("metadata") or {}).get("widgets")
            }, fixture.fixture_id


class TestTheModelSeesOnlyThePrompt:
    """The fixture is an answer key. If any of it travelled, the score would
    measure transcription."""

    # One curated chart example, one with a Data Pool, one legacy grammar
    # dataflow — the three shapes the planning turn is built differently for.
    @pytest.mark.parametrize(
        "fixture",
        [ONE, _by_id("02-vega-lite-spatial-density"), _by_id("autk-map")],
        ids=lambda f: f.fixture_id,
    )
    def test_the_planning_turn_carries_no_part_of_the_answer(
        self, client, user_and_token, tmp_curio, monkeypatch, fixture
    ):
        driver = _driver(client, user_and_token, monkeypatch)
        oracle_attempt(fixture, driver, templates=TEMPLATES, example=_example(fixture))
        # The turn that produced the plan: everything the model had to work
        # with before it answered.
        planning_turn = json.dumps(driver.calls[0])
        example = _example(fixture)
        dataflow = example["dataflow"]
        for node in dataflow["nodes"]:
            assert node["id"] not in planning_turn
            content = node.get("content") or ""
            for line in content.splitlines():
                stripped = line.strip()
                if len(stripped) >= 25:
                    assert stripped not in planning_turn, stripped[:60]
        for edge in dataflow["edges"]:
            assert edge["id"] not in planning_turn
        assert json.dumps(fixture.expected["edges"]) not in planning_turn
        assert "expected" not in json.loads(planning_turn)[-1]["content"]

    def test_the_prompt_itself_did_reach_the_model(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The negative tests above would also pass if nothing was sent."""
        driver = _driver(client, user_and_token, monkeypatch)
        oracle_attempt(ONE, driver, templates=TEMPLATES, example=_example(ONE))
        assert ONE.prompt in json.dumps(driver.calls[0])


def _loader_ref(payload) -> str:
    """Example 01's one Data Loading node, the head of its flow. The plan's
    nodes come in the canonical order, which sorts its Python Computation
    nodes first, so the loader is found by its type."""
    (ref,) = [n["ref"] for n in payload["nodes"] if n["nodeType"].endswith("data-loading")]
    return ref


class TestMutationsFailForTheRightReason:
    """A harness that cannot fail is not a harness. Each mutation is a wrong
    answer of a different kind, and each must land in its own category."""

    def _mutated_attempt(self, client, user_and_token, monkeypatch, mutate):
        fixture = ONE
        example = _example(fixture)
        driver = _driver(client, user_and_token, monkeypatch)
        expected_graph = canonical_graph_from_spec(example, templates=TEMPLATES)
        plan = oracle.plan_for(fixture.expected, intents=fixture.intents)
        payload = {
            "goal": plan.goal,
            "nodes": [dict(n) for n in plan.nodes],
            "edges": [dict(e) for e in plan.edges],
        }
        contents = oracle.content_replies(
            fixture.expected, example=example, origins=expected_graph.origins,
            only_executable=False,
        )
        mutate(payload, contents)
        reply = "Plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": payload}) + "\n```"
        result = oracle_attempt(
            fixture, driver, templates=TEMPLATES, example=example,
            responder=oracle_responder(reply, contents),
        )
        return result

    def test_a_dropped_node_fails_as_a_missing_node(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        def mutate(payload, contents):
            dropped = payload["nodes"].pop()["ref"]
            payload["edges"] = [
                e for e in payload["edges"]
                if e["from"] != dropped and e["to"] != dropped
            ]

        result = self._mutated_attempt(client, user_and_token, monkeypatch, mutate)
        assert "missing-node" in result.score.categories
        assert result.score.total < 1.0

    def test_a_rewired_edge_fails_as_topology_with_the_templates_intact(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """A VALID graph of the right nodes, wired wrong: the second
        aggregation reads the loader directly instead of the shared cleanup.
        (An invalid rewiring -- an edge into a Data Loading node, which
        declares no input -- is refused by the runtime's own plan validation
        and is the next test.)"""
        def mutate(payload, contents):
            loader = _loader_ref(payload)
            # The shared cleanup: the one node the loader feeds.
            (cleanup,) = {edge["to"] for edge in payload["edges"] if edge["from"] == loader}
            for edge in payload["edges"]:
                if edge["from"] == cleanup:
                    edge["from"] = loader
                    break
            else:
                raise AssertionError("example 01's cleanup feeds no aggregation")

        result = self._mutated_attempt(client, user_and_token, monkeypatch, mutate)
        assert "topology" in result.score.categories, result.scored.as_dict()
        assert result.scored.score.dimension("templates").value == 1.0
        assert result.scored.score.dimension("topology").value < 1.0

    def test_an_edge_the_contract_forbids_is_refused_by_the_runtime(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """An edge from a node the Data Loading node feeds back into it closes
        a cycle the contract forbids, so the plan never mints: the runtime
        corrects the model instead. The harness records a refusal, which is a
        different finding from a badly-built graph and must not be reported as
        one."""
        def mutate(payload, contents):
            loader = _loader_ref(payload)
            # The last edge that does not leave the loader: its source lies below it.
            (edge, *_) = [e for e in reversed(payload["edges"]) if e["from"] != loader]
            edge["to"] = loader

        result = self._mutated_attempt(client, user_and_token, monkeypatch, mutate)
        assert result.turn.refused
        assert "refused" in result.score.categories
        assert not attempt_mod.spec_nodes(result.spec)

    def test_a_wrong_template_fails_as_both_missing_and_extra(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        # Data Loading takes any input and hands on any output, as Python
        # Computation does, so the plan still mints with one in its place.
        def mutate(payload, contents):
            for node in payload["nodes"]:
                if node["nodeType"].endswith("python-computation"):
                    node["nodeType"] = "curio.builtin/data-loading"
                    break
            else:
                raise AssertionError("example 01's plan holds no Python Computation node")

        result = self._mutated_attempt(client, user_and_token, monkeypatch, mutate)
        assert "missing-node" in result.score.categories
        assert "extra-node" in result.score.categories

    def test_an_extra_node_nobody_asked_for_is_reported(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        def mutate(payload, contents):
            payload["nodes"].append({
                "ref": "spare", "nodeType": "curio.builtin/python-computation",
                "title": "Spare", "intent": "an extra step nobody asked for",
            })
            payload["edges"].append({"from": payload["nodes"][0]["ref"], "to": "spare"})
            contents["spare"] = "return 1"

        result = self._mutated_attempt(client, user_and_token, monkeypatch, mutate)
        assert "extra-node" in result.score.categories

    def test_a_fabricated_dataset_id_never_reaches_the_spec(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The grounding gate (``DEC-072``) refuses an invented catalog id
        before the code can run, so the fabricated resource never lands and the
        harness reports what actually happened: the node was not filled and its
        dependents were blocked. Fabrication scoring is still the right rule --
        it is unit-tested against a spec that carries one -- but through the
        real pipeline the runtime gets there first, which is the better
        outcome and worth pinning."""
        def mutate(payload, contents):
            loader = _loader_ref(payload)
            contents[loader] = (
                'import pandas as pd\n'
                'p = curio_data_path("data.invented.nowhere")\n'
                'return pd.read_csv(p)'
            )

        result = self._mutated_attempt(client, user_and_token, monkeypatch, mutate)
        assert result.score.total < 1.0
        assert "execution-failed" in result.score.categories
        assert "content-missing" in result.score.categories
        assert not result.scored.comparison.fabricated
        loader_nodes = [
            node for node in attempt_mod.spec_nodes(result.spec)
            if node.get("type") == "curio.builtin/data-loading"
        ]
        assert loader_nodes and not (loader_nodes[0].get("content") or "").strip()
        refusals = [
            attempt
            for outcome in result.solve.results.values()
            for attempt in (outcome.get("attempts") or [])
            if attempt.get("kind") == "ungrounded-source"
        ]
        assert refusals, result.solve.results
        assert "data.invented.nowhere" in json.dumps(refusals)

    def test_an_invented_template_is_refused_at_mint_and_nothing_is_built(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The runtime's own gate fires first: a plan naming a template that
        does not exist never becomes a proposal (dev/93). The harness records
        a refusal rather than a fabricated graph -- both are failures, and the
        report must not confuse them."""
        def mutate(payload, contents):
            loader = _loader_ref(payload)
            (node,) = [n for n in payload["nodes"] if n["ref"] == loader]
            node["nodeType"] = "someone.invented/magic-loader"

        result = self._mutated_attempt(client, user_and_token, monkeypatch, mutate)
        assert result.turn.refused
        assert "refused" in result.score.categories
        assert "missing-node" in result.score.categories
        assert not attempt_mod.spec_nodes(result.spec)

    def test_reordering_a_correct_plan_still_scores_one(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The benign mutation. Same graph, different order, different titles."""
        def mutate(payload, contents):
            payload["nodes"].reverse()
            payload["edges"].reverse()
            for index, node in enumerate(payload["nodes"]):
                node["title"] = f"Step {index + 1}"

        result = self._mutated_attempt(client, user_and_token, monkeypatch, mutate)
        assert result.score.total == pytest.approx(1.0), result.scored.as_dict()


class TestProvisionedMode:
    """Mode 1 of the brief: install the declared datasets and packages through
    the existing services, then check the palettes can see them."""

    def test_declared_datasets_install_and_show_as_installed(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        driver = _driver(client, user_and_token, monkeypatch)
        result = oracle_attempt(ONE, driver, templates=TEMPLATES, example=_example(ONE))
        installed = driver.installed_dataset_ids()
        for dataset_id in ONE.required["datasets"]:
            assert dataset_id in installed, (
                f"{dataset_id} was installed but the catalog listing the dataset "
                "palette reads does not mark it installed"
            )
        # And the dataflow's own refs -- the dependency source of truth (dev/81).
        refs = result.spec["dataflow"].get("datasets") or []
        assert {r["datasetId"] for r in refs} == set(ONE.required["datasets"])

    def test_a_declared_packages_templates_reach_the_roster_the_palette_reads(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        driver = _driver(client, user_and_token, monkeypatch)
        oracle_attempt(
            STREETVISION, driver, templates=TEMPLATES, example=_example(STREETVISION)
        )
        roster = driver.roster_ids()
        for node in STREETVISION.expected["nodes"]:
            assert node["type"] in roster, (
                f"{node['type']} is in the expected graph but not in the roster the "
                "package palette and the plan mint both read"
            )
        # The lockfile is the authority (dev/101), and the install wrote it.
        from utk_curio.backend.app.packages.domain.spec_packages import project_packages

        assert "model.curio.ddrnet23-slim@1" in set(
            project_packages(driver.read_spec()) or ()
        ) | set(STREETVISION.required["packages"])

    def test_the_reconstruction_lands_in_the_persisted_spec_and_survives_a_reread(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        driver = _driver(client, user_and_token, monkeypatch)
        result = oracle_attempt(ONE, driver, templates=TEMPLATES, example=_example(ONE))
        again = driver.read_spec()
        assert again == result.spec
        nodes = attempt_mod.spec_nodes(again)
        assert len(nodes) == len(ONE.expected["nodes"])
        assert all((node.get("content") or "").strip() for node in nodes), (
            "every node came back with content: the plan placed them and Solve "
            "filled them, per wave, on disk"
        )


class TestResolutionModePackageTemplates:
    """Mode 2 of the brief, route one: the template itself lives in a package
    the project has not enlisted. The plan cannot even name it."""

    def test_an_unenlisted_template_is_refused_and_the_correction_names_it(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        driver = _driver(client, user_and_token, monkeypatch)
        result = oracle_attempt(
            STREETVISION, driver, templates=TEMPLATES, example=_example(STREETVISION),
            provision_packages=False,
            account_only_packages=["model.curio.ddrnet23-slim@1"],
        )
        assert result.turn.refused, "a plan naming an unenlisted template must not mint"
        assert "model.curio.ddrnet23-slim/image-segmentation" not in driver.roster_ids()
        # The runtime's correction round is what the model actually gets told.
        correction = str(driver.calls[-1][-1]["content"])
        assert "[plan validation]" in correction
        assert "Available node templates" in correction
        # And the package IS installed for this account -- the state that makes
        # the reuse ladder's ENLIST rung the right move (dev/93).
        from utk_curio.backend.app.packages.application.templates import installed_templates_not_in_project

        not_enlisted = {
            row["id"]
            for row in installed_templates_not_in_project(
                driver.user_key, driver.project_id
            )
        }
        assert "model.curio.ddrnet23-slim/image-segmentation" in not_enlisted

    def test_the_reviewed_enlist_resolves_it_and_authors_no_package(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The middle rung of dev/93's reuse ladder: ENLIST, never AUTHOR."""
        fixture = STREETVISION
        example = _example(fixture)
        driver = _driver(client, user_and_token, monkeypatch)
        driver.use_scripted_provider()
        driver.stub_pip()
        driver.create_project()
        driver.install_and_attach()
        driver.install_datasets(fixture.required["datasets"])
        driver.install_packages_to_account_only(["model.curio.ddrnet23-slim@1"])
        researcher = driver.install_and_attach_second(RESEARCHER_COORD)

        expected_graph = canonical_graph_from_spec(example, templates=TEMPLATES)
        plan = oracle.plan_for(fixture.expected, intents=fixture.intents)
        contents = oracle.content_replies(
            fixture.expected, example=example, origins=expected_graph.origins,
            only_executable=False,
        )
        enlist = (
            "That package is installed but not enlisted here.\n```curio.v1\n"
            + json.dumps({
                "toolRequest": {
                    "tool": "package.install",
                    "params": {
                        "dirName": "model.curio.ddrnet23-slim@1",
                        "reason": "its image segmentation template",
                    },
                }
            })
            + "\n```"
        )
        base = oracle_responder(plan.as_reply(), contents)
        # Two agents answer in this test, so the script is keyed on the PHASE
        # the test is in rather than on a call index: applying the install is
        # what moves it on, the way a person's next message would.
        phase = {"name": "enlist"}

        def responder(messages, index):
            if driver.delegate_inputs(messages).get("intent"):
                return base(messages, 1)          # a per-node content request
            if phase["name"] == "enlist":
                # The install, then, once its proposal is back, the answer.
                return PROPOSED if _after("package.install", messages) else enlist
            # The plan, then, once its result is back, the answer.
            return PLAN_LANDED if _after("dataflow.plan.write", messages) else plan.as_reply()

        driver.script(responder)
        driver.fake_sandbox()

        # The enlist happens where the lane lives: the Researcher holds
        # package.install, the Dataflow Builder does not (builtin.py).
        dfb = driver.with_attachment(researcher)
        first = driver.run_turn(
            "the image segmentation template is installed on my account but not in this project"
        )
        assert (_ended_by(driver), first.reply) == ("answer", f"That package is installed but not enlisted here.\n\n{PROPOSED}")
        install = first.proposal_of("package.install")
        assert install, [p.get("tool") for p in first.proposals]
        assert [p.get("tool") for p in first.proposals] == ["package.install"]
        assert not first.proposal_of("package.draft.apply"), (
            "a template that already exists is never a reason to author a package"
        )
        applied = driver.apply(install)
        assert applied.get("status") == "applied", applied
        assert applied.get("requiresRegistryRefresh") is True, (
            "a lockfile-changing apply must tell the frontend to refresh its "
            "registries (dev/105)"
        )
        # The enlist put the package's template on the roster. Named rather
        # than counted: the point is that THIS one arrived.
        roster = driver.roster_ids()
        assert "model.curio.ddrnet23-slim/image-segmentation" in roster

        phase["name"] = "plan"
        driver.with_attachment(dfb)
        calls_before = len(driver.calls)
        second = driver.run_turn("go ahead with the plan")
        # The plan landed with the reply, as the agent's change; its result
        # went back to the model, as a native call's does, and the turn ended
        # on the model's next reply, its answer.
        assert second.plan_change, second.reply[:200]
        turn_calls = driver.calls[calls_before:]
        assert len(turn_calls) == 2, [str(call[-1].get("content"))[:80] for call in turn_calls]
        landed = str(turn_calls[1][-1]["content"])
        assert landed.startswith("[tool result] dataflow.plan.write: applied\n"), landed[:200]
        assert (_ended_by(driver), second.reply) == ("answer", f"Here is the plan.\n\n{PLAN_LANDED}")
        driver.solve()
        spec = driver.read_spec()
        built = {
            node.get("type") for node in attempt_mod.spec_nodes(spec)
        }
        assert "model.curio.ddrnet23-slim/image-segmentation" in built
        assert "package.draft.apply" not in driver.applied

    def test_example_09s_steps_are_the_weather_packages_templates(self):
        """Example 09 declares ``curio.weather@1`` for its templates: its
        index and its zonal mean are the Weather package's nodes, so its
        fixture takes this route, not the libraries' one. The package's manifest still owns the
        libraries its modules import."""
        from pathlib import Path

        manifest = json.loads(
            (
                Path(__file__).resolve().parents[4] / "packages/curio.weather@1/manifest.json"
            ).read_text(encoding="utf-8")
        )
        assert set(manifest["dependencies"]["python"]) >= {
            "pythermalcomfort", "rasterstats"
        }
        fixture = load_fixture(
            FIXTURE_ROOT / "09-heterogeneous-data-linked-views.prompt.json"
        )
        assert fixture.required["packages"] == ["curio.weather@1"]
        assert "package-enlist:templates" in fixture.needs
        assert "package-enlist:dependencies" not in fixture.needs
        assert sorted(
            node["type"] for node in fixture.expected["nodes"]
            if not node["type"].startswith("curio.builtin/")
        ) == [
            "curio.weather/utci-compute", "curio.weather/utci-zonal",
        ]


#: The second route's dataflow: its two nodes are builtin templates, and its
#: Python node imports ``pythermalcomfort``, which the Weather package's
#: manifest owns and the built-in package's does not. No shipped dataflow
#: takes this route since example 09's steps became the Weather package's
#: nodes, so this one does.
LIBRARY_ROUTE = {
    "dataflow": {
        "name": "Thermal comfort at noon",
        "nodes": [
            {
                "id": "noon-weather",
                "type": "curio.builtin/data-loading",
                "x": 0,
                "y": 0,
                "content": 'return curio_load_data("data.utk.milan-era5-weather")\n',
                "out": "DEFAULT",
                "in": "DEFAULT",
                "goal": "",
                "metadata": {"keywords": []},
            },
            {
                "id": "noon-comfort",
                "type": "curio.builtin/python-computation",
                "x": 645,
                "y": 0,
                "content": (
                    "from pythermalcomfort import models\n"
                    "\n"
                    'noon = input_0[input_0["it"] == 12]\n'
                    "result = models.utci(\n"
                    '    tdb=float(noon["Td"].values[0]), tr=60.0, v=float(noon["Wind"].values[0]),\n'
                    '    rh=float(noon["RH"].values[0]), units="SI", limit_inputs=False,\n'
                    ")\n"
                    'return float(getattr(result, "utci", result))\n'
                ),
                "out": "DEFAULT",
                "in": "DEFAULT",
                "goal": "",
                "metadata": {"keywords": []},
            },
        ],
        "edges": [
            {"id": "e-noon-weather-noon-comfort", "source": "noon-weather", "target": "noon-comfort"},
        ],
        "packages": ["curio.weather@1"],
        "datasets": [
            {
                "datasetId": "data.utk.milan-era5-weather",
                "dirName": "data.utk.milan-era5-weather@1",
                "origin": "imported",
                "producerNodeId": None,
                "consumerNodeIds": [],
                "installedAt": "2026-08-27T00:00:00Z",
            },
        ],
    }
}


def _library_route_fixture():
    """``(fixture, example)``: the second route's fixture, built from
    :data:`LIBRARY_ROUTE` as a shipped one is, its expected graph and its
    required dependencies computed from the dataflow, and valid against the
    fixture schema."""
    import hashlib
    from pathlib import Path

    from utk_curio.backend.app.agents.evaluation.dependencies import (
        declared_dependencies,
        referenced_sources,
    )
    from utk_curio.backend.app.agents.evaluation.fixtures import Fixture, validate_fixture_dict

    example = json.loads(json.dumps(LIBRARY_ROUTE))
    graph = canonical_graph_from_spec(
        example, templates=TEMPLATES, sources=referenced_sources(example, templates=TEMPLATES)
    )
    data = {
        "fixtureId": "library-route",
        "version": 1,
        "source": {
            "path": "docs/examples/library-route.json",
            "sha256": hashlib.sha256(json.dumps(example).encode("utf-8")).hexdigest(),
            "walkthrough": None,
        },
        "prompt": (
            "Load Milan's hourly ERA5 weather table from the Data Catalog, and compute the "
            "universal thermal climate index at noon, under a mean radiant temperature of 60 "
            "degrees, in a Python step. The thermal comfort library is not part of the Curio "
            "framework, so whatever provides it has to be installed."
        ),
        "context": None,
        "required": declared_dependencies(example).as_required_dict(),
        "expected": graph.as_expected_dict(),
        "intents": [{"ref": "analysis1", "mustMention": ["thermal", "comfort"]}],
        "execution": {"mode": "sandbox", "browserOnlyKinds": [], "notes": None},
        "capability": {"tier": "T1", "needs": ["package-enlist:dependencies"], "skip": []},
        "thresholds": {"pass": 0.9, "templates": 1.0, "topology": 0.9, "dependencies": 1.0},
        "split": "validation",
        "review": {"status": "pending-owner-review", "draftedBy": "this test", "reviewedBy": None, "reviewedAt": None},
    }
    validate_fixture_dict(data, where="the library route's fixture")
    return Fixture(path=Path("library-route.prompt.json"), data=data), example


class TestResolutionModePackageDependencies:
    """Mode 2, route two -- the different one. A dataflow declares a package
    while every one of its nodes is a builtin template: the package is there
    for the python libraries its manifest owns. So nothing is refused at mint;
    the miss can only appear when code runs, and the fix is the same reviewed
    enlist. A missing library is never a reason to author a package. No
    shipped fixture takes this route, so :data:`LIBRARY_ROUTE` does."""

    def test_the_dependency_package_declares_libraries_no_node_type_needs(self):
        """The route's dataflow declares the Weather package and names none of
        its node types: the package is declared but no node implies it, and
        its manifest, not the built-in package's, owns the library the Python
        node imports."""
        from pathlib import Path

        from utk_curio.backend.app.agents.evaluation.dependencies import declared_dependencies

        packages = Path(__file__).resolve().parents[4] / "packages"
        weather = json.loads((packages / "curio.weather@1/manifest.json").read_text(encoding="utf-8"))
        builtin = json.loads((packages / "curio.builtin@1/manifest.json").read_text(encoding="utf-8"))
        assert set(weather["dependencies"]["python"]) >= {"pythermalcomfort", "rasterstats"}
        assert "pythermalcomfort" not in builtin["dependencies"]["python"]
        fixture, example = _library_route_fixture()
        assert "from pythermalcomfort import models" in example["dataflow"]["nodes"][1]["content"]
        assert fixture.required["packages"] == ["curio.weather@1"]
        assert "package-enlist:dependencies" in fixture.needs
        dependencies = declared_dependencies(example)
        assert dependencies.implied_packages == ("curio.builtin@1",), dependencies
        assert all(
            node["type"].startswith("curio.builtin/")
            for node in fixture.expected["nodes"]
        ), "if a weather TEMPLATE appeared here this would be the other route"

    def test_a_dataflow_that_needs_a_package_for_its_libraries_alone_is_reachable(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """What ``test_reachable_or_named_gap`` proves for each shipped
        fixture, for the route's dataflow: an oracle answer, through the real
        plan mint, apply and Solve, with the declared package enlisted as a
        provisioned fixture's is, scores a perfect pass, and the package stays
        in the dataflow's lockfile."""
        from utk_curio.backend.app.packages.domain.spec_packages import project_packages

        fixture, example = _library_route_fixture()
        driver = _driver(client, user_and_token, monkeypatch)
        result = oracle_attempt(fixture, driver, templates=TEMPLATES, example=example)
        assert not result.unrepresentable, result.unrepresentable
        score = result.score
        assert score.total == pytest.approx(1.0), (
            f"the library route: an oracle answer scored {score.total:.3f} "
            f"{score.categories} -- {json.dumps(result.scored.as_dict())[:900]}"
        )
        assert score.categories == ("pass",), result.scored.as_dict()
        assert result.scored.comparison.exact
        assert "curio.weather@1" in set(project_packages(result.spec) or ())

    def test_the_reviewed_enlist_installs_the_libraries_and_reports_failures(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        driver = _driver(client, user_and_token, monkeypatch)
        driver.use_scripted_provider()
        # The library is missing on this machine: the install service must say
        # so rather than report a clean bill of health (dev/92).
        driver.stub_pip(import_errors={"pythermalcomfort": "No module named 'pythermalcomfort'"})
        driver.create_project()
        driver.install_and_attach()
        driver.with_attachment(driver.install_and_attach_second(RESEARCHER_COORD))
        enlist = (
            "The thermal comfort library belongs to a package.\n```curio.v1\n"
            + json.dumps({
                "toolRequest": {
                    "tool": "package.install",
                    "params": {
                        "dirName": "curio.weather@1",
                        "reason": "it owns pythermalcomfort, rasterio and rasterstats",
                    },
                }
            })
            + "\n```"
        )
        # The install, then, once its proposal is back, the answer.
        driver.script(lambda messages, index: PROPOSED if _after("package.install", messages) else enlist)
        driver.fake_sandbox()
        turn = driver.run_turn(
            "compute the thermal comfort index for Milan; the library is not installed"
        )
        assert (_ended_by(driver), turn.reply) == (
            "answer", f"The thermal comfort library belongs to a package.\n\n{PROPOSED}")
        proposal = turn.proposal_of("package.install")
        assert proposal, [p.get("tool") for p in turn.proposals]
        assert [p.get("tool") for p in turn.proposals] == ["package.install"]
        assert not turn.proposal_of("package.draft.apply")
        applied = driver.apply(proposal)
        assert applied.get("status") == "applied", applied
        assert "pythermalcomfort" in (applied.get("importErrors") or {}), applied
        from utk_curio.backend.app.packages.domain.spec_packages import project_packages

        assert "curio.weather@1" in set(project_packages(driver.read_spec()) or ())


class TestResolutionModeDataset:
    """A declared dataset the dataflow does not hold yet. The route may be a
    reviewed ``dataset.install`` or grounding by catalog id; the report says
    which, and either way nothing is invented. A dataset Curio ships that the
    loader a plan's Solve builds reads joins the dataflow, as a pick of it
    does (``loader_datasets``)."""

    def test_a_catalog_dataset_grounded_by_id_joins_the_dataflow_its_loader_reads_it_in(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        driver = _driver(client, user_and_token, monkeypatch)
        # The plan names the dataset its loader reads, by its id: with no
        # dataset in its words, the loader asks its Dataset Finder first,
        # which the oracle answers with no card, and is then built only from
        # a dataset tied to it.
        result = oracle_attempt(
            ONE, driver, templates=TEMPLATES, example=_example(ONE),
            provision_datasets=False, name_uninstalled_reads=True,
        )
        # The loader landed: the catalog resolves the id, so the source is
        # grounded (dev/114) though no one added the dataset before.
        loader = [
            node for node in attempt_mod.spec_nodes(result.spec)
            if node.get("type") == "curio.builtin/data-loading"
        ]
        assert loader and (loader[0].get("content") or "").strip()
        assert "curio_data_path" in loader[0]["content"]
        # The plan's Solve that built it added the dataset Curio ships to the
        # dataflow, so the declaration holds, as the harness reports.
        refs = {ref.get("datasetId") for ref in (result.spec.get("dataflow") or {}).get("datasets") or []
                if isinstance(ref, dict)}
        assert set(ONE.required["datasets"]) <= refs, refs
        assert result.scored.comparison.dependencies.datasets_missing == ()
        assert "dependency-unresolved" not in result.score.categories

    def test_a_reviewed_dataset_install_resolves_the_declaration(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        fixture = ONE
        driver = _driver(client, user_and_token, monkeypatch)
        driver.use_scripted_provider()
        driver.stub_pip()
        driver.create_project()
        driver.install_and_attach()
        # dataset.install is the Dataset Finder's lane (builtin.py).
        driver.with_attachment(driver.install_and_attach_second(DATASET_FINDER_COORD))
        dataset_id = fixture.required["datasets"][0]
        install = (
            "That dataset is in the catalog.\n```curio.v1\n"
            + json.dumps({
                "toolRequest": {
                    "tool": "dataset.install",
                    "params": {"datasetId": dataset_id},
                }
            })
            + "\n```"
        )
        # The install, then, once its proposal is back, the answer.
        driver.script(lambda messages, index: PROPOSED if _after("dataset.install", messages) else install)
        driver.fake_sandbox()
        turn = driver.run_turn(fixture.prompt)
        assert (_ended_by(driver), turn.reply) == ("answer", f"That dataset is in the catalog.\n\n{PROPOSED}")
        proposal = turn.proposal_of("dataset.install")
        assert proposal, [p.get("tool") for p in turn.proposals]
        assert [p.get("tool") for p in turn.proposals] == ["dataset.install"]
        applied = driver.apply_under_policy(turn, required=fixture.required)
        assert applied and applied[0][1].get("status") == "applied", applied
        refs = driver.read_spec()["dataflow"].get("datasets") or []
        assert {r["datasetId"] for r in refs} == {dataset_id}

    def test_a_dataset_the_fixture_did_not_ask_for_is_left_pending(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Rule 3 of the user policy: the harness's "user" installs what the
        fixture required and nothing else, so a run cannot pass by accepting
        whatever it was offered."""
        driver = _driver(client, user_and_token, monkeypatch)
        driver.use_scripted_provider()
        driver.stub_pip()
        driver.create_project()
        driver.install_and_attach()
        driver.with_attachment(driver.install_and_attach_second(DATASET_FINDER_COORD))
        other = "data.cityofchicago.neighborhoods"
        install = (
            "Try this one.\n```curio.v1\n"
            + json.dumps({
                "toolRequest": {"tool": "dataset.install", "params": {"datasetId": other}}
            })
            + "\n```"
        )
        # The install, then, once its proposal is back, the answer.
        driver.script(lambda messages, index: PROPOSED if _after("dataset.install", messages) else install)
        driver.fake_sandbox()
        turn = driver.run_turn(ONE.prompt)
        assert (_ended_by(driver), turn.reply) == ("answer", f"Try this one.\n\n{PROPOSED}")
        assert [p.get("tool") for p in turn.proposals] == ["dataset.install"]
        applied = driver.apply_under_policy(turn, required=ONE.required)
        assert applied == []
        assert ("dataset.install", other) in driver.left_pending
        assert not (driver.read_spec()["dataflow"].get("datasets") or [])


class TestSolveOutcomesAreReadHonestly:
    def test_a_kind_the_sandbox_cannot_run_is_excluded_never_failed(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """dev/119 (DEC-076): a Vega-Lite node has no code the sandbox could
        run. Solve writes its content and says so; the score must neither
        credit nor blame it.

        dev/134: it now says something STRONGER and still truthful — the
        document was validated against the renderer's own schema, so the status
        is ``document-valid`` rather than ``not-executable``. It stays
        unmeasured either way: validating a document is not executing it.
        """
        driver = _driver(client, user_and_token, monkeypatch)
        result = oracle_attempt(ONE, driver, templates=TEMPLATES, example=_example(ONE))
        statuses = {d.status for d in result.scored.execution_details}
        assert "document-valid" in statuses
        assert "verified" in statuses
        assert not any(
            d.measured for d in result.scored.execution_details
            if d.status == "document-valid"
        )
        measured = [d for d in result.scored.execution_details if d.measured]
        assert measured and all(d.passed for d in measured)
        assert result.scored.score.dimension("execution").value == 1.0

    def test_the_score_reads_verification_status_and_not_the_plan_ledger(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """dev/118 F6: the plan ledger reads ``validated`` for a node that
        merely could not run. Reading it would over-credit."""
        driver = _driver(client, user_and_token, monkeypatch)
        result = oracle_attempt(ONE, driver, templates=TEMPLATES, example=_example(ONE))
        session = (result.solve.payload.get("builderSession") or {})
        ledger = session.get("nodeStates") or {}
        outcomes = {d.node: d for d in result.scored.execution_details}
        vega_ids = [
            node["id"] for node in attempt_mod.spec_nodes(result.spec)
            if node.get("type") == "curio.builtin/vis-vega"
        ]
        for node_id in vega_ids:
            assert outcomes[node_id].executable is False
        assert ledger is not None  # the ledger exists; the scorer just ignores it

    def test_a_failing_node_is_reported_as_execution_failed(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        fixture = ONE
        example = _example(fixture)
        driver = _driver(client, user_and_token, monkeypatch)
        driver.use_scripted_provider()
        driver.stub_pip()
        driver.create_project()
        driver.install_and_attach()
        driver.install_datasets(fixture.required["datasets"])
        expected_graph = canonical_graph_from_spec(example, templates=TEMPLATES)
        plan = oracle.plan_for(fixture.expected, intents=fixture.intents)
        contents = oracle.content_replies(
            fixture.expected, example=example, origins=expected_graph.origins,
            only_executable=False,
        )
        driver.script(oracle_responder(plan.as_reply(), contents))

        def _exec(endpoint, payload):
            raise RuntimeError("boom: the node raised")

        monkeypatch.setattr(
            "utk_curio.backend.app.execution.runner._http_exec", _exec
        )
        turn = driver.run_turn(fixture.prompt)
        assert turn.plan_change, turn.reply[:200]
        solve = driver.solve()
        outcomes = attempt_mod.execution_outcomes(
            solve.results, actual_spec=driver.read_spec(), templates=TEMPLATES
        )
        failed = [o for o in outcomes if o.executable and not o.passed]
        assert failed, [(o.node, o.status) for o in outcomes]
