"""Put the dataflows Curio ships (see ``shipped.py``) in Curio's own account.

One account owns the one set of them (``users.services.ensure_curio_account``).
Every gallery lists it beside the account's own dataflows
(``services.list_projects``), and nobody else changes it: an account copies one
to work on it, and a hosted guest works on a copy of its own
(``visitor_copies.py``)."""
from __future__ import annotations

import json
import logging
import re
import uuid
from pathlib import Path
from typing import Iterable, NamedTuple, Optional

from utk_curio.backend.extensions import db, retry_on_write_conflict
from utk_curio.backend.app.collaboration import dataflow_docs, doc_mapping, history
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.projects import repositories as repo
from utk_curio.backend.app.projects import saved_joins, storage, visitor_copies
from utk_curio.backend.app.projects.models import Project
from utk_curio.backend.app.projects.schemas import VALID_ACCENTS, _slugify
from utk_curio.backend.app.projects.services import (
    _kept_when_unsent,
    _owner_user_dir_key,
    _user_dir_key,
    agents_for_new_dataflows,
    seed_spec_with_agents,
)
from utk_curio.backend.app.projects.shipped import (  # noqa: F401 - re-exported
    SOURCE_TEST,
    examples_dir,
    shipped_dataflows,
)

logger = logging.getLogger(__name__)

# Stable namespace so the same example filename always maps to the same
# project_id across restarts. Re-seeding then finds the row it had instead
# of creating duplicates, and a user-created project (random uuid4) cannot
# collide with one of these by accident.
_EXAMPLES_NAMESPACE = uuid.UUID("a3f1c0d4-1111-4b8e-9a6e-c0ff33ee5eed")

_ACCENT_CYCLE = sorted(VALID_ACCENTS)


def _repo_root() -> Path:
    # this file: utk_curio/backend/app/projects/seed.py -> repo root is 4 parents up
    return Path(__file__).resolve().parents[4]




def _name_from_stem(stem: str) -> str:
    no_prefix = re.sub(r"^\d+[-_]?", "", stem)
    cleaned = no_prefix.replace("-", " ").replace("_", " ").strip()
    return cleaned[:1].upper() + cleaned[1:] if cleaned else stem


def _name_from_spec(spec: dict) -> Optional[str]:
    """The example's own ``dataflow.name``, if it has one.

    Every curated example carries this field, and it is the title the docs table
    and the walkthroughs use. Deriving the name from the filename instead turned
    ``Vega-Lite chained transforms`` into ``Vega lite chained transforms`` and
    ``Street-level computer vision`` into ``Street vision cv analysis`` (#148),
    so the spec wins and the filename is only a fallback.
    """
    if not isinstance(spec, dict):
        return None
    dataflow = spec.get("dataflow")
    name = dataflow.get("name") if isinstance(dataflow, dict) else None
    if isinstance(name, str):
        cleaned = name.strip()
        return cleaned or None
    return None


def _description_from_spec(spec: dict) -> Optional[str]:
    if not isinstance(spec, dict):
        return None
    dataflow = spec.get("dataflow")
    desc = dataflow.get("description") if isinstance(dataflow, dict) else None
    if isinstance(desc, str):
        cleaned = desc.strip()
        return cleaned or None
    return None


def _example_id(key: str) -> str:
    """The id of the shipped dataflow *key*: the same on every Curio, and at
    every start, so a link to one of them, or to its dashboard, goes on
    opening it. The shared guest's had it before Curio's account owned them
    (:func:`_give_way`)."""
    return str(uuid.uuid5(_EXAMPLES_NAMESPACE, key))


def _an_examples_id(project_id: str) -> bool:
    """Whether *project_id* was made from a shipped dataflow's key, one Curio
    ships no more among them: a version 5 uuid, where every dataflow an
    account makes gets a version 4 one (``backend_processes.dataflow_id_on``)."""
    try:
        return uuid.UUID(project_id).version == 5
    except ValueError:
        return False


def shipped_sources() -> dict[str, str]:
    """``project id -> source`` for every dataflow Curio ships.

    Derived, not stored: ``Project`` has no "this one shipped with Curio"
    column, and it does not need one - a shipped dataflow's id is ``uuid5`` of
    its key, so the map can be recomputed from ``docs/examples/`` whenever it
    is asked for. That is also what makes a duplicate or an imported copy the
    user's own: it has a fresh id.
    """
    return {_example_id(s.key): s.source for s in shipped_dataflows()}


class Seeded(NamedTuple):
    """What :func:`seed_curio` wrote: how many of the dataflows, and the
    folders of the datasets it copied into Curio's Data Catalog."""

    dataflows: int
    datasets: list


def seed_curio() -> Seeded:
    """Curio's own account and what it owns, put in place: the account, made
    when there is none, the packages its dataflows use, the dataflows
    (:func:`seed_example_projects`) and the datasets they declare
    (``datasets/seed.py``). What is there already as it ships is left alone.
    The startup work of a start with ``--with-examples`` (``server.py``)."""
    from utk_curio.backend.app.datasets import seed as datasets_seed
    from utk_curio.backend.app.packages import service as packages_service
    from utk_curio.backend.app.users import services as users_service

    account = users_service.ensure_curio_account()
    ukey = _user_dir_key(account)
    packages_service.ensure_user_packages_initialized(ukey)
    dataflows = seed_example_projects(account)
    # Without the store copy a dataset's ref still resolves for execution (the
    # hub row wins the catalog dedupe), but the Data palette has no title,
    # format or count to show.
    return Seeded(dataflows, datasets_seed.seed_example_datasets(ukey))


def _take_write_lock() -> bool:
    """Begin this session's transaction holding SQLite's write lock
    (``BEGIN IMMEDIATE``), so it waits on the busy timeout for the lock.

    The driver begins a transaction only at the first write, and a SAVEPOINT
    begins one without the lock. That one's reads pin a snapshot, and SQLite
    then refuses its write at once, without the busy handler, whenever another
    connection holds the lock or has committed since. Returns whether it began
    the transaction: one already open is left as it is, and so is any database
    that is not SQLite.
    """
    connection = db.session.connection()
    if connection.dialect.name != "sqlite":
        return False
    if connection.connection.dbapi_connection.in_transaction:
        return False
    connection.exec_driver_sql("BEGIN IMMEDIATE")
    return True


def seed_example_projects(curio, *, only_keys: Optional[Iterable[str]] = None) -> int:
    """Put the shipped dataflows in place in *curio*, Curio's own account,
    each as it ships; how many it wrote.

    Each file gets a deterministic project_id derived from its key, so
    re-running on the same set finds the rows it made, without ever colliding
    with user-created projects (which use random uuid4s). One that is in place
    as it ships is left alone, with its row, its saved outputs and the results
    its runs kept. One that is not, since Curio ships another file now or its
    own account changed it, is written again (:func:`_put_in_place`).

    What stands in the way goes first (:func:`_give_way`). *only_keys* limits
    the walk to those keys, and leaves the account's other dataflows.

    Each dataflow it writes is made with the account's agents in its lockfile,
    the ones Curio adds by default among them, in its one write, as a new
    dataflow is (``services.agents_for_new_dataflows``).
    """
    shipped = shipped_dataflows()
    if not shipped:
        logger.warning("No shipped dataflows under %s", examples_dir())
        return 0

    ukey = _user_dir_key(curio)
    seeded = 0
    wanted = set(only_keys) if only_keys is not None else None
    _give_way(
        curio, {_example_id(s.key) for s in shipped if wanted is None or s.key in wanted}, whole=wanted is None,
    )

    # The agents each dataflow the walk writes is made with: the account's,
    # the ones every account has by default among them. Asked before the walk
    # asks for SQLite's write lock: adding those defaults installs them into
    # every dataflow the account has, under each one's spec lock, which no
    # thread may wait for holding an uncommitted write (#909).
    agents = agents_for_new_dataflows(curio)

    # Tests first: "Recent activity" puts the newest row on top, so what is
    # seeded last leads a fresh gallery, and that should be the examples. The
    # accent stays keyed to the file's place in the list.
    in_seed_order = sorted(enumerate(shipped), key=lambda pair: pair[1].source != SOURCE_TEST)
    # One transaction for the whole walk, holding SQLite's write lock from its
    # start, so another writer waits for it instead of landing between two
    # examples (an account deleted mid-walk, say). Each example's SAVEPOINT
    # then keeps a failure to that example.
    began = retry_on_write_conflict(_take_write_lock)
    try:
        for i, entry in in_seed_order:
            if wanted is not None and entry.key not in wanted:
                continue
            json_path = entry.path
            try:
                spec = json.loads(json_path.read_text(encoding="utf-8"))
            except Exception:
                logger.exception("Failed to read example %s", json_path)
                continue

            stem = json_path.stem
            name = _name_from_spec(spec) or _name_from_stem(stem)
            # Keep the canvas title in sync with the project name so TrillGenerator
            # never falls back to "DefaultWorkflow". `name` is now the spec's own
            # `dataflow.name` whenever it has one, so this is a no-op for every
            # curated example and only fills in a name for a spec that lacks one.
            if isinstance(spec.get("dataflow"), dict):
                spec["dataflow"]["name"] = name
            # It is made with its agents.
            spec = seed_spec_with_agents(spec, agents)
            try:
                with db.session.begin_nested():
                    seeded += _put_in_place(
                        curio, ukey, _example_id(entry.key), spec, name=name,
                        description=_description_from_spec(spec), accent=_ACCENT_CYCLE[i % len(_ACCENT_CYCLE)],
                    )
            except Exception:
                logger.exception("Failed to seed example %s", stem)
    except BaseException:
        # End what the walk began, rather than hold the lock until teardown.
        db.session.rollback()
        raise

    if seeded or began:
        db.session.commit()

    return seeded


def _as_it_ships(stored: dict, spec: dict) -> bool:
    """Whether *stored*, a dataflow as it is now, is *spec*, what it ships
    as: its history aside, and read as a stored dataflow is
    (``saved_joins.converted_spec``)."""
    def read(whole: dict) -> dict:
        return {key: value for key, value in whole.items() if key not in storage.HISTORY_KEYS}

    return doc_mapping.same(read(stored), read(saved_joins.converted_spec(spec)))


def _put_in_place(
    curio, ukey: str, project_id: str, spec: dict, *, name: str, description: Optional[str], accent: str,
) -> bool:
    """Write the shipped dataflow *project_id* as it ships, *spec*, and its row
    under *name*, *description* and *accent*, unless they are there so
    already; whether either was written.

    Written over one that is there, it keeps that one's row, so its place in a
    gallery, the results its runs kept, which are told by what made them, and
    the saved output of each node *spec* leaves with the code it had, by the
    rule of a save that names none (``services._kept_when_unsent``). It keeps
    none of the history of what it replaces."""
    project = db.session.get(Project, project_id)
    stored = dataflow_docs.read(ukey, project_id) if project is not None else None
    in_place = stored is not None and _as_it_ships(stored, spec)
    shown = {
        "name": name, "description": description, "thumbnail_accent": accent,
        "folder_path": str(storage.project_dir(ukey, project_id)),
    }
    if project is None:
        project = Project(id=project_id, user_id=curio.id, slug=repo._unique_slug(curio.id, _slugify(name)), **shown)
        db.session.add(project)
    elif in_place and all(getattr(project, field) == value for field, value in shown.items()):
        return False
    else:
        for field, value in shown.items():
            setattr(project, field, value)
        project.slug = repo._unique_slug(curio.id, _slugify(name), exclude_id=project_id)
        if not in_place:
            project.spec_revision = (project.spec_revision or 0) + 1
    db.session.flush()
    if in_place:
        return True

    stays = _kept_when_unsent(stored, spec, ukey) if stored is not None else (lambda node_id: False)
    outputs = [
        entry for entry in (storage.read_manifest(ukey, project_id) or {}).get("outputs") or []
        if isinstance(entry, dict) and entry.get("node_id") and stays(entry["node_id"])
    ]
    storage.drop_history(ukey, project_id)
    history.drop(ukey, project_id)
    dataflow_docs.create(ukey, project_id, spec, dataflow_docs.by_curio(ukey, "seed"))
    storage.write_manifest(
        ukey, project_id, project.spec_revision, [], name=name, description=description, thumbnail_accent=accent,
    )
    if outputs:
        storage.record_outputs(ukey, project_id, outputs)
    return True


def _give_way(curio, ids: set[str], *, whole: bool) -> None:
    """Remove what stands where the dataflows *ids* go, each with its folder
    and the results its runs kept.

    The shared guest's account owned the shipped dataflows before Curio's did,
    under the same ids, which are every account's in one table: those go. With
    *whole*, so do the ones the guest has that Curio shipped once and ships no
    more, and what Curio's account holds that Curio does not ship. Nothing else
    of the guest's goes: its own dataflows are a local user's. Committed before
    the walk, which takes those ids."""
    from utk_curio.backend.app.common.user_storage import user_key_segment, users_base
    from utk_curio.backend.app.runs import kept

    guest = visitor_copies.guest_account()
    going = Project.query.filter(Project.id.in_(ids), Project.user_id != curio.id).all()
    if whole:
        shipped_once = repo.list_for_user(guest.id) if guest is not None else []
        going += [row for row in shipped_once if row.id not in ids and _an_examples_id(row.id)]
        going += [row for row in repo.list_for_user(curio.id) if row.id not in ids]
    media: list = []
    for row in going:
        media += kept.dataflow_media(row.id)
        storage.delete_tree(_owner_user_dir_key(row), row.id)
        db.session.delete(row)
    if going:
        logger.info("Removed %d dataflow(s) from where Curio's go", len(going))
        db.session.commit()
        kept.forget_kept_media(media)
    # And the folder of one whose row is gone, which the start would read back
    # as the guest's (services.reconcile_guest_projects). A hosted guest's
    # copy, whose id is made so too, says what it copies.
    projects = users_base() / user_key_segment(GUEST_KEY) / "projects"
    for folder in list(projects.iterdir()) if projects.is_dir() else ():
        shipped = folder.name in ids or (whole and _an_examples_id(folder.name))
        if shipped and not (folder / visitor_copies.VISITOR_FILE).is_file():
            storage.delete_tree(GUEST_KEY, folder.name)
