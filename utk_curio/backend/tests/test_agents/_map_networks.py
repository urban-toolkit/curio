"""A map that a Map Editor feeds, in the agent tests: the Map Editor's code, and
what the sandbox answers ``/network``, which ``network.check`` asks, and
``view.select`` in such a map or in a view below several inputs.

The answer is the one the sandbox's own read makes (``sandbox/reads/networks.py``)
on the value each stored output's name stands for, as the fakes answer
``/output-match`` with ``sandbox/reads/matches.py``. It is imported as it is
asked, so a module of tests imports on a checkout without the read.
"""

from __future__ import annotations

import copy
import json


def editor_code(*edits, key: str, new_layers: tuple = ()) -> str:
    """A Map Editor's code: *edits* on its first input, whose features the
    column *key* names, beside the *new_layers* it makes."""
    made = f", new_layers={list(new_layers)!r}" if new_layers else ""
    return f"return curio_edit_features(input_0, {list(edits)!r}, key={key!r}{made})\n"


def names_in(file_path) -> list:
    """The stored outputs that *file_path*, a body's, names, those a Data Pool
    or a view gathered on one circle among them."""
    from utk_curio.sandbox.util.stored_inputs import leaves, request_list

    return [file_path] if isinstance(file_path, str) else [ref["path"] for ref in leaves(request_list(file_path))]


def _loaded(value):
    """A copy of *value*, a stored output's: each read loads its own, and marks
    the tables it is given. A table keeps what it says of itself, its name
    among it (``metadata``), which pandas leaves out of a copy."""
    import pandas as pd

    if isinstance(value, pd.DataFrame):
        own = value.copy()
        own.__dict__.update({name: copy.deepcopy(held) for name, held in vars(value).items() if name not in vars(own)})
        return own
    if isinstance(value, dict):
        return {key: _loaded(one) for key, one in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(map(_loaded, value))
    return copy.deepcopy(value)


def answered(frames: dict, body: dict, folder: str) -> tuple[int, dict]:
    """The status and the JSON the sandbox answers the *body* of ``/network``
    with. A stored output *frames* holds no value for, and one the body says
    neither the saved file nor the session of, is not found."""
    from utk_curio.sandbox.reads import ReadRefused, networks
    from utk_curio.sandbox.util.input_names import parse_slots
    from utk_curio.sandbox.util.stored_inputs import request_list

    def value_of(given):
        if isinstance(given, list):
            return type(given)(map(value_of, given))
        return _loaded(frames[given if isinstance(given, str) else given["path"]])

    body = json.loads(json.dumps(body))
    given, names = body["file_path"], names_in(body["file_path"])
    missing = [name for name in names if name not in frames or name not in body["saved_paths"]]
    if missing:
        return 404, {"error": "not-found", "message": f"no stored output {', '.join(missing)}"}
    options = {**body["network"], "slots": parse_slots(body["input_slots"]), "dataType": body["dataType"]}
    try:
        answer = networks.answered(value_of(given if isinstance(given, str) else request_list(given)), options, folder)
    except ReadRefused as refused:
        return refused.status, json.loads(json.dumps(
            {"error": refused.code, "message": str(refused), "meta": refused.meta}))
    return 200, json.loads(json.dumps(answer, allow_nan=False))
