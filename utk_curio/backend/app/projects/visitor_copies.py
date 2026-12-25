"""A hosted guest's own copy of a dataflow, which its agents work on.

Every hosted guest (a guest on a Curio started with ``--deploy``) signs in to
one account, the shared guest's, and opens the same dataflows, Curio's
(:func:`every_guest_opens`). An agent's work is kept in the dataflow it works
on: its attachment, its chat, the changes it makes. So one guest's agents wrote
the example they opened, and the next guest to open it met that work.

Now a hosted guest's agents work on a copy of the dataflow of its own
(:func:`for_request`): the dataflow as it was when they first needed it, under
an id made from the guest's sign-in and the dataflow's id. The copy is the
guests' account's, whose store holds it (:class:`Copy`), never the copied
dataflow's owner's, so whatever code a guest puts in it runs as a guest's. A
sign-in is one visitor's, so the copy stays theirs through a
reload, unlike a socket's participant id, which changes with every tab and
reconnect. Every agent request of that guest reads and writes the copy, Solve
and later turns included, and the guest's canvas of the dataflow opens it
(:func:`canvas_spec`), so the guest sees what their agents did there. A copy has
no row in the account's list of dataflows, so no gallery shows it. The copies
go when the server starts (:func:`drop_all`).

What a guest may copy is what every guest opens, and nothing else: another
account's dataflow, which a guest opens by its link, is neither copied nor
changed for one.

What the guest does to the dataflow themselves lands there too: a play's
output is kept on the copy and its outcome recorded in the copy's runtime
journal (``execution/node_exec.py``), a Data Catalog Add or Remove changes the
copy's datasets (``services.mutate_dataflow_datasets``), and a rename names the
copy (:func:`rename`). Each makes the copy when there is none. The guest's
dashboard of the dataflow shows and runs the copy once there is one
(:func:`dashboard_copy`, ``runs/viewer.py``), and makes none; its page names
the copy, made or not yet, as the canvas does (:func:`dashboard_copy_id`). A
node's output the guest adds to the dataflow is saved in the account's store
under the copy's id (``computed.<copy>.<node>``), which every guest's Data
Catalog reads, so it lists for that guest alone (:func:`lists_for`).

So does a file the guest imports, and a dataset they download from the
Discovery Catalog: each is named after the guest (``imported.<visitor>.x<id>``,
:func:`visitor_of`), whatever dataflow they are in, and goes when the server
starts too. A run the guest's request starts on a thread of its own, an agent's
job or a download, holds no request: it is handed the request's sign-in
(:func:`carrying`, :func:`carried`) and serves it (:func:`serving`), so what is
the guest's is theirs there as in their requests. The address the request came
from goes with it (:func:`current_address`), by which what a guest asks of a
service every account shares counts as theirs. A signed link to one of
their files, which a ``<video>`` asks for with no sign-in
(``discovery/media_routes.py``), names the guest as their datasets' names do
(:func:`visitor_of`), never by the sign-in, and its file is read as theirs
(:func:`serving_visitor`).

The frames, clips and overlays the guest's nodes derive from a collection's
files are written in a folder of each run's own inside a folder of the
guest's own in the account's media folder, named as their datasets are
(:func:`media_visitor`, ``media_dirs.derived_root``), wherever the guest is
served: in their requests, on a run's thread, and through a signed link. No
guest's page, route or signed link reads another's, and they go when the
server starts too. Node code reaches every guest's: the hosted guests' runs
all run as one system account (``isolation/accounts.py``'s ``VISITORS``), and
their Python works in the one folder that holds them. The steps of the
dashboard of a dataflow every guest opens run as its owner, Curio, write in
that account's media folder instead, and
their kept outputs serve every visitor; the steps of a guest's own copy's or
new dataflow's dashboard derive in that guest's own folder, as their plays do.

The guest's own edits on the canvas land on the copy too: the guest's tab
joins the room of its copy (:func:`room_for`), keyed by the copy's id, and
syncs the copy's doc (``collaboration/dataflow_docs.py``). A room opens the
doc of a copy not made yet from the dataflow as it is, in memory, and the
guest's first change there makes the copy (:func:`make`), so a visitor who
only looks makes none. In a start of several backend processes a copy belongs
to the process its own id names, as any dataflow does
(``collaboration/owner_guard.py``), so the copies of one example spread over
the processes: the guest's canvas names its copy's id, which its load of the
dataflow answers with (:func:`own_copy_id`), in every request and in its
room's socket from then on, and so does its dashboard of the dataflow, whose
page's data answers with it too (:func:`dashboard_copy_id`), so its viewer
runs are that process's.

A hosted guest's File > New is a dataflow of its own (:func:`new_dataflow`),
made on the first action that needs one, as an account's is, and kept with
everything done to it until the server starts again. Its id is made as a
copy's is, from the sign-in and, in place of a dataflow's id, a new one
(``new:<uuid>``), which its ``visitor.json`` holds: one rule tells a visitor's
own copy or new dataflow from another visitor's (:func:`is_own_copy`). It has
no row either, so each visitor's gallery lists the new dataflows it made from
a list kept under a digest of its sign-in (:func:`new_dataflows`).

A guest who makes an account takes their copy of a dataflow along: a dataflow
of that account is made from it, with its results and what the guest added to it
(``services.keep_guest_copy``), once the guest's own live sign-in is sent
(:func:`signed_in_as`, :func:`taking_over`). The copy itself stays the guest's.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
import shutil
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.projects import storage

logger = logging.getLogger(__name__)

#: Beside a copy's spec: the dataflow it copies.
VISITOR_FILE = "visitor.json"

#: What a hosted guest's own new dataflow's ``visitor.json`` names in place of
#: a dataflow it copies: ``new:`` and a new id (:func:`new_dataflow`).
NEW = "new:"

#: Beside the guest account's dataflows: each visitor's list of the new
#: dataflows it made (:func:`_index`).
_INDEXES = "visitors"

#: The namespace of the copies' ids.
_NAMESPACE = uuid.UUID("5d3c2a4e-7f1b-4c8e-9a6d-2b0e8f4c1a37")

#: Beside the folder of the visitors' lists, never in it (:func:`drop_all`
#: removes that folder): the lock every write of a list takes, and the drop of
#: them all, so one writer at a time across threads and backend processes.
_LISTS_LOCK = ".visitors.lock"

#: The sign-in of the visitor a run on a thread of its own serves, which a
#: request that started it handed it (:func:`serving`).
_SERVING: ContextVar[Optional[str]] = ContextVar("visitor_copies_serving", default=None)

#: The address that request came from, handed to the run beside the sign-in
#: (:func:`serving`, :func:`current_address`).
_ADDRESS: ContextVar[Optional[str]] = ContextVar("visitor_copies_address", default=None)

#: An upload's or a download's name, ``imported.<visitor>.x<id>``, whose
#: middle part names the visitor who added it (:func:`visitor_of`).
_ADDED_BY = re.compile(r"^imported\.([a-z][a-z0-9-]*)\.[a-z][a-z0-9-]*(?:@\d+)?$")


def copies_for(user) -> bool:
    """Whether *user*'s agents work on copies: a hosted guest, whose account
    is the shared guest's."""
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.app.users.capabilities import is_hosted_guest

    return is_hosted_guest(user) and _user_dir_key(user) == GUEST_KEY


def signed_in_as(sign_in):
    """The account the hosted guests share, when *sign_in* is the live sign-in
    of one of them, as a request's is read (``users/dependencies.py``); None
    for anything else: an account's, one that ended, and no sign-in at all."""
    from utk_curio.backend.app.users import repositories as users

    session = users.session_by_token(sign_in) if isinstance(sign_in, str) and sign_in else None
    user = users.user_by_id(session.user_id) if session is not None and not session.is_expired else None
    return user if copies_for(user) else None


def _sign_in() -> Optional[str]:
    """The token of the sign-in that names one visitor: the request's, or on
    a thread of its own, which holds no request, the one a request handed
    its run (:func:`serving`); None for neither, and in a block that serves a
    visitor by name alone, whatever sign-in its request sends
    (:func:`serving_visitor`). In a block that takes a guest's work over, that
    guest's (:func:`taking_over`)."""
    from flask import has_request_context

    from utk_curio.backend.app.users.dependencies import get_current_session

    if _TAKEN_OVER.get() is not None:
        return _TAKEN_OVER.get()
    if _VISITOR.get() is not None:
        return None
    if not has_request_context():
        return _SERVING.get()
    session = get_current_session()
    return session.token if session is not None else _SERVING.get()


def current_sign_in() -> Optional[str]:
    """The sign-in the visitor's request or run is made with
    (:func:`_sign_in`)."""
    return _sign_in()


def current_address() -> Optional[str]:
    """The address the visitor's request or run comes from: the request's
    own, or, on a thread of its own and in an agent's turn, whose request
    names none (``askers.as_asked``), the one the request that started it
    handed it (:func:`serving`). None for neither."""
    from flask import has_request_context, request

    own = request.remote_addr if has_request_context() else None
    return own or _ADDRESS.get()


@contextmanager
def serving(sign_in: Optional[str], address: Optional[str] = None):
    """The block serves the visitor signed in as *sign_in*, whose request came
    from *address*: on a thread of its own, which holds no request,
    :func:`_sign_in` answers the one, so the visitor's copies and datasets are
    theirs there as in their requests, and :func:`current_address` the other."""
    tokens = [(_SERVING, _SERVING.set(sign_in)), (_ADDRESS, _ADDRESS.set(address))]
    try:
        yield
    finally:
        for served, token in tokens:
            try:
                served.reset(token)
            except ValueError:  # closed on another thread, whose context it never set
                pass


#: The visitor a block serves by name alone, as :func:`visitor_of` names
#: them, with no sign-in (:func:`serving_visitor`).
_VISITOR: ContextVar[Optional[str]] = ContextVar("visitor_copies_visitor", default=None)


@contextmanager
def serving_visitor(visitor: Optional[str]):
    """The block serves the visitor :func:`visitor_of` names *visitor*, and
    no sign-in, not even its request's: a signed media link's request
    (``discovery/media_routes.py``), whose link names the visitor who asked
    for it and never their sign-in. What that visitor uploaded or downloaded
    lists there (:func:`lists_for`); nothing only a sign-in names does, such
    as their copies and new dataflows (:func:`is_own_copy`), and nothing is
    named after them there (:func:`visitor_of`). *visitor* None leaves the
    block as it would be without this."""
    token = _VISITOR.set(visitor)
    try:
        yield
    finally:
        _VISITOR.reset(token)


#: The sign-in of the hosted guest whose work the block copies into an account
#: (:func:`taking_over`).
_TAKEN_OVER: ContextVar[Optional[str]] = ContextVar("visitor_copies_taken_over", default=None)


@contextmanager
def taking_over(sign_in: str):
    """The block, in a request of an account's, reads what is the hosted
    guest's signed in as *sign_in* as that guest does: their copy's datasets,
    and the files their runs derived. Its caller has checked that the guest's
    own live sign-in was sent (``services.keep_guest_copy``)."""
    token = _TAKEN_OVER.set(sign_in)
    try:
        yield
    finally:
        _TAKEN_OVER.reset(token)


def carrying(target):
    """*target*, a thread's work, run for the visitor whose request starts
    it: the sign-in and the address are taken now, in that request, and
    served while *target* runs (:func:`serving`)."""
    sign_in, address = _sign_in(), current_address()

    def run(*args, **kwargs):
        with serving(sign_in, address):
            return target(*args, **kwargs)

    return run


def carried(events):
    """*events*, a generator a job drives on a thread of its own, run for
    the visitor whose request starts it, as :func:`carrying` runs a thread's
    work: the sign-in and the address are taken now and served while the job
    drives it."""
    sign_in, address = _sign_in(), current_address()

    def run():
        with serving(sign_in, address):
            yield from events

    return run()


def visitor_of(sign_in: Optional[str] = None) -> Optional[str]:
    """What the visitor signed in as *sign_in* (else the request's or the
    run's sign-in) is named in the account's store: the middle part of the
    name of each dataset they upload or download (``imported.<visitor>.x<id>``).
    A digest of the sign-in, never the sign-in itself. None with no sign-in."""
    sign_in = sign_in or _sign_in()
    if not sign_in:
        return None
    return "v" + uuid.uuid5(_NAMESPACE, f"{sign_in}:datasets").hex


def served_visitor(sign_in: Optional[str] = None) -> Optional[str]:
    """The visitor the request or the run serves, as :func:`visitor_of`
    names them: the one signed in as *sign_in*, else the request's or the
    run's sign-in, else the visitor a block serves by name alone
    (:func:`serving_visitor`). None for none of them."""
    sign_in = sign_in or _sign_in()
    return visitor_of(sign_in) if sign_in else _VISITOR.get()


def media_visitor(user_key: Optional[str]) -> Optional[str]:
    """The visitor whose own folder, in the media folder of the store
    *user_key*, holds the folders of the runs that derive files now
    (``media_dirs.derived_root``): in the shared guest account's, on a Curio
    started with ``--deploy``, the visitor the request or the run serves
    (:func:`served_visitor`). None for any other store, Curio's among them,
    where the steps of the dashboards of its own dataflows derive; without
    ``--deploy``, where the shared guest is the one local user; and for a
    run that serves no visitor, whose folder is the account's
    (``exec_collections.media_dir_for``)."""
    from utk_curio.backend import config

    if user_key != GUEST_KEY or config.CURIO_NO_AUTH:
        return None
    return served_visitor()


def reading_visitor(user_key: Optional[str]) -> Optional[str]:
    """The hosted guest whose own folder a read of a run's folder looks in
    first (``media._run_folder_candidates``): the one served now for the
    guests' store (:func:`media_visitor`), or, whatever store *user_key* the
    read is made for, the one a signed link names (:func:`serving_visitor`),
    as a link to what a dashboard of Curio's shows names the guest who asked."""
    return media_visitor(user_key) or _VISITOR.get()


def added_by(name: Optional[str]) -> Optional[str]:
    """The visitor who uploaded or downloaded the dataset *name*, an id or
    a folder name, as :func:`visitor_of` names them; None for a dataset no
    hosted guest added."""
    found = _ADDED_BY.match(str(name or ""))
    return found.group(1) if found else None


def copy_id(sign_in: str, project_id: str) -> str:
    """The id of the copy of the dataflow *project_id* that the visitor signed
    in as *sign_in* works on. It names the sign-in by a digest only."""
    return str(uuid.uuid5(_NAMESPACE, f"{sign_in}:{project_id}"))


def _has_copy(own: str) -> bool:
    try:
        return (storage.project_dir(GUEST_KEY, own) / storage.SPEC_FILE).is_file()
    except (OSError, ValueError):
        return False


def every_guest_opens(project) -> bool:
    """Whether *project*, a dataflow's row, is one every hosted guest opens as
    its own and none changes, each working on a copy of it: one of Curio's
    (``capabilities.is_curio``), or one the guests' own account owns, as a
    local user of this Curio left it before a start with ``--deploy``. Its
    owner is asked, never its id alone: another account's dataflow is not one,
    nor is a copy (:class:`Copy`) or a dataflow that is gone."""
    from utk_curio.backend.app.users.capabilities import is_curio, is_shared_guest

    if project is None or isinstance(project, Copy):
        return False
    return is_curio(project.owner) or is_shared_guest(project.owner)


def _dataflow(project_id: str):
    """The row of the dataflow *project_id*, or ``None``."""
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    return db.session.get(Project, project_id)


def copied_spec(project_id: str) -> Optional[dict]:
    """The dataflow *project_id* as it is now, for a hosted guest's copy of
    it: read in its owner's store, which is not the guests' for one of
    Curio's. ``None`` for one no guest may copy (:func:`every_guest_opens`),
    and with no spec."""
    from utk_curio.backend.app.projects.services import _owner_user_dir_key

    project = _dataflow(project_id)
    if not every_guest_opens(project):
        return None
    spec = dataflow_docs.read(_owner_user_dir_key(project), project_id)
    return spec if isinstance(spec, dict) else None


def _make(project_id: str, own: str) -> None:
    """Copy the dataflow *project_id*, as it is now and without its history,
    as *own*, once, in the guests' store, with the datasets of the shared
    catalog it lists, which a guest who changed it before opening it on a
    canvas has not there yet. One no guest may copy is not copied
    (:func:`every_guest_opens`): another account's, or a visitor's copy or new
    dataflow, which is that visitor's alone."""
    from utk_curio.backend.app.datasets.seed import ensure_dataflow_datasets_installed

    if project_id.startswith(NEW) or is_copy(project_id) or not every_guest_opens(_dataflow(project_id)):
        return
    with storage.spec_write_lock(GUEST_KEY, own):
        if _has_copy(own):
            return
        spec = copied_spec(project_id)
        if spec is None:
            return
        # Named a copy before it holds a spec, so one cut short is dropped too.
        (storage.project_dir(GUEST_KEY, own) / VISITOR_FILE).write_text(
            json.dumps({"copies": project_id}), encoding="utf-8",
        )
        copied = {key: value for key, value in spec.items() if key not in storage.HISTORY_KEYS}
        dataflow_docs.create(GUEST_KEY, own, copied, dataflow_docs.by_curio(GUEST_KEY, "copy"))
    # Once the spec lock is let go: an install takes locks of its own.
    ensure_dataflow_datasets_installed(GUEST_KEY, copied)


def for_request(user, project_id: str, *, make: bool = True, sign_in: Optional[str] = None) -> str:
    """The dataflow the request's agents work on: *project_id* itself, or,
    for a hosted guest, the guest's own copy of it, made now when *make* and
    there is none. A read that finds no copy reads *project_id*: the guest's
    agents have not written it. *sign_in* names the visitor, the request's
    sign-in when it is not given. A *project_id* that is that visitor's own
    copy already, as an agent's tool names it, or its own new dataflow, is
    that dataflow itself, never a copy of it. Another visitor's copy or new
    dataflow is not found (``NotFoundError``): it is never read, written or
    copied for this one. Another account's dataflow, which the guest opens by
    its link, is *project_id* itself: no copy of it is made."""
    if not copies_for(user):
        return project_id
    sign_in = sign_in or _sign_in()
    if not sign_in:
        return project_id
    if is_own_copy(sign_in, project_id):
        return project_id
    if is_copy(project_id):
        from utk_curio.backend.app.projects.repositories import NotFoundError

        raise NotFoundError(f"Project {project_id} not found")
    own = copy_id(sign_in, project_id)
    if not _has_copy(own):
        if not make:
            return project_id
        _make(project_id, own)
        if not _has_copy(own):
            return project_id
    return own


def canvas_spec(user, project_id: str) -> Optional[dict]:
    """The spec a hosted guest's canvas of *project_id* opens with, when the
    guest's agents have a copy of it: the copy as it is now, as the canvas
    reads a dataflow, without its history (:func:`spec_of`). ``None`` for
    anyone else, and for a guest whose agents never wrote it."""
    if not copies_for(user):
        return None
    sign_in = _sign_in()
    own = copy_id(sign_in, project_id) if sign_in else None
    if own is None or not _has_copy(own):
        return None
    return spec_of(own)


def spec_of(own: str) -> Optional[dict]:
    """*own*, a visitor's copy or new dataflow, as it is now, as a canvas or
    a dashboard reads a dataflow: without its history, with the packages its
    lockfile gives. ``None`` when it has no spec."""
    from utk_curio.backend.app.projects.services import _with_effective_packages

    spec = dataflow_docs.read(GUEST_KEY, own)
    if not isinstance(spec, dict):
        return None
    shown = {key: value for key, value in spec.items() if key not in storage.HISTORY_KEYS}
    return _with_effective_packages(shown, GUEST_KEY, own)


def dashboard_copy_id(project_id: str) -> Optional[str]:
    """The id the dashboard of *project_id* names for the visitor who asks: a
    hosted guest's own copy of a dataflow every guest opens, made or not yet
    (:func:`own_copy_id`), the one their canvas of it names. The page names it
    in every request once its data or its load answers with it (``copy_id``,
    ``src/utils/requestHeaders.ts``); the dashboard's viewer runs are that
    copy's dashboard's, made or not yet, and in a start of several backend
    processes they belong to the process that id names (``runs/viewer.py``).
    Nothing is made here. ``None`` for anyone else, as
    :func:`dashboard_copy` says, and for a guest's own new dataflow, whose
    page names its own id. A dashboard's routes need no sign-in, so the
    request's is read here, when it sends one."""
    from flask import has_request_context

    from utk_curio.backend.app.users.dependencies import get_current_user

    if not project_id or not has_request_context():
        return None
    user = get_current_user()
    if not copies_for(user):
        return None
    return own_copy_id(user, _dataflow(project_id))


def dashboard_copy(project_id: str) -> Optional[str]:
    """The copy the dashboard of *project_id* shows and runs for the visitor
    who asks: a hosted guest's own copy of a dataflow every guest opens, once
    they have one (:func:`dashboard_copy_id`, made). None is made here: a
    visitor who only looks makes none. ``None`` for anyone else: a guest with
    no copy, every other visitor of the dashboard's link, an account, and
    anyone on a Curio started without ``--deploy``."""
    own = dashboard_copy_id(project_id)
    return own if own is not None and _has_copy(own) else None


def dashboard_new(project_id: str) -> Optional["Copy"]:
    """The new dataflow *project_id* of the hosted guest who asks for its
    dashboard, read as a row (:func:`own_new`): that dashboard shows and runs
    it for them alone. ``None`` for anyone else, a visitor who sends no
    sign-in among them, and for any other dataflow. A dashboard's routes need
    no sign-in, so the request's is read here, when it sends one."""
    from flask import has_request_context

    from utk_curio.backend.app.users.dependencies import get_current_user

    if not project_id or not has_request_context():
        return None
    return own_new(get_current_user(), project_id)


def with_spec(detail, spec: dict):
    """The dataflow's *detail* as the copy's *spec* gives it: its spec, its
    scenarios and its name."""
    from utk_curio.backend.app.projects import scenarios

    named = (spec.get("dataflow") or {}).get("name") if isinstance(spec, dict) else None
    fields = {"spec": spec, "scenarios": scenarios.scenario_summaries(spec)}
    if isinstance(named, str) and named:
        fields["name"] = named
    return dataclasses.replace(detail, **fields)


def is_copy(project_id: Optional[str]) -> bool:
    """Whether *project_id* names a hosted guest's copy of a dataflow, or
    a hosted guest's own new dataflow: anything with a ``visitor.json``."""
    if not project_id:
        return False
    try:
        return (storage.project_dir(GUEST_KEY, project_id) / VISITOR_FILE).is_file()
    except (OSError, ValueError):
        return False


def _copied(own: Optional[str]) -> Optional[str]:
    """What the ``visitor.json`` of *own* names: the dataflow it copies, or
    ``new:<uuid>`` for a visitor's new dataflow. ``None`` with no such file."""
    if not own:
        return None
    try:
        copied = json.loads((storage.project_dir(GUEST_KEY, own) / VISITOR_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    source = copied.get("copies") if isinstance(copied, dict) else None
    return source if isinstance(source, str) and source else None


def copied_row(own: Optional[str]):
    """The row of the dataflow that *own*, a hosted guest's copy, copies, whose
    results the copy shows for each node the guest has not changed
    (``runs/kept.shown_entry``, ``runs/reopen.py``). ``None`` for anything that
    is no such copy: a dataflow, a guest's new one, and a copy of one that is
    gone or that not every guest opens any more."""
    source = _copied(own)
    row = None if source is None or source.startswith(NEW) else _dataflow(source)
    return row if every_guest_opens(row) else None


def is_new(project_id: Optional[str]) -> bool:
    """Whether *project_id* names a hosted guest's own new dataflow, made by
    File > New (:func:`new_dataflow`), not a copy of one."""
    source = _copied(project_id)
    return source is not None and source.startswith(NEW)


def a_visitors(dataflow_id: Optional[str], name: Optional[str] = None) -> bool:
    """Whether a dataset of the guest account's store is a hosted guest's
    own: made by a copy of theirs (*dataflow_id*, the dataflow that made it),
    or uploaded or downloaded by one (*name*, its id or folder)."""
    return added_by(name) is not None or is_copy(dataflow_id)


def lists_for(dataflow_id: Optional[str], sign_in: Optional[str] = None, *, name: Optional[str] = None) -> bool:
    """Whether a dataset of the guest account's store lists for the visitor
    signed in as *sign_in*, else the request's or the run's sign-in, else the
    visitor a block serves by name (:func:`serving_visitor`): one a hosted
    guest's copy made (*dataflow_id*, the dataflow that made it), and one
    they uploaded or downloaded (*name*, its id or folder), is that guest's
    alone; any other is every guest's."""
    if not a_visitors(dataflow_id, name):
        return True
    sign_in = sign_in or _sign_in()
    if is_copy(dataflow_id) and not is_own_copy(sign_in, dataflow_id):
        return False
    adder = added_by(name)
    return adder is None or adder == served_visitor(sign_in)


def is_own_copy(sign_in: Optional[str], own: str) -> bool:
    """Whether *own* is the copy the visitor signed in as *sign_in* works on,
    or its own new dataflow: what its ``visitor.json`` names, a dataflow it
    copies or ``new:<uuid>``, makes *own* with that sign-in (:func:`copy_id`).
    The one rule for both: no sign-in is kept anywhere."""
    if not sign_in or not own:
        return False
    source = _copied(own)
    return source is not None and copy_id(sign_in, source) == own


def rename(user, project_id: str, name: str) -> Optional[dict]:
    """Name the hosted guest's own copy of *project_id*, a dataflow every
    guest opens (:func:`every_guest_opens`), *name*: its ``dataflow.name``, the
    copy made now when there is none. The dataflow's row keeps its name, which
    every guest's gallery lists. The copy's spec as the guest's canvas opens
    it, or ``None`` for anyone else, and for another account's dataflow."""
    if not copies_for(user) or not every_guest_opens(_dataflow(project_id)):
        return None
    own = for_request(user, project_id, make=True)
    if own == project_id:
        return None
    with dataflow_docs.writing(GUEST_KEY, own, dataflow_docs.person(GUEST_KEY, "rename")) as spec:
        dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
        if isinstance(dataflow, dict):
            dataflow["name"] = name
    return canvas_spec(user, project_id)


def drop_all() -> int:
    """Drop every copy the hosted guests worked on, and every new dataflow
    they made, with the outputs their plays kept on it and the node outputs
    they added to it as datasets; how many. The files they uploaded and the
    datasets they downloaded go too, each with what Curio made from its
    files, once the account's folder is its own (``user_store.drop_uploads``),
    and so do the files their nodes derived and the visitors' lists of their
    new dataflows. The home backend does when it starts, once Curio's
    dataflows are back as shipped."""
    from utk_curio.backend.app.common.user_storage import user_key_segment, users_base
    from utk_curio.backend.app.runs import kept

    # Each names its guest, so one that cannot go now lists for that guest
    # alone until a later start drops it (:func:`lists_for`).
    try:
        from utk_curio.backend.app.datasets.repositories.user_store import drop_uploads

        left = drop_uploads(GUEST_KEY)
        if left:
            logger.warning("%d hosted guest uploads stay until a later start", len(left))
    except Exception:  # noqa: BLE001 - a start goes on; they go at the next one
        logger.warning("could not drop the hosted guests' uploads", exc_info=True)
    # Each guest's in a folder named after them, so one that cannot go now
    # is still read by that guest alone (``media_dirs.derived_root``).
    try:
        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        media_dirs.forget_visitors(GUEST_KEY)
    except Exception:  # noqa: BLE001 - a start goes on; they go at the next one
        logger.warning("could not drop the files the hosted guests' nodes derived", exc_info=True)
    # First, so a new dataflow that stays until the next start is listed in
    # no gallery meanwhile.
    try:
        with _lists_held(""):
            shutil.rmtree(_indexes(), ignore_errors=True)
    except (OSError, ValueError):
        logger.warning("could not drop the hosted guests' lists of their new dataflows", exc_info=True)
    try:
        projects = users_base() / user_key_segment(GUEST_KEY) / "projects"
    except (OSError, ValueError):
        return 0
    if not projects.is_dir():
        return 0
    copies = [folder.name for folder in projects.iterdir() if folder.is_dir() and (folder / VISITOR_FILE).is_file()]
    # Their datasets go first, while each copy still names them its own: a
    # copy one of whose datasets stays is kept for the next start, so that
    # dataset never lists for another guest (:func:`lists_for`).
    try:
        from utk_curio.backend.app.datasets.repositories.user_store import drop_dataflow_outputs

        staying = drop_dataflow_outputs(GUEST_KEY, copies)
    except Exception:  # noqa: BLE001 - the copies then stay, with their datasets, for the next start
        logger.warning("could not drop the datasets of %d hosted guest copies", len(copies), exc_info=True)
        staying = set(copies)
    if staying:
        logger.warning("%d hosted guest copies stay until the next start, with datasets that could not go", len(staying))
    dropped = []
    for own in copies:
        if own in staying:
            continue
        dataflow_docs.close(own)
        storage.delete_tree(GUEST_KEY, own)
        dropped.append(own)
    try:
        kept.forget_dataflows(dropped)
    except Exception:  # noqa: BLE001 - the copies go either way, and their kept outputs at the end of their days
        logger.warning("could not forget the outputs kept on %d hosted guest copies", len(dropped), exc_info=True)
    with _rooms_lock:
        _rooms.clear()
    return len(dropped)


# ---------------------------------------------------------------------------
# A copy's room: the guest's own edits on the canvas
# ---------------------------------------------------------------------------

#: The copies whose rooms a hosted guest's tab joined, made or not yet: each
#: copy's id and the dataflow it copies (:func:`room_for`).
_rooms: dict[str, str] = {}
_rooms_lock = threading.Lock()


@dataclasses.dataclass(frozen=True)
class Copy:
    """A hosted guest's copy of a dataflow, or its own new dataflow, read as
    the room reads a dataflow's row (``collaboration/events.py``): it has no
    row, so its owner is the account every hosted guest signs in to
    (:func:`guest_account`), whose store holds it, and its one member is the
    sign-in its id names (:func:`is_room_of`). Never the owner of the dataflow
    it copies: what is done for a copy's owner, a dashboard's runs of its code
    among it, is done for the guests, and never for Curio."""

    #: The copy's id (:func:`copy_id`).
    id: str
    #: The dataflow it copies, or ``new:<uuid>`` for a new dataflow.
    copies: str
    #: Its owner, the shared guest's account.
    user_id: int
    owner: object

    @property
    def new(self) -> bool:
        """Whether it is a visitor's own new dataflow, which copies none."""
        return self.copies.startswith(NEW)


def _source(own: str) -> Optional[str]:
    """The dataflow the copy *own* copies, or ``new:<uuid>`` for a new
    dataflow: its ``visitor.json`` says, or, for a copy not made yet, the
    room that opened it (:func:`room_for`)."""
    source = _copied(own)
    if source is not None:
        return source
    with _rooms_lock:
        return _rooms.get(own)


def guest_account():
    """The shared guest's account, which every hosted guest signs in to and
    which owns their copies and their new dataflows. Read, never made:
    ``None`` with none."""
    from utk_curio.backend.app.users.repositories import user_by_username
    from utk_curio.backend.config import CURIO_SHARED_GUEST_USERNAME

    user = user_by_username(CURIO_SHARED_GUEST_USERNAME)
    return user if user is not None and user.is_guest else None


def _row_of(own: str, source: str) -> Optional[Copy]:
    """The visitor's *own*, a copy of *source* or its new dataflow, owned by
    the guests' account, or ``None`` when there is no such account."""
    account = guest_account()
    return Copy(id=own, copies=source, user_id=account.id, owner=account) if account is not None else None


def as_row(own: str) -> Optional[Copy]:
    """The copy *own* as the room reads a dataflow's row (:class:`Copy`), or
    ``None`` when *own* is no copy a room or a request made, or the dataflow
    it copies is gone. A visitor's new dataflow is one only once it has its
    spec."""
    source = _source(own)
    if source is None:
        return None
    there = _has_copy(own) if source.startswith(NEW) else every_guest_opens(_dataflow(source))
    return _row_of(own, source) if there else None


def own_copy(user, project, *, make: bool = False, sign_in: Optional[str] = None) -> Optional[Copy]:
    """The own copy of *project*, a dataflow every guest opens, of the hosted
    guest signed in as *sign_in*, else the request's, read as a row is
    (:class:`Copy`): once the guest has one, or made now with *make*. ``None``
    for anyone else, for another account's dataflow, with no copy, and for one
    that could not be made."""
    own = own_copy_id(user, project, sign_in=sign_in)
    if own is None:
        return None
    if make and not _has_copy(own):
        _make(project.id, own)
    return _row_of(own, project.id) if _has_copy(own) else None


def worked_on(user, project, *, sign_in: Optional[str] = None) -> tuple[str, str]:
    """``(key, id)`` of the dataflow *user* works on when they open *project*,
    a dataflow's row, for a reader of its files: the hosted guest's own copy,
    once there is one (:func:`own_copy`), in the guests' store, else *project*
    itself, in its owner's."""
    from utk_curio.backend.app.projects.services import _owner_user_dir_key

    row = own_copy(user, project, sign_in=sign_in) or project
    return _owner_user_dir_key(row), row.id


def own_copy_id(user, project, *, sign_in: Optional[str] = None) -> Optional[str]:
    """The id of the own copy of *project*, a dataflow every guest opens
    (:func:`every_guest_opens`), of the hosted guest signed in as *sign_in*,
    else the request's: made or not yet (:func:`copy_id`), and nothing is made
    here. It is the id the guest's canvas of *project* names in its requests
    and its room's socket once its load answers with it
    (``projects/routes.py``, ``src/utils/requestHeaders.ts``), and its
    dashboard of *project* once its data or its load does
    (:func:`dashboard_copy_id`), and the room the guest's tab joins
    (:func:`room_for`): in a start of several backend
    processes the copy belongs to the process its own id names
    (``collaboration/owner_guard.py``), which keeps its room, its doc, its
    plays, its agents and its dashboard's viewer runs. ``None`` for anyone
    else, for another account's dataflow, for a copy itself, and with no
    sign-in."""
    if not copies_for(user) or not every_guest_opens(project):
        return None
    sign_in = sign_in or _sign_in()
    return copy_id(sign_in, project.id) if sign_in else None


def room_for(user, project, sign_in: Optional[str]) -> Optional[Copy]:
    """The copy whose room the tab of a hosted guest signed in as *sign_in*
    joins for *project*, a dataflow every guest opens: the guest's own copy
    of it (:func:`own_copy_id`), made or not yet. Nothing is written: the copy
    is made on the guest's first change (:func:`make`). ``None`` for anyone
    else, for another account's dataflow, and for a copy itself."""
    own = own_copy_id(user, project, sign_in=sign_in) if sign_in else None
    if own is None:
        return None
    with _rooms_lock:
        _rooms[own] = project.id
    return _row_of(own, project.id)


def is_room_of(sign_in: Optional[str], project) -> bool:
    """Whether *project* is the copy the visitor signed in as *sign_in*
    edits: a :class:`Copy` whose id that sign-in and the dataflow it copies
    make. Another guest's copy is not, nor any dataflow's row."""
    return isinstance(project, Copy) and bool(sign_in) and copy_id(sign_in, project.copies) == project.id


def make(own: str) -> bool:
    """Make the copy *own*, whose room a guest's tab joined, on the guest's
    first change there: the dataflow it copies as it is now, without its
    history. The doc the room opened for it becomes the copy's
    (``dataflow_docs.create``), so its tabs sync on. Whether it is made."""
    source = _source(own)
    if source is None:
        return False
    _make(source, own)
    return _has_copy(own)


def own_copy_source(user, project_id: str) -> Optional[str]:
    """The dataflow *project_id* copies, when *project_id* is the copy the
    request's visitor works on (a hosted guest's own, by its sign-in): an
    agent's tool names the copy by its id. For the visitor's own new
    dataflow, ``new:<uuid>``. ``None`` for anything else."""
    if not copies_for(user):
        return None
    sign_in = _sign_in()
    if not is_own_copy(sign_in, project_id):
        return None
    return _source(project_id)


# ---------------------------------------------------------------------------
# A visitor's own new dataflow: File > New
# ---------------------------------------------------------------------------

#: What a new dataflow whose spec names it nothing is called.
UNNAMED = "Untitled dataflow"


def _indexes() -> Path:
    """The folder of the visitors' lists of the new dataflows each made,
    beside the guest account's dataflows."""
    from utk_curio.backend.app.common.user_storage import user_key_segment, users_base

    return users_base() / user_key_segment(GUEST_KEY) / _INDEXES


def _index(sign_in: str) -> Path:
    """The list of the new dataflows the visitor signed in as *sign_in* made,
    named by a digest of the sign-in, never the sign-in itself."""
    return _indexes() / f"{uuid.uuid5(_NAMESPACE, f'{sign_in}:dataflows').hex}.json"


@contextmanager
def _lists_held(key: str):
    """Hold the visitors' lists across threads and backend processes. Every
    write of a list and the drop of them all share one lock file, beside the
    lists' folder; *key*, the list a write changes, keys the thread lock."""
    from utk_curio.backend.app.common.file_locks import exclusive_lock

    folder = _indexes().parent
    folder.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(folder / _LISTS_LOCK, namespace="visitor-lists", key=key):
        yield


def _listed(sign_in: str) -> list[str]:
    """The ids the visitor's list holds, oldest first."""
    try:
        held = json.loads(_index(sign_in).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ids = held.get("dataflows") if isinstance(held, dict) else None
    return [own for own in ids if isinstance(own, str)] if isinstance(ids, list) else []


def _list(sign_in: str, own: str) -> None:
    """Add *own* to the visitor's list, written whole, so a reader never
    sees half of it, and under the lists' lock, so a write of the list in
    another thread or process keeps its own id too."""
    path = _index(sign_in)
    with _lists_held(path.name):
        listed = _listed(sign_in)
        if own in listed:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(json.dumps({"dataflows": [*listed, own]}), encoding="utf-8")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def new_dataflow(user, spec: dict, *, sign_in: Optional[str] = None) -> Optional[str]:
    """Make a new dataflow of the hosted guest signed in as *sign_in*, else
    the request's, from *spec*, as a create makes a dataflow
    (``dataflow_docs.create``), and list it for that guest
    (:func:`new_dataflows`); its id. The id is made from the sign-in and
    ``new:<uuid>`` (:func:`copy_id`), which its ``visitor.json`` holds,
    written before the spec: so it goes when the server starts
    (:func:`drop_all`), as the copies do, and no start reads it as one of
    the account's dataflows. ``None`` for anyone else, and with no sign-in."""
    if not copies_for(user):
        return None
    sign_in = sign_in or _sign_in()
    if not sign_in:
        return None
    made = f"{NEW}{uuid.uuid4()}"
    own = copy_id(sign_in, made)
    with storage.spec_write_lock(GUEST_KEY, own):
        folder = storage.project_dir(GUEST_KEY, own)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / VISITOR_FILE).write_text(json.dumps({"copies": made}), encoding="utf-8")
        dataflow_docs.create(GUEST_KEY, own, spec, dataflow_docs.person(GUEST_KEY, "create"))
    _list(sign_in, own)
    return own


def new_dataflows(user, *, sign_in: Optional[str] = None) -> list[str]:
    """The new dataflows the hosted guest signed in as *sign_in*, else the
    request's, made and still has, newest first. None for anyone else."""
    if not copies_for(user):
        return []
    sign_in = sign_in or _sign_in()
    if not sign_in:
        return []
    return [own for own in reversed(_listed(sign_in)) if is_own_copy(sign_in, own) and _has_copy(own)]


def own_new(user, project_id: Optional[str], *, sign_in: Optional[str] = None) -> Optional[Copy]:
    """The new dataflow *project_id* of the hosted guest signed in as
    *sign_in*, else the request's or the run's, read as the room reads a
    dataflow's row (:class:`Copy`). ``None`` for another visitor's, for a
    copy of a dataflow, for anyone but a hosted guest, and for anything
    else: a route that finds no row and no ``own_new`` says not found."""
    if not project_id or not copies_for(user):
        return None
    sign_in = sign_in or _sign_in()
    if not is_new(project_id) or not is_own_copy(sign_in, project_id):
        return None
    return as_row(project_id)


@dataclasses.dataclass(frozen=True)
class NewDataflow:
    """A visitor's new dataflow, read as a dataflow's row is
    (``projects.models.Project``) by what lists it, opens it and answers its
    create: named and described by its spec, made when its ``visitor.json``
    was written, never opened by a row."""

    id: str
    user_id: int
    owner: object
    name: str
    slug: str
    description: Optional[str]
    created_at: Optional[datetime]
    folder_path: str
    thumbnail_accent: str = "peach"
    spec_revision: int = 0
    last_opened_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


def new_row(row: Copy, spec: Optional[dict]) -> NewDataflow:
    """*row*, a visitor's new dataflow (:func:`own_new`), as a dataflow's row
    reads, by its spec as it is now, *spec*."""
    from utk_curio.backend.app.projects.schemas import _slugify

    dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
    dataflow = dataflow if isinstance(dataflow, dict) else {}
    named = dataflow.get("name")
    name = named.strip() if isinstance(named, str) and named.strip() else UNNAMED
    described = dataflow.get("description")
    folder = storage.project_dir(GUEST_KEY, row.id)
    try:
        made = datetime.fromtimestamp((folder / VISITOR_FILE).stat().st_mtime, tz=timezone.utc)
    except OSError:
        made = None
    return NewDataflow(
        id=row.id, user_id=row.user_id, owner=row.owner, name=name, slug=_slugify(name),
        description=described if isinstance(described, str) and described else None,
        created_at=made, folder_path=str(folder),
    )


def copy_name(user, project_id: str, *, sign_in: Optional[str] = None) -> Optional[str]:
    """The name the hosted guest signed in as *sign_in*, else the request's,
    gave its own copy of *project_id*, a dataflow every guest opens: its
    ``dataflow.name``. ``None`` with no copy, or one with no name."""
    if not copies_for(user):
        return None
    sign_in = sign_in or _sign_in()
    if not sign_in:
        return None
    own = copy_id(sign_in, project_id)
    if not _has_copy(own):
        return None
    spec = dataflow_docs.read(GUEST_KEY, own)
    named = (spec.get("dataflow") or {}).get("name") if isinstance(spec, dict) else None
    return named if isinstance(named, str) and named.strip() else None
