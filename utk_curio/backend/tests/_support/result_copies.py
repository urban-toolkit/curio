"""What a test's stand-in for the sandbox answers when a copy of a dataflow asks
for its results (``/artifact-sessions/copy``, which ``runs/kept.copy_sessions``
sends)."""

from __future__ import annotations

import json


def copied_by_name(data: str, *, gone=()) -> dict:
    """The answer to the request *data* of a stand-in whose outputs are names
    alone: each copy holds the outputs it asks for, but one of a session among
    *gone*, which the sandbox was told to forget."""
    copied, failed = {}, {}
    for copy in json.loads(data)["copies"]:
        if copy["session"] in gone:
            failed[copy["to"]] = "it is gone"
        else:
            copied[copy["to"]] = {"bytes": 10, "ids": copy["ids"]}
    return {"copied": copied, "failed": failed}


def copied_here(data: str) -> dict:
    """The answer of the sandbox's own route to the request *data*, in this
    process, for outputs a test's runs wrote to the store or to an account."""
    from utk_curio.backend.app.execution import sandbox_auth
    from utk_curio.backend.tests._support.sandbox_reads import _the_routes_answer

    answer = _the_routes_answer(
        "/artifact-sessions/copy", method="POST", data=data,
        headers=sandbox_auth.sandbox_headers({"Content-Type": "application/json"}),
    )
    assert answer.status_code == 200, answer.text
    return answer.json()
