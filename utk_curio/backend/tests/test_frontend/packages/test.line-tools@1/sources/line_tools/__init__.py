"""The rows a node gave, counted, and the short lines of a layer, found, taken out and selected."""

from .short import drop_short, pick_short, short_lines

__all__ = ["count_rows", "drop_short", "pick_short", "set_to_count", "short_lines"]


def count_rows(value):
    """How many rows *value*, what a node gave, has."""
    return {"summary": f"{len(value):,} rows."}


def set_to_count(value, widget):
    """Set the widget *widget* to how many rows *value*, what the node gave, has."""
    return {"summary": f"{widget} is {len(value):,} now.", "settings": {"widgets": {widget: len(value)}}}
