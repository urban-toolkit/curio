"""``dashboard.write``: the View Analyst pins, unpins, places and sizes the tiles of the dataflow's dashboard.

A pin is Pin to dashboard in a node's menu, run by an agent: the node's
``dashboardPinned``, which the dataflow's doc keeps in the node's ``pin``
slots (``src/contracts/dataflowDoc.json``); an unpinned node keeps its place
and size, as the menu's own unpin does. A place and a size are the fields the
dashboard's Save layout writes, each pair given whole as Save layout takes it
(``services.invalid_tile_pair``), a size above 0, on a node the call pins or
one pinned already.

Only the dataflow's owner places and sizes tiles, as Save layout is hers: a
call that places a tile for anyone else is refused whole, by the role of the
person who asked, read on the server (``projects/access.agents_role``),
whatever the model wrote, and the refusal names the owner. A node whose spec
loads its own data is never pinned (``dashboard_payload.tile_loads_its_own_data``,
read on the node as it stands), since the page would be refused.

The change lands at once, as the agent's change (``changes.land``), held on
its nodes in the dataflow's room as a node's settings are, in one write on the
dataflow as it is then: only what it changes is written, so a side of a tile
someone else set while it waited for them stays theirs. Its
Undo puts back each tile's pin, place and size as they were before it, a field
the node did not hold taken out again, while each tile still holds what the
change wrote.
"""

from __future__ import annotations

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.application.proposals import plan_scenarios
from utk_curio.backend.app.agents.domain import agent_text, labels
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.collaboration import history
from utk_curio.backend.app.projects import dashboard_payload

TOOL = "dashboard.write"
#: What the call takes.
PARAMS = ("pin", "unpin", "place")
#: A tile's place and size as the call names them, and the node's field of each.
PLACE = (("x", "dashboardX"), ("y", "dashboardY"), ("width", "dashboardWidth"), ("height", "dashboardHeight"))
#: The two pairs of those fields, a place and a size, each held whole.
PAIRS = (("dashboardX", "dashboardY"), ("dashboardWidth", "dashboardHeight"))
#: The node's field that pins it.
PINNED = "dashboardPinned"


def _ids(raw, where: str) -> tuple[list[str], list[str]]:
    """The node ids a ``pin`` or ``unpin`` list names, each once, and the
    problems."""
    if raw is None:
        return [], []
    if not isinstance(raw, list) or not all(isinstance(item, str) and item.strip() for item in raw):
        return [], [agent_text.message("dashboard-write.ids-not-list", where=where)]
    return list(dict.fromkeys(item.strip() for item in raw)), []


def _place(given) -> tuple[str | None, dict | None]:
    """One item of ``place``: its node id and its place and size in the
    node's fields, as the dashboard's Save layout takes them; None for
    either when the item is not one."""
    from utk_curio.backend.app.projects import services

    if not isinstance(given, dict):
        return None, None
    node_id = given.get("node")
    node_id = node_id.strip() if isinstance(node_id, str) and node_id.strip() else None
    rest = {key: value for key, value in given.items() if key != "node"}
    if not rest or set(rest) - {name for name, _field in PLACE}:
        return node_id, None
    tile = {field: rest[name] for name, field in PLACE if name in rest}
    if services.invalid_tile_pair(tile) is not None or any(
            tile.get(field, 1) <= 0 for field in ("dashboardWidth", "dashboardHeight")):
        return node_id, None
    return node_id, tile


def _places(raw) -> tuple[dict, list[str]]:
    """Each tile's place and size by node id, in its node's fields, as the
    dashboard's Save layout takes them, and the problems."""
    if raw is None:
        return {}, []
    if not isinstance(raw, list):
        return {}, [agent_text.message("dashboard-write.place-not-list")]
    places, problems, twice = {}, [], []
    for index, given in enumerate(raw):
        node_id, tile = _place(given)
        if node_id is None or tile is None:
            problems.append(agent_text.message("dashboard-write.place-invalid", where=f"params.place[{index}]"))
        elif node_id in places:
            twice.append(node_id)
        else:
            places[node_id] = tile
    if twice:
        problems.append(agent_text.message("dashboard-write.place-twice", nodes=", ".join(map(repr, dict.fromkeys(twice)))))
    return places, problems


def _placing_refusal(project_id: str, loop_ctx: dict) -> str | None:
    """Why the person who asked may not place or size tiles, naming the
    dataflow's owner; None for the owner. Read on the server, from the
    person's role in the dataflow (``access.agents_role``). A hosted guest's
    own copy of a dataflow, and its own new dataflow, which have no row, are
    the guest's own."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, project_id)
    if project is None:
        return None
    asker = loop_ctx.get("asker") or askers.person()
    if asker is not None and access.agents_role(asker, project) == access.OWNER:
        return None
    owner = project.owner
    name = (getattr(owner, "name", None) or getattr(owner, "username", None)) if owner is not None else None
    return agent_text.message("dashboard-write.place-owners", owner=name or "the owner")


def _tiles(nodes: dict, pin: list, unpin: list, places: dict) -> list[dict]:
    """What the call changes on each node, ``{"id", "after"}``, in the order
    it names them: each field it gives that the node holds otherwise."""
    wanted: dict = {}
    for node_id in pin:
        wanted.setdefault(node_id, {})[PINNED] = True
    for node_id in unpin:
        wanted.setdefault(node_id, {})[PINNED] = False
    for node_id, tile in places.items():
        wanted.setdefault(node_id, {}).update(tile)
    tiles = []
    for node_id, after in wanted.items():
        node = nodes[node_id]
        held = {**{field: node.get(field) for field in after}, PINNED: dashboard_payload.is_pinned(node)}
        differs = {field: value for field, value in after.items() if held[field] != value}
        if differs:
            tiles.append({"id": node_id, "after": differs})
    return tiles


def _lines(tiles: list[dict], names: dict, nodes: dict) -> list[str]:
    """The card's lines: the nodes pinned, those unpinned, and each tile's
    place and size as the change leaves them, by the nodes' names. A change
    holds only what it changes: the other side of a pair is the one its node,
    in *nodes* by id, holds."""
    def named(ids: list) -> str:
        return plan_scenarios._and([names.get(node_id) or node_id for node_id in ids])

    pinned = [t["id"] for t in tiles if t["after"].get(PINNED) is True]
    unpinned = [t["id"] for t in tiles if t["after"].get(PINNED) is False]
    lines = ([f"Pinned {named(pinned)}."] if pinned else []) + ([f"Unpinned {named(unpinned)}."] if unpinned else [])
    for tile in tiles:
        after = tile["after"]
        held = {**nodes[tile["id"]], **after}
        at = f"at {held['dashboardX']:g}, {held['dashboardY']:g}" if {"dashboardX", "dashboardY"} & set(after) else ""
        size = (f"{held['dashboardWidth']:g} × {held['dashboardHeight']:g}"
                if {"dashboardWidth", "dashboardHeight"} & set(after) else "")
        if at or size:
            name = names.get(tile["id"]) or tile["id"]
            lines.append(f"Placed {name} {at}, {size}." if at and size else f"Placed {name} {at}." if at
                         else f"Sized {name} {size}.")
    return lines


def mint(user_key: str, project_id: str, loop_ctx: dict, req: dict):
    """``dashboard.write``'s checks: node ids of the dataflow, each pinned or
    unpinned, a place or a size only on a tile and only for the dataflow's
    owner, no pin of a node whose spec loads its own data, and something to
    change; then the change lands as the agent's change (:func:`land`)."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    params = req.get("params") or {}
    unknown = sorted(str(key) for key in set(params) - set(PARAMS))
    if unknown:
        return agents_tool_rounds._refuse_params(agent_text.message(
            "dashboard-write.unknown-params", unknown=", ".join(unknown), keys=", ".join(PARAMS),
        ))
    pin, problems = _ids(params.get("pin"), "params.pin")
    unpin, found = _ids(params.get("unpin"), "params.unpin")
    places, more = _places(params.get("place"))
    problems += found + more
    if problems:
        return agents_tool_rounds._refuse_params("; ".join(problems))
    if not (pin or unpin or places):
        return agents_tool_rounds._refuse_params(agent_text.message("dashboard-write.nothing-given"))
    both = [node_id for node_id in unpin if node_id in pin or node_id in places]
    if both:
        return agents_tool_rounds._refuse_params(agent_text.message(
            "dashboard-write.pin-and-unpin", nodes=", ".join(map(repr, both)),
        ))
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    nodes = {n["id"]: n for n in (spec.get("dataflow") or {}).get("nodes") or [] if isinstance(n, dict) and n.get("id")}
    missing = [node_id for node_id in dict.fromkeys([*pin, *unpin, *places]) if node_id not in nodes]
    if missing:
        return agents_tool_rounds._refuse_params(agent_text.message(
            "dashboard-write.not-in-dataflow", nodes=", ".join(map(repr, missing)),
        ))
    loose = [node_id for node_id in places if node_id not in pin and not dashboard_payload.is_pinned(nodes[node_id])]
    if loose:
        return agents_tool_rounds._refuse_params(agent_text.message(
            "dashboard-write.place-not-pinned", nodes=", ".join(map(repr, loose)),
        ))
    refusal = _placing_refusal(project_id, loop_ctx) if places else None
    if refusal is not None:
        return agents_tool_rounds._refuse_params(refusal)
    packages = TemplateGrammars.for_account(user_key)
    loads = [node_id for node_id in pin
             if dashboard_payload.tile_loads_its_own_data({**nodes[node_id], PINNED: True}, packages)]
    if loads:
        return agents_tool_rounds._refuse_params(agent_text.message(
            "dashboard-write.loads-own-data", nodes=", ".join(map(repr, loads)),
        ))
    tiles = _tiles(nodes, pin, unpin, places)
    if not tiles:
        return agents_tool_rounds._refuse_params(agent_text.message("dashboard-write.changes-nothing"))
    templates = template_labels(user_key, project_id)
    names = {tile["id"]: labels.node_label(nodes[tile["id"]], templates=templates) for tile in tiles}
    summary = "Changed the dashboard"
    part = {"tool": TOOL, "summary": summary, "preview": "\n".join(_lines(tiles, names, nodes))}
    landing = {"tool": TOOL, "tiles": tiles, "names": names, "summary": summary}
    return agents_changes.land(user_key, project_id, loop_ctx, spec, landing, part)


def land(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict):
    """``dashboard.write``, landed: what the change gives each tile, its pin,
    place and size, written into its node of the dataflow as it is now, as
    the agent's change, in one write, with a point of the history of its own.
    What the change leaves as the mint read it (*spec*) is not written, so a
    side someone else set since stays theirs, and the card says the place and
    size the tile has then. A node removed after the mint read it takes
    nothing (``dataflow_docs.write``'s ``standing``, for one that goes after
    this read); when every node went, nothing lands, the change is not kept,
    and the model is told."""
    fresh = dataflow_docs.live(user_key, project_id)
    if fresh is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    attachment_id = loop_ctx.get("attachment_id")
    tiles, nodes = [], {}
    for tile in proposal["tiles"]:
        node = agents_changes._node(fresh, tile["id"])
        if node is None:
            continue
        nodes[tile["id"]] = node
        after = _whole_pairs(tile["after"], node, agents_changes._node(spec, tile["id"]))
        before = {field: node[field] for field in after if field in node}
        node.update(after)
        tiles.append({"id": tile["id"], "before": before, "after": after})
    if not tiles:
        return "refused", agent_text.message("change.node-removed-meanwhile", node_id=repr(proposal["tiles"][0]["id"])), None
    change = agents_changes.new_change(TOOL, proposal["summary"], tiles=tiles)
    put_back = agents_changes.keep(fresh, attachment_id, change)

    def removed_meanwhile(refused: tuple) -> None:
        # A node went after the read: its tile is not the change's.
        change["tiles"] = [tile for tile in change["tiles"] if tile["id"] not in refused]
        if change["tiles"]:
            agents_changes.keep(fresh, attachment_id, change)
        else:
            put_back()

    written = dataflow_docs.write(user_key, project_id, fresh, agents_changes.actor(user_key, fresh, loop_ctx, "apply"),
                                  point={"kind": history.AGENT, "what": ""}, on_refused=removed_meanwhile,
                                  standing=tuple(tile["id"] for tile in tiles))
    if not change["tiles"]:
        return "refused", agent_text.message("change.node-removed-meanwhile", node_id=repr(written.refused[0])), None
    agents_changes.landed(loop_ctx, change, {
        "kind": "dashboard-pins-applied", "tiles": [{"id": tile["id"], **tile["after"]} for tile in change["tiles"]],
    })
    lines = _lines(change["tiles"], proposal.get("names") or {}, nodes)
    return (agents_changes.LANDED, agent_text.message("change.dashboard-written", tiles=" ".join(lines)),
            agents_changes.card({**part, "preview": "\n".join(lines)}, change, lines))


def _whole_pairs(after: dict, node: dict, read: dict) -> dict:
    """What a change writes on *node*, a tile as it is now: *after*, the
    fields the mint found it changes on *read*, the tile it read, and, where
    the tile holds no more the other side of a place or a size *after* gives
    one side of, that side too, as the call gave it and *read* held it: a
    tile holds a pair whole or not at all."""
    whole = dict(after)
    for pair in PAIRS:
        if set(pair) & set(after):
            whole.update({field: read[field] for field in pair if field not in after and field not in node})
    return whole


def undo(user_key: str, project_id: str, attachment_id: str, change: dict, by: dict, label: str) -> list[dict]:
    """Put back each tile the change wrote as it was before, as a person's
    change: its pin, place and size, a field its node did not hold taken out
    again. Refused, with nothing changed, when a tile holds other than what
    the change wrote, naming who changed it; a node removed since is left."""
    spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
    standing = []
    for tile in change.get("tiles") or []:
        node = agents_changes._node(spec, tile["id"])
        if node is None:
            continue
        if any(node.get(field) != value for field, value in tile["after"].items()):
            raise agents_changes._refused(agents_changes._last_by(user_key, project_id, tile["id"]), "tile")
        standing.append((node, tile))
    if not standing:
        raise AgentServiceError("the nodes of this change's tiles are not on the canvas any more; nothing was undone.", 409)
    back = []
    for node, tile in standing:
        fields = {}
        for field in tile["after"]:
            if field in tile["before"]:
                node[field] = fields[field] = tile["before"][field]
            else:
                node.pop(field, None)
                fields[field] = None
        back.append({"id": tile["id"], **fields})
    dataflow_docs.write(user_key, project_id, spec, agents_spec_reads._person(user_key, "undo"),
                        point={"kind": history.EDIT, "what": label, "by": by})
    return [{"kind": "dashboard-pins-applied", "tiles": back}]
