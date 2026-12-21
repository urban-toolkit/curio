"""An agent's selection in a view, kept in the dataflow for everyone.

A node's ``metadata.sharedSelections`` holds, for each view of the node an
agent selected rows in, one entry: the field that names the view's rows, the
values the agent picked, the agent, who asked it and when. A view is named by
its ``id`` in an Autark node of several views, else :data:`NODE_VIEW`, the
node's one view (a Vega-Lite chart, an Autark node of one view)::

    {"*": {"field": "building_id", "values": [1142, 1207],
           "agent": "Heat Risk Summarizer", "coord": "agent.acme.heat-risk-summarizer@1",
           "attachmentId": "...", "changeId": "...",
           "asker": {"account": "12", "name": "Ana"},
           "at": "2026-12-19T20:15:00Z"}}

An entry is the list of values the agent picked, never a query: each tab puts
it into its view over its own rows. Only server code writes one, through
``dataflow_docs.write`` (the ``view.select`` lander and its Undo, and the
history's put-back); the doc's door keeps a tab's write from adding or
changing one (``dataflow_docs``). Every entry that is written passes
:func:`capped` first.
"""

from __future__ import annotations

import json
import math
from typing import Any

from utk_curio.backend.app.execution.code_references import SELECTION_ID_CAP

#: Where a node's metadata keeps its agents' selections.
KEY = "sharedSelections"
#: The key of a node's one view: a Vega-Lite chart's, an Autark node's of one view.
NODE_VIEW = "*"
#: The most values one entry holds: a selection tag's cap.
MAX_VALUES = SELECTION_ID_CAP
#: The most characters a text value holds.
MAX_VALUE_CHARS = 256
#: The most bytes an entry's JSON holds.
MAX_ENTRY_BYTES = 512_000
#: The fields an entry keeps, each a text but ``values`` and ``asker``.
_TEXTS = ("field", "layer", "agent", "coord", "attachmentId", "changeId", "at")


class EntryRefused(ValueError):
    """An entry no write may keep, with why in words."""


def is_value(value: Any) -> bool:
    """Whether *value* can be one of an entry's values: a short text or a
    finite number, as a selection tag's ids are (``selectionTags.isId``)."""
    if isinstance(value, bool):
        return False
    if isinstance(value, str):
        return len(value) <= MAX_VALUE_CHARS
    return isinstance(value, (int, float)) and math.isfinite(value)


def capped(entry: Any) -> dict:
    """*entry* as a write keeps it: its known fields alone, its values each
    once in their order. Raises :class:`EntryRefused` for an entry with no
    field, more than :data:`MAX_VALUES` values, a value that is not a short
    text or a finite number, or more than :data:`MAX_ENTRY_BYTES` of JSON."""
    if not isinstance(entry, dict):
        raise EntryRefused("a selection is a mapping of its field and values")
    field = entry.get("field")
    if not isinstance(field, str) or not field:
        raise EntryRefused("a selection names the field its values are values of")
    values = entry.get("values")
    if not isinstance(values, list):
        raise EntryRefused("a selection holds a list of values")
    if len(values) > MAX_VALUES:
        raise EntryRefused(f"a selection holds at most {MAX_VALUES} values; this one holds {len(values)}")
    kept: list = []
    seen: set = set()
    for value in values:
        if not is_value(value):
            raise EntryRefused(
                f"each value is a text of at most {MAX_VALUE_CHARS} characters or a finite number")
        key = (type(value) is str, value)
        if key not in seen:
            seen.add(key)
            kept.append(value)
    out: dict = {name: entry[name] for name in _TEXTS if isinstance(entry.get(name), str) and entry[name]}
    out["values"] = kept
    asker = entry.get("asker")
    if isinstance(asker, dict):
        out["asker"] = {name: asker[name] for name in ("account", "name") if isinstance(asker.get(name), str)}
    if len(json.dumps(out, ensure_ascii=False).encode("utf-8")) > MAX_ENTRY_BYTES:
        raise EntryRefused(f"a selection holds at most {MAX_ENTRY_BYTES} bytes")
    return out


def entries(metadata: Any) -> dict:
    """The well-formed entries of a node's *metadata*, by view, as
    :func:`capped` keeps them; an entry it refuses is left out."""
    held = metadata.get(KEY) if isinstance(metadata, dict) else None
    if not isinstance(held, dict):
        return {}
    out = {}
    for view, entry in held.items():
        if not isinstance(view, str) or not view:
            continue
        try:
            out[view] = capped(entry)
        except EntryRefused:
            continue
    return out


def outline(metadata: Any) -> list:
    """What a read of a node tells of its agents' selections: each view's
    field and how many values it holds, never the values, with the agent
    and who asked it."""
    out = []
    for view, entry in entries(metadata).items():
        item = {"view": view, "field": entry["field"], "count": len(entry["values"])}
        if entry.get("layer"):
            item["layer"] = entry["layer"]
        if entry.get("agent"):
            item["agent"] = entry["agent"]
        asker = (entry.get("asker") or {}).get("name")
        if asker:
            item["askedBy"] = asker
        out.append(item)
    return out
