"""Who something is asked for, when it is asked of a service every account
shares: the person whose turn and whose day it takes, and whether they are a
visitor.

A run on the server, a dashboard's step and a page's picture may each be made
for someone the store's key does not name, so whoever starts the work says who
it is for, once, and the answer goes with it from process to process.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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

    def __post_init__(self) -> None:
        if not isinstance(self.person, str) or not any(
            self.person.startswith(kind) and self.person[len(kind):].strip() for kind in (ACCOUNT, ADDRESS)
        ):
            raise ValueError(f"a person is {ACCOUNT}<store key> or {ADDRESS}<address>, not {self.person!r}")
        if not isinstance(self.visitor, bool):
            raise ValueError(f"whether a person is a visitor is yes or no, not {self.visitor!r}")

    def to_json(self) -> dict[str, Any]:
        return {"person": self.person, "visitor": self.visitor}

    @classmethod
    def from_json(cls, doc: Any) -> "Asker":
        """The asker :meth:`to_json` wrote; ``ValueError`` for anything else."""
        if not isinstance(doc, dict):
            raise ValueError(f"an asker is an object with a person and a visitor, not {doc!r}")
        return cls(doc.get("person"), doc.get("visitor"))


__all__ = ["ACCOUNT", "ADDRESS", "Asker"]
