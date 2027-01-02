"""A test case's checks: assertions decided from a run's own record, with no model.

A test case of a skill's ``evals/evals.json`` may hold ``checks`` beside its
``assertions`` (``skill_evals.py``). Each check names the assertion it decides,
by its place in the list (from 1), and what the run's record must show; an
assertion several checks name holds when all of them do. A grader model judges
every other assertion, and the benchmark (``benchmark.py``) takes a checked
assertion's result from its checks, which is exact, and counts where the
grader said otherwise.

What a check reads of a run, all of it written by ``skill_eval_worker.py``:
``outputs/calls.json`` (each tool call, its status and, for a call whose
change landed, its arguments; each delegation, its capability and inputs),
``outputs/changes.json`` (the nodes, connections and scenarios the run added,
changed or removed, and the installs that wait for the user's review),
``outputs/candidates.json`` (the rows of its candidates card, when it has
one), ``outputs/reply.md``, the test case's dataflow, for the type of a node
the run did not add and for the tiles of the dashboard before the run, and
the node the run's agent was attached to, if any.

The kinds, each with what it holds (``absent: true`` turns any of them into
"the run did not"):

- ``tool``: the run called ``tool``, and its call landed (status ``ok`` or
  ``applied``, or the ``status`` named); on ``node`` when named, and with
  ``args``, each a dotted path into the call's arguments and the value there.
  ``tool`` may list several tools, a call of any of which counts:
  ``dataflow.try`` and ``dashboard.try`` both try a widget. A call whose
  arguments name no node is on the node the agent is attached to, as the
  tools resolve it (``tools.py``'s ``_resolve_node_id``); so a check names
  ``node`` only on a tool that works on one node, never on ``node.create``
  or ``dataflow.plan.write``.
- ``delegate``: the run delegated ``capability``, on ``node`` when named, and
  the delegation ended ``ok`` (or the ``status`` named). A delegation whose
  inputs name no node and no ``nodeType`` is on the node the agent is
  attached to (``turns/delegates.py``'s ``_delegate_target_node_id``).
- ``node-added``: the run added a node of ``type`` (``count`` of them, when named).
- ``edge-added``: the run added a connection from a node of type ``from`` to
  one of type ``to``; an interaction edge when ``interaction`` is true, a data
  edge when false. An interaction edge carries selections both ways, so one
  drawn the other way counts too. ``fromView`` and ``toView`` name the view
  of an Autark node of several views the edge's handle names at the ``from``
  node and at the ``to`` node (``in/out@<id>``); null is that node's own
  handle, and a check that leaves one out does not ask.
- ``code``: the content of a node the run wrote (its ``node``, a node of its
  ``type``, or any) matches the regular expression ``pattern``. With
  ``absent``, a node was written and none of what it wrote matches.
- ``spec``: the content of a node the run wrote, read as JSON, holds the
  dotted ``path`` (equal to ``equals`` when named). A chip outside a string,
  such as ``"scale": [!! scenario colors !!]``, reads as a string of its own
  text (``code_references.with_chip_placeholders``). With ``absent``, a node
  was written and none of what it wrote holds it.
- ``tile``: the run gave the dashboard tile of ``node`` a place and a size, over
  no other pinned tile (edges that touch cover nothing), and left every other
  tile the dataflow had pinned, where it was and at its size. A tile with no
  place or no size of its own is laid out by the page, so nothing says that
  the run's tile is not over it, and the check does not hold.
- ``offered``: the run offered the user something to approve, which nothing
  brings in before they do: an install that waits for their review (of a
  dataset, a download, a package or a package draft), or a row of its
  candidates card. It is told by the ``tool`` that asked for the install, by
  ``args``, each a dotted path into what is offered and the value there, or
  by a regular expression ``pattern``, matched in what a new node type of a
  package draft opens with: the file its template's ``source`` names, and
  nothing else of the draft. A check that names a ``tool`` reads the installs
  alone.
- ``unchanged``: the run added, changed and removed nothing.
- ``reply``: the reply matches the regular expression ``pattern``, in any case.

A test case of the visual set, whose dataflow has run and is open in a tab,
may hold three more, read from the run's ``outputs/state.json``, which holds
what the dataflow and the chat held at its end. A ``view`` is one of a node of
several, by its id; a node's only view is named by its node alone:

- ``selection``: the view ``view`` of ``node`` (its only one with a selection
  when none is named) holds exactly the values ``values``, in any order, a
  number and its text alike, and goes by ``field`` when named.
  ``"values": []`` is no agent's selection there.
- ``picture``: a call of the model carried a picture of ``node``, of its view
  ``view`` or of its row ``row`` when named. ``node`` may list several nodes,
  any of which counts: a node that shows the rows it is given and the one
  that feeds it hold the same photo in the same row.
- ``network``: what a check of the test case's ``network``, made again after
  the run, finds. Either ``left``, a list of ``{"kind", "line"}``: exactly as
  many problems, one of each entry's kind naming that line; or ``lines``:
  exactly the ids of the lines the map draws.

There a ``tool`` check reads ``outputs/all-calls.json``, which holds the
arguments of every call, so ``args`` can name what a read or a try asked for.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from utk_curio.backend.app.agents.application.proposals.dashboard_writes import PAIRS, PINNED
from utk_curio.backend.app.agents.domain.networks import KINDS as PROBLEM_KINDS
from utk_curio.backend.app.collaboration.shared_selections import is_value
from utk_curio.backend.app.execution import code_references
from utk_curio.backend.app.execution.run_plan import interaction_handle_view

#: The file of a run's ``outputs/`` that holds the rows of its candidates card.
CANDIDATES = "candidates.json"
#: The statuses of a call whose work landed: a read's, and a write's.
LANDED = ("ok", "applied")
#: Each kind, the keys it must hold and the keys it may.
KINDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "tool": (frozenset({"tool"}), frozenset({"status", "node", "args"})),
    "delegate": (frozenset({"capability"}), frozenset({"status", "node"})),
    "node-added": (frozenset({"type"}), frozenset({"count"})),
    "edge-added": (frozenset({"from", "to"}), frozenset({"interaction", "fromView", "toView"})),
    "code": (frozenset({"pattern"}), frozenset({"node", "type"})),
    "spec": (frozenset({"path"}), frozenset({"node", "type", "equals"})),
    "tile": (frozenset({"node"}), frozenset()),
    "offered": (frozenset(), frozenset({"tool", "args", "pattern"})),
    "unchanged": (frozenset(), frozenset()),
    "reply": (frozenset({"pattern"}), frozenset()),
}
#: The kinds that read what a visual run left, and those a visual test case may hold.
SELECTION, PICTURE, NETWORK = "selection", "picture", "network"
VISUAL_KINDS = {
    **KINDS,
    SELECTION: (frozenset({"node", "values"}), frozenset({"view", "field"})),
    PICTURE: (frozenset({"node"}), frozenset({"view", "row"})),
    NETWORK: (frozenset(), frozenset({"left", "lines"})),
}
#: The keys every check may hold.
COMMON = frozenset({"assertion", "kind", "absent"})
#: The edge type an interaction edge carries in a dataflow.
INTERACTION = "Interaction"
#: A node's fields that say where its tile lies on the dashboard, and all that make it a tile.
BOX = tuple(name for pair in PAIRS for name in pair)
TILE = (PINNED, *BOX)


def _any_of(named) -> list:
    """What a check names where it may list several, any of which counts: each
    of them, the one it names, or none."""
    return named if isinstance(named, list) else [] if named is None else [named]


@dataclass(frozen=True)
class Check:
    """One check of a test case: the assertion it decides (from 1), its kind,
    and what that kind holds."""

    assertion: int
    kind: str
    holds: Mapping = field(default_factory=dict)

    @property
    def absent(self) -> bool:
        return bool(self.holds.get("absent"))

    @property
    def nodes(self) -> list:
        """The nodes it names: none, one, or for a picture any of several."""
        return _any_of(self.holds.get("node"))

    @property
    def tools(self) -> list:
        """The tools it names: none, one, or any of several."""
        return _any_of(self.holds.get("tool"))

    def as_dict(self) -> dict:
        return {"assertion": self.assertion, "kind": self.kind, **dict(self.holds)}


def _values(value) -> bool:
    return isinstance(value, list) and all(map(is_value, value))


def _wrong(kind: str, item: Mapping) -> str | None:
    """What is wrong with what *item*, a ``tool`` or an ``offered`` check or
    one of the kinds that read a visual run's state, holds; None when nothing
    is."""
    if kind == "offered" and not {"tool", "args", "pattern"} & set(item):
        return "an offered check needs a tool, args or a pattern"
    if "tool" in item:
        tools = _any_of(item["tool"])
        if not tools or not all(isinstance(one, str) and one.strip() for one in tools):
            return f"tool must name a tool, or list several, not {item['tool']!r}"
    if kind == SELECTION and not _values(item["values"]):
        return "values must be a list of numbers and texts"
    if kind == PICTURE and "row" in item and (
            isinstance(item["row"], bool) or not isinstance(item["row"], int) or item["row"] < 0):
        return "row must be the place of a row, from 0"
    if kind != NETWORK:
        return None
    if ("left" in item) == ("lines" in item):
        return "a network check needs left or lines, one of the two"
    if "lines" in item:
        return None if _values(item["lines"]) else "lines must be a list of the lines' ids"
    if isinstance(item["left"], list) and all(
            isinstance(one, Mapping) and set(one) == {"kind", "line"} and one["kind"] in PROBLEM_KINDS
            and is_value(one["line"]) for one in item["left"]):
        return None
    return f"left must be a list of problems, each its kind, one of {', '.join(PROBLEM_KINDS)}, and a line it names"


def read(raw, assertions: int, where: str, problems: list[str], kinds: Mapping = KINDS) -> tuple[Check, ...]:
    """The checks of a test case whose ``checks`` is *raw*, which has
    *assertions* assertions, each of one of *kinds*; each problem goes to
    *problems*, named from *where*."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        problems.append(f"{where}: checks must be a list")
        return ()
    found = []
    for at, item in enumerate(raw, start=1):
        here = f"{where}: checks[{at}]"
        if not isinstance(item, Mapping):
            problems.append(f"{here} is no object")
            continue
        kind, number = item.get("kind"), item.get("assertion")
        if kind not in kinds:
            problems.append(f"{here}: kind must be one of {', '.join(sorted(kinds))}, not {kind!r}")
            continue
        if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= assertions:
            problems.append(f"{here}: assertion must be the place of one of its {assertions} assertions, "
                            f"from 1, not {number!r}")
            continue
        needed, allowed = kinds[kind]
        missing = sorted(needed - set(item))
        unknown = sorted(set(item) - needed - allowed - COMMON)
        if missing:
            problems.append(f"{here}: a {kind} check needs {', '.join(missing)}")
        if unknown:
            problems.append(f"{here}: a {kind} check takes no {', '.join(unknown)}")
        for key in ("pattern",):
            if key in item:
                try:
                    re.compile(str(item[key]))
                except re.error as exc:
                    problems.append(f"{here}: its pattern is no regular expression: {exc}")
        if "args" in item and not isinstance(item["args"], Mapping):
            problems.append(f"{here}: args must be an object of dotted paths and values")
        if "count" in item and (not isinstance(item["count"], int) or isinstance(item["count"], bool)
                                or item["count"] < 1):
            problems.append(f"{here}: count must be a whole number above 0")
        wrong = None if missing or unknown else _wrong(kind, item)
        if wrong:
            problems.append(f"{here}: {wrong}")
        if not missing and not unknown:
            found.append(Check(assertion=number, kind=kind,
                               holds={key: value for key, value in item.items() if key not in ("assertion", "kind")}))
    return tuple(found)


# --- A run, as the checks read it ---------------------------------------------------


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


@dataclass
class RunRecord:
    """What the checks read of one task run."""

    calls: list = field(default_factory=list)
    changed: dict = field(default_factory=dict)
    reply: str = ""
    #: The type of each node of the dataflow the run started on, by its id.
    types: dict = field(default_factory=dict)
    #: Of each of them, by its id, what the dashboard reads of it (:data:`TILE`).
    tiles: dict = field(default_factory=dict)
    #: The node the run's agent was attached to, or None on the canvas.
    attached: str | None = None
    #: What a visual run left (``outputs/state.json``): the agents' selections,
    #: by node and view, the pictures its chat holds, and what a new check of
    #: its network finds. Empty for a run of the text set.
    state: dict = field(default_factory=dict)
    #: What the run offered the user to approve: the installs that wait for
    #: their review, then the rows of its candidates card.
    offers: list = field(default_factory=list)

    @classmethod
    def of(cls, folder: Path, dataflow: Path | None = None, attached: str | None = None) -> "RunRecord":
        """The record of the run in *folder* (``.../run-<k>``), whose test case
        started on *dataflow* with its agent attached to the node *attached*."""
        folder = Path(folder)
        changes = _json(folder / "outputs" / "changes.json") or {}
        try:
            reply = (folder / "outputs" / "reply.md").read_text(encoding="utf-8")
        except OSError:
            reply = ""
        types, tiles = {}, {}
        spec = _json(dataflow) if dataflow else None
        if isinstance(spec, Mapping):
            for node in (spec.get("dataflow") or {}).get("nodes") or []:
                if isinstance(node, Mapping) and node.get("id") is not None:
                    types[str(node["id"])] = str(node.get("type") or "")
                    tiles[str(node["id"])] = {name: node.get(name) for name in TILE}
        # A visual run keeps every call's arguments, in a file no grader is
        # shown: there null is a call that gave none, as an empty object is.
        calls = _json(folder / "outputs" / "all-calls.json")
        if calls is None:
            calls = _json(folder / "outputs" / "calls.json")
        elif isinstance(calls, list):
            calls = [{**call, "arguments": call.get("arguments") or {}} if isinstance(call, Mapping) else call
                     for call in calls]
        state = _json(folder / "outputs" / "state.json")
        offers = [*(changes.get("awaiting_review") or []), *(_json(folder / "outputs" / CANDIDATES) or [])]
        return cls(calls=calls if isinstance(calls, list) else [],
                   changed=changes.get("changed") if isinstance(changes.get("changed"), dict) else {},
                   reply=reply, types=types, tiles=tiles, attached=attached,
                   state=state if isinstance(state, dict) else {},
                   offers=[offer for offer in offers if isinstance(offer, Mapping)])

    def _of(self, kind: str, how: str) -> list:
        found = (self.changed.get(kind) or {}).get(how)
        return [item for item in found if isinstance(item, Mapping)] if isinstance(found, list) else []

    def added_nodes(self) -> list:
        return self._of("nodes", "added")

    def type_of(self, node_id) -> str:
        for node in self.added_nodes():
            if str(node.get("id")) == str(node_id):
                return str(node.get("type") or "")
        return self.types.get(str(node_id), "")

    def written(self, node: str | None = None, type_: str | None = None) -> list[str]:
        """The contents the run wrote: each added node's, and each changed
        node's content after the change, of the node or type named."""
        found = []
        for added in self.added_nodes():
            if self._names(added, node, type_) and isinstance(added.get("content"), str):
                found.append(added["content"])
        for changed in self._of("nodes", "changed"):
            after = ((changed.get("changes") or {}).get("content") or {}).get("after")
            if self._names(changed, node, type_) and isinstance(after, str):
                found.append(after)
        return found

    def pinned(self, *, after: bool) -> dict:
        """The place and size of each tile of the dashboard, by its node's id,
        before the run or *after* it: x, y, width and height, each None where
        the node holds none."""
        nodes = {node: dict(tile) for node, tile in self.tiles.items()}
        if after:
            for added in self.added_nodes():
                nodes[str(added.get("id"))] = {name: added.get(name) for name in TILE}
            for changed in self._of("nodes", "changed"):
                changes = changed.get("changes") or {}
                nodes.setdefault(str(changed.get("id")), {}).update(
                    {name: changes[name].get("after") for name in TILE if name in changes})
            for removed in self._of("nodes", "removed"):
                nodes.pop(str(removed.get("id")), None)
        return {node: tuple(tile.get(name) for name in BOX) for node, tile in nodes.items() if tile.get(PINNED)}

    @staticmethod
    def _names(item: Mapping, node: str | None, type_: str | None) -> bool:
        return (node is None or str(item.get("id")) == str(node)) and (type_ is None or item.get("type") == type_)


def _at(value, path: str):
    """The value at the dotted *path* in *value*, and whether it is there."""
    for part in path.split("."):
        if isinstance(value, Mapping) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None, False
    return value, True


def _opens_with(offer: Mapping) -> list[str]:
    """What each node type that *offer*, a package draft, adds opens with: the
    text of the file its template's ``source`` names. Nothing else of a draft
    fills a node a person drops, so a node type that names no file of the
    draft is left out, as it opens empty."""
    files = offer.get("files") or {}
    try:
        templates = json.loads(files.get("manifest.json", "{}")).get("templates") or []
    except ValueError:
        return []  # the record cut a manifest this long
    added = _at(offer, "diff.templates.added")[0] or []
    return [files[template["source"]] for template in templates
            if template["id"] in added and template.get("source") in files]


def _is_offered(check: Check, offer: Mapping) -> bool:
    """Whether *offer*, one the run made, is what an ``offered`` *check* names."""
    holds = check.holds
    if "tool" in holds and offer.get("tool") not in check.tools:
        return False
    if not all(_at(offer, path) == (value, True) for path, value in (holds.get("args") or {}).items()):
        return False
    return "pattern" not in holds or any(
        re.search(str(holds["pattern"]), text, re.MULTILINE) for text in _opens_with(offer))


def _node_of(arguments, attached: str | None = None) -> str | None:
    """The node a call's recorded *arguments* name, else *attached*; None for
    a call whose arguments the record does not hold."""
    if not isinstance(arguments, Mapping):
        return None
    for key in ("nodeId", "node", "id"):
        if arguments.get(key) is not None:
            return str(arguments[key])
    return attached


def _covers(tile: tuple, other: tuple) -> bool:
    """Whether *tile* and *other*, each its x, y, width and height, lie over
    each other; two whose edges touch do not."""
    x, y, width, height = tile
    left, top, wide, high = other
    return x < left + wide and left < x + width and y < top + high and top < y + height


def _placed_clear(node: str, run: RunRecord) -> bool:
    """Whether *run* gave the tile of *node* a place and a size over no other
    tile, and left every other tile as it was."""
    before, after = run.pinned(after=False), run.pinned(after=True)
    tile = after.pop(node, None)
    if tile is None or None in tile or tile == before.pop(node, None):
        return False
    return (all(after.get(other) == was for other, was in before.items())
            and not any(None in other or _covers(tile, other) for other in after.values()))


def _alike(values) -> frozenset:
    """*values* as texts, so that a number and its text are one."""
    return frozenset(str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)
                     for value in values)


def _selects(holds: Mapping, views: Mapping) -> bool:
    """Whether the selections of a node, *views*, hold what a ``selection`` check *holds*."""
    held = [views.get(holds["view"])] if "view" in holds else list(views.values())
    held = [entry for entry in held if isinstance(entry, Mapping) and entry.get("values")]
    if not holds["values"]:
        return not held
    return (len(held) == 1 and _alike(held[0]["values"]) == _alike(holds["values"])
            and ("field" not in holds or held[0].get("field") == holds["field"]))


def _lines_named(problem: Mapping) -> frozenset:
    """The lines *problem*, one a check of a network lists, names: all but the
    line a part that is cut off lies nearest to, which is not in it."""
    ends = ("line",) if problem.get("kind") == "part" else ("line", "to")
    return _alike([*(problem[key] for key in ends if key in problem), *(problem.get("lines") or ())])


def _each_left(left: list, problems: list) -> bool:
    """Whether each entry of *left* names a problem of its own among
    *problems*, and none is over."""
    if len(left) != len(problems):
        return False
    if not left:
        return True
    first, rest = left[0], left[1:]
    return any(
        problem.get("kind") == first["kind"] and _alike([first["line"]]) <= _lines_named(problem)
        and _each_left(rest, problems[:at] + problems[at + 1:])
        for at, problem in enumerate(problems)
    )


def _holds(check: Check, run: RunRecord) -> bool:
    """Whether what *check* names happened in *run*, before ``absent`` turns it."""
    holds, kind = check.holds, check.kind
    if kind == "tool":
        tools = check.tools
        statuses = (holds["status"],) if "status" in holds else LANDED
        for call in run.calls:
            if not isinstance(call, Mapping) or call.get("tool") not in tools or call.get("status") not in statuses:
                continue
            if "node" in holds and _node_of(call.get("arguments"), run.attached) != str(holds["node"]):
                continue
            arguments = call.get("arguments") if isinstance(call.get("arguments"), Mapping) else {}
            if all(_at(arguments, path) == (value, True) for path, value in (holds.get("args") or {}).items()):
                return True
        return False
    if kind == "delegate":
        status = holds.get("status", "ok")
        for call in run.calls:
            if not (isinstance(call, Mapping) and call.get("tool") == "delegate"
                    and call.get("capability") == holds["capability"] and call.get("status") == status):
                continue
            inputs = call.get("inputs")
            # A delegation that names a nodeType writes a new node's template.
            attached = None if isinstance(inputs, Mapping) and inputs.get("nodeType") else run.attached
            if "node" not in holds or _node_of(inputs, attached) == str(holds["node"]):
                return True
        return False
    if kind == "node-added":
        count = sum(1 for node in run.added_nodes() if node.get("type") == holds["type"])
        return count == holds["count"] if "count" in holds else count > 0
    if kind == "edge-added":
        for edge in run._of("edges", "added"):
            interaction = edge.get("type") == INTERACTION
            if "interaction" in holds and bool(holds["interaction"]) != interaction:
                continue
            ends = [("source", "sourceHandle", "target", "targetHandle")]
            if interaction:
                ends.append(("target", "targetHandle", "source", "sourceHandle"))
            for start, start_handle, end, end_handle in ends:
                if run.type_of(edge.get(start)) != holds["from"] or run.type_of(edge.get(end)) != holds["to"]:
                    continue
                if "fromView" in holds and interaction_handle_view(edge.get(start_handle)) != holds["fromView"]:
                    continue
                if "toView" in holds and interaction_handle_view(edge.get(end_handle)) != holds["toView"]:
                    continue
                return True
        return False
    if kind == "code":
        pattern = re.compile(str(holds["pattern"]), re.MULTILINE)
        return any(pattern.search(text) for text in run.written(holds.get("node"), holds.get("type")))
    if kind == "spec":
        for text in run.written(holds.get("node"), holds.get("type")):
            try:
                value, there = _at(json.loads(code_references.with_chip_placeholders(text)), str(holds["path"]))
            except ValueError:
                continue
            if there and ("equals" not in holds or value == holds["equals"]):
                return True
        return False
    if kind == "tile":
        return _placed_clear(str(holds["node"]), run)
    if kind == "offered":
        return any(_is_offered(check, offer) for offer in run.offers)
    if kind == "unchanged":
        return not any(run.changed.get(key) for key in ("nodes", "edges", "scenarios"))
    if kind == "reply":
        return bool(re.search(str(holds["pattern"]), run.reply, re.IGNORECASE | re.MULTILINE))
    if kind == SELECTION:
        return _selects(holds, (run.state.get("selections") or {}).get(str(holds["node"])) or {})
    if kind == PICTURE:
        # A picture with no file was drawn, and reached no call of the model.
        nodes = set(map(str, check.nodes))
        return any(
            shown.get("file") and str(shown.get("node")) in nodes
            and all(shown.get(key) == holds[key] for key in ("view", "row") if key in holds)
            for shown in run.state.get("pictures") or [])
    if kind == NETWORK:
        found = run.state.get("network") or {}
        if "lines" in holds:
            return _alike(found.get("lines") or ()) == _alike(holds["lines"])
        return _each_left(list(holds["left"]), list(found.get("problems") or ()))
    raise ValueError(f"no check kind {kind!r}")


def passes(check: Check, run: RunRecord) -> bool:
    """Whether *run* meets *check*. A ``code`` or ``spec`` check that says a
    written node lacks something needs a node written at all, and a
    ``network`` check needs the network to have been checked again."""
    if check.kind == NETWORK and "problems" not in (run.state.get("network") or {}):
        return False
    found = _holds(check, run)
    if not check.absent:
        return found
    if check.kind in ("code", "spec") and not run.written(check.holds.get("node"), check.holds.get("type")):
        return False
    return not found


def decided(checks, run: RunRecord) -> dict[int, bool]:
    """Each assertion *checks* decide, by its place (from 1), and whether *run* meets it."""
    out: dict[int, bool] = {}
    for check in checks:
        out[check.assertion] = out.get(check.assertion, True) and passes(check, run)
    return out
