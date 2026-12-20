"""An agent's selection as every write keeps it (``shared_selections.capped``):
its known fields, its values each once, within the cap of a selection tag."""

from __future__ import annotations

import pytest

from utk_curio.backend.app.collaboration import shared_selections as ss

ENTRY = {
    "field": "building_id",
    "values": [1142, 1207, 1142, "1142"],
    "agent": "View Analyst",
    "coord": "agent.curio.view-analyst@1",
    "attachmentId": "att-1",
    "changeId": "ch-1",
    "asker": {"account": "12", "name": "Ana", "token": "dropped"},
    "at": "2026-12-19T20:15:00Z",
    "query": "dropped",
}


def test_a_write_keeps_the_known_fields_and_each_value_once():
    kept = ss.capped(ENTRY)

    assert kept["values"] == [1142, 1207, "1142"]
    assert kept["asker"] == {"account": "12", "name": "Ana"}
    assert "query" not in kept
    assert kept["field"] == "building_id" and kept["changeId"] == "ch-1"


def test_the_cap_of_a_selection_tag_holds():
    assert len(ss.capped({"field": "id", "values": list(range(ss.MAX_VALUES))})["values"]) == ss.MAX_VALUES
    with pytest.raises(ss.EntryRefused, match=str(ss.MAX_VALUES + 1)):
        ss.capped({"field": "id", "values": list(range(ss.MAX_VALUES + 1))})


@pytest.mark.parametrize("value", [float("nan"), float("inf"), True, None, {"a": 1}, [1], "x" * (ss.MAX_VALUE_CHARS + 1)])
def test_a_value_that_is_no_short_text_or_finite_number_is_refused(value):
    with pytest.raises(ss.EntryRefused):
        ss.capped({"field": "id", "values": [1, value]})


def test_an_entry_past_the_byte_cap_is_refused():
    # 3,000 texts of 196 characters each: within the count, past the bytes.
    values = ["v" * 190 + str(i).zfill(6) for i in range(3000)]
    with pytest.raises(ss.EntryRefused, match="bytes"):
        ss.capped({"field": "id", "values": values})


@pytest.mark.parametrize("entry", [None, [], {"values": [1]}, {"field": "", "values": [1]}, {"field": "id"}])
def test_an_entry_with_no_field_or_no_list_of_values_is_refused(entry):
    with pytest.raises(ss.EntryRefused):
        ss.capped(entry)


def test_a_read_of_a_node_gives_each_views_field_and_count_never_its_values():
    metadata = {ss.KEY: {ss.NODE_VIEW: ENTRY, "heights": {"field": "osm_id", "values": [1, 2], "layer": "buildings"},
                         "bad": {"values": [1]}, "": ENTRY}}

    assert ss.outline(metadata) == [
        {"view": ss.NODE_VIEW, "field": "building_id", "count": 3, "agent": "View Analyst", "askedBy": "Ana"},
        {"view": "heights", "field": "osm_id", "count": 2, "layer": "buildings"},
    ]
    assert "1207" not in str(ss.outline(metadata))
