"""Kept outputs: what a run's steps make, kept under a key of what made them.

A dashboard viewer's runs (``runs/viewer.py``) keep each step's output, so a
visitor who opens the page or picks values someone ran before gets the outputs
at once, and a request for a run already going joins it. So do the runs of a
saved dataflow by its owner and by the editors the owner invited, a play or a
run on the server (``execution/node_exec.py``). A dataflow has one set of
results, whoever ran them: whoever opens the dataflow by its link reads them
(:func:`dataflow_entry`), and the runs of the owner and of every editor reuse
them. Each output is kept for :data:`KEPT_DAYS` after it was made, under a key
of what made it (:func:`step_key`); past that time it goes, and the next run
that needs it makes it again. The last result of each node, the owner's or an
editor's, stays past it while the dataflow has the node (:func:`_lasting`). An
output kept replaces what earlier runs of the same maker kept of the same node
under the same key for the same readers (:func:`keep`), which still serve every
read they served for :data:`REPLACED_HOURS` and go at the first sweep after: a
step someone runs again with the same code on the same input artifacts keeps
one copy of what their runs made, files and all.

A step whose key holds an output it may read answers with it and runs
nothing (:func:`kept_reply`): a dashboard viewer's step, whoever made the
output, and a step of the runs of the owner, of an editor or of whoever only
has the dataflow's link, the node a Play is of among them, with what the
owner's or any editor's runs kept of its node (:func:`kept_output`'s
``node_id``), unless its run is asked to compute it again (Shift+click). A
reused output keeps its artifact names, so
the step below it keys the same and is reused too: a Run All repeated with
nothing changed runs nothing and keeps nothing new. A step whose inputs ran
again reads new artifacts, so its key is new and its output kept beside the
last one's. Each dataflow
keeps at most :data:`MAX_KEPT_BYTES` of what its viewers made, the files
their steps derived counted in; past it the least recently used go. No budget
bounds what the owner's and the editors' runs made (``made_by``): the open
canvases show it. An output goes with its artifacts: the sandbox
forgets the session that made them (``common/kept_sessions.py``). The files a
run derived, in its own folder (``media_dirs.derived_root``), go once no kept
output names the folder (its run's, or a later step's that read it and so may
hand its rows on: ``media_folders``) and no saved output of the account
records it (``datasets/install/media_records.py``): :func:`forget_kept_media`.
The sweep runs every :data:`PRUNE_INTERVAL_HOURS` (:func:`start_prune_scheduler`),
at the end of each run, and at the first start after a restart. Every
:data:`PRUNE_INTERVAL_HOURS` it also removes a run's folder that nothing names
and nothing has written in for :data:`KEPT_DAYS` (:func:`sweep_kept_media`),
and the thumbnails of the folders that are gone.

An output built on what one tab's browser sent is kept for that tab alone
(``private_to``, the digest of its run's token), for :data:`TAB_OWN_HOURS`.
One a person's saved keys made, or one made from it, is that person's alone,
the owner's (:data:`OWNER_ONLY`) or an editor's (:func:`account_private`), for
its full days.

What the runs of the owner and of the editors made is in the owner's account, a
folder for each output (``sandbox/util/results.py``), but an editor's own, which
is in his (``node_exec._kept_run``). What a viewer's made is in the sandbox's
store, which no account owns.

A copy of a dataflow starts with an entry of its own for each result the
original shows whoever copies it (``reopen.copy_results``, :func:`keep_copies`),
under the key its own runs look up, and with a folder of its own of what each
holds, in the copier's account (:func:`copy_sessions`), as it has the files
their rows name: either dataflow goes without the other. A hosted guest's own
copy of a dataflow every guest opens (``projects/visitor_copies.py``) starts
with none: it shows the original's where they are (:func:`shown_entry`), so
they do not go with what the guest's runs keep on it.

The same sweep empties the sandbox's store of what it made more than
:data:`KEPT_DAYS` ago that no kept output holds (:func:`sweep_store`), so the
shared data directory holds at most that many days of results, and each node's
last, and removes the map tiles the runs fetched that long ago
(:func:`sweep_tiles_quietly`).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import secrets
import threading
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import event
from sqlalchemy.orm import aliased, object_session

from utk_curio.backend.app.execution.sandbox_client import sandbox_request
from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
from utk_curio.backend.app.runs.service import RunError
from utk_curio.backend.extensions import commit_with_retry, db

log = logging.getLogger(__name__)

#: How long a kept output serves the runs that need it, from when it was made;
#: then it goes, unless it is its node's last result (:func:`_lasting`), and the
#: next run that needs it makes it again.
KEPT_DAYS = 7
#: How often the kept outputs past their time are swept, with no run to sweep them.
PRUNE_INTERVAL_HOURS = 6
#: How long an output built on what one tab's browser sent serves that tab.
TAB_OWN_HOURS = 1
#: How long an output a later run of its step replaced (:func:`keep`) still
#: serves the pages and runs that read it, a canvas or a dashboard open on it
#: or a run whose next step reads it; the first sweep after that drops it.
REPLACED_HOURS = 1
#: The most one dataflow keeps of what its dashboard's viewers made; past it
#: the least recently used go.
MAX_KEPT_BYTES = 2 * 1024 ** 3
#: Who made a kept output: the dataflow's owner, or a viewer of its dashboard.
#: One an editor the owner invited made names his account (:func:`account_private`).
MADE_BY_OWNER = "owner"
MADE_BY_VIEWER = "viewer"
#: Who made one that came with the dataflow, itself a copy of another
#: (:func:`keep_copies`): whoever copied it, its owner, or anyone else.
MADE_BY_COPIER = "copier"
MADE_BY_COPY = "copy"
#: The ``private_to`` of an output the owner's keys made, or one made from
#: such an output: never a digest, so no run token, and so no viewer, reads
#: or reuses it.
OWNER_ONLY = "owner"
#: What marks what made an output (:func:`made_from`) when it rests on an input
#: known by its name alone.
BY_NAME = "?"
#: The backend's deadline for asking the sandbox about sessions.
SANDBOX_SESSIONS_TIMEOUT = 30
#: The backend's deadline for a copy of results, which copies the bytes of each
#: file where the accounts are on another disk than the store.
SESSIONS_COPY_TIMEOUT = 300
#: The most sessions one call to the sandbox names (its ``MAX_SESSIONS_PER_CALL``).
SESSIONS_PER_CALL = 500
#: The backend's deadline for a sweep of the sandbox's store, which reads every row.
STORE_SWEEP_TIMEOUT = 300


def digest(token: str) -> str:
    """The digest a run token is kept as (``private_to``)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def account_private(user_id) -> str:
    """The account *user_id*, an editor the owner invited, as a kept output
    names it: the ``made_by`` of what his runs kept, and the ``private_to`` of
    what his saved keys made, which is his alone. Never a digest (64 hex
    digits) or :data:`OWNER_ONLY`, so no run token and no owner reads that."""
    return f"account:{user_id}"


def reader_of(user, project) -> Optional[str]:
    """The ``private_to`` of the outputs of *project* that *user* alone reads,
    beside those whoever opens the dataflow does: what their saved keys made,
    the owner's (:data:`OWNER_ONLY`) or an editor's (:func:`account_private`).
    None for no one signed in."""
    if user is None:
        return None
    return OWNER_ONLY if project.user_id == user.id else account_private(user.id)


def canonical(value) -> str:
    """*value* as the one JSON text a key hashes."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


# ---------------------------------------------------------------------------
# Step keys
# ---------------------------------------------------------------------------

def _package_folders(user_key: str) -> list:
    """The folder of each package of *user_key*'s store, by name."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    try:
        root = user_packages_dir(user_key)
        return sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    except OSError:
        return []


def _package_file(folder, *names: str) -> bytes:
    """The first of *names* the package in *folder* has, or nothing. Its
    ``integrity.json``, else its manifest, says a file of it changed."""
    for name in names:
        path = folder / name
        if path.is_file():
            return path.read_bytes()
    return b""


def packages_fingerprint(user_key: str) -> str:
    """A digest of the owner's package store: each package's folder and its
    ``integrity.json`` (else its manifest). Installing, removing or upgrading
    any package, a model package included, changes it."""
    found = hashlib.sha256()
    for folder in _package_folders(user_key):
        found.update(folder.name.encode("utf-8") + b"\0" + _package_file(folder, "integrity.json", "manifest.json"))
    return found.hexdigest()


def packages_named(text: str, *user_keys: Optional[str]) -> dict:
    """``{folder: digest}`` of the packages *text*, a step's type and its
    code, names, its own and those of the models it runs, and of the packages
    each of those depends on in turn (``dependencies.packages``), whose
    functions its code may call too: each in the first store of *user_keys*
    that holds it. The built-in one, which comes with Curio, is left out."""
    from utk_curio.backend.app.packages.domain.package_id import BUILTIN_PACKAGE_ID

    folders: dict = {}
    for user_key in dict.fromkeys(key for key in user_keys if key):
        for folder in _package_folders(user_key):
            folders.setdefault(folder.name, folder)
    named: dict = {}
    texts = [text]
    for text in texts:
        for name, folder in folders.items():
            package_id = name.partition("@")[0]
            if name not in named and package_id != BUILTIN_PACKAGE_ID and package_id in text:
                named[name] = hashlib.sha256(_package_file(folder, "integrity.json", "manifest.json")).hexdigest()
                try:
                    texts.append(" ".join(json.loads(_package_file(folder, "manifest.json"))["dependencies"]["packages"]))
                except (ValueError, KeyError, TypeError):
                    # A manifest that names none.
                    continue
    return named


def own_packages(text: str, runner_key: str, owners) -> dict:
    """``{folder: digest}`` of the packages that a step naming *text*, its type
    and its code (:func:`packages_named`), takes from the store of the editor
    whose run it is (*runner_key*): those the dataflow does not use (*owners*,
    ``node_exec.owners_packages_for``, None for the owner's own run) and that
    are no copy of what the owner has."""
    if owners is None:
        return {}
    hers = packages_named(text, owners.store_key)
    return {
        name: made for name, made in packages_named(text, runner_key).items()
        if not owners.uses(name) and hers.get(name) != made
    }


def packages_key(owners: str, own: Optional[dict] = None) -> str:
    """The packages a step's key holds: the dataflow owner's store (*owners*,
    its :func:`packages_fingerprint`), whoever's run it is, so what one of
    them ran the others reuse; and those an editor's step takes from his own
    (*own*, :func:`own_packages`), when there are any."""
    return owners if not own else hashlib.sha256(canonical([owners, own]).encode("utf-8")).hexdigest()


def _file_identity(path: str) -> list:
    """What says a dataset file changed: its size and time, or, for a folder,
    each file's under it (at most a few hundred)."""
    try:
        if os.path.isdir(path):
            found = []
            for folder, _dirs, files in os.walk(path):
                for name in sorted(files):
                    stat = os.stat(os.path.join(folder, name))
                    found.append([os.path.relpath(os.path.join(folder, name), path), stat.st_size, stat.st_mtime_ns])
                    if len(found) >= 500:
                        return sorted(found)
            return sorted(found)
        stat = os.stat(path)
        return [stat.st_size, stat.st_mtime_ns]
    except OSError:
        return ["missing"]


def datasets_read(
    code: str, project_id: str, user, *, paths: Optional[dict] = None, seen: Optional[dict] = None,
    runs: Optional[dict] = None,
) -> dict:
    """``{dataset id: identity}`` of the datasets *code* reads: re-importing a
    dataset under the same id changes its identity, and so does a download of
    a collection's files (:func:`_downloaded`), whose rows then name them.
    *paths* are those a run resolved (``node_exec.resolve_dataset_paths``),
    which its output is kept by. Without them, as a lookup asks, each is
    *user*'s, or that of the member of the dataflow who has it
    (``node_exec.resolve_members_datasets``).

    A folder or a file outside Curio that *code* names is beside them, by its
    path: *seen* is what a look found there (``named_paths.look``), made here
    without it. One no look could read is the same as no other, so a result
    made from it is always out of date. *runs* is what the servers have of the
    runs *code* loads (``run_servers.seen``), or had when the run asked them
    (``run_servers.Brought``)."""
    from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.execution import named_paths, node_exec

    if paths is None:
        ids = dataset_ids_in_code(code, limit=node_exec.MAX_EXEC_DATASET_IDS)
        # A file a pip install leaves out downloads as it resolves, before
        # the step's lookup knows whether it runs: the node that shows its
        # progress is told when that is over (``left_out_files.downloading``).
        with left_out_files.downloading():
            paths = node_exec.resolve_members_datasets(ids, project_id, user, {})
    if seen is None:
        with left_out_files.downloading():
            seen = named_paths.look(named_paths.in_code(code))
    owner = owner_key(project_id) if project_id and paths else None
    return {
        **{
            dataset_id: [*_file_identity(str(path)), *_downloaded(dataset_id, owner)]
            for dataset_id, path in sorted(paths.items())
        },
        **{path: found if isinstance(found, list) else secrets.token_hex(16) for path, found in seen.items()},
        **(runs or {}),
    }


def _downloaded(dataset_id: str, user_key: Optional[str]) -> list:
    """How many files of the collection *dataset_id* the media folder of
    *user_key* holds, and their bytes: the dataflow's owner's
    (``cache_collection.cached_for``), as the rest of
    a step's key, so whoever runs it looks up one key. Empty for none, as for
    any other dataset."""
    from utk_curio.backend.app.discovery.application import cache_collection

    count = 0
    if user_key:
        with contextlib.suppress(cache_collection.FolderBeingHandedOver):
            count, size = cache_collection.cached_count(cache_collection.cached_for(user_key), dataset_id)
    return [count, size] if count else []


def input_identity(raw) -> dict:
    """What a step's key holds of its input: the names it reads and its data
    type, as the run reads them (``node_exec.parse_input_ref``), whichever
    shape the input came in. A play sends the canvas's reference, a run on
    the server the engine's; the same input keys the same. A node's several
    inputs are keyed by each one's name in its place, and the inputs gathered
    on one circle by the list of theirs (``node_exec.element_names``), so
    [x, y, x] and [x, y, y] key apart, and so do [[x, y], z] and [x, [y, z]],
    while its run is granted each name once (``node_exec.input_names``). What is
    read by a Data Pool's tabs says so, in the names too: a result made of the
    pool's inputs, before nodes went by the tabs, is none of it. Inputs of one
    table each are the tabs, and key as they do for any node
    (``workflow_spec.as_tabs``)."""
    from utk_curio.backend.app.execution import node_exec

    ref = node_exec.parse_input_ref(raw)
    path = ref["path"]
    if not isinstance(path, str):
        path = node_exec.element_names(ref)
    elif ref["dataType"] in node_exec.OF_A_POOL:
        path = [ref["dataType"], path]
    return {"path": path, "dataType": ref["dataType"]}


def holds_inline(raw) -> bool:
    """Whether *raw*, a step's input, is an ``outputs`` input that holds a
    value of its own rather than naming a stored output: an element, or one
    of the inputs gathered on a circle, that is no reference
    (``stored_inputs.is_ref``), such as a layer a Data Pool hands on that a
    node made in the browser, or a ``data`` that is no list. A step's key
    holds only the names its input reads (:func:`input_identity`), so no
    output of a run of such an input is kept, and none is reused for it."""
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.sandbox.util.stored_inputs import is_ref, leaves, request_list

    ref = node_exec.parse_input_ref(raw)
    if ref["dataType"] != "outputs":
        return False
    return not isinstance(ref["path"], list) or not all(map(is_ref, leaves(request_list(ref["path"]))))


def step_key(*, packages: str, node_type: str, engine: str, code: str, input_ref, input_slots, datasets) -> str:
    """The key a step's output is kept under: everything that made it. Its
    code as sent, the values written in; its inputs, which are saved outputs
    or other kept outputs, each its own artifact; the owner's packages; the
    datasets its code reads; and Curio's version, whose helpers it calls.
    Its type is keyed in its one canonical spelling: a play posts it with its
    version, and a saved dataflow may hold it without one."""
    from utk_curio import __version__
    from utk_curio.backend.app.packages.service import canonical_template_id

    return hashlib.sha256(canonical({
        "curio": __version__,
        "packages": packages,
        "type": canonical_template_id(node_type),
        "engine": engine,
        "code": code,
        "input": input_ref,
        "slots": list(input_slots or ()),
        "datasets": datasets,
    }).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class StepCall:
    """What a run of one step sends the sandbox: its code, the engine that
    runs it, its input and its wired circles."""

    code: str
    engine: str
    input: object
    slots: Optional[tuple]


def step_call(plan, step, code: str, input_ref) -> StepCall:
    """What a run of *step* sends, given its *code* as the engine sends it
    (``run_engine.sent_code``) and its *input_ref*. An Autark node whose
    document only loads data runs as the JavaScript it compiles to, as the
    browser's run of it does (``autkLayerMaterialize.ts``): on no input, or,
    when its data section reads tables of its input (``step.autk_input``), on
    its input with no circles named, so the sandbox gives each input under its
    place among the node's inputs, the name the node reads it by. Its input is
    then part of the key its output is kept under. A step only a browser runs
    is :func:`browser_call`."""
    slots = tuple(plan.spec.input_slots(step.node_id)) or None
    if step.autk_data:
        from utk_curio.common.autk_data_compiler import compile_data_spec

        return StepCall(compile_data_spec(code), "javascript", input_ref if step.autk_input else None, None)
    if step.role == "browser":
        return browser_call(code, input_ref, slots)
    return StepCall(code, step.engine, input_ref, slots)


def browser_call(document: str, input_ref, slots: Optional[tuple]) -> StepCall:
    """What a browser runs of an Autark node on its GPU: its *document*, as
    what it says rather than how it is laid out, its input and its wired
    circles. Nothing is kept under its key, since a run of it stores what the
    browser made (``node_exec.NodeRun.result_of``): it tells what made that
    (:func:`made_from`)."""
    try:
        document = canonical(json.loads(document))
    except ValueError:
        # No JSON: told by its text.
        pass
    return StepCall(document, "browser", input_ref, slots)


def call_key(call: StepCall, *, packages: str, node_type: str, datasets: dict) -> str:
    """The key the output of *call* is kept under (:func:`step_key`), with
    *datasets* the identities of the datasets its code reads
    (:func:`datasets_read`)."""
    return step_key(
        packages=packages, node_type=node_type, engine=call.engine, code=call.code,
        input_ref=input_identity(call.input), input_slots=call.slots, datasets=datasets,
    )


def made_from(call: StepCall, *, packages: dict, node_type: str, datasets: dict, made: Optional[dict] = None) -> str:
    """What makes the output of *call*, the same for every run that changes
    nothing: half says the step, half its inputs. The step is what its key
    holds of it (:func:`call_key`), but of the packages those *call* names
    alone (*packages*, :func:`packages_named`), and not Curio's version. Each
    input is told by what made it, *made*'s ``{name: made_from}``, in its place
    (:func:`input_identity`), since every run names its output anew. One *made*
    does not know, such as a saved output that outlived its kept run, stands
    by its name (:data:`BY_NAME`)."""
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.packages.service import canonical_template_id

    read, known = input_identity(call.input)["path"], made or {}

    def told(names) -> list:
        return [told(name) if isinstance(name, list) else known.get(name) or name for name in names]

    step, inputs = (hashlib.sha256(canonical(part).encode("utf-8")).hexdigest() for part in (
        [canonical_template_id(node_type), call.engine, call.code, list(call.slots or ()), datasets, packages],
        told(read if isinstance(read, list) else [read] if read else []),
    ))
    names = node_exec.input_names(node_exec.parse_input_ref(call.input))
    by_name = any(BY_NAME in (known.get(name) or BY_NAME) for name in names)
    return (step[:32] + (BY_NAME if by_name else "") + inputs)[:64]


def changed(before: Optional[str], now: Optional[str]) -> bool:
    """Whether *before*, what made an output, and *now*, what a run of its
    step would make it from (:func:`made_from`), say that something changed:
    the step, or an input, unless one stands by its name, which every run
    changes."""
    if not before or not now:
        return False
    return before[:32] != now[:32] or (before != now and BY_NAME not in before + now)


# ---------------------------------------------------------------------------
# The sessions that tag what a kept run makes
# ---------------------------------------------------------------------------

def _sandbox_sessions(path: str, session_ids: list) -> list:
    """POST *session_ids* to the sandbox's ``/artifact-sessions/<path>``, a
    batch at a time; the answer of each batch."""
    answers = []
    for start in range(0, len(session_ids), SESSIONS_PER_CALL):
        response = sandbox_request(
            "post", f"/artifact-sessions/{path}",
            label=f"/artifact-sessions/{path}", timeout=SANDBOX_SESSIONS_TIMEOUT,
            data=json.dumps({"sessionIds": session_ids[start:start + SESSIONS_PER_CALL]}),
            headers={"Content-Type": "application/json"},
        )
        try:
            answers.append(response.json() or {})
        except ValueError:
            answers.append({})
    return answers


def describe_session(session_id: str) -> dict:
    """``{"bytes", "ids"}``: what the session made, as the sandbox counts it."""
    for answer in _sandbox_sessions("describe", [session_id]):
        described = (answer.get("sessions") or {}).get(session_id)
        if isinstance(described, dict):
            return described
    return {}


def forget_sessions(session_ids) -> None:
    """Ask the sandbox to delete what the sessions made. Best effort: an
    unreachable sandbox leaves the artifacts, never a refused request."""
    session_ids = [s for s in session_ids if s]
    if not session_ids:
        return
    try:
        _sandbox_sessions("forget", session_ids)
    except Exception:  # noqa: BLE001 - the rows go either way
        log.warning("could not forget %d kept sessions in the sandbox", len(session_ids))


# ---------------------------------------------------------------------------
# Keeping and reading
# ---------------------------------------------------------------------------

def _alive(now):
    """The kept outputs still within their time, whether or not a sweep has
    run since: a shared one, and every one the owner's or an editor's runs
    made, for :data:`KEPT_DAYS` after it was made; a tab's own for
    :data:`TAB_OWN_HOURS`."""
    return db.or_(
        db.and_(
            db.or_(KeptStepOutput.private_to.is_(None), KeptStepOutput.made_by != MADE_BY_VIEWER),
            KeptStepOutput.created_at >= now - timedelta(days=KEPT_DAYS),
        ),
        KeptStepOutput.created_at >= now - timedelta(hours=TAB_OWN_HOURS),
    )


def _lasting(now):
    """The kept outputs that are not to go yet: those within their time
    (:func:`_alive`), and each node's last result, the one the runs of the
    owner or of an editor made or reused last (``used_at``), while the
    dataflow is there. One that is its reader's alone takes the place of his
    own and of no shared one, which the others still read. One whose place a
    later result took lasts :data:`REPLACED_HOURS` more, for the pages and
    runs that read it."""
    later = aliased(KeptStepOutput)
    followed = db.exists().where(
        later.project_id == KeptStepOutput.project_id, later.node_id == KeptStepOutput.node_id,
        later.made_by != MADE_BY_VIEWER,
        db.or_(later.private_to.is_(None), later.private_to == KeptStepOutput.private_to),
        later.used_at > KeptStepOutput.used_at, later.used_at <= now - timedelta(hours=REPLACED_HOURS),
    )
    return db.or_(
        _alive(now),
        db.and_(KeptStepOutput.made_by != MADE_BY_VIEWER, KeptStepOutput.project.has(), db.not_(followed)),
    )


def _members(member: Optional[str] = None):
    """The outputs the runs of the owner and of the editors kept that *member*
    (:func:`reader_of`) reads: the shared ones, as whoever opens the dataflow,
    and those that are the member's alone."""
    readable = KeptStepOutput.private_to.is_(None)
    if member is not None:
        readable = db.or_(readable, KeptStepOutput.private_to == member)
    return db.and_(KeptStepOutput.made_by != MADE_BY_VIEWER, readable)


def _newest_holding(query, name: str) -> Optional[KeptStepOutput]:
    """The newest live entry of *query* that holds the artifact *name*, or
    None."""
    now = naive_utc_now()
    for entry in (
        query.filter(db.or_(
            KeptStepOutput.output_path == name,
            KeptStepOutput.artifact_ids.contains(json.dumps(name)),
        ))
        .filter(_lasting(now))
        .order_by(KeptStepOutput.created_at.desc())
        .all()
    ):
        if name == entry.output_path or name in json.loads(entry.artifact_ids or "[]"):
            return entry
    return None


def dataflow_entry(project_id: str, name: str, member: Optional[str] = None) -> Optional[KeptStepOutput]:
    """The live output that holds the artifact *name*, the newest, among
    those the runs of the owner and of the editors kept on *project_id* and
    *member* reads (:func:`_members`), or None: whoever opens the dataflow
    reads one through its routes, and as the input of their next run."""
    if not name:
        return None
    return _newest_holding(KeptStepOutput.query.filter(KeptStepOutput.project_id == project_id, _members(member)), name)


def copied_dataflow(project_id: Optional[str]):
    """The row of the dataflow whose results *project_id*, a hosted guest's
    copy of it, shows in place for each node the guest has not changed
    (``visitor_copies.copied_row``), as whoever opens that one reads them:
    none that is its owner's alone. None for any other dataflow, whose results
    are all its own."""
    from utk_curio.backend.app.projects import visitor_copies

    return visitor_copies.copied_row(project_id)


#: What :func:`shown_entry` found, by its arguments, while :func:`each_once` holds.
_FOUND: ContextVar[Optional[dict]] = ContextVar("found", default=None)


@contextlib.contextmanager
def each_once():
    """Have :func:`shown_entry` look each output up once while the block goes:
    a run asks of each input who keeps it, whether it holds several and what
    made it, and nothing is kept meanwhile."""
    held = _FOUND.set({})
    try:
        yield
    finally:
        _FOUND.reset(held)


def shown_entry(project_id: str, name: str, member: Optional[str] = None) -> Optional[KeptStepOutput]:
    """:func:`dataflow_entry`, or, for one *project_id*, a hosted guest's copy,
    does not hold, that of the dataflow it copies (:func:`copied_dataflow`).
    *member* is who reads *project_id*: of the other, only what whoever opens
    it reads is found. Whose run made it is told by its own ``project_id``."""
    found, asked = _FOUND.get(), (project_id, name, member)
    if found is not None and asked in found:
        return found[asked]
    entry = dataflow_entry(project_id, name, member)
    copied = copied_dataflow(project_id) if entry is None and name else None
    entry = entry if copied is None else dataflow_entry(copied.id, name)
    if found is not None:
        found[asked] = entry
    return entry


def project_entry(project_id: str, name: str) -> Optional[KeptStepOutput]:
    """The live output a run of *project_id* kept, its owner's, an editor's
    or a viewer's, that holds the artifact *name*, the newest, or None:
    whether *name* is one of that dataflow's kept outputs, or, for a hosted
    guest's copy, one of those everyone reads of the dataflow it copies
    (:func:`copied_dataflow`). One that is an editor's alone
    (:func:`account_private`) is none of them."""
    if not name:
        return None
    shared = KeptStepOutput.private_to.is_(None)
    editors_own = KeptStepOutput.private_to.startswith(account_private(""))
    entry = _newest_holding(KeptStepOutput.query.filter(
        KeptStepOutput.project_id == project_id, db.or_(shared, db.not_(editors_own)),
    ), name)
    copied = copied_dataflow(project_id) if entry is None else None
    return entry if copied is None else _newest_holding(
        KeptStepOutput.query.filter(KeptStepOutput.project_id == copied.id, shared), name,
    )


def held_entry(project_ids, name: str) -> Optional[KeptStepOutput]:
    """The live output a run kept on one of the dataflows *project_ids* that
    holds the artifact *name*, the newest, whoever reads it, or None. It tells
    a name these dataflows hold for someone else from one they do not hold,
    and gives nobody the output."""
    if not name:
        return None
    return _newest_holding(KeptStepOutput.query.filter(KeptStepOutput.project_id.in_(project_ids)), name)


def session_of(name: str) -> Optional[str]:
    """The kept session the artifact *name* is read under where its caller
    knows its reader may read it, as an install of an output a save sent does:
    that of the newest live output any dataflow's runs kept that holds it, a
    copy's among them, whose files are the same. None for one no kept run
    made, which the sandbox's store has, and when that lookup fails. An entry
    is kept once what it holds is made, and an artifact's name begins with that
    time: only those kept since are looked through, by the index on it."""
    from utk_curio.backend.app.datasets.domain.output_names import is_output_name

    if not name:
        return None
    try:
        entries = KeptStepOutput.query
        if is_output_name(name):
            made = datetime(1970, 1, 1) + timedelta(milliseconds=int(name[:13]))
            entries = entries.filter(KeptStepOutput.created_at >= made - timedelta(hours=1))  # for two clocks apart
        entry = _newest_holding(entries, str(name))
    except Exception:  # noqa: BLE001 - it is then looked for in the store alone
        log.warning("could not look up the kept output %s", name)
        with contextlib.suppress(Exception):  # no database to roll back
            db.session.rollback()
        return None
    return entry.session_id if entry is not None else None


def made_with_a_key(entry) -> bool:
    """Whether a person's saved keys made the kept output *entry*, or one it
    was made from, so it is that person's alone (:data:`OWNER_ONLY`,
    :func:`account_private`)."""
    private_to = entry.private_to or ""
    return private_to == OWNER_ONLY or private_to.startswith(account_private(""))


def dataflow_outputs(project_id: str, member: Optional[str] = None) -> list:
    """The outputs the runs of the owner and of the editors kept on
    *project_id* that *member* reads (:func:`_members`) and no later run
    replaced, the last made or reused first. Read only: nothing is touched."""
    return (
        KeptStepOutput.query
        .filter(KeptStepOutput.project_id == project_id, _members(member))
        .filter(_lasting(naive_utc_now()), _not_replaced())
        .order_by(KeptStepOutput.used_at.desc()).all()
    )


def account_session(user_id, name: str) -> Optional[str]:
    """The kept session that made the artifact *name*, when a run of a
    dataflow that the account *user_id* owns or edits kept it for them to
    read, or their own saved key made it, else None: what a sign-in of the
    account reads it under on the routes that name no dataflow (``/get``,
    ``/get-preview``, ``/raster``), as a package's node reads its input."""
    from utk_curio.backend.app.projects.models import ProjectEditor

    if not name or user_id is None:
        return None
    mine = account_private(user_id)
    edited = db.exists().where(ProjectEditor.project_id == KeptStepOutput.project_id, ProjectEditor.user_id == user_id)
    entry = _newest_holding(
        KeptStepOutput.query.filter(db.or_(
            db.and_(KeptStepOutput.project.has(user_id=user_id), _members(OWNER_ONLY)),
            db.and_(edited, _members()),
            KeptStepOutput.private_to == mine,
        )),
        name,
    )
    return entry.session_id if entry is not None else None


def visitor_session(user_id, name: str, sign_in: Optional[str]) -> Optional[str]:
    """The kept session that made the artifact *name*, when a play of the
    hosted guest signed in as *sign_in* kept it on their own copy of a
    dataflow (``projects/visitor_copies.py``), which has no row of its own, or
    when it is a result of one of Curio's that whoever opens it reads, as every
    guest does and their copy of it shows; else None. Every hosted guest signs
    in to the account *user_id*, so the copy must be this sign-in's."""
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.users.models import User
    from utk_curio.backend.app.users.repositories import curio_account

    if not name or not sign_in or user_id is None or not visitor_copies.copies_for(db.session.get(User, user_id)):
        return None
    entry = _newest_holding(
        KeptStepOutput.query.outerjoin(Project, Project.id == KeptStepOutput.project_id)
        .filter(Project.id.is_(None), _members(OWNER_ONLY)),
        name,
    )
    if entry is not None:
        return entry.session_id if visitor_copies.is_own_copy(sign_in, entry.project_id) else None
    curio = curio_account()
    entry = _newest_holding(KeptStepOutput.query.filter(
        KeptStepOutput.project.has(user_id=curio.id), _members(),
    ), name) if curio is not None else None
    return entry.session_id if entry is not None else None


def read_session(user_id, name: str, sign_in: Optional[str]) -> Optional[str]:
    """The session the account *user_id*, signed in as *sign_in*, reads the
    artifact *name* under where no dataflow is named: the kept session that
    made it, when a run of a dataflow the account owns or edits kept it
    (:func:`account_session`) or the sign-in's plays as a hosted guest did
    (:func:`visitor_session`), else the sign-in, as when that lookup fails."""
    try:
        session = account_session(user_id, name) or visitor_session(user_id, name, sign_in)
    except Exception:  # noqa: BLE001 - a read never fails on this lookup
        log.warning("could not look up the kept output %s", name)
        try:
            db.session.rollback()
        except Exception:  # noqa: BLE001 - no database to roll back
            pass
        session = None
    return session or sign_in


def readable_by(user_id, sign_in: Optional[str], names) -> set:
    """The artifacts among *names*, which a request named, that the account
    *user_id* signed in as *sign_in* may read: each under its
    :func:`read_session`, as the sandbox's rule has it
    (``datasets/infrastructure/sandbox_artifacts.readable``). One another
    account's run made, on a dataflow this one neither owns nor edits, is not
    among them, nor one no session of the account can read."""
    from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts

    return sandbox_artifacts.readable({
        name: read_session(user_id, name, sign_in)
        for name in dict.fromkeys(str(name) for name in names if name)
    })


#: The most sign-ins of one account that vouch for its outputs
#: (:func:`account_sign_ins`).
ACCOUNT_SIGN_INS = 5_000


def account_sign_ins(user_id) -> list[str]:
    """The sign-ins of the account *user_id* that can have made an output the
    store still holds, signed out or not: those seen in its last
    :data:`KEPT_DAYS` days and one, or never stamped, the newest first, at
    most :data:`ACCOUNT_SIGN_INS`. A request stamps its sign-in as it is
    served (``users/dependencies.get_current_user``), and the store forgets
    what it made :data:`KEPT_DAYS` days ago (:func:`sweep_store`)."""
    from utk_curio.backend.app.users.models import UserSession

    if user_id is None:
        return []
    seen_since = naive_utc_now() - timedelta(days=KEPT_DAYS + 1)
    rows = (
        UserSession.query.with_entities(UserSession.token)
        .filter(UserSession.user_id == user_id)
        .filter(db.or_(UserSession.last_seen_at.is_(None), UserSession.last_seen_at >= seen_since))
        .order_by(UserSession.id.desc())
        .limit(ACCOUNT_SIGN_INS)
        .all()
    )
    return [token for (token,) in rows if token]


def readable_by_account(user_id, names) -> set:
    """The artifacts among *names* that the account *user_id* vouches for,
    where no sign-in names them: a dataset ref a dataflow of the account
    carries, as node code, the agents, the Scenario Catalog and discovery read
    it. Each is read under every sign-in of the account
    (:func:`account_sign_ins`) and, when the runs of a dataflow the account
    owns or edits kept it, under the kept session that made it, for that
    artifact alone (:func:`read_session`), since a kept run's session that
    names no account reads what every kept run made that is in the sandbox's
    store. A row that carries no session is read, as every
    session reads one. One another account made elsewhere is not among them,
    nor one nothing vouches for."""
    from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts

    names = list(dict.fromkeys(str(name) for name in names if name))
    if not names:
        return set()
    reads = {}
    for name in names:
        kept_session = read_session(user_id, name, None) if user_id is not None else None
        reads[name] = [kept_session] if kept_session else []
    try:
        sign_ins = account_sign_ins(user_id)
    except Exception:  # noqa: BLE001 - the account's rows alone then
        log.warning("could not read the sign-ins of account %s", user_id)
        try:
            db.session.rollback()
        except Exception:  # noqa: BLE001 - no database to roll back
            pass
        sign_ins = []
    return sandbox_artifacts.readable(reads, sessions=sign_ins)


def _kept_entry(project_id: str, key: str, private_to: Optional[str] = None, *, node_id: Optional[str] = None,
                made_from: Optional[str] = None, touch: bool = True) -> Optional[KeptStepOutput]:
    """The newest output kept under *key* that this run may read, a shared one
    or one private to *private_to*, not replaced and not to go yet
    (:func:`_lasting`), or None. A step of the owner's or an editor's runs
    names its node (*node_id*) and reads only what such runs kept of it; a
    dashboard viewer's step names none and reads whoever's. Touches it, so it
    is the last to go, and with *made_from* it is what that made from then on;
    a viewer's read makes none of the owner's or an editor's its node's last
    result, nor does one with no *touch*, by whoever only has the dataflow's
    link (``node_exec._shown_by_link``)."""
    now = naive_utc_now()
    readable = KeptStepOutput.private_to.is_(None)
    if private_to is not None:
        readable = db.or_(readable, KeptStepOutput.private_to == private_to)
    query = KeptStepOutput.query.filter_by(project_id=project_id, step_key=key)
    if node_id is not None:
        query = query.filter(KeptStepOutput.node_id == node_id, KeptStepOutput.made_by != MADE_BY_VIEWER)
    entry = (
        query.filter(readable, _not_replaced(), _lasting(now))
        .order_by(KeptStepOutput.created_at.desc())
        .first()
    )
    if entry is None or not touch or (node_id is None and entry.made_by != MADE_BY_VIEWER):
        return entry
    entry_id = entry.id
    touched = {"used_at": now, **({"made_from": made_from} if made_from else {})}

    def _touch():
        db.session.query(KeptStepOutput).filter_by(id=entry_id).update(touched)

    commit_with_retry(_touch)
    return entry


def kept_output(project_id: str, key: str, private_to: Optional[str] = None, *,
                node_id: Optional[str] = None) -> Optional[tuple[dict, list]]:
    """The output kept under *key* that this run may read, a shared one or
    one private to *private_to*, with its artifact ids. A step of the owner's
    or an editor's runs names its node, a dashboard viewer's does not
    (:func:`_kept_entry`)."""
    entry = _kept_entry(project_id, key, private_to, node_id=node_id)
    if entry is None:
        return None
    return json.loads(entry.output), json.loads(entry.artifact_ids or "[]")


def kept_reply(project_id: str, key: str, private_to: Optional[str] = None, *, node_id: Optional[str] = None,
               made_from: Optional[str] = None, touch: bool = True) -> Optional[dict]:
    """The reply of a step whose key holds an output it may read
    (:func:`kept_output`), which runs nothing: no logs, the kept output, its
    artifact ids, and when it was made (``reused``). A dashboard viewer's
    step answers with it, and so does a step of the owner's, of an editor's or
    of a link reader's runs, unless it is asked to run again
    (``runs/service.py``, ``execution/node_exec.py``). *made_from* and *touch*
    are :func:`_kept_entry`'s. None when no such output is kept."""
    entry = _kept_entry(project_id, key, private_to, node_id=node_id, made_from=made_from, touch=touch)
    return None if entry is None else reply_of(entry)


def reply_of(entry) -> dict:
    """The reply of a step that answers with the kept output *entry*
    (:func:`kept_reply`)."""
    from utk_curio.backend.app.runs.service import _iso

    return {
        "stdout": [], "stderr": "",
        "output": json.loads(entry.output), "artifactIds": json.loads(entry.artifact_ids or "[]"),
        "reused": {"madeAt": _iso(entry.created_at)},
    }


def kept_session(project_id: str, key: str) -> Optional[str]:
    """The session of the shared output kept under *key* that a dashboard
    viewer's step reuses (:func:`kept_reply`), which a read of its files is
    made under: an agent's try of the dashboard reads it so
    (``runs/viewer.py``, ``Try``). None when no such output is kept."""
    entry = _kept_entry(project_id, key)
    return entry.session_id if entry is not None else None


def serves_its_save(output: dict, *, engine: str, saves: bool) -> bool:
    """Whether a kept *output* may answer a run of *engine* that saves its
    output when *saves*: a JavaScript node's saved table is an artifact of
    its own that its run makes only when it saves (``output.dataset``), so a
    run that saves takes only an output whose run saved it too."""
    return not (saves and engine == "javascript" and not (output or {}).get("dataset"))


def keep(
    project_id: str, node_id: str, key: str, session_id: str, output: dict,
    private_to: Optional[str] = None, made_by: str = MADE_BY_VIEWER,
    media_folders=None, media_bytes: int | None = 0, made_from: Optional[str] = None, reads: Optional[dict] = None,
) -> Optional[list]:
    """Keep a step's output under *key*, with what its session made, as one
    *made_by* made, from *made_from* (:func:`made_from`, None for a viewer's,
    which no canvas opens with), its run having read *reads*
    (``run_text.reads``, None when not known); its artifact ids. *media_folders* are the folders of the
    runs before it whose files its rows may name, which stay while it does
    (:func:`forget_kept_media`), as its own run's folder does. *media_bytes*,
    the bytes of the files its run derived, count in its size, with its
    session's; None, a folder whose size was not read whole
    (``media_dirs.kept_bytes``), counts as more than :data:`MAX_KEPT_BYTES`.

    A viewer's output whose size alone is more is not kept, so no other
    output goes for it (:func:`prune`): None, and its caller forgets its
    session and its run's folder once nothing reads them
    (:func:`forget_unkept`).

    It replaces what earlier runs kept of *node_id* on *project_id* under
    *key*, by *made_by* for the same readers (:func:`_replaced`): it marks
    them replaced (:func:`_mark_replaced`), and they serve every read they
    served, so a page, a canvas or a run still on one finds it, until the
    first sweep :data:`REPLACED_HOURS` on drops them (:func:`prune`).
    Identical runs keep one copy of what they made, the last one's; a folder
    of theirs that another kept output or a saved output's record names
    stays when they go. A step that reuses a kept output keeps nothing
    (:func:`kept_reply`), so only a run that ran replaces one."""
    try:
        described = describe_session(session_id)
    except Exception:  # noqa: BLE001 - the output is kept with what is known of it
        described = {}
    path = str(output.get("path") or "")
    ids = [str(i) for i in described.get("ids") or []] or [path]
    folders = json.dumps(sorted(set(media_folders))) if media_folders else None
    media = MAX_KEPT_BYTES + 1 if media_bytes is None else int(media_bytes or 0)
    size = int(described.get("bytes") or 0) + media
    if made_by == MADE_BY_VIEWER and size > MAX_KEPT_BYTES:
        return None
    # Dated by the clock its lookup and its sweep read.
    now = naive_utc_now()

    def _apply():
        entry = KeptStepOutput(
            project_id=project_id, node_id=node_id, step_key=key, session_id=session_id,
            output=json.dumps(output), output_path=path, artifact_ids=json.dumps(ids),
            size_bytes=size, private_to=private_to, made_by=made_by, made_from=made_from,
            media_folders=folders, reads=json.dumps(reads) if reads is not None else None,
            created_at=now, used_at=now,
        )
        db.session.add(entry)
        db.session.flush()
        return entry.id

    kept_id = commit_with_retry(_apply)
    try:
        _mark_replaced(_replaced(kept_id, project_id, node_id, key, made_by, private_to), now)
    except Exception:  # noqa: BLE001 - the output is kept; the older ones go with their days
        log.warning("could not mark the kept outputs that node %s's new output on %s replaces", node_id, project_id)
        try:
            db.session.rollback()
        except Exception:  # noqa: BLE001
            # No database to roll back: the older ones go with their days.
            pass
    return ids


#: What the record a copy of a dataflow has of an output takes over as it is.
_TAKEN_OVER = ("output", "output_path", "artifact_ids", "size_bytes", "reads", "created_at", "used_at")


def taken_over(entry, copier: str) -> dict:
    """What a copy of a dataflow records of *entry*, an output kept on the
    original that whoever copied it, *copier* (:func:`reader_of`), reads
    there: the same artifacts, the same runs' folders, its own run's among
    them, and what its run had read, with its dates. Its session is the
    copy's own (:func:`copy_sessions`). It is the copier's alone where
    it was, and :data:`MADE_BY_COPIER` or :data:`MADE_BY_COPY`."""
    copiers = (copier, MADE_BY_COPIER) if copier == OWNER_ONLY else (copier,)
    return {
        **{name: getattr(entry, name) for name in _TAKEN_OVER},
        "media_folders": json.dumps(sorted(folders_of(entry))),
        "private_to": OWNER_ONLY if entry.private_to is not None else None,
        "made_by": MADE_BY_COPIER if entry.made_by in copiers else MADE_BY_COPY,
    }


def copy_sessions(copies: list) -> dict:
    """Have the sandbox copy outputs into accounts, *copies* being ``(the
    outputs' names, the session they are read under, the session of the
    copy)`` each, which names the account (``kept_sessions.new_session_id``):
    what it kept of each, by the copy's session, ``{"ids", "bytes"}``. One it
    could not copy, gone or with no room for it, is not among them, and the
    log says why."""
    copied: dict = {}
    for start in range(0, len(copies), SESSIONS_PER_CALL):
        response = sandbox_request(
            "post", "/artifact-sessions/copy", label="/artifact-sessions/copy", timeout=SESSIONS_COPY_TIMEOUT,
            data=json.dumps({"copies": [
                {"ids": ids, "session": session, "to": to}
                for ids, session, to in copies[start:start + SESSIONS_PER_CALL]
            ]}),
            headers={"Content-Type": "application/json"},
        )
        answer = response.json() or {}
        copied.update(answer.get("copied") or {})
        for why in (answer.get("failed") or {}).values():
            log.warning("a result could not be copied: %s", why)
    return copied


def keep_copies(project_id: str, copies: list) -> None:
    """Keep on *project_id*, a dataflow just made as a copy of another, the
    outputs *copies*, the fields of each (:func:`taken_over`), in one
    commit."""
    if copies:
        commit_with_retry(lambda: db.session.add_all(
            [KeptStepOutput(project_id=project_id, **fields) for fields in copies]
        ))


def _not_replaced():
    """The kept outputs no later run of their step replaced (:func:`keep`):
    the ones a reuse, a reopen or a replace may pick."""
    return KeptStepOutput.replaced_at.is_(None)


def _replaced(kept_id: str, project_id: str, node_id: str, key: str, made_by: str,
              private_to: Optional[str]) -> list:
    """The outputs the one kept as *kept_id* replaces: those kept before it
    of *node_id* on *project_id* under *key*, by *made_by* for the same
    readers (*private_to*), whose runs made what its run made again, and that
    no run replaced yet. One another member's run made stays its days: that
    member's page may be open on it."""
    reader = (
        KeptStepOutput.private_to.is_(None) if private_to is None
        else KeptStepOutput.private_to == private_to
    )
    return (
        KeptStepOutput.query
        .filter_by(project_id=project_id, node_id=node_id, step_key=key, made_by=made_by)
        .filter(reader, KeptStepOutput.id != kept_id, _not_replaced())
        .all()
    )


def _mark_replaced(entries, when) -> int:
    """Mark *entries* replaced at *when* (``replaced_at``): each serves every
    read it served, by its names, under its session and from its folder, but
    no reuse, reopen or later replace picks it, and the first sweep
    :data:`REPLACED_HOURS` on drops it (:func:`prune`). How many."""
    ids = [entry.id for entry in entries]
    if not ids:
        return 0

    def _apply():
        db.session.query(KeptStepOutput).filter(KeptStepOutput.id.in_(ids)).update(
            {"replaced_at": when}, synchronize_session=False,
        )

    commit_with_retry(_apply)
    return len(ids)


def _drop(entries) -> int:
    """Delete the kept outputs *entries*: the sandbox forgets the sessions
    that made their artifacts, each one's own, a copy's too
    (:func:`forget_sessions`), and the runs' folders
    only they named go, with the files the runs derived
    (:func:`forget_kept_media`). How many went."""
    entries = list(entries)
    if not entries:
        return 0
    sessions = [entry.session_id for entry in entries]
    media = _entries_media(entries)
    ids = [entry.id for entry in entries]

    def _apply():
        db.session.query(KeptStepOutput).filter(
            KeptStepOutput.id.in_(ids)).delete(synchronize_session=False)

    commit_with_retry(_apply)
    forget_sessions(sessions)
    forget_kept_media(media)
    return len(ids)


def forget_unkept(project_id: str, media_key: str, outputs) -> None:
    """Forget what the steps whose outputs :func:`keep` did not keep made,
    *outputs* being their ``(session, run's folder)``, once their run no
    longer reads them, as :func:`_drop` forgets a kept output's: the
    sandbox forgets their sessions, and their runs' folders go from
    *media_key*'s media folder (:func:`forget_kept_media`), but one that a
    kept output, on any dataflow, or a saved output of that account names.
    Best effort."""
    outputs = list(outputs or ())
    if not outputs:
        return
    forget_sessions([output[0] for output in outputs])
    forget_kept_media([(project_id, media_key, {output[1] for output in outputs})])


#: A run's folder that nothing names goes once nothing has been written in it
#: for this long (:func:`sweep_kept_media`): as long as the store keeps the
#: artifacts of a run that keeps no output (:func:`sweep_store`), so a canvas
#: still showing such a run's rows finds their files, and a Solve's later
#: attempts read an earlier one's by their path.
KEPT_MEDIA_GRACE_SECONDS = KEPT_DAYS * 24 * 60 * 60


def _media_of(session_id: str, media_folders: Optional[str]) -> set:
    """The runs' folders whose files the rows of one kept output may name
    (``media_dirs.derived_root``): its own run's, named after its session,
    whoever made it, and those it was kept naming, the ones the outputs its
    run read name (:func:`folders_named_by`)."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    named = {media_dirs.kept_media_name(session_id)}
    try:
        named.update(str(name) for name in json.loads(media_folders or "[]"))
    except (TypeError, ValueError):
        log.warning("a kept output's folders could not be read: %r", media_folders)
    return named


def folders_of(entry) -> set:
    """The runs' folders whose files the rows of the kept output *entry* may
    name (:func:`_media_of`)."""
    return _media_of(entry.session_id, entry.media_folders)


def _named_folders(query) -> set:
    """Every folder the kept outputs of *query* name (:func:`_media_of`)."""
    named: set = set()
    for session_id, media_folders in query.with_entities(
        KeptStepOutput.session_id, KeptStepOutput.media_folders,
    ).all():
        named |= _media_of(session_id, media_folders)
    return named


def folders_named_by(project_id: str, names, saved=None) -> Optional[set]:
    """The runs' folders that the rows of the outputs *names*, kept on
    *project_id*, or on the dataflow it copies for everyone to read
    (:func:`copied_dataflow`), may name: what the rows of a step that reads
    them may name too, since a step hands on rows it read (a filter, a join). A saved
    output among them (*saved*, ``{name: {"path"}}`` as a run's saved inputs
    hold them, ``node_exec.resolve_saved_inputs``) names those its data
    file's record names (``media_records.folders_of_data_file``), and the
    record an install under way wrote for it, kept output or not. None when
    such a record cannot be read now: which folders those rows name is not
    known, so the step that read them keeps no output that could leave one
    out
    (``test_no_output_is_kept_that_hands_on_a_saved_outputs_rows_while_its_record_cannot_be_read``)."""
    from utk_curio.backend.app.datasets.install import media_records

    found: set = set()
    for entry in (saved or {}).values():
        path = entry.get("path") if isinstance(entry, dict) else None
        if path:
            named = media_records.folders_of_data_file(path, held=True)
            if named is None:
                return None
            found |= named
    names = [str(name) for name in names or () if name]
    if not names:
        return found
    holding = db.or_(
        KeptStepOutput.output_path.in_(names),
        *[KeptStepOutput.artifact_ids.contains(json.dumps(name)) for name in names],
    )
    on_it, copied = KeptStepOutput.project_id == project_id, copied_dataflow(project_id)
    if copied is not None:
        on_it = db.or_(on_it, db.and_(KeptStepOutput.project_id == copied.id, KeptStepOutput.private_to.is_(None)))
    return found | _named_folders(KeptStepOutput.query.filter(on_it).filter(holding))


def editors_key(made_by: Optional[str], private_to: Optional[str]) -> Optional[str]:
    """The storage key of the editor whose run made an output: the account its
    ``made_by`` names, or its ``private_to`` (:func:`account_private`); None
    for one another run of the dataflow made."""
    prefix = account_private("")
    for mark in (made_by, private_to):
        if mark and mark.startswith(prefix):
            return mark[len(prefix):]
    return None


def read_owners(entry) -> list:
    """The accounts whose files a read of the kept output *entry* opens beside
    those of the account whose run made it, which each read of it is made for
    (``output_reads.reader_account``, ``viewer_routes._reader_of``): the
    dataflow owner's, for one an editor's run made (:func:`editors_key`), as
    that run read hers."""
    return [] if editors_key(entry.made_by, entry.private_to) is None else [owner_key(entry.project_id)]


def _entries_media(entries) -> list:
    """``(project_id, media key, folders)`` of *entries*, read before they
    go: the folders their rows may name (:func:`_media_of`), each in the
    media folders that hold them. An invited editor's run derives in his
    own (:func:`editors_key`), any other run of the dataflow in its owner's
    (:func:`owner_key`), whose row a delete may take before the folders
    go. The owner's holds those of an editor's shared output too
    (``node_exec._keep_run_output``)."""
    owners: dict = {}
    found = []
    for entry in entries:
        editor, folders = editors_key(entry.made_by, entry.private_to), _media_of(entry.session_id, entry.media_folders)
        if editor is not None:
            found.append((entry.project_id, editor, folders))
        if editor is None or entry.private_to is None:
            if entry.project_id not in owners:
                owners[entry.project_id] = owner_key(entry.project_id)
            found.append((entry.project_id, owners[entry.project_id], folders))
    return found


def _still_named(sweep):
    """``still(account, folder)``: whether a kept output left, on any
    dataflow, names the run's folder *folder* that is in the media folder of
    *account*. The rows of an output open the files of the accounts its
    dataflow's runs run for (:func:`members_keys`), where one of them holds
    the folder, and those of the account they name where none does
    (``own_files.owned``). So the outputs of a copy, whose files came into
    its owner's account (``carry.bring``), keep that account's folder and not
    the original's, and those of a hosted guest's copy, whose files stay
    where they are, keep the original's. An account *sweep* cannot tell of
    holds none here, and the folder stays."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    naming: dict = {}
    for project_id, session_id, media_folders in KeptStepOutput.query.with_entities(
        KeptStepOutput.project_id, KeptStepOutput.session_id, KeptStepOutput.media_folders,
    ).all():
        for folder in _media_of(session_id, media_folders):
            naming.setdefault(folder, set()).add(project_id)
    members: dict = {}

    def still(account: str, folder: str) -> bool:
        for project_id in naming.get(folder, ()):
            if project_id not in members:
                members[project_id] = members_keys(project_id)
            keys = members[project_id]
            if account in keys or not any(media_dirs.runs_there(sweep, key, {folder}) for key in keys):
                return True
        return False

    return still


def forget_kept_media(gone) -> None:
    """Remove the runs' folders that the kept outputs that went named,
    *gone* being their ``(project_id, media key, folders)``
    (:func:`_entries_media`), with the files the runs derived, each in its
    run's own media folder: but a folder of that account any kept output left
    names (:func:`_still_named`), on
    whichever dataflow it was kept, as the sweep of old runs' folders keeps
    one (:func:`sweep_kept_media`), since a step's output can go before the
    output of a later step that handed on its rows, whose rows still read
    the files, and a hosted guest's play keeps on its own copy of a
    dataflow an output that names the folders the saved outputs of that
    dataflow record (``node_exec._input_access``)
    (``test_a_runs_folder_an_output_kept_on_another_dataflow_names_stays``);
    and a folder a saved output of that account records
    (``media_records``), which stays as long as that output does. Best
    effort: a sweep never fails on it. The
    folders and the records are opened, listed, read and removed through one
    ``exec_folders.Sweep`` (``media_dirs.forget_kept``,
    :func:`_saved_folders`): what it cannot read stays, every folder of an
    account whose records it cannot read whole, or whose store holds a link
    where a dataset's folder or a record belongs, among it, a run's folder
    it cannot remove whole stays as the removal left it, and the removal
    goes on to the next guest and the next account; the log says once how
    many things it could not read or remove
    (``test_the_removal_of_runs_folders_goes_on_past_a_hosted_guest_it_cannot_read``,
    ``test_each_removal_counts_a_runs_folder_it_cannot_remove_whole_and_goes_on``)."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation.exec_folders import Sweep

    by_dataflow: dict = {}
    for project_id, key, folders in gone or ():
        by_dataflow.setdefault((project_id, key), set()).update(folders)
    saved: dict = {}
    still = None
    sweep = Sweep()
    for (project_id, key), folders in by_dataflow.items():
        try:
            if still is None:
                still = _still_named(sweep)  # every dataflow's kept outputs
            if key not in saved:
                saved[key] = _saved_folders(key, sweep)
            if saved[key] is None:
                continue  # which folders its saved outputs keep is not known: every one stays
            going = sorted(name for name in folders - saved[key] if not still(key, name))
            media_dirs.forget_kept(key, going, sweep=sweep)
        except Exception:  # noqa: BLE001 - the files stay, and nothing fails
            log.warning("could not remove what the runs of %s derived", project_id)
            try:
                db.session.rollback()
            except Exception:  # noqa: BLE001 - no database to roll back
                pass
    _say_what_was_not_read(sweep)


#: What the removals of runs' folders do while what no read follows is where
#: a dataset's folder or a record of an account's store belongs, in the log's
#: words (``media_records.tell_links``).
LINKS_KEEP_EVERY_FOLDER = (
    "The removal of the runs' folders no output names any more follows none of them, and keeps every run's "
    "folder of the account while one is there, as a record there could name any of them"
)


def _saved_folders(key, sweep) -> set | None:
    """The runs' folders the saved outputs of the account *key* record
    (``media_records.account_folders``), the records of installs under way
    among them (*held*), so the folders an install's rows name stay while it
    goes in
    (``test_a_runs_folder_an_install_under_way_names_stays_through_each_removal``),
    read through *sweep*; None when it could not read them all, or
    when a link, or anything else no read follows, is where a dataset's
    folder or a record of the account's store belongs, as a record there
    could name any of the account's runs' folders: the removals then keep
    every one of them, and the log names
    each such entry once, in words, so it can be found and removed
    (``media_records.tell_links``,
    ``test_a_link_in_an_accounts_store_keeps_its_runs_folders_and_is_named_once``).
    The read goes on past it through the account's other records all the
    same, and counts what it could not read."""
    from utk_curio.backend.app.datasets.install import media_records

    links: list = []
    folders = media_records.account_folders(key, sweep=sweep, links=links, held=True)
    if not links:
        return folders
    media_records.tell_links(key, links, "removals", LINKS_KEEP_EVERY_FOLDER)
    return None


def _say_what_was_not_read(sweep) -> None:
    """Log how many things the removal of runs' folders that no output names
    any more could not read or remove through *sweep*, when it could not
    read or remove all."""
    if sweep.unread[0]:
        log.warning("The removal of the runs' folders no output names any more could not read or remove %d "
                    "folder(s) or file(s), and kept what it did not read or remove", sweep.unread[0])


def forget_unnamed_media(user_key: str, names) -> list:
    """Remove the runs' folders *names* in *user_key*'s media folder that no
    kept output (:func:`_still_named`) and no saved output of the account
    names any more, as a
    Data Catalog delete of a saved output that recorded them asks
    (``datasets/application/mutations.py``): a play of a canvas not saved
    yet keeps no output, so only its saved output named its files. Opened,
    listed, read and removed through an ``exec_folders.Sweep``
    (``media_dirs.forget_kept``, :func:`_saved_folders`): what it cannot
    read stays, every one of the folders while the account's records cannot
    be read whole, or its store holds a link where a dataset's folder or a
    record belongs, among it
    (``test_a_deleted_outputs_runs_folders_stay_while_the_accounts_records_cannot_be_read``),
    a run's folder it cannot remove whole stays as the removal left it, and
    the log says how many things it could not read or remove. The names
    whose folders it set out to remove."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation.exec_folders import Sweep

    sweep = Sweep()
    recorded = _saved_folders(user_key, sweep)
    going: list = []
    if recorded is not None:
        still = _still_named(sweep)
        going = sorted(name for name in set(names or ()) - recorded if not still(user_key, name))
    media_dirs.forget_kept(user_key, going, sweep=sweep)
    _say_what_was_not_read(sweep)
    return going


def sweep_kept_media(now: Optional[float] = None) -> int:
    """Remove every run's folder, in every account's media folder and in
    each hosted guest's folder in it, that no kept output names
    (:func:`_still_named`), no saved
    output of the account records, and nothing has been written in for
    :data:`KEPT_MEDIA_GRACE_SECONDS`, with what the run derived: the folder
    of a run that kept no output (a play of a canvas not saved yet, Solve's
    and the agents' runs), of one whose output was never kept (the backend
    stopped between the run's write and its keep), or of entries that went
    without it (a dataflow whose row was dropped, its spec file gone). Then
    the thumbnails of the folders that are gone, however they went. *now*
    is a time as ``time.time()`` gives it. Returns how many folders went.
    Each pass opens, lists, reads the status of, reads and removes what it
    goes through by an ``exec_folders.Sweep`` of its own, by descriptor,
    following no link (``media_dirs.forget_run_folder``). Every run's folder
    of an account whose saved outputs' records it cannot read whole stays,
    as which of them they keep is not known, and so does every one of an
    account whose store holds a link where a dataset's folder or a record
    belongs, which the log names once; the sweep goes on to the next account
    (:func:`_saved_folders`,
    ``test_the_sweep_goes_on_past_an_account_whose_saved_outputs_records_it_cannot_read``,
    ``test_a_link_in_an_accounts_store_keeps_its_runs_folders_and_is_named_once``).
    A folder whose last write is not known stays: one that cannot be opened,
    or that holds a folder that cannot be opened or listed or a file whose
    details cannot be read (``media_dirs.last_written``,
    ``test_the_sweep_keeps_a_runs_folder_whose_last_write_it_cannot_read``).
    The folder of the accounts' folders, an account's media folder, or a
    folder in it that holds runs' folders, that cannot be opened or listed
    keeps those its listing had not reached, and the sweep goes on to the
    next guest and the next account (``media_dirs.run_folders``,
    ``test_the_sweep_goes_on_past_an_account_whose_runs_folders_it_cannot_read``,
    ``test_the_sweep_goes_on_past_a_hosted_guest_whose_runs_folders_it_cannot_read``,
    ``test_the_sweep_goes_on_when_the_folder_of_the_accounts_cannot_be_listed``);
    so does a run's folder whose removal meets an error
    (``test_the_sweep_goes_on_past_a_runs_folder_it_cannot_look_up_to_remove``),
    and one it cannot remove whole stays as the removal left it
    (``test_each_removal_counts_a_runs_folder_it_cannot_remove_whole_and_goes_on``).
    Each pass that could not read or remove all it went through logs how
    many things it could not read or remove, the runs' folders' pass then
    the thumbnails'
    (``test_the_thumbnails_sweep_goes_on_past_a_run_it_cannot_look_up``)."""
    import time

    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation.exec_folders import Sweep

    cutoff = (time.time() if now is None else now) - KEPT_MEDIA_GRACE_SECONDS
    saved: dict = {}
    gone = 0
    sweep = Sweep()
    still = _still_named(sweep)
    for account, names in media_dirs.run_folders(sweep=sweep):
        if still(account, names[-1]):
            continue
        if account not in saved:
            saved[account] = _saved_folders(account, sweep)
        if saved[account] is None or names[-1] in saved[account]:
            continue  # which folders its saved outputs keep is not known, or one of them keeps it
        written = media_dirs.last_written(account, names, sweep=sweep)
        if written is None or written > cutoff:
            continue
        if media_dirs.forget_run_folder(account, names, sweep=sweep):
            gone += 1
    if sweep.unread[0]:
        log.warning("The sweep of the runs' folders could not read or remove %d folder(s) or file(s), and kept "
                    "what it did not read or remove", sweep.unread[0])
    thumbnails = Sweep()
    media_dirs.forget_gone_runs_thumbnails(sweep=thumbnails)
    if thumbnails.unread[0]:
        log.warning("The sweep of the thumbnails could not read or remove %d folder(s) or file(s), and kept the "
                    "thumbnails of the runs it could not tell were gone and those it could not remove",
                    thumbnails.unread[0])
    return gone


def sweep_kept_media_quietly() -> None:
    """:func:`sweep_kept_media`, logging a failure rather than raising it."""
    try:
        sweep_kept_media()
    except Exception:  # noqa: BLE001 - the next sweep tries again
        log.exception("could not sweep the runs' folders")
        try:
            db.session.rollback()
        except Exception:  # noqa: BLE001 - no database to roll back
            pass


def owner_key(project_id: str) -> str:
    """The storage key of the account the results of *project_id* are in
    (``node_exec._goes_in``), whose media folder holds what the runs on it
    derived, but an invited editor's: its owner's, as those runs run as the
    owner, or the shared guest's for a hosted guest's copy or new dataflow."""
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.services import _owner_user_dir_key

    project = db.session.get(Project, project_id)
    return _owner_user_dir_key(project) if project is not None else GUEST_KEY


def members_keys(project_id: str) -> list:
    """The storage keys of the accounts whose runs make *project_id*'s
    results, or made one that is still there: its owner's
    (:func:`owner_key`), its editors', and those of the editors the owner
    removed since. The files a result's rows name are in their media folders,
    and its step may have named packages of their stores."""
    from utk_curio.backend.app.projects import repositories as projects

    made = KeptStepOutput.query.with_entities(KeptStepOutput.made_by, KeptStepOutput.private_to)
    return list(dict.fromkeys([
        owner_key(project_id),
        *(str(editor.user_id) for editor in projects.editors_of(project_id)),
        *filter(None, (editors_key(*row) for row in made.filter_by(project_id=project_id).distinct())),
    ]))


def dataflow_media(project_id: str) -> list:
    """``(project_id, media key, folders)`` of the outputs kept on
    *project_id*, whoever made them, whose folders a delete of the dataflow
    removes once its row is gone (:func:`forget_kept_media`)."""
    return _entries_media(KeptStepOutput.query.filter_by(project_id=project_id).all())


def forget_node(project_id: str, node_id: str) -> int:
    """Drop every output kept for *node_id* of *project_id*, whoever made it,
    as deleting the node's saved output asks; their artifacts go once the
    delete commits (:func:`_note_deleted_entry`), and the files their runs
    derived with them. Returns how many went."""
    media: list = []

    def _apply():
        entries = KeptStepOutput.query.filter_by(project_id=project_id, node_id=node_id).all()
        media[:] = _entries_media(entries)
        for entry in entries:
            db.session.delete(entry)
        return len(entries)

    gone = commit_with_retry(_apply)
    forget_kept_media(media)
    return gone


def forget_dataflows(project_ids) -> int:
    """Drop every output kept for each of *project_ids*, whoever made it, as
    the server's start drops the hosted guests' copies of dataflows
    (``projects/visitor_copies.drop_all``), which have no row whose delete
    would take them; their artifacts go once the delete commits
    (:func:`_note_deleted_entry`), and the files their runs derived with
    them. Returns how many went."""
    ids = list(dict.fromkeys(str(project_id) for project_id in project_ids or () if project_id))
    if not ids:
        return 0
    media: list = []

    def _apply():
        entries = KeptStepOutput.query.filter(KeptStepOutput.project_id.in_(ids)).all()
        media[:] = _entries_media(entries)
        for entry in entries:
            db.session.delete(entry)
        return len(entries)

    gone = commit_with_retry(_apply)
    forget_kept_media(media)
    return gone


def readable_output(project_id: str, file_name: str, token: Optional[str]) -> KeptStepOutput:
    """The kept output of *project_id* that holds the artifact *file_name*,
    if the caller may read it: a shared one, or one private to the run whose
    token the caller sends. Anything else is not found, so no other artifact
    can be read this way."""
    if not file_name:
        raise RunError("No artifact id specified.", 400)
    now = naive_utc_now()
    candidates = (
        KeptStepOutput.query.filter_by(project_id=project_id)
        .filter(db.or_(
            KeptStepOutput.output_path == file_name,
            KeptStepOutput.artifact_ids.contains(json.dumps(file_name)),
        ))
        .filter(_lasting(now))
        .order_by(KeptStepOutput.created_at.desc())
        .all()
    )
    token_digest = digest(token) if token else None
    for entry in candidates:
        if file_name != entry.output_path and file_name not in json.loads(entry.artifact_ids or "[]"):
            continue
        if entry.private_to is None or (
            token_digest is not None and secrets.compare_digest(entry.private_to, token_digest)
        ):
            return entry
    raise RunError("No such output on this dashboard.", 404)


# ---------------------------------------------------------------------------
# The sweep
# ---------------------------------------------------------------------------

def prune(now=None) -> int:
    """Drop the kept outputs past their time (:data:`KEPT_DAYS`, or
    :data:`TAB_OWN_HOURS` for a tab's own) but each node's last result
    (:func:`_lasting`), those a later run of their step replaced
    :data:`REPLACED_HOURS` or more ago (:func:`keep`), and, on a
    dataflow whose viewers' outputs pass :data:`MAX_KEPT_BYTES`, the least
    recently used of these until they are under. Their artifacts go with
    them, and so do the files their runs derived (:func:`forget_kept_media`).
    Returns how many went."""
    now = now or naive_utc_now()
    expired = KeptStepOutput.query.filter(db.or_(
        db.not_(_lasting(now)),
        KeptStepOutput.replaced_at <= now - timedelta(hours=REPLACED_HOURS),
    )).all()
    going = {entry.id: entry for entry in expired}
    # No budget bounds what the owner's and the editors' runs made: the open
    # canvases show it.
    totals = (
        db.session.query(KeptStepOutput.project_id, db.func.sum(KeptStepOutput.size_bytes))
        .filter(KeptStepOutput.made_by == MADE_BY_VIEWER).group_by(KeptStepOutput.project_id).all()
    )
    for project_id, total in totals:
        total = int(total or 0) - sum(
            e.size_bytes for e in going.values() if e.project_id == project_id and e.made_by == MADE_BY_VIEWER
        )
        if total <= MAX_KEPT_BYTES:
            continue
        for entry in (
            KeptStepOutput.query.filter_by(project_id=project_id, made_by=MADE_BY_VIEWER)
            .order_by(KeptStepOutput.used_at.asc(), KeptStepOutput.created_at.asc()).all()
        ):
            if total <= MAX_KEPT_BYTES:
                break
            if entry.id not in going:
                going[entry.id] = entry
                total -= entry.size_bytes
    return _drop(going.values())


def prune_quietly() -> None:
    """:func:`prune`, logging a failure rather than raising it."""
    try:
        prune()
    except Exception:  # noqa: BLE001 - a sweep never fails a run
        log.exception("could not prune the kept outputs")


def _past_their_days(now):
    """The kept outputs made more than :data:`KEPT_DAYS` ago: after a
    :func:`prune`, each its node's last result (:func:`_lasting`)."""
    return KeptStepOutput.query.filter(KeptStepOutput.created_at < now - timedelta(days=KEPT_DAYS))


def forget_gone_nodes(now=None) -> int:
    """Drop the last results past their days of nodes their dataflow no
    longer has. A dataflow whose file cannot be read keeps them all. Returns
    how many went."""
    from utk_curio.backend.app.projects import storage

    past = _past_their_days(now or naive_utc_now()).all()
    nodes: dict = {}
    for project_id in {entry.project_id for entry in past}:
        try:
            spec = storage.read_spec_file(owner_key(project_id), project_id).spec
            nodes[project_id] = {node["id"] for node in spec["dataflow"]["nodes"]}
        except (OSError, ValueError, LookupError, TypeError):
            log.warning("could not read the nodes of dataflow %s: its kept outputs stay", project_id)
    return _drop(e for e in past if e.project_id in nodes and e.node_id not in nodes[e.project_id])


def forget_gone_nodes_quietly() -> None:
    """:func:`forget_gone_nodes`, logging a failure rather than raising it."""
    try:
        forget_gone_nodes()
    except Exception:  # noqa: BLE001 - the next sweep tries again
        log.exception("could not drop the kept outputs of nodes that are gone")


def sweep_store(now=None) -> int:
    """Have the sandbox delete what its store made more than :data:`KEPT_DAYS`
    ago that no kept output holds (``/artifacts/sweep``), and return how many
    artifacts went. Every run's output is kept that long, saved or not, and
    each node's last result longer: the sandbox is told the sessions of those
    (``keep``). A saved output is the Data Catalog's file, which keeps it
    after the store's goes."""
    now = now or naive_utc_now()
    made_before = int((now - timedelta(days=KEPT_DAYS) - datetime(1970, 1, 1)).total_seconds() * 1000)
    keep_sessions = [entry.session_id for entry in _past_their_days(now)]
    response = sandbox_request(
        "post", "/artifacts/sweep", label="/artifacts/sweep", timeout=STORE_SWEEP_TIMEOUT,
        data=json.dumps({"madeBefore": made_before, "keep": keep_sessions}),
        headers={"Content-Type": "application/json"},
    )
    try:
        return int((response.json() or {}).get("forgotten") or 0)
    except (TypeError, ValueError):
        return 0


def sweep_store_quietly() -> None:
    """:func:`sweep_store`, logging a failure rather than raising it."""
    try:
        sweep_store()
    except Exception:  # noqa: BLE001 - the next sweep tries again
        log.exception("could not sweep the store's artifacts")


def sweep_tiles_quietly() -> None:
    """Remove the map tiles fetched more than :data:`KEPT_DAYS` ago
    (``tile_store.sweep``), logging a failure rather than raising it."""
    from utk_curio.backend.app.discovery.infrastructure import tile_store

    try:
        tile_store.sweep()
    except Exception:  # noqa: BLE001 - the next sweep tries again
        log.exception("could not sweep the map tiles")


def sweep_server_runs_quietly() -> None:
    """Remove the files of servers' runs that no run read for :data:`KEPT_DAYS`
    and the notes of what was asked about outputs that are gone
    (``server_runs_store.sweep``), logging a failure rather than raising it."""
    from utk_curio.backend.app.execution import server_runs_store
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.models import Project

    def outputs() -> set:
        names = {entry.output_path for entry in KeptStepOutput.query.all()}
        for project in Project.query.all():
            manifest = storage.read_manifest(owner_key(project.id), project.id) or {}
            names.update(entry.get("filename") for entry in manifest.get("outputs") or [])
        return names

    try:
        server_runs_store.sweep(outputs)
    except Exception:  # noqa: BLE001 - the next sweep tries again
        log.exception("could not sweep the files of servers' runs")


_prune_timer: Optional[threading.Timer] = None


def start_prune_scheduler(app) -> None:
    """Sweep the kept outputs every :data:`PRUNE_INTERVAL_HOURS`, the first
    time a minute after the backend starts, so an output goes once its time is
    up whether or not anyone runs a step. Once the start's own look for them
    is over, each round also opens to its invited editors the runs' folders
    the saved outputs of each account the sandbox's start has handed over
    since record (``media_grants.open_saved_outputs_quietly``). Off under
    ``--testing``, whose tests call :func:`prune` themselves."""
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.config import _is_testing

    global _prune_timer
    if _is_testing() or _prune_timer is not None:
        return

    def _sweep():
        try:
            with app.app_context():
                prune_quietly()
                forget_gone_nodes_quietly()
                sweep_store_quietly()
                sweep_kept_media_quietly()
                sweep_tiles_quietly()
                sweep_server_runs_quietly()
                media_grants.open_saved_outputs_quietly()
        finally:
            _schedule(PRUNE_INTERVAL_HOURS * 3600)

    def _schedule(seconds: float):
        global _prune_timer
        _prune_timer = threading.Timer(seconds, _sweep)
        _prune_timer.daemon = True
        _prune_timer.start()

    _schedule(60)


#: Where a session notes the sandbox sessions of the entries it deleted.
_FORGET_ON_COMMIT = "curio_forget_kept_sessions"


def _note_deleted_entry(_mapper, _connection, entry) -> None:
    """An entry deleted through the session, a deleted dataflow's by its
    cascade among them, has its artifacts forgotten once the delete commits."""
    session = object_session(entry)
    if session is not None:
        session.info.setdefault(_FORGET_ON_COMMIT, set()).add(entry.session_id)


def _forget_after_commit(session) -> None:
    sessions = session.info.pop(_FORGET_ON_COMMIT, None)
    if sessions:
        forget_sessions(sorted(sessions))


def _keep_after_rollback(session, *_args) -> None:
    session.info.pop(_FORGET_ON_COMMIT, None)


def _listen_for_deletes() -> None:
    if not event.contains(KeptStepOutput, "after_delete", _note_deleted_entry):
        event.listen(KeptStepOutput, "after_delete", _note_deleted_entry)
        event.listen(db.session, "after_commit", _forget_after_commit)
        event.listen(db.session, "after_rollback", _keep_after_rollback)


_listen_for_deletes()
