"""``node.output.read``: what a node made, as the canvas of the person the run
asks for shows it (``projects/output_reads.py``), described as a Solve
describes an input (``upstream_schema.summarize``): its kind, its columns and
their types, its row count, its coordinate system and its first rows, holding
none of that person's saved keys.

A node's output is its last result, whoever in the dataflow ran it, else the
dataflow's saved output; a view, such as a chart or a map, shows what it is
given, so its output is its data. A node only a browser runs has none on the
server.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Optional

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.domain import upstream_schema
from utk_curio.sandbox.util.stored_inputs import LISTS_INPUTS

log = logging.getLogger(__name__)

#: How much of an output's first rows a read holds, as a Solve's preview
#: holds (``runner.ARTIFACT_PREVIEW_MAX_BYTES``).
MAX_BYTES = 512_000

#: What :func:`first_rows` answers for an output past :data:`MAX_BYTES`.
TOO_LARGE = "too-large"
#: The types of the stored outputs a read may take whole, however many rows
#: are asked for: a list and a dict, which a node's plain JSON is. Tables in
#: one are read by their first rows, as those of a tuple are.
READ_WHOLE = ("list", "dict")


def output_names(ref: dict) -> list[str]:
    """The stored outputs *ref* names: its own, or each of an ``outputs``
    bundle's, as many as a summary describes."""
    return [name for name, _part in output_parts(ref)]


def output_parts(ref: dict) -> list[tuple[str, dict]]:
    """Each stored output *ref* names, as :func:`output_names` lists them,
    with the reference that names it, whose ``dataType`` says what it is."""
    if ref.get("dataType") in LISTS_INPUTS and isinstance(ref.get("data"), list):
        parts = [part for part in ref["data"] if isinstance(part, dict)][:upstream_schema.MAX_PARTS]
        return [named for part in parts for named in output_parts(part)]
    name = ref.get("path") or ref.get("filename")
    return [(name, ref)] if isinstance(name, str) and name else []


def output_kinds(ref: dict) -> dict:
    """The type of each stored output *ref* names, by its name."""
    return {name: part.get("dataType") for name, part in output_parts(ref)}


def first_rows(read, *, account, most: int = upstream_schema.MAX_SAMPLE_ROWS, kind: Optional[str] = None):
    """The first *most* rows of the stored output *read* names, which a
    summary describes, read for *account*: their envelope, :data:`TOO_LARGE`
    past :data:`MAX_BYTES`, or None when the sandbox does not read them. Of
    rows too large to read *most* of, as those of a few large areas may be,
    the first ``MAX_SAMPLE_ROWS`` are read, but not of an output whose type,
    *kind*, is one of :data:`READ_WHOLE`: a run's own output's, since a saved
    one may be a table made of what its label names, as a JavaScript node's
    list is. The two tries read more rows than a
    summary's own, ``dashboard.try`` on its run's thread
    (``dashboard_tries``)."""
    from utk_curio.backend.app.projects import output_reads

    fewer = () if kind in READ_WHOLE else (upstream_schema.MAX_SAMPLE_ROWS,)
    for rows in dict.fromkeys((most, *fewer)):
        try:
            return output_reads.first_rows(read, rows, MAX_BYTES, account=account)
        except output_reads.OutputTooLarge:
            continue
    return TOO_LARGE


def described(preview, keys, *, most: int = upstream_schema.MAX_SAMPLE_ROWS) -> dict:
    """The summary of an output's first rows, *preview* (:func:`first_rows`),
    showing *most* of them and holding none of *keys*, or why there is
    none."""
    if preview == TOO_LARGE:
        return {"status": "too-large"}
    summary = upstream_schema.summarize(preview, keys, most=most) if isinstance(preview, dict) and preview else None
    return summary if summary else {"status": "unreadable"}


def output_of(parts: list) -> dict:
    """An output as ``node.output.read`` gives it, from the summaries of the
    stored outputs it names (:func:`described`): its one, or a bundle's parts."""
    return parts[0] if len(parts) == 1 else {"kind": "parts", "parts": parts}


@dataclass(frozen=True)
class ToRead:
    """What a node shows the person a run asks for, to read: *status*
    ``browser-only`` or ``no-output`` when there is nothing to read; else
    the reads of the stored outputs it names (``output_reads.OutputRead``),
    on the dataflow *dataflow*, for *reader*, and that person's saved key
    values, *keys*, which nothing read may hold. A read's account is
    ``output_reads.reader_account`` of *reader*, *dataflow* and the read."""

    status: Optional[str]
    reader: object = None
    dataflow: Optional[str] = None
    reads: tuple = ()
    keys: dict = field(default_factory=dict)

    @property
    def source(self) -> str:
        """What the outputs are: the dataflow's ``last`` results, its
        ``saved`` outputs, or ``last and saved``."""
        last = {one.last for one in self.reads}
        return "last" if last == {True} else ("saved" if last == {False} else "last and saved")


def to_read(spec: dict, node_id: str, *, user_key: str, project_id: str, reader) -> ToRead:
    """What *node_id*, a node of *spec*, the dataflow *project_id* as it is
    now, shows the person the run asks for: *reader*, else the request's
    account, as ``node.runtime.read`` reads (``run_text.reader_of``), to be
    read as their canvas reads it (:class:`ToRead`). Each name comes from
    what the person's canvas shows, never from the model. ``node.output.read``
    and ``node.check`` read a node so."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.projects import output_reads

    reader = run_text.reader_of(reader)
    shown = output_reads.node_output(reader, user_key, project_id, spec, node_id)
    if shown.role == "browser":
        return ToRead("browser-only")
    names = output_names(shown.ref or {})
    if not names:
        return ToRead("no-output")
    # Raises when the store cannot be listed: nothing is read then.
    keys = askers.saved_key_values(askers.keys_account(user_key, reader))
    reads = tuple(output_reads.output_read(reader, shown.dataflow, name, sign_in=None) for name in names)
    return ToRead(None, reader, shown.dataflow, reads, keys)


def output_to_read(found: ToRead, *, most: int = upstream_schema.MAX_SAMPLE_ROWS) -> dict:
    """The output *found* holds the reads of (:func:`output_of`), each read's
    first *most* rows described."""
    from utk_curio.backend.app.projects import output_reads

    return output_of([
        described(first_rows(one, account=output_reads.reader_account(found.reader, found.dataflow, one), most=most),
                  found.keys, most=most)
        for one in found.reads
    ])


def menu_choices(spec: dict, source_id: str, widget: dict, *, user_key: str, project_id: str,
                 reader) -> tuple[Optional[list], list]:
    """The choices of *widget*, a menu that lists what *source_id* hands on
    (``code_references.is_menu``), for the person the run asks for, and the
    first of them as an agent may read them, holding none of that person's
    saved keys. ``(None, [])`` where nobody can say: a node with no result, or
    one that something changed since (:func:`to_read`), as once an agent set
    the menu above it, and a result a menu takes nothing of. The node's own
    run then looks the pick up."""
    from utk_curio.backend.app.execution.code_references import menu_choices as listed
    from utk_curio.backend.app.execution.node_exec import plain_value
    from utk_curio.backend.app.projects import output_reads

    try:
        found = to_read(spec, source_id, user_key=user_key, project_id=project_id, reader=reader)
        if found.status or len(found.reads) != 1:
            return None, []
        account = output_reads.reader_account(found.reader, found.dataflow, found.reads[0])
        envelope = first_rows(found.reads[0], account=account, kind="list")
    except Exception:  # noqa: BLE001 - a change is never refused for a list nobody could read
        log.warning("Could not read what %s lists for a menu", source_id, exc_info=True)
        return None, []
    if not isinstance(envelope, dict):
        return None, []
    choices, _why = listed(widget, {"dataType": envelope.get("dataType"), "value": plain_value(envelope)})
    return choices, upstream_schema.first_texts(choices or [], found.keys)


def read(spec: dict, node_id: str, *, user_key: str, project_id: str, reader) -> tuple[str, str]:
    """``node.output.read`` of *node_id*, a node of *spec*, the dataflow
    *project_id* as it is now, for the person the run asks for
    (:func:`to_read`). ``("ok", its JSON)``."""
    found = to_read(spec, node_id, user_key=user_key, project_id=project_id, reader=reader)
    if found.status:
        return "ok", json.dumps({"nodeId": node_id, "status": found.status})
    record = {"nodeId": node_id, "source": found.source, "output": output_to_read(found)}
    return "ok", json.dumps(record, ensure_ascii=False)


# ── what everyone in the dataflow may see ───────────────────────────────────

def owner_of(asker, project_id: str):
    """Whether *asker* owns the dataflow *project_id*, and its owner: a
    hosted guest's own copy, which has no dataflow row, is the guest's."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, project_id)
    if project is None:
        return True, asker
    return access.agents_role(asker, project) == access.OWNER, project.owner


def who_asks(loop_ctx: dict, project_id: str) -> dict:
    """The person the run *loop_ctx* is of asks for (``asker``, else the
    request's account), whether they own the dataflow *project_id* (``owns``),
    its ``owner`` (:func:`owner_of`), and the names of the two (``name``,
    ``owner_name``)."""
    def named(user) -> str:
        return str(getattr(user, "name", None) or getattr(user, "username", None) or "")

    asker = loop_ctx.get("asker") or askers.person()
    owns, owner = owner_of(asker, project_id)
    return {"asker": asker, "owns": owns, "owner": owner, "name": named(asker), "owner_name": named(owner)}


@dataclass(frozen=True)
class Held:
    """Stored outputs one ask reads: the reference that names them, *ref*, on
    the dataflow *dataflow*, and the *reads* of them (``output_reads.OutputRead``)."""

    ref: dict
    dataflow: str
    reads: tuple


@dataclass(frozen=True)
class ForEveryone:
    """What an ask for one person reads whose answer everyone in the dataflow
    sees: *held*, the dataflow's ``last`` results or its ``saved`` outputs,
    as *kind* says, both None when there are none to read; and *private*,
    what the asker's canvas shows instead when they alone read it."""

    kind: Optional[str]
    held: Optional[Held]
    private: Optional[Held] = None


def files_of(found: Optional[ForEveryone]) -> list:
    """The stored outputs *found* reads for everyone, by name, in their
    inputs' order: a run of what gave them gives others."""
    return [read.file_name for read in found.held.reads] if found is not None and found.held is not None else []


def for_everyone(who: dict, output_for, names_of) -> ForEveryone:
    """What an ask of *who* (:func:`who_asks`) reads for everyone in the
    dataflow: what their canvas shows, but for a result a saved key of theirs
    made on a dataflow they do not own, in whose place it reads what everyone
    sees. ``output_for(person)`` gives what is read as *person*'s canvas
    holds it (``output_reads.NodeOutput``), with None for what everyone sees,
    and ``names_of(ref)`` the stored outputs of its reference to read, none
    when there are none. ``view.select``, ``network.check`` and
    ``network.fix`` ask it."""
    from utk_curio.backend.app.projects import output_reads

    asker = who["asker"]

    def held_by(person) -> Optional[Held]:
        found = output_for(person)
        names = names_of(found.ref) if found.role != "browser" else []
        return Held(found.ref, found.dataflow, tuple(
            output_reads.output_read(asker, found.dataflow, name, sign_in=None) for name in names
        )) if names else None

    held, private = held_by(asker), None
    if held is not None and not who["owns"] and any(read.private for read in held.reads):
        held, private = held_by(None), held
    last = held is not None and any(read.last for read in held.reads)
    return ForEveryone("last" if last else None if held is None else "saved", held, private)


def shown_to_everyone(asker, read, project_id: str) -> bool:
    """Whether the rows of *read*, a stored output on the dataflow
    *project_id* read for *asker*, may be shown to everyone in the dataflow,
    as :func:`for_everyone` picks what it reads."""
    return not read.private or owner_of(asker, project_id)[0]
