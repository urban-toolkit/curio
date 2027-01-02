"""``curio_load_runs(setup)``: what a server has of the runs of a setup, for the
code of a node.

Node code has no network. The backend reads the call in the code, asks the
server the input names and downloads the files of the runs before the node
starts (``backend/app/execution/run_servers.py``), and the sandbox puts them
into a folder of the run's own (``staging.stage_server_runs``). The function
finds that folder by the setup it is given, so an input the code changed first
finds none.
"""

from __future__ import annotations

from typing import Callable

from utk_curio.common import server_runs


def make_load_runs(folders: dict | None) -> Callable[[dict], str]:
    """``curio_load_runs`` for one run of a node, with the folder of each setup
    it asked about by the setup's digest (*folders*)."""

    def curio_load_runs(setup):
        """The folder with the runs of *setup*, an input of the node."""
        try:
            folder = (folders or {}).get(server_runs.digest(setup["server"], setup["ensemble"]))
        except Exception:  # noqa: BLE001 - no setup, whatever it is
            folder = None
        if folder is None:
            raise ValueError(server_runs.NO_INPUT)
        return folder

    return curio_load_runs
