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
