"""A dataflow's stored outputs as one person reads them: the canvas's reads
(``routes.py``'s outputs routes) and an agent's read of what a node made
(``node.output.read``), through one reader that takes the person as an
argument.

Which output a node shows a person is the one their canvas opens with
(``runs/reopen.py``): the newest result their own runs kept, else the
dataflow's saved output, and for a view, such as a chart, what it is given.
A read of it goes under the kept session that made it, else under the
person's sign-in, with the saved output's file beside it, for the person's
account and, for an editor, the owner's after it."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Optional

from utk_curio.backend.app.execution.sandbox_client import sandbox_request
from utk_curio.backend.app.projects import services, visitor_copies
from utk_curio.backend.app.projects.repositories import NotFoundError


@dataclass(frozen=True)
class OutputRead:
    """How the stored output *file_name* is read for one person: under
    *session*, then from the saved output's file *saved_path*, with the
    accounts whose files it reads for them, *owners*
    (``sandbox_client.sandbox_request``), for the account
    :func:`reader_account` names. *own* is whether a run of theirs kept
    it."""

    file_name: str
    session: str
    saved_path: Optional[str]
    owners: list = field(default_factory=list)
    own: bool = False


def _read_alone() -> str:
    """The session a read with no sign-in is made under: one of its own,
    which no run made, so a saved output is read from its file."""
    return f"read-{uuid.uuid4().hex}"


def output_read(user, project_id: str, file_name: str, *, sign_in: Optional[str]) -> OutputRead:
    """How *user*, signed in as *sign_in*, reads the stored output
    *file_name* on the dataflow *project_id*, as their canvas reads it:
    under the kept session that made it when their runs of it kept it (the
    owner's, an invited editor's own, or a hosted guest's, kept on their own
    copy of it, ``visitor_copies.py``), else under *sign_in*, with the file
    of the saved output it names. No one reads another's kept output here. A
    hosted guest's own new dataflow has no saved output, and its plays keep
    theirs on it. With no *user*, the saved output is read for its owner's
    account, as a dashboard's page reads it. Raises ``NotFoundError`` for a
    dataflow that is not there."""
    from utk_curio.backend.app.execution.node_exec import library_keys_of, owners_packages_for
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, project_id)
    saved_path = None
    if project is None:
        if visitor_copies.own_new(user, project_id) is None:
            raise NotFoundError(f"Project {project_id} not found")
        entry = kept.owner_entry(project_id, file_name)
    else:
        saved = services.saved_output_of(project_id, file_name)
        saved_path = str(saved.path) if saved is not None else None
        user_id = getattr(user, "id", None)
        if project.user_id == user_id:
            entry = kept.owner_entry(visitor_copies.for_request(user, project_id, make=False), file_name)
        else:
            entry = kept.editor_entry(project_id, user_id, file_name)
    owners = library_keys_of(owners_packages_for(user, project_id)).get("library_keys", [])
    return OutputRead(
        file_name=file_name,
        session=entry.session_id if entry is not None else (sign_in or _read_alone()),
        saved_path=saved_path,
        owners=list(owners),
        own=entry is not None,
    )


def reader_account(user, project_id: str) -> Optional[str]:
    """The account a read for *user* on the dataflow *project_id* is made
    for: *user*'s, the hosted guests' own for a hosted guest
    (``exec_collections.read_account_for``); with no *user*, the dataflow's
    owner's, as a dashboard's page reads its saved outputs."""
    from utk_curio.backend.app.discovery.application.exec_collections import read_account, read_account_for
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, project_id) if user is None else None
    if project is not None:
        return read_account(services._owner_user_dir_key(project))
    return read_account_for(user)


@dataclass(frozen=True)
class NodeOutput:
    """What the node *node_id* shows one person: *ref*, the output reference
    their canvas holds for it, ``{"path", "dataType"}`` or an ``outputs``
    bundle of them, or None; *role*, its ``run_plan.node_role``; and
    *dataflow*, the dataflow its stored outputs are read on
    (:func:`output_read`)."""

    node_id: str
    ref: Optional[dict]
    role: Optional[str]
    dataflow: str


def node_output(user, user_key: str, project_id: str, spec: dict, node_id: str, *,
                given: bool = False) -> NodeOutput:
    """What *node_id* of *spec*, the dataflow *project_id* that *user_key*
    stores as it is now, shows *user*, as their canvas opens it
    (``reopen.shown_outputs``): the owner's own results, an invited editor's
    own, or a hosted guest's, kept on their copy, which has no dataflow row
    and is read on the dataflow it copies; else the saved output. With no
    *user*, the saved output alone. With *given*, a node only a browser runs
    shows what reaches its input, as a node a run forwards does: a view of
    another grammar, whose data is what it is given. Nothing runs and nothing
    is written."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs.reopen import shown_outputs
    from utk_curio.backend.extensions import db

    handing_on = node_id if given else None
    source = visitor_copies.own_copy_source(user, project_id) if user is not None else None
    if source is not None and visitor_copies.is_new(project_id):
        outputs, roles = shown_outputs(user, user_key, project_id, spec, [], kept_on=project_id,
                                       handing_on=handing_on)
        return NodeOutput(node_id, outputs.get(node_id), roles.get(node_id), project_id)
    dataflow = source or project_id
    project = db.session.get(Project, dataflow)
    if project is None:
        raise NotFoundError(f"Project {dataflow} not found")
    _spec, saved, _missing = services._saved_outputs(user_key, dataflow)
    terms: dict = {}
    owner = user
    if source is not None:
        terms = {"kept_on": project_id}
    elif user is None or project.user_id != getattr(user, "id", None):
        owner = project.owner
        if user is not None and access.agents_role(user, project) == access.EDITOR:
            terms = {"editor": user, "editor_key": services._user_dir_key(user)}
        else:
            # Anyone else opens it with its saved outputs (``load_shared_project``).
            terms = {"kept": False}
    outputs, roles = shown_outputs(owner, user_key, dataflow, spec, saved, handing_on=handing_on, **terms)
    return NodeOutput(node_id, outputs.get(node_id), roles.get(node_id), dataflow)


class OutputTooLarge(Exception):
    """A read's first rows hold more bytes than it reads."""


def first_rows(read: OutputRead, max_rows: int, max_bytes: int, *, account: Optional[str]) -> Optional[dict]:
    """The envelope of the first *max_rows* rows of the stored output *read*
    names, read for *account* (:func:`reader_account`) as the canvas's
    preview reads it (``api/routes.relay_preview``), or None when the
    sandbox does not read it. Raises :class:`OutputTooLarge` once its answer
    holds more than *max_bytes*."""
    from utk_curio.backend.app.api.routes import SANDBOX_PREVIEW_TIMEOUT

    params = {"fileName": read.file_name, "sessionId": read.session, "maxRows": int(max_rows)}
    if read.saved_path:
        params["savedPath"] = read.saved_path
    response = sandbox_request(
        "get", "/get", label="/get output rows", timeout=SANDBOX_PREVIEW_TIMEOUT, params=params,
        stream=True, account=account, owners=read.owners,
    )
    try:
        chunks, total = [], 0
        for chunk in response.iter_content(chunk_size=32_768):
            total += len(chunk or b"")
            if total > max_bytes:
                raise OutputTooLarge(read.file_name)
            chunks.append(chunk or b"")
    finally:
        response.close()
    if not response.ok:
        return None
    try:
        body = json.loads(b"".join(chunks).decode("utf-8", "replace"))
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


class MatchRefused(Exception):
    """The sandbox's refusal of a match (:func:`output_match`): its HTTP
    status, its code, its words and its ``meta`` (the column it names, the
    count past the cap)."""

    def __init__(self, status: int, code, words: str, meta=None):
        super().__init__(words)
        self.status = status
        self.code = code
        self.meta = meta if isinstance(meta, dict) else {}


def output_match(read: OutputRead, match: dict, *, account: Optional[str]) -> dict:
    """The key values of the rows of the stored table *read* names that
    *match* names (``field`` and one of ``where``, ``top`` and ``values``),
    read for *account* (:func:`reader_account`), as the sandbox's
    ``/output-match`` finds them (``sandbox/reads/matches.py``):
    ``{field, values, rows}``, with ``missing`` and ``missingCount`` for a
    list of values. Raises :class:`MatchRefused` with the sandbox's words
    when it refuses."""
    from utk_curio.backend.app.api.routes import SANDBOX_GET_TIMEOUT

    params = {"fileName": read.file_name, "sessionId": read.session}
    if read.saved_path:
        params["savedPath"] = read.saved_path
    response = sandbox_request(
        "post", "/output-match", label="/output-match", timeout=SANDBOX_GET_TIMEOUT, params=params,
        json={"match": match}, account=account, owners=read.owners,
    )
    try:
        body = response.json()
    except ValueError:
        body = None
    if response.ok and isinstance(body, dict):
        return body
    said = body if isinstance(body, dict) else {}
    raise MatchRefused(response.status_code, said.get("error"), str(said.get("message") or ""), said.get("meta"))


def output_rows(read: OutputRead, match: dict, max_bytes: int, *, account: Optional[str]) -> dict:
    """The rows of the stored table *read* names that *match* names, as the
    sandbox's ``/output-match`` answers them (``sandbox/reads/matches.py``):
    with ``rows``, how many match and the first of them, each with its
    position, ``{count, rows}``; with ``at``, the one row at a position,
    ``{count, row, cells}``. Read for *account* (:func:`reader_account`), as
    :func:`output_match` reads; raises :class:`OutputTooLarge` once its
    answer holds more than *max_bytes*, and :class:`MatchRefused` with the
    sandbox's words when it refuses."""
    from utk_curio.backend.app.api.routes import SANDBOX_GET_TIMEOUT

    params = {"fileName": read.file_name, "sessionId": read.session}
    if read.saved_path:
        params["savedPath"] = read.saved_path
    response = sandbox_request(
        "post", "/output-match", label="/output-match rows", timeout=SANDBOX_GET_TIMEOUT, params=params,
        json={"match": match}, stream=True, account=account, owners=read.owners,
    )
    try:
        chunks, total = [], 0
        for chunk in response.iter_content(chunk_size=32_768):
            total += len(chunk or b"")
            if total > max_bytes:
                raise OutputTooLarge(read.file_name)
            chunks.append(chunk or b"")
    finally:
        response.close()
    try:
        body = json.loads(b"".join(chunks).decode("utf-8", "replace"))
    except ValueError:
        body = None
    if response.ok and isinstance(body, dict):
        return body
    said = body if isinstance(body, dict) else {}
    raise MatchRefused(response.status_code, said.get("error"), str(said.get("message") or ""), said.get("meta"))
