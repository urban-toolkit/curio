"""Pictures of the images a node made, for an agent's turn
(``node.output.picture``): a file a row of the node's output names, or a
raster the node returned, drawn on the server, kept for the asker and shown
to the model.

The output is the one ``node.output.read`` reads (``projects/output_reads.py``):
the node's last result, else the dataflow's saved output, the asker an
argument (``run_text.reader_of``). A row is read by its position
(``output_rows.row_at``), and the file one of its cells names is found as
the asker's canvas finds the file its Simple View shows for that cell
(``cell_files.file_of_cell``): through the turn's dataflow, by the reader
built with the asker's own key, never the store a read tool is handed; with
no asker known, no file is found. A sandbox read draws it as the thumbnails
are drawn, larger (``media.picture``), and a raster output, which no row
names, is drawn as ``/raster`` reads it, within the canvas's bounds
(``api/routes.raster_picture``).

What a call does is decided before it runs (:func:`ready`, which
``view_pictures.ask`` calls), the endpoint's picture trial among it: once the
turn's pictures are withheld (``view_pictures.withhold``), the call answers
at once; a model that takes no pictures gets what the file says of itself
instead (``media.details``; a raster's size, bands and coordinate system),
told that no picture was sent, and nothing is drawn. Every draw the tool
starts counts toward the turn's pictures, with ``view.picture``'s
(``pictures.MAX_PER_TURN``), whether or not it ends in a picture.

A picture is kept as ``view.picture``'s are (``repositories/view_pictures.py``),
a JPEG for the asker alone, and shown on the chat's picture card; the turn's
events, its chat and its ask carry its id, never its bytes. A turn's request
keeps only the latest picture of each file (``pictures.output_key``). A closer
look, a call that names an ``area`` of the picture, is drawn from the file's
own pixels as large as the whole one, and stays in the request beside it.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Optional

from utk_curio.backend.app.agents.application import askers, cell_files, node_outputs, output_rows
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application import view_pictures as agents_view_pictures
from utk_curio.backend.app.agents.domain import agent_text, pictures, upstream_schema
from utk_curio.backend.app.agents.infrastructure import chat_capabilities
from utk_curio.backend.app.agents.infrastructure.providers import Picture
from utk_curio.backend.app.agents.repositories import view_pictures as picture_store
from utk_curio.backend.app.collaboration import dataflow_docs

#: The tool that sees a picture of an image a node made.
TOOL = pictures.OUTPUT_TOOL
#: The reads that tell of an output without a picture, named to a model once
#: the turn's pictures are withheld, when its run is granted them.
READS_INSTEAD = ("node.output.read",)
#: Where a turn's loop context keeps what a call does, decided before it runs.
_PLAN = "outputPicturePlan"
#: Where it keeps what the last call answered when the server did not find or
#: draw what the call named (:class:`_NotDrawn`), since the words of that answer
#: start as the tool's others do. The skill evaluations read it: a photo that
#: was not found or drawn is their test's fault, not their agent's
#: (``skill_eval_worker``).
NOT_DRAWN = "outputPictureNotDrawn"


@dataclass(frozen=True)
class _Asked:
    """The file a call names: the row's position, its column, the item of a
    cell that holds a list, a video's time, and the part of an output of
    several; and the area of its picture to look closer at, four fractions
    (``sandbox/reads/media.is_area``), None for the whole of it."""

    row: Optional[int] = None
    column: Optional[str] = None
    index: Optional[int] = None
    at: Optional[float] = None
    part: Optional[int] = None
    area: Optional[tuple] = None


@dataclass
class _Plan:
    """What a call does, decided before it runs (:func:`ready`): look at the
    file *asked* names in the output of *node*, a node of *spec*, drawing it
    when the model takes pictures (*pictures*); or answer at once with
    *status* and *text*."""

    spec: dict = field(default_factory=dict)
    node: dict = field(default_factory=dict)
    asked: Optional[_Asked] = None
    pictures: bool = False
    status: str = ""
    text: str = ""


class _Answer(Exception):
    """What a call answers instead of a picture: *status* and *text*."""

    def __init__(self, status: str, text: str):
        super().__init__(text)
        self.status = status
        self.text = text


class _NotDrawn(_Answer):
    """What a call answers when the server did not find, read or draw what it
    named, which no other call of the model's would mend: that there is no
    picture, for *why*, or *text*, the words a file not found comes with."""

    def __init__(self, why=None, *, text: Optional[str] = None):
        super().__init__("error", text or agent_text.message("output-picture.not-drawn", why=str(why)))


def _refused(text: str) -> _Answer:
    """A refusal of the call's parameters, which the model can give again."""
    return _Answer("refused", agents_tool_rounds.ParamRefusal(text))


# ── before the call runs ─────────────────────────────────────────────────────

def ready(user_key: str, project_id: str, loop_ctx: dict, req: dict, config) -> None:
    """Decide what the call *req* does before it runs, kept on *loop_ctx* for
    :func:`see`: answer at once, once the turn's pictures are withheld, for
    parameters it refuses, a node not in the dataflow or past the turn's
    pictures; else look at the file it names, drawn when the endpoint's
    picture trial found that the model takes pictures."""
    try:
        plan = _plan(user_key, project_id, loop_ctx, req.get("params") or {}, config)
    except _Answer as answer:
        plan = _Plan(status=answer.status, text=answer.text)
    except Exception as exc:  # noqa: BLE001 - a call that could not be readied answers with its failure
        plan = _Plan(status="error", text=agents_tool_rounds._tool_failure(TOOL, loop_ctx, exc))
    loop_ctx[_PLAN] = plan


def _plan(user_key: str, project_id: str, loop_ctx: dict, params: dict, config) -> _Plan:
    if loop_ctx.get(agents_view_pictures._WITHHELD):
        raise _Answer("error", agents_tool_rounds.NotRun(_withheld(loop_ctx)))
    asked = _asked(params)
    node_id = tools._resolve_node_id(loop_ctx.get("target"), params)
    if not node_id:
        raise _Answer("error", agent_text.message("tools.no-node-id"))
    spec = dataflow_docs.read(user_key, project_id)
    if spec is None:
        raise _Answer("error", agent_text.message("mint.no-saved-spec"))
    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == node_id), None)
    if node is None:
        raise _Answer("error", agent_text.message("tools.node-not-in-spec", node_id=repr(node_id)))
    takes = bool(chat_capabilities.picture_capability(config, user_key).pictures)
    if takes and loop_ctx.get(agents_view_pictures._TAKEN, 0) >= pictures.MAX_PER_TURN:
        raise _Answer("error", agents_tool_rounds.NotRun(
            agent_text.message("view-picture.turn-cap", count=pictures.MAX_PER_TURN)))
    return _Plan(spec=spec, node=node, asked=asked, pictures=takes)


def _whole(params: dict, key: str, invalid: str) -> Optional[int]:
    """The whole number from 0 *params* gives *key*, or None; refused in the
    words *invalid* for any other value."""
    value = params.get(key)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _refused(invalid)
    return value


def _asked(params: dict) -> _Asked:
    """The file *params* names, each parameter checked."""
    row = _whole(params, "row", agent_text.message("output-picture.row-invalid"))
    index = _whole(params, "index", agent_text.message("output-picture.index-invalid"))
    part = _whole(params, "part", agent_text.message("output-picture.part-invalid"))
    at = params.get("at")
    if at is not None and (isinstance(at, bool) or not isinstance(at, (int, float)) or not math.isfinite(at)
                           or at < 0):
        raise _refused(agent_text.message("output-picture.at-invalid"))
    column = params.get("column")
    if column is not None and not isinstance(column, str):
        raise _refused(agent_text.message("output-picture.name-not-text"))
    # An empty column, as a model fills an optional text, is none.
    return _Asked(row=row, column=(column or "").strip() or None, index=index, at=at, part=part, area=_area(params))


def _area(params: dict) -> Optional[tuple]:
    """The part of the picture *params* names (``area``), by the rule of the
    read that cuts it, or None for the whole of it, named or not."""
    from utk_curio.sandbox.reads import media as media_reads

    area = params.get("area")
    # An empty list, as a model fills an optional one, is none.
    if area is None or area == []:
        return None
    if not media_reads.is_area(area):
        raise _refused(agent_text.message("output-picture.area-invalid"))
    return None if list(area) == [0, 0, 1, 1] else tuple(area)


def _withheld(loop_ctx: dict) -> str:
    """What a call says once the turn's pictures are withheld, naming the
    reads the run is granted that tell of an output without a picture."""
    granted = loop_ctx.get("granted") or ()
    instead = ", ".join(tool_id for tool_id in READS_INSTEAD if tool_id in granted)
    if not instead:
        return agent_text.message("view-picture.withheld")
    return agent_text.message("output-picture.withheld-read-instead", tools=instead)


# ── the call ─────────────────────────────────────────────────────────────────

def see(user_key: str, project_id: str, loop_ctx: dict, minted: list) -> tuple[str, str]:
    """Run the call as :func:`ready` decided: answer at once, or find the file
    it names in the node's output as the asker reads it, then draw it, keep
    the picture for the asker, add its card's part to *minted* and leave it
    on *loop_ctx* for the model (``view_pictures.seen``); a model that takes
    no pictures gets what the file says of itself. What the server did not
    find or draw is answered so, and noted on *loop_ctx* (:data:`NOT_DRAWN`)."""
    plan = loop_ctx.pop(_PLAN, None)
    loop_ctx.pop(NOT_DRAWN, None)
    if plan is None:
        raise RuntimeError("node.output.picture runs only once view_pictures.ask readied its call")
    if plan.asked is None:
        return plan.status, plan.text
    try:
        return _look(user_key, project_id, loop_ctx, plan, minted)
    except _Answer as answer:
        if isinstance(answer, _NotDrawn):
            loop_ctx[NOT_DRAWN] = answer.text
        return answer.status, answer.text


def _part(node_id: str, count: int, part: Optional[int]) -> Optional[int]:
    """The part of an output of *count* parts the call names: None for an
    output of one, else the part named, which must be one."""
    if count > 1 and part is None:
        raise _refused(agent_text.message("output-picture.which-part", node_id=repr(node_id), count=count))
    at = part or 0
    if at >= count:
        raise _refused(agent_text.message("output-picture.no-part", node_id=repr(node_id), count=count, part=at))
    return at if count > 1 else None


def _look(user_key: str, project_id: str, loop_ctx: dict, plan: _Plan, minted: list) -> tuple[str, str]:
    """The output the asker's canvas shows of the plan's node, the part the
    call names, then its raster or the file its row names (:func:`_raster`,
    :func:`_row_file`)."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.projects import output_reads

    node_id = str(plan.node.get("id"))
    reader = run_text.reader_of(loop_ctx.get("asker"))
    shown = output_reads.node_output(reader, user_key, project_id, plan.spec, node_id)
    if shown.role == "browser":
        raise _Answer("error", agent_text.message("output-picture.browser-only", node_id=repr(node_id)))
    parts = node_outputs.output_parts(shown.ref or {})
    if not parts:
        raise _Answer("error", agent_text.message("output-picture.no-output", node_id=repr(node_id)))
    part = _part(node_id, len(parts), plan.asked.part)
    name, ref = parts[part or 0]
    read = output_reads.output_read(reader, shown.dataflow, name, sign_in=None)
    source = output_rows.Source(read, reader, shown.dataflow, part)
    whose = agent_text.message("output-picture.last-results") if read.last else agent_text.message(
        "output-picture.saved-output")
    if ref.get("dataType") == "raster":
        return _raster(user_key, project_id, loop_ctx, plan, source, whose, minted)
    return _row_file(user_key, project_id, loop_ctx, plan, source, whose, minted)


def _raster(user_key: str, project_id: str, loop_ctx: dict, plan: _Plan, source, whose: str,
            minted: list) -> tuple[str, str]:
    """A raster the node returned, drawn as ``/raster`` reads it within the
    canvas's bounds; for a model that takes no pictures, what its read says
    of it (its size, bands and coordinate system), and nothing is drawn."""
    from utk_curio.backend.app.api import routes as api_routes

    node_id = str(plan.node.get("id"))
    what = agent_text.message("output-picture.the-raster", node_id=repr(node_id))
    account = output_rows.account_of(source)
    if not plan.pictures:
        envelope = node_outputs.first_rows(source.read, account=account)
        meta = envelope.get("meta") if isinstance(envelope, dict) else None
        return "ok", agent_text.message("output-picture.text-instead", what=what,
                                        details=json.dumps(meta or {}, ensure_ascii=False, default=str))
    _count(loop_ctx)
    read = source.read
    try:
        jpeg, _meta = api_routes.raster_picture(
            read.file_name, read.session, read.saved_path, account=account, owners=read.owners,
            max_cells=pictures.RASTER_MAX_CELLS, max_side=pictures.RASTER_MAX_SIDE,
            picture_side=pictures.MAX_SIDE, picture_bytes=pictures.MAX_BYTES, **_of(plan.asked),
        )
    except api_routes.PictureNotDrawn as refused:
        raise _NotDrawn(refused) from None
    key = pictures.output_key(node_id, source.part, None, None, None, plan.asked.area)
    return _keep(user_key, project_id, loop_ctx, plan, jpeg, key, (what, whose), minted)


def _of(asked: _Asked) -> dict:
    """The part of a picture a read is asked for, when the call names one."""
    return {} if asked.area is None else {"area": asked.area}


def _row_file(user_key: str, project_id: str, loop_ctx: dict, plan: _Plan, source, whose: str,
              minted: list) -> tuple[str, str]:
    """The file a cell of the row the call names holds a media link to, found
    as the asker's canvas finds it, then drawn; for a model that takes no
    pictures, what the file says of itself, and nothing is drawn."""
    from utk_curio.backend.app.common.egress_policy import EgressRefused
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.backend.app.discovery.domain.errors import DiscoveryError

    asked, node_id = plan.asked, str(plan.node.get("id"))
    if asked.row is None:
        raise _refused(agent_text.message("output-picture.no-row-given"))
    keys = askers.saved_key_values(askers.keys_account(user_key, source.reader))
    column, cell = _cell(_row_cells(source, asked.row), asked, keys)
    named = cell_files.file_of_cell(source.reader, project_id, cell)
    if isinstance(named, cell_files.CellRefused):
        if named.status in (cell_files.NOT_A_FILE, cell_files.NO_ASKER):
            return "error", named.text
        # The cell names a file, which the server does not find or serve.
        raise _NotDrawn(text=named.text)
    what = _what(asked, column, keys)
    try:
        if not plan.pictures:
            said = media.details(named.service, named.found)
            return "ok", agent_text.message("output-picture.text-instead", what=what,
                                            details=json.dumps(said, ensure_ascii=False, default=str))
        _count(loop_ctx)
        jpeg = media.picture(named.service, named.found, at=asked.at, max_side=pictures.MAX_SIDE,
                             max_bytes=pictures.MAX_BYTES, **_of(asked))
    except (DiscoveryError, EgressRefused) as refused:
        if asked.at is not None and named.kind != "video":
            # Only a video takes a time: the call's own mistake, refused before any draw.
            raise _Answer("error", agent_text.message("output-picture.not-drawn", why=str(refused))) from None
        raise _NotDrawn(refused) from None
    key = pictures.output_key(node_id, source.part, asked.row, column, asked.index, asked.area)
    return _keep(user_key, project_id, loop_ctx, plan, jpeg, key, (what, whose), minted, row=asked.row, at=asked.at)


def _row_cells(source, row: int) -> dict:
    """The cells of the row at *row* of *source*'s table, whole
    (``output_rows.row_at``); refused for a row past its end, an output that
    is no table, or a row past ``node_outputs.MAX_BYTES``."""
    from utk_curio.backend.app.projects import output_reads

    try:
        found = output_rows.row_at(source, row)
    except output_reads.MatchRefused as refused:
        if refused.code == "no-row":
            raise _refused(agent_text.message("output-picture.no-row", count=refused.meta.get("count"), row=row)) \
                from None
        if refused.code == "not-a-table":
            raise _Answer("error", agent_text.message("output-picture.not-a-table")) from None
        raise _NotDrawn(refused) from None
    except output_reads.OutputTooLarge:
        raise _Answer("error", agent_text.message("output-picture.too-large", row=row,
                                                  bytes=f"{node_outputs.MAX_BYTES:,}")) from None
    cells = found.get("cells") if isinstance(found, dict) else None
    return cells if isinstance(cells, dict) else {}


def _item(value, index: Optional[int]):
    """*value*, a cell, or its item *index* when the call names one: refused
    for a cell that holds no list, and for an item past the list's end."""
    if index is None:
        return value
    if not isinstance(value, list):
        raise _refused(agent_text.message("output-picture.no-list"))
    if index >= len(value):
        raise _refused(agent_text.message("output-picture.no-item", count=len(value), index=index))
    return value[index]


def _shown_names(names, keys) -> str:
    """Column names as a call's words list them, holding none of *keys*: at
    most 30, and how many more."""
    names = list(names)
    shown = ", ".join(repr(upstream_schema._kept(str(name), keys, cut=False)) for name in names[:30])
    return shown + (f" and {len(names) - 30} more" if len(names) > 30 else "")


def _cell(cells: dict, asked: _Asked, keys) -> tuple[str, object]:
    """The column and the cell of the row whose file the call sees: the
    column it names, else the one cell that holds a collection's media link
    (a row of a collection names its one file in more than one column, its
    thumbnail's link among them); refused when none does or cells name
    different files, saying which columns do."""
    if asked.column is not None:
        if asked.column not in cells:
            raise _refused(agent_text.message("output-picture.no-column", column=repr(asked.column),
                                              columns=_shown_names(cells, keys)))
        return asked.column, _item(cells[asked.column], asked.index)
    files: dict = {}
    for name, value in cells.items():
        if asked.index is not None and isinstance(value, list):
            value = value[asked.index] if asked.index < len(value) else None
        linked = cell_files._named(value) if isinstance(value, str) else None
        if isinstance(linked, tuple):
            files.setdefault(linked, []).append((name, value))
    if not files:
        raise _refused(agent_text.message("output-picture.no-file", row=asked.row))
    if len(files) > 1:
        named = [name for found in files.values() for name, _value in found]
        raise _refused(agent_text.message("output-picture.which-column", row=asked.row, count=len(files),
                                          columns=_shown_names(named, keys)))
    ((name, value), *_others) = next(iter(files.values()))
    return name, value


def _seconds(at) -> str:
    return f"{at:g}" if isinstance(at, float) else str(at)


def _what(asked: _Asked, column: str, keys) -> str:
    """What a picture of the row's file shows, in a call's words: the row, the
    column and the item, and a video's time."""
    shown = repr(upstream_schema._kept(str(column), keys, cut=False))
    if asked.index is not None:
        what = agent_text.message("output-picture.a-rows-item", index=asked.index, row=asked.row, column=shown)
    else:
        what = agent_text.message("output-picture.a-rows-file", row=asked.row, column=shown)
    if asked.at is not None:
        what = agent_text.message("output-picture.at-a-time", file=what, at=_seconds(asked.at))
    return what


def _count(loop_ctx: dict) -> None:
    """Count a draw toward the turn's pictures, before it is made: every draw
    counts, whether or not it ends in a picture."""
    loop_ctx[agents_view_pictures._TAKEN] = loop_ctx.get(agents_view_pictures._TAKEN, 0) + 1


def _keep(user_key: str, project_id: str, loop_ctx: dict, plan: _Plan, jpeg: bytes, key: str, said: tuple,
          minted: list, *, row: Optional[int] = None, at=None) -> tuple[str, str]:
    """Keep the JPEG *jpeg* for the asker, add its card's part to *minted*,
    and leave it on *loop_ctx* for the model (``view_pictures.seen``), as
    the picture of *key*, the file it shows; *said* is what it shows and
    whose results it was drawn from, in a call's words, and *row* and *at*
    the row and the time its card names, with the area it is a part of the
    file at when the call looked closer."""
    from utk_curio.backend.app.discovery.application import media

    what, whose = said
    area = plan.asked.area
    if area is not None:
        what = agent_text.message("output-picture.a-part", file=what, area=", ".join(f"{side:g}" for side in area))
    who = agents_room.asker_of(loop_ctx)
    node_id = str(plan.node.get("id"))
    width, height = media.jpeg_size(jpeg) or (0, 0)
    picture_id = picture_store.keep(
        user_key, project_id, jpeg, width=width, height=height, asked_by=who.asked_by, sign_in=who.sign_in,
        attachment_id=str(loop_ctx.get("attachment_id") or ""), session_id=loop_ctx.get("session_id"),
        node_id=node_id, view=None, media_type=pictures.JPEG_TYPE,
    )
    minted.append({
        "type": "picture",
        "pictureId": picture_id,
        "nodeId": node_id,
        "tool": TOOL,
        **({"row": row} if row is not None else {}),
        **({"at": at} if at is not None else {}),
        **({"area": list(area)} if area is not None else {}),
        "title": str(plan.node.get("title") or ""),
        "width": width,
        "height": height,
        "askedBy": dict(who.asked_by or {}),
    })
    taken = agent_text.message("output-picture.taken", what=what, whose=whose, width=width, height=height)
    not_sent = agent_text.message("output-picture.not-sent", what=what, width=width, height=height)
    loop_ctx[agents_view_pictures._SEEN] = (key, Picture(jpeg, pictures.JPEG_TYPE), taken, not_sent)
    return "ok", taken
