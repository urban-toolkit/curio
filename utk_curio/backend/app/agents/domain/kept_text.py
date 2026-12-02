"""What the agents keep or show of a longer text: the one rule for a cut of
a kept or shown text (``redaction.kept_cut``), and the line kept in place
of a text that holds more than white space when that cut keeps only white
space of it."""

from __future__ import annotations

from collections.abc import Mapping

from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.common import redaction


def kept(
    text: object, keys: Mapping[str, str] | None, limit: int, *, end: bool = False, anew: bool = False,
) -> str:
    """At most *limit* characters of *text*, its start, or its end with
    *end*, cut by the one rule for a kept or shown text
    (``redaction.kept_cut``): holding none of *keys*, those of the run the
    text tells of, or with *anew*, for a text kept before, those looked up
    since. A text that holds more than white space, of which that cut
    keeps only white space, is kept as the message ``kept-text.unbroken``,
    which says how many characters it holds, cut by the same rule with
    *anew*: replaced whole when it holds one of *keys*. A text of nothing
    but white space is kept as that cut keeps it."""
    whole = "" if text is None else str(text)
    cut = redaction.kept_cut(whole, keys, limit, end=end, anew=anew)
    if cut.strip() or not whole.strip():
        return cut
    return redaction.kept_cut(agent_text.message("kept-text.unbroken", chars=len(whole)), keys, limit, anew=True)
