"""The application-layer error every agent use case raises; routes map it to a JSON status.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations


class AgentServiceError(Exception):
    """Service-layer error carrying an HTTP status for the route layer."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class PlanBusy(AgentServiceError):
    """A run refused because the plan or the node runs something now: a
    Build & validate or a Step, a row's Solve, a validation, Solve this node
    (409). The same run may start once that one ends, so its answer says so
    (``busy``): a tab that started it for a pick's go-on waits its turn."""

    busy = True

    def __init__(self, message: str):
        super().__init__(message, 409)
