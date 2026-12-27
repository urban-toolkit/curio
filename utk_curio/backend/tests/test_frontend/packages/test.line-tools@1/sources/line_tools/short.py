"""The lines of a layer shorter than a length."""

__all__ = ["drop_short", "short_lines"]


def _short(lines, under):
    """The place and the length in metres of each line shorter than *under*."""
    lengths = lines.table.to_crs(lines.table.estimate_utm_crs()).length
    return [(place, float(length)) for place, length in enumerate(lengths) if length < under]


def short_lines(lines, *, under=5.0):
    """The lines shorter than *under* metres, those of no length told apart."""
    rows = [
        {"kind": "short" if length else "point", "places": [place],
         "tell": {"line": lines.ids[place], "metres": round(length, 2)}}
        for place, length in _short(lines, under)
    ]
    return {"summary": f"{len(rows)} of {len(lines.ids)} lines are shorter than {under:g} metres.", "rows": rows}


def drop_short(lines, under, keep=()):
    """Take out the lines shorter than *under* metres, but those of *keep*."""
    dropped = [lines.ids[place] for place, _length in _short(lines, under) if lines.ids[place] not in keep]
    return {
        "title": f"{len(dropped)} short lines taken out",
        "summary": f"{len(dropped)} lines shorter than {under:g} metres taken out.",
        "changes": [{"n": n, "title": f"Took out {line}", "label": "short", "edits": [{"op": "remove", "ids": [line]}]}
                    for n, line in enumerate(dropped, start=1)],
    }
