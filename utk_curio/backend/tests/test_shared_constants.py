"""The constants the browser and the server share are read from one set of
JSON files, by both.

``utk_curio/frontend/urban-workflows/src/contracts/`` holds them, one file per
vocabulary or table: the frontend imports each, and the backend reads it
through ``utk_curio/common/shared_constants.py``. These tests hold every
backend constant to its file, and find no Python module of Curio spelling a
shared sentence or palette color of its own. Jest's
``src/tests/contracts/sharedConstants.test.ts`` holds the frontend to the same
files. Every module is imported inside its test, so a checkout without the
files or the reader fails each test on its own.
"""
from __future__ import annotations

import ast
import json
import os
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = REPO_ROOT / "utk_curio" / "frontend" / "urban-workflows" / "src" / "contracts"

#: Each shared file, by its name without ``.json``.
FILES = (
    "renderCauses", "solveStopReasons", "agentCategories", "noteColors", "autkGrammar", "visDefaults", "nodeSettings",
    "dashboardRuns", "agentInstalls", "catalogCode", "interactionEdges", "agentPictures",
)


def _file(name: str):
    path = CONTRACTS / f"{name}.json"
    assert path.is_file(), f"{path} is missing"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", FILES)
def test_the_backend_reads_each_file_from_the_frontends_folder(name):
    from utk_curio.common import shared_constants

    assert shared_constants.CONTRACTS_DIR.resolve() == CONTRACTS.resolve()
    expected = _file(name)
    assert shared_constants.read(name) == expected


def test_a_key_given_twice_is_refused_where_json_would_keep_the_last():
    from utk_curio.common import shared_constants

    with pytest.raises(ValueError, match="'budget'"):
        shared_constants.parse('{"phrases": {"budget": "a", "session": "b", "budget": "c"}}')
    with pytest.raises(ValueError, match="'least'"):
        shared_constants.parse('{"rules": [{"layers": {"least": 1, "least": 2}}]}')
    # Read as JSON.parse reads it: no NaN or Infinity.
    with pytest.raises(ValueError, match="NaN"):
        shared_constants.parse('{"minContrast": NaN}')
    assert shared_constants.parse('{"a": {"b": [1, 2]}, "c": 4.5}') == {"a": {"b": [1, 2]}, "c": 4.5}


def test_why_a_render_drew_nothing_is_the_files():
    from utk_curio.backend.app.agents.domain import contracts

    data = _file("renderCauses")
    assert contracts.EMPTY_RENDER_KIND == data["emptyRenderKind"]
    assert [(c.name, c.document_at_fault, c.description) for c in contracts.RENDER_CAUSES] == [
        (name, cause["documentAtFault"], cause["description"]) for name, cause in data["causes"].items()
    ]
    assert contracts.EMPTY_RENDER_CAUSES == tuple(data["causes"])
    for name, cause in data["causes"].items():
        assert contracts.is_document_at_fault(name) is cause["documentAtFault"], name


def test_why_a_repair_loop_stopped_is_the_files():
    from utk_curio.backend.app.agents.application.solve import rounds
    from utk_curio.backend.app.agents.domain import contracts

    phrases = _file("solveStopReasons")["phrases"]
    assert [(r.key, r.phrase) for r in contracts.SOLVE_STOP_REASONS] == list(phrases.items())
    assert contracts.STOPPED_BY_PHRASES == phrases
    assert list(contracts.STOPPED_BY_PHRASES) == list(phrases)
    assert rounds.STOPPED_BY_PHRASES is contracts.STOPPED_BY_PHRASES


def test_the_agent_categories_are_the_files():
    from utk_curio.backend.app.agents.domain.manifest import AGENT_CATEGORIES

    assert AGENT_CATEGORIES == tuple(_file("agentCategories")["categories"])


def test_a_notes_colors_are_the_files():
    """The palette, the default, the inks, the links and the contrast an
    agent's note is saved by, which the application layer hands the rules,
    and the pairing the frontend draws: the dark ink and its link on a light
    note, the light ink and its link on a dark one."""
    from utk_curio.backend.app.packages.application.note_palette import NOTE_PALETTE as palette
    from utk_curio.backend.app.packages.domain import node_appearance as appearance

    data = _file("noteColors")
    assert list(palette.colors.items()) == list(data["colors"].items())
    assert palette.default_name == data["defaultColor"]
    assert palette.default_background == data["colors"][data["defaultColor"]]
    assert palette.min_contrast == data["minContrast"]
    assert (palette.dark_foreground, palette.light_foreground) == (data["inks"]["dark"], data["inks"]["light"])
    assert (palette.link_on_light, palette.link_on_dark) == (data["links"]["onLight"], data["links"]["onDark"])
    light = appearance.derived_colors(data["defaultColor"], palette)
    dark = appearance.derived_colors("#000000", palette)
    assert (light["foreground"], light["link"]) == (data["inks"]["dark"], data["links"]["onLight"])
    assert (dark["foreground"], dark["link"]) == (data["inks"]["light"], data["links"]["onDark"])
    for name, color in data["colors"].items():
        assert appearance.derived_colors(name, palette)["background"] == color, name
    assert appearance.resolve_background(None, palette) == data["colors"][data["defaultColor"]]


def test_the_autark_facts_are_the_files_and_its_families_the_vendored_schemas():
    from utk_curio.backend.app.agents.domain import contracts

    data = _file("autkGrammar")
    assert contracts.INPUT_TABLE_PREFIX == data["inputTablePrefix"]
    assert contracts.input_table_name(3) == f"{data['inputTablePrefix']}3"
    assert contracts.AUTK_VIEW_RULES == data["viewRules"]
    # A map and a plot both draw; two views of one id are told the file's words.
    assert contracts.autk_view_problem({"map": {}, "plot": {}}) is None
    assert contracts.autk_view_problem({"map": {"id": "a"}, "plot": {"id": "a"}}) == (
        data["viewRules"]["sharedId"].replace("{id}", "a"))
    # The node routes the families the file lists; the grammar defines them.
    assert data["families"] == list(contracts.autk_families(contracts.load_autk_schema()))
    # What the starter colors a layer with, by the ladder's rules that color one.
    assert contracts.AUTK_STARTER_COLORING == data["starterColoring"]
    assert set(data["starterColoring"]) <= {rule.id for rule in contracts.AUTK_STARTER_LADDER}


def _rule(rule) -> dict:
    """A starter rule as the file writes it."""
    def count(c):
        return {"least": c.least, **({"most": c.most} if c.most is not None else {})}

    return {
        "id": rule.id,
        **({"layers": count(rule.layers)} if rule.layers is not None else {}),
        **({"row": dict(rule.row)} if rule.row else {}),
        "columns": {role: count(c) for role, c in rule.columns},
        "produces": rule.produces,
        "description": rule.description,
    }


def test_what_a_visualization_node_does_by_itself_is_the_files():
    from utk_curio.backend.app.agents.domain import contracts

    data = _file("visDefaults")
    assert contracts.VEGA_SCHEMA_URL == data["vegaSchemaUrl"]
    assert contracts.COLUMN_ROLES == tuple(data["columnRoles"])
    assert [(e.role, list(e.names), list(e.prefixes)) for e in contracts.DTYPE_ROLES] == [
        (e["role"], e["names"], e["prefixes"]) for e in data["dtypeRoles"]
    ]
    assert [_rule(r) for r in contracts.VEGA_STARTER_LADDER] == data["vegaStarterLadder"]
    assert [_rule(r) for r in contracts.AUTK_STARTER_LADDER] == data["autkStarterLadder"]
    assert contracts.IMAGE_COLUMNS == tuple(data["imageColumns"])
    assert contracts.IMAGE_EXTENSIONS == tuple(data["imageExtensions"])
    assert contracts.IMAGE_MATCH_THRESHOLD == data["imageMatchThreshold"]


def test_what_a_dashboard_viewer_never_changes_and_the_run_token_header_are_the_files():
    from utk_curio.backend.app import RUN_TOKEN_HEADER
    from utk_curio.backend.app.runs import viewer

    data = _file("dashboardRuns")
    assert viewer.READ_ONLY_WIDGET_KINDS == set(data["readOnlyWidgetKinds"])
    assert viewer.RUN_TOKEN_HEADER == RUN_TOKEN_HEADER == data["runTokenHeader"]
    # The code by which a page opened under another sign-in loads itself again.
    assert viewer.OPENED_AS_ANOTHER == data["openedAsAnother"]


def test_the_code_by_which_a_dashboards_page_has_a_raster_made_again_is_the_files():
    from utk_curio.backend.app.projects import handed_on_rasters

    assert handed_on_rasters.GONE == _file("dashboardRuns")["rasterGone"]


def test_the_router_keys_on_the_header_and_the_query_the_file_names(tmp_path):
    """Every request of the canvas and the dashboard names its dataflow in
    the file's header, and the room's socket in the file's query argument of
    its handshake: nginx routes each by them (``cli/backend_group.py``), and
    the backend's CORS list names the file's header."""
    from utk_curio.backend.app import DATAFLOW_HEADER
    from utk_curio.cli import backend_group
    from utk_curio.common import backend_processes, shared_constants

    route = _file("dataflowRoute")
    read = shared_constants.read("dataflowRoute")
    assert read == route
    assert (backend_processes.ROUTE_HEADER, backend_processes.ROUTE_QUERY) == (route["header"], route["query"])
    assert (backend_group.ROUTE_HEADER, backend_group.ROUTE_QUERY) == (route["header"], route["query"])
    assert DATAFLOW_HEADER == route["header"]
    text = backend_group.nginx_config(host="127.0.0.1", port=5999, ports=[7000, 7001], folder=tmp_path)
    variable = "$http_" + route["header"].lower().replace("-", "_")
    assert f"map {variable} $curio_key" in text
    assert f"map $arg_{route['query']} $curio_key_from_query" in text


def test_a_page_on_another_origin_may_send_the_dataflow_header(tmp_path, monkeypatch):
    """The canvas and the backend sit on two origins wherever a deployment
    gives the backend an address of its own, as CI's stacks do, so every
    request that names its dataflow is preflighted: the header must be one a
    page may send (Allow-Headers), or each such request fails before it is
    sent. The header is the one the router reads, which the test above holds
    to the file."""
    from utk_curio.backend.app import CORS_HEADERS, create_app
    from utk_curio.backend.extensions import db
    from utk_curio.backend.tests._unit_fixtures import TestConfig
    from utk_curio.common.backend_processes import ROUTE_HEADER as header

    allowed = {name.strip().lower() for name in CORS_HEADERS["Access-Control-Allow-Headers"].split(",")}
    exposed = {name.strip().lower() for name in CORS_HEADERS["Access-Control-Expose-Headers"].split(",")}
    assert header.lower() in allowed
    assert header.lower() not in exposed, "a request header, not one the page reads off an answer"

    (tmp_path / ".curio" / "data").mkdir(parents=True)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    application = create_app(TestConfig, startup_work=False)
    with application.app_context():
        db.create_all()
        try:
            preflight = application.test_client().options("/api/runs/r1/stream", headers={
                "Origin": "http://localhost:8080", "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": f"authorization,{header.lower()}",
            })
        finally:
            db.session.remove()
            db.drop_all()
    assert preflight.status_code == 204
    answered = {name.strip().lower() for name in preflight.headers["Access-Control-Allow-Headers"].split(",")}
    assert {"authorization", header.lower()} <= answered


def test_the_installs_a_dataflows_owner_reviews_are_the_files():
    """The tools whose Apply installs into an account, which an editor the
    owner invited leaves to the owner: each is a mutate tool an agent asks for."""
    from utk_curio.backend.app.agents.application import editors, tools

    named = _file("agentInstalls")["tools"]
    assert editors.ACCOUNT_INSTALL_TOOLS == frozenset(named)
    assert len(named) == len(set(named)) > 0
    for tool in named:
        assert tools.REGISTRY[tool].effect == "mutate", tool


def test_each_tool_that_changes_something_lands_it_or_installs():
    """A tool of the registry that changes something lands its work at once as
    the agent's change, of the kind its contract names, which has an Undo, or
    it is one of the file's installs, whose review a person applies. The page
    takes any tool but an install for one that lands (``landsAsAChange``)."""
    from utk_curio.backend.app.agents.application import editors, tools
    from utk_curio.backend.app.agents.application.proposals import changes

    installs = frozenset(_file("agentInstalls")["tools"])
    mutate = {tool_id for tool_id, contract in tools.REGISTRY.items() if contract.effect == "mutate"}
    assert changes.CHANGE_TOOLS == frozenset(changes.KIND_OF_TOOL) and changes.CHANGE_TOOLS
    assert not changes.CHANGE_TOOLS & installs
    assert changes.CHANGE_TOOLS | installs == mutate
    assert set(changes.KIND_OF_TOOL.values()) == {
        changes.CONTENT, changes.SETTINGS, changes.NODE, changes.PLAN, changes.SCENARIO, changes.DASHBOARD,
        changes.SELECTION, changes.NETWORK}
    assert editors.ACCOUNT_INSTALL_TOOLS == installs


def test_a_pictures_bounds_and_why_a_tab_draws_none_are_the_files():
    """The longest side and the most bytes of a picture an agent sees
    (``view.picture``), which the tab scales to, the sandbox's reads draw
    to (``media.picture``) and the server refuses past, and the reasons a
    tab of the asker's gives for drawing none."""
    from utk_curio.backend.app.agents.domain import pictures
    from utk_curio.sandbox.reads import media

    data = _file("agentPictures")
    assert (pictures.MAX_SIDE, pictures.MAX_BYTES) == (data["maxSide"], data["maxBytes"]) == (1600, 1024 * 1024)
    assert pictures.DECLINES == frozenset(data["declines"]) and len(data["declines"]) == len(pictures.DECLINES)
    # The sandbox reads no contract file, so the bounds of the pictures its
    # reads draw for an agent are copies, held to the file here.
    assert (media.PICTURE_EDGE, media.PICTURE_BYTES) == (data["maxSide"], data["maxBytes"])


def test_the_starter_tables_are_well_formed():
    from utk_curio.backend.app.agents.domain import contracts

    families = contracts.autk_families(contracts.load_autk_schema())
    for rules in (contracts.VEGA_STARTER_LADDER, contracts.AUTK_STARTER_LADDER):
        ids = [rule.id for rule in rules]
        assert len(set(ids)) == len(ids)
        for rule in rules:
            assert {role for role, _ in rule.columns} <= set(contracts.COLUMN_ROLES), rule.id
            # The description is one line of the preamble's list.
            assert rule.description and "\n" not in rule.description, rule.id
    for rule in contracts.AUTK_STARTER_LADDER:
        assert rule.layers is not None, rule.id
        assert rule.produces in families, rule.id
    assert all(rule.layers is None for rule in contracts.VEGA_STARTER_LADDER)
    # The browser reads a rule's row in the Autark ladder alone.
    assert all(rule.row == () for rule in contracts.VEGA_STARTER_LADDER)
    assert {entry.role for entry in contracts.DTYPE_ROLES} <= set(contracts.COLUMN_ROLES)


def test_the_starter_ladder_tells_a_photo_of_map_tiles_by_the_row_its_dataset_holds():
    """The one rule that asks for a row asks for the ``ext`` a photo kept as
    map tiles has in its table, which the sandbox names and the Data Catalog
    writes: the browser reads no Python, so its word is held to theirs here."""
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.sandbox.util.collections import TILES_EXT

    assert [rule.row for rule in contracts.AUTK_STARTER_LADDER if rule.row] == [(("ext", TILES_EXT),)]


class TestTheRenderCauseTable:
    def test_the_cause_names_and_their_order(self):
        from utk_curio.backend.app.agents.domain import contracts

        assert contracts.EMPTY_RENDER_CAUSES == (
            "no-layers", "no-input-rows", "nothing-drawn", "empty-source",
        )

    def test_only_no_input_rows_spares_the_document(self):
        from utk_curio.backend.app.agents.domain import contracts

        at_fault = {c.name: c.document_at_fault for c in contracts.RENDER_CAUSES}
        assert at_fault == {
            "no-layers": True, "no-input-rows": False,
            "nothing-drawn": True, "empty-source": True,
        }

    def test_an_unknown_cause_is_still_the_documents_fault(self):
        from utk_curio.backend.app.agents.domain import contracts

        assert contracts.is_document_at_fault("teleported") is True
        assert contracts.is_document_at_fault("") is True
        assert contracts.is_document_at_fault(None) is True

    def test_every_cause_is_described_in_one_line(self):
        from utk_curio.backend.app.agents.domain import contracts

        for cause in contracts.RENDER_CAUSES:
            assert cause.description and "\n" not in cause.description


def _shared_sentences_and_colors() -> list[str]:
    """Every value of the shared files with a space in it (a sentence, a
    phrase or a description), and every color of a note's palette."""
    found: list[str] = []

    def walk(value):
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str) and " " in value:
            found.append(value)

    for name in FILES:
        walk(_file(name))
    found += [c for c in _file("noteColors")["colors"].values() if re.fullmatch(r"#[0-9a-f]{6}", c)]
    return sorted(set(found))


def _docstrings(tree: ast.AST) -> set[int]:
    nodes = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                nodes.add(id(body[0].value))
    return nodes


def test_how_node_code_names_a_catalog_item_is_the_files():
    from utk_curio.backend.app.datasets.domain import catalog_item, code_refs
    from utk_curio.backend.app.execution import code_references
    from utk_curio.sandbox.util import collections

    code = _file("catalogCode")
    item = code["itemId"]
    assert catalog_item.LOADED_VARIABLES == code["loadedVariables"]
    assert catalog_item.KEPT_IN_CODE == frozenset(code["keptInCode"]) <= set(code["loadedVariables"])
    assert catalog_item.LOADER_OPTIONS == code["loaderOptions"]
    for fmt, variable in code["loadedVariables"].items():
        snippet = catalog_item.loader_snippet(fmt, None, "data.utk.example")
        options = code["loaderOptions"].get(fmt, "")
        assert snippet["code"] == f'{variable} = curio_load_data("data.utk.example"{options})', fmt
        assert snippet["returnVariable"] == (None if fmt in code["keptInCode"] else variable), fmt
    assert code_refs.ITEM_ID == item
    assert code_refs.MODEL_CALL_RE.findall("m = curio_load_model('model.curio.ddrnet23-slim')") == [
        ("'", "model.curio.ddrnet23-slim")
    ]
    assert code_references.DATASET_ID_RE.pattern == f"^{item}$"
    # The sandbox reads no contract file, so its copy is held to the file here.
    assert collections._ID_RE.pattern == f"^{item}$"
    # An id never ends the Python string a generator writes it into.
    for bad in ('a"b', "a'b", "a\\b", "a b", "-a", "a" * 201):
        assert not catalog_item.is_safe_dataset_id(bad), bad
    assert catalog_item.is_safe_dataset_id("data.utk.chicago-tracts@1")


def test_no_code_of_curio_but_the_sandboxs_spells_the_item_id():
    item = _file("catalogCode")["itemId"]
    copies = []
    for folder, dirs, files in os.walk(REPO_ROOT / "utk_curio"):
        dirs[:] = [d for d in dirs if d not in {"tests", "node_modules", "dist", "__pycache__", "vendor", "_shipped"}]
        for name in files:
            path = Path(folder, name)
            if path.suffix in {".py", ".ts", ".tsx", ".js", ".mjs"} and item in path.read_text(
                encoding="utf-8", errors="ignore"
            ):
                copies.append(path.relative_to(REPO_ROOT).as_posix())
    assert sorted(copies) == ["utk_curio/sandbox/util/collections.py"]


def test_no_python_module_of_curio_spells_a_shared_sentence_or_color():
    # A string written out in a module is a second copy, which the file's
    # next change leaves behind. Docstrings may name a value; code reads it.
    values = set(_shared_sentences_and_colors())
    assert len(values) > 20
    copies = []
    for path in sorted((REPO_ROOT / "utk_curio").rglob("*.py")):
        if {"tests", "node_modules", "__pycache__"} & set(path.relative_to(REPO_ROOT).parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        skip = _docstrings(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value in values and id(node) not in skip:
                copies.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}: {node.value!r}")
    assert copies == []
