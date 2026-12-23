"""Who started a run: whose turn and whose day it takes at a service every
account shares, as ``NodeRun.started_by`` names them (``common/asker.py``).

Every place that makes a run asks here, and nothing a request's body holds is
read for it. A signed-in account is its store's key. A hosted guest, whose
account every guest shares, and a visitor at a dashboard are the address their
requests come from. Nobody known is None, and never the owner of the dataflow
the run is of.
"""

from __future__ import annotations

from utk_curio.backend.app.common.asker import ACCOUNT, ADDRESS, Asker


def of(user) -> Asker | None:
    """Who a run made for *user* is started by: their account, or for a
    hosted guest the address their request comes from, on a thread of its own
    too (``visitor_copies.current_address``). None with no account, and for a
    hosted guest whose address is not known."""
    from utk_curio.backend.app.discovery.application.exec_collections import visitors_run
    from utk_curio.backend.app.execution.node_exec import exec_user_key
    from utk_curio.backend.app.projects import visitor_copies

    key = exec_user_key(user)
    if not key:
        return None
    if visitors_run(key):
        return at(visitor_copies.current_address())
    return Asker(ACCOUNT + key, False)


def at(address: str | None) -> Asker | None:
    """The visitor whose requests come from *address*, who a dashboard's
    step is started by, whoever owns the dashboard. None when it is not
    known."""
    if not isinstance(address, str) or not address.strip():
        return None
    return Asker(ADDRESS + address.strip(), True)


__all__ = ["at", "of"]
