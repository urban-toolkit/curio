"""The rows a node gave, counted, and the short lines of a layer, found and taken out."""

from .short import drop_short, short_lines

__all__ = ["count_rows", "drop_short", "short_lines"]


def count_rows(value):
    """How many rows *value*, what a node gave, has."""
    return {"summary": f"{len(value):,} rows."}
