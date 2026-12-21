"""How long the system prompt of each run of Curio's agents is.

Every run an agent Curio ships makes is composed here on one dataflow,
``docs/examples/26-several-inputs.json`` (Data Loading, Python, Data
Transformation, JavaScript, Vega-Lite and Autark nodes and a Data Pool, over
three datasets of the Data Catalog), by the code that composes it for the
model:

- the chat of each agent that has one (``catalog.listed``), attached to the
  canvas of a dataflow that holds only that agent and the agents it requires,
  asked ``TASK``: its system turn on the fenced protocol and on native tools,
  and the native tools' definitions (``turns/prepare._prepare_run``, whose
  messages a chat turn sends as they are);
- a delegated run of each capability each agent declares, as another agent's
  run or Solve hands it over (``delegation.run_delegate``), with ``TASK`` as
  its intent. ``node.content.generate`` runs as Solve asks for it instead: for
  the first node of each kind in the dataflow that has content, with Solve's
  inputs for that node. The endpoint takes a reply schema, as Anthropic's and
  OpenAI's do, so the Autark node's run is the one held to the Autark
  document's schema, under its own prompt. The builders' check
  (``content.quality.evaluate``) runs as a hand-off that names no node, and
  as a builder hands it the first code node, chart and map, with what
  ``builders_check.inputs`` adds: the node's context, and the run Curio makes
  of the node first, stood in for, since this test runs no node.

Each prompt's size in characters and its sha256 are recorded on this test
(``record_property``), and the CI report shows them. Each prompt must stay
within its budget in ``prompt_budgets.json``, set about 5% over its size: a
change that takes a prompt past its budget raises the budget in the same PR,
and the PR says why.

What a prompt could take from its surroundings is fixed here: the scripted
endpoint, the account's package store (seeded from the catalog Curio ships,
with the built-in package only) and new dataflows. Every prompt is composed
twice, in two new dataflows, and must come out the same.

Beside them, each of the Node Builder's package-writing runs records its task
turn, the messages after its system turn, and holds the package backend
contract once in the whole call: in the skill its system turn is handed.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.application import builders_check
from utk_curio.backend.app.agents.application import dataflow_tries
from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import reply_schemas
from utk_curio.backend.app.agents.application.turns import prepare
from utk_curio.backend.app.agents.domain import builtin
from utk_curio.backend.app.agents.domain import node_context
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.packages.application import seeding
from utk_curio.backend.app.packages.repositories.store import user_packages_dir
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support.agent_routes import _auth

REPO_ROOT = Path(__file__).resolve().parents[4]
#: The dataflow every prompt is composed on.
DATAFLOW = REPO_ROOT / "docs" / "examples" / "26-several-inputs.json"
#: What each chat is asked, and the intent each delegated run is handed but a
#: node's content, whose intent is its node's goal.
TASK = "Chart the mean PM2.5 of each ZIP code beside the map of the stations."
#: Every prompt's budget in characters, by the prompt's name.
BUDGETS = Path(__file__).with_name("prompt_budgets.json")
#: A budget is the prompt's size this much over, rounded up to a multiple of ROUND_TO.
HEADROOM = 1.05
ROUND_TO = 100
#: The mode Solve asks a node's content of.
CONTENT = "node.content.generate"
#: The node kind whose content is held to a reply schema.
AUTARK = "curio.builtin/autk-grammar"
#: Who hands the delegated runs over. Only the task's frame, a user message, names it.
PARENT = "agent.curio.dataflow-builder@1"
#: The builders' check, which a builder hands the node it wrote.
CHECK = "content.quality.evaluate"
#: The kinds of node the builders' check is measured of: a code node, a chart and a map.
CHECKED = ("curio.builtin/python-computation", "curio.builtin/vis-vega", AUTARK)
#: The scripted endpoint, scripted by ``_script_endpoint``.
ENDPOINT = ProviderConfig(api_key="", api_type="testing", base_url="", model="scripted",
                          config_id="llm-000000000026")


def _script_endpoint() -> None:
    """A fresh scripted endpoint that calls tools natively and takes a reply schema."""
    testing_provider.reset()
    testing_provider.script_chat_capabilities(tools=True, structured_output=True)


@pytest.fixture()
def pinned(tmp_curio, monkeypatch):
    """What a prompt could otherwise take from the tests around it, pinned.

    The account's store is under this test's own folder and is seeded from the
    catalog Curio ships, not the session's copy other tests publish into, with
    the built-in package alone, whatever ``CURIO_SEED_EXAMPLES`` says. No
    endpoint is remembered as having refused a reply schema."""
    monkeypatch.delenv("CURIO_STATE_DIR", raising=False)
    monkeypatch.delenv("CURIO_PACKAGES_ROOT", raising=False)
    monkeypatch.setattr(seeding, "CURIO_SEED_EXAMPLES", False)
    reply_schemas._refused.clear()
    _script_endpoint()
    yield tmp_curio
    testing_provider.reset()
    reply_schemas._refused.clear()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _budget(size: int) -> int:
    """The budget a prompt of *size* characters gets: HEADROOM over it, rounded up."""
    return math.ceil(size * HEADROOM / ROUND_TO) * ROUND_TO


def _system(message: dict, name: str) -> tuple[str, dict]:
    """A system turn's text and its characters per slot kind, in the turn's
    order: the preamble, the skills a chat lists and those a run holds, when
    it has them, then the instruction."""
    kinds = [slot["kind"] for slot in message["slots"]]
    opening = ["preamble", *(kind for kind in ("skill-catalog", "skills") if kind in kinds), "instruction"]
    assert kinds[:len(opening)] == opening, f"{name} starts with {kinds[:len(opening)]}"
    slots: dict[str, int] = {}
    for slot in message["slots"]:
        slots[slot["kind"]] = slots.get(slot["kind"], 0) + len(slot["text"])
    return message["content"], slots


def _dataflow(client, token) -> str:
    """The id of a new dataflow holding the example."""
    spec = json.loads(DATAFLOW.read_text(encoding="utf-8"))
    resp = client.post("/api/projects", json={"name": spec["dataflow"]["name"], "spec": spec, "outputs": []},
                       headers=_auth(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _chat(client, token, user_key: str, coord: str) -> dict:
    """The chat of *coord*, attached to the canvas of a dataflow that holds it
    and the agents it requires: its system turn on each protocol, and its
    native tools as JSON."""
    project_id = _dataflow(client, token)
    installed = client.post(f"/api/agents/projects/{project_id}/install", json={"coord": coord},
                            headers=_auth(token))
    assert installed.status_code == 201, installed.get_data(as_text=True)
    attached = client.post(f"/api/agents/projects/{project_id}/attachments",
                           json={"coord": coord, "target": {"kind": "canvas"}}, headers=_auth(token))
    assert attached.status_code == 201, attached.get_data(as_text=True)
    _script_endpoint()
    _coord, _session, messages, _policy, _title, _pins, loop_ctx = prepare._prepare_run(
        user_key, project_id, attached.get_json()["attachmentId"], TASK, ENDPOINT,
    )
    tools = loop_ctx["native_tools"]
    assert tools, f"{coord}'s chat offers no native tools, so its native turn would go unmeasured"
    for system in (loop_ctx["fenced_system"], messages[0]):
        assert "skill-catalog" in [slot["kind"] for slot in system["slots"]], f"{coord}'s chat lists no skills"
    return {
        f"{coord} chat": _system(loop_ctx["fenced_system"], f"{coord} chat"),
        f"{coord} chat, native tools": _system(messages[0], f"{coord} chat, native tools"),
        f"{coord} chat, native tool definitions": (
            json.dumps(tools, ensure_ascii=False, sort_keys=True, separators=(",", ":")), None,
        ),
    }


def _delegated(user_key: str, project_id: str, coord: str, capability: str, inputs: dict) -> tuple[dict, dict]:
    """The system turn a delegated run of *coord* in *capability*'s mode sends, and the run's record."""
    _script_endpoint()
    status, text, record = delegation.run_delegate(
        user_key, project_id, coord, capability, inputs, ENDPOINT,
        parent_execution_id="prompt-sizes", parent_coord=PARENT, attachment_id=None,
    )
    calls = testing_provider.captured()
    assert status == "ok" and len(calls) == 1, f"{coord} {capability} made {len(calls)} calls: {status}, {text}"
    return calls[0][0], record


def _first_of_each_kind(spec: dict) -> list[dict]:
    """The first node of each kind in *spec* that has content, in the dataflow's order."""
    nodes: dict[str, dict] = {}
    for node in spec["dataflow"]["nodes"]:
        if str(node.get("content") or "").strip():
            nodes.setdefault(node["type"], node)
    return list(nodes.values())


def _modes(user_key: str, project_id: str, coord: str, capabilities: list[str]) -> dict:
    """The delegated run of each of *coord*'s *capabilities*, a node's content
    once per node kind, with the inputs Solve hands it for that node."""
    spec = projects_storage.read_spec(user_key, project_id)
    measured: dict = {}
    for capability in capabilities:
        if capability != CONTENT:
            system, _record = _delegated(user_key, project_id, coord, capability, {"intent": TASK})
            measured[f"{coord} {capability}"] = _system(system, f"{coord} {capability}")
            if capability == CHECK:
                measured.update(_checks(user_key, project_id, coord, spec))
            continue
        nodes = _first_of_each_kind(spec)
        assert AUTARK in [node["type"] for node in nodes], "the dataflow has no Autark node to write"
        for node in nodes:
            name = f"{coord} {capability}, {node['type']}"
            inputs = {
                "nodeType": node["type"],
                "intent": node.get("goal"),
                "nodeContext": node_context.compose_node_context(user_key, project_id, spec, node["id"]),
            }
            system, record = _delegated(user_key, project_id, coord, capability, inputs)
            held = record["pins"].get("replySchema")
            assert (held is not None) == (node["type"] == AUTARK), f"{name} ran with the reply schema {held!r}"
            measured[name] = _system(system, name)
    return measured


def _stand_in_run(_user_key: str, _project_id: str, _loop_ctx: dict, node_id: str, _spec: dict, **_kwargs) -> dict:
    """The run of *node_id* Curio makes before a builder's check, stood in
    for (``dataflow_tries.for_a_check``): this test runs no node."""
    return {"nodes": [{"nodeId": node_id, "status": "ran"}]}


def _checks(user_key: str, project_id: str, coord: str, spec: dict) -> dict:
    """The builders' check of the first node of each kind of :data:`CHECKED`
    in *spec*, as a builder hands it over: ``TASK`` as its intent, with what
    ``builders_check.inputs`` adds for that node, its context and a run of
    it (:func:`_stand_in_run`)."""
    loop_ctx = {"manifest": builtin.get_builtin_manifest(PARENT), "asker": None, "attachment_id": None}
    measured: dict = {}
    for node in _first_of_each_kind(spec):
        if node["type"] not in CHECKED:
            continue
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(dataflow_tries, "for_a_check", _stand_in_run)
            inputs = builders_check.inputs(user_key, project_id, loop_ctx, {"intent": TASK}, node["id"])
        assert {"nodeContext", "run"} <= set(inputs), f"the check of {node['id']} was handed {sorted(inputs)}"
        name = f"{coord} {CHECK}, {node['type']}"
        system, _record = _delegated(user_key, project_id, coord, CHECK, inputs)
        measured[name] = _system(system, name)
    assert len(measured) == len(CHECKED), f"the dataflow holds no node of some kind of {CHECKED}: {sorted(measured)}"
    return measured


def _measure(client, token, user_key: str) -> dict:
    """Every prompt this test measures, by name: its text, and its characters
    per slot kind (None for the tools' JSON), each agent's in the roster's order."""
    project_id = _dataflow(client, token)
    measured: dict = {}
    for manifest in builtin.list_builtin_manifests():
        if manifest.catalog.listed:
            measured.update(_chat(client, token, user_key, manifest.dir_name))
        measured.update(_modes(user_key, project_id, manifest.dir_name, manifest.capability_ids))
    return measured


def test_every_prompt_is_recorded_and_stays_within_its_budget(pinned, client, user_and_token, record_property):
    user, token = user_and_token
    user_key = _user_dir_key(user)
    assert user_packages_dir(user_key).resolve().is_relative_to(pinned.resolve()), (
        "the account's package store is outside this test's folder, so other tests could change its prompts"
    )

    first = _measure(client, token, user_key)
    for name, (text, slots) in first.items():
        value = {"chars": len(text), "sha256": _sha256(text)}
        if slots is not None:
            value["slots"] = slots
        record_property(name, json.dumps(value))
    chats = [m.dir_name for m in builtin.list_builtin_manifests() if m.catalog.listed]
    assert chats and all(f"{coord} chat" in first for coord in chats), sorted(first)

    again = _measure(client, token, user_key)
    differ = sorted(name for name in first.keys() | again.keys()
                    if (first.get(name) or (None,))[0] != (again.get(name) or (None,))[0])
    assert not differ, f"composed again in two new dataflows, these prompts came out different: {differ}"

    budgets = json.loads(BUDGETS.read_text(encoding="utf-8"))
    sizes = {name: len(text) for name, (text, _slots) in first.items()}
    problems = []
    for name, size in sizes.items():
        if name in budgets and size > budgets[name]:
            problems.append(
                f"{name} is {size:,} characters, past its budget of {budgets[name]:,}. If it grew on purpose, "
                f"raise its budget in {BUDGETS.name} in the same PR and say why in the PR."
            )
    unbudgeted = {name: size for name, size in sizes.items() if name not in budgets}
    if unbudgeted:
        listed = "\n".join(f"  {name}: {size:,} characters" for name, size in unbudgeted.items())
        suggested = json.dumps({name: _budget(size) for name, size in unbudgeted.items()}, indent=2)
        problems.append(
            f"{len(unbudgeted)} prompts have no budget in {BUDGETS.name}:\n{listed}\n"
            f"Give each a budget about {HEADROOM - 1:.0%} over its size, rounded up to {ROUND_TO} characters:\n"
            f"{suggested}"
        )
    gone = [name for name in budgets if name not in sizes]
    if gone:
        problems.append(f"{BUDGETS.name} budgets prompts this test no longer measures; remove them: {gone}")
    assert not problems, "\n\n".join(problems)


#: The Node Builder's package-writing modes, which the package backend
#: contract reaches.
NODE_BUILDER = "agent.curio.node-builder@1"
PACKAGE_WRITING = ("package.build", "package.extend", "node.kind.author")


def test_a_package_writing_run_holds_the_backend_contract_once(pinned, client, user_and_token, record_property):
    """The package backend contract reaches each package-writing run once: as
    the skill ``package-contract`` its system turn is handed, not again in its
    task's inputs. Each run is asked for as a chat delegates it, its inputs
    enriched as the runtime enriches them (``turns/delegates``: the
    build-request contract and the packages that exist). Each run's task
    turn, the messages after its system turn, is recorded by its size before
    any check, so a run of this test on any checkout shows what the run
    carries beside its system turn."""
    from utk_curio.backend.app.agents.application.turns import delegates

    user, token = user_and_token
    user_key = _user_dir_key(user)
    project_id = _dataflow(client, token)
    turns = {}
    for capability in PACKAGE_WRITING:
        inputs = delegates._enriched_delegate_inputs(user_key, project_id, {}, capability, {"intent": TASK})
        assert "buildRequestContract" in inputs, capability
        _script_endpoint()
        status, text, _record = delegation.run_delegate(
            user_key, project_id, NODE_BUILDER, capability, inputs, ENDPOINT,
            parent_execution_id="prompt-sizes", parent_coord=PARENT, attachment_id=None,
        )
        calls = testing_provider.captured()
        assert status == "ok" and len(calls) == 1, f"{capability} made {len(calls)} calls: {status}, {text}"
        system, *task = calls[0]
        task_text = "\n\n".join(str(message.get("content") or "") for message in task)
        record_property(f"{NODE_BUILDER} {capability}, task turn",
                        json.dumps({"chars": len(task_text), "sha256": _sha256(task_text)}))
        turns[capability] = (system["content"], task_text)

    from utk_curio.backend.app.agents.domain import agent_text, skills

    assert "package-contract" in [folder.name for folder in skills.shipped_folders()], "Curio ships no package-contract"
    contract = agent_text.skill_text("package-contract")
    opening = "Server-side compute follows ONE backend contract"
    assert contract.startswith(f"## Backend contract\n\n{opening}")
    for capability, (system, task) in turns.items():
        held = system.count(contract)
        assert held == 1, f"{capability}'s system turn holds the contract {held} times"
        assert '<skill_content name="package-contract">' in system, capability
        assert opening not in task, f"{capability}'s task turn still carries the package backend contract"
