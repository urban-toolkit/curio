"""What a chat keeps of a call of a tool a node package defines
(``application/package_calls.py``): a part of the turn that made it, whose card
everyone in the dataflow reads, and the line a later turn's request holds in
its place (``sessions``). Both are the tool's own words, checked where its
function ran (``sandbox/util/tool_answers.py``), and the part holds them whole:
a later turn may run once the package is gone."""

from __future__ import annotations

import json

from utk_curio.backend.app.agents.domain import agent_text

#: The part's type.
TYPE = "packageTool"
#: The most characters of JSON one parameter of the call takes in the line a
#: later turn reads: a longer one, such as a list of ids, is left out of it.
MOST_PARAMETER_CHARS = 200


def part_of(tool_id: str, package: str, node_id: str, call: dict, answer: dict) -> dict | None:
    """The part of a call of the tool *tool_id* of the package named *package*
    on the node *node_id*, from its *answer*: its card, a title and up to eight
    rows, and the line for later turns, which names the *call*. None for an
    answer that gives neither."""
    card, later = answer.get("card"), answer.get("later")
    if card is None and later is None:
        return None
    part = {"type": TYPE, "tool": tool_id, "package": package, "nodeId": node_id}
    if card is not None:
        part.update(title=card["title"], rows=card["rows"])
    if later is not None:
        asked = {name: value for name, value in {"nodeId": node_id, **call}.items()
                 if len(json.dumps(value, ensure_ascii=False)) <= MOST_PARAMETER_CHARS}
        part["said"] = agent_text.message("package-tool.called-in-an-earlier-turn", tool=tool_id,
                                          call=json.dumps(asked, ensure_ascii=False), later=later)
    return part


def said(part: dict) -> str | None:
    """The line a later turn's request holds in place of *part*, None for a
    part that has none."""
    line = part.get("said")
    return line if isinstance(line, str) and line else None
