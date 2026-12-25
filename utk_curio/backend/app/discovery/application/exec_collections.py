"""Where the files of each collection a node's code reads are, for one execution.

Shared by ``/processPythonCode`` and the agent runtime's runs through a node
(``execution/runner.run_through_node``), so a node that calls
``curio_load_collection("<id>")`` reads the same files on Play, on a node run and
under Solve's validation.
"""
from __future__ import annotations

from dataclasses import dataclass

from utk_curio.backend.app.datasets.domain.code_refs import (
    MAX_DATASET_IDS,
    collection_ids_in_code,
)
from utk_curio.backend.app.datasets.domain.manifest import is_photo_of_tiles
from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound, SourceNotFound


def resolve_exec_collections(
    code: str, user_key: str | None, *, user=None, dataflow_id: str | None = None,
    kept: str | None = None,
) -> tuple[dict, str | None]:
    """Where the files of each collection *code* reads are, for this execution.

    Returns ``({datasetId: {root, objects, kind}}, media_dir)``. A folder
    collection's files are read in place under ``root``, and so are those of
    a bucket this deployment mounts (with ``tail``, or ``unavailable`` while
    its mount is down: :func:`resolve_collections`); another bucket
    collection's cached copies sit in ``objects``. ``media_dir`` is the run's
    own folder, where a node may write the frames or clips it derives
    (:func:`media_dir_for`). *user* is the account's ``User`` row, which
    the Data Catalog needs to find the collection. Fail-open like dataset
    paths: the injected ``curio_load_collection`` raises a clear error for anything
    missing.

    *dataflow_id* is the dataflow the run is of. Its owner and an editor the
    owner invited read the collections it lists, from the owner's store, as
    they read its datasets (``DiscoveryService.collection``): such a
    collection's cached copies are the owner's, read where her store keeps
    them (``DiscoveryService.collection_store``). Anyone else reads what a run
    that names no dataflow reads.

    *kept* names the run's folder (``media_dirs.kept_media_name``), a fresh
    one when it is not given (:func:`media_dir_for`).
    """
    if not user_key:
        return {}, None
    try:
        media_dir = media_dir_for(user_key, kept=kept)
        ids = collection_ids_in_code(code, limit=MAX_DATASET_IDS)
        if not ids:
            return {}, media_dir
        return resolve_collections(ids, user_key, user=user, dataflow_id=dataflow_id), media_dir
    except Exception as e:  # noqa: BLE001 - resolution must never fail the execution
        print(f"[exec] collection resolution failed: {e}", flush=True)
        return {}, None


def media_dir_for(user_key: str | None, *, kept: str | None = None) -> str | None:
    """The run's own folder, where a node run under *user_key* writes the
    frames, clips and overlays it derives (``media_dirs.derived_root``),
    named *kept* (``media_dirs.kept_media_name``), or afresh, after a session
    made for this run alone, when no name is given: never after the sign-in,
    since the URLs of the rows it derives name the folder. None with no key.
    Every node gets one, not only one that loads a collection: a node
    downstream of a Data Loading node writes the frames or the mosaic, and
    never names the collection itself. A run that serves a hosted guest, in
    their request or on a thread of its own (``visitor_copies.media_visitor``),
    has its folder in that guest's own, which the media route reads for that
    guest alone: a step of their own copy's or own new dataflow's dashboard
    among them. A step of any other dashboard serves none: its folder is that
    of the dataflow's owner, Curio's account for an example, and its kept
    output serves every visitor."""
    if not user_key:
        return None
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.common.kept_sessions import new_session_id

    name = kept if kept is not None else media_dirs.kept_media_name(new_session_id())
    return str(media_dirs.derived_root(user_key, run_visitor(user_key), kept=name))


def run_visitor(user_key: str) -> str | None:
    """The hosted guest in whose own folder a run under *user_key* has its
    folder (:func:`media_dir_for`): the guest it serves, in their request or
    on a thread of its own (``visitor_copies.media_visitor``)."""
    from utk_curio.backend.app.projects import visitor_copies

    return visitor_copies.media_visitor(user_key)


def visitors_run(user_key: str | None, *, dataflow_id: str | None = None, viewers_step: bool = False) -> bool:
    """Whether a run under *user_key* is a hosted guest's, marked for the
    sandbox to run as the hosted guests' own system account
    (``isolation/accounts.py``'s ``VISITORS``), apart from the shared guest
    account (:func:`visitor_field`): every run under that
    account on a Curio started with ``--deploy``, whoever it serves, but the
    steps of the dashboard of a dataflow the account itself owns
    (*viewers_step*, of a dataflow *dataflow_id* that is neither a hosted
    guest's copy nor their own new dataflow, ``visitor_copies.is_copy``),
    which run that dataflow's code for every visitor as the account. A run of
    any other account is its own, a step of an example's dashboard among them,
    which is Curio's."""
    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import GUEST_KEY

    if user_key != GUEST_KEY or config.CURIO_NO_AUTH:
        return False
    if not viewers_step:
        return True
    from utk_curio.backend.app.projects import visitor_copies

    return visitor_copies.is_copy(dataflow_id)


def visitor_field(user_key: str | None, *, dataflow_id: str | None = None, viewers_step: bool = False) -> dict:
    """What the body of a run under *user_key* sent to the sandbox's
    ``/exec`` or ``/execJs`` holds to say it is a hosted guest's
    (:func:`visitors_run`): ``{"visitor": True}``, else nothing."""
    return {"visitor": True} if visitors_run(user_key, dataflow_id=dataflow_id, viewers_step=viewers_step) else {}


def read_account(user_key: str | None, *, dataflow_id: str | None = None, viewers_step: bool = False) -> str | None:
    """The account a read of what a run under *user_key* made is made for,
    as ``sandbox_client.sandbox_request`` names it: the hosted guests' own
    (``accounts.VISITORS_KEY``) for a hosted guest's run (:func:`visitors_run`,
    *dataflow_id* and *viewers_step* as for that run), so the read opens
    what their runs wrote, as their runs do; else *user_key*."""
    from utk_curio.sandbox.isolation import accounts

    if visitors_run(user_key, dataflow_id=dataflow_id, viewers_step=viewers_step):
        return accounts.VISITORS_KEY
    return user_key


def read_account_for(user) -> str | None:
    """The account a read made for the account *user* is made for, on any
    thread, one that serves no request among them: :func:`read_account` of
    the key its node runs name it by (``node_exec.exec_user_key``), the
    hosted guests' own for a hosted guest; None with no account, a read of
    no account's."""
    from utk_curio.backend.app.execution.node_exec import exec_user_key

    return read_account(exec_user_key(user))


@dataclass(frozen=True)
class FoundCollection:
    """The collection *id* as an account reads it (:func:`found_collections`):
    *item*, what the Data Catalog says of it, *manifest*, the source its
    files are in, and *service*, the ``DiscoveryService`` that found it."""

    id: str
    item: dict
    manifest: object
    service: object

    @property
    def store(self) -> str:
        """The key of the store that holds it: the account's, or, for one an
        editor reads through a dataflow, the dataflow owner's
        (``DiscoveryService.collection_store``)."""
        return self.service.collection_store(self.item)


def found_collections(ids, user_key: str, *, user=None, dataflow_id: str | None = None, strict: bool = False):
    """A :class:`FoundCollection` for each of *ids* that is a collection the
    account reads, one after another: its own, and those a dataflow
    *dataflow_id* it owns or was invited to edit lists. An id that is none of
    them, or whose source is not there, is left out. So is one whose lookup
    fails, as on a busy database, which the node that loads it reports as one
    that is missing; with *strict* that error is raised, for a caller that
    takes an id left out for one the account may not read. One lookup per id,
    through the Data Catalog, which asks the database."""
    from utk_curio.backend.app.discovery.service import DiscoveryService

    service = DiscoveryService(user_key, user=user, dataflow_id=dataflow_id)
    for dataset_id in ids:
        try:
            item, manifest = service.collection(dataset_id)
        except (ResourceNotFound, SourceNotFound):
            continue
        except Exception:  # noqa: BLE001 - one missing collection is its node's error
            if strict:
                raise
            continue
        yield FoundCollection(dataset_id, item, manifest, service)


def resolve_collections(
    ids: list[str], user_key: str, *, user=None, dataflow_id: str | None = None, found: dict | None = None,
    strict: bool = False,
) -> dict:
    """``{datasetId: {root, objects, kind}}`` for each of *ids* that is a
    collection, as :func:`resolve_exec_collections` gives it to a run under
    *user_key*. An id that is no collection the account reads is left out,
    and *strict* raises the error of a lookup that fails
    (:func:`found_collections`). *found*, when given, is filled with each
    :class:`FoundCollection`, by id.

    A bucket this deployment mounts is read in place: its ``root`` is its
    mount's folder, and ``tail`` what each file's path there starts with
    before its relpath (``domain/bucket_mount.py``). While its mount is down
    it has ``unavailable``, why, which ``curio_load_collection`` raises; its
    copies cached before are not read.

    A photo kept as map tiles has its ``kind`` alone: its row names no file, so
    no mount is looked for and no folder is made for it."""
    from utk_curio.backend.app.discovery.application import bucket_mount_sources, cache_collection
    from utk_curio.backend.app.discovery.infrastructure import storage

    out = {}
    for collection in found_collections(ids, user_key, user=user, dataflow_id=dataflow_id, strict=strict):
        manifest = collection.manifest
        entry = {"kind": (collection.item.get("collection") or {}).get("kind")}
        if is_photo_of_tiles(collection.item.get("collection")):
            # Its one row names no file: its tiles come with a run's request.
            out[collection.id] = entry
            if found is not None:
                found[collection.id] = collection
            continue
        mount = None if manifest.provider.type == "folder" else bucket_mount_sources.ensure(manifest)
        if manifest.provider.type == "folder":
            entry["root"] = str(storage.storage_root(manifest))
        elif mount is not None and mount.mounted:
            entry["root"] = str(mount.folder)
            entry["tail"] = mount.tail
        elif mount is not None and mount.state == "down":
            entry["unavailable"] = mount.reason or "its mount is down"
        else:
            # The cached copies are where the collection's store keeps
            # them; a store other than the run's is read, never made into.
            store_key = collection.store
            entry["objects"] = str(
                cache_collection.objects_dir(store_key, collection.id, create=store_key == user_key)
            )
        out[collection.id] = entry
        if found is not None:
            found[collection.id] = collection
    return out


def resolve_spec_collections(
    spec_dict: dict | None, user_key: str | None, *extra: str | None, user=None,
    dataflow_id: str | None = None,
) -> tuple[dict, str | None]:
    """:func:`resolve_exec_collections` for every node's code in *spec_dict*,
    as a run writes it (``node_run_code``: a dataset widget may hold a
    collection's id), plus *extra* (a candidate not yet in the spec), for a
    run of the dataflow *dataflow_id*.

    *user* is the account's ``User`` row. A caller on a thread of its own
    (Solve's validation, a node run's worker) passes the one it captured in
    the request; without it, the request's user is used when there is one.
    """
    from utk_curio.backend.app.execution.code_references import node_run_code

    codes = [node_run_code(n) for n in ((spec_dict or {}).get("dataflow") or {}).get("nodes") or [] if isinstance(n, dict)]
    codes.extend(str(c or "") for c in extra)
    if user is None:
        try:
            from flask import g, has_request_context

            user = getattr(g, "user", None) if has_request_context() else None
        except Exception:  # noqa: BLE001 - no Flask, no user
            user = None
    return resolve_exec_collections("\n".join(codes), user_key, user=user, dataflow_id=dataflow_id)
