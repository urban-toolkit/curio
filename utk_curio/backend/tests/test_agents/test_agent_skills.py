"""Skills in the Skill Catalog, and the skills an account adds to an agent or removes from it.

An account changes an agent's skills in the agent's details: **Add skill**,
**Remove** and **Restore**, kept in ``.curio/users/<key>/agent-skills.json``
(``infrastructure/agent_skills.py``) and read when each run starts, as the
model chosen for the agent is, so a run's catalog and the skills it is handed
follow them. The core skills and the skills an agent's instruction or one of
its modes names as its own cannot be removed, a hosted guest may change
nothing, and a chat message that starts with ``/<name>`` hands that skill to
its run. The skills listing names what each skill serves and the agents that
use it, then the skills of the packages the account reaches. Runs go through
the scripted provider (``testing_provider``).

What Curio ships is read from its files, ``skills/``, the packages' ``skills/``
and the agents' manifests, so a skill added there moves no expectation here.
New names are read inside each test, so this module imports on a checkout
without them and each test fails on its own.
"""

from __future__ import annotations

import json
import os
import re
import stat
from unittest.mock import patch

import pytest

from utk_curio import shipped
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support.agent_routes import _auth

NB = "agent.curio.node-builder@1"
DF = "agent.curio.dataset-finder@1"
RS = "agent.curio.researcher@1"
PLANNER = "agent.curio.dataflow-planner@1"
CORE = ["compatibility", "node-control", "nodes"]
VEGA = "curio.builtin/vis-vega"
CA = "curio.builtin/python-computation"
#: The owner's what-if (11-03): its words are ones ``scenarios`` names in its ``curio-asks``.
WHAT_IF = "What if the speed limit dropped to 20?"


# --- What Curio ships, read from its files -----------------------------------------


def _shipped_skills() -> list[str]:
    """Every skill Curio ships, by name: each folder of ``skills/`` that holds a ``SKILL.md``."""
    return sorted(folder.name for folder in shipped.path("skills").iterdir() if (folder / "SKILL.md").is_file())


def _package_skills() -> list[str]:
    """The skills of the packages in the package catalog an account reaches, by name: each folder of a
    package's ``skills/`` that holds a ``SKILL.md``, those of a name Curio ships left out, each once."""
    from utk_curio.backend.app.packages import service as packages_services

    found = {path.parent.name for path in packages_services.catalog_root().glob("*/skills/*/SKILL.md")}
    return sorted(found - set(_shipped_skills()))


def _manifest(coord: str) -> dict:
    """The manifest of the agent Curio ships at *coord*, as its file says."""
    return json.loads((shipped.path("agents") / coord / "manifest.json").read_text(encoding="utf-8"))


def _own(coord: str) -> list[str]:
    """The skills the manifest of *coord* names (``skills``), those the preamble places left out."""
    return [name for name in _manifest(coord)["skills"] if name not in CORE]


def _chat_own(coord: str) -> list[str]:
    """The skills the instruction of *coord* names as its own (``prompts.instruction.skills``)."""
    return list(_manifest(coord)["prompts"]["instruction"].get("skills", []))


def _modes_own(coord: str) -> dict[str, list[str]]:
    """Each skill a mode of *coord* (a capability its manifest labels) names
    as its own, with the labels of those modes."""
    found: dict[str, list[str]] = {}
    for capability in _manifest(coord)["capabilities"]:
        for name in capability.get("skills", []) if "label" in capability else []:
            labels = found.setdefault(name, [])
            if capability["label"] not in labels:
                labels.append(capability["label"])
    return found


def _asked_own(coord: str) -> list[str]:
    """The skills a capability of *coord* that is no mode names as its own:
    one its manifest leaves unlabeled, a call another agent asks it for."""
    found: list[str] = []
    for capability in _manifest(coord)["capabilities"]:
        for name in capability.get("skills", []) if "label" not in capability else []:
            if name not in found:
                found.append(name)
    return found


def _handed_in_chat(coord: str) -> dict:
    """What a chat of *coord* on the canvas is handed with every message, as
    its answer's ``skills`` name it: its instruction's own, when it names any."""
    return {"handed": _chat_own(coord)} if _chat_own(coord) else {}


def _serving(behavior: str) -> set[str]:
    """The skills Curio ships whose ``SKILL.md`` names *behavior* in its ``curio-behaviors``."""
    found = set()
    for name in _shipped_skills():
        front = (shipped.path("skills") / name / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[1]
        line = re.search(r"^\s*curio-behaviors:\s*(.+)$", front, re.MULTILINE)
        if line and behavior in line.group(1).strip().strip("\"'").split():
            found.add(name)
    return found


def _template_behavior(template: str) -> str:
    """The behavior the base package's manifest gives the template *template*."""
    package = json.loads((shipped.path("packages") / "curio.builtin@1" / "manifest.json").read_text(encoding="utf-8"))
    return next(entry["behavior"] for entry in package["templates"]
                if f"curio.builtin/{entry['id']}" == template)


def _store():
    from utk_curio.backend.app.agents.infrastructure import agent_skills

    return agent_skills


def _skill_runs():
    from utk_curio.backend.app.agents.application import skill_runs

    return skill_runs


def _rows_url(coord: str) -> str:
    return f"/api/agents/definitions/{coord}/skills"


def _names(rows: dict) -> list[str]:
    return [row["name"] for row in rows["skills"]]


def _row(rows: dict, name: str) -> dict:
    return next(row for row in rows["skills"] if row["name"] == name)


def _listed(system: dict) -> list[str]:
    catalog = next((slot["text"] for slot in system.get("slots") or [] if slot["kind"] == "skill-catalog"), "")
    return re.findall(r"<name>([^<]+)</name>", catalog)


def _wrapped(system: dict) -> list[str]:
    held = next((slot["text"] for slot in system.get("slots") or [] if slot["kind"] == "skills"), "")
    return re.findall(r'<skill_content name="([^"]+)">', held)


@pytest.fixture()
def scripted(client, user_and_token):
    """A scripted configuration as the account's default, on the fenced protocol."""
    testing_provider.reset()
    _, token = user_and_token
    h = _auth(token)
    created = client.post("/api/agents/llm/configs", headers=h, json={
        "label": "Scripted", "apiType": "testing", "model": "scripted"})
    assert created.status_code == 201, created.get_json()
    client.put("/api/agents/llm/default", headers=h, json={"configId": created.get_json()["config"]["id"]})
    yield h
    testing_provider.reset()


def _project(client, headers, nodes=()) -> str:
    body = {"name": "p", "spec": {"dataflow": {"nodes": list(nodes), "edges": [], "packages": []}}, "outputs": []}
    resp = client.post("/api/projects", json=body, headers=headers)
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _attach(client, headers, pid, coord, target=None) -> str:
    client.post(f"/api/agents/projects/{pid}/install", json={"coord": coord}, headers=headers)
    resp = client.post(f"/api/agents/projects/{pid}/attachments",
                       json={"coord": coord, "target": target or {"kind": "canvas"}}, headers=headers)
    assert resp.status_code in (200, 201), resp.get_json()
    return resp.get_json()["attachmentId"]


def _run(client, headers, pid, att, message="go") -> dict:
    resp = client.post(f"/api/agents/projects/{pid}/attachments/{att}/run", json={"message": message},
                       headers=headers)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _turns(client, headers, pid, att) -> list[dict]:
    return client.get(f"/api/agents/projects/{pid}/attachments/{att}/session", headers=headers).get_json()["turns"]


def _run_calls() -> list[list]:
    """The captured message lists of the runs' own calls, the title call left out."""
    from utk_curio.backend.app.agents.application.turns import titles

    return [messages for messages in testing_provider.captured()
            if not (messages and messages[0].get("content") == titles.title_prompt())]


def _tail(payload: dict, prose: str = "Reading it.") -> str:
    return f"{prose}\n\n```curio.v1\n{json.dumps(payload)}\n```"


# --- The store ---------------------------------------------------------------------


def test_the_store_keeps_each_agents_change_in_an_owner_only_file(user_and_token, tmp_curio):
    agent_skills = _store()
    user, _ = user_and_token
    key = _user_dir_key(user)
    store = agent_skills.default_store()
    assert store.read(key) == {} and not store.choice(key, "agent.curio.dataset-finder")
    kept = store.update(key, "agent.curio.dataset-finder",
                        lambda current: agent_skills.SkillChoice(added=("widgets", "widgets", "Not A Name")))
    assert kept == agent_skills.SkillChoice(added=("widgets",))
    path = store.path(key)
    assert path.name == "agent-skills.json" and path.parent.name == key
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert json.loads(path.read_text()) == {
        "version": 1, "agents": {"agent.curio.dataset-finder": {"added": ["widgets"], "removed": []}},
    }
    store.clear(key, "agent.curio.dataset-finder")
    assert json.loads(path.read_text()) == {"version": 1, "agents": {}}


def test_an_unreadable_store_is_an_error_never_an_empty_one(user_and_token, tmp_curio):
    agent_skills = _store()
    user, _ = user_and_token
    key = _user_dir_key(user)
    store = agent_skills.default_store()
    store.update(key, "agent.curio.researcher", lambda current: agent_skills.SkillChoice(removed=("provenance",)))
    store.path(key).write_text("{not json", encoding="utf-8")
    with pytest.raises(agent_skills.AgentSkillsError):
        store.read(key)
    # A run starts all the same, on the skills the manifest names.
    from utk_curio.backend.app.agents.domain import builtin

    skill_runs = _skill_runs()
    assert not skill_runs.account_choice(key, builtin.get_builtin_manifest(RS))


# --- The listing -------------------------------------------------------------------


def test_the_listing_names_every_skill_with_what_it_serves_and_who_uses_it(client, user_and_token, tmp_curio):
    _, token = user_and_token
    body = client.get("/api/agents/skills", headers=_auth(token)).get_json()
    assert body["editable"] is True and body["reason"] is None
    cards = {card["name"]: card for card in body["skills"]}
    # Curio's, in its folder's order, then the packages' the account reaches, each by name.
    assert _package_skills(), "the package catalog ships no skill, so the packages' cards go unchecked"
    assert list(cards) == [*_shipped_skills(), *_package_skills()]
    assert all(cards[name]["source"] == "package" for name in _package_skills())
    assert sorted(name for name, card in cards.items() if card["core"]) == CORE
    widgets = cards["widgets"]
    assert widgets["description"].startswith("Use this skill")
    assert widgets["author"] == "curio" and widgets["license"] == "MIT" and widgets["files"] == []
    # Its kinds of node come from the templates whose behavior it serves, the
    # base package's first.
    assert widgets["nodeKinds"][:3] == ["Data Loading", "Data Export", "Python Computation"]
    assert "Vega-Lite" in widgets["nodeKinds"] and "Autark" in widgets["nodeKinds"]
    assert cards["scenarios"]["features"] == ["scenario-boxes"] and cards["scenarios"]["nodeKinds"] == []
    assert cards["provenance"]["nodeKinds"] == [] and cards["provenance"]["features"] == []
    users = {agent["name"]: agent for agent in cards["catalogs"]["agents"]}
    assert {"Researcher", "Node Builder", "Dataflow Builder", "Dataset Finder"} <= set(users)
    assert users["Dataset Finder"]["card"] is True and users["Dataset Finder"]["always"] is True
    assert users["Dataflow Reader"]["card"] is False
    assert {agent["name"] for agent in cards["nodes"]["agents"]} >= {"Researcher", "Dataset Finder"}
    # The skills its instruction and its modes name are the agent's whatever
    # its list is, so it always uses them.
    held_always = [*_chat_own(RS), *_modes_own(RS)]
    assert held_always
    for name in held_always:
        used = {agent["name"]: agent for agent in cards[name]["agents"]}
        assert used["Researcher"]["always"] is True, name


def test_one_skill_reads_as_an_agent_reads_it(client, user_and_token, tmp_curio):
    from utk_curio.backend.app.agents.domain import agent_text

    _, token = user_and_token
    body = client.get("/api/agents/skills/widgets", headers=_auth(token)).get_json()
    assert body == {"name": "widgets", "text": agent_text.skill_text("widgets"), "files": [], "pictures": []}
    assert not body["text"].startswith("---") and "{{" not in body["text"]
    assert client.get("/api/agents/skills/no-such-skill", headers=_auth(token)).status_code == 404


# --- An agent's skills ---------------------------------------------------------------


def _expected_rows(coord: str) -> tuple[list[str], list[str], list[str]]:
    """The rows of the agent Curio ships at *coord*, read from its manifest:
    the core skills, its own, then those only its instruction names, then
    those only its capabilities name; the ones it may lose (neither its chat
    nor a capability holds them as their own); and the skills it may gain,
    in the order Curio ships them."""
    own = _own(coord)
    always = [*_chat_own(coord), *_modes_own(coord), *_asked_own(coord)]
    names = [*CORE, *own]
    for name in always:
        if name not in names:
            names.append(name)
    removable = [name for name in own if name not in always]
    return names, removable, [name for name in _shipped_skills() if name not in names]


def test_an_agents_skills_are_its_core_ones_its_own_and_its_modes(client, user_and_token, tmp_curio):
    _, token = user_and_token
    rows = client.get(_rows_url(DF), headers=_auth(token)).get_json()
    names, removable, addable = _expected_rows(DF)
    assert _names(rows) == names
    assert [row["name"] for row in rows["skills"] if row["removable"]] == removable
    assert all(_row(rows, name)["core"] and not _row(rows, name)["removable"] for name in CORE)
    catalogs = _row(rows, "catalogs")
    assert catalogs["modes"] == ["Find datasets"] and catalogs["removable"] is False
    assert catalogs["chat"] is False
    assert [skill["name"] for skill in rows["addable"]] == addable
    assert rows["changed"] is False and rows["editable"] is True and rows["reason"] is None

    researcher = client.get(_rows_url(RS), headers=_auth(token)).get_json()
    names, removable, addable = _expected_rows(RS)
    assert _names(researcher) == names and "provenance" in removable
    assert [row["name"] for row in researcher["skills"] if row["removable"]] == removable
    assert [skill["name"] for skill in researcher["addable"]] == addable
    # The procedures its chat instruction follows are its chat's whatever its
    # list is, so they offer no Remove; each row names the modes holding it.
    assert _chat_own(RS)
    for name in _chat_own(RS):
        row = _row(researcher, name)
        assert row["chat"] is True and row["removable"] is False, row
        assert row["modes"] == _modes_own(RS).get(name, []), row
    assert all(row["chat"] is False for row in researcher["skills"] if row["name"] not in _chat_own(RS))

    # The Node Builder's calls that other agents ask for are none of its
    # modes: their skills are always held, and no row names them by an id.
    builder = client.get(_rows_url(NB), headers=_auth(token)).get_json()
    names, removable, addable = _expected_rows(NB)
    assert _names(builder) == names
    assert [row["name"] for row in builder["skills"] if row["removable"]] == removable
    assert [skill["name"] for skill in builder["addable"]] == addable
    assert _asked_own(NB)
    for name in _asked_own(NB):
        row = _row(builder, name)
        assert row["asked"] is True and row["removable"] is False, row
    assert all(row["asked"] is False for row in builder["skills"] if row["name"] not in _asked_own(NB))
    assert {label for row in builder["skills"] for label in row["modes"]} <= {
        capability["label"] for capability in _manifest(NB)["capabilities"] if "label" in capability
    }


def test_a_skill_the_chat_instruction_follows_cannot_be_removed(client, user_and_token, tmp_curio):
    """A skill only the Researcher's instruction names as its own: its chat
    is handed it whatever its list is, so removing it is refused and saved
    nowhere."""
    user, token = user_and_token
    chat_only = [name for name in _chat_own(RS) if name not in _modes_own(RS)]
    assert chat_only
    resp = client.delete(f"{_rows_url(RS)}/{chat_only[0]}", headers=_auth(token))
    assert resp.status_code == 400, resp.get_json()
    assert "always held by the chat of Researcher" in resp.get_json()["error"]
    assert not _store().default_store().path(_user_dir_key(user)).exists()


def test_add_remove_and_restore_change_only_this_accounts_list(client, user_and_token, tmp_curio):
    user, token = user_and_token
    h = _auth(token)
    added = client.post(_rows_url(DF), json={"skill": "widgets"}, headers=h)
    assert added.status_code == 200, added.get_json()
    rows = added.get_json()
    assert _names(rows)[-1] == "widgets" and _row(rows, "widgets")["added"] is True
    assert _row(rows, "widgets")["removable"] is True and rows["changed"] is True
    assert "widgets" not in {skill["name"] for skill in rows["addable"]}
    # Adding it again changes nothing.
    assert client.post(_rows_url(DF), json={"skill": "widgets"}, headers=h).get_json() == rows
    path = _store().default_store().path(_user_dir_key(user))
    assert json.loads(path.read_text())["agents"] == {
        "agent.curio.dataset-finder": {"added": ["widgets"], "removed": []},
    }

    removed = client.delete(f"{_rows_url(DF)}/widgets", headers=h).get_json()
    assert "widgets" not in _names(removed) and removed["changed"] is False

    addable = {skill["name"] for skill in client.get(_rows_url(RS), headers=h).get_json()["addable"]}
    assert "provenance" not in addable
    gone = client.delete(f"{_rows_url(RS)}/provenance", headers=h).get_json()
    assert "provenance" not in _names(gone) and gone["changed"] is True
    assert {skill["name"] for skill in gone["addable"]} == {*addable, "provenance"}
    back = client.post(_rows_url(RS), json={"skill": "provenance"}, headers=h).get_json()
    assert _names(back) == _names(client.get(_rows_url(RS), headers=h).get_json())
    assert back["changed"] is False and _row(back, "provenance")["added"] is False

    client.delete(f"{_rows_url(RS)}/provenance", headers=h)
    client.post(_rows_url(DF), json={"skill": "map-edits"}, headers=h)
    restored = client.delete(_rows_url(RS), headers=h).get_json()
    assert "provenance" in _names(restored) and restored["changed"] is False
    # Restore is the agent's own: the Dataset Finder keeps what was added to it.
    assert "map-edits" in _names(client.get(_rows_url(DF), headers=h).get_json())


@pytest.mark.parametrize(("method", "url", "body", "status", "said"), [
    ("post", _rows_url(DF), {"skill": "nodes"}, 400, "every call"),
    ("delete", f"{_rows_url(DF)}/nodes", None, 400, "every call"),
    ("delete", f"{_rows_url(DF)}/catalogs", None, 400, "Find datasets"),
    ("delete", f"{_rows_url(NB)}/widgets", None, 400, "always held"),
    ("delete", f"{_rows_url(DF)}/provenance", None, 404, "has no skill provenance"),
    ("post", _rows_url(DF), {"skill": "no-such-skill"}, 404, "ships no skill"),
    ("post", _rows_url(DF), {"name": "widgets"}, 400, "send {skill}"),
    ("post", _rows_url(PLANNER), {"skill": "widgets"}, 404, "no agent definition"),
    ("get", _rows_url("agent.nobody.none@1"), None, 404, "no agent definition"),
])
def test_a_change_the_rules_forbid_is_refused_and_nothing_is_saved(
    client, user_and_token, tmp_curio, method, url, body, status, said,
):
    user, token = user_and_token
    call = getattr(client, method)
    resp = call(url, json=body, headers=_auth(token)) if body is not None else call(url, headers=_auth(token))
    assert resp.status_code == status, resp.get_json()
    assert said in resp.get_json()["error"]
    assert not _store().default_store().path(_user_dir_key(user)).exists()


def test_a_hosted_guest_reads_an_agents_skills_but_changes_none(client, guest_user_and_token, tmp_curio):
    from utk_curio.backend import config

    _, token = guest_user_and_token
    h = _auth(token)
    with patch.object(config, "CURIO_NO_AUTH", False):
        rows = client.get(_rows_url(DF), headers=h).get_json()
        assert rows["editable"] is False and "guest" in rows["reason"]
        assert rows["addable"] == [] and not any(row["removable"] for row in rows["skills"])
        assert client.get("/api/agents/skills", headers=h).get_json()["editable"] is False
        for resp in (
            client.post(_rows_url(DF), json={"skill": "widgets"}, headers=h),
            client.delete(f"{_rows_url(RS)}/provenance", headers=h),
            client.delete(_rows_url(RS), headers=h),
        ):
            assert resp.status_code == 403 and "guest" in resp.get_json()["error"]


# --- Runs follow the account's changes ---------------------------------------------------


def test_a_chat_lists_a_skill_added_to_its_agent_and_never_one_removed(client, user_and_token, tmp_curio, scripted):
    pid = _project(client, scripted)
    finder = _attach(client, scripted, pid, DF)
    researcher = _attach(client, scripted, pid, RS)
    client.post(_rows_url(DF), json={"skill": "map-edits"}, headers=scripted)
    client.delete(f"{_rows_url(RS)}/provenance", headers=scripted)
    testing_provider.push_reply("Hello.")
    testing_provider.push_reply("Hello.")
    _run(client, scripted, pid, finder)
    _run(client, scripted, pid, researcher)
    (finder_system, *_), (researcher_system, *_) = _run_calls()
    assert "map-edits" not in _own(DF)
    assert _listed(finder_system) == [*_own(DF), "map-edits"]
    assert "provenance" not in _listed(researcher_system) and "map-edits" in _listed(researcher_system)
    pins = _turns(client, scripted, pid, finder)[-1]["execution"]["pins"]
    assert pins["skills"] == {"catalog": [*_own(DF), "map-edits"], **_handed_in_chat(DF)}
    assert "skill.read" in pins["tools"]

    # Restored, the Researcher lists it again on its next run.
    client.delete(_rows_url(RS), headers=scripted)
    testing_provider.reset()
    testing_provider.push_reply("Hello again.")
    _run(client, scripted, pid, researcher)
    (system, *_), = _run_calls()
    assert "provenance" in _listed(system)


def test_a_mode_is_handed_only_the_skills_its_agent_holds_for_the_account(user_and_token, tmp_curio):
    """A delegated run reads the same change: the Node Builder's content mode for
    a Vega-Lite node goes without the skill the account removed from it."""
    from utk_curio.backend.app.agents.domain import builtin

    skill_runs = _skill_runs()
    agent_skills = _store()
    user, _ = user_and_token
    key = _user_dir_key(user)
    manifest = builtin.get_builtin_manifest(NB)
    preamble = builtin.read_prompt_text(NB, "system")
    spec = {"dataflow": {"nodes": [{"id": "chart", "type": VEGA}], "edges": []}}
    inputs = {"nodeId": "chart", "intent": "a bar chart"}

    def handed():
        run = skill_runs.for_delegated(key, "p", manifest, "node.content.generate", inputs, spec, preamble)
        return [skill.name for skill in run.handed]

    assert "vega-lite-maps" in handed()
    agent_skills.default_store().update(
        key, manifest.agent_id, lambda current: agent_skills.SkillChoice(removed=("vega-lite-maps",)),
    )
    assert "vega-lite-maps" not in handed() and "vega-lite-starter" in handed()


def test_a_skill_removed_after_a_turn_loaded_it_is_no_longer_kept(client, user_and_token, tmp_curio, scripted):
    pid = _project(client, scripted)
    att = _attach(client, scripted, pid, RS)
    testing_provider.push_reply(_tail({"toolRequest": {"tool": "skill.read", "params": {"name": "provenance"}}}))
    testing_provider.push_reply("Loaded.")
    _run(client, scripted, pid, att)
    assert _turns(client, scripted, pid, att)[-1]["execution"]["skillsLoaded"] == ["provenance"]

    client.delete(f"{_rows_url(RS)}/provenance", headers=scripted)
    testing_provider.reset()
    testing_provider.push_reply("Without it.")
    _run(client, scripted, pid, att, "and now?")
    (system, *_), = _run_calls()
    assert "provenance" not in _listed(system) and "provenance" not in _wrapped(system)
    assert "kept" not in _turns(client, scripted, pid, att)[-1]["execution"]["pins"].get("skills", {})


# --- /<name> in a chat message -----------------------------------------------------------


def test_a_message_that_names_a_skill_hands_it_to_the_run_and_the_conversation_keeps_it(
    client, user_and_token, tmp_curio, scripted,
):
    pid = _project(client, scripted)
    att = _attach(client, scripted, pid, NB)
    # Its chat on the canvas holds only its instruction's own before the message names one.
    assert "map-edits" in _own(NB) and "map-edits" not in _chat_own(NB)
    testing_provider.push_reply("Done.")
    payload = _run(client, scripted, pid, att, "/map-edits remove the two tallest towers")
    (system, *rest), = _run_calls()
    assert _wrapped(system) == [*_chat_own(NB), "map-edits"]
    assert rest[-1]["content"] == "/map-edits remove the two tallest towers"
    turns = _turns(client, scripted, pid, att)
    assert turns[-2]["text"] == "/map-edits remove the two tallest towers"
    assert turns[-1]["execution"]["pins"]["skills"]["named"] == ["map-edits"]
    # The reply's line reads it from the run's answer as from the saved turn.
    assert payload["skills"] == {**_handed_in_chat(NB), "named": ["map-edits"]} and "skillsLoaded" not in payload

    # The next turn holds it, and loading it again sends nothing twice.
    testing_provider.reset()
    testing_provider.push_reply(_tail({"toolRequest": {"tool": "skill.read", "params": {"name": "map-edits"}}}))
    testing_provider.push_reply("Still here.")
    second = _run(client, scripted, pid, att, "and the next one?")
    first_call, second_call = _run_calls()
    assert _wrapped(first_call[0]) == [*_chat_own(NB), "map-edits"]
    assert "already in this conversation" in second_call[-1]["content"]
    assert second["skills"] == {**_handed_in_chat(NB), "kept": ["map-edits"]}
    assert _turns(client, scripted, pid, att)[-1]["execution"]["pins"]["skills"]["kept"] == ["map-edits"]


@pytest.mark.parametrize("message", [
    "/catalog/agents lists the agents",
    "/nodes pick a node",
    "/no-such-skill do it",
    "please /map-edits later",
])
def test_a_message_names_no_skill_unless_it_starts_with_one_its_run_lists(
    client, user_and_token, tmp_curio, scripted, message,
):
    """A path, a skill the preamble holds, a name the run does not list or a
    name after the first word hands nothing; the same words after a listed
    skill's ``/<name>`` hand that skill."""
    pid = _project(client, scripted)
    att = _attach(client, scripted, pid, NB)
    testing_provider.push_reply("Done.")
    payload = _run(client, scripted, pid, att, message)
    (system, *_), = _run_calls()
    assert _wrapped(system) == _chat_own(NB)
    assert "named" not in _turns(client, scripted, pid, att)[-1]["execution"]["pins"].get("skills", {})
    assert payload.get("skills", {}) == _handed_in_chat(NB)

    testing_provider.reset()
    testing_provider.push_reply("Done.")
    named = _run(client, scripted, pid, att, f"/provenance {message}")
    (system, *_), = _run_calls()
    assert "provenance" in _own(NB) and "provenance" not in _chat_own(NB)
    assert _wrapped(system) == [*_chat_own(NB), "provenance"]
    assert named["skills"] == {**_handed_in_chat(NB), "named": ["provenance"]}


def test_the_stream_names_the_skills_its_reply_used_as_the_saved_turn_does(
    client, user_and_token, tmp_curio, scripted,
):
    """The chat panel lands a streamed reply from the stream's ``done``, so it
    carries the skills the run held and loaded, as the saved turn's record
    and the blocking answer do."""

    def stream(message: str) -> dict:
        resp = client.post(f"/api/agents/projects/{pid}/attachments/{att}/run/stream",
                           json={"message": message}, headers=scripted)
        assert resp.status_code == 200, resp.get_data(as_text=True)
        events = []
        for block in resp.get_data(as_text=True).strip().split("\n\n"):
            lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
            events.append((lines["event"], json.loads(lines["data"])))
        return next(payload for name, payload in events if name == "done")

    pid = _project(client, scripted)
    att = _attach(client, scripted, pid, NB)
    testing_provider.push_reply("Done.")
    done = stream("/map-edits remove the two tallest towers")
    record = _turns(client, scripted, pid, att)[-1]["execution"]
    assert done["skills"] == {**_handed_in_chat(NB), "named": ["map-edits"]}
    assert done["skills"] == {key: names for key, names in record["pins"]["skills"].items() if key != "catalog"}
    assert "skillsLoaded" not in done

    testing_provider.reset()
    assert "widgets" in _own(NB) and "widgets" not in _chat_own(NB)
    testing_provider.push_reply(_tail({"toolRequest": {"tool": "skill.read", "params": {"name": "widgets"}}}))
    testing_provider.push_reply("Loaded.")
    done = stream("and a widget?")
    assert done["skills"] == {**_handed_in_chat(NB), "kept": ["map-edits"]} and done["skillsLoaded"] == ["widgets"]
    assert _turns(client, scripted, pid, att)[-1]["execution"]["skillsLoaded"] == ["widgets"]


def test_a_named_skill_the_chat_holds_already_is_not_handed_twice(client, user_and_token, tmp_curio, scripted):
    """A chat on a Vega-Lite node holds its kind's skills from its first
    message, so naming one of them hands nothing more."""
    pid = _project(client, scripted, nodes=[{"id": "chart", "type": VEGA, "content": "{}", "x": 0, "y": 0}])
    att = _attach(client, scripted, pid, NB, {"kind": "node", "targetId": "chart"})
    testing_provider.push_reply("Done.")
    payload = _run(client, scripted, pid, att, "/widgets /map-edits change the threshold")
    (system, *_), = _run_calls()
    held = _wrapped(system)
    assert held.count("widgets") == 1 and held[-1] == "map-edits"
    assert payload["skills"]["named"] == ["map-edits"] and "widgets" in payload["skills"]["handed"]


# --- Words a skill names, in a person's message (curio-asks) ------------------------------


def test_a_message_that_asks_what_if_hands_scenarios_and_the_conversation_keeps_it(
    client, user_and_token, tmp_curio, scripted,
):
    """A message whose words a skill names in its ``curio-asks`` hands the
    skill to its run, as ``/<name>`` does: in its system turn, after what the
    chat holds, with the message sent as written. The record and the answer
    say the message asked for it, and the rest of the conversation keeps it."""
    pid = _project(client, scripted)
    att = _attach(client, scripted, pid, NB)
    assert "scenarios" in _own(NB) and "scenarios" not in _chat_own(NB)
    testing_provider.push_reply("Done.")
    payload = _run(client, scripted, pid, att, WHAT_IF)
    (system, *rest), = _run_calls()
    assert _wrapped(system) == [*_chat_own(NB), "scenarios"]
    assert rest[-1]["content"] == WHAT_IF
    held = _turns(client, scripted, pid, att)[-1]["execution"]["pins"].get("skills", {})
    assert held.get("asked") == ["scenarios"] and "named" not in held, held
    assert payload["skills"] == {**_handed_in_chat(NB), "asked": ["scenarios"]}

    # The next turn holds it, and loading it again sends nothing twice.
    testing_provider.reset()
    testing_provider.push_reply(_tail({"toolRequest": {"tool": "skill.read", "params": {"name": "scenarios"}}}))
    testing_provider.push_reply("Still here.")
    second = _run(client, scripted, pid, att, "and at 15?")
    first_call, second_call = _run_calls()
    assert _wrapped(first_call[0]) == [*_chat_own(NB), "scenarios"]
    assert "already in this conversation" in second_call[-1]["content"]
    assert second["skills"] == {**_handed_in_chat(NB), "kept": ["scenarios"]}


def test_a_message_without_the_words_hands_nothing_whatever_the_context_beside_it_says(
    client, user_and_token, tmp_curio, scripted,
):
    """Only the message's own words count: the canvas context a browser sends
    beside it, which names the dataflow's scenarios, hands nothing. The same
    chat's next message, which says scenarios, is handed the skill."""
    pid = _project(client, scripted)
    att = _attach(client, scripted, pid, NB)
    context = "Dataflow: two scenarios, Real heights and Twice as tall, each with its shadow chart."
    held = {}
    for message in ("Chart the mean speed of each street", "Compare the two scenarios' mean speeds"):
        testing_provider.reset()
        testing_provider.push_reply("Done.")
        resp = client.post(f"/api/agents/projects/{pid}/attachments/{att}/run",
                           json={"message": message, "context": context}, headers=scripted)
        assert resp.status_code == 200, resp.get_data(as_text=True)
        (system, *rest), = _run_calls()
        assert any(context in str(turn.get("content")) for turn in rest), "the context did not reach the model"
        held[message] = (_wrapped(system), resp.get_json().get("skills", {}).get("asked", []))
    assert held == {
        "Chart the mean speed of each street": (_chat_own(NB), []),
        "Compare the two scenarios' mean speeds": ([*_chat_own(NB), "scenarios"], ["scenarios"]),
    }


def test_a_delegated_intent_that_asks_what_if_hands_the_skill_to_no_run(
    client, user_and_token, tmp_curio, scripted, monkeypatch,
):
    """The Node Builder on the canvas hands a node's content to the node's
    chat with an intent that asks what if: those are its words, not a
    person's. The delegated run is not handed ``scenarios``, and a person's
    next message in the node's chat, which asks nothing of the kind, is not
    handed it either, though that chat's history holds the task. A person's
    message there that asks what if is handed it."""
    from utk_curio.backend.app.agents.application.turns import titles

    pid = _project(client, scripted, nodes=[{"id": "n1", "type": CA, "content": "return 1", "x": 0, "y": 0}])
    canvas = _attach(client, scripted, pid, NB)
    on_node = _attach(client, scripted, pid, NB, {"kind": "node", "targetId": "n1"})
    ask = "Fill the node n1"
    delegate = _tail({"delegateRequest": {"capability": "node.content.generate",
                                          "inputs": {"nodeId": "n1", "intent": WHAT_IF}}}, "Handing it over.")
    calls: list = []

    def answer(config, messages, *args, **kwargs):
        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        calls.append(messages)
        last = str(messages[-1].get("content") or "")
        if last == ask:
            return delegate
        return "return 20" if "[delegated task" in last else "Done."

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", answer)
    _run(client, scripted, pid, canvas, ask)
    [child] = [call for call in calls if "[delegated task" in str(call[-1].get("content"))]
    assert WHAT_IF in child[-1]["content"], "the delegate was not handed the intent"
    assert "scenarios" not in _wrapped(child[0])
    task = [turn["text"] for turn in _turns(client, scripted, pid, on_node) if turn["role"] == "user"]
    assert len(task) == 1 and task[0].startswith("[Delegated by ") and WHAT_IF in task[0], task

    held = {}
    for message in ("Make it return 30", "What if it returned 15?"):
        calls.clear()
        _run(client, scripted, pid, on_node, message)
        [(system, *_)] = calls
        pins = _turns(client, scripted, pid, on_node)[-1]["execution"]["pins"].get("skills", {})
        held[message] = ("scenarios" in _wrapped(system), pins.get("asked", []), pins.get("kept", []))
    assert held == {
        "Make it return 30": (False, [], []),
        "What if it returned 15?": (True, ["scenarios"], []),
    }


# --- A chat's skills, which / offers ---------------------------------------------------


def test_a_chat_offers_the_skills_its_next_run_lists_marking_those_it_holds(
    client, user_and_token, tmp_curio, scripted,
):
    pid = _project(client, scripted, nodes=[{"id": "chart", "type": VEGA, "content": "{}", "x": 0, "y": 0}])
    att = _attach(client, scripted, pid, NB, {"kind": "node", "targetId": "chart"})
    url = f"/api/agents/projects/{pid}/attachments/{att}/skills"
    offered = client.get(url, headers=scripted).get_json()["skills"]
    from utk_curio.backend.app.agents.domain import builtin

    assert [skill["name"] for skill in offered] == list(builtin.get_builtin_manifest(NB).skills) == _own(NB)
    held = {skill["name"] for skill in offered if skill["held"]}
    # Held: its instruction's own, and those of its list that serve the node's kind.
    for_the_node = _serving(_template_behavior(VEGA)) & set(_own(NB))
    assert {"widgets", "vega-lite-starter"} <= for_the_node
    assert held == for_the_node | set(_chat_own(NB))
    assert all(skill["description"] for skill in offered)

    client.delete(f"{_rows_url(NB)}/provenance", headers=scripted)
    assert "provenance" not in [skill["name"] for skill in client.get(url, headers=scripted).get_json()["skills"]]
    assert client.get(f"/api/agents/projects/{pid}/attachments/nope/skills", headers=scripted).status_code == 404
