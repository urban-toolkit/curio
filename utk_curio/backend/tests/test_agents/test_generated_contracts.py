"""Every fact the agents' text states from code is read from that code.

The pages and prompts in ``agents/`` and the skills in ``skills/`` state
facts the code owns through markers that ``contracts.PROMPT_FIELDS`` fills
when the backend renders them (``agent_text``). These tests read each one as
written and as an agent reads it (``prompt_text``). The tables the frontend
shares, which several markers read, are held to their files in
``test_shared_constants.py``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.domain import agent_text, contracts
from utk_curio.backend.tests._support.prompt_files import prompt_files, prompt_name, prompt_path, prompt_text

REPO_ROOT = Path(__file__).resolve().parents[4]


class TestRenderPrompt:
    """A template's markers are filled from ``PROMPT_FIELDS`` alone, and no
    marker ever reaches the model."""

    def test_an_unknown_marker_raises(self):
        with pytest.raises(contracts.PromptTemplateError, match="no.such.field"):
            contracts.render_template("Before {{no.such.field}} after.")

    def test_a_marker_the_pattern_does_not_read_is_left_and_raises(self):
        with pytest.raises(contracts.PromptTemplateError, match="still holds"):
            contracts.render_template("Before {{ Agent Name }} after.")

    def test_a_value_that_leaves_a_marker_raises(self, monkeypatch):
        monkeypatch.setitem(
            contracts.PROMPT_FIELDS, "test.leftover", contracts.PromptField(lambda src: "{{x")
        )
        with pytest.raises(contracts.PromptTemplateError, match="still holds"):
            contracts.render_template("Before {{test.leftover}} after.")

    def test_an_argument_must_fit_its_field(self):
        with pytest.raises(contracts.PromptTemplateError, match="takes an argument"):
            contracts.render_template("{{agent.name}}")
        with pytest.raises(contracts.PromptTemplateError, match="takes no argument"):
            contracts.render_template("{{note.palette:yellow}}")

    def test_text_without_a_marker_is_unchanged(self):
        assert contracts.render_template('No field here: {"a": {"b": 1}}.') == 'No field here: {"a": {"b": 1}}.'

    def test_a_marker_ends_at_the_first_closing_pair(self):
        # In the backend contract, JSON closes right after a marker.
        from utk_curio.backend.app.packages.domain.backend_contract import TIMEOUT_CLASSES

        text = contracts.render_template('{"timeoutClass": {{backend.timeout_classes}}}]}')
        assert text == '{"timeoutClass": ' + "|".join(f'"{c}"' for c in TIMEOUT_CLASSES) + "}]}"

    def test_an_agent_name_follows_the_shipped_manifests(self):
        from utk_curio.backend.app.agents.domain import builtin

        manifests = builtin.list_builtin_manifests()
        assert len(manifests) == 9
        for m in manifests:
            assert contracts.render_template("{{agent.name:" + m.agent_id + "}}") == m.name

    def test_a_renamed_agent_is_renamed_in_every_prompt_that_names_it(self, monkeypatch):
        import dataclasses

        from utk_curio.backend.app.agents.domain import builtin

        renamed = [
            dataclasses.replace(m, name="Flow Architect") if m.agent_id == "agent.curio.dataflow-builder" else m
            for m in builtin.list_builtin_manifests()
        ]
        monkeypatch.setattr(builtin, "list_builtin_manifests", lambda: renamed)
        assert agent_text.render(prompt_path("orchestration_instruction.md")).startswith(
            "# Flow Architect\n\nYou are the Flow Architect: "
        )
        # Every other page or prompt that names it follows too, and none
        # keeps the old name.
        marker = "{{agent.name:agent.curio.dataflow-builder}}"
        naming = [path for path in prompt_files() if marker in path.read_text(encoding="utf-8")]
        assert len(naming) >= 2, naming
        rendered = {prompt_name(path): agent_text.render(path) for path in naming}
        for name, text in rendered.items():
            assert "Flow Architect" in text and "Dataflow Builder" not in text, name
        assert any(
            "the Flow Architect plans and builds a whole dataflow" in text for text in rendered.values()
        )

    def test_an_unknown_agent_raises(self):
        with pytest.raises(contracts.PromptTemplateError, match="agent.test.nobody"):
            contracts.render_template("{{agent.name:agent.test.nobody}}")

    def test_a_template_label_follows_the_manifest(self):
        manifest = _manifest()
        package = manifest["id"].split("@")[0]
        for template in manifest["templates"]:
            marker = "{{template.label:" + f"{package}/{template['id']}" + "}}"
            assert contracts.render_template(marker) == template["label"]
        with pytest.raises(contracts.PromptTemplateError, match="no-such-node"):
            contracts.render_template("{{template.label:curio.builtin/no-such-node}}")

    def test_a_shipped_packages_template_label_follows_its_manifest(self):
        """A prompt names a template of a package Curio ships as its manifest
        labels it, as it names a built-in one: Rasterization's nodes and the
        Vega-Lite package's charts."""
        for package, count in (("curio.rasterization", 2), ("curio.vega-lite", 15)):
            manifest = json.loads((REPO_ROOT / "packages" / f"{package}@1" / "manifest.json").read_text(
                encoding="utf-8"))
            assert len(manifest["templates"]) == count, package
            for template in manifest["templates"]:
                marker = "{{template.label:" + f"{package}/{template['id']}" + "}}"
                assert contracts.render_template(marker) == template["label"]
        with pytest.raises(contracts.PromptTemplateError, match="no-such-chart"):
            contracts.render_template("{{template.label:curio.vega-lite/no-such-chart}}")
        with pytest.raises(contracts.PromptTemplateError, match="no.such.package"):
            contracts.render_template("{{template.label:no.such.package/chart}}")

    def test_the_scenarios_skill_compares_scenarios_with_curios_nodes_and_the_packages_templates_say_how_they_do(self):
        """Its Scenarios section says how scenarios are compared with Curio's
        own nodes: a Vega-Lite spec reading every input stacked, as the dataset
        its chip names, ``[!! inputs !!]``, never by the bare name, and a
        Python node for two tables' or layers' difference. It names no
        package's template: the Vega-Lite package's fifteen charts, each a
        template that draws with Vega-Lite, each say in their own description
        that they take one input per scenario, and Rasterization's Raster
        Calculator says in its own
        how it takes two rasters' difference, with absolute=True for its size.
        A run that writes one of them reads that description and its starter
        in the dataflow block (``test_dataflow_block.py``). Compare Scenarios
        is gone, and the section names it nowhere. The section is the
        scenarios skill, which the chats that build list and a run reading a
        dataflow with scenario boxes is handed (``test_skill_listing.py``),
        read here as written."""
        assert "scenarios" in json.loads(
            (REPO_ROOT / "agents" / "agent.curio.dataflow-builder@1" / "manifest.json").read_text(encoding="utf-8")
        )["skills"]
        template = prompt_path("scenarios/SKILL.md").read_text(encoding="utf-8")
        section = template.split("## Scenarios", 1)[1]
        rasters = json.loads((REPO_ROOT / "packages" / "curio.rasterization@1" / "manifest.json").read_text(
            encoding="utf-8"))
        charts = json.loads((REPO_ROOT / "packages" / "curio.vega-lite@1" / "manifest.json").read_text(
            encoding="utf-8"))["templates"]
        assert "compare-scenarios" not in section and "Compare Scenarios" not in section
        for named in ("curio.builtin/vis-vega", "curio.builtin/python-computation"):
            assert "{{template.label:" + named + "}}" in section, named
        assert set(re.findall(r"\{\{template\.label:([^/{}]+)/", section)) == {"curio.builtin"}
        assert "curio.vega-lite" not in section and "curio.rasterization" not in section
        assert not [t for t in rasters["templates"] if t.get("grammarId") == "vega-lite"]
        assert all(chart.get("grammarId") == "vega-lite" for chart in charts)
        assert [chart["id"] for chart in charts] == [
            "lines-with-band", "curves-by-group", "bars-with-error-bars", "ensemble-strips",
            "stacked-bars-with-totals", "donuts", "weighted-matrix", "dots-with-a-range",
            "bars", "grouped-bars", "lines", "points", "pie", "lollipops", "table",
        ]
        for chart in charts:
            assert chart["description"].startswith("One input per scenario"), chart["id"]
        calculator = next(t for t in rasters["templates"] if t["id"] == "raster-calculator")
        assert "subtract" in calculator["description"] and "absolute=True" in calculator["description"]
        starter = (REPO_ROOT / "packages" / "curio.rasterization@1" / calculator["source"]).read_text(encoding="utf-8")
        assert 'raster_calculate("subtract", [input_1, input_0], absolute=True' in starter
        assert "{{inputs.stacked}}" in section
        assert '"inputs"' not in section, "the section names the dataset bare"
        scenarios = prompt_text("scenarios/SKILL.md").split("## Scenarios", 1)[1]
        assert '"data": {"name": "[!! inputs !!]"}' in scenarios


class TestThePromptFacts:
    """Each fact a prompt states from code is read from that code."""

    def test_the_coherence_check_skips_every_template_not_controlled_through_code(self):
        control = contracts.builtin_lists(_manifest())["builtin.control"].splitlines()
        expected = [
            line.split(":", 1)[0] for line in control
            if not line.endswith((": controllable through python code.",
                                  ": controllable through JavaScript code."))
        ]
        text = prompt_text("evaluate_coherence_subtasks_prompt.md")
        head = "Do not generate warnings for nodes made from these templates:\n\n"
        skipped = text.split(head, 1)[1].split("\n\n", 1)[0].splitlines()
        assert skipped == expected
        # The three the hand-written list named that still ship stay, beside
        # the other templates with no code; a code node is never skipped, and
        # the Merge Flow left the manifest (#662).
        assert {"- Data Pool", "- Simple View", "- Vega-Lite", "- Autark"} <= set(skipped)
        assert "- JS Computation" not in skipped
        assert "- Merge Flow" not in skipped
        # A Data Export's code writes its file: it is checked as code.
        assert "- Data Export" not in skipped

    def test_the_input_handles_and_the_input_chips_come_from_the_runtime(self):
        """The circles an edge names and the chips code reads its inputs by
        are the runtime's own (``slot_handle_id``, ``reference_text``), and
        the prompts that state them say exactly that. Successor of the Merge
        Flow's slot names (#662)."""
        from utk_curio.backend.app.execution.code_references import (
            input_reference_inner,
            reference_text,
        )
        from utk_curio.backend.app.execution.workflow_spec import slot_handle_id

        handles = contracts.render_template("{{inputs.handles}}")
        assert handles == ", ".join(f'"{slot_handle_id(k)}"' for k in range(3)) + ", ..."
        assert handles == '"in", "in_1", "in_2", ...'
        chip0 = contracts.render_template("{{inputs.chip:0}}")
        assert chip0 == reference_text(input_reference_inner(0)) == "[!! input_0 !!]"
        assert contracts.render_template("{{inputs.chip:1}}") == "[!! input_1 !!]"
        column = contracts.render_template("{{inputs.chip:0.population}}")
        assert column == reference_text(input_reference_inner(0, "population"))
        assert column == "[!! input_0.population !!]"
        with pytest.raises(contracts.PromptTemplateError, match="circle number"):
            contracts.render_template("{{inputs.chip:population}}")
        preamble = prompt_text("default_preamble.md")
        assert f'"targetHandle": {handles}, circle 0 first.' in preamble
        assert f"`{chip0}` is the input on circle 0" in preamble
        assert f"`{column}`" in preamble
        orchestration = prompt_text("orchestration_instruction.md")
        assert f'"toHandle" ({handles})' in orchestration
        assert f"`{chip0}`, `[!! input_1 !!]`, ..." in orchestration
        lists = contracts.builtin_lists(_manifest())
        assert "builtin.merge_slots" not in lists

    def test_the_stacked_dataset_chip_comes_from_the_runtime(self):
        """The chip a Vega-Lite spec names its inputs stacked by is the
        runtime's own (``STACKED_DATASET``, ``reference_text``), and the
        scenarios skill says exactly that."""
        from utk_curio.backend.app.execution.code_references import STACKED_DATASET, reference_text

        chip = contracts.render_template("{{inputs.stacked}}")
        assert chip == reference_text(STACKED_DATASET) == "[!! inputs !!]"
        assert f'"data": {{"name": "{chip}"}}' in prompt_text("scenarios/SKILL.md")

    def test_the_orchestration_rule_links_two_views_directly_and_a_pool_merges_selections(self):
        """An interaction edge carries selections, never data. Two views link
        directly, and so do every two of three or more views that share one
        selection, since a selection goes one hop (owner, 12-22, issue #1329
        case 4), charts that filter their rows by it among them
        (``test_filtering_charts_linked_in_pairs_e2e.py``), and charts that
        color their own selection through ``interacted``, which a direct link
        gives them back (owner, 12-22;
        ``test_keyed_selection_between_charts_e2e.py``). A Data Pool goes
        between views when selections are merged. A Simple View lights the
        rows a view linked to it selects, so it links directly too and needs
        no pool to show a selection (issue #1329 case 1). The node names are
        the manifest's labels. The interaction-edges skill, which other agents
        read, says the same, and the skills and the Node Builder's prompt say
        whose selection a chart's ``interacted`` marks."""
        def label(template_id: str) -> str:
            return contracts.render_template("{{template.label:curio.builtin/" + template_id + "}}")

        rule = prompt_text("orchestration_instruction.md")
        assert "carries selections, never data" in rule
        assert (
            "Link two views with one interaction edge between them, at least one of them a "
            f"{label('vis-vega')}, {label('autk-grammar')} or {label('vis-simple')} node."
        ) in rule
        assert "When three or more views share one selection, link every two of them." in rule
        assert (
            f"Put a {label('data-pool')} between views only when selections are merged (AND or OR): "
            "then link each view to the pool and feed the views from it."
        ) in rule
        assert "or when three or more" not in rule
        assert f"a {label('vis-simple')} must show the selection" not in rule
        assert "colors its own selection" not in rule
        skill = prompt_text("interaction-edges/SKILL.md")
        assert "when three or more share one selection, link every two of them." in skill
        assert (
            f"A {label('data-pool')} goes between visualizations only when selections are merged (AND or OR). "
            f"Each visualization is then linked to the {label('data-pool')}"
        ) in skill
        assert "or when three or more" not in skill
        assert "colors its own selection" not in skill
        assert "highlights the rows of the newest selection, made in it or in the other one" in skill
        assert 'shows the newest selection, its own included, through the column "interacted"' in skill
        chart = prompt_text("vega-lite-views/SKILL.md")
        assert "shows the rows of the newest selection, made in it or in another view, in its column \"interacted\"" in chart
        content = prompt_text("new_content_prompt.md")
        assert "in a chart an Interaction edge links to another visualization, once a selection is made in either" in content
        assert "never valid into a transformation or analysis node" in rule
        assert "ONE legitimate feedback link" not in rule
        assert "feed back into the pool" not in rule

    def test_the_widget_facts_come_from_the_runtime(self):
        """#662: the kinds a widget takes and the reference code places one by
        are the runtime's own (``WIDGET_KINDS``, ``reference_text``), and the
        prompts that teach widgets and scenarios to the node-writing agents say
        exactly that. A value several nodes read is a widget on one Python node
        that returns it, wired into each reader."""
        from utk_curio.backend.app.execution.code_references import (
            WIDGET_KINDS,
            reference_text,
        )

        kinds = contracts.render_template("{{widgets.kinds}}")
        assert kinds == ", ".join(WIDGET_KINDS[:-1]) + " or " + WIDGET_KINDS[-1]
        factor = contracts.render_template("{{widgets.reference:factor}}")
        assert factor == reference_text("factor") == "[!! factor !!]"
        with pytest.raises(contracts.PromptTemplateError, match="not a widget name"):
            contracts.render_template("{{widgets.reference:2x}}")
        python = contracts.render_template("{{template.label:curio.builtin/python-computation}}")
        widgets = prompt_text("widgets/SKILL.md")
        assert f'a "type" ({kinds})' in widgets
        assert "`[!! threshold !!]` for the widget named threshold" in widgets
        assert (
            f"A value several nodes read is a widget on one {python} node that returns it, wired into each reader."
            in widgets
        )
        scenarios = prompt_text("scenarios/SKILL.md")
        assert "## Scenarios" in scenarios and '"metadata"."copiedFrom"' in scenarios
        orchestration = prompt_text("orchestration_instruction.md")
        assert f"`{factor}` for the widget named factor" in orchestration
        assert "A value several nodes read is a widget on one Python node that returns it, wired into each reader." in (
            orchestration
        )
        assert '"duplicateOf"' in orchestration and '"copies"' in orchestration and '"values"' in orchestration
        content = prompt_text("new_content_prompt.md")
        assert f"`{factor}` for the widget named factor" in content
        assert "`[!! threshold !!]` for the widget named threshold" in prompt_text("node_build_instruction.md")
        # No page or prompt teaches the old marker form, or a shared tag, any more.
        for path in prompt_files():
            name = prompt_name(path)
            assert "$TYPE$" not in prompt_text(name), name
            assert "[!! @" not in prompt_text(name), name
            assert '"sharedTags"' not in prompt_text(name), name

    def test_no_marker_names_a_shared_tag(self):
        """A widget's value reaches another node by an edge, so no prompt field
        writes a shared tag's reference."""
        with pytest.raises(contracts.PromptTemplateError, match="which no prompt field defines"):
            contracts.render_template("{{widgets.shared:season}}")

    def test_no_page_names_the_parameter_template(self):
        """Builtin holds no Parameter template, so a page naming its label
        would stop the backend's start; every page renders without it."""
        with pytest.raises(contracts.PromptTemplateError, match="has no labelled template 'curio.builtin/parameter'"):
            contracts.render_template("{{template.label:curio.builtin/parameter}}")
        for path in prompt_files():
            assert "curio.builtin/parameter" not in path.read_text(encoding="utf-8"), prompt_name(path)

    def test_a_widget_name_that_ends_in_a_line_break_is_refused(self):
        """A marker's argument may hold a line break, and a widget name is read
        whole, as the Widgets tab reads it (``widgetChecks.cases.json``).
        Python's ``re.match`` lets a final line break through."""
        for marker in ("{{widgets.reference:factor\n}}", "{{selections.reference:picked\n}}"):
            with pytest.raises(contracts.PromptTemplateError, match="not a widget name"):
                contracts.render_template(marker)

    def test_the_note_palette_is_the_named_colors(self):
        from utk_curio.backend.app.packages.application.note_palette import NOTE_PALETTE

        palette = ", ".join(NOTE_PALETTE.colors)
        # The package-writing mode, and the post-it look the Researcher's chat
        # asks for when it has a notes package written.
        for name in ("package_build_instruction.md", "researcher_instruction.md"):
            assert f"a palette name ({palette})" in prompt_text(name), name

    def test_the_web_call_budget_is_the_egress_policys(self):
        from utk_curio.backend.app.common.egress_policy import MAX_CALLS_PER_RUN

        # The Researcher's chat, and the fact-checking skill its chat and its
        # checking mode are handed; the notes mode makes no web call of its own.
        for name in ("researcher_instruction.md", "fact-checking/SKILL.md"):
            assert f"at most {MAX_CALLS_PER_RUN} web calls per run" in prompt_text(name), name

    def test_the_rows_per_lane_are_the_candidate_cards(self):
        from utk_curio.backend.app.agents.domain import content

        rows = content._CANDIDATES_MAX_ROWS_PER_LANE
        assert f"two lanes, at most {rows} rows each" in prompt_text("discovery_instruction.md")

    def test_the_node_context_fields_are_the_composers(self):
        from utk_curio.backend.app.agents.domain import input_contract, node_context
        from utk_curio.backend.app.agents.domain.document_validation import RUNTIME_FIELDS

        text = prompt_text("new_content_prompt.md")
        assert "{" + ", ".join(node_context.RUNTIME_BLOCK_KEYS) + "}" in text
        assert f'If its "kind" is "{input_contract.KIND_SEVERAL}", ' in text
        assert f'If its "kind" is "{input_contract.KIND_GATHERED}", ' in text
        assert f'If its "kind" is "{input_contract.KIND_SINGLE}", ' in text
        # A field Curio adds to the rows is named here, so a new one fails
        # until the prompt says what it holds.
        for name in RUNTIME_FIELDS:
            assert f'"{name}"' in text, name
        with pytest.raises(contracts.PromptTemplateError, match="not_a_field"):
            contracts.render_template("{{vega.runtime_field:not_a_field}}")

    def test_the_input_kinds_and_names_are_the_runtimes(self):
        """A node reads circle k as ``input_k``: the prompt states the three
        input kinds, and no prompt teaches ``arg`` or the old chip spelling."""
        from utk_curio.backend.app.agents.domain import input_contract

        text = prompt_text("new_content_prompt.md")
        for kind in (input_contract.KIND_SINGLE, input_contract.KIND_SEVERAL, input_contract.KIND_GATHERED):
            assert f'If its "kind" is "{kind}", ' in text, kind
        assert 'If its "kind" is "list"' not in text
        # Every page and prompt, as written and as an agent reads it.
        files = prompt_files("*.md")
        texts = {}
        for path in files:
            texts[f"{prompt_name(path)}, as written"] = path.read_text(encoding="utf-8")
            texts[f"{prompt_name(path)}, as read"] = prompt_text(prompt_name(path))
        assert files and len(texts) == 2 * len(files)
        for name, rendered in texts.items():
            assert not re.search(r"(?<![\w.$])arg(?![\w$])", rendered), name
            assert not re.search(r"\[!!\s*input\s+[\d?]", rendered), name

    def test_the_package_contract_is_the_backend_contracts(self):
        from utk_curio.backend.app.packages.domain import backend_contract as bc

        fragment = prompt_text("package-contract/SKILL.md")
        assert f'"name": "<a name matching {bc.HANDLER_NAME_RE.pattern}>"' in fragment
        assert '"timeoutClass": ' + "|".join(f'"{c}"' for c in bc.TIMEOUT_CLASSES) + "}]}" in fragment
        assert f"the '{bc.PERMISSION_SERVER_CODE}' permission" in fragment
        assert f"(add '{bc.PERMISSION_SERVER_NETWORK}' if and only if" in fragment
        assert f"rides the {bc.DATA_DIR_ENV} env var" in fragment

    def test_every_package_writing_run_is_handed_the_contract_whole(self):
        """The contract is the skill ``package-contract``: each package-writing
        mode's run is handed it whole, wrapped as a skill, and its prompt no
        longer carries it."""
        from utk_curio.backend.app.agents.application import skill_runs
        from utk_curio.backend.app.agents.domain import builtin

        fragment = prompt_text("package-contract/SKILL.md")
        assert fragment.endswith(".\n") and not fragment.endswith("\n\n")
        assert fragment.startswith("## Backend contract\n\nServer-side compute follows ONE backend contract")
        coord = builtin.builtin_coord("agent.curio.node-builder")
        manifest = builtin.get_builtin_manifest(coord)
        preamble = builtin.read_prompt_text(coord, "system")
        for capability in ("package.build", "package.extend", "node.kind.author"):
            run = skill_runs.for_delegated("4242", "p", manifest, capability, {}, None, preamble)
            held = skill_runs.skills_text(run) or ""
            assert ('<skill_content name="package-contract">\n' + fragment.rstrip("\n") + "\n</skill_content>"
                    in held), capability
            assert fragment.rstrip("\n") not in builtin.read_prompt_text(coord, capability), capability
        assert "{{include:" not in prompt_path("package_build_instruction.md").read_text(encoding="utf-8")

    def test_every_vega_lite_schema_url_is_the_one_the_frontend_writes(self):
        assert contracts.render_template("{{vega.schema_url}}") == contracts.VEGA_SCHEMA_URL
        urls = re.findall(r"https://vega\.github\.io/schema/vega-lite/[^\"\\\s]+", prompt_text("default_preamble.md"))
        assert urls and set(urls) == {contracts.VEGA_SCHEMA_URL}
        # No page, prompt or skill writes the URL by hand, the skills the
        # preamble places among them: each names it by its marker.
        written = [prompt_name(path) for path in prompt_files("*.md")
                   if "vega.github.io/schema" in path.read_text(encoding="utf-8")]
        assert not written, written
        assert "{{vega.schema_url}}" in prompt_path("node-control/SKILL.md").read_text(encoding="utf-8")

    @pytest.mark.parametrize("field, ladder, skill", [
        ("vega.starter_ladder", "VEGA_STARTER_LADDER", "vega-lite-starter"),
        ("autk.starter_ladder", "AUTK_STARTER_LADDER", "autark-starter"),
    ])
    def test_a_starter_ladder_is_its_table_in_order(self, field, ladder, skill):
        rules = getattr(contracts, ladder)
        text = contracts.render_template("{{" + field + "}}")
        lines = text.splitlines()
        assert len(lines) == len(rules)
        for line, rule in zip(lines, rules):
            assert line.startswith("- ")
            condition, result = line[2:].split(" -> ", 1)
            assert result == f"{rule.produces}: {rule.description}"
            terms = condition.split(" + ")
            if rule.layers:
                layers = terms.pop(0)
                assert layers.endswith(" layer" if rule.layers.most == 1 else " layers")
                assert ("or more" in layers) == (rule.layers.most is None)
            if rule.row:
                row = terms.pop(0)
                assert row.startswith("a layer of one row with ")
                assert re.findall(r'"([^"]+)": "([^"]+)"', row) == list(rule.row)
            assert [term.split()[-1] for term in terms] == [role for role, _ in rule.columns]
            for term, (role, count) in zip(terms, rule.columns):
                # A bare role is at least one column; anything else is spelt out.
                assert (term == role) == (count.least == 1 and count.most is None)
                assert term.startswith("exactly ") == (count.most == count.least)
        assert text in prompt_text(f"{skill}/SKILL.md")

    def test_the_dtype_roles_are_the_table_in_order(self):
        text = contracts.render_template("{{starter.dtype_roles}}")
        parts = text.split("; ")
        assert len(parts) == len(contracts.DTYPE_ROLES)
        for part, entry in zip(parts, contracts.DTYPE_ROLES):
            assert part.endswith(f" {entry.role}")
            assert re.findall(r"`([^`]+)`", part) == [*entry.names, *entry.prefixes]
            assert ("starts with" in part) == bool(entry.prefixes)
        assert text in prompt_text("vega-lite-starter/SKILL.md")

    def test_the_image_facts_are_the_tables(self):
        columns = contracts.render_template("{{image.columns}}")
        assert re.findall(r'"([^"]+)"', columns) == list(contracts.IMAGE_COLUMNS)
        assert columns.endswith(f' or "{contracts.IMAGE_COLUMNS[-1]}"')
        extensions = contracts.render_template("{{image.extensions}}")
        assert re.findall(r"\.([a-z0-9]+)", extensions) == list(contracts.IMAGE_EXTENSIONS)
        threshold = contracts.render_template("{{image.threshold}}")
        assert threshold == f"{round(contracts.IMAGE_MATCH_THRESHOLD * 100)}%"
        for name in contracts.IMAGE_COLUMNS:
            assert contracts.render_template("{{image.column:" + name + "}}") == f'"{name}"'
        with pytest.raises(contracts.PromptTemplateError, match="not_a_column"):
            contracts.render_template("{{image.column:not_a_column}}")

    def test_the_simple_view_paragraph_states_the_image_rule_the_frontend_applies(self):
        text = prompt_text("default_preamble.md")
        columns = contracts.render_template("{{image.columns}}")
        threshold = contracts.render_template("{{image.threshold}}")
        extensions = contracts.render_template("{{image.extensions}}")
        thumbnail = contracts.render_template("{{image.column:thumbnail}}")
        image_url = contracts.render_template("{{image.column:image_url}}")
        paragraphs = [p for p in text.split("\n\n") if columns in p]
        assert len(paragraphs) == 1
        paragraph = paragraphs[0]
        assert f"at least {threshold} of its non-empty values are images" in paragraph
        assert f"({extensions})" in paragraph
        assert f"{image_url} is left out when {thumbnail} holds images" in paragraph
        # Every named column takes the same values: Base64 is not one column's.
        assert "or bare Base64 image bytes" in paragraph
        assert '"image_content" is raw Base64' not in text


class TestTheAutarkRenderers:
    """The schema is rendered twice: a one-line shape for refusals and a
    preamble region. Both read the vendored file, never a hand-kept copy."""

    def test_the_shape_names_every_family_and_fits_a_refusal_whole(self):
        from utk_curio.backend.app.agents.domain import document_validation as dv

        schema = contracts.load_autk_schema()
        shape = contracts.render_autk_shape(schema)
        assert "\n" not in shape
        # Every family that makes a step and that a node runs, and no other: a
        # layout and links make no step, and a refused key is not named.
        refused = {rule["key"] for rule in contracts.AUTK_NOT_RUN_YET if rule["in"] == ""}
        steps = set(contracts.autk_step_families(schema)) - refused
        assert steps >= {"compute", "data", "map", "plot"}
        for family in contracts.autk_families(schema):
            assert (f'"{family}"' in shape) is (family in steps), family
        assert f'"dataRef": "{contracts.input_table_name(0)}"' in shape
        # The whole shape survives the refusal's 600-character cut.
        assert shape in dv.validate(contracts.AUTK_TEMPLATE, "not controllable")["detail"]

    def test_the_region_names_what_the_schema_requires(self):
        schema = contracts.load_autk_schema()
        region = contracts.render_autk_region(schema, "Autark")
        assert schema["$id"] in region
        assert contracts.AUTK_TEMPLATE in region
        assert f'"{contracts.input_table_name(0)}"' in region
        # A document names one of the families that make a step a node runs.
        intro = next(line for line in region.splitlines() if "A document names at least one of" in line)
        refused = {rule["key"] for rule in contracts.AUTK_NOT_RUN_YET if rule["in"] == ""}
        steps = set(contracts.autk_step_families(schema)) - refused
        for family in contracts.autk_families(schema):
            assert (f'"{family}"' in intro) is (family in steps), family
        # Every kind of source and plot a node runs, and none it does not run yet.
        refused = {(rule["in"], rule["value"]) for rule in contracts.AUTK_NOT_RUN_YET if "value" in rule}
        for union, key, place in (("DataSourceSpec", "type", "data[]"), ("PlotSpec", "mark", "plot[]")):
            for values, _ in contracts._variants(schema, union, key):
                for value in values:
                    assert (f'"{value}"' in region) is ((place, value) not in refused), (union, value)
        # A node runs the grammar's Autark adapter alone: no line speaks of the other.
        assert [line for line in region.splitlines() if "deck.gl" in line] == []

    def test_compute_passes_listed_by_reference_are_read_through_the_gpgpu_pass(self, monkeypatch):
        from utk_curio.backend.tests._support import autk_schemas

        schema = autk_schemas.passes_by_reference(contracts.load_autk_schema())
        shape = contracts.render_autk_shape(schema)
        gpgpu = ('a compute pass needs "attributes", "dataRef" and "wgslFunction", '
                 'plus "outputColumnName" or "outputColumns"')
        assert gpgpu in shape
        region = contracts.render_autk_region(schema, "Autark")
        assert autk_schemas.GPGPU_DESCRIPTION in region
        assert f'"wgslFunction": {autk_schemas.SHADER_DESCRIPTION}' in region
        render_only = ("viewpoints", "aggregation", autk_schemas.RENDER_DESCRIPTION)
        # The render pass is no GPGPU pass: none of its fields is a pass's. A
        # node runs it, so it is read through its own reference, and named in
        # a clause and a line of its own, after the GPGPU pass's.
        assert (gpgpu + ', or, as "type": "render", "aggregation", "layers", "outputTableName" '
                'and "viewpoints"; a loader is ') in shape
        assert autk_schemas.RENDER_DESCRIPTION not in shape
        render_line = (f'  - "type": "render": {autk_schemas.RENDER_DESCRIPTION} It requires "aggregation", '
                       '"layers", "outputTableName", "type" and "viewpoints".')
        lines = region.splitlines()
        assert lines.count(render_line) == 1, region
        for line in lines:
            if line != render_line:
                assert not any(word in line for word in render_only), line
        # A node that ran no render pass would name none of it, listed by
        # reference as it is.
        not_run = {"in": "compute[]", "key": "type", "value": "render", "what": "a render pass"}
        monkeypatch.setattr(contracts, "AUTK_NOT_RUN_YET", (*contracts.AUTK_NOT_RUN_YET, not_run))
        shape = contracts.render_autk_shape(schema)
        region = contracts.render_autk_region(schema, "Autark")
        assert gpgpu + "; a loader is " in shape
        assert autk_schemas.GPGPU_DESCRIPTION in region
        for word in render_only:
            assert word not in shape
            assert word not in region

    def test_a_maps_layers_are_its_list_of_layers_though_its_list_of_regions_comes_first(self, monkeypatch):
        """A map lists its named regions as it lists its layers, each a list
        of objects of a definition of its own. The agents' document check read
        the first such list of the schema as the map's layers (autk-grammar
        5.7.4's names a map's flows before them), and refused every map as one
        with no layers. The schema here names the regions first, which a node
        runs, so both the grammar's schema and the agents' hold a list before
        the layers."""
        from utk_curio.backend.app.agents.domain import document_validation as dv

        schema = contracts.load_autk_schema()
        spec = contracts._definition(schema, "MapSpec")
        spec["properties"] = {"regions": spec["properties"]["regions"], **spec["properties"]}
        for held in (schema, contracts.autk_schema_curio_runs(schema)):
            lists = [key for key, prop in contracts._definition(held, "MapSpec")["properties"].items()
                     if "$ref" in prop.get("items", {})]
            assert lists.index("regions") < lists.index("layerRefs"), lists
            assert contracts.map_layers(held) == ("layerRefs", ["dataRef"])
        monkeypatch.setattr(contracts, "load_autk_schema", lambda: schema)
        drawn = {"map": {"layerRefs": [{"dataRef": contracts.input_table_name(0)}]}}
        assert dv.validate(contracts.AUTK_TEMPLATE, json.dumps(drawn)) == {"status": dv.STATUS_VALID}
        bare = {"map": {"layerRefs": []}}
        assert '"map.layerRefs"' in dv.validate(contracts.AUTK_TEMPLATE, json.dumps(bare))["detail"]

    def test_the_region_says_a_node_draws_every_view_arranged_by_layout_and_linked_by_links(self):
        schema = contracts.load_autk_schema()
        region = contracts.render_autk_region(schema, "Autark")
        lines = region.splitlines()
        [map_line] = [row for row in lines if row.startswith('- "map":')]
        [plot_line] = [row for row in lines if row.startswith('- "plot":')]
        # The schema's own words: a document names one of each, or several.
        assert map_line.startswith('- "map": One map, or several. Requires "layerRefs"')
        assert plot_line.startswith('- "plot": One plot, or several. Every plot requires')
        # A node draws them all, each in its pane, arranged by "layout",
        # linked by "links", and named by their ids.
        [views] = [row for row in lines if row.startswith("- A node draws every map and plot of its document")]
        for word in ('"layout"', '"links"', '"id"', "pane"):
            assert word in views, word
        # "layout" and "links", each with every field the schema gives it, in
        # the schema's words but for two of a link's, which offer what a node
        # does not run: a link to another plot, and one that hides rows.
        definitions = schema.get("definitions") or schema.get("$defs")
        links_run = {"action": '"highlight", the default.', "target": 'The "id" of the map.'}
        assert set(links_run) <= set(definitions["LinkSpec"]["properties"])
        for key, definition, run in (("layout", "LayoutSpec", {}), ("links", "LinkSpec", links_run)):
            [line] = [row for row in lines if row.startswith(f'- "{key}":')]
            assert "Read by the" not in line and "arrangeViews" not in line, line
            at = lines.index(line)
            fields = definitions[definition]["properties"]
            assert lines[at + 1:at + 1 + len(fields)] == [
                f'  - "{name}": {run.get(name, field["description"])}' for name, field in fields.items()
            ]
        [links] = [row for row in lines if row.startswith('- "links":')]
        assert "a plot to a layer of a map" in links and "another plot" not in links and "filter" not in links, links
        autark = prompt_text("autark/SKILL.md")
        for line in (map_line, plot_line, views):
            assert line in autark
        assert "draws one view" not in autark

    def test_the_preamble_fills_every_field_and_names_no_retired_node(self):
        text = prompt_text("default_preamble.md")
        assert "{{" not in text
        assert "AUTK_MAP" not in text
        assert "initialView" not in text


def _manifest() -> dict:
    return json.loads((REPO_ROOT / contracts.BUILTIN_MANIFEST).read_text(encoding="utf-8"))


def _trill() -> dict:
    return json.loads((REPO_ROOT / contracts.TRILL_SCHEMA).read_text(encoding="utf-8"))


#: The node vocabulary the preamble used before its lists were generated, and
#: the Python node's enum name since its id became python-computation. No
#: prompt names a node by them any more.
_LEGACY_NAMES = (
    "DATA_LOADING", "DATA_EXPORT", "DATA_TRANSFORMATION", "COMPUTATION_ANALYSIS",
    "PYTHON_COMPUTATION", "VIS_VEGA", "VIS_SIMPLE", "DATA_POOL", "MERGE_FLOW", "AUTK_GRAMMAR",
)


class TestThePreambleVocabulary:
    def test_every_list_names_every_template_by_label(self):
        manifest = _manifest()
        lists = contracts.builtin_lists(manifest)
        labels = [t["label"] for t in manifest["templates"]]
        for key in ("builtin.nodes", "builtin.control", "builtin.inputs", "builtin.outputs"):
            assert [line.split(":", 1)[0] for line in lists[key].splitlines()] == [f"- {l}" for l in labels], key

    def test_each_row_reads_its_template(self):
        manifest = _manifest()
        lists = contracts.builtin_lists(manifest)
        by_label = {t["label"]: t for t in manifest["templates"]}
        vega = by_label["Vega-Lite"]
        assert f"- Vega-Lite: {vega['description']}" in lists["builtin.nodes"].splitlines()
        assert "- Vega-Lite: controllable through grammar." in lists["builtin.control"]
        assert "- JS Computation: controllable through JavaScript code." in lists["builtin.control"]
        assert "- Data Export: controllable through python code." in lists["builtin.control"]
        # A loader can read values from the nodes wired into it, so it takes
        # every kind; a Note takes none.
        assert "- Data Loading: DATAFRAME, GEODATAFRAME, VALUE, LIST, JSON, RASTER" in lists["builtin.inputs"]
        assert "- Note: no input supported" in lists["builtin.inputs"]
        # Vega-Lite takes a GeoDataFrame, which the hand-kept list said it did not.
        assert "- Vega-Lite: DATAFRAME, GEODATAFRAME" in lists["builtin.inputs"]
        assert "- Data Loading: any number" in lists["builtin.input_count"].splitlines()
        assert not any(line.startswith("- Note:") for line in lists["builtin.input_count"].splitlines())
        assert lists["builtin.interaction"].splitlines() == [
            f"- {t['label']}" for t in manifest["templates"] if t.get("bidirectional")
        ]

    def test_an_input_count_is_the_connections_a_node_accepts(self):
        # One input port takes its declared maximum: a "[1,n]" port grows a
        # circle per edge on the canvas, up to a bounded "[1,k]" port's k.
        # Named ports take one edge each. No template is special-cased by id
        # any more: the Merge Flow and its slots left with #662.
        from utk_curio.backend.app.packages.application.templates import input_capacity

        lists = contracts.builtin_lists(_manifest())
        counts = dict(line[2:].split(": ", 1) for line in lists["builtin.input_count"].splitlines())
        assert counts["Python Computation"] == "any number"
        assert counts["JS Computation"] == "any number"
        assert counts["Vega-Lite"] == "any number"
        assert counts["Autark"] == "any number"
        # Simple View shows several inputs as a Data Pool does, a tab each
        # (komar41's #1329, case 7).
        assert counts["Data Pool"] == "any number"
        assert counts["Simple View"] == "any number"
        assert counts["Data Summary"] == "1"
        assert counts["Spatial Join"] == "2"
        assert "Merge Flow" not in counts
        assert input_capacity(1, "[1,n]") is None
        assert input_capacity(1, "[1,2]") == 2
        assert input_capacity(1, "1") == 1
        assert input_capacity(2) == 2
        assert input_capacity(2, None) == 2

    def test_the_lists_name_no_template_id(self):
        # The run's roster is the authority on ids; a list to copy them from
        # is how a Dataflow Builder once looped on a refused id.
        for text in contracts.builtin_lists(_manifest()).values():
            assert "curio.builtin/" not in text

    def test_no_prompt_names_a_node_by_its_legacy_name(self):
        # Every page and prompt, as written and as an agent reads it.
        files = prompt_files("*.md")
        assert files
        for path in files:
            name = prompt_name(path)
            for how, text in (("as written", path.read_text(encoding="utf-8")), ("as read", prompt_text(name))):
                found = re.findall(r"\b(" + "|".join(_LEGACY_NAMES) + r")\b", text)
                assert not found, f"{name}, {how}, names {sorted(set(found))}"


class TestTheTrillBlock:
    def test_it_is_the_schemas_shape_for_the_fields_agents_use(self):
        block = json.loads(contracts.render_trill_block(_trill()))
        dataflow = block["properties"]["dataflow"]
        assert list(dataflow["properties"]) == list(contracts.TRILL_PROMPT_FIELDS["dataflowBase"])
        node = dataflow["properties"]["nodes"]["items"]
        edge = dataflow["properties"]["edges"]["items"]
        assert list(node["properties"]) == list(contracts.TRILL_PROMPT_FIELDS["node"])
        assert list(edge["properties"]) == list(contracts.TRILL_PROMPT_FIELDS["edge"])
        assert node["required"] == ["id", "type", "x", "y"]
        # A node's type is a template id, in the schema's own grammar.
        assert node["properties"]["type"]["pattern"] == _trill()["$defs"]["nodeTypeRef"]["pattern"]
        assert edge["properties"]["type"]["enum"] == ["Interaction"]

    def test_a_scenario_shows_what_an_agent_reads_and_writes(self):
        # #662: not where its box sits on the canvas or where it came from.
        block = json.loads(contracts.render_trill_block(_trill()))
        scenario = block["properties"]["dataflow"]["properties"]["scenarios"]["items"]
        assert list(scenario["properties"]) == list(contracts.TRILL_PROMPT_FIELDS["scenario"])
        assert scenario["required"] == ["id", "name", "color", "nodes"]

    def test_a_nodes_widgets_and_lineage_show_what_an_agent_writes(self):
        # #662: the widgets a node declares, in the schema's own shape, and the
        # lineage a copy carries.
        from utk_curio.backend.app.execution.code_references import WIDGET_KINDS

        block = json.loads(contracts.render_trill_block(_trill()))
        node = block["properties"]["dataflow"]["properties"]["nodes"]["items"]
        metadata = node["properties"]["metadata"]
        assert list(metadata["properties"]) == list(contracts.TRILL_PROMPT_FIELDS["nodeMetadata"])
        widget = metadata["properties"]["widgets"]["items"]
        assert list(widget["properties"]) == list(_trill()["$defs"]["widget"]["properties"])
        assert widget["properties"]["type"]["enum"] == list(WIDGET_KINDS)
        assert widget["required"] == ["name", "type"]
        assert metadata["properties"]["copiedFrom"] == {"type": "array", "items": {"type": "string"}}

    def test_it_carries_no_field_the_format_does_not_have(self):
        text = contracts.render_trill_block(_trill())
        for phantom in ('"annotations"', '"Data"', '"warnings"'):
            assert phantom not in text, phantom
        # A Spatial Join's operation and output are its widgets: the setting
        # it kept before, the one place "predicate" and "output" were fields,
        # is no field of a node's metadata the block shows.
        block = json.loads(text)
        metadata = block["properties"]["dataflow"]["properties"]["nodes"]["items"]["properties"]["metadata"]
        assert "spatialJoin" not in metadata["properties"]
        assert '"predicate"' not in text and '"output"' not in text
        assert "description" not in text

    def test_the_preamble_carries_it(self):
        assert contracts.render_trill_block(_trill()) in prompt_text("default_preamble.md")

    def test_the_worked_examples_are_valid_trill(self):
        # The worked examples teach the format, so each has to satisfy the
        # block the preamble shows, and wire several inputs into one node the
        # way the preamble says to: each edge on its own input circle, "in",
        # "in_1", ... in connection order, with no Merge Flow between (#662).
        from jsonschema import Draft202012Validator

        from utk_curio.backend.app.agents.application.turns import examples
        from utk_curio.backend.app.execution.workflow_spec import slot_handle_id

        package = _manifest()["id"].split("@")[0]
        one_port = {
            f"{package}/{t['id']}" for t in _manifest()["templates"]
            if len(t.get("inputPorts") or []) == 1
        }
        block = json.loads(contracts.render_trill_block(_trill()))
        used = [entry for entry in examples.read_index() if entry.section == examples.USED]
        assert used, "the index lists no Used dataflow; this test would be vacuous"
        fan_in_edges = []
        for entry in used:
            example = json.loads(entry.path.read_text(encoding="utf-8"))
            assert [e.message for e in Draft202012Validator(block).iter_errors(example)] == [], entry.target
            types = {n["id"]: re.sub(r"@\d+$", "", n["type"]) for n in example["dataflow"]["nodes"]}
            assert "curio.builtin/merge-flow" not in types.values(), entry.target
            into: dict[str, list[dict]] = {}
            for e in example["dataflow"]["edges"]:
                if e.get("type") != "Interaction":
                    into.setdefault(e["target"], []).append(e)
            for target, edges in into.items():
                if len(edges) < 2 or types.get(target) not in one_port:
                    continue
                handles = sorted(str(e.get("targetHandle")) for e in edges)
                assert handles == sorted(slot_handle_id(k) for k in range(len(edges))), (entry.target, target, handles)
                fan_in_edges += edges
        assert fan_in_edges, "no Used example wires several inputs into one node"
