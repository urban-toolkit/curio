"""A node that holds a document of its package's grammar: the check of the document before the package's function takes it, and the words the node stops with.

The node's code is one call, ``return plan(checked({...}))``, and ``checked``
is the sandbox's, for a run that came with the grammar's rules alone
(``util/documents.py``). Each run here is made both ways, in this process, as
a sandbox whose isolation is off makes it, and as the isolated child does.

- **Mistakes**: every one the rules find, each with its place and in words of
  its own, all at once. Those of a wrong choice and a wrong name are the
  editor's too: ``documentWords.cases.json`` beside
  ``src/utils/references/documentWords.ts`` holds the cases both sides run.
- **What a chip brought**: a table, a layer, a raster or any other value that is
  no JSON is not asked, and neither is a rule that compares a whole value which
  holds one; a list or an object is.
- **Errors**: one whose class a module of the package defines shows its message
  alone, any other its whole traceback, as a code node's does.
- **Any other node** has no ``checked``, and shows its errors whole.

New code is imported inside each test, so a checkout without it fails each
test on its own.
"""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest

from utk_curio.sandbox.isolation import child, protocol
from utk_curio.sandbox.util import staging
from utk_curio.sandbox.util.db import init_db, release_connection

REPO_ROOT = Path(__file__).resolve().parents[3]
WORDS_FILE = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/references/documentWords.cases.json"
WORDS = (json.loads(WORDS_FILE.read_text(encoding="utf-8")) if WORDS_FILE.is_file()
         else {"rules": {}, **{kind: [{"name": kind}] for kind in ("choices", "names", "documents")}})
PACKAGE = REPO_ROOT / "utk_curio/backend/tests/test_frontend/packages/test.garden-plans@1"
NODE_TYPE = "test.garden-plans/garden-plan"
MODULES = {"root": str(PACKAGE / "sources"), "names": ["garden_plan"]}


def _named(kind: str):
    return pytest.mark.parametrize("case", WORDS[kind], ids=[case["name"] for case in WORDS[kind]])


def _rules() -> dict:
    return json.loads((PACKAGE / "grammars" / "garden-plan.schema.json").read_text(encoding="utf-8"))


# --- The words of a mistake -----------------------------------------------------------


@_named("choices")
def test_a_wrong_choice_names_the_one_meant_and_what_it_takes(case):
    from utk_curio.sandbox.util.documents import wrong_choice

    assert wrong_choice(case["value"], case["choices"]) == case["says"]


@_named("names")
def test_a_wrong_name_names_the_one_meant_and_those_there_are(case):
    from utk_curio.sandbox.util.documents import wrong_name

    assert wrong_name(case["word"], case["names"]) == case["says"]


@_named("documents")
def test_a_mistake_in_a_document_says_where_it_is(case):
    from utk_curio.sandbox.util.documents import problems_in

    found = problems_in(json.loads(case["text"]), case.get("rules", WORDS["rules"]))
    assert sorted(found) == sorted([f"{case['place']}: {case['says']}", *case.get("beside", [])])


#: One mistake of each keyword: the rules of ``x``, its value, and what is said of it.
KEYWORDS = {
    "type": ({"type": "number"}, "two", "x: 'two' is not a number"),
    "types": ({"type": ["integer", "null"]}, True, "x: true is not a whole number or null"),
    "enum": ({"enum": ["a", "b"]}, "c", "x: 'c' is not one of its choices. It takes a, b"),
    "const": ({"const": "a"}, "b", "x: 'b' is not one of its choices. It takes a"),
    "minimum": ({"minimum": 1}, 0, "x: 0 is below 1, the least it takes"),
    "maximum": ({"maximum": 1}, 1.5, "x: 1.5 is above 1, the most it takes"),
    "exclusiveMinimum": ({"exclusiveMinimum": 0}, 0, "x: 0 is not above 0"),
    "exclusiveMaximum": ({"exclusiveMaximum": 9}, 9, "x: 9 is not below 9"),
    "multipleOf": ({"multipleOf": 3}, 10, "x: 10 is no multiple of 3"),
    "minLength": ({"minLength": 1}, "", "x: '' is shorter than 1 character"),
    "maxLength": ({"maxLength": 2}, "abc", "x: 'abc' is longer than 2 characters"),
    "pattern": ({"pattern": "^[a-z]+$", "description": "lower-case letters"}, "A",
                "x: 'A' is not written as it has to be: lower-case letters"),
    "pattern-and-a-line-break-at-the-end": ({"pattern": "^[a-z]+$"}, "plot\n", "x: 'plot\n' is not written as it has to be: ^[a-z]+$"),
    "pattern-that-says-nothing": ({"pattern": "^[a-z]+$"}, "A", "x: 'A' is not written as it has to be: ^[a-z]+$"),
    "minItems": ({"minItems": 2}, [1], "x: it holds 1, and takes at least 2"),
    "maxItems": ({"maxItems": 1}, [1, 2], "x: it holds 2, and takes at most 1"),
    "items-after-the-places": ({"prefixItems": [{"type": "number"}], "items": False}, [1, 2], "x: it holds 2, and takes at most 1"),
    "uniqueItems": ({"uniqueItems": True}, [1, 1], "x: it holds the same value twice"),
    "minProperties": ({"minProperties": 1}, {}, "x: it holds 0 names, and takes at least 1"),
    "maxProperties": ({"maxProperties": 1}, {"a": 1, "b": 2}, "x: it holds 2 names, and takes at most 1"),
    "required": ({"required": ["size"]}, {}, "x: 'size' is missing"),
    "dependentRequired": ({"dependentRequired": {"from": ["to"]}}, {"from": 1}, "x: 'to' is missing, which 'from' needs"),
    "additionalProperties": ({"properties": {"size": {}}, "additionalProperties": False}, {"sise": 1},
                             "x: there is no 'sise' here. Did you mean size? It takes size"),
    "patternProperties": ({"patternProperties": {"^d": {}}, "additionalProperties": False}, {"d1": 1, "e1": 1},
                          "x: there is no 'e1' here."),
    "propertyNames": ({"propertyNames": {"maxLength": 2}}, {"abc": 1}, "x: 'abc' is longer than 2 characters"),
    "not": ({"not": {"const": 0, "description": "a run of no hours"}}, 0, "x: a run of no hours"),
    "oneOf-of-both": ({"oneOf": [{"type": "number"}, {"minimum": 0}]}, 3, "x: it fits more than one of the shapes it can take"),
    "anyOf-of-the-nearest": (
        {"anyOf": [{"type": "string"}, {"type": "object", "required": ["from", "to"]}]}, {"from": 1}, "x: 'to' is missing"),
    "allOf": ({"allOf": [{"minimum": 2}]}, 1, "x: 1 is below 2, the least it takes"),
    "then": ({"if": {"type": "string"}, "then": {"minLength": 3}}, "ab", "x: 'ab' is shorter than 3 characters"),
    "a-name-with-no-place": ({"properties": {"size": {}, "beside": False}}, {"size": 1, "beside": 2}, "x.beside: it cannot be here"),
    "no-name-of-a-text": ({"type": "object", "properties": {"b": False}}, "abc", "x: 'abc' is not an object"),
    "a-shape-nothing-fits": ({"anyOf": [False, {"type": "object", "required": ["to"]}]}, {"from": 1}, "x: 'to' is missing"),
    "no-shape-anything-fits": ({"oneOf": [False, False]}, 1, "x: it cannot be here"),
    "a-pattern-of-javascripts-alone": (
        {"pattern": r"^\p{L}+$"}, "a", r"the rules of this document hold a pattern that Python cannot read, '^\p{L}+$': bad escape \p"),
}


@pytest.mark.parametrize("name", KEYWORDS)
def test_each_rule_says_what_is_wrong_in_words_for_people(name):
    from utk_curio.sandbox.util.documents import problems_in

    rules, value, says = KEYWORDS[name]
    assert problems_in({"x": value}, {"properties": {"x": rules}}) == [says]
    assert problems_in({}, {"properties": {"x": rules}}) == []


def test_the_mistakes_come_in_the_documents_order_and_no_more_than_twenty():
    from utk_curio.sandbox.util.documents import problems_in

    numbers = {"properties": {name: {"type": "array", "items": {"type": "number"}} for name in ("a", "b")}}
    assert problems_in({"b": ["x"], "a": [1, "y"]}, numbers) == ["b[0]: 'x' is not a number", "a[1]: 'y' is not a number"]
    many = problems_in({"a": ["x"] * 25}, numbers)
    assert many[:2] == ["a[0]: 'x' is not a number", "a[1]: 'x' is not a number"]
    assert len(many) == 21 and many[-1] == "and 5 more"
    # Of one place: the name that is none, then the one it stands for, however the rules are ordered.
    rules = {"type": "object", "required": ["size"], "additionalProperties": False, "properties": {"size": {"type": "number"}}}
    for ordered in (rules, dict(reversed(rules.items()))):
        assert problems_in({"sise": 1}, ordered) == [
            "the document: there is no 'sise' here. Did you mean size? It takes size", "the document: 'size' is missing"]


def test_all_of_the_rules_hold_again_where_they_refer_to_themselves():
    """A chip's table deep in a document is not asked either, whatever draft the file names."""
    import pandas as pd

    from utk_curio.sandbox.util.documents import problems_in

    rules = {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": "https://example.org/garden.json", "type": "object",
             "properties": {"plots": {"type": "array"}, "crop": {"enum": ["Maize"]}, "inner": {"$ref": "#"}}}
    table = pd.DataFrame({"length": [6]})
    assert problems_in({"plots": table, "inner": {"plots": table, "inner": {"crop": "Maiz", "plots": 1}}}, rules) == [
        "inner.inner.crop: 'Maiz' is not one of its choices. Did you mean Maize? It takes Maize", "inner.inner.plots: 1 is not a list"]


def test_nothing_is_fetched_for_the_rules(monkeypatch):
    """An install refuses rules that lead outside their file, and the check asks no address either."""
    import urllib.request

    from utk_curio.sandbox.util.documents import problems_in

    asked = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **_kw: asked.append(a) or pytest.fail("an address was asked"))
    with pytest.raises(Exception, match="example.org"):
        problems_in({"a": 1}, {"$ref": "https://example.org/plan.json"})
    assert asked == []


def test_what_a_chip_brought_that_is_no_json_is_not_asked():
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    from utk_curio.sandbox.util.documents import problems_in

    table = pd.DataFrame({"name": ["a"]})
    layer = gpd.GeoDataFrame({"name": ["a"]}, geometry=[Point(0, 0)], crs=4326)
    rules = {"properties": {"x": {"type": "string", "enum": ["a"], "minLength": 1, "minItems": 1, "required": ["b"]}}}
    for value in (table, layer, object()):
        assert problems_in({"x": value}, rules) == []
    # Inside a list or an object too, where a rule would compare the whole.
    whole = {"properties": {"x": {"uniqueItems": True, "not": {"const": []}, "if": {"const": [1]}, "then": False,
                                  "oneOf": [{"items": {"type": "number"}}, {"items": {"type": "string"}}]}}}
    assert problems_in({"x": [table, table]}, whole) == []
    # The rest of the document is asked, and so is a list that a node above gave.
    assert problems_in({"x": table, "y": 1}, {**rules, "additionalProperties": False}) == [
        "the document: there is no 'y' here. It takes x"]
    assert problems_in({"x": [{"b": 1}]}, {"properties": {"x": {"items": {"required": ["a"]}}}}) == ["x[0]: 'a' is missing"]


# --- A run, both ways -----------------------------------------------------------------


@pytest.fixture()
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    release_connection()
    init_db()
    yield tmp_path
    release_connection()


def _here(workspace, code: str, *, rules=None, modules=MODULES, imports=()) -> dict:
    """A run through ``/exec``, in this process, after nodes that made the imports *imports*, in a session of its own, which keeps them."""
    from utk_curio.sandbox.app import api, app

    client, previous, session = app.test_client(), api._isolation_state, f"documents-{uuid4()}"
    api._isolation_state = False
    try:
        for line in imports:
            client.post("/exec", json={"code": f"    {line}\n    return 1\n", "nodeType": "x", "dataType": "", "file_path": "",
                                       "imports_session": session}).get_json()
        body = {"code": code, "nodeType": NODE_TYPE, "dataType": "", "file_path": "", "save_dataset": False, "imports_session": session}
        if modules is not None:
            body["package_modules"] = modules
        if rules is not None:
            body["document_rules"] = rules
        reply = client.post("/exec", json=body).get_json()
    finally:
        api._isolation_state = previous
    return {"stdout": "\n".join(reply["stdout"]), "stderr": reply["stderr"], "ok": bool(reply["output"]["path"])}


def _in_a_child(workspace, code: str, *, rules=None, modules=MODULES, imports=()) -> dict:
    """The same run as the isolated child makes it, its files staged as its parent stages them."""
    import numpy as np
    import pandas as pd

    scratch = workspace / "scratch"
    scratch.mkdir(exist_ok=True)
    request = protocol.build_exec_request(
        code=code, node_type=NODE_TYPE, data_type="", scratch_dir=scratch, input_spec={"kind": "none"},
        session_imports=list(imports),
        package_modules=staging.stage_package_modules(modules, scratch) if modules else None,
        **({"document_rules": staging.stage_document_rules(rules, scratch)} if rules is not None else {}),
    )
    reply = child.run_node(json.loads(json.dumps(request)), lambda: {"np": np, "pd": pd})
    return {"stdout": "\n".join(reply["stdout"]), "stderr": reply["stderr"], "ok": bool(reply["ok"])}


BOTH_WAYS = pytest.mark.parametrize("run", [_here, _in_a_child], ids=["in-process", "isolated"])


def _call(document: str) -> str:
    """What a run sends for *document*, written here as Python."""
    return f"    from garden_plan import plan\n    \n    return plan(checked({document}))\n"


@BOTH_WAYS
def test_a_document_that_fits_goes_to_the_function(workspace, run):
    got = run(workspace, _call('{"season": "spring", "beds": [{"name": "a", "crop": "Maize", "mulch": True}]}'), rules=_rules())
    assert got == {"stdout": "1 beds planned for spring: a.", "stderr": "", "ok": True}


@BOTH_WAYS
def test_one_with_mistakes_stops_with_all_of_them_and_no_line_of_python(workspace, run):
    got = run(workspace, _call('{"season": "sprin", "beds": [{"name": "a", "crop": "Maize", "row": 2}]}'), rules=_rules())
    assert not got["ok"] and got["stdout"] == ""
    assert got["stderr"].strip() == (
        "season: 'sprin' is not one of its choices. Did you mean spring? It takes spring, summer, fall\n"
        "beds[0]: there is no 'row' here. Did you mean rows? It takes beside, crop, mulch, name, rows")


@BOTH_WAYS
def test_what_the_function_refuses_it_says_itself_and_nothing_else_shows(workspace, run):
    got = run(workspace, _call(
        '{"season": "spring", "beds": [{"name": "a", "crop": "Onions", "beside": "b"}, {"name": "b", "crop": "Beans"}]}'), rules=_rules())
    assert got["stderr"].strip() == "a: Onions do not grow beside Beans. They grow beside Maize or Squash"


@BOTH_WAYS
def test_an_error_the_package_did_not_foresee_shows_whole(workspace, run):
    got = run(workspace, _call('{"season": "spring", "beds": [{"name": "a", "crop": "Maize"}], "plots": []}'), rules=_rules())
    assert got["stderr"].startswith("Traceback") and "garden_plan.py" in got["stderr"] and "KeyError" in got["stderr"]


@BOTH_WAYS
def test_the_check_stands_over_an_import_of_its_name_that_an_earlier_node_made(workspace, run):
    got = run(workspace, _call('{"season": "sprin", "beds": []}'), rules=_rules(), imports=["from json import dumps as checked"])
    assert "season: 'sprin' is not one of its choices" in got["stderr"]


@BOTH_WAYS
def test_any_other_node_has_no_check_and_shows_an_error_of_a_package_whole(workspace, run):
    """A node of the same package that holds code is one: no rules came with it."""
    code = '    from garden_plan import plan\n    return plan({"season": "s", "beds": [{"name": "a", "crop": "x", "beside": "b"}]})\n'
    got = run(workspace, code)
    assert got["stderr"].startswith("Traceback") and "DoesNotGrow: a: there is no bed b" in got["stderr"]
    assert "NameError: name 'checked' is not defined" in run(workspace, "    return checked({})\n", modules=None)["stderr"]


def test_the_rules_travel_to_the_child_as_a_file_of_its_run(tmp_path):
    """Its request is read a byte at a time, and the rules can be 256 KB."""
    rules = _rules()
    name = staging.stage_document_rules(rules, tmp_path)
    assert json.loads((tmp_path / name).read_text(encoding="utf-8")) == rules
    assert staging.stage_document_rules(None, tmp_path) is None


def test_the_route_takes_rules_that_are_an_object_alone(workspace):
    from utk_curio.sandbox.app import api, app

    previous, api._isolation_state = api._isolation_state, False
    try:
        reply = app.test_client().post("/exec", json={
            "code": "    return checked({})\n", "nodeType": NODE_TYPE, "dataType": "", "file_path": "", "document_rules": "{}"}).get_json()
    finally:
        api._isolation_state = previous
    assert "NameError: name 'checked' is not defined" in reply["stderr"]
