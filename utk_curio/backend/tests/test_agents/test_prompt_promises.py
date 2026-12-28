"""What an agent is told it may do, the code that handles it does.

Each prompt is read as a run reads it (``builtin.read_prompt_text``), and each
case names the code that refuses what the deleted text promised, or does not
do it.
"""
from __future__ import annotations

import re

import pytest

DATAFLOW_BUILDER = "agent.curio.dataflow-builder@1"
NODE_BUILDER = "agent.curio.node-builder@1"
DATASET_FINDER = "agent.curio.dataset-finder@1"
RESEARCHER = "agent.curio.researcher@1"


def _prompt(coord: str, key: str = "instruction") -> str:
    from utk_curio.backend.app.agents.domain import builtin

    text = builtin.read_prompt_text(coord, key)
    assert text, f"{coord} has no {key} prompt"
    return text


def _held(coord: str) -> str:
    """What *coord*'s chat holds of its agent text beyond the preamble, on the
    canvas: the skills it is handed, among them the procedures its
    instruction names, then its instruction."""
    from utk_curio.backend.app.agents.application import skill_runs
    from utk_curio.backend.app.agents.domain import builtin

    m = builtin.get_builtin_manifest(coord)
    run = skill_runs.for_chat("4242", "p", m, None, {"kind": "canvas"}, builtin.read_prompt_text(coord, "system"), [])
    return f"{skill_runs.skills_text(run) or ''}\n\n{_prompt(coord)}"


def _sentence(text: str, words: str) -> str:
    """The sentence of *text* that holds *words*."""
    found = [s for s in re.split(r"(?<=[.!?])\s+", text) if words in s]
    assert found, f"no sentence holds {words!r}"
    return found[0]


def test_the_dataflow_builder_is_never_told_a_plan_may_carry_code():
    """``_mint_dataflow_plan`` (``proposals/plans.py``) refuses every plan node
    that carries content: plans describe intent, and Solve writes each node's
    content after the plan is applied. So no case lets the plan carry it."""
    instruction = _prompt(DATAFLOW_BUILDER)
    assert "unless a node's code is trivial" not in instruction
    assert "unless asked" not in instruction


def test_the_dataflow_builder_is_not_offered_a_decomposition_that_only_rewords_goals():
    """``workflow.plan.create`` runs the Dataflow Planner's
    ``new_subtasks_prompt.md``, which rewrites the goals of the nodes a
    dataflow already has and adds none."""
    assert '"workflow.plan.create"' not in _prompt(DATAFLOW_BUILDER)


def test_the_dataflow_builder_is_told_every_plan_that_lands_ends_with_a_topology_verdict():
    """A plan lands whole, and what it did ends with the verdict
    (``plans._plan_landed_lines``): the result of the native call, which
    ``test_native_tools.py::TestMutations::test_the_plan_is_a_call_whose_errors_come_back_as_its_result``
    checks, and the last line of the plan's card, which
    ``test_routes_proposals.py::TestALandedPlansResult`` and
    ``TestPlanTopologyApply`` check."""
    assert (
        "After a plan lands, its result names what changed and ends with a Topology verdict"
        in _prompt(DATAFLOW_BUILDER)
    )


def test_the_dataflow_builder_is_told_a_result_says_what_each_scenario_feeds():
    """A plan's result says what each scenario the plan saved or put nodes in
    feeds, and each other one that feeds other nodes than before the plan,
    and scenario.duplicate's says it of the copy (``plan_scenarios.fed_said``),
    which ``test_what_a_scenario_feeds.py`` checks. So the Builder, and every
    agent the scenarios skill is handed to, claims a chart, a map or a table
    reads a scenario only when a result names it so."""
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    told = ("Tell the user that a chart, a map or a table reads a scenario only when a result names it among what "
            "that scenario feeds.")
    assert told in _prompt(DATAFLOW_BUILDER)
    assert told in prompt_text("scenarios/SKILL.md")


def test_each_change_tool_says_it_lands_at_once_and_the_user_can_undo_it():
    """``proposals/changes.py`` lands a node's code, its settings, a new node
    and a plan once their checks pass, as the agent's change with its Undo;
    only an install waits for the person's review (``editors.ACCOUNT_INSTALL_TOOLS``).
    ``test_agent_changes.py::TestEachFamilyLandsAtOnce`` and ``TestUndoByKind``
    check it, so no change tool is told it proposes or awaits a review."""
    from utk_curio.backend.app.agents.application import editors
    from utk_curio.backend.app.agents.application import tools

    for tool_id in ("node.content.write", "node.settings.write", "node.create", "dataflow.plan.write", "view.select",
                    "dashboard.write", "network.fix"):
        assert tool_id not in editors.ACCOUNT_INSTALL_TOOLS
        text = tools.tool_text(tool_id)
        for told in (text.description, text.native_description or ""):
            low = told.lower()
            assert "propose" not in low and "review" not in low, (tool_id, told)
        assert "can undo it" in text.description, (tool_id, text.description)


def test_a_dashboard_try_is_told_to_give_rows_and_draw_nothing():
    """``dashboard_tries.try_`` runs the dataflow and gives each pinned
    tile's rows, as node.output.read gives an output (``_tiles``): it draws
    no tile, so neither the tool nor the dashboards skill says it reads what
    a tile shows, which a model took for how a chart would look after the
    try."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    text = tools.tool_text("dashboard.try")
    for told in (text.description, text.native_description or ""):
        assert "what each tile shows" not in told, told
    assert "A try draws nothing" in text.description, text.description
    skill = prompt_text("dashboards/SKILL.md")
    assert "what each tile then shows" not in skill and "what the page shows" not in skill, skill
    assert "a try draws nothing" in skill, skill


def test_each_try_says_how_many_rows_of_an_output_it_shows():
    """``upstream_schema.TRIED_ROWS`` of them at most, whichever text the
    model is handed: ``test_dataflow_try.py`` and ``test_dashboard_try.py``
    check that each try shows so many. A model that wants the top ten asks
    for no other read of them."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.agents.domain import upstream_schema

    said = f"up to {getattr(upstream_schema, 'TRIED_ROWS', None)} first rows"
    for tool_id in ("dataflow.try", "dashboard.try"):
        text = tools.tool_text(tool_id)
        for told in filter(None, (text.description, text.native_description)):
            assert said in told, (tool_id, told)


@pytest.mark.parametrize("skill", ["views", "vega-lite-views", "autark-views", "images"])
def test_what_is_written_in_a_picture_is_read_off_it_and_amounts_come_from_the_rows(skill):
    """A picture an agent is sent shows words no column holds in their place,
    such as an axis's labels: an agent told to take nothing off a picture
    answered from the rows which label stands below another, and got it
    wrong. What the marks amount to stays the rows'."""
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    text = prompt_text(f"{skill}/SKILL.md")
    assert re.search(r"[Aa]mounts come from (the rows|the output's columns), with node\.output\.read", text), text
    assert re.search(r"What is written in (the|a) picture, such as [^.]*, and where it stands, is read off the picture\.",
                     text), text
    assert "never off" not in text, text


@pytest.mark.parametrize("page", ["view_analyst_instruction.md", "evaluator_instruction.md", "evaluation/SKILL.md"])
def test_no_agent_that_sees_pictures_is_told_to_read_every_number_from_the_rows(page):
    """A label on an axis, such as a zip code, is a number too: the rows give
    the amounts."""
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    text = prompt_text(page)
    assert re.search(r"[Rr]ead (its )?amounts (from rows|with node\.output\.read)", text), text
    assert not re.search(r"[Rr]ead (its |the )?numbers", text), text


def test_the_node_builder_names_the_new_nodes_type_when_it_delegates_its_content():
    """A ``node.content.generate`` delegation that names a ``nodeType`` and no
    ``nodeId`` writes a new node of that template, wherever the agent is
    attached (``delegates._delegate_target_node_id``): its content returns to
    the run for its ``node.create``, and the node the agent is attached to is
    offered no change. ``test_delegation.py::TestChatContentReviewMint::test_content_for_a_new_node_returns_to_the_run_for_its_node_create``
    checks it from a node's Node Builder, and
    ``test_source_grounding_routes.py::TestContentForANewNode`` that the content
    is grounded as that template's."""
    step = _sentence(_prompt(NODE_BUILDER), "put the returned content in the node.create request's params.content")
    assert "attached to the canvas" not in step
    assert '"nodeType"' in step


def test_the_node_builder_is_not_told_its_chat_starts_discovery():
    """Only Solve asks the Dataset Finder for a node's candidates
    (``grounding._source_resolver``, which calls ``dataset_resolution.initiate``,
    from ``solve/batch.py``, ``node_solve.py`` and ``validate.py``); a chat run
    that cannot ground a source starts none. The chat reads it from its
    instruction and the data-sources skill it is handed."""
    held = _held(NODE_BUILDER)
    assert '"dataset.discover"' in held, "the chat is no longer told how it asks for candidates"
    assert "the runtime initiates that discovery itself" not in held


def test_the_dataflow_builder_is_told_the_candidates_appear_in_its_chat():
    """When Solve or Build & validate reaches a data-loading node, its Dataset
    Finder's candidates reach the chat that asked for them
    (``dataset_resolution._mirror_candidates_turn``), the Dataflow Builder's,
    where the user picks one with Use this source (``AgentDatasetCandidatesCard.tsx``):
    ``test_dataset_discovery_routes.py::TestDiscoveryIsInitiated::test_the_candidates_reach_the_chat_that_asked``
    checks it. So the Builder still plans first, and tells the user the
    candidates appear in its chat, also when asked about data sources."""
    instruction = _prompt(DATAFLOW_BUILDER)
    assert "Plan first: never block a plan on dataset identity." in instruction
    assert "resolve their sources at the node" not in instruction
    for words in ("its candidates appear in this chat", "When the user asks about data sources"):
        step = _sentence(instruction, words)
        assert "this chat" in step and "Use this source" in step, step


def test_the_dataflow_builder_promises_candidates_only_for_a_loader_whose_source_is_not_settled():
    """The dev check of 11-30 (ci-reports/owner-editor-dev-1130/SUMMARY.md,
    side finding 1): the Builder told the user that a loader's own Dataset
    Finder would offer candidates in its chat for the id the loader's Data
    widget named, and none came, since a dataset of the dataflow grounded the
    build. A build asks a loader's Finder first only when nothing settles its
    source (``grounding._first_attempt_literals``). A dataset whose id the
    loader's Data widget holds or its intent writes settles it, and ties its
    rounds to it, so a round that loads another dataset in its place is
    refused (``grounding.datasets_named_by``, ``GroundingContext.named``); one
    the Data Catalog does not hold settles nothing, so the Finder's card comes,
    and only the user's pick on it builds the loader on another dataset:
    ``test_no_dataset_swap.py::TestALoaderIsNeverBuiltOnAnotherDataset`` checks
    both. A title settles a source and ties no round to its dataset. A loader
    whose source is settled gets no card. So the Builder promises candidates
    only for a loader whose source is not settled, says what settles one, and
    never tells the user that every loader's candidates will appear.

    Step 5.24 (ci-reports/batch-dev-1130/SUMMARY.md, side finding 2): what
    settles one is said in what the Builder can read, its plan and this
    dataflow (``test_the_dataflow_builder_judges_a_loaders_source_only_by_its_plan_and_its_dataflow``),
    so of a loader that names an id this dataflow does not list it says
    candidates may come."""
    instruction = _prompt(DATAFLOW_BUILDER)
    assert "each data-loading node's candidates will appear here" not in instruction
    promise = _sentence(instruction, "its candidates appear in this chat")
    assert "whose source is not settled" in promise, promise
    settled = _sentence(instruction, "Its source is settled when")
    for words in ("the id of a dataset this dataflow lists", "never from another in its place"):
        assert words in settled, (words, settled)
    unnamed = _sentence(instruction, "When it names no dataset by its id")
    for words in ("a dataset this dataflow lists", "a path, a URL or synthetic data its intent names"):
        assert words in unnamed, (words, unnamed)
    never = _sentence(instruction, "never built from another dataset in its place")
    for words in ("an id this dataflow does not list", "unless the user picks one on its card"):
        assert words in never, (words, never)
    told = _sentence(instruction, "So: write the plan")
    assert "never promise candidates for a data-loading node whose source is settled" in told, told
    assert "may show their candidates here" in told, told
    asked = _sentence(instruction, "When the user asks about data sources")
    assert "whose source is not settled" in asked, asked


def test_the_dataflow_builder_judges_a_loaders_source_only_by_its_plan_and_its_dataflow():
    """The batched dev check of 11-30 (ci-reports/batch-dev-1130/SUMMARY.md,
    side finding 2): rule 7 asked the Builder to judge whether a loader's
    source is settled by what the Data Catalog holds, and its manifest gives
    it no tool that reads the Data Catalog. With an id that exists nowhere, it
    told the user the source was settled, and then the loader's card came.
    The Builder reads its plan and this dataflow: its chat holds the dataflow
    block, whose datasets section lists the datasets this dataflow lists
    (``dataflow_block.writes_code``, ``dataflow-block.md``). So rule 7 judges
    by those alone, says it cannot tell of a loader that names an id this
    dataflow does not list, and says nothing of what the Data Catalog holds."""
    from utk_curio.backend.app.agents.application import dataflow_block
    from utk_curio.backend.app.agents.domain import agent_text, builtin
    from utk_curio.backend.app.agents.domain import dataflow_block as block

    manifest = builtin.get_builtin_manifest(DATAFLOW_BUILDER)
    granted = [tool.id for tool in manifest.tools]
    assert not [tool for tool in granted if tool.startswith("catalog.")], granted
    assert dataflow_block.writes_code(granted, manifest), "the Builder's chat no longer reads its dataflow's datasets"
    listed = agent_text.section(block.PAGE, "datasets")
    assert listed.startswith("Datasets in this dataflow"), listed
    instruction = _prompt(DATAFLOW_BUILDER)
    judged = _sentence(instruction, "Judge whether a data-loading node's source is settled")
    for words in ("only by what your plan and this dataflow say", "no tool that reads the Data Catalog",
                  '"Datasets in this dataflow"'):
        assert words in judged, (words, judged)
    unknown = _sentence(instruction, "never built from another dataset in its place")
    assert "you cannot tell whether its source is settled" in unknown, unknown
    for judgement in ("the Data Catalog holds", "the Data Catalog does not hold"):
        assert judgement not in instruction, judgement


def test_no_agent_is_told_to_declare_a_synthetic_flag_the_gate_ignores():
    """``source_grounding.synthetic_requested`` reads only the user's own words;
    a ``"synthetic": true`` param changes nothing. Neither the Node Builder nor a
    source refusal's list of allowed sources asks for one."""
    from utk_curio.backend.app.agents.application.turns import grounding

    held = _held(NODE_BUILDER)
    assert "synthetic data ONLY when the user explicitly asked for made-up data in their own words" in held
    assert '"synthetic": true' not in held
    base = {"catalog_paths": {}, "catalog_ids": {}, "verified": {}, "secrets": {}, "texts": []}
    ctx = grounding._grounding_context("4242", "p-1", {}, node_type="curio.builtin/data-loading", base=base)
    assert not any('"synthetic"' in hint for hint in ctx.hints), ctx.hints
    assert any("in their own words" in hint for hint in ctx.hints), ctx.hints


def test_the_content_mode_is_not_offered_a_model_search_it_cannot_run():
    """The Node Builder's content mode runs as a delegate with no tools
    (``delegation`` pins ``"tools": []``), so it never calls models.search."""
    assert "models.search" not in _prompt(NODE_BUILDER, "node.content.generate")


def test_the_content_mode_promises_a_one_line_conclusion_on_every_node():
    """Solve takes a one-line conclusion in place of code on every node whose
    content is code: the loop reads it before any gate or the sandbox
    (``verified_loop._one_line_answer``), which
    ``test_verified_rounds.TestOneLineAnswers`` proves on a join that loads no
    data. So the content mode offers it to every node, not only to one that
    loads data."""
    sentence = _sentence(_prompt(NODE_BUILDER, "node.content.generate"), "state that conclusion as your WHOLE reply")
    assert "in one line, with no code at all" in sentence
    assert "loads data" not in sentence


def _absent_output_a_consumer_refuses() -> str:
    """The refusal a validation round sends for code that returns nothing to a
    node that declares what it takes (``validation._consumer_type_mismatch``)."""
    from utk_curio.backend.app.agents.domain import validation

    spec = {"dataflow": {
        "nodes": [{"id": "n1", "type": "curio.builtin/python-computation"},
                  {"id": "n2", "type": "curio.builtin/vis-vega", "goal": "Trips chart"}],
        "edges": [{"id": "e1", "source": "n1", "target": "n2"}],
    }}
    available = {"curio.builtin/vis-vega": {"inputs": [{"types": ["DATAFRAME"]}]}}
    text = validation._consumer_type_mismatch(spec, "n1", "null", available)
    assert text, "no refusal for an absent output"
    return text


def test_solves_refusals_offer_a_one_line_answer_on_every_node():
    """Each refusal a Solve round sends back offers the one-line answer
    without narrowing it to a node that loads data. Only the verified loop
    sends them (``result_shape``'s from its stages, ``validation``'s from
    ``validate_candidate``), and the loop reads the answer on every node whose
    content is code (``verified_loop._one_line_answer``;
    ``test_verified_rounds.TestOneLineAnswers``)."""
    from utk_curio.backend.app.agents.domain import result_shape as rs

    nulls = {"kind": "geotable", "rowCount": 2, "columns": [{"name": "population", "dtype": "unknown"}],
             "sampleRows": [{"population": None}, {"population": None}]}
    conclusion = "# A join is not possible with the provided columns.\nreturn None"
    offers = {
        "no output": (rs.absent_output_refusal(code="return None"), "say so in one line with no code"),
        "no output, its own conclusion": (rs.absent_output_refusal(code=conclusion), "with no code at all"),
        "rows that hold nothing": (rs.null_refusal_text(columns=["population"], summary=nulls),
                                   "say so in one line and return no code"),
        "no rows": (rs.refusal_text(summary={"kind": "table", "rowCount": 0}, upstream_outputs=None),
                    "Either join on columns whose values are the same kind of thing"),
        "no output a consumer takes": (_absent_output_a_consumer_refuses(),
                                       "say so in one line instead of returning code"),
    }
    for name, (text, words) in offers.items():
        assert "loads data" not in _sentence(text, words), name


#: Words that tell a model to load a skill: the tool, by its id or its native
#: name, or a verb of loading and a skill in one sentence.
_LOADS_A_SKILL = re.compile(r"skill\.read|skill__read|\bload(?:s|ed|ing)?\b[^.;\n]*\bskills?\b", re.IGNORECASE)


def _loads(text: str) -> list[str]:
    """The sentences of *text* that tell a model to load a skill."""
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", text or "") if _LOADS_A_SKILL.search(s)]


def test_a_run_with_no_tools_is_never_told_to_load_a_skill(tmp_curio):
    """A mode runs as a delegated call with no tools (``delegation`` pins
    ``"tools": []``), and so does every Solve round: neither can call
    skill.read, so each is handed the skills it needs
    (``skill_runs.for_delegated``). So no mode's prompt, no message a check
    sends back, and no skill a tool-less run is handed tells a model to load
    a skill. Only skill.read's own answers, which a chat that holds the tool
    reads, and the catalog's instruction, which only such a chat is given,
    name it."""
    from utk_curio.backend.app.agents.application import skill_runs
    from utk_curio.backend.app.agents.domain import agent_text, builtin

    assert _loads("When a task matches, call the skill.read tool.") and _loads("Load the widgets skill first.")
    assert not _loads("A widget is a value the node's code reads. Load the dataset by its id.")
    told = []
    for m in builtin.list_builtin_manifests():
        for capability in m.capabilities:
            if capability.instruction:
                told += [(m.dir_name, capability.id, said)
                         for said in _loads(builtin.read_prompt_text(m.dir_name, capability.instruction))]
    page = agent_text.MESSAGES_PAGE
    for name, text in agent_text.split_sections(agent_text.page_text(page), page).items():
        if not name.startswith("skills."):
            told += [(page, name, said) for said in _loads(text)]
    preamble = builtin.read_page("default_preamble.md", wanted_by="the test")
    told += [("default_preamble.md", "", said) for said in _loads(preamble)]
    for node_type in ("curio.builtin/python-computation", "curio.builtin/vis-vega", "curio.builtin/autk-grammar"):
        run = skill_runs.for_delegated("4242", "p", builtin.get_builtin_manifest(NODE_BUILDER), "node.content.generate",
                                       {"nodeType": node_type}, None, preamble, refused="document-invalid")
        assert run.handed, node_type
        told += [(node_type, "handed", said) for said in _loads(skill_runs.skills_text(run))]
    assert not told, f"these tell a run with no tools to load a skill: {told}"
    assert _loads(agent_text.section(builtin.FRAMES_FILE, skill_runs.CATALOG_SECTION))


def test_a_research_check_is_told_which_inputs_the_runtime_probes():
    """``delegates._enriched_delegate_inputs`` probes the delegation's ``url``
    or ``endpoint`` input; a URL anywhere else in its inputs is not probed."""
    text = _prompt(RESEARCHER, "research.verify")
    assert "When you were given a URL or an endpoint" not in text
    assert 'When your inputs carry a "url" or an "endpoint"' in text


def test_the_dataset_finder_is_not_told_a_confirmed_fetchable_row_is_being_built():
    """A confirmed row Curio downloads is downloaded first, and its builder
    starts only when it lands within the confirmation's wait
    (``acquire._DISCOVERY_APPLY_WAIT_S``); a node with no builder starts
    none, and a Solve already running starts it only once that Solve ends
    (``dataset_selection._delegate_confirmed_fetch``)."""
    text = _prompt(DATASET_FINDER)
    for promise in ("DELEGATES automatically", "the delegation has already started", "writing the loader now"):
        assert promise not in text, promise


def test_the_dataset_finder_is_not_told_its_rows_come_in_two_kinds():
    """A row's access verdict is fetchable, manual-download or unknown
    (``verify.ACCESS_UNKNOWN`` among them)."""
    assert "TWO kinds" not in _prompt(DATASET_FINDER)


def test_the_dataset_finder_is_not_told_a_fetch_author_delegation_proposes_an_install():
    """An install proposal is minted only when the project lacks the agent that
    declares the capability (``delegates``, a ``not-installed`` resolution); an
    installed Node Builder runs the request, and nothing reaches the user to
    apply."""
    assert "so an install proposal reaches the user" not in _prompt(DATASET_FINDER)


#: A sentence that tells an agent to keep a spec as it is.
_KEEPS_A_SPEC = re.compile(r"\bspecs?\b[^.;]*\bas it is\b", re.IGNORECASE)
#: A sentence that tells an agent to set widgets: ``set``, then a widget in
#: the same clause. A user who "sets" a value, and a widget that "is set",
#: name no step of the agent's.
_SETS_WIDGETS = re.compile(r"\bset\b[^.;]*\bwidgets?\b", re.IGNORECASE)
#: The sentence #1070 narrowed, as the preamble said it of Scout's charts.
_NARROWED = (
    "Each is a Vega-Lite node whose spec is its template's: in a plan, set the columns it plots in its "
    "widgets, and its Combine widget, where it has one, to the Vega-Lite aggregate it combines a "
    "scenario's rows with (mean, sum, median, min, max or count), and leave its spec as it is."
)


def _claims(text: str) -> list[str]:
    """The sentences of *text* that tell an agent to keep a spec as it is or
    to set widgets, each sentence and each line on its own."""
    return [
        sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+|\n", text)
        if _KEEPS_A_SPEC.search(sentence) or _SETS_WIDGETS.search(sentence)
    ]


def _what_agents_read() -> list[tuple[str, str]]:
    """Every text an agent can read, with where it is: each page of the base
    entry and each prompt of each agent Curio ships, rendered as a run reads
    them, and the description and the starter of each template of each
    package Curio ships, which a run's dataflow block shows (a model
    package's template without a source starts with its model's cell)."""
    from pathlib import Path

    from utk_curio.backend.app.agents.domain import agent_text
    from utk_curio.backend.app.packages.application.model_packages import model_default_cell
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    repo = Path(__file__).resolve().parents[4]
    texts = [(file.relative_to(repo).as_posix(), agent_text.render(file)) for file in agent_text.shipped_files()]
    for folder in sorted(path.parent for path in (repo / "packages").glob("*/manifest.json")):
        manifest = load_package_manifest(folder)
        for template in manifest.templates:
            where = f"{manifest.package_id}/{template.template_id}"
            texts.append((f"{where}, its description", template.description or ""))
            if template.source:
                texts.append((f"{where}, its starter", (folder / template.source).read_text(encoding="utf-8")))
            elif manifest.kind == "model" and manifest.model is not None:
                texts.append((f"{where}, its starter", model_default_cell(manifest, folder)))
    return texts


#: Where a template's starter and widgets are set: the words each claim says it in.
_IN_BOTH = "in a plan or a node.create"
#: The sentence #1070 narrowed, as it reads once it holds in both.
_WIDENED = _NARROWED.replace("in a plan, set", f"{_IN_BOTH}, set")


def _tool_section(text: str, tool: str) -> str:
    """The ``## <tool>`` section of the rendered ``tools.md``."""
    sections = re.split(r"^## ", text, flags=re.MULTILINE)
    found = [s for s in sections if s.split("\n", 1)[0].strip() == tool]
    assert found, f"tools.md has no section {tool}"
    return found[0]


def test_a_spec_is_kept_as_it_is_and_a_templates_widgets_set_in_a_plan_or_a_node_create():
    """A plan and a ``node.create`` both start a node of a template whose
    starter is its whole content from that starter, and set the template's
    widgets by name (``plans._content_starters`` and the node.create mint,
    both through ``widget_grammar.set_over``); ``node.content.write`` carries
    no widgets. ``test_routes_starter_templates.py::TestACreatedTemplateStartsFromItsStarter``
    checks the node.create half, and ``TestAPlannedTemplateKeepsItsStarter``
    the plan's. So a sentence that tells an agent to keep a spec as it is, or
    to set a template's widgets, says it holds in a plan or a node.create,
    wherever an agent reads it: every page and prompt, and every template's
    description and starter. The two tools that place a node say it, where a
    run reads each of them."""
    # The check finds the widened sentence, and holds a sentence to both: one
    # that names only the plan, as #1070 left it, no longer passes.
    assert _claims(_WIDENED) == [_WIDENED]
    assert _claims(_NARROWED) == [_NARROWED] and _IN_BOTH not in _NARROWED
    for innocent in ("A widget is a value a node's code reads that the user sets in the node's Widgets tab.",
                     "A copy whose height factor widget is set to 2.", "Keep your answers specific."):
        assert _claims(innocent) == [], innocent

    texts = _what_agents_read()
    places = [where for where, _text in texts]
    assert any(place.endswith("default_preamble.md") for place in places), places
    assert any(place.endswith("orchestration_instruction.md") for place in places), places
    charts = [(where, text) for where, text in texts
              if where.startswith("curio.vega-lite/") and where.endswith(", its description")]
    assert len(charts) == 15, charts
    rasters = [(where, text) for where, text in texts
               if where.startswith("curio.rasterization/") and where.endswith(", its description")]
    assert len(rasters) == 2, rasters
    unsaid = [(where, claim) for where, text in texts for claim in _claims(text) if _IN_BOTH not in claim]
    assert not unsaid, (
        "these tell an agent to keep a spec as it is or to set a template's widgets, which a plan and a "
        f"node.create do, and do not say where: {unsaid}"
    )
    assert not [(where, claim) for where, text in [*charts, *rasters] for claim in _claims(text) if _IN_BOTH not in claim]
    (tools_page,) = [text for where, text in texts if where.endswith("agent.curio.builtin@1/tools.md")]
    for tool in ("dataflow.plan.write", "node.create"):
        said = _claims(_tool_section(tools_page, tool))
        assert said and all(_IN_BOTH in claim for claim in said), (tool, said)


#: A verb of proposing, which an install takes and a change never does.
_PROPOSES = re.compile(r"\bpropos(?:e|es|ing)\b", re.IGNORECASE)
#: What a change lands in the dataflow, a word of its tool's id among them:
#: a note, a node, a plan, its code or content, its settings, a connection,
#: a scenario, the dashboard, a selection in a view, a network's fixes.
_LANDS = re.compile(r"^(?:notes?|nodes?|plans?|content|code|settings?|connections?|edges?|scenarios?|dashboards?|"
                    r"views?|selections?|fix(?:es)?)$", re.IGNORECASE)
#: What is still proposed: an install, a download, a package or its draft, a
#: word of each install tool's id among them, and the dataset candidates a
#: person picks from.
_STILL_PROPOSED = re.compile(r"\binstall|\bdownload|\bdraft|\bpackage|\bcandidate|\bacquire", re.IGNORECASE)
#: A verb of proposing with nothing after it but the end of its clause.
_NO_OBJECT = re.compile(r"^\s*(?:[.;:,)!?]|$)")


def _proposes_a_change(text: str) -> list[str]:
    """The sentences of *text* that tell an agent it proposes a change: a verb
    of proposing whose next few words name what a change lands, or which has
    no object at all ("instead of proposing."), in a sentence that names
    nothing still proposed."""
    found = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n", text or ""):
        if _STILL_PROPOSED.search(sentence):
            continue
        for verb in _PROPOSES.finditer(sentence):
            after = sentence[verb.end():]
            if _NO_OBJECT.match(after) or any(_LANDS.match(word) for word in re.findall(r"[A-Za-z]+", after)[:4]):
                found.append(sentence.strip())
                break
    return found


def _package_skills() -> list[tuple[str, str]]:
    """Each skill of each package Curio ships, which the agents on a dataflow
    that uses the package read, with where it is."""
    from pathlib import Path

    from utk_curio.backend.app.agents.domain import skills
    from utk_curio.backend.app.packages.repositories import skills as package_skills

    repo = Path(__file__).resolve().parents[4]
    texts = []
    for package in sorted(path.parent for path in (repo / "packages").glob("*/manifest.json")):
        for folder in package_skills.skill_folders(package):
            file = folder / skills.SKILL_FILE
            texts.append((file.relative_to(repo).as_posix(), file.read_text(encoding="utf-8")))
    return texts


def test_no_agent_is_told_it_proposes_a_change():
    """A change an agent makes lands at once, as its change with its Undo
    (``changes.CHANGE_TOOLS``: a node's content, its settings, a new node, a
    note among them, a plan, a scenario's copy and the dashboard's tiles), and only an install waits for a person's
    review (``editors.ACCOUNT_INSTALL_TOOLS``), as
    ``test_agent_changes.py::TestEachFamilyLandsAtOnce`` checks. So no text an
    agent reads tells it that it proposes a note, a node, a plan, code,
    content, a setting, a connection or the dashboard, or to answer instead of proposing:
    only an install, a download, a package draft and dataset candidates are
    proposed. Every page and prompt is held to it, every skill, a package's
    among them, and every template's description and starter."""
    from utk_curio.backend.app.agents.application import editors
    from utk_curio.backend.app.agents.application.proposals import changes

    # The words follow the code's lists: each install tool's id names what is
    # still proposed, and each change tool's id what lands.
    for tool in editors.ACCOUNT_INSTALL_TOOLS:
        assert _STILL_PROPOSED.search(tool), tool
    for tool in changes.CHANGE_TOOLS:
        assert not _STILL_PROPOSED.search(tool), tool
        assert any(_LANDS.match(word) for word in tool.split(".")), tool
    # The check finds what the Researcher was told before agents edited
    # directly, and lets an install's proposal and other words be.
    for stale in ("Search the web, answer in prose, and propose notes that carry the findings.",
                  "Use no web tools and propose no notes.",
                  "If no source can be grounded, ask the user for a path or URL instead of proposing."):
        assert _proposes_a_change(stale) == [stale], stale
    for innocent in (
        "catalog.search lists them, and dataset.install proposes adding one to this project.",
        "You already have these; propose package.install with the named package to use one.",
        "Two scenarios, without and with a proposed building that a Map Editor node adds.",
        "You never modify anything, never propose changes as actions, and never run code.",
        "If a confirmed dataset is already installed, say so instead of proposing.",
    ):
        assert _proposes_a_change(innocent) == [], innocent

    texts = _what_agents_read() + _package_skills()
    places = [where for where, _text in texts]
    for read in ("researcher_instruction.md", "data-sources/SKILL.md", "agent.curio.builtin@1/messages.md"):
        assert any(place.endswith(read) for place in places), (read, places)
    assert any(place.startswith("packages/") and "/skills/" in place for place in places), places
    told = [(where, said) for where, text in texts for said in _proposes_a_change(text)]
    assert not told, f"these tell an agent it proposes a change, which lands at once with its Undo: {told}"


def test_the_dataset_finder_leaves_a_rows_requirement_empty_when_the_row_needs_nothing():
    """A candidate row's requirement is drawn as the row's one warning
    (``AgentDatasetCandidatesCard.rowWarning``), so what the Dataset Finder
    writes there reads as what keeps the row from being used. On dev it wrote
    advice there ("No key expected; public Socrata dataset ... Recommended
    source for this node."), and the card showed it as the row's warning
    (ci-reports/lean-chat-dev-1128/SUMMARY.md, side finding 4). So every
    text that tells the Finder what the field holds says to leave it empty
    when the row needs nothing: its instruction, which its chat and a
    delegated ask both run, and the candidates block of ``protocol.md``,
    which its chat's tail (``content.tail_instruction``) and a delegated
    ask's reply contract (``delegates._discovery_reply_contract``, with the
    portals' rows or without) both hold. None of them asks for a requirement
    "if any", which a model answers with "none needed"."""
    from utk_curio.backend.app.agents.application.turns import delegates
    from utk_curio.backend.app.agents.domain import agent_text, builtin

    told = _sentence(_prompt(DATASET_FINDER), "in the row's requirement field, without secrets")
    assert "leave that field empty when the row needs nothing" in told, told
    block = agent_text.section(builtin.PROTOCOL_FILE, "dataset-candidates")
    for name, text in (
        ("the candidates block", block),
        ("a delegated ask's contract", delegates._discovery_reply_contract()),
        ("a delegated ask's contract with the portals", delegates._discovery_reply_contract(portals=True)),
    ):
        rule = _sentence(text, "A row's requirement says only")
        assert 'is empty ("") when it needs nothing' in rule, (name, rule)
        assert "if any" not in text, (name, text)
