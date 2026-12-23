"""The fixes of a landed ``network.fix`` in the list of the Map Editor that
holds them: what the change keeps of each (:func:`recorded`).

An edit of the list is as the node's reader gives it (``map_edits.read``),
``{"op", "layer", "ids" or "id", "geometry", ...}``. The change keeps of its
own the operation, the lines' ids and a digest, never a shape or a value."""

from __future__ import annotations

import hashlib

#: What a change keeps of a fix by the lines' ids, as the sandbox's read tells it.
_LINES = ("on", "redrew", "cornered", "removed")


def ids_of(edit: dict) -> list:
    """The lines *edit* names by their ids: none for one that names them by a
    condition or gives the layer a column."""
    return [edit["id"]] if edit["op"] == "add" else list(edit.get("ids") or [])


def digest(edit: dict) -> str:
    """What tells *edit* again in the list, switched off or not."""
    from utk_curio.sandbox.util import js_values

    as_written = js_values.stringify({name: value for name, value in edit.items() if name != "enabled"})
    return hashlib.sha256(as_written.encode("utf-8", "surrogatepass")).hexdigest()


def recorded(fix: dict, title: str, edits: list) -> dict:
    """What the change keeps of *fix*, titled *title*, whose edits are *edits*
    in the list."""
    return {
        "n": fix["n"], "title": title, "status": "applied", **{name: list(fix[name]) for name in _LINES},
        "added": [one["id"] for one in fix["added"]],
        "edits": [{"op": edit["op"], "ids": ids_of(edit), "digest": digest(edit)} for edit in edits],
    }
