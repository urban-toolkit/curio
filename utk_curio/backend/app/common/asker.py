"""Who something is asked for, when it is asked of a service every account
shares: the person whose turn and whose day it takes, and whether they are a
visitor.

A run on the server and a dashboard's step may each be made for someone the
store's key does not name, so whoever starts the work says who it is for, once,
and the answer goes with it from process to process.
"""

from __future__ import annotations

from dataclasses import dataclass

#: What a person's name starts with: an account is named by its store's key,
#: anyone else by the address their requests come from.
ACCOUNT = "account:"
ADDRESS = "address:"


@dataclass(frozen=True)
class Asker:
    """The *person* something is asked for, ``account:<store key>`` or
    ``address:<address>``, and whether they are a *visitor*: a hosted guest, or
    someone at a dashboard that is not theirs."""

    person: str
    visitor: bool

    def to_json(self) -> dict:
        return {"person": self.person, "visitor": self.visitor}

    @classmethod
    def from_json(cls, doc: dict) -> "Asker":
        """The asker :meth:`to_json` wrote."""
        return cls(doc["person"], doc["visitor"])


__all__ = ["ACCOUNT", "ADDRESS", "Asker"]
