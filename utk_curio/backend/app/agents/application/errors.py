"""The application-layer error every agent use case raises, which routes map to a JSON status, and the
refusal of a tool's call, which the model reads.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

from typing import Optional


class AgentServiceError(Exception):
    """Service-layer error carrying an HTTP status for the route layer."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Refused(Exception):
    """Nothing is read, or written: *text* says why, a refusal of the call's
    parameters when *params*, and *card* is what the chat shows of it, None
    for nothing."""

    def __init__(self, text: str, *, params: bool = False, card: Optional[dict] = None):
        super().__init__(text)
        self.text = text
        self.params = params
        self.card = card
