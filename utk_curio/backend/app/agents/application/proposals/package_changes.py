"""A call of a package's tool that changes the dataflow: what its function gives, landed as the agent's change.

``package_calls.run`` hands such a call here. The function gives one of three
things (``sandbox/util/tool_answers.py``), and Curio makes it at once, for
everyone in the dataflow, with the card and the Undo a change of that kind has
(``changes.py``):

* ``changes``, edits of the lines it was handed: they go into the list of the
  Map Editor that feeds the layer, as the fixes of a network do
  (``map_changes.py``), once Curio has read the layer again and worked them out
  on its lines (``line_edits.worked_out``);
* ``settings`` of the node the call names, as ``node.settings.write`` sets
  them;
* ``select``, rows of the table it was handed: selected in the view the call
  names, as ``view.select`` selects (``view_selects.py``).

Any other thing refuses the call whole, and nothing lands. Nor does a change
once what its function worked it out on is something else, or its turn stopped
(``changes.as_it_is_now``). With ``save``, for a tool that ``saves``, Curio
turns on that Map Editor's Save output dataset.

The dataflow's owner, the editors the owner invited and a hosted guest in a
copy of their own ask it (``map_changes.may_write``). The call finds the place
it names before its other parameters are judged. That no Map Editor feeds a map
is said first for a tool that saves, whose changes go into one. For any other
it is said once the function gave some, and beside what has to run before there
are lines (``networks.no_editor_either``).

The model reads the function's summary, then where the change is and how it is
undone, then what the function says last. The card names the package.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from utk_curio.backend.app.agents.application import networks, package_calls, tools
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.application.proposals import map_changes as agents_map_changes
from utk_curio.backend.app.agents.application.proposals import mint as agents_mint
from utk_curio.backend.app.agents.application.proposals import view_selects as agents_view_selects
from utk_curio.backend.app.agents.domain import agent_text, map_changes
from utk_curio.backend.app.collaboration import dataflow_docs


@dataclass(frozen=True)
class _Call:
    """A call of *contract*'s tool in the run *loop_ctx* is of, on *spec*, the
    dataflow *project_id* that *user_key* stores as it is now: what it gives,
    *params*, those that hold nothing left out."""

    user_key: str
    project_id: str
    loop_ctx: dict
    contract: tools.PackageTool
    spec: dict
    params: dict

    @property
    def about(self) -> tuple:
        """What every step of the change is of."""
        return self.user_key, self.project_id, self.loop_ctx


def run(
    user_key: str, project_id: str, loop_ctx: dict, contract: tools.PackageTool, params: dict, minted: list,
) -> tuple[str, object]:
    """The ``(status, text)`` a call of *contract*'s tool, one that changes,
    with *params* answers the model. The card of the change joins *minted*, the
    turn's parts, and so does what a refusal shows of what the user can do."""
    refusal = agents_map_changes.may_write(project_id, loop_ctx)
    if refusal is not None:
        return "refused", refusal
    given = {name: value for name, value in params.items()
             if value is not None and not (name == "save" and value is False)}
    try:
        call = _Call(user_key, project_id, loop_ctx, contract, dataflow_docs.live(user_key, project_id), given)
        status, text, card = _made(call, package_calls.place_of(contract, given))
    except networks.Refused as refused:
        text = tools._truncate(refused.text)
        status, text = "refused", agents_tool_rounds.ParamRefusal(text) if refused.params else text
        card = agents_map_changes.once_a_turn(loop_ctx, refused.card)
    if card is not None:
        minted.append(card)
    return status, text


def _made(call: _Call, place: dict) -> tuple:
    """``(status, text, card)`` of *call*, which works at *place*: what its
    function gives, landed."""
    if call.contract.tool.takes == package_calls.LINES:
        named = networks.named_by(*call.about, call.spec, place)
        if call.contract.tool.saves:
            agents_map_changes.in_an_editor(named)
            if call.params.get("save") is True:
                return _saved(call, named)
        return _on_lines(call, named)
    node = package_calls.node_named(call.loop_ctx, call.spec, place)
    asked = package_calls.asked_of(call.contract, call.params)
    gave = package_calls.find_output(*call.about, call.contract, call.spec, node,
                                     package_calls.function_of(call.contract, asked, change={}))
    said = _said(gave.answer, gave.keys)
    if "settings" in said:
        return _settings(call, node["id"], gave.name, said,
                         package_calls.changed_since(call.user_key, call.project_id, node["id"], gave))
    return _selected(call, said, lambda rows, says: agents_view_selects.select_rows(
        *call.about, call.spec, node, gave.name, asked, gave, rows, says, card_of(call.contract, said, gave.name)))


def _on_lines(call: _Call, named: networks.Named) -> tuple:
    """What the function gives of the lines *named* names, landed."""
    asked = package_calls.asked_of(call.contract, call.params)
    by = agents_map_changes.writer(call.user_key, call.spec, call.loop_ctx)

    def change(feed: networks.Feed) -> dict:
        made = agents_map_changes.made_so_far(call.loop_ctx, call.contract.id, feed.node_id)
        return {"by": by, "most": agents_map_changes.room_in(feed), "made": [
            {"label": one.kind, "edits": one.edits, "added": one.added, "removed": one.removed} for one in made]}

    try:
        found = package_calls.find_lines(*call.about, call.contract, call.spec, named, asked,
                                         package_calls.function_of(call.contract, asked), change, _refusals(call, named))
    except networks.Refused as refused:
        # Its function may give edits, once it has the lines.
        raise networks.no_editor_either(refused, named, True) from None
    said = _said(found.answer["answer"], found.keys)
    if "settings" in said:
        return _settings(call, named.node_id, named.name, said,
                         networks.changed_since(call.user_key, call.project_id, call.spec, named, found))
    if "select" in said:
        return _selected(call, said, lambda rows, says: agents_view_selects.select_lines(
            *call.about, call.spec, named, found, asked, rows, says, card_of(call.contract, said, named.name)))
    return _edited(call, named, found, asked, by, found.answer["answer"]["changes"], said)


def _refusals(call: _Call, named: networks.Named):
    """What words the sandbox's refusals of a change of the lines *named*
    names: of its function's call, and of the read that works its edits out."""
    def words(feed: networks.Feed, code: str, meta: dict) -> str | None:
        if code == "outside":
            return _outside(call, _why_outside(meta))
        return agents_map_changes.refusal_of(call.project_id, call.loop_ctx, named, feed, code, meta)

    return words


def _said(answer: dict, keys: list) -> dict:
    """*answer*, a function's, the saved *keys* of the person who asked taken
    out of it. One that refuses the call raises ``networks.Refused``."""
    from utk_curio.common import redaction

    said = redaction.redact_tree(answer, keys)
    package_calls.raise_its_refusal(said)
    return said


def card_of(contract: tools.PackageTool, said: dict, node_name: str) -> dict:
    """What the card of a change says of *contract*'s tool: its id, as
    ``tool``, its ``package``'s name and, when its function gives one, *said*,
    the ``title``, in which the page names the node for ``{node}``, and the
    change's ``summary``, that title with *node_name*."""
    of = {"tool": contract.id, "package": contract.package.manifest.name}
    title = said.get("title")
    return {**of, "title": title, "summary": title.replace("{node}", node_name)} if title else of


def _answer(said: dict, sentences: list, left: list = ()) -> str:
    """What the model reads: the function's summary, Curio's *sentences* and
    what the function says last, then what the agent does next and what the
    change *left*, each only when there is some."""
    curios = [sentence if sentence.endswith(".") else f"{sentence}." for sentence in sentences]
    return tools._truncate(json.dumps({
        "summary": " ".join([said["summary"], *curios, *([said["soFar"]] if "soFar" in said else [])]),
        **({"next": said["next"]} if "next" in said else {}), **({"left": list(left)} if left else {}),
    }, ensure_ascii=False))


def _outside(call: _Call, why: str) -> str:
    return agent_text.message("package-tool.outside", tool=call.contract.id, package=call.contract.package.manifest.name,
                              why=why)


# ── each kind of change ──────────────────────────────────────────────────────

def _saved(call: _Call, named: networks.Named) -> tuple:
    """``save``, which Curio answers by itself: the call gives nothing else but
    where."""
    others = [name for name in call.params if name != "save" and name not in package_calls.PLACE]
    if others:
        raise networks.Refused(agent_text.message("package-tool.save-alone", tool=call.contract.id,
                                                  others=", ".join(others)), params=True)
    return agents_map_changes.save(*call.about, call.spec, named, card_of(call.contract, {}, named.name))


def _settings(call: _Call, node_id: str, name: str, said: dict, unless) -> tuple:
    """The settings a function gave (*said*) of the node *node_id*, which the
    call names *name*, set as ``node.settings.write`` sets them, *unless* what
    it read is something else by then."""
    settings = said["settings"]
    others = [key for key in settings if key not in agents_mint._SETTING_PARAMS]
    if others:
        raise networks.Refused(_outside(call, agent_text.message(
            "package-tool.other-settings", others=", ".join(others), settings=", ".join(agents_mint._SETTING_PARAMS))))
    status, text, card = agents_mint._mint_node_settings_write(
        *call.about, {"params": {**settings, "nodeId": node_id}}, of=card_of(call.contract, said, name), unless=unless)
    if isinstance(text, agents_tool_rounds.ParamRefusal):
        raise networks.Refused(agent_text.message("package-tool.settings-not-taken", tool=call.contract.id, node=name,
                                                  why=text), params=True)
    return status, _answer(said, [text]) if status == agents_changes.LANDED else text, card


def _selected(call: _Call, said: dict, selects) -> tuple:
    """The rows a function gave, selected by *selects*, handed them and what
    words which they are; none changes nothing."""
    def says(count: str, source: str, field: str, values: str) -> str:
        return agent_text.message("view-select.picked-by-a-tool", count=count, source=source, field=field, values=values)

    if not said["select"]:
        return "ok", _answer(said, []), None
    status, text, card = selects(said["select"], says)
    return status, _answer(said, [text]) if status == agents_changes.LANDED else text, card


def _edited(call: _Call, named: networks.Named, found: networks.Found, asked: dict, by: str, changes: list,
            said: dict) -> tuple:
    """The *changes* a function gave of the lines *found* read, landed in their
    Map Editor's list under the name of the agent *by* (``map_changes.land``);
    none changes nothing."""
    from utk_curio.common import redaction

    left = [{**place, "lines": list(map(map_changes.named, place["lines"]))} for place in said["left"]]
    if not changes:
        return "ok", _answer(said, [], left), None
    if found.feed.reading is None:
        raise agents_map_changes.no_editor(named)
    worked = networks.again(named, found, {"edits": {
        "layer": named.layer, "key": asked.get("key"), "changes": [one["edits"] for one in changes],
        "names": [[*one["on"], *one["cornered"]] for one in changes]}}, _refusals(call, named))
    editor, of = found.editor, card_of(call.contract, said, found.editor)
    lost = redaction.redact_tree(worked["columnsLeft"], found.keys)
    sentences = [
        *([agent_text.message("network-fix.columns-left", columns=", ".join(lost))] if lost else []),
        agent_text.message("network-fix.landed"),
        *map_changes.seen_in(editor, *networks.below(call.user_key, named, found.feed.node_id)),
    ]
    return agents_changes.land(*call.about, call.spec, {
        "tool": call.contract.id, "kind": agents_changes.NETWORK, "nodeId": found.feed.node_id, "editor": editor,
        "summary": of["summary"], "by": by,
        "code": agents_map_changes.composed(
            named, found, [f"{by}, {one['label']}" for one in changes], worked["edits"], worked["editor"]),
        "fixes": [(_touched(one), told["title"], len(one["edits"]))
                  for one, told in zip(changes, said["changes"], strict=True)],
        "left": left, "kept": {"did": said["later"]} if "later" in said else {},
        "answers": lambda _before, _made: _answer(said, sentences, left),
        "unless": networks.changed_since(call.user_key, call.project_id, call.spec, named, found),
    }, of)


def _why_outside(meta: dict) -> str:
    """Which edit is of something else than a line of the layer, as the
    sandbox's refusal says it in its *meta* (``line_edits.worked_out``)."""
    line = map_changes.named(meta.get("id"))
    if meta.get("why") == "shared-id":
        return agent_text.message("network-fix.shared-id", id=line, count=meta.get("count"))
    if meta.get("why") == "taken":
        return agent_text.message("package-tool.id-taken", id=line)
    if meta.get("why") == "no-shape":
        return agent_text.message("package-tool.no-shape", id=line)
    return agent_text.message("network-fix.no-line", id=line)


def _touched(change: dict) -> dict:
    """The lines *change*, one a function gave, touched, as a landed change
    keeps them (``map_changes.recorded``)."""
    def lines(op: str) -> list:
        return list(dict.fromkeys(line for edit in change["edits"] if edit["op"] == op for line in edit["ids"]))

    redrawn = lines("geometry")
    return {
        "n": change["n"], "kind": change["label"], "on": change["on"],
        "redrew": [line for line in redrawn if line not in change["cornered"]],
        "cornered": [line for line in redrawn if line in change["cornered"]],
        "added": [{"id": edit["id"]} for edit in change["edits"] if edit["op"] == "add"], "removed": lines("remove"),
    }
