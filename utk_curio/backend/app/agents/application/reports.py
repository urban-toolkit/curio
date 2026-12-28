"""The report a turn ends with when it ran checks or tries, or its model wrote
one (``domain/reports.py``): completed from what the turn kept, as the turn
settles (``turn_loop.AttachmentTurn.settle_ok``), and kept with the turn's
other parts, which everyone in the dataflow's chat sees.

Each node's checks are those ``node.check`` answered (``node_checks.KEPT``),
the newest answer of each check, in the order the turn first ran it. The
rows a check fails stay in the card only where everyone in the dataflow may
see them, as ``view.select`` picks rows for everyone
(``node_outputs.shown_to_everyone``); elsewhere the card says how many fail.
Each try is one ``dataflow.try`` kept (``dataflow_tries.KEPT``), with the
model's note on it. A finding that names a node shows the newest picture the
turn saw of it, of a view (``view.picture``) or of an image the node made
(``node.output.picture``, with the row and the time its card names), which
only the asker sees, as on the picture's own card, and the card names who
asked (``askedBy``).
"""

from __future__ import annotations

from utk_curio.backend.app.agents.application import dataflow_tries
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import node_checks
from utk_curio.backend.app.agents.domain import reports

#: The most nodes a report gives the checks of, and the most tries it shows.
MAX_NODES = 10
MAX_TRIES = 20
#: What a finding keeps of the picture that shows it: a picture's card's
#: words, ``tool``, ``row``, ``at`` and ``area`` for an image a node made.
PICTURE_KEYS = ("pictureId", "nodeId", "view", "tool", "row", "at", "area", "title", "width", "height")


def _checks(kept: list) -> list:
    """Each node *kept* checked, in the order the turn first checked it: the
    newest answer of each of its checks, its failing rows left out where not
    everyone may see them (``rowsLeftOut``), or why nothing was read."""
    nodes: dict = {}
    for record in kept:
        if not isinstance(record, dict) or not isinstance(record.get("nodeId"), str):
            continue
        node = nodes.setdefault(record["nodeId"], {"nodeId": record["nodeId"], "checks": {}})
        node["title"] = record.get("title") or record["nodeId"]
        if record.get("status"):
            if not node["checks"]:
                node["status"] = record["status"]
            continue
        node.pop("status", None)
        node["source"], node["rows"] = record.get("source"), record.get("rows")
        for check in record.get("checks") or []:
            one = dict(check)
            if not record.get("rowsShown") and one.pop("failingRows", None) is not None:
                one["rowsLeftOut"] = True
            node["checks"][one.get("check")] = one
    return [{**node, "checks": list(node["checks"].values())} for node in list(nodes.values())[:MAX_NODES]]


def _tries(kept: list, tried: dict) -> list:
    """Each try *kept*, with the model's note on it from *tried*."""
    notes = tried.get("notes") or {}
    shown = []
    for one in kept[:MAX_TRIES]:
        if not isinstance(one, dict):
            continue
        note = notes.get(str(one.get("try")))
        shown.append({**one, **({"note": note} if note else {})})
    return shown


def _pictured(finding: dict, pictures: list) -> dict:
    """*finding*, the node it names shown by the newest of the turn's
    *pictures* of it; with no such picture, it names none."""
    named = finding.get("picture")
    if named is None:
        return finding
    shown = dict(finding)
    shown.pop("picture")
    picture = next((one for one in reversed(pictures) if one.get("nodeId") == named), None)
    if picture is not None:
        shown["picture"] = {key: picture[key] for key in PICTURE_KEYS if key in picture}
    return shown


def completed(parts: list, minted: list, loop_ctx: dict) -> list:
    """*parts*, a turn's final parts, with its report completed from what the
    turn kept (*loop_ctx*) and the pictures it saw (*minted*): the model's,
    the last it wrote, or a new one when the turn ran checks or tries and
    its model wrote none. With neither, *parts* as they are."""
    written = [part for part in parts if isinstance(part, dict) and part.get("type") == reports.TYPE]
    checks = _checks(loop_ctx.get(node_checks.KEPT) or [])
    tries = loop_ctx.get(dataflow_tries.KEPT) or []
    if not (written or checks or tries):
        return parts
    model = written[-1] if written else {}
    pictures = [part for part in minted if isinstance(part, dict) and part.get("type") == "picture"]
    report = {"type": reports.TYPE}
    if model.get("verdict"):
        report["verdict"] = model["verdict"]
    report["findings"] = [_pictured(finding, pictures) for finding in model.get("findings") or []]
    report["checks"] = checks
    report["tries"] = _tries(tries, model.get("tried") or {})
    if (model.get("tried") or {}).get("title"):
        report["notesTitle"] = model["tried"]["title"]
    report["askedBy"] = dict(agents_room.asker_of(loop_ctx).asked_by or {})
    rest = [part for part in parts if not (isinstance(part, dict) and part.get("type") == reports.TYPE)]
    return [report, *rest]
