"""Every shipped agent's prompt files and skills exist and are packaged.

The agents Curio ships read their prompts from files in ``agents/``: each
agent's own in its folder, ``agents/<id>@<major>/prompts/``, and the pages
they share from the base entry, ``agents/agent.curio.builtin@1/``. The
preamble places the skills Curio ships, ``skills/<name>/SKILL.md``.
``read_prompt_text`` returns ``None`` for a missing file, so a rename or a
packaging gap costs an agent its entire system and task prompt with no
symptom except worse answers and a logged error.

That is not hypothetical: an sdist once shipped every agent promptless, its
shared prompts left out of ``MANIFEST.in``, while the repo checkout worked
perfectly.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.domain import agent_text, builtin
from utk_curio.backend.tests._support.prompt_files import prompt_files, prompt_name, prompt_path, prompt_text

REPO_ROOT = Path(__file__).resolve().parents[4]


class TestPromptFilesResolve:
    @pytest.mark.parametrize("m", builtin.list_builtin_manifests(), ids=lambda m: m.agent_id)
    def test_every_declared_prompt_file_exists(self, m):
        for asset in m.prompts.values():
            path = (
                agent_text.page_file(asset.shared) if asset.shared
                else builtin.agents_dir() / m.dir_name / asset.path
            )
            assert path.is_file(), f"{m.agent_id} names {asset.path!r}, which is not at {path}"

    @pytest.mark.parametrize("m", builtin.list_builtin_manifests(), ids=lambda m: m.agent_id)
    def test_every_agent_materializes_with_prompt_bytes(self, m):
        coord = m.dir_name
        for name in m.prompts:
            text = builtin.read_prompt_text(coord, name)
            assert text, f"{coord} resolved no {name} prompt"

    def test_every_skill_the_preamble_places_is_a_skill_curio_ships(self):
        """Each ``{{skill:<name>}}`` of the preamble names a folder of
        ``skills/`` whose ``SKILL.md`` is there, and an agent reads its body:
        the preamble places the core three, and the agents' manifests name
        every other skill Curio ships."""
        from utk_curio.backend.app.agents.domain import skills

        written = agent_text.page_file(builtin.PREAMBLE_FILE).read_text(encoding="utf-8")
        placed = re.findall(r"\{\{skill:([^{}]+)\}\}", written)
        assert sorted(placed) == ["compatibility", "node-control", "nodes"], placed
        shipped = [folder.name for folder in skills.shipped_folders()]
        assert len(shipped) == 26, shipped
        named = {name for m in builtin.list_builtin_manifests() for name in (m.skills or ())}
        assert sorted(set(placed) | named) == shipped
        for name in shipped:
            assert skills.shipped_skill_file(name).is_file(), name
            assert agent_text.skill_text(name).startswith("## "), name


#: Which instruction a call of each card with modes reads: a chat message
#: carries no capability and reads the chat prompt, and a delegated call reads
#: its capability's mode, else the chat prompt. Every call composes the shared
#: preamble with exactly one of these. The Node Builder and the Researcher
#: took other agents over; the Evaluator's mode is the builders' check of the
#: code they write.
PROMPT_TABLE = {
    "agent.curio.node-builder": {
        None: "node_build_instruction.md",
        "node.build": "node_build_instruction.md",
        "dataset.fetch.author": "node_build_instruction.md",
        "node.content.generate": "new_content_prompt.md",
        "package.recommend": "package_recommendation_instruction.md",
        "package.build": "package_build_instruction.md",
        "package.extend": "package_build_instruction.md",
        "node.kind.author": "package_build_instruction.md",
    },
    "agent.curio.researcher": {
        None: "researcher_instruction.md",
        "research.notes.compose": "researcher_notes_instruction.md",
        "research.verify": "research_instruction.md",
    },
    "agent.curio.generated-content-evaluator": {
        None: "evaluator_instruction.md",
        "content.quality.evaluate": "evaluate_generated_content_prompt.md",
    },
}

#: Any account key: nothing is installed, so every read is the roster's.
_KEY = "5151"


def _file(filename: str) -> str:
    """The page or prompt *filename*, rendered from its source now."""
    return agent_text.render(prompt_path(filename))


class TestWhichPromptRuns:
    """The table in code, read the way a run reads it (``turns/prompts``)."""

    @pytest.mark.parametrize("agent_id", sorted(PROMPT_TABLE))
    def test_a_chat_and_each_capability_read_the_prompt_the_table_names(self, agent_id, tmp_curio):
        from utk_curio.backend.app.agents.application.turns import prompts

        coord = builtin.builtin_coord(agent_id)
        m = builtin.get_builtin_manifest(coord)
        assert set(PROMPT_TABLE[agent_id]) - {None} == set(m.capability_ids)
        for capability, filename in PROMPT_TABLE[agent_id].items():
            text = prompts._resolve_instruction_text(_KEY, coord, capability=capability)
            assert text == _file(filename), (agent_id, capability, filename)
        assert prompts._resolve_prompt_text(_KEY, coord, "system") == _file(builtin.PREAMBLE_FILE)

    def test_content_on_an_autark_node_reads_the_autark_prompt(self, tmp_curio):
        from utk_curio.backend.app.agents.application import reply_schemas
        from utk_curio.backend.app.agents.application.turns import prompts

        coord = builtin.builtin_coord("agent.curio.node-builder")
        text = prompts._resolve_prompt_text(_KEY, coord, reply_schemas.AUTK_PROMPT_KEY)
        assert text == _file("new_content_autk_prompt.md")
        # Only the Node Builder writes node content, so only it has one.
        holders = {m.agent_id for m in builtin.list_builtin_manifests()
                   if reply_schemas.AUTK_PROMPT_KEY in m.prompts}
        assert holders == {"agent.curio.node-builder"}


def _held(coord: str, capability: str | None = None) -> str:
    """What a run of *coord* holds of its agent text beyond the preamble: the
    skills it is handed, each wrapped as its system turn carries them, then
    its instruction. The chat on the canvas when *capability* is None, else
    a delegated run of *capability*."""
    from utk_curio.backend.app.agents.application import skill_runs

    m = builtin.get_builtin_manifest(coord)
    preamble = builtin.read_prompt_text(coord, "system")
    if capability is None:
        run = skill_runs.for_chat(_KEY, "p", m, None, {"kind": "canvas"}, preamble, [])
        key = "instruction"
    else:
        run = skill_runs.for_delegated(_KEY, "p", m, capability, {}, None, preamble)
        key = m.capability(capability).instruction or "instruction"
    instruction = builtin.read_prompt_text(coord, key)
    assert instruction, (coord, key)
    return f"{skill_runs.skills_text(run) or ''}\n\n{instruction}"


def _skill_lines(name: str) -> list[str]:
    """The lines of the skill *name*'s body as written, its headings and
    blank lines left out."""
    from utk_curio.backend.app.agents.domain import skills

    body = skills.parse(skills.skills_dir() / name).body
    return [line for line in body.splitlines() if line.strip() and not line.startswith("#")]


class TestTheResearchersCheckingRules:
    def test_they_are_written_once_and_both_researcher_runs_hold_them(self):
        from utk_curio.backend.app.common.egress_policy import MAX_CALLS_PER_RUN

        fragment = prompt_path("fact-checking/SKILL.md")
        lines = _skill_lines("fact-checking")
        assert len(lines) == 4, "verify first, a failure is a finding, the labels, the budget"
        # One skill holds them: no page, prompt or other skill repeats a line
        # of them, and no Researcher prompt includes a page of them.
        for path in prompt_files("*.md"):
            if path != fragment:
                text = path.read_text(encoding="utf-8")
                assert not [line for line in lines if line in text], prompt_name(path)
        for prompt in ("research_instruction.md", "researcher_instruction.md"):
            assert "{{include:" not in prompt_path(prompt).read_text(encoding="utf-8"), prompt
        # Both runs hold them whole, once, as read: the chat and the mode are
        # each handed the skill.
        rules = prompt_text("fact-checking/SKILL.md").rstrip("\n")
        coord = builtin.builtin_coord("agent.curio.researcher")
        chat = _held(coord)
        mode = _held(coord, "research.verify")
        assert chat.count(rules) == 1
        assert mode.count(rules) == 1
        low = rules.lower()
        assert "verify before you assert" in low
        assert "report failure to verify as a finding" in low
        for label in ("VERIFIED", "REPORTED", "UNVERIFIED"):
            assert label in rules
        assert f"at most {MAX_CALLS_PER_RUN} web calls per run" in rules
        # Findings first, one per line, stays in the mode: the chat answers
        # in prose.
        assert "findings first, one per line" in mode.lower()
        assert "findings first, one per line" not in chat.lower()
        # The notes mode checks nothing, so it carries none of them.
        notes = _held(coord, "research.notes.compose")
        assert notes and rules not in notes


class TestTheResearchersNotesRules:
    def test_they_are_written_once_and_both_notes_runs_hold_them(self):
        """The notes format and how a chat places notes, written once, in the
        skill ``research-notes``: the chat that answers a web question with
        notes and the mode that composes notes from search results are each
        handed it."""
        fragment = prompt_path("research-notes/SKILL.md")
        lines = _skill_lines("research-notes")
        assert len(lines) == 9, (
            "the pattern, the question note, the answer notes, the markdown, one note per finding, "
            "then placing them: the ladder for their template, REUSE, ENLIST and AUTHOR"
        )
        # One skill holds them: no page, prompt or other skill repeats a line
        # of them, and no notes prompt includes a page of them.
        for path in prompt_files("*.md"):
            if path != fragment:
                text = path.read_text(encoding="utf-8")
                assert not [line for line in lines if line in text], prompt_name(path)
        for prompt in ("researcher_instruction.md", "researcher_notes_instruction.md"):
            assert "{{include:" not in prompt_path(prompt).read_text(encoding="utf-8"), prompt
        # Both runs hold them whole, once, as read.
        rules = prompt_text("research-notes/SKILL.md").rstrip("\n")
        coord = builtin.builtin_coord("agent.curio.researcher")
        chat = _held(coord)
        mode = _held(coord, "research.notes.compose")
        assert chat.count(rules) == 1
        assert mode.count(rules) == 1
        low = rules.lower()
        assert "yellow note carrying the user's question verbatim" in low
        assert "one green note per answer" in low
        assert "as clean markdown" in low
        assert "one note per finding" in low
        assert "never invent facts" in low
        # How a chat places them, in the ladder's order: the Note, an
        # enlisted package, a notes package delegated to be written.
        assert "\n### placing notes\n" in low
        placing = low.split("\n### placing notes\n", 1)[1]
        assert "a chat that places notes with its tools" in placing
        starts = [placing.index(rung) for rung in ("\n1. reuse.", "\n2. enlist.", "\n3. author.")]
        assert starts == sorted(starts)


class TestTheRecommendationMode:
    def test_it_asks_for_no_tool(self):
        """It runs only as a delegate, with no tools: it names no tool a run
        could call and shows no request syntax, and says to reply in text."""
        from utk_curio.backend.app.agents.application.tools import REGISTRY

        text = builtin.read_prompt_text(builtin.builtin_coord("agent.curio.node-builder"), "package.recommend")
        assert text, "the Node Builder has no package.recommend prompt"
        named = sorted(t for t in REGISTRY if re.search(rf"(?<![\w.]){re.escape(t)}(?![\w])", text))
        assert named == []
        for syntax in ("toolRequest", "delegateRequest", "curio.v1", "```"):
            assert syntax not in text, syntax
        assert "never with a tool request" in text
        assert '"existingPackages"' in text


class TestTheJsonModes:
    @pytest.mark.parametrize("agent_id, capability", [
        ("agent.curio.node-builder", "package.build"),
        ("agent.curio.researcher", "research.notes.compose"),
    ])
    def test_a_mode_that_answers_in_json_asks_for_no_tool(self, agent_id, capability):
        """Each runs only as a delegate, with no tools, and answers in one
        JSON object the runtime turns into reviewed proposals: it names no
        tool a run could call and shows no request syntax."""
        from utk_curio.backend.app.agents.application.tools import REGISTRY

        text = builtin.read_prompt_text(builtin.builtin_coord(agent_id), capability)
        assert text, (agent_id, capability)
        named = sorted(t for t in REGISTRY if re.search(rf"(?<![\w.]){re.escape(t)}(?![\w])", text))
        assert named == [], (agent_id, capability)
        for syntax in ("toolRequest", "delegateRequest", "curio.v1"):
            assert syntax not in text, (agent_id, capability, syntax)
        assert "EXACTLY ONE JSON object" in text


class TestUserOwnedValuesStayOutOfPrompts:
    """A value the user owns is a catalog setting, rendered into the run that
    reads it. A copy in a prompt file would be a second source that edits in
    the Agent Catalog never reach."""

    def test_no_prompt_file_carries_a_keyword_type(self):
        """The keyword types Curio ships are one page, the setting's default
        as its one json block; no other page or prompt carries one, neither
        as the configuration slot renders it nor by its description."""
        from utk_curio.backend.app.agents.domain import agent_text, contracts

        default = contracts.KEYWORD_TYPES.default
        lines = set(contracts.KEYWORD_TYPES.render(default).splitlines())
        descriptions = [entry["description"] for entry in default]
        home = prompt_path(contracts.KEYWORD_TYPES_PAGE)
        assert agent_text.json_block(prompt_text(home.name), home.name) == default
        files = prompt_files("*.md")
        assert home in files
        for path in files:
            name = prompt_name(path)
            for how, text in (("as written", path.read_text(encoding="utf-8")), ("as read", prompt_text(name))):
                found = lines & set(text.splitlines())
                assert not found, f"{name}, {how}, carries keyword types: {sorted(found)[:2]}"
                carried = [description for description in descriptions if description in text]
                assert path == home or not carried, f"{name}, {how}, carries keyword types: {carried[:2]}"


class TestPromptsArePackaged:
    """The declarations that carry ``agents/`` and ``skills/``, every page,
    prompt and skill the agents read, their nested folders included, into a
    built distribution and the image.

    Asserted against the packaging config, which keeps this quick;
    ``test_scripts/test_pip_wheel_layout.py`` builds the sdist and the wheel
    and reads every page, prompt and skill from an install.
    """

    @pytest.mark.parametrize("folder", ["agents", "skills"])
    def test_manifest_in_includes_the_prompts(self, folder):
        manifest = (REPO_ROOT / "MANIFEST.in").read_text(encoding="utf-8")
        assert re.search(rf"^recursive-include\s+{folder}\s+\*\s*$", manifest, re.MULTILINE), (
            f"MANIFEST.in must carry {folder}/, every file in every folder of it, into the sdist"
        )

    @pytest.mark.parametrize("folder", ["agents", "skills"])
    def test_the_wheel_carries_them(self, folder):
        from utk_curio import shipped

        setup = (REPO_ROOT / "setup.py").read_text(encoding="utf-8")
        assert re.search(rf"^SHIPPED_FOLDERS = \([^)]*\"{folder}\"", setup, re.MULTILINE), (
            f"setup.py must put {folder}/ in the wheel, or it ships without it even when the sdist has it"
        )
        assert folder in shipped.FOLDERS, f"utk_curio/shipped.py must find {folder}/ beside the code or in the wheel"
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        assert re.search(r"^include-package-data\s*=\s*true\s*$", pyproject, re.MULTILINE), (
            f"the wheel takes {folder}/'s files from the sdist as package data"
        )


class TestMissingPromptIsLoud:
    def test_a_missing_file_is_logged_rather_than_silently_none(self, caplog, monkeypatch, tmp_path):
        coord = builtin.list_builtin_manifests()[0].dir_name
        # The preamble every agent shares, a page of the base entry: its
        # manifest lists it, and its file is gone.
        base = tmp_path / "base"
        shutil.copytree(agent_text.base_dir(), base, ignore=shutil.ignore_patterns("*.md"))
        monkeypatch.setattr(agent_text, "base_dir", lambda: base)

        with caplog.at_level("ERROR"):
            assert builtin.read_prompt_text(coord, "system") is None

        assert any(
            "curio:default_preamble.md" in r.getMessage() and "agents/" in r.getMessage() for r in caplog.records
        ), "a missing prompt file must say so; silence is how this shipped"
        # The agent's own instruction, from its folder in agents/.
        caplog.clear()
        shutil.copytree(builtin.agents_dir(), tmp_path / "agents", ignore=shutil.ignore_patterns("*.md"))
        monkeypatch.setattr(builtin, "agents_dir", lambda: tmp_path / "agents")

        with caplog.at_level("ERROR"):
            assert builtin.read_prompt_text(coord, "instruction") is None

        assert any("agents/" in r.getMessage() for r in caplog.records), (
            "a missing prompt file must say so; silence is how this shipped"
        )
