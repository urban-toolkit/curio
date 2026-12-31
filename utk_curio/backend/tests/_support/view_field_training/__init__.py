"""One training of Train View Field, recorded, which the e2e suite runs in the place of the loop that learns.

That loop gives the same network each time on one machine, and on another one that is as good and not the same. So what
example 43 shows after it, the places a search finds among it, would differ from runner to runner, and no saved picture
could hold it. Here the network that one training of its views gave is kept (``training.npz``, written by ``record.py``),
and :func:`sources` is the package's module of that loop, ``learning.py``, as one that hands it on. All else of the node
runs as it ships: which views are held out, the map they are laid on, the errors, and what travels to the next nodes.

It answers for that one training alone, and fails on other views, passes or another seed. The loop itself runs in
``test_packages/test_view_field_package.py``, on a made-up area, and in ``test_view_field_learns_e2e.py``, on example
43's views.
"""

from __future__ import annotations

import base64
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parents[4] / "packages" / "curio.view-field@1"
#: The recorded training, and the package's module that it stands in for.
TRAINING = HERE / "training.npz"
LEARNING = "sources/view_field/learning.py"
#: The stand-in's text, with a place for the recorded training. It defines :func:`asked_for` too.
STAND_IN = HERE / "learning.txt"


def asked_for(numbers, shares, held_out, passes, seed) -> str:
    """What a training was asked for, as one digest."""
    space: dict = {}
    exec(STAND_IN.read_text(encoding="utf-8").split("# The network it gave")[0], space)  # noqa: S102 - the module's own text
    return space["asked_for"](numbers, shares, held_out, passes, seed)


def sources() -> dict[str, str]:
    """The text of the package's module that learns, with the recorded training in the loop's place, by its path."""
    kept = base64.b64encode(TRAINING.read_bytes()).decode("ascii")
    return {LEARNING: STAND_IN.read_text(encoding="utf-8").replace("<training.npz>", kept)}
