"""``node.create`` with no content: a node of a template that comes with working code starts from it.

As one dropped from the palette does, with the template's widgets, the values
the call gives set over them (``mint._node_create_content``,
``starters.working_starter``). The code passes the checks code of the call's
own passes, and the result gives it to the model, which wrote none of it. A
template with no code of its own, such as Python Computation, is refused as
before: its node would do nothing.

On the packages Curio ships, on the dataflow of
``test_a_new_node_arrives_connected.py``. Which templates come with working
code is ``test_packages/test_working_starter.py``.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from utk_curio.backend.tests.test_agents.test_a_new_node_arrives_connected import (
    CALCULATOR,
    LOAD,
    PYTHON,
    SHADOW,
    _create,
    _new_edges,
    _nodes,
)
from utk_curio.backend.tests.test_agents.test_agent_changes import _by_id, _person_writes, _saved, _the_card, _undo

PACKAGES = Path(__file__).resolve().parents[4] / "packages"
#: A dataset Curio ships, which every account may read.
PEDESTRIANS = "data.curio.example-pedestrians-by-hour"


def _template(node_type: str) -> tuple[str, list[dict]]:
    """The code and the widgets the template *node_type* comes with, as the
    package Curio ships holds them."""
    package, template_id = node_type.split("/")
    folder = PACKAGES / f"{package}@1"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    [template] = [t for t in manifest["templates"] if t["id"] == template_id]
    assert not template.get("starterIsContent"), "its starter is its whole content, which is another rule"
    return (folder / template["source"]).read_text(encoding="utf-8"), template.get("widgets") or []


def _the_new_node(client, token, project) -> dict:
    flow = _saved(client, token, project)
    [new] = [n for n in flow["nodes"] if n["id"] not in {n["id"] for n in _nodes()}]
    return new


class TestItStartsFromItsTemplatesCode:
    def test_with_the_templates_widgets_and_the_values_asked_for(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        source, widgets = _template(SHADOW)
        project, _att, body, [said] = _create(
            client, user, token, monkeypatch, nodeType=SHADOW, inputs=["parks"],
            widgets=[{"name": "zoom", "type": "number", "value": 17}],
        )
        assert said.startswith("[tool result] node.create: applied"), said
        new = _the_new_node(client, token, project)
        assert new["content"] == source == _the_card(body)["preview"]
        assert _new_edges(_saved(client, token, project)) == [("parks", new["id"], "out", "in")]
        held = {w["name"]: w for w in new["metadata"]["widgets"]}
        # The template's widgets in its order, the asked value set over its own.
        assert list(held) == [w["name"] for w in widgets]
        assert held["zoom"]["value"] == 17
        assert all("value" not in w for name, w in held.items() if name != "zoom"), held
        assert held["zoom"]["default"] == next(w["default"] for w in widgets if w["name"] == "zoom")
        # The model reads the code it did not write.
        assert "It starts from the code its template comes with" in said and source.strip() in said, said

    def test_an_input_its_code_reads_that_nothing_feeds_is_named(self, client, user_and_token, tmp_curio, monkeypatch):
        """It reads two rasters and the call gives one: it lands, as one
        dropped and connected by hand would, and the model says what waits."""
        user, token = user_and_token
        source, _widgets = _template(CALCULATOR)
        project, _att, _body, [said] = _create(client, user, token, monkeypatch, nodeType=CALCULATOR, inputs=["shade-a"])
        new = _the_new_node(client, token, project)
        assert new["content"] == source
        assert ("It is connected already: 'Shade (Existing)' feeds its input_0. Say so in your reply. "
                "Nothing feeds its input_1 yet: say in your reply which node the user connects there") in said, said

    @pytest.mark.parametrize("content", ["", "  \n", "```python\n```"])
    def test_empty_content_is_none(self, client, user_and_token, tmp_curio, monkeypatch, content):
        user, token = user_and_token
        project, _att, _body, _said = _create(client, user, token, monkeypatch, nodeType=CALCULATOR, content=content)
        assert _the_new_node(client, token, project)["content"] == _template(CALCULATOR)[0]

    def test_content_of_the_calls_own_still_takes_its_place(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        code = ("from scout_rasters.raster_algebra import raster_statistics\n\n"
                "return raster_statistics(input_0)")
        project, _att, _body, [said] = _create(client, user, token, monkeypatch, nodeType=CALCULATOR, content=code,
                                               inputs=["shade-a"])
        assert _the_new_node(client, token, project)["content"] == code
        assert "the code its template comes with" not in said, said


class TestALoaderStartsFromItsData:
    def test_with_a_dataset_it_loads_it(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, _att, body, [said] = _create(
            client, user, token, monkeypatch, nodeType=LOAD,
            widgets=[{"name": "data", "type": "dataset", "value": PEDESTRIANS}],
        )
        new = _the_new_node(client, token, project)
        assert new["content"] == _template(LOAD)[0]
        assert [w["value"] for w in new["metadata"]["widgets"]] == [PEDESTRIANS]
        assert "holds no dataset yet" not in said, said
        # Its source is grounded and shown, as that of code the call writes is.
        assert _the_card(body)["source"], body

    def test_with_none_the_model_is_told_it_waits_for_one(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, _att, _body, [said] = _create(client, user, token, monkeypatch, nodeType=LOAD)
        assert _the_new_node(client, token, project)["content"] == _template(LOAD)[0]
        assert "Its Data holds no dataset yet" in said, said

    @pytest.mark.parametrize("picked", [False, True], ids=["as-it-landed", "once-a-dataset-is-picked"])
    def test_its_undo_takes_it_away_until_the_person_picks_one(
        self, client, user_and_token, tmp_curio, monkeypatch, picked,
    ):
        user, token = user_and_token
        project, att, body, _said = _create(client, user, token, monkeypatch, nodeType=LOAD)
        new = _the_new_node(client, token, project)
        if picked:
            _person_writes(user, project, lambda flow: _by_id(flow)[new["id"]]["metadata"]["widgets"][0].update(
                value=PEDESTRIANS))
        undone = _undo(client, token, project, att, _the_card(body)["changeId"])
        assert undone.status_code == (409 if picked else 200), undone.get_json()
        assert (new["id"] in _by_id(_saved(client, token, project))) is picked


class TestWhatIsRefused:
    def _refused(self, client, user, token, monkeypatch, **params) -> str:
        project, _att, body, [said] = _create(client, user, token, monkeypatch, "I could not add it.", **params)
        assert [p for p in body["content"] if p["type"] == "change"] == [], "a refused node landed"
        assert set(_by_id(_saved(client, token, project))) == {n["id"] for n in _nodes()}
        assert said.startswith("[tool result] node.create: refused"), said
        return said

    @pytest.mark.parametrize("node_type, label, given", [
        (PYTHON, "Python Computation", {}), (PYTHON, "Python Computation", {"content": "```python\n```"}),
        ("curio.builtin/js-computation", "JS Computation", {}), ("curio.builtin/vis-vega", "Vega-Lite", {}),
        ("curio.builtin/autk-grammar", "Autark", {}), ("curio.builtin/note", "Note", {}),
    ])
    def test_a_template_with_no_code_of_its_own(
        self, client, user_and_token, tmp_curio, monkeypatch, node_type, label, given,
    ):
        """The refusal says that this template has none, where another's would do."""
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType=node_type, **given)
        assert f"the {label} template comes with no code of its own to start from" in said, said
        assert "give the node's whole content in params.content" in said, said

    @pytest.mark.parametrize("content, why", [
        (7, "params.content must be a non-empty string"), ({"expression": "a - b"}, "params.content is a JSON object"),
    ])
    def test_content_that_is_no_code(self, client, user_and_token, tmp_curio, monkeypatch, content, why):
        """The call gave content, so the template's code does not stand in for it."""
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType=CALCULATOR, content=content)
        assert why in said, said

    def test_a_widget_its_code_does_not_read(self, client, user_and_token, tmp_curio, monkeypatch):
        """A widget nothing reads would change nothing, and say nothing of it."""
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType=SHADOW, inputs=["parks"],
                             widgets=[{"name": "resolution", "type": "number", "value": 17}])
        assert "holds only its template's widgets (attribute, zoom, max_height)" in said, said
        assert "any other widget (resolution) is placed in a node's code" in said, said

    def test_a_dataset_the_data_catalog_does_not_hold(self, client, user_and_token, tmp_curio, monkeypatch):
        """The template's code passes the checks the call's own passes: what
        its Data names is a dataset of the Data Catalog."""
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType=LOAD,
                             widgets=[{"name": "data", "type": "dataset", "value": "data.made.up"}])
        assert "data.made.up" in said, said
