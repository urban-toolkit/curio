"""A JSON dataset's row count is told from its bytes, none of them parsed
(``file_meta.count_file``): the items of its list, else 1. JSON as Python
writes and reads it may hold the numbers NaN, Infinity and -Infinity, and
such a dataset gets its row count as any other does.
"""
from __future__ import annotations

import pytest


@pytest.mark.parametrize("text,rows", [
    ('[{"a": 1}, {"a": 2}]', 2),
    ('[{"a": NaN}, {"a": 1}]', 2),
    ('[Infinity, -Infinity, 3]', 3),
    ('{"a": NaN, "b": [1, 2]}', 1),
    ('NaN', 1),
], ids=["no-nan", "a-nan", "infinities", "a-dict-holding-nan", "nan-alone"])
def test_a_json_dataset_holding_nan_or_infinity_gets_its_row_count(tmp_path, text, rows):
    """A JSON dataset whose numbers include NaN, Infinity or -Infinity gets
    its row count, as one that holds none does."""
    from utk_curio.backend.app.datasets.infrastructure.file_meta import count_file

    path = tmp_path / "rows.json"
    path.write_text(text, encoding="utf-8")

    assert count_file(path, "json", account=None) == (rows, None)
