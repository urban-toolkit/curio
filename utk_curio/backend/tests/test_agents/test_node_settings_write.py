"""An agent changes a setting of a node already on the canvas
(``node.settings.write``): a Data Pool's conflict modes, a Simple View's image
column, or the values of a node's widgets, a Spatial Join's operation and
output among them, and a value node's: a Python node that returns its widget's
value to the nodes wired after it.

Each change is judged by its node's own rule, the one a planned or created
node's setting is judged by, so a mode the pool has not, an empty column, a
setting the node's template does not take or a value its widget would not take
comes back to the model in words it can act on. A key the change gives is
picked as the node's own select picks it, a key it leaves out stays, and ``{}``
puts the whole setting back to its default. A change that passes lands at once
in the saved node, as the agent's change with a point of the history of its
own; its card names the node and says each change in the node's own words, and
its Undo puts the old values back while the node still holds what it set. A
change to a node someone removed while it waited lands nowhere, and the agent
is told the node was removed.

The modules this adds are imported inside each test, so a before-run fails
here and not the whole collection.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import _account
from utk_curio.backend.tests.test_agents.test_map_edits_grounding import _project
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import (
    _attach,
    _install,
    _run,
    _script,
    _tool_results,
)

NB = "agent.curio.node-builder@1"
DFB = "agent.curio.dataflow-builder@1"
TOOL = "node.settings.write"
#: The sign-in of bob, an editor the dataflow's owner invited.
BOB_TOKEN = "bob-token-for-settings-runs"

COMBINE = {"name": "combine", "type": "choice", "label": "Combine", "default": "mean",
           "options": {"choices": ["mean", "sum", "max"]}}
THRESHOLD = {"name": "threshold", "type": "slider", "label": "Threshold", "default": 2,
             "options": {"min": 0, "max": 10}}
SEASON = {"name": "season", "type": "choice", "default": "summer", "options": {"choices": ["summer", "winter"]}}
#: A Spatial Join's two widgets and its code, as the built-in package declares
#: them (``test_spatial_join_settings`` holds them to it).
OPERATION = {"name": "operation", "type": "choice", "label": "Operation", "default": "intersects",
             "options": {"choices": ["intersects", "within", "contains", "touches", "overlaps", "crosses", "nearest"],
                         "display": "dropdown"}}
OUTPUT = {"name": "output", "type": "choice", "label": "Output", "default": "pairs",
          "options": {"choices": ["pairs", "counts"], "display": "dropdown"}}
JOIN_CODE = (
    "from spatial_join import spatial_join\n\n"
    "return spatial_join(input_0, input_1, operation=[!! operation !!], output=[!! output !!])\n"
)
#: Simple View's one widget, as the built-in package declares it: the column
#: its player's range names in the views linked to it. The view below was
#: saved before its template declared it, so it holds none.
TIME_COLUMN = {"name": "time_column", "type": "text", "label": "Time column", "default": "t_s"}


def _nodes() -> list[dict]:
    """A node of each kind that keeps a setting, each set off its default."""
    return [
        {"id": "pool", "type": "curio.builtin/data-pool", "title": "Picked photos", "content": "", "x": 0, "y": 0,
         "metadata": {"dataPool": {"insideChart": "MERGE_OR"}}},
        {"id": "view", "type": "curio.builtin/vis-simple", "title": "Overlays", "content": "", "x": 400, "y": 0,
         "metadata": {"simpleVis": {"imageColumn": "image_url"}}},
        {"id": "join", "type": "curio.builtin/spatial-join", "title": "Trees in parks", "content": JOIN_CODE,
         "x": 800, "y": 0, "metadata": {"widgets": [dict(OPERATION), {**OUTPUT, "value": "counts"}]}},
        {"id": "chart", "type": "curio.builtin/python-computation", "title": "Shadow by tract",
         "content": "return input_0.groupby('tract')['shadow'].agg([!! combine !!])", "x": 1200, "y": 0,
         "metadata": {"widgets": [dict(COMBINE), dict(THRESHOLD)]}},
        {"id": "season", "type": "curio.builtin/python-computation", "title": "Season",
         "content": "return [!! season !!]", "x": 1600, "y": 0, "metadata": {"widgets": [dict(SEASON)]}},
    ]


def _request(**params) -> str:
    return "```curio.v1\n" + json.dumps({"toolRequest": {"tool": TOOL, "params": params}}) + "\n```"


def _change(client, user, token, monkeypatch, *, target="pool", coord=NB, **params):
    """A project holding the nodes above, *coord* attached to the node
    *target* (to the canvas when None) and asked once for a change with
    *params*: the project, the attachment, the change's card (None when
    nothing landed), what the model was told of its request, and the reply's
    record of what landed (``changes``)."""
    project = _project(client, user, token, _nodes())
    _install(client, token, project, *dict.fromkeys((coord, NB)))
    att = _attach(client, token, project, coord, target={"kind": "node", "targetId": target} if target else None)
    calls = _script(monkeypatch, [_request(**params), "Changed it."])
    body = _run(client, token, project, att, "change it")
    assert not [p for p in body["content"] if p["type"] == "proposal"], "a settings change waited for review"
    cards = [p for p in body["content"] if p["type"] == "change"]
    return project, att, (cards[0] if cards else None), _tool_results(calls[-1], TOOL), body.get("changes") or []


def _undo(client, token, project, att, change):
    return client.post(
        f"/api/agents/projects/{project}/attachments/{att}/changes/{change['changeId']}/undo",
        headers=_auth(token),
    )


def _points(user, project) -> list[dict]:
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.projects.services import _user_dir_key

    return history.points(_user_dir_key(user), project)


def _saved(user, project) -> dict[str, dict]:
    """The saved nodes, by id."""
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    spec = projects_storage.read_spec(_user_dir_key(user), project)
    return {node["id"]: node for node in spec["dataflow"]["nodes"]}


def _resave(client, token, project, nodes) -> None:
    """The user's own edit of the nodes, saved as the canvas saves them."""
    response = client.put(
        f"/api/projects/{project}",
        json={"name": "p", "spec": {"dataflow": {"nodes": nodes, "edges": [], "packages": []}}, "outputs": []},
        headers=_auth(token),
    )
    assert response.status_code == 200, response.get_data(as_text=True)


def _modules():
    from utk_curio.backend.app.agents.domain import data_pool_settings, simple_vis_settings

    return data_pool_settings, simple_vis_settings


class TestAChangeIsReadByItsNodesOwnRule:
    def test_each_key_given_is_picked_and_an_empty_setting_is_its_default(self):
        pool, view = _modules()
        assert pool.parse_change({"betweenCharts": "MERGE_AND"}, "w") == ({"betweenCharts": "MERGE_AND"}, [])
        # OVERWRITE is a pick of its own on a pool that merges.
        assert pool.parse_change({"insideChart": "OVERWRITE"}, "w") == ({"insideChart": "OVERWRITE"}, [])
        assert pool.parse_change({}, "w") == ({"insideChart": "OVERWRITE", "betweenCharts": "OVERWRITE"}, [])
        # The view reads the name trimmed, and no name as every image column.
        assert view.parse_change({"imageColumn": " overlay_url "}, "w") == ({"imageColumn": "overlay_url"}, [])
        assert view.parse_change({}, "w") == ({}, [])
        for module in (pool, view):
            assert module.parse_change(None, "w") == (None, []), module.KEY

    @pytest.mark.parametrize(
        "module, raw, expected",
        [
            (0, {"betweenCharts": "AND"},
             "w.betweenCharts must be one of OVERWRITE, MERGE_AND, MERGE_OR; got 'AND', which a Data Pool reads as "
             "OVERWRITE"),
            (0, {"propagate": "MERGE_OR"}, "w has keys a Data Pool does not: propagate (it has insideChart, betweenCharts)"),
            (1, {"imageColumn": ""}, "w.imageColumn must name a column, such as"),
            (1, "overlay_url", "w must be an object, such as"),
        ],
    )
    def test_a_change_the_node_would_not_take_is_named_as_a_new_nodes_setting_is(self, module, raw, expected):
        change, errors = _modules()[module].parse_change(raw, "w")
        assert change is None
        assert any(expected in error for error in errors), errors

    def test_a_change_is_stored_as_the_node_writes_it(self):
        pool, view = _modules()
        # The pool keeps the mode the change leaves out, and writes no OVERWRITE.
        assert pool.after({"insideChart": "MERGE_OR"}, {"betweenCharts": "MERGE_AND"}) == {
            "insideChart": "MERGE_OR", "betweenCharts": "MERGE_AND",
        }
        assert pool.after({"insideChart": "MERGE_OR", "betweenCharts": "MERGE_AND"}, {"insideChart": "OVERWRITE"}) == {
            "betweenCharts": "MERGE_AND",
        }
        assert pool.after({"betweenCharts": "MERGE_AND"}, {"insideChart": "OVERWRITE", "betweenCharts": "OVERWRITE"}) is None
        # The view keeps the column it names, and none for every image column.
        assert view.after({"imageColumn": "image_url"}, {"imageColumn": "overlay_url"}) == {"imageColumn": "overlay_url"}
        assert view.after({"imageColumn": "image_url"}, {}) is None

    def test_the_card_says_each_change_in_the_nodes_own_words(self):
        from utk_curio.backend.app.agents.domain import node_settings, widget_grammar

        assert node_settings.describe_change({
            "dataPool": {"insideChart": "OVERWRITE"},
            "simpleVis": {},
        }) == ["Conflict inside visualization: Overwrite", "Image column: all"]
        assert node_settings.describe_change({"simpleVis": {"imageColumn": "overlay_url"}}) == [
            "Image column: overlay_url",
        ]
        # A widget as its row in the Widgets tab names it: its label, else its name.
        assert widget_grammar.describe_value(COMBINE, "max") == "Combine: max"
        assert widget_grammar.describe_value(OPERATION, "within") == "Operation: within"
        assert widget_grammar.describe_value(SEASON, "winter") == "season: winter"
        assert widget_grammar.describe_value({"name": "years", "type": "number-list"}, [2020, 2050]) == (
            "years: [2020, 2050]"
        )

    def test_every_image_column_is_the_views_own_word_for_it(self):
        """The view's select offers every image column as ``all``; the card
        and the backend read the word where the select does."""
        from utk_curio.common import shared_constants

        assert shared_constants.read("nodeSettings")["simpleVis"]["all"] == "all"


def test_the_tool_offers_each_setting_with_the_nodes_choices_and_widget_values_by_name():
    from utk_curio.backend.app.agents.application import tools

    contract = tools.REGISTRY[TOOL]
    assert contract.effect == "mutate"
    assert contract.label == "Change a node's settings"
    params = contract.parameters
    # A Spatial Join's operation and output are widget values, by name.
    assert list(params["properties"]) == ["nodeId", "dataPool", "simpleVis", "widgets"]
    assert "required" not in params
    pool = params["properties"]["dataPool"]["properties"]
    assert pool["insideChart"]["enum"] == pool["betweenCharts"]["enum"] == ["OVERWRITE", "MERGE_AND", "MERGE_OR"]
    assert params["properties"]["simpleVis"]["properties"]["imageColumn"]["type"] == "string"
    assert params["properties"]["widgets"]["type"] == "object"
    # A change keeps what it leaves out, where a new node starts at the
    # default: the change tool says so in its own words.
    created = tools.REGISTRY["node.create"].parameters["properties"]
    for key in ("dataPool", "simpleVis", "widgets"):
        assert params["properties"][key]["description"] != created[key]["description"], key
        assert f'"{key}"' in contract.description, key


def test_both_builders_are_told_to_change_an_existing_nodes_setting_in_place():
    """Asked to change a setting of a node already on the canvas, a builder
    uses node.settings.write with just that change, never a new node or
    rewritten content."""
    from utk_curio.backend.app.agents.domain import builtin

    assert "use node.settings.write with that node's REAL id" in builtin.read_prompt_text(DFB, "instruction")
    assert "use node.settings.write with just that change" in builtin.read_prompt_text(NB, "instruction")


def test_every_agent_reads_how_an_existing_nodes_settings_change(tmp_curio):
    """The skills say it of each setting where they describe it: the core
    skills the preamble places, of the view's column and of the join's
    widgets, its operation and output; the pool's skill, of its modes, and the
    widgets' skill, of widget values, which both builders' chats list and a
    chat on such a node is handed."""
    from utk_curio.backend.app.agents.application import skill_runs
    from utk_curio.backend.app.agents.domain import agent_text, builtin

    preamble = builtin.read_prompt_text(DFB, "system")
    for words in (
        "A view already on the canvas changes its column through node.settings.write",
        "one already on the canvas changes them through node.settings.write's widgets",
    ):
        assert words in preamble, words
    spec = {"dataflow": {"nodes": [{"id": "pool", "type": "curio.builtin/data-pool"},
                                   {"id": "chart", "type": "curio.builtin/vis-vega"}]}}
    for skill, node, words in (
        ("interaction-edges", "pool", "A pool already on the canvas changes its modes through node.settings.write"),
        ("widgets", "chart", "A node already on the canvas takes new widget values through node.settings.write"),
    ):
        assert words in agent_text.skill_text(skill) and words not in preamble, skill
        for coord in (DFB, NB):
            chat = skill_runs.for_chat("4242", "p-settings", builtin.get_builtin_manifest(coord), spec,
                                       {"kind": "canvas"}, builtin.read_prompt_text(coord, "system"), [])
            assert skill in chat.names, (coord, skill)
        on_node = skill_runs.for_chat("4242", "p-settings", builtin.get_builtin_manifest(NB), spec,
                                      {"kind": "node", "targetId": node}, builtin.read_prompt_text(NB, "system"), [])
        assert skill in [handed.name for handed in on_node.handed], (node, skill)


class TestAChangeLandsInTheNodeAndOnItsCard:
    def test_a_pools_mode_is_changed_beside_the_one_it_leaves(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att, change, [said], landed = _change(
            client, user, token, monkeypatch, target="pool", dataPool={"betweenCharts": "MERGE_AND"},
        )
        assert said.startswith(f"[tool result] {TOOL}: applied"), said
        assert change["kind"] == "settings" and change["status"] == "applied"
        assert change["summary"] == "Changed the settings of the Data Pool node · Picked photos"
        assert change["settingLines"] == ["Conflict between visualizations: Merge (AND)"]
        assert change["nodeId"] == "pool"
        # It landed at once, beside the mode it leaves.
        assert _saved(user, project)["pool"]["metadata"]["dataPool"] == {
            "insideChart": "MERGE_OR", "betweenCharts": "MERGE_AND",
        }
        # A canvas no doc binds takes the change through the node's own select.
        assert [entry["canvas"] for entry in landed] == [
            {"kind": "node-settings-applied", "nodeId": "pool", "settings": {"dataPool": {"betweenCharts": "MERGE_AND"}}},
        ]
        # The card in the chat names the node and says the change in its words.
        turns = client.get(
            f"/api/agents/projects/{project}/attachments/{att}/session", headers=_auth(token),
        ).get_json()["turns"]
        result = json.dumps(turns[-1], ensure_ascii=False)
        assert "Changed the settings of the Data Pool node · Picked photos" in result
        assert "Conflict between visualizations: Merge (AND)" in result
        # The history has a point of its own for it, the agent's.
        newest = _points(user, project)[-1]
        assert newest["kind"] == "agent", newest
        assert str(newest["by"].get("agent") or "").startswith("agent.curio.node-builder"), newest

    def test_a_pools_mode_back_at_overwrite_is_written_as_the_pool_writes_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, _att, change, _, _ = _change(
            client, user, token, monkeypatch, target="pool", dataPool={"insideChart": "OVERWRITE"},
        )
        assert change["settingLines"] == ["Conflict inside visualization: Overwrite"]
        assert "dataPool" not in (_saved(user, project)["pool"].get("metadata") or {})

    def test_a_views_image_column(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, _att, change, _, landed = _change(
            client, user, token, monkeypatch, target="view", simpleVis={"imageColumn": " overlay_url "},
        )
        assert change["summary"] == "Changed the settings of the Simple View node · Overlays"
        assert change["settingLines"] == ["Image column: overlay_url"]
        assert _saved(user, project)["view"]["metadata"]["simpleVis"] == {"imageColumn": "overlay_url"}
        assert landed[0]["canvas"]["settings"] == {"simpleVis": {"imageColumn": "overlay_url"}}

    def test_every_image_column_clears_the_views_setting(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, _att, change, _, landed = _change(client, user, token, monkeypatch, target="view", simpleVis={})
        assert change["settingLines"] == ["Image column: all"]
        assert "simpleVis" not in (_saved(user, project)["view"].get("metadata") or {})
        assert landed[0]["canvas"]["settings"] == {"simpleVis": {}}

    def test_a_views_time_column_on_a_view_saved_before_it(self, client, user_and_token, tmp_curio, monkeypatch):
        """A Simple View saved before its template declared its Time column
        holds no widget, and its Widgets tab shows the template's: the change
        gives the view that widget with its value, as a value a person sets
        there does, and leaves its image column as it was."""
        user, token = user_and_token
        project, _att, change, said, landed = _change(
            client, user, token, monkeypatch, target="view", widgets={"time_column": "walked_s"},
        )
        assert change is not None, said
        assert said[0].startswith(f"[tool result] {TOOL}: applied"), said
        assert change["summary"] == "Changed the settings of the Simple View node · Overlays"
        assert change["settingLines"] == ["Time column: walked_s"]
        metadata = _saved(user, project)["view"]["metadata"]
        assert metadata["widgets"] == [{**TIME_COLUMN, "value": "walked_s"}]
        assert metadata["simpleVis"] == {"imageColumn": "image_url"}
        # A canvas no doc binds takes it through the view's own field.
        assert landed[0]["canvas"]["settings"] == {"widgets": {"time_column": "walked_s"}}

    def test_a_joins_operation_widget_keeps_its_output(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, _att, change, [said], landed = _change(
            client, user, token, monkeypatch, target="join", widgets={"operation": "within"},
        )
        assert said.startswith(f"[tool result] {TOOL}: applied"), said
        assert change["summary"] == "Changed the settings of the Spatial Join node · Trees in parks"
        assert change["settingLines"] == ["Operation: within"]
        saved = _saved(user, project)["join"]
        assert saved["metadata"]["widgets"] == [{**OPERATION, "value": "within"}, {**OUTPUT, "value": "counts"}]
        assert "spatialJoin" not in saved["metadata"]
        # Its code stays as it was: the widgets are what it reads.
        assert saved["content"] == JOIN_CODE
        assert landed[0]["canvas"]["settings"] == {"widgets": {"operation": "within"}}

    def test_a_code_nodes_widget_value(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, _att, change, _, landed = _change(
            client, user, token, monkeypatch, target="chart", widgets={"combine": "max"},
        )
        assert change["summary"] == "Changed the settings of the Python Computation node · Shadow by tract"
        assert change["settingLines"] == ["Combine: max"]
        widgets = {w["name"]: w for w in _saved(user, project)["chart"]["metadata"]["widgets"]}
        assert widgets["combine"]["value"] == "max"
        assert "value" not in widgets["threshold"]
        assert landed[0]["canvas"]["settings"] == {"widgets": {"combine": "max"}}

    def test_a_value_nodes_value_named_from_the_canvas(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, _att, change, _, _ = _change(
            client, user, token, monkeypatch, target=None, nodeId="season", widgets={"season": "winter"},
        )
        assert change["summary"] == "Changed the settings of the Python Computation node · Season"
        assert change["settingLines"] == ["season: winter"]
        assert _saved(user, project)["season"]["metadata"]["widgets"][0]["value"] == "winter"

    def test_the_dataflow_builder_changes_one_too(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, _att, change, [said], _ = _change(
            client, user, token, monkeypatch, target=None, coord=DFB, nodeId="pool",
            dataPool={"betweenCharts": "MERGE_AND"},
        )
        assert said.startswith(f"[tool result] {TOOL}: applied"), said
        assert change["settingLines"] == ["Conflict between visualizations: Merge (AND)"]
        assert _saved(user, project)["pool"]["metadata"]["dataPool"]["betweenCharts"] == "MERGE_AND"


class TestTheResultSaysWhetherTheNodeRunsAgainByItself:
    """A widget's new value on a node whose code reads it leaves the node and
    the nodes below it out of date. With Run stale nodes automatically on in
    the dataflow, the tab that asked runs them again by itself, when an
    editing tab of the asker's account is in the dataflow's room; otherwise
    they wait for a run. A hosted guest's tab runs none by itself, and their
    reason names no setting, which their canvas does not offer. What the
    model is told of the change says which, so it asks the user to run only
    what waits. A change that leaves no node out of date, such as a pool's
    mode or a Simple View's settings, says nothing of a run."""

    @staticmethod
    def _dataflow(client, user, token, *, auto_run: bool) -> tuple[str, str]:
        """The nodes above, Run stale nodes automatically turned *auto_run*
        in the dataflow's doc as the View menu turns it, and the Node Builder
        on the canvas: the project and the attachment."""
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.projects.services import _user_dir_key

        project = _project(client, user, token, _nodes())
        key = _user_dir_key(user)
        spec = dataflow_docs.live(key, project)
        spec["dataflow"]["autoRun"] = auto_run
        dataflow_docs.write(key, project, spec, dataflow_docs.person(key, "edit"))
        assert dataflow_docs.live(key, project)["dataflow"].get("autoRun") is auto_run
        _install(client, token, project, NB)
        return project, _attach(client, token, project, NB)

    @staticmethod
    def _told(client, user, token, monkeypatch, project, att, *, tab: bool, role: str = "owner", others=(),
              **params) -> str:
        """What the model was told of one change of *params*, asked by
        *user* while a tab of theirs is in the dataflow's room, as *role*,
        when *tab*, and a tab of each account of *others* as an editor."""
        from utk_curio.backend.app.collaboration import room_state

        calls = _script(monkeypatch, [_request(**params), "Changed it."])
        room = room_state.room_for(project)
        tabs = {f"tab-{other.id}": {"user_id": other.id, "participant_id": f"p-{other.id}", "role": "editor"}
                for other in others}
        if tab:
            tabs["askers-tab"] = {"user_id": user.id, "participant_id": "p-asker", "role": role}
        for sid, entry in tabs.items():
            room_state.add_user(room, sid, entry)
        try:
            body = _run(client, token, project, att, "change it")
        finally:
            for sid in tabs:
                room_state.remove_user(room, sid)
        assert [p for p in body["content"] if p["type"] == "change"], body["content"]
        said = _tool_results(calls[-1], TOOL)[-1]
        assert said.startswith(f"[tool result] {TOOL}: applied"), said
        return said

    @staticmethod
    def _message(message_id, **named) -> str:
        from utk_curio.backend.app.agents.domain import agent_text

        return agent_text.message(message_id, **named)

    def test_with_it_on_and_the_askers_tab_open_the_node_runs_again_by_itself(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att = self._dataflow(client, user, token, auto_run=True)

        said = self._told(client, user, token, monkeypatch, project, att, tab=True,
                          nodeId="chart", widgets={"combine": "max"})

        assert "Run stale nodes automatically" in said, said
        written = self._message("change.settings-written", node_id=repr("chart"))
        assert f"{written}. {self._message('change.settings-runs-by-itself', node_id=repr('chart'))}" in said, said
        # A pool's mode leaves no node out of date: nothing is said of a run.
        said = self._told(client, user, token, monkeypatch, project, att, tab=True,
                          nodeId="pool", dataPool={"betweenCharts": "MERGE_AND"})
        assert self._message("change.settings-written", node_id=repr("pool")) in said, said
        assert "Run stale nodes automatically" not in said, said

    def test_with_it_off_the_node_waits_for_a_run(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att = self._dataflow(client, user, token, auto_run=False)

        said = self._told(client, user, token, monkeypatch, project, att, tab=True,
                          nodeId="chart", widgets={"combine": "max"})

        assert "Run stale nodes automatically" in said, said
        waits = self._message("change.settings-waits-for-a-run", node_id=repr("chart"),
                              why=self._message("change.settings-auto-run-off"))
        assert f"{self._message('change.settings-written', node_id=repr('chart'))}. {waits}" in said, said

    def test_with_it_on_and_no_tab_of_the_askers_open_the_node_waits_for_a_run(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att = self._dataflow(client, user, token, auto_run=True)

        said = self._told(client, user, token, monkeypatch, project, att, tab=False,
                          nodeId="season", widgets={"season": "winter"})

        assert "Run stale nodes automatically" in said, said
        waits = self._message("change.settings-waits-for-a-run", node_id=repr("season"),
                              why=self._message("change.settings-no-tab-runs-it"))
        assert f"{self._message('change.settings-written', node_id=repr('season'))}. {waits}" in said, said

    def test_with_only_another_accounts_editing_tab_open_the_node_waits_for_a_run(
        self, client, db, user_and_token, tmp_curio, monkeypatch,
    ):
        """Only the tab that asked runs the node, so an editing tab of
        another account's in the room runs nothing for the asker."""
        from utk_curio.backend.app.projects import access

        user, token = user_and_token
        project, att = self._dataflow(client, user, token, auto_run=True)
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        access.add_editor(user, project, "bob")

        said = self._told(client, user, token, monkeypatch, project, att, tab=False, others=[bob],
                          nodeId="chart", widgets={"combine": "max"})

        waits = self._message("change.settings-waits-for-a-run", node_id=repr("chart"),
                              why=self._message("change.settings-no-tab-runs-it"))
        assert f"{self._message('change.settings-written', node_id=repr('chart'))}. {waits}" in said, said

    def test_an_invited_editors_own_tab_runs_the_node_again_by_itself(
        self, client, db, user_and_token, tmp_curio, monkeypatch,
    ):
        """An editor the owner invited asks from a tab of his own, which edits
        the dataflow: it runs the node and the nodes below it again."""
        from utk_curio.backend.app.projects import access

        user, token = user_and_token
        project, att = self._dataflow(client, user, token, auto_run=True)
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        access.add_editor(user, project, "bob")

        said = self._told(client, bob, BOB_TOKEN, monkeypatch, project, att, tab=True, role="editor",
                          nodeId="chart", widgets={"combine": "max"})

        runs = self._message("change.settings-runs-by-itself", node_id=repr("chart"))
        assert f"{self._message('change.settings-written', node_id=repr('chart'))}. {runs}" in said, said

    def test_a_hosted_guest_is_told_the_node_waits_in_words_that_name_no_setting(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A hosted guest's tab runs no node by itself, and their View menu
        offers no Run stale nodes automatically, so whether it is on or off
        and with their tab open, they are told the node waits, for a reason
        that names no setting."""
        from utk_curio.backend.app.agents.application.proposals import apply

        user, token = user_and_token
        monkeypatch.setattr(apply, "is_hosted_guest", lambda who: getattr(who, "id", None) == user.id)
        for auto_run in (True, False):
            project, att = self._dataflow(client, user, token, auto_run=auto_run)

            said = self._told(client, user, token, monkeypatch, project, att, tab=True,
                              nodeId="chart", widgets={"combine": "max"})

            waits = self._message("change.settings-waits-for-a-run", node_id=repr("chart"),
                                  why=self._message("change.settings-guest-tab"))
            assert f"{self._message('change.settings-written', node_id=repr('chart'))}. {waits}" in said, said
            assert "Run stale nodes automatically" not in said, said

    def test_a_change_no_run_follows_says_nothing_of_a_run(self, client, user_and_token, tmp_curio, monkeypatch):
        """A Simple View runs no code of its own and has no spec: neither its
        image column nor its Time column, a widget its template declares,
        leaves it out of date, so with Run stale nodes automatically on and
        the asker's tab open, neither says anything of a run. (No built-in
        node with code takes a setting other than its widgets.)"""
        user, token = user_and_token
        project, att = self._dataflow(client, user, token, auto_run=True)

        for params in ({"simpleVis": {"imageColumn": "overlay_url"}}, {"widgets": {"time_column": "walked_s"}}):
            said = self._told(client, user, token, monkeypatch, project, att, tab=True, nodeId="view", **params)

            assert self._message("change.settings-written", node_id=repr("view")) in said, said
            assert "the nodes below it" not in said and "Run stale nodes automatically" not in said, said


class TestAWrongChangeIsRefusedToTheModel:
    @staticmethod
    def _refused(client, user, token, monkeypatch, **kw) -> str:
        _project_id, _att, change, said, landed = _change(client, user, token, monkeypatch, **kw)
        assert change is None and landed == [], "the change landed"
        [refused] = said
        assert refused.startswith(f"[tool result] {TOOL}: refused"), refused
        return refused

    def test_a_mode_the_pool_has_not(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        refused = self._refused(client, user, token, monkeypatch, target="pool", dataPool={"betweenCharts": "AND"})
        assert (
            "params.dataPool.betweenCharts must be one of OVERWRITE, MERGE_AND, MERGE_OR; got 'AND', "
            "which a Data Pool reads as OVERWRITE"
        ) in refused, refused

    def test_an_empty_image_column(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        refused = self._refused(client, user, token, monkeypatch, target="view", simpleVis={"imageColumn": "  "})
        assert "params.simpleVis.imageColumn must name a column, such as" in refused, refused

    def test_an_operation_the_join_has_not(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        refused = self._refused(client, user, token, monkeypatch, target="join", widgets={"operation": "near"})
        assert (
            "params.widgets.operation must be one of the operation widget's choices: intersects, within, contains, "
            'touches, overlaps, crosses, nearest; got "near"'
        ) in refused, refused

    def test_the_joins_old_setting_is_no_key_the_tool_takes(self, client, user_and_token, tmp_curio, monkeypatch):
        """Its operation and output are its widgets: the setting it kept
        before its code is refused as any key the tool does not take."""
        user, token = user_and_token
        refused = self._refused(client, user, token, monkeypatch, target="join", spatialJoin={"predicate": "within"})
        assert (
            "params has keys node.settings.write does not take: spatialJoin "
            "(it takes nodeId, dataPool, simpleVis, widgets)"
        ) in refused, refused

    def test_a_setting_the_nodes_template_does_not_take(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        refused = self._refused(
            client, user, token, monkeypatch, target="view", dataPool={"betweenCharts": "MERGE_AND"},
        )
        assert (
            "params.dataPool: a Simple View node has no conflict modes; only a Data Pool node takes dataPool"
        ) in refused, refused
        # An empty setting too: it would put a setting the node has not back to its default.
        refused = self._refused(client, user, token, monkeypatch, target="pool", simpleVis={})
        assert (
            "params.simpleVis: a Data Pool node has no image column; only a Simple View node takes simpleVis"
        ) in refused, refused

    def test_a_widget_the_node_has_not(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        refused = self._refused(client, user, token, monkeypatch, target="chart", widgets={"stat": "max"})
        assert (
            "params.widgets.stat: the Python Computation node has no widget named 'stat'; it has combine, threshold"
        ) in refused, refused
        refused = self._refused(client, user, token, monkeypatch, target="pool", widgets={"combine": "max"})
        assert "params.widgets.combine: the Data Pool node has no widget named 'combine'; it has none" in refused, (
            refused
        )

    def test_a_widget_a_view_has_not_names_its_time_column(self, client, user_and_token, tmp_curio, monkeypatch):
        """The view saved before its template declared its Time column holds
        it all the same: its Widgets tab shows the template's."""
        user, token = user_and_token
        refused = self._refused(client, user, token, monkeypatch, target="view", widgets={"combine": "max"})
        assert (
            "params.widgets.combine: the Simple View node has no widget named 'combine'; it has time_column"
        ) in refused, refused

    def test_a_views_time_column_it_already_reads(self, client, user_and_token, tmp_curio, monkeypatch):
        """A view that holds no Time column reads t_s, its template's default."""
        user, token = user_and_token
        refused = self._refused(client, user, token, monkeypatch, target="view", widgets={"time_column": "t_s"})
        assert "params changes nothing: the Simple View node already has Time column: t_s" in refused, refused

    def test_a_value_outside_its_widgets_options_or_range_in_the_widgets_words(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        refused = self._refused(
            client, user, token, monkeypatch, target="chart", widgets={"combine": "median", "threshold": 12},
        )
        # As the Widgets tab says it of a value the user types, a choice's
        # naming its choices, which the model cannot see as the tab shows them.
        assert (
            'params.widgets.combine must be one of the combine widget\'s choices: mean, sum, max; got "median"'
        ) in refused, refused
        assert "params.widgets.threshold: Enter a number from 0 to 10." in refused, refused

    def test_widget_values_not_given_by_name(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        refused = self._refused(client, user, token, monkeypatch, target="chart", widgets=["max"])
        assert "params.widgets must map each widget's name to its new value" in refused, refused

    def test_a_change_the_node_already_has(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        refused = self._refused(client, user, token, monkeypatch, target="pool", dataPool={"insideChart": "MERGE_OR"})
        assert (
            "params changes nothing: the Data Pool node already has Conflict inside visualization: Merge (OR)"
        ) in refused, refused

    def test_a_request_that_changes_no_setting(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        refused = self._refused(client, user, token, monkeypatch, target="pool")
        assert "params names no setting to change: give dataPool, simpleVis or widgets" in refused, refused
        refused = self._refused(client, user, token, monkeypatch, target="chart", content="return 1")
        assert (
            "params has keys node.settings.write does not take: content "
            "(it takes nodeId, dataPool, simpleVis, widgets)"
        ) in refused, refused


@pytest.mark.parametrize("as_it_writes", [False, True], ids=["while-it-waits", "as-it-writes"])
class TestAChangeToANodeRemovedMeanwhile:
    """The person removes the node after the change's mint read the dataflow,
    while the change waits for anyone in its node
    (``changes.wait_for_people``) or right before its own write: nothing
    lands, the agent is told the node was removed, not that it changed, no
    point of the history is the change's, and the chat keeps no change an
    Undo could take back, and lets go of none it kept before."""

    def _removed_meanwhile(self, client, user, token, monkeypatch, *, as_it_writes: bool, off_the_doc: bool = False,
                           before_the_run=None):
        """The project, its attachment, the run's reply, what the model was
        told of its request, and each time the person removed the node.
        *off_the_doc*: the person's write also gives the view a field the
        doc's layout has no place for (``place``), so it, and the change's
        write after it, go to the file alone (``dataflow_docs._without_doc``).
        *before_the_run*, given the project and the attachment, runs before
        the run is asked."""
        from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.tests.test_agents.test_agent_changes import _person_writes

        project = _project(client, user, token, _nodes())
        _install(client, token, project, NB)
        att = _attach(client, token, project, NB, target={"kind": "node", "targetId": "pool"})
        if before_the_run is not None:
            before_the_run(project, att)
        wait, write = agents_changes.wait_for_people, dataflow_docs.write
        removed: list = []

        def removes(flow):
            flow["nodes"] = [node for node in flow["nodes"] if node["id"] != "pool"]
            if off_the_doc:
                for node in flow["nodes"]:
                    if node["id"] == "view":
                        node["place"] = "here"

        def waits(*args, **kwargs):
            if not removed:
                removed.append(True)
                _person_writes(user, project, removes)
            return wait(*args, **kwargs)

        def writes(user_key, project_id, spec, actor, **kwargs):
            if actor.what == "apply" and not removed:
                removed.append(True)
                _person_writes(user, project, removes)
            return write(user_key, project_id, spec, actor, **kwargs)

        if as_it_writes:
            monkeypatch.setattr(dataflow_docs, "write", writes)
        else:
            monkeypatch.setattr(agents_changes, "wait_for_people", waits)
        calls = _script(monkeypatch, [_request(dataPool={"betweenCharts": "MERGE_AND"}), "Changed it."])
        body = _run(client, token, project, att, "change it")
        return project, att, body, _tool_results(calls[-1], TOOL), removed

    def _nothing_landed(self, client, user, token, project, att, body, said) -> None:
        from utk_curio.backend.app.collaboration import history

        assert not [p for p in body["content"] if p["type"] in ("change", "proposal")], body["content"]
        [said] = said
        assert said.startswith(f"[tool result] {TOOL}: refused"), said
        assert "was removed while you worked" in said, said
        assert "pool" not in _saved(user, project)
        assert not [point for point in _points(user, project) if point["kind"] == history.AGENT], _points(user, project)
        turns = client.get(
            f"/api/agents/projects/{project}/attachments/{att}/session", headers=_auth(token),
        ).get_json()["turns"]
        assert not [p for t in turns for p in t.get("content") or [] if p.get("changeId")], turns[-1]

    def test_it_is_refused_and_the_agent_is_told_the_node_was_removed(
        self, client, user_and_token, tmp_curio, monkeypatch, as_it_writes,
    ):
        user, token = user_and_token
        project, att, body, said, removed = self._removed_meanwhile(
            client, user, token, monkeypatch, as_it_writes=as_it_writes)
        assert removed, "the change never waited, or never wrote"
        self._nothing_landed(client, user, token, project, att, body, said)

    def test_a_write_to_the_file_alone_is_refused_too_and_the_node_stays_out(
        self, client, user_and_token, tmp_curio, monkeypatch, as_it_writes,
    ):
        """The write to the file alone makes the doc's merge against the file,
        so it refuses the change as the doc does, and the node removed
        meanwhile does not come back with it. A change that finds the node
        gone once it waited writes nothing."""
        from utk_curio.backend.tests.test_agents.test_agent_changes import _to_the_file_alone

        user, token = user_and_token
        alone = _to_the_file_alone(monkeypatch)
        project, att, body, said, removed = self._removed_meanwhile(
            client, user, token, monkeypatch, as_it_writes=as_it_writes, off_the_doc=True)
        assert removed, "the change never waited, or never wrote"
        # The person's write went to the file alone, then the change's.
        assert ("apply" in alone) is as_it_writes and alone[:2] == ["edit", "apply" if as_it_writes else "title"], alone
        self._nothing_landed(client, user, token, project, att, body, said)
        # What the person wrote beside the removal stays theirs.
        assert _saved(user, project)["view"].get("place") == "here", _saved(user, project)["view"]

    def test_a_refused_change_lets_go_of_none_the_chat_kept_before_it(
        self, client, user_and_token, tmp_curio, monkeypatch, as_it_writes,
    ):
        """The chat keeps its last ``changes.CHANGES_KEPT`` changes, and it
        keeps that many already: the refused change takes none of them off,
        so the oldest, and its Undo, stay. Keeping the change before its
        write let the oldest go, and taking the refused one off after did not
        bring it back."""
        from utk_curio.backend.tests.test_agents.test_agent_changes import _changes_kept_already, _kept_changes

        user, token = user_and_token
        older: list = []
        project, att, body, said, removed = self._removed_meanwhile(
            client, user, token, monkeypatch, as_it_writes=as_it_writes,
            before_the_run=lambda project, att: older.extend(_changes_kept_already(user, project, att)))
        assert removed, "the change never waited, or never wrote"
        self._nothing_landed(client, user, token, project, att, body, said)
        assert _kept_changes(user, project, att) == older


class TestAChangeBesideCodeWrittenMeanwhile:
    """The change waits for anyone in its node after its mint read the
    dataflow (``changes.wait_for_people``), and the person types in the
    node's code meanwhile: the setting lands, and the code stays the
    person's. So it does where the person's write also gives the view a
    field the doc's layout has no place for (``place``), so it, and the
    change's write after it, go to the file alone
    (``dataflow_docs._without_doc``), which merges the node field by field as
    the doc does."""

    #: The chart's code as the person leaves it.
    THEIRS = "return input_0.groupby('tract')['shadow'].agg([!! combine !!]).round(1)"

    def _typed_meanwhile(self, client, user, token, monkeypatch, *, off_the_doc: bool):
        """The project, the chat, the run's reply, and each time the person
        typed."""
        from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
        from utk_curio.backend.tests.test_agents.test_agent_changes import _person_writes

        project = _project(client, user, token, _nodes())
        _install(client, token, project, NB)
        att = _attach(client, token, project, NB, target={"kind": "node", "targetId": "chart"})
        wait = agents_changes.wait_for_people
        typed: list = []

        def types(flow):
            for node in flow["nodes"]:
                if node["id"] == "chart":
                    node["content"] = self.THEIRS
                elif node["id"] == "view" and off_the_doc:
                    node["place"] = "here"

        def waits(*args, **kwargs):
            if not typed:
                typed.append(True)
                _person_writes(user, project, types)
            return wait(*args, **kwargs)

        monkeypatch.setattr(agents_changes, "wait_for_people", waits)
        _script(monkeypatch, [_request(widgets={"combine": "max"}), "Changed it."])
        body = _run(client, token, project, att, "change it")
        return project, att, body, typed

    @pytest.mark.parametrize("off_the_doc", [False, True], ids=["in-the-doc", "to-the-file-alone"])
    def test_the_setting_lands_and_the_code_stays_the_persons(
        self, client, user_and_token, tmp_curio, monkeypatch, off_the_doc,
    ):
        from utk_curio.backend.app.agents.application import attachments
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key
        from utk_curio.backend.tests.test_agents.test_agent_changes import _to_the_file_alone

        user, token = user_and_token
        alone = _to_the_file_alone(monkeypatch)
        project, att, body, typed = self._typed_meanwhile(client, user, token, monkeypatch, off_the_doc=off_the_doc)

        assert typed, "the change never waited"
        assert [p for p in body["content"] if p["type"] == "change"], body["content"]
        saved = _saved(user, project)
        assert saved["chart"]["content"] == self.THEIRS, "the change put back the code it read over the person's"
        widgets = {w["name"]: w for w in saved["chart"]["metadata"]["widgets"]}
        assert widgets["combine"]["value"] == "max", widgets
        assert saved["view"].get("place") == ("here" if off_the_doc else None), saved["view"]
        record = attachments.get_attachment(projects_storage.read_spec(_user_dir_key(user), project), att)
        assert (record or {}).get("title") == "Title", f"the chat's first turn wrote no title: {record}"
        # The person's write, the change's, then the chat's title, which its
        # first turn writes, went to the file alone, the view keeping the
        # person's field the layout has no place for; or none did.
        assert alone == (["edit", "apply", "title"] if off_the_doc else []), alone


class TestUndoPutsTheOldValuesBack:
    def test_undo_puts_back_each_setting_it_changed_as_a_new_point(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att, change, _, _ = _change(
            client, user, token, monkeypatch, target="pool", dataPool={"betweenCharts": "MERGE_AND"},
        )
        before = len(_points(user, project))
        response = _undo(client, token, project, att, change)
        assert response.status_code == 200, response.get_json()
        assert response.get_json()["status"] == "undone"
        # The mode it left was never the change's: it stays.
        assert _saved(user, project)["pool"]["metadata"]["dataPool"] == {"insideChart": "MERGE_OR"}
        # A canvas no doc binds takes the old values through the node's setters.
        steps = response.get_json()["canvas"]
        assert [step["kind"] for step in steps] == ["node-settings-applied"] * len(steps)
        assert steps[-1]["settings"]["dataPool"] == {"insideChart": "MERGE_OR"}
        # The Undo is a point of its own, the person's, after the agent's.
        points = _points(user, project)
        assert len(points) > before
        assert points[-1]["by"]["kind"] == "person", points[-1]
        # The card says undone, and a second Undo is refused.
        turns = client.get(
            f"/api/agents/projects/{project}/attachments/{att}/session", headers=_auth(token),
        ).get_json()["turns"]
        [card] = [p for t in turns for p in t.get("content") or [] if p.get("changeId") == change["changeId"]]
        assert card["status"] == "undone"
        assert _undo(client, token, project, att, change).status_code == 409

    def test_undo_takes_back_a_joins_operation_the_change_picked(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att, change, _, _ = _change(
            client, user, token, monkeypatch, target="join", widgets={"operation": "within"},
        )
        assert _saved(user, project)["join"]["metadata"]["widgets"][0] == {**OPERATION, "value": "within"}
        response = _undo(client, token, project, att, change)
        assert response.status_code == 200, response.get_json()
        # The operation goes back to what the node held, the join's default;
        # the output it kept was never the change's.
        assert _saved(user, project)["join"]["metadata"]["widgets"] == [
            {**OPERATION, "value": "intersects"}, {**OUTPUT, "value": "counts"},
        ]
        assert [(step["kind"], step["nodeId"], step["settings"]) for step in response.get_json()["canvas"]] == [
            ("node-settings-applied", "join", {"widgets": {"operation": "intersects"}}),
        ]

    def test_undo_puts_a_widgets_value_back_to_its_default(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att, change, _, _ = _change(
            client, user, token, monkeypatch, target="chart", widgets={"combine": "max"},
        )
        assert _undo(client, token, project, att, change).status_code == 200
        widgets = {w["name"]: w for w in _saved(user, project)["chart"]["metadata"]["widgets"]}
        assert widgets["combine"].get("value", widgets["combine"]["default"]) == "mean"

    def test_undo_puts_a_views_time_column_back_to_what_it_read(self, client, user_and_token, tmp_curio, monkeypatch):
        """The view held no Time column before the change and read t_s: its
        Undo puts t_s back, in the widget the change gave it."""
        user, token = user_and_token
        project, att, change, said, _ = _change(
            client, user, token, monkeypatch, target="view", widgets={"time_column": "walked_s"},
        )
        assert change is not None, said
        response = _undo(client, token, project, att, change)
        assert response.status_code == 200, response.get_json()
        widgets = _saved(user, project)["view"]["metadata"]["widgets"]
        assert [(w["name"], w.get("value", w["default"])) for w in widgets] == [("time_column", "t_s")]
        assert [(step["kind"], step["nodeId"], step["settings"]) for step in response.get_json()["canvas"]] == [
            ("node-settings-applied", "view", {"widgets": {"time_column": "t_s"}}),
        ]

    def test_a_setting_someone_changed_after_is_kept_and_the_undo_refused(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att, change, _, _ = _change(
            client, user, token, monkeypatch, target="pool", dataPool={"betweenCharts": "MERGE_AND"},
        )
        # The user picks another mode in the pool after the agent's change.
        nodes = _nodes()
        nodes[0]["metadata"]["dataPool"] = {"insideChart": "MERGE_OR", "betweenCharts": "MERGE_OR"}
        _resave(client, token, project, nodes)

        response = _undo(client, token, project, att, change)
        assert response.status_code == 409, response.get_json()
        assert "changed this node after; nothing was undone." in response.get_json()["error"]
        assert _saved(user, project)["pool"]["metadata"]["dataPool"] == {
            "insideChart": "MERGE_OR", "betweenCharts": "MERGE_OR",
        }

    def test_what_the_change_does_not_touch_may_change_after_and_undo_still_works(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Undo checks only what the change touches: the node moved and its
        other widget given a value, Undo still puts the one it set back."""
        user, token = user_and_token
        project, att, change, _, _ = _change(
            client, user, token, monkeypatch, target="chart", widgets={"combine": "max"},
        )
        nodes = _nodes()
        nodes[3]["x"] = 1500
        nodes[3]["metadata"]["widgets"][0]["value"] = "max"
        nodes[3]["metadata"]["widgets"][1]["value"] = 7
        _resave(client, token, project, nodes)

        response = _undo(client, token, project, att, change)
        assert response.status_code == 200, response.get_json()
        widgets = {w["name"]: w for w in _saved(user, project)["chart"]["metadata"]["widgets"]}
        assert widgets["combine"].get("value", widgets["combine"]["default"]) == "mean"
        assert widgets["threshold"]["value"] == 7
