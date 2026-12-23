"""``node.output.read``: what a node made, as the canvas of the person the run
asks for shows it (``projects/output_reads.py``), described as a Solve
describes an input (``upstream_schema.summarize``): its kind, its columns and
their types, its row count, its coordinate system and its first rows, holding
none of that person's saved keys.

A node's output is the person's own last result, else the dataflow's saved
output; a view, such as a chart or a map, shows what it is given, so its
output is its data. A node only a browser runs has none on the server.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Optional

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.domain import upstream_schema

#: How much of an output's first rows a read holds, as a Solve's preview
#: holds (``runner.ARTIFACT_PREVIEW_MAX_BYTES``).
MAX_BYTES = 512_000

#: What :func:`first_rows` answers for an output past :data:`MAX_BYTES`.
TOO_LARGE = "too-large"


def output_names(ref: dict) -> list[str]:
    """The stored outputs *ref* names: its own, or each of an ``outputs``
    bundle's, as many as a summary describes."""
    return [name for name, _part in output_parts(ref)]


def output_parts(ref: dict) -> list[tuple[str, dict]]:
    """Each stored output *ref* names, as :func:`output_names` lists them,
    with the reference that names it, whose ``dataType`` says what it is."""
    if ref.get("dataType") == "outputs" and isinstance(ref.get("data"), list):
        parts = [part for part in ref["data"] if isinstance(part, dict)][:upstream_schema.MAX_PARTS]
        return [named for part in parts for named in output_parts(part)]
    name = ref.get("path") or ref.get("filename")
    return [(name, ref)] if isinstance(name, str) and name else []


def first_rows(read, *, account):
    """The first rows a summary describes of the stored output *read* names,
    read for *account*: their envelope, :data:`TOO_LARGE` past
    :data:`MAX_BYTES`, or None when the sandbox does not read them.
    ``dashboard.try`` reads them so on its run's thread (``dashboard_tries``)."""
    from utk_curio.backend.app.projects import output_reads

    try:
        return output_reads.first_rows(read, upstream_schema.MAX_SAMPLE_ROWS, MAX_BYTES, account=account)
    except output_reads.OutputTooLarge:
        return TOO_LARGE


def described(preview, keys) -> dict:
    """The summary of an output's first rows, *preview* (:func:`first_rows`),
    holding none of *keys*, or why there is none."""
    if preview == TOO_LARGE:
        return {"status": "too-large"}
    summary = upstream_schema.summarize(preview, keys) if isinstance(preview, dict) and preview else None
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
    ``output_reads.reader_account`` of *reader* and *dataflow*."""

    status: Optional[str]
    reader: object = None
    dataflow: Optional[str] = None
    reads: tuple = ()
    keys: dict = field(default_factory=dict)

    @property
    def source(self) -> str:
        """Whose the outputs are: ``own`` results of the person's, the
        dataflow's ``saved`` outputs, or ``own and saved``."""
        own = {one.own for one in self.reads}
        return "own" if own == {True} else ("saved" if own == {False} else "own and saved")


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


def read(spec: dict, node_id: str, *, user_key: str, project_id: str, reader) -> tuple[str, str]:
    """``node.output.read`` of *node_id*, a node of *spec*, the dataflow
    *project_id* as it is now, for the person the run asks for
    (:func:`to_read`). ``("ok", its JSON)``."""
    from utk_curio.backend.app.projects import output_reads

    found = to_read(spec, node_id, user_key=user_key, project_id=project_id, reader=reader)
    if found.status:
        return "ok", json.dumps({"nodeId": node_id, "status": found.status})
    account = output_reads.reader_account(found.reader, found.dataflow)
    parts = [described(first_rows(one, account=account), found.keys) for one in found.reads]
    record = {"nodeId": node_id, "source": found.source, "output": output_of(parts)}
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


def owner_reads(asker, owner, user_key: str, dataflow: str, name: str):
    """Whether the dataflow's owner reads every dataset and collection the
    asker's run that made *name* read, as ``run_text`` lets a member read a
    run's text: True, False with those the owner does not read, or None when
    no run of the asker's on the server recorded what it read."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.runs.models import DataflowRun, DataflowRunStep
    from utk_curio.backend.extensions import db

    step = (db.session.query(DataflowRunStep).join(DataflowRun, DataflowRun.id == DataflowRunStep.run_id)
            .filter(DataflowRun.project_id == dataflow, DataflowRun.user_id == getattr(asker, "id", None),
                    DataflowRunStep.output_path == name)
            .order_by(DataflowRun.created_at.desc()).first())
    try:
        read = json.loads(step.reads) if step is not None and step.reads else None
    except ValueError:
        read = None
    if not isinstance(read, dict) or not isinstance(read.get("datasets"), list) or not isinstance(
            read.get("collections"), list):
        return None, ()
    text = run_text.RunText(owner, store_key=user_key, dataflow_id=dataflow)
    ran_by = run_text.key_of(asker)
    if text.may_read({"reads": read}, ran_by=ran_by):
        return True, ()
    unread = [str(i) for i in read["datasets"]
              if not text.may_read({"reads": {"datasets": [i], "collections": []}}, ran_by=ran_by)]
    unread += [str(i) for i in read["collections"]
               if not text.may_read({"reads": {"datasets": [], "collections": [i]}}, ran_by=ran_by)]
    return False, tuple(unread)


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
    sees: *held*, the asker's ``own`` results or the dataflow's ``saved``
    outputs, as *kind* says, both None when there are none to read; *why* they
    are the ones: ``no-own``, the asker has none of their own; ``owner``, the
    asker owns the dataflow; ``readable``, its owner reads every dataset the
    asker's read; ``unreadable``, not all of them, *datasets* the others; or
    ``unknown``, no run recorded them; and *own*, the asker's own when they
    are not what is read."""

    kind: Optional[str]
    held: Optional[Held]
    why: str
    own: Optional[Held] = None
    datasets: tuple = ()


def for_everyone(who: dict, user_key: str, output_for, names_of) -> ForEveryone:
    """What an ask of *who* (:func:`who_asks`) reads for everyone in the
    dataflow that *user_key* stores: their own results when they own it or
    its owner reads every dataset those read (:func:`owner_reads`), else the
    dataflow's saved outputs. ``output_for(person)`` gives what is read as
    *person*'s canvas holds it (``output_reads.NodeOutput``), with None for
    the saved outputs alone, and ``names_of(ref)`` the stored outputs of its
    reference to read, none when there are none. ``view.select``,
    ``network.check`` and ``network.fix`` ask it."""
    from utk_curio.backend.app.projects import output_reads

    asker = who["asker"]

    def held_by(person) -> Optional[Held]:
        found = output_for(person)
        names = names_of(found.ref) if found.role != "browser" else []
        return Held(found.ref, found.dataflow, tuple(
            output_reads.output_read(asker, found.dataflow, name, sign_in=None) for name in names
        )) if names else None

    shown = held_by(asker)
    own = [read for read in shown.reads if read.own] if shown is not None else []
    if not own:
        return ForEveryone("saved" if shown is not None else None, shown, "no-own")
    if who["owns"]:
        return ForEveryone("own", shown, "owner")
    readable = [owner_reads(asker, who["owner"], user_key, shown.dataflow, read.file_name) for read in own]
    if all(answer is True for answer, _unread in readable):
        return ForEveryone("own", shown, "readable")
    saved = held_by(None)
    return ForEveryone(
        "saved" if saved is not None else None, saved,
        "unreadable" if any(answer is False for answer, _unread in readable) else "unknown", own=shown,
        datasets=tuple(dict.fromkeys(dataset for _answer, unread in readable for dataset in unread)),
    )


def shown_to_everyone(found: ToRead, read, *, user_key: str, project_id: str) -> bool:
    """Whether the rows of *read*, one of the stored outputs *found* names on
    the dataflow *project_id* that *user_key* stores, may be shown to
    everyone in the dataflow, as ``view.select`` picks the rows it selects
    for everyone: the dataflow's saved output, or the asker's own results
    when the asker owns the dataflow or its owner reads every dataset they
    read (:func:`owner_reads`)."""
    if not read.own:
        return True
    owns, owner = owner_of(found.reader, project_id)
    if owns:
        return True
    readable, _unread = owner_reads(found.reader, owner, user_key, found.dataflow, read.file_name)
    return readable is True
