"""The published schema and the import validator have to agree.

`docs/schemas/agent-package.v1.json` is what an agent author writes against, and
`agents/manifest.py` is what decides whether their upload is accepted. Where the
two disagree, the schema is the one people trust and the validator is the one
that answers, so a manifest can validate green locally and 400 at import with no
explanation.

Three ways they had drifted:

- `requiresAgents` was parsed and constrained by the validator (each entry must
  also be in `delegatesTo`) and absent from the schema entirely.
- `tools[].id` was `{type: string, minLength: 1}` in the schema and a dotted
  capability grammar in the validator, so a plain `"web"` passed the schema and
  was refused at import.
- The prompt `path` pattern allowed `/etc/passwd` and `../x` while its own
  description said it must not, because the rule lived in the prose.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.domain.manifest import (
    AGENT_ID_RE,
    CAPABILITY_ID_RE,
    VERSION_RE,
    AgentManifestError,
    ToolRequirement,
)
from utk_curio.backend.app.agents.domain.tool_names import TOOL_ID_RE

SCHEMA = json.loads(
    (Path(__file__).resolve().parents[4] / "docs/schemas/agent-package.v1.json")
    .read_text(encoding="utf-8")
)
PROPS = SCHEMA["properties"]


def _id_patterns(node) -> list[str]:
    """Every pattern in the schema that is an agent id's: one starting ``^agent``."""
    found = []
    if isinstance(node, dict):
        pattern = node.get("pattern")
        if isinstance(pattern, str) and pattern.startswith("^agent"):
            found.append(pattern)
        for value in node.values():
            found.extend(_id_patterns(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_id_patterns(value))
    return found


class TestRequiredNameAndVersion:
    """#482: the schema requires ``name``, and the validator refuses a
    manifest without one; the two version grammars are the same."""

    def test_name_is_required_by_both(self):
        assert "name" in SCHEMA["required"]

    def test_the_version_grammar_matches(self):
        assert PROPS["version"]["pattern"] == VERSION_RE.pattern

    def test_every_agent_id_grammar_matches(self):
        # The id, delegatesTo's two forms and requiresAgents.
        patterns = _id_patterns(SCHEMA)
        assert len(patterns) == 4
        assert set(patterns) == {AGENT_ID_RE.pattern}


class TestRequiresAgents:
    def test_the_schema_declares_it(self):
        assert "requiresAgents" in PROPS, (
            "the validator parses requiresAgents; an author reading the schema "
            "has no way to learn the field exists"
        )

    def test_the_subset_rule_is_written_down(self):
        text = PROPS["requiresAgents"]["description"].lower()
        assert "delegatesto" in text, (
            "the validator refuses an entry that is not also in delegatesTo, "
            "which is the rule an author is most likely to trip"
        )


class TestToolIds:
    """A tool of Curio's has a capability id's form, and a package's tool is
    ``<packageId>/<toolId>``."""

    def test_the_schema_uses_the_validator_grammar(self):
        pattern = PROPS["tools"]["items"]["properties"]["id"].get("pattern")
        assert pattern == TOOL_ID_RE.pattern
        assert CAPABILITY_ID_RE.pattern.strip("^$") in pattern

    @pytest.mark.parametrize("bad", ["web", "Web.Search", "web_search", "web."])
    def test_ids_the_validator_refuses_fail_the_schema_pattern(self, bad):
        import re

        assert not re.match(PROPS["tools"]["items"]["properties"]["id"]["pattern"], bad)
        assert not CAPABILITY_ID_RE.match(bad)
        with pytest.raises(AgentManifestError):
            ToolRequirement.from_json({"id": bad}, where="tools[0]")

    @pytest.mark.parametrize("good", ["web.search", "node.content.write"])
    def test_real_tool_ids_pass_both(self, good):
        import re

        assert re.match(PROPS["tools"]["items"]["properties"]["id"]["pattern"], good)
        assert CAPABILITY_ID_RE.match(good)
        assert ToolRequirement.from_json({"id": good}, where="tools[0]").id == good

    @pytest.mark.parametrize("bad", [
        "trees/count", "city.trees/", "/count", "city.trees/count/all", "city.trees/Count", "city.trees/tree_count",
        "city.trees@1/count", "city_parks.trees/count", "city.trees/count@1", "../city.trees/count",
    ])
    def test_a_packages_tool_named_wrongly_fails_both(self, bad):
        import re

        assert not re.match(PROPS["tools"]["items"]["properties"]["id"]["pattern"], bad)
        with pytest.raises(AgentManifestError, match="<packageId>/<toolId>"):
            ToolRequirement.from_json({"id": bad}, where="tools[0]")

    @pytest.mark.parametrize("good", ["city.trees/count", "ai.utk.street-trees/count-2", "com.mdlab.trees/a"])
    def test_a_packages_tool_passes_both(self, good):
        import re

        assert re.match(PROPS["tools"]["items"]["properties"]["id"]["pattern"], good)
        assert ToolRequirement.from_json({"id": good, "required": True}, where="tools[0]").id == good


class TestPromptPaths:
    def _pattern(self) -> str:
        prompts = PROPS["prompts"]
        entry = prompts.get("additionalProperties") or prompts.get("properties")
        if "properties" in entry:
            return entry["properties"]["path"]["pattern"]
        for value in entry.values():
            if isinstance(value, dict) and "properties" in value:
                return value["properties"]["path"]["pattern"]
        raise AssertionError("no prompt path pattern in the schema")

    @pytest.mark.parametrize("bad", ["/etc/passwd", "-rf", "/abs.txt"])
    def test_escapes_the_validator_refuses_fail_the_pattern(self, bad):
        import re

        assert not re.match(self._pattern(), bad)

    def test_the_upload_path_convention_is_documented(self):
        prompts = PROPS["prompts"]
        entry = prompts.get("additionalProperties") or prompts.get("properties")
        blob = json.dumps(entry).lower()
        assert "prompts/" in blob, (
            "the only import UI writes every prompt as prompts/<name>.txt, so a "
            "manifest naming anything else cannot be imported through it"
        )


class TestReservedFields:
    @pytest.mark.parametrize("name", ["contracts", "configuration"])
    def test_fields_the_validator_ignores_say_so(self, name):
        assert "reserved" in PROPS[name]["description"].lower(), (
            f"{name} is in the schema but never read by parse_agent_manifest; "
            "saying so stops an author from relying on it"
        )


class TestModesAndScopedDelegates:
    """A capability can be a mode, and a delegatesTo entry can name the
    capabilities it delegates. The schema has to accept every manifest Curio
    ships, since those use both."""

    def test_every_builtin_manifest_validates_against_the_schema(self):
        from jsonschema import Draft202012Validator

        from utk_curio.backend.app.agents.domain import builtin

        validator = Draft202012Validator(SCHEMA)
        manifests = builtin.list_builtin_manifests()
        assert len(manifests) == 9
        for m in manifests:
            errors = [e.message for e in validator.iter_errors(builtin.manifest_dict(m.dir_name))]
            assert not errors, (m.agent_id, errors[:3])

    def test_the_mode_fields_are_declared(self):
        declared = PROPS["capabilities"]["items"]["properties"]
        assert {"instruction", "reads", "requiredConfig"} <= set(declared)

    def test_a_scoped_entry_uses_the_capability_grammar(self):
        (plain, scoped) = PROPS["delegatesTo"]["items"]["oneOf"]
        assert plain["type"] == "string"
        assert scoped["properties"]["capabilities"]["items"]["pattern"] == CAPABILITY_ID_RE.pattern
