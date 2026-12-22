"""Who a shared service is asked for (``common/asker.py``)."""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.common.asker import Asker


@pytest.mark.parametrize("asker", [
    Asker("account:7", False), Asker("account:guest", True), Asker("address:203.0.113.9", True),
    Asker("address:2001:db8::1", True),
])
def test_an_asker_reaches_another_process_as_it_was(asker):
    assert Asker.from_json(json.loads(json.dumps(asker.to_json()))) == asker


@pytest.mark.parametrize("doc", [
    None, [], "account:7", {}, {"person": "account:7"}, {"person": "account:7", "visitor": "no"},
    {"person": "7", "visitor": False}, {"person": "account:", "visitor": False}, {"person": 7, "visitor": False},
    {"person": "address: ", "visitor": True},
])
def test_what_names_no_one_is_refused_never_taken_for_an_account(doc):
    with pytest.raises(ValueError):
        Asker.from_json(doc)
