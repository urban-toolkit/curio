"""Give a native Autark plot room for its labels. Read and write grammar JSON."""

import argparse
import json
import math
import sys
from unicodedata import combining, east_asian_width


def label_width(label):
    """Estimate a conservative width for the native chart's heading font."""
    width = 0
    for character in str(label):
        if combining(character):
            continue
        if east_asian_width(character) in {"F", "W"}:
            width += 22
        elif character in "MWmw@%&":
            width += 17
        elif character.isspace() or character in "ilIjtfr.,:;!'|":
            width += 6
        else:
            width += 11
    return width


def size_plot(plot, categories=()):
    """Set a minimum width and margins without changing fields or event wiring."""
    if plot.get("mark") == "table":
        return plot

    margins = {"left": 58, "right": 30, "top": 42, "bottom": 36, **plot.get("margins", {})}
    title_width = label_width(plot.get("title", ""))
    inner_width = max(320, title_width + 24)
    if plot["mark"] == "parallel-coordinates":
        labels = [label_width(axis) for axis in plot["axis"]]
        # Axes are equally spaced and the native labels are centered on them.
        margins["top"] = max(margins["top"], 60)
        margins["left"] = max(margins["left"], math.ceil(labels[0] / 2) + 14)
        margins["right"] = max(margins["right"], math.ceil(labels[-1] / 2) + 14)
        if categories:
            # Categorical ticks on the first axis sit to the left of the plot.
            margins["left"] = max(margins["left"], max(map(label_width, categories)) + 14)
        if len(labels) > 1:
            spacing = max(math.ceil((left + right) / 2) + 16 for left, right in zip(labels, labels[1:]))
            # The native point scale adds a tenth of a step at each end.
            inner_width = max(inner_width, (len(labels) - 1 + 0.2) * spacing)
    elif plot["mark"] == "bar" and categories:
        # Native bar charts rotate their category ticks under the plot.
        inner_width = max(inner_width, len(categories) * 26)
        margins["bottom"] = max(margins["bottom"], max(map(label_width, categories)) + 28)
        plot = {**plot, "height": max(plot.get("height", 0), margins["top"] + margins["bottom"] + 220)}

    width = max(plot.get("width", 0), inner_width + margins["left"] + margins["right"])
    return {**plot, "margins": margins, "width": math.ceil(width / 20) * 20}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--category", action="append", default=[],
                        help="A displayed bar category or category on the first PCP axis. Repeat as needed.")
    options = parser.parse_args()
    grammar = json.load(sys.stdin)
    grammar["plot"] = size_plot(grammar["plot"], options.category)
    json.dump(grammar, sys.stdout, indent=2, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
