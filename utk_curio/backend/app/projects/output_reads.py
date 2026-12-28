"""A dataflow's stored outputs as one person reads them: the canvas's reads
(``routes.py``'s outputs routes) and an agent's read of what a node made
(``node.output.read``), through one reader that takes the person as an
argument.

Which output a node shows a person is the one their canvas opens with
(``runs/reopen.py``), but for one something changed since: the last result
the dataflow's runs kept, whoever ran them, else its saved output, and for a
view, such as a chart, what it is given.
A read of it goes under the kept session that made it, else under the
person's sign-in, with the saved output's file beside it. A result of the
dataflow is read for the account whose run made it, whoever reads it, and
anything else for the person's own."""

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
    *session*, then from the saved output's file *saved_path*, for the
    account :func:`reader_account` names, with the files of the accounts
    *owners* too (``sandbox_client.sandbox_request``). *made_by* is the
    account whose run made it, for a result of the dataflow, else None;
    *last* is whether it is one the dataflow's runs kept, *private* whether
    nobody else reads that one: a saved key of the person's made it, and
    *owners_own* whether the dataflow's owner ran it or saved it, on the
    dataflow this one is a copy of too."""

    file_name: str
    session: str
    saved_path: Optional[str]
    owners: list = field(default_factory=list)
    made_by: Optional[str] = None
    last: bool = False
    private: bool = False
    owners_own: bool = False


def read_alone() -> str:
    """The session a read with no sign-in is made under, a dashboard's read of
    a saved output, and a dashboard's step on a copy
    (``node_exec._input_access``): one of its own, which no run made, so a
    saved output is read from its file."""
    return f"read-{uuid.uuid4().hex}"


def output_read(user, project_id: str, file_name: str, *, sign_in: Optional[str]) -> OutputRead:
    """How *user*, signed in as *sign_in*, reads the stored output
    *file_name* on the dataflow *project_id*, as their canvas reads it:
    under the kept session that made it when a run of the dataflow kept it,
    whoever ran it (``kept.dataflow_entry``; a hosted guest's plays keep on
    their own copy of it, ``visitor_copies.py``, which is asked first), else
    under *sign_in*, with the file of the saved output it names. A result of
    the dataflow, one of these two, is read as the run that made it read: for
    its account, the dataflow's owner's for a saved one, so whoever opens the
    dataflow sees what it rests on, as a VRT rests on other files, and no more
    than that account opens; one kept on a hosted guest's copy, for the
    guests' account, whoever owns the dataflow it copies. What else the
    person's own runs made opens none of the owner's files, but an editor's. A
    hosted guest's own new dataflow has no saved output, and its plays keep
    theirs on it. Raises ``NotFoundError`` for a dataflow that is not there."""
    from utk_curio.backend.app.execution.node_exec import library_keys_of, owners_packages_for
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, project_id)
    if project is None:
        if visitor_copies.own_new(user, project_id) is None:
            raise NotFoundError(f"Project {project_id} not found")
        entry = kept.dataflow_entry(project_id, file_name, kept.OWNER_ONLY)
        return OutputRead(file_name, entry.session_id if entry is not None else (sign_in or read_alone()), None,
                          last=entry is not None)
    saved = services.saved_output_of(project_id, file_name)
    entry, row = None, project
    for each in filter(None, (visitor_copies.own_copy(user, project, sign_in=sign_in), project)):
        entry = kept.dataflow_entry(each.id, file_name, kept.reader_of(user, each))
        if entry is not None:
            row = each
            break
    made_by, owners = services._owner_user_dir_key(row), []
    if entry is not None:
        made_by = kept.editors_key(entry.made_by, entry.private_to) or made_by
        owners = kept.read_owners(entry)
    elif saved is None:
        made_by, owners = None, library_keys_of(owners_packages_for(user, project_id)).get("library_keys", [])
    return OutputRead(
        file_name=file_name,
        session=entry.session_id if entry is not None else (sign_in or read_alone()),
        saved_path=str(saved.path) if saved is not None else None,
        owners=owners,
        made_by=made_by,
        last=entry is not None,
        private=entry is not None and entry.private_to is not None,
        owners_own=saved is not None or (
            entry is not None and entry.made_by in (kept.MADE_BY_OWNER, kept.MADE_BY_COPIER)
        ),
    )


def reader_account(user, project_id: str, read: Optional[OutputRead] = None) -> Optional[str]:
    """The account a read for *user* on the dataflow *project_id* is made
    for: for *read*, a result of the dataflow, the one whose run made it
    (:attr:`OutputRead.made_by`), whoever *user* is; else *user*'s, the hosted
    guests' own for a hosted guest (``exec_collections.read_account_for``),
    and with no *user* the dataflow's owner's, as a dashboard's page reads its
    saved outputs."""
    from utk_curio.backend.app.discovery.application.exec_collections import read_account, read_account_for
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    if read is not None and read.made_by is not None:
        return read_account(read.made_by)
    project = db.session.get(Project, project_id) if user is None else None
    return read_account_for(user) if project is None else read_account(services._owner_user_dir_key(project))


def card_read(output: services.CardOutput) -> OutputRead:
    """How *output*, one a dashboard shows whoever opens it, is read for them:
    a kept one under the session that made it, with the files of the accounts
    its run read (``kept.read_owners``), and a saved one from its file, under a
    session of its own (:func:`read_alone`); for the account
    :func:`card_reader` names."""
    from utk_curio.backend.app.runs import kept

    if output.entry is not None:
        return OutputRead(output.file_name, output.entry.session_id, None, owners=kept.read_owners(output.entry))
    saved = services.saved_output_of(output.project_id, output.file_name)
    return OutputRead(output.file_name, read_alone(), str(saved.path) if saved is not None else None)


def card_reader(output: services.CardOutput) -> Optional[str]:
    """The account a read of *output* (:func:`card_read`) is made for: the one
    whose run made it, for a kept one (``viewer_routes._reader_of``), and the
    dataflow's owner's for a saved one, as the dashboard's own steps run."""
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.backend.app.runs.viewer_routes import _reader_of

    if output.entry is not None:
        return _reader_of(output.project_id, output.entry)
    return read_account(output.owner, dataflow_id=output.project_id, viewers_step=True)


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


@dataclass(frozen=True)
class ShownTo:
    """What the dataflow shows one person, as their canvas opens it
    (``runs/reopen.py``): the *owner* whose store its results are keyed
    from, *dataflow*, the dataflow its stored outputs are read on, *planned*,
    the one whose packages a run of it takes, *saved*, its saved outputs, and
    *terms*, what ``last_results`` takes of the person: who they are to its
    results and, for a hosted guest, their copy, which keeps their plays'
    results. For such a copy *owner* is the guests' account and *planned* the
    copy itself; its outputs are read on the dataflow it copies."""

    owner: object
    dataflow: str
    planned: str
    saved: list
    terms: dict


def shown_to(user, user_key: str, project_id: str) -> ShownTo:
    """What the dataflow *project_id* that *user_key* stores shows *user*
    (:class:`ShownTo`): each node's last result, whoever ran it, else its
    saved output, and with no *user* those everyone sees. A hosted guest's
    copy, which has no dataflow row, is read on the dataflow it copies, whose
    saved outputs are in its owner's store. Raises ``NotFoundError`` for a
    dataflow that is not there. ``node.output.read``, ``node.check`` and
    ``dataflow.try`` ask it, the one rule for the results an agent's reads and
    tries start from."""
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.extensions import db

    source = visitor_copies.own_copy_source(user, project_id)
    if source is not None and visitor_copies.is_new(project_id):
        return ShownTo(user, project_id, project_id, [], {"member": kept.OWNER_ONLY, "kept_on": project_id})
    dataflow = source or project_id
    project = db.session.get(Project, dataflow)
    if project is None:
        raise NotFoundError(f"Project {dataflow} not found")
    _spec, saved, _missing = services._saved_outputs(
        user_key if source is None else services._owner_user_dir_key(project), dataflow,
    )
    if source is not None:
        return ShownTo(user, dataflow, project_id, list(saved), {"member": kept.OWNER_ONLY, "kept_on": project_id})
    terms = {"member": kept.reader_of(user, project), "kept_on": None}
    return ShownTo(project.owner, dataflow, dataflow, list(saved), terms)


def node_output(user, user_key: str, project_id: str, spec: dict, node_id: str, *,
                given: bool = False) -> NodeOutput:
    """What *node_id* of *spec*, the dataflow *project_id* that *user_key*
    stores as it is now, shows *user*, as their canvas opens it
    (``reopen.shown_outputs``), from the results :func:`shown_to` names.
    With *given*, a node only a browser runs shows what reaches its input,
    as a node a run forwards does: a view of another grammar, whose data is
    what it is given. Nothing runs and nothing is written."""
    from utk_curio.backend.app.runs.reopen import shown_outputs

    to = shown_to(user, user_key, project_id)
    handing_on = node_id if given else None
    outputs, roles = shown_outputs(to.owner, user_key, to.planned, spec, to.saved,
                                   handing_on=handing_on, **to.terms)
    return NodeOutput(node_id, outputs.get(node_id), roles.get(node_id), to.dataflow)


def node_input(user, user_key: str, project_id: str, spec: dict, node_id: str) -> NodeOutput:
    """What reaches *node_id*'s input for *user*, as :func:`node_output`
    finds what a node shows them: *ref* is its input's reference, one
    output's or an ``outputs`` bundle in circle order, None until every
    circle holds one, and *role* ``browser`` when only a browser holds a part
    of it."""
    from utk_curio.backend.app.runs.reopen import shown_outputs

    to = shown_to(user, user_key, project_id)
    outputs, roles = shown_outputs(to.owner, user_key, to.planned, spec, to.saved, fed=node_id, **to.terms)
    return NodeOutput(node_id, outputs.get(node_id), roles.get(node_id), to.dataflow)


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
    """The sandbox's refusal of a match, of checks or of a read of a map's
    layers (:func:`output_match`, :func:`output_check`,
    :func:`map_network`): its HTTP status, its code, its words and its
    ``meta`` (the column it names, the count past the cap)."""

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
    return _matched(read, {"match": match}, account=account)


def output_check(read: OutputRead, checks: list, *, account: Optional[str]) -> dict:
    """What each of *checks* answers on the whole stored table *read* names,
    read for *account* (:func:`reader_account`) through the same route as a
    match, as the sandbox runs them (``sandbox/reads/checks.py``):
    ``{rows, checks}``, each check's ``passed``, with how many rows fail it
    and the first of them (``failing``, ``rows``), the kind its column holds
    (``type``), the table's row count (``count``) or why its column could
    not be read (``reason``). Raises :class:`MatchRefused` with the
    sandbox's words when it refuses."""
    return _matched(read, {"checks": checks}, account=account)


def _matched(read: OutputRead, body: dict, *, account: Optional[str]) -> dict:
    """The sandbox's ``/output-match`` answer of *body* on the stored output
    *read* names, read for *account*."""
    from utk_curio.backend.app.api.routes import SANDBOX_GET_TIMEOUT

    params = {"fileName": read.file_name, "sessionId": read.session}
    if read.saved_path:
        params["savedPath"] = read.saved_path
    return _answered(sandbox_request(
        "post", "/output-match", label="/output-match", timeout=SANDBOX_GET_TIMEOUT, params=params,
        json=body, account=account, owners=read.owners,
    ))


def _answered(response) -> dict:
    """The JSON the sandbox answered *response* with. Raises
    :class:`MatchRefused` with its words when it refuses."""
    try:
        body = response.json()
    except ValueError:
        body = None
    if response.ok and isinstance(body, dict):
        return body
    said = body if isinstance(body, dict) else {}
    raise MatchRefused(response.status_code, said.get("error"), str(said.get("message") or ""), said.get("meta"))


def map_network(given: dict, slots: list, reads, network: dict, *, account: Optional[str]) -> dict:
    """What the sandbox's ``/network`` answers the one ask of *network*, on
    the layers a map draws from *given*, a node's input as :func:`node_input`
    finds it, over its circles *slots* (``sandbox/reads/networks.py``). *reads*
    are the reads of the stored outputs *given* names (:func:`output_read`),
    and the sandbox reads no other: each from its saved file, else under the
    kept session of the dataflow's run that made it. Read for *account*
    (:func:`reader_account`), with the files of the accounts whose runs made
    them. Raises :class:`MatchRefused` with the sandbox's code when it
    refuses."""
    from utk_curio.backend.app.api.routes import SANDBOX_GET_TIMEOUT

    owners = dict.fromkeys(key for read in reads for key in (read.made_by, *read.owners) if key)
    return _answered(sandbox_request(
        "post", "/network", label="/network", timeout=SANDBOX_GET_TIMEOUT, params={"sessionId": read_alone()},
        json={**_stored_input(given, slots, reads), "network": network}, account=account, owners=list(owners),
    ))


def _stored_input(given: dict, slots: list, reads) -> dict:
    """What a body names a node's input by, as ``/exec``'s does: *given*, over
    the circles *slots*, and how each stored output *reads* reads is found:
    in its saved file, else under the kept session of the run that made it."""
    from utk_curio.backend.app.execution.node_exec import parse_input_ref

    ref = parse_input_ref(given)
    return {
        "file_path": ref["path"], "dataType": ref["dataType"], "input_slots": list(slots),
        "saved_paths": {
            read.file_name: {"path": read.saved_path} if read.saved_path else {"session": read.session}
            for read in reads if read.saved_path or read.last
        },
    }


def call_tool(given: dict, slots: list, reads, call: dict, *, package_modules, runs_as: dict) -> dict:
    """What the sandbox's ``/tool`` answers *call*, one of a package's tool
    (``sandbox/util/tool_calls.py``), on *given*, what reaches a node or what
    it gave, over its circles *slots*, *reads* as :func:`map_network` takes
    them: ``{"answer", "read"}``. The package's code, *package_modules*, runs
    for whom *runs_as* says (``node_exec.runs_as``), and waits for its place as
    a node run does. Raises :class:`MatchRefused` with the sandbox's code when
    it refuses, and for a call it failed itself."""
    from utk_curio.backend.app.execution.node_exec import SANDBOX_EXEC_TIMEOUT

    # Its status goes out before the call runs: a refusal says its own.
    body = _answered(sandbox_request("post", "/tool", label="/tool", timeout=SANDBOX_EXEC_TIMEOUT, json={
        **_stored_input(given, slots, reads), "session_id": read_alone(), "tool": call,
        "package_modules": package_modules, **runs_as,
    }))
    refused = body.get("refused")
    if isinstance(refused, dict):
        raise MatchRefused(refused["status"], refused.get("code"), str(refused.get("message") or ""), refused.get("meta"))
    if "answer" not in body:
        raise MatchRefused(500, body.get("error"), str(body.get("message") or ""))
    return body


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
