"""A call of a tool a node package defines (``tools.PackageTool``), and its answer.

The turn's one way to run such a tool (``tool_rounds._own_tool_result``),
whether it reads or changes, and from whichever copy of its package the run
holds it (``run_tools``).

A call goes three ways, one after the other:

1. Its parameters are checked by the package's manifest (:func:`asked_of`).
2. The tool's function runs in the sandbox (``sandbox/util/tool_calls.py``) as
   the account the turn asks for, on what everyone in the dataflow may see
   (``node_outputs.for_everyone``): a layer of lines a map draws, with the
   edits its Map Editor holds, which ``networks.find`` finds as it does for a
   check, or what a node gave.
3. What it returns becomes the answer: its summary and, after it, what was
   read; where the call worked; its facts; and one page of its rows, which the
   sandbox numbered. Its card and the line a later turn reads join the turn's
   parts (``domain/package_tools.py``). Of a tool that changes, it becomes the
   change it asks for (``proposals/package_changes.py``).

What Curio refuses along the way it says in the tool's own words where its
page has some, then in those of every package's tool (``### Messages`` of
``tools.md``'s section ``package-tool``, ``agent_text.in_the_words_of``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable, Optional

from utk_curio.backend.app.agents.application import askers, networks, node_outputs, tools
from utk_curio.backend.app.agents.application import run_tools as agents_run_tools
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application.proposals import package_changes as agents_package_changes
from utk_curio.backend.app.agents.domain import agent_text, labels, package_tools
from utk_curio.backend.app.agents.domain import networks as domain_networks
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.packages import service as packages_services

#: What a tool's function is handed first (``packages/domain/tools.py``'s ``TAKES``).
LINES = "lines"
#: The parameters Curio adds that say where a call works.
PLACE = ("nodeId", "view", "layer", "key")


def run(
    user_key: str, project_id: str, loop_ctx: dict, contract: tools.PackageTool, params: dict, minted: list,
) -> tuple[str, object]:
    """The ``(status, text)`` a call of *contract*'s tool with *params* answers
    the model, for the person the turn asks for, on the dataflow *project_id*
    that *user_key* stores. Its card joins *minted*, the turn's parts, unless
    the call goes on from an earlier answer (``from``). A call whose parameters
    do not fit reads nothing."""
    with in_its_words(contract):
        if contract.tool.changes:
            return agents_package_changes.run(user_key, project_id, loop_ctx, contract, params, minted)
        try:
            asked = asked_of(contract, params)
            call = _Call(user_key, project_id, loop_ctx, contract, asked)
            return "ok", _answered(call, _read(call, function_of(contract, asked)), minted)
        except networks.Refused as refused:
            text = tools._truncate(refused.text)
            return ("refused", agents_tool_rounds.ParamRefusal(text)) if refused.params else ("error", text)


def in_its_words(contract: tools.PackageTool):
    """A block in which Curio's messages are said in the words of *contract*'s
    tool, then in those of every package's tool."""
    return agent_text.in_the_words_of(contract.text.messages, tools.tool_text(tools.PACKAGE_TOOL).messages)


# ── what the call asks ───────────────────────────────────────────────────────

def asked_of(contract: tools.PackageTool, params: dict, curios: Optional[tuple] = None) -> dict:
    """The parameters of a call of *contract*'s tool, those it gives as null
    left out, each checked by the tool's manifest: its own, and those Curio
    adds, or only those of them *curios* names (``view.select``). Raises
    ``networks.Refused``, naming all that do not fit."""
    tool = contract.tool
    return _checked(contract, params, {
        **{name: schema for name, schema in tool.curios.items() if curios is None or name in curios}, **tool.parameters,
    }, tool.required)


def place_of(contract: tools.PackageTool, params: dict) -> dict:
    """Where a call of *contract*'s tool works, the parameters :data:`PLACE`
    names, checked as :func:`asked_of` checks them. A change finds its place
    before the others are judged."""
    takes = {name: schema for name, schema in contract.tool.curios.items() if name in PLACE}
    return _checked(contract, {name: value for name, value in params.items() if name in takes}, takes, ())


def _checked(contract: tools.PackageTool, params: dict, takes: dict, required: tuple) -> dict:
    tool, given = contract.tool, {name: value for name, value in params.items() if value is not None}
    problems = []
    if unknown := sorted(str(name) for name in given if name not in takes):
        problems.append(agent_text.message("package-tool.unknown-params", tool=contract.id, keys=", ".join(takes),
                                           unknown=", ".join(unknown)))
    if missing := [name for name in required if name not in given]:
        problems.append(agent_text.message("package-tool.missing-params", tool=contract.id, missing=", ".join(missing)))
    asked = {name: _whole_numbers(value) for name, value in given.items() if name in takes}
    for name, value in asked.items():
        if (schema := tool.problem_in(name, value)) is None:
            continue
        numbers, of_each = tool.entries_that_do_not_fit(name, value)
        problems.append(agent_text.message(
            "package-tool.bad-entries", tool=contract.id, name=name, numbers=", ".join(map(str, numbers)),
            schema=json.dumps(of_each, ensure_ascii=False),
        ) if numbers else agent_text.message(
            "package-tool.bad-param", tool=contract.id, name=name, schema=json.dumps(schema, ensure_ascii=False)))
    if problems:
        raise networks.Refused("\n".join(problems), params=True)
    return asked


def _whole_numbers(value):
    """*value* with each whole number in it as Python's: a model may write 3 as
    3.0, which JSON takes for the same number."""
    if isinstance(value, float) and value.is_integer() and abs(value) <= 2**53:
        return int(value)
    if isinstance(value, list):
        return [_whole_numbers(one) for one in value]
    if isinstance(value, dict):
        return {name: _whole_numbers(held) for name, held in value.items()}
    return value


def function_of(contract: tools.PackageTool, asked: dict, **more) -> dict:
    """What the sandbox calls of *contract*'s tool, for the call *asked*
    (``sandbox/util/tool_calls.py``): its function, its own parameters, its
    rows and those the call asks for, and the names Curio's answer takes. In
    place of its rows, the places of those of some kinds with ``picks``."""
    tool = contract.tool
    return {
        "module": tool.module, "function": tool.function, "takes": tool.takes,
        "parameters": {name: value for name, value in asked.items() if name in tool.parameters},
        "rows": {"name": tool.rows.name, "kinds": list(tool.rows.kinds)} if tool.rows is not None else None,
        "taken": list(tool.said_by_curio), **{name: asked[name] for name in ("kind", "from") if name in asked}, **more,
    }


@dataclass(frozen=True)
class _Call:
    """A call of *contract*'s tool with the parameters *asked*, checked, in
    the run *loop_ctx* is of, on the dataflow *project_id* that *user_key*
    stores."""

    user_key: str
    project_id: str
    loop_ctx: dict
    contract: tools.PackageTool
    asked: dict


# ── what it reads ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class _Answer:
    """What the sandbox answered a call, *answer*, the saved keys of the
    person who asked taken out of it, with what Curio says beside it: *where*
    the call worked, field by field, what was *read*, a sentence each, what
    names the *layer* a later call would name again, and a *note*."""

    answer: dict
    node_id: str
    where: dict
    read: list
    layer: dict
    note: Optional[str] = None


def _read(call: _Call, function: dict) -> _Answer:
    """What *function* answers on what *call* names."""
    spec = dataflow_docs.read(call.user_key, call.project_id)
    return (_on_lines if call.contract.tool.takes == LINES else _on_an_output)(call, function, spec)


def find_lines(user_key: str, project_id: str, loop_ctx: dict, contract: tools.PackageTool, spec, named: networks.Named,
               asked: dict, function: dict, change: Optional[Callable[[networks.Feed], dict]] = None,
               words: Optional[Callable[[networks.Feed, str, dict], Optional[str]]] = None) -> networks.Found:
    """The lines *named* names, with what *function* of *contract*'s tool
    answers of them, read as every tool on a map's lines reads them
    (``networks.find``). *asked* is the call, whose ``key`` names each line.
    For a tool that changes them, *change* gives what its function is handed
    of the Map Editor of a feed (``tool_calls.Lines``), and *words* what a
    change says of a refusal."""
    def asks(workflow, who, drawn, feed, tables, held, _asked) -> dict:
        reads = networks.reads_of(who, held)
        editor = named.name_of(feed.node_id) if feed.reading is not None else None
        return _ask(contract, who, project_id, held, reads, workflow.input_slots(feed.node_id), {
            **function, "map": networks.layers_of(workflow, drawn, feed, tables, held),
            "layer": named.layer, "key": asked.get("key"), "node": named.name, "editor": editor,
            **({"change": change(feed)} if change is not None else {})})

    def said(feed, code, meta) -> Optional[str]:
        failed = _failed(contract, code, meta)
        return words(feed, code, meta) if failed is None and words is not None else failed

    return networks.find(user_key, project_id, loop_ctx, spec, named, {}, said, asks)


def _on_lines(call: _Call, function: dict, spec) -> _Answer:
    from utk_curio.common import redaction

    asked = call.asked
    named = networks.named_by(call.user_key, call.project_id, call.loop_ctx, spec, asked)
    try:
        found = find_lines(call.user_key, call.project_id, call.loop_ctx, call.contract, spec, named, asked, function)
    except networks.Refused as refused:
        raise networks.no_editor_either(refused, named, agents_run_tools.changes_lines(call.loop_ctx)) from None
    told = redaction.redact_tree(found.answer, found.keys)
    read, drawn = told["read"], named.drawn
    shown = drawn.table_of(read["layer"], read.get("workspace"))
    return _Answer(
        told["answer"], named.node_id,
        {"nodeId": drawn.node_id, **({"view": shown.view} if shown and shown.view else {}),
         "editor": {"nodeId": found.feed.node_id, "name": found.editor} if found.editor else None,
         "layer": read["layer"], "key": read["key"], "selects": shown.fields[0] if shown and shown.fields else None},
        domain_networks.what_was_read(read, found.results.kind, found.editor),
        {**({"view": asked["view"]} if "view" in asked else {}), "layer": read["layer"], "key": read["key"]},
        agent_text.message("network.no-map", editor=found.editor) if drawn.node_id is None else None,
    )


def _on_an_output(call: _Call, function: dict, spec) -> _Answer:
    """What *function* answers on what the node *call* names gave."""
    from utk_curio.common import redaction

    node = node_named(call.loop_ctx, spec, call.asked)
    gave = find_output(call.user_key, call.project_id, call.loop_ctx, call.contract, spec, node, function)
    source = (agent_text.message("view-select.source-last") if gave.results.kind == "last"
              else agent_text.message("view-select.source-saved"))
    return _Answer(redaction.redact_tree(gave.answer, gave.keys), node["id"],
                   {"nodeId": node["id"], "source": gave.results.kind},
                   [agent_text.message("network.summary-results", results=source)], {})


@dataclass(frozen=True)
class Gave:
    """What the sandbox answered a call on what the node *name* gave, *answer*
    as it came: *who* asked, whose *results* it was handed
    (``node_outputs.ForEveryone``), and the saved *keys* to take out of
    whatever is said of it."""

    name: str
    who: dict
    results: node_outputs.ForEveryone
    answer: dict
    keys: list


def node_named(loop_ctx: dict, spec, asked: dict) -> dict:
    """The node of *spec* the call *asked* names, else the one its agent is
    attached to."""
    node_id = tools._resolve_node_id(loop_ctx.get("target"), asked)
    if not node_id:
        raise networks.Refused(agent_text.message("tools.no-node-id"), params=True)
    if spec is None:
        raise networks.Refused(agent_text.message("mint.no-saved-spec"))
    node = next((one for one in spec["dataflow"]["nodes"] if isinstance(one, dict) and one.get("id") == node_id), None)
    if node is None:
        raise networks.Refused(agent_text.message("tools.node-not-in-spec", node_id=repr(node_id)), params=True)
    return node


def find_output(user_key: str, project_id: str, loop_ctx: dict, contract: tools.PackageTool, spec, node: dict,
                function: dict) -> Gave:
    """What *function* of *contract*'s tool answers on what *node* of *spec*
    gave, as a node below it gets it: its last result, whoever ran it, else the
    dataflow's saved output."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.projects.repositories import NotFoundError
    from utk_curio.common import redaction

    name = labels.node_label(node, templates=template_labels(user_key, project_id))
    who = node_outputs.who_asks(loop_ctx, project_id)
    keys = askers.saved_key_values(askers.keys_account(user_key, who["asker"]))
    try:
        results = _given(user_key, project_id, spec, node["id"], who)
        if results.held is None:
            given = output_reads.node_output(who["asker"], user_key, project_id, spec, node["id"])
            raise _nothing_given(contract, who, results, given, name)
        reads = networks.reads_of(who, results.held)
        return Gave(name, who, results, _ask(contract, who, project_id, results.held, reads, [0], function)["answer"], keys)
    except NotFoundError:
        raise networks.Refused(agent_text.message("mint.no-saved-spec")) from None
    except output_reads.MatchRefused as refused:
        meta = redaction.redact_tree(refused.meta if isinstance(refused.meta, dict) else {}, keys)
        raise networks.Refused(
            _failed(contract, refused.code, meta)
            or agent_text.message("package-tool.not-run", tool=contract.id, status=refused.status)) from None


def _given(user_key: str, project_id: str, spec, node_id: str, who: dict) -> node_outputs.ForEveryone:
    """What the node *node_id* of *spec* gave, for an ask of *who*."""
    from utk_curio.backend.app.execution.node_exec import input_names, parse_input_ref
    from utk_curio.backend.app.projects import output_reads

    return node_outputs.for_everyone(
        who, lambda person: output_reads.node_output(person, user_key, project_id, spec, node_id),
        lambda ref: input_names(parse_input_ref(ref)))


def changed_since(user_key: str, project_id: str, node_id: str, gave: Gave) -> Callable[[dict], Optional[str]]:
    """What says why a change worked out on what the node *node_id* *gave*
    does not land on the dataflow as it is by then, as
    ``networks.changed_since`` says it of lines: the node gave something else
    since."""
    def changed(now: dict) -> Optional[str]:
        results = _given(user_key, project_id, now, node_id, gave.who)
        same = node_outputs.files_of(results) == node_outputs.files_of(gave.results)
        return None if same else agent_text.message("package-tool.output-changed", node=gave.name)

    return changed


def _nothing_given(contract, who: dict, results: node_outputs.ForEveryone, given, name: str) -> networks.Refused:
    """Why there is no stored output of the node *name* to read for an answer
    that everyone in the dataflow reads (*results*), *given* being what the
    asker's canvas holds of it."""
    if results.private is not None:
        return networks.Refused(agent_text.message("network.private-no-saved", name=who["name"], owner=who["owner_name"]))
    if given.role == "browser":
        return networks.Refused(agent_text.message("package-tool.browser-output", node=name, tool=contract.id))
    return networks.Refused(agent_text.message("package-tool.no-output", node=name, tool=contract.id))


def _ask(contract: tools.PackageTool, who: dict, project_id: str, held: node_outputs.Held, reads, slots, function) -> dict:
    """What the sandbox answers *function* of *contract*'s tool on *held*,
    whose stored outputs *reads* reads, over the circles *slots*
    (``output_reads.call_tool``)."""
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import output_reads

    return output_reads.call_tool(
        held.ref, slots, reads, function,
        package_modules=packages_services.tool_modules(contract.package, project_id),
        runs_as=node_exec.runs_as(who["asker"], project_id, reads, kept_on=held.dataflow),
    )


# ── why it did not answer ────────────────────────────────────────────────────

def _failed(contract: tools.PackageTool, code: Optional[str], meta: dict) -> Optional[str]:
    """Why the function of *contract*'s tool gave no answer, by the sandbox's
    refusal *code*, with what it says in its *meta*; None for a refusal of
    anything else."""
    package, why = contract.package.manifest.name, str(meta.get("why") or "")
    if code == "tool-raised":
        return agent_text.message("package-tool.raised", tool=contract.id, package=package, why=why)
    if code == "tool-answer":
        return agent_text.message("package-tool.no-answer", tool=contract.id, package=package, why=why)
    if code == "tool-too-much":
        return agent_text.message("package-tool.too-much", tool=contract.id, package=package,
                                  megabytes=meta.get("megabytes"))
    if code == "tool-time":
        return agent_text.message("package-tool.out-of-time", tool=contract.id, seconds=meta.get("seconds"))
    if code == "tool-memory":
        return agent_text.message("package-tool.out-of-memory", tool=contract.id)
    if code == "tool-ended":
        return agent_text.message("package-tool.ended", tool=contract.id, package=package)
    return None


# ── its answer ───────────────────────────────────────────────────────────────

def raise_its_refusal(answer: dict) -> None:
    """Raise ``networks.Refused`` in the tool's own words when *answer* is its
    function's refusal of the call."""
    if "refused" in answer:
        raise networks.Refused(answer["refused"], params=answer["parameters"])


def _answered(call: _Call, found: _Answer, minted: list) -> str:
    """The answer the model reads, as JSON: the summary, then where the call
    worked, the tool's facts, the number the next answer goes on from and the
    rows. The call's part joins *minted*. A call the function refuses raises
    ``networks.Refused`` in its words."""
    contract, answer = call.contract, found.answer
    raise_its_refusal(answer)
    tool = contract.tool
    if call.asked.get("from") is None:
        own = {name: value for name, value in call.asked.items() if name in tool.parameters}
        part = package_tools.part_of(contract.id, contract.package.manifest.name, found.node_id,
                                     {**found.layer, **own}, answer)
        if part is not None and part not in minted:
            minted.append(part)
    record = {
        "summary": " ".join([answer["summary"], *found.read]), **found.where, **answer["facts"],
        **({"next": answer["next"], tool.rows.name: answer["rows"]} if tool.rows is not None else {}),
        **({"note": found.note} if found.note else {}),
    }
    return tools._truncate(json.dumps(record, ensure_ascii=False))
