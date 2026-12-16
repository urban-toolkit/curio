"""Dataset catalog exceptions."""


class DatasetCatalogError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class ListedNotDated(DatasetCatalogError):
    """An add whose dataflow lists the dataset, and whose write of the
    dataflow's row, its updated date, which follows, SQLite refused for no
    room or an input or output error: 503, in words that say the dataset is
    listed, that the date could not be written now, and SQLite's reason
    (``mutations._row_written_now``). The dataset is added all the same, so
    an owner's Apply that meets it lands (``editor_requests.added_anyway``)."""

    def __init__(self, message: str):
        super().__init__(message, 503)


class RemovedNotDated(DatasetCatalogError):
    """A removal from a dataflow whose list no longer holds the dataset, and
    whose write of the dataflow's row, its updated date, which follows,
    SQLite refused for no room or an input or output error: 503, in words
    that say the dataset was removed, that the date could not be written
    now, and SQLite's *reason* (``CatalogMutations.uninstall_dataset``). The
    dataset is removed all the same, and what a removal deletes with it is
    deleted."""

    def __init__(self, message: str, reason: str):
        super().__init__(message, 503)
        self.reason = reason


class DatasetFileUnavailable(DatasetCatalogError):
    """A shipped dataset's data file that the pip package leaves out could
    not be downloaded (``infrastructure/left_out_files.py``). The message says
    what failed and how to get the file."""

    def __init__(self, message: str):
        super().__init__(message, 502)
