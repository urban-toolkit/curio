"""The files the examples read that a start with ``--with-examples`` downloads
beside its running servers, their models' weights most of all.

``packages/application/example_downloads.py`` finds and downloads them. The
launcher asks for them, not a backend: a start has one launcher however many
backends it runs, and no reloader restarts it in the middle of a download.
"""

import threading

from utk_curio.cli import backend_group
from utk_curio.cli.dependencies import _seeds_examples, _skip_dep_install
from utk_curio.cli.logs import log_always, log_warning
from utk_curio.common import env_flags


def start_example_downloads(servers) -> bool:
    """On a start with ``--with-examples``, begin them on a thread of their
    own, which no server waits for and which ends with the launcher. Whether
    they began.

    They come once each of *servers*, ``(host, port)``, answers: after the
    backend put the examples and their datasets in place, and after the
    sandbox looked through the weights' folder. A test rig downloads nothing,
    nor does a start that takes its environment as it is
    (``CURIO_SKIP_DEP_INSTALL``)."""
    if not _seeds_examples() or _skip_dep_install() or env_flags.testing():
        return False
    threading.Thread(target=_download, args=(tuple(servers),), name="example-downloads", daemon=True).start()
    return True


def _download(servers) -> None:
    for host, port in servers:
        if not backend_group._answers("", backend_group._reach(host), int(port), None):
            return  # the launcher is stopping, or that server never came up
    # Here, not at the top: the launcher keeps its backend imports lazy.
    from utk_curio.backend.app.packages.service import download_for_examples

    try:
        download_for_examples(
            say=lambda text: log_always(f"[Examples] {text}"), warn=lambda text: log_warning(f"[Examples] {text}"),
        )
    except Exception as exc:  # noqa: BLE001 - the servers run without them, and a first use downloads each
        log_warning(f"[Examples] Could not download what the examples need ahead of their first run: {exc}")
