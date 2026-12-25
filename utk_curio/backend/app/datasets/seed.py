"""Provision the datasets the seeded example dataflows declare they need.

The counterpart to :mod:`utk_curio.backend.app.packages.seed`, and deliberately
shaped the same way. An example dataflow declares its node packages in
``dataflow.packages`` and its datasets in ``dataflow.datasets``; the committed
spec is the source of truth in both cases, and the seeder is purely a
*provisioning* step that makes the declaration real on this machine.

WHY A COPY IS NEEDED AT ALL
---------------------------
A ``dataflow.datasets`` ref on its own is *almost* enough for a dataset that
ships in the committed catalog. ``CatalogListing.list_catalog`` also yields a
hub row for it, that row outranks the ref row in ``domain/dedup.py``, and the
merge lifts ``installed: True`` off the loser - so the drawer, preview, export
and ``curio_data_path()`` execution all work with no copy anywhere.

The Data palette is the exception, and it is the reason this module exists. It
queries with ``includeHub: false``, which skips ``registry.list_items()``
entirely, so there is no hub row to merge with and the only row is the
placeholder ``InstalledDatasetRepository.list_items`` builds in its ``except``
branch. That row still passes ``isUserInstalledDataset`` (the placeholder sets
``installed=True``) and therefore renders, but it renders from nothing: the
title falls back to the raw ``dirName``, the format chip says ``csv`` for every
dataset because a lean ref carries no ``format``, and there is no row or feature
count. Copying the dataset into the user's store is what makes the palette show
a real name, a real format and a real size.

WHAT THIS DOES NOT DO
---------------------
It does not write the ``dataflow.datasets`` ref: that is committed in the
example JSON, and ``projects/seed.py`` writes the spec verbatim. Calling the
full ``mutations.install_dataset`` here would need an app plus DB context and a
committed ``Project`` row, and its ref write would be put back as shipped by
``seed_example_projects`` on the next boot
anyway.
"""
from __future__ import annotations

import json
import logging
import os
from typing import NamedTuple

logger = logging.getLogger(__name__)


class Provisioned(NamedTuple):
    """What a provisioning did: the directory names it copied, and the words
    of each dataset whose files could not be copied
    (``carry.not_copied_words``), which an open's answer says."""

    seeded: list[str]
    not_copied: list[str]


def example_dep_dataset_dirs() -> tuple[str, ...]:
    """Dataset directory names the seeded dataflows declare they need.

    Walks every shipped dataflow (``projects/shipped.py``) and unions each
    spec's ``dataflow.datasets`` refs, returning their ``dirName``s sorted - so
    the seeder provisions exactly the datasets the seeded dataflows reference,
    with no hardcoded allowlist to keep in sync. The direct analogue of
    ``packages/seed.py::example_dep_package_ids``.

    A dataset nothing declares stays out of every ``--with-examples`` /
    ``--deploy`` boot simply by not appearing in a lockfile; users add it from
    the Data Catalog drawer when they want it.
    """
    from utk_curio.backend.app.projects.shipped import shipped_dataflows

    dir_names: set[str] = set()
    for json_path in (s.path for s in shipped_dataflows()):
        try:
            spec = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
        declared = dataflow.get("datasets") if isinstance(dataflow, dict) else None
        if not isinstance(declared, list):
            continue
        for ref in declared:
            if not isinstance(ref, dict):
                continue
            dir_name = ref.get("dirName")
            # Only folder-based refs can be provisioned from the committed
            # catalog. A legacy fat ref (no ``dirName``) describes a computed or
            # loose imported file that has no catalog directory to copy from.
            if isinstance(dir_name, str) and "@" in dir_name:
                dir_names.add(dir_name)
    return tuple(sorted(dir_names))


def seed_example_datasets(user_key: str) -> list[str]:
    """Copy every example-declared catalog dataset into *user_key*'s store.

    Returns the directory names actually copied (an already-complete install is
    skipped, so a steady-state boot returns ``[]``).

    Safe to call repeatedly and outside a request:
    ``install_dataset_from_catalog`` returns early when the destination's data
    file is already present, treats a partial copy as missing and starts fresh,
    and its dataset-index write goes through ``safe_upsert_from_dir``, a pure
    accelerator that never raises and that ``index.reconcile`` repairs anyway.

    One dataset failing must not cost the others: a missing or unreadable
    catalog directory is logged and skipped, exactly as the package seeder
    tolerates a fixture it cannot copy.
    """
    return _install_missing(user_key, example_dep_dataset_dirs()).seeded


def _install_missing(user_key: str, dir_names: tuple[str, ...]) -> Provisioned:
    """Copy each of *dir_names* into *user_key*'s store unless already
    complete. One whose files could not be copied keeps none of them, and
    its words are kept for the caller to say."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.install.installer import (
        InstallerError,
        install_dataset_from_catalog,
    )

    seeded: list[str] = []
    not_copied: list[str] = []
    for dir_name in dir_names:
        # Asked before the install so the return value distinguishes real work
        # from a no-op; the install itself is idempotent either way, so this only
        # decides what gets reported and logged.
        already_complete = _is_complete(user_key, dir_name)
        try:
            install_dataset_from_catalog(user_key, dir_name)
        except InstallerError as exc:
            words = carry.not_copied_words(exc)
            if words:
                not_copied.append(words)
            logger.warning(
                "Example dataset %s could not be provisioned for user_key=%s; "
                "it stays browsable from the hub but will not appear in the "
                "Data palette",
                dir_name,
                user_key,
                exc_info=True,
            )
            continue
        except Exception as exc:  # noqa: BLE001 - seeding must never block startup
            words = carry.not_copied_words(exc)
            if words:
                not_copied.append(words)
            logger.warning(
                "Unexpected failure provisioning example dataset %s for "
                "user_key=%s",
                dir_name,
                user_key,
                exc_info=True,
            )
            continue
        if not already_complete:
            seeded.append(dir_name)
    return Provisioned(seeded, not_copied)


def _is_complete(user_key: str, dir_name: str) -> bool:
    """Whether the store already holds a *usable* copy of this dataset.

    Deliberately the same rule ``install_dataset_from_catalog`` applies when it
    decides to skip: the data file must be present, not merely the manifest. A
    previous interrupted copy can leave the manifest behind with no bytes under
    it, and the installer repairs that - so checking only ``manifest.json``
    (as ``installer._is_installed`` does, for its own different purpose) would
    report the repair as a no-op.
    """
    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    try:
        store = dataset_dir(user_key, dir_name)
        manifest = load_dataset_manifest(store)
    except Exception:  # noqa: BLE001 - unreadable means "not usable", i.e. redo it
        return False
    return (store / manifest.data_file).is_file()


def dataflow_dataset_dirs(spec: dict | None) -> tuple[str, ...]:
    """The catalog dataset directories *one* dataflow spec declares it needs."""
    dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
    declared = dataflow.get("datasets") if isinstance(dataflow, dict) else None
    if not isinstance(declared, list):
        return ()
    dir_names = {
        ref["dirName"]
        for ref in declared
        if isinstance(ref, dict)
        and isinstance(ref.get("dirName"), str)
        and "@" in ref["dirName"]
    }
    return tuple(sorted(dir_names))


def _in_the_catalog(dir_name: str) -> bool:
    """Whether the Data Catalog has the dataset *dir_name*, for a copy to be
    made of it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root

    return os.path.isdir(catalog_root() / dir_name)


def ensure_dataflow_datasets_installed(user_key: str, spec: dict | None) -> list[str]:
    """Provision the datasets *this* dataflow declares, into *user_key*'s store,
    and return the words of each whose files could not be copied, which the
    open's answer says (``files_not_copied``).

    Called from ``load_project``, which is where a real authenticated user first
    touches the dataset system: the startup seeder only ever covers Curio's own
    account, so without this an owner opening a copy of an example, or a hosted
    guest opening one of Curio's, finds an empty
    store and the Data palette renders ``dirName``-titled placeholder rows with a
    wrong ``csv`` chip and no counts. Same hook, and the same reason, as
    ``packages/services.py::ensure_user_packages_initialized``. A hosted guest's
    copy made before they open the dataflow asks too
    (``projects/visitor_copies.py``).

    Scoped to the opened dataflow rather than to every example-declared dataset,
    which matters on both counts:

    * **Cost.** This runs inside a project-open request. Provisioning the whole
      example set would copy tens of megabytes there, on the first open of *any*
      project - including one that references no datasets at all.
    * **Semantics.** "Adding a dataset is always scoped to one dataflow"
      (docs/DATA-CATALOG.md). Opening one example should not deposit five other
      examples' data in your store.

    Only a dataset the Data Catalog has can be provisioned. A ref to something
    else (a file or a collection the user brought, a computed output, a dataset
    imported on another machine) is left alone, and nothing is logged of it: the
    catalog listing reports it as it always has.
    """
    dir_names = dataflow_dataset_dirs(spec)
    if not dir_names:
        return []
    try:
        provisioned = _install_missing(user_key, tuple(filter(_in_the_catalog, dir_names)))
    except Exception:  # noqa: BLE001 - seeding must never block a project request
        logger.warning(
            "Dataflow dataset provisioning failed for user_key=%s", user_key,
            exc_info=True,
        )
        return []
    if provisioned.seeded:
        logger.info(
            "Provisioned %d dataset(s) for user_key=%s: %s",
            len(provisioned.seeded),
            user_key,
            ", ".join(provisioned.seeded),
        )
    return provisioned.not_copied
