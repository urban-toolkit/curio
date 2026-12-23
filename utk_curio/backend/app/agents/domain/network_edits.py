"""The fixes of a landed ``network.fix`` in the list of the Map Editor that
holds them: what the change keeps of each (:func:`recorded`), which edits of
the list are whose (:func:`held`), and the list with some of the fixes taken
out (:func:`without`), as their Undo leaves it.

An edit of the list is as the node's reader gives it (``map_edits.read``),
``{"op", "layer", "ids" or "id", "geometry", ...}``. The change keeps of its
own the operation, the lines' ids and a digest, never a shape or a value."""

from __future__ import annotations

import hashlib
from typing import NamedTuple

from utk_curio.backend.app.agents.domain.network_fixes import named

#: What a change keeps of a fix by the lines' ids, as the sandbox's read tells it.
_LINES = ("on", "redrew", "cornered", "removed")


class Held(NamedTuple):
    """An edit of the node's list: the layer it is on, the fix it is of, as
    its change keeps it (None for anyone else's edit), and whether a person
    changed it since."""

    edit: dict
    layer: str | None
    fix: dict | None
    changed: bool


def ids_of(edit: dict) -> list:
    """The lines *edit* names by their ids: none for one that names them by a
    condition or gives the layer a column."""
    return [edit["id"]] if edit["op"] == "add" else list(edit.get("ids") or [])


def _does(edit: dict) -> tuple:
    """What *edit* does, and to which lines."""
    return (edit["op"], *ids_of(edit))


def digest(edit: dict) -> str:
    """What tells *edit* again in the list, switched off or not and whatever
    its label."""
    from utk_curio.sandbox.util import js_values

    as_written = js_values.stringify({name: value for name, value in edit.items() if name not in ("enabled", "label")})
    return hashlib.sha256(as_written.encode("utf-8", "surrogatepass")).hexdigest()


def recorded(fix: dict, title: str, edits: list) -> dict:
    """What the change keeps of *fix*, titled *title*, whose edits are *edits*
    in the list, all under one label."""
    return {
        "n": fix["n"], "title": title, "label": edits[0]["label"], "status": "applied",
        **{name: list(fix[name]) for name in _LINES}, "added": [one["id"] for one in fix["added"]],
        "edits": [{"op": edit["op"], "ids": ids_of(edit), "digest": digest(edit)} for edit in edits],
    }


def held(settings: dict, changes: list) -> list[Held]:
    """The list of the node's *settings*, each edit with the fix it is of,
    among those of *changes*, the calls that landed in the node. A fix's edit
    is the last one that is as the fix made it. When none is, a person changed
    it: it is the last one that differs in its label alone, or the last one
    under the fix's label that does the same to the same lines."""
    edits = settings.get("edits") or []
    whose: list = [(None, False)] * len(edits)
    missing = [(fix, one) for change in changes for fix in change["fixes"] if fix["status"] == "applied"
               for one in fix["edits"]]
    for changed, of_edit, of_fix in (
        (False, lambda edit: (edit.get("label"), digest(edit)), lambda fix, one: (fix["label"], one["digest"])),
        (True, digest, lambda fix, one: one["digest"]),
        (True, lambda edit: (edit.get("label"), *_does(edit)), lambda fix, one: (fix["label"], one["op"], *one["ids"])),
    ):
        places: dict = {}
        for at, edit in enumerate(edits):
            if whose[at][0] is None:
                places.setdefault(of_edit(edit), []).append(at)
        wanted, missing = missing, []
        for fix, one in reversed(wanted):
            if places.get(of_fix(fix, one)):
                whose[places[of_fix(fix, one)].pop()] = (fix, changed)
            else:
                missing.insert(0, (fix, one))
    return [Held(edit, edit.get("layer") or settings.get("layer"), *its) for edit, its in zip(edits, whose)]


def _why_it_stays(edits: list[Held], fix: dict) -> str | None:
    """Why the edits of *fix* stay in the list, as people read it; None when
    they can go. A person changed one of them, or one that comes after builds
    on the fix: an edit of a line it redrew, added or removed, or an edit of a
    fix that ended a line on one of those, or on a line this one gave a corner
    that no edit of that fix holds. A fix with an edit missing stays as well
    while one before it that a person made or changed does the same to the same
    lines: it may be the missing one, its label and its shape both changed."""
    own = [at for at, one in enumerate(edits) if one.fix is fix]
    if not own:
        return None
    stays = f'"{fix["title"]}" was not undone:'
    for at in own:
        if edits[at].changed:
            line = named(ids_of(edits[at].edit)[0])
            return f"{stays} its edit of {line} in the list was changed after. Take that edit out first."
    layer, there = edits[own[0]].layer, [_does(edits[at].edit) for at in own]
    before = [_does(one.edit) for one in edits[:own[0]] if (one.fix is None or one.changed) and one.layer == layer]
    for one in fix["edits"]:
        if (one["op"], *one["ids"]) not in there and (one["op"], *one["ids"]) in before:
            line = named(one["ids"][0])
            return f"{stays} its edit of {line} is not in the list as it was made. Take its other edits out yourself."
    lines = {*fix["redrew"], *fix["added"], *fix["removed"]}
    for later in reversed(edits[own[0]:]):
        if later.fix is fix or later.layer != layer:
            continue
        changes = [line for line in ids_of(later.edit) if line in lines]
        if later.fix is None:
            if changes:
                return f"{stays} a later edit in the list changes {named(changes[0])}. Take that edit out first."
            continue
        redrawn = {line for edit in later.fix["edits"] for line in edit["ids"]}
        if changes or lines.union(set(fix["cornered"]) - redrawn).intersection(later.fix["on"]):
            return f'{stays} "{later.fix["title"]}" came after it and builds on it. Undo that one first.'
    return None


def without(edits: list[Held], fixes: list) -> tuple[list[Held], list[dict]]:
    """The list once *fixes* are taken out of it, the last one first, each
    judged on what the ones before left; and those that stay, each
    ``{"n", "message"}``, the message why."""
    kept = []
    for fix in reversed(fixes):
        why = _why_it_stays(edits, fix)
        if why is None:
            edits = [one for one in edits if one.fix is not fix]
        else:
            kept.insert(0, {"n": fix["n"], "message": why})
    return edits, kept
