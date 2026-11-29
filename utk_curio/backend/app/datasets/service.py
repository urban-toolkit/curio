"""Public facade for the dataset catalog service layer.

The implementation lives in the layered subpackages (``application``,
``repositories``, ``domain``). This module is the single stable entry point:
external callers import the service API from here rather than from the internal
layer modules.
"""

from __future__ import annotations

import logging

from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
from utk_curio.backend.app.datasets.domain.computed import ComputedDatasetIndexer
from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
from utk_curio.backend.app.datasets.repositories.local import LocalDatasetRepository
from utk_curio.backend.app.datasets.repositories.registry import DatasetRegistryRepository

# Private helper kept for tests (imported here as the stable ``service`` entry point).
from utk_curio.backend.app.datasets.domain.provenance import (
    computed_output_format as _computed_output_format,
)

logger = logging.getLogger(__name__)

#: What is told of a dataset Add to project added to a dataflow: each called
#: with the dataflow's id, in the request that added it. The agents register
#: theirs (``agents/routes/attachments.py``): a loader whose Dataset Finder
#: found no usable source waits for another search no more, since a dataset
#: of its dataflow is tied to it.
_added_hooks: list = []


def when_added_to_a_dataflow(hook) -> None:
    """Call *hook* with the dataflow's id each time Add to project adds a
    dataset to a dataflow (:func:`tell_added_to_a_dataflow`), once however
    often it is registered."""
    if hook not in _added_hooks:
        _added_hooks.append(hook)


def tell_added_to_a_dataflow(dataflow_id: str) -> None:
    """Tell :func:`when_added_to_a_dataflow`'s hooks that a dataset was added
    to the dataflow *dataflow_id*. A hook that fails never fails the add,
    which stands: the next Solve or Resume finds what it would have found."""
    for hook in list(_added_hooks):
        try:
            hook(dataflow_id)
        except Exception:  # noqa: BLE001 - the add stands whether or not it was told
            logger.exception("what was added to dataflow %s could not be told", dataflow_id)


__all__ = [
    "ComputedDatasetIndexer",
    "DatasetCatalogError",
    "DatasetCatalogService",
    "DatasetPreviewService",
    "DatasetRegistryRepository",
    "InstalledDatasetRepository",
    "LocalDatasetRepository",
    "_computed_output_format",
    "tell_added_to_a_dataflow",
    "when_added_to_a_dataflow",
]
