"""A map that a Map Editor feeds, in the agent tests: the Map Editor's code, and
what the sandbox answers ``/network``, which ``network.check`` asks, and
``view.select`` in such a map.

The answer is the one the sandbox's own read makes (``sandbox/reads/networks.py``)
on the value each stored output's name stands for, as the fakes answer
``/output-match`` with ``sandbox/reads/matches.py``. It is imported as it is
asked, so a module of tests imports on a checkout without the read.
"""

from __future__ import annotations

import json


def editor_code(*edits, key: str, new_layers: tuple = ()) -> str:
    """A Map Editor's code: *edits* on its first input, whose features the
    column *key* names, beside the *new_layers* it makes."""
    made = f", new_layers={list(new_layers)!r}" if new_layers else ""
    return f"return curio_edit_features(input_0, {list(edits)!r}, key={key!r}{made})\n"


def answered(frames: dict, body: dict, folder: str) -> tuple[int, dict]:
    """The status and the JSON the sandbox answers the *body* of ``/network``
    with. A stored output *frames* holds no value for, and one the body says
    neither the saved file nor the session of, is not found."""
    from utk_curio.sandbox.reads import ReadRefused, networks
    from utk_curio.sandbox.util.input_names import parse_slots

    body = json.loads(json.dumps(body))
    one = isinstance(body["file_path"], str)
    names = [body["file_path"]] if one else [ref["path"] for ref in body["file_path"]]
    missing = [name for name in names if name not in frames or name not in body["saved_paths"]]
    if missing:
        return 404, {"error": "not-found", "message": f"no stored output {', '.join(missing)}"}
    values = [frames[name] for name in names]
    options = {**body["network"], "slots": parse_slots(body["input_slots"]), "dataType": body["dataType"]}
    try:
        answer = networks.answered(values[0] if one else values, options, folder)
    except ReadRefused as refused:
        return refused.status, json.loads(json.dumps(
            {"error": refused.code, "message": str(refused), "meta": refused.meta}))
    return 200, json.loads(json.dumps(answer, allow_nan=False))
