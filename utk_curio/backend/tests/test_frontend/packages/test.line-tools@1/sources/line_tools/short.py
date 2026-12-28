"""The lines of a layer shorter than a length."""

__all__ = ["drop_short", "pick_short", "short_lines"]


def _short(lines, under):
    """The place and the length in metres of each line shorter than *under*."""
    lengths = lines.table.to_crs(lines.table.estimate_utm_crs()).length
    return [(place, float(length)) for place, length in enumerate(lengths) if length < under]


def short_lines(lines, *, under=5.0):
    """The lines shorter than *under* metres, those under a tenth of it told apart."""
    rows = [
        {"kind": "tiny" if length < under / 10 else "short", "places": [place],
         "tell": {"line": lines.ids[place], "metres": round(length, 2)}}
        for place, length in _short(lines, under)
    ]
    counts = {kind: sum(row["kind"] == kind for row in rows) for kind in ("short", "tiny")}
    return {
        "summary": f"{len(rows)} of {len(lines.ids)} lines are shorter than {under:g} metres.",
        "facts": {"under": under},
        "rows": rows,
        "later": f"{len(rows)} lines shorter than {under:g} metres, of {len(lines.ids)}",
        "card": {"title": f"{len(rows)} short lines of {len(lines.ids)}", "rows": [
            {"name": "Short", "text": f"Under {under:g} m.", "value": counts["short"]},
            {"name": "Tiny", "text": f"Under {under / 10:g} m.", "value": counts["tiny"]},
        ]},
    }


#: The most changes one call makes.
MOST = 250


def drop_short(lines, under, keep=()):
    """Take out the lines shorter than *under* metres, but those *keep* names,
    as many of them as one call changes and the Map Editor has room for."""
    short = [place for place, _length in _short(lines, under) if lines.find(lines.ids[place]) == [place]]
    kept = {place for line in keep for place in lines.find(line)}
    wanted, changes, room = [place for place in short if place not in kept], [], lines.room
    for place in wanted[:MOST]:
        edits = [{"op": "remove", "ids": [lines.ids[place]]}]
        room -= lines.size(edits, "short")
        if room < 0:
            break
        changes.append({"title": f"Took out {lines.names[place]}", "label": "short", "edits": edits})
    spared = [lines.ids[place] for place in short if place in kept]
    taken = sum(change["removed"] for change in lines.made) + len(changes)
    return {
        "title": f"{len(changes)} short lines taken out of {{node}}",
        "summary": f"{len(changes)} of {len(wanted)} lines shorter than {under:g} metres taken out.",
        "changes": changes,
        "left": [{"lines": spared, "why": "kept, as asked"}] if spared else [],
        "next": "Call this tool again for the rest." if len(changes) == MOST < len(wanted) else None,
        "soFar": f"Taken out for this message so far: {taken} of {len(lines.earlier)} lines.",
    }


def pick_short(lines, under):
    """Select the lines shorter than *under* metres."""
    picked = [place for place, _length in _short(lines, under)]
    return {"summary": f"{len(picked)} lines shorter than {under:g} metres selected.", "select": picked}
