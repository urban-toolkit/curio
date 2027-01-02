"""A package brings grammars of its own: the manifest's block, the files behind it, and each door that checks both.

A manifest's ``grammars`` names, for each, the file of its rules, a JSON
Schema, and the function of the package's modules that takes a document of it
(``packages/domain/grammars.py``). A template that names one in ``grammarId``
makes nodes that hold such a document and run. What JSON Schema can say of the
block is in ``docs/schemas/node-package.v4.json`` too, so every such case runs
through both. An install, a publish, an agent's build and a draft's build
refuse a package whose files do not hold its grammars, and the rules travel
with their package, to the page as their author ordered them.

The test package is ``test.garden-plans@1`` (``_support/garden_plans.py``). New
code is imported inside each test, so a checkout without it fails each test on
its own.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from utk_curio.backend.app.packages.domain.manifest import ManifestError
from utk_curio.backend.app.packages.repositories.archive import InstallerError, zip_package_tree
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.tests._support import garden_plans

REPO_ROOT = Path(__file__).resolve().parents[4]
SCHEMA = json.loads((REPO_ROOT / "docs" / "schemas" / "node-package.v4.json").read_text(encoding="utf-8"))


def _schema_errors(change=None) -> list[str]:
    """What the published schema says of the test package's manifest, changed by *change*."""
    from jsonschema import Draft202012Validator

    raw = garden_plans.manifest()
    if change is not None:
        change(raw)
    return [error.message for error in Draft202012Validator(SCHEMA).iter_errors(raw)]


def _plan(**fields):
    """A change of the manifest's grammar of a garden's plan."""
    return lambda raw: raw["grammars"]["garden-plan"].update(fields)


def _node(**fields):
    """A change of the template of a garden's plan."""
    return lambda raw: raw["templates"][0].update(fields)


def _named(grammar_id: str):
    """A change that brings the grammar of a garden's plan as *grammar_id* too."""
    return lambda raw: raw["grammars"].update({grammar_id: raw["grammars"]["garden-plan"]})


# --- The manifest's block ------------------------------------------------------------------


def test_the_test_packages_nodes_hold_documents_that_its_functions_take():
    from utk_curio.backend.app.packages.application.templates import _template_entry

    manifest = load_package_manifest(garden_plans.GARDEN_PLANS_DIR)
    assert (manifest.dir_name, manifest.name) == (garden_plans.GARDEN_PLANS, garden_plans.GARDEN_PLANS_NAME)
    assert {grammar_id: (grammar.schema, grammar.run) for grammar_id, grammar in manifest.grammars.items()} == {
        "garden-plan": (garden_plans.RULES_FILE, garden_plans.TAKES_A_PLAN),
        "sowing-days": ("grammars/sowing-days.schema.json", garden_plans.TAKES_SOWING),
    }
    rows = [_template_entry(manifest.package_id, template) for template in manifest.templates]
    told = ("id", "runs", "executable", "contentKind", "grammar", "authorable", "hasCode", "hasGrammar")
    assert [tuple(row.get(key) for key in told) for row in rows] == [
        (garden_plans.PLAN, garden_plans.TAKES_A_PLAN, True, "grammar", "garden-plan", True, False, True),
        (garden_plans.SOWING, garden_plans.TAKES_SOWING, True, "grammar", "sowing-days", True, False, True),
    ]
    assert _schema_errors() == []


def test_a_package_with_handlers_too_has_its_libraries_where_its_function_runs(tmp_path):
    """A node's function runs in the sandbox, which sees no library of the handlers' own."""
    from utk_curio.backend.app.packages.domain.backend_contract import PERMISSION_SERVER_CODE
    from utk_curio.backend.app.packages.service import dep_destinations, dep_destinations_raw

    def handles(raw):
        raw.update(backend={"entry": "backend/handler.py", "handlers": [{"name": "water"}]}, permissions=[PERMISSION_SERVER_CODE])

    changed = garden_plans.manifest()
    handles(changed)
    found = load_package_manifest(garden_plans.copied(tmp_path, change=handles, files={"backend/handler.py": ""}))
    assert [dep_destinations(found)[0], dep_destinations_raw(changed)[0]] == ["both", "both"]
    # Its handlers alone need none there.
    for template in changed["templates"]:
        template.update(grammarId="vega-lite", behavior="vega-lite")
    assert dep_destinations_raw(changed)[0] == "overlay"


def test_a_chart_and_a_map_hold_a_document_that_the_page_draws():
    from utk_curio.backend.app.packages.application.templates import _template_entry

    manifest = load_package_manifest(REPO_ROOT / "packages" / "curio.builtin@1")
    rows = {template.template_id: _template_entry(manifest.package_id, template) for template in manifest.templates}
    assert [(rows[name].get("runs"), rows[name]["executable"], rows[name]["contentKind"])
            for name in ("vis-vega", "autk-grammar")] == [(None, False, "grammar")] * 2
    assert manifest.grammars == {}


#: Each way a manifest breaks the rules, what the refusal says, and whether
#: the published schema can say it too.
BROKEN = {
    "a-grammar-nobody-brings": (
        _node(grammarId="garden"),
        "templates['garden-plan'].grammarId 'garden' is no grammar of Curio's and none of this package's grammars: it "
        "knows vega-lite, autk-grammar, garden-plan, sowing-days", False),
    "the-name-of-a-chart": (_named("vega-lite"), "grammars.vega-lite is a grammar of Curio's", True),
    "the-name-of-a-map": (_named("autk-grammar"), "grammars.autk-grammar is a grammar of Curio's", True),
    "a-name-with-capitals": (_named("GardenPlan"), "grammars.GardenPlan: a grammar's id must match", True),
    "a-list-of-grammars": (lambda raw: raw.update(grammars=["garden-plan"]), "grammars must be an object", True),
    "nine-grammars": (
        lambda raw: raw["grammars"].update({f"plan-{n}": raw["grammars"]["garden-plan"] for n in range(7)}),
        "grammars holds 9 grammars: a package brings at most 8", True),
    "no-function": (lambda raw: raw["grammars"]["garden-plan"].pop("run"), "must hold schema, the file of its rules", True),
    "no-rules": (lambda raw: raw["grammars"]["garden-plan"].pop("schema"), "must hold schema, the file of its rules", True),
    "a-field-of-another-name": (_plan(title="Plan"), "and nothing else", True),
    "a-function-with-a-dot": (_plan(run="garden_plan.plan"), "grammars.garden-plan.run must be '<module>:<name>'", True),
    "the-name-of-the-check": (_plan(run="garden_plan:checked"), "names checked, which Curio calls the check of a document", True),
    "rules-in-another-folder": (_plan(schema="sources/garden-plan.json"), "must be a file in the package's grammars/", True),
    "rules-outside-the-folder": (_plan(schema="grammars/../manifest.json"), "must be a file in the package's grammars/", True),
    "rules-that-are-hidden": (_plan(schema="grammars/.plan.json"), "must be a file in the package's grammars/", True),
    "rules-that-are-no-json": (_plan(schema="grammars/plan.yaml"), "must be a file in the package's grammars/", True),
    "code-beside-the-document": (_node(hasCode=True), "templates['garden-plan'].hasCode must be false: garden_plan:plan "
                                 "takes the document of its nodes", False),
    "a-page-that-draws-it": (_node(behavior="vega"), "templates['garden-plan'].behavior must be code", False),
    "another-language": (_node(engine="javascript"), "templates['garden-plan'].engine must be python", False),
    "an-editor-of-code": (_node(editor="code"), "templates['garden-plan'].editor must be grammar", False),
    "a-backend-that-runs-it": (
        lambda raw: (_node(backendHandler="plan")(raw), raw.update(
            backend={"entry": "backend/handler.py", "handlers": [{"name": "plan"}]}, permissions=["server-code"])),
        "templates['garden-plan'].backendHandler must be left out", False),
}


@pytest.mark.parametrize("name", BROKEN)
def test_a_manifest_that_breaks_a_rule_is_refused(tmp_path, name):
    change, said, in_the_schema = BROKEN[name]
    with pytest.raises(ManifestError) as raised:
        load_package_manifest(garden_plans.copied(tmp_path, change=change))
    assert said in str(raised.value), str(raised.value)
    assert bool(_schema_errors(change)) is in_the_schema, _schema_errors(change)


def test_a_grammar_that_the_packages_own_script_draws_is_left_to_it(tmp_path):
    """Its template names a grammar that nobody brings, and a behavior of the package's own."""
    manifest = load_package_manifest(garden_plans.copied(
        tmp_path, change=lambda raw: (_node(grammarId="garden", behavior="garden")(raw), raw.update(
            behaviorScript="scripts/behaviors.js"))))
    assert manifest.templates[0].document_run is None


@pytest.mark.parametrize("fields", [
    {"editor": "grammar", "behavior": "vega", "grammarId": "vega"}, {"editor": "code", "grammarId": ""},
], ids=["a-chart-by-another-name", "no-name-on-a-node-of-code"])
def test_a_package_that_brings_no_grammar_keeps_the_name_it_gives_one(tmp_path, fields):
    """Nothing reads it, and the package loads, as before a package could bring a grammar."""
    def before(raw):
        raw.pop("grammars")
        raw["templates"] = [{**raw["templates"][0], **fields}]

    (template,) = load_package_manifest(garden_plans.copied(tmp_path, change=before)).templates
    assert (template.grammar_id, template.document_run) == (fields["grammarId"], None)


# --- The files behind the grammars ---------------------------------------------------------


def _crop(**fields):
    """A change of the rules of a bed's crop."""
    return lambda rules: rules["$defs"]["bed"]["properties"]["crop"].update(fields)


def _with(**parts):
    """A change that adds *parts* to the rules' own definitions."""
    return lambda rules: rules["$defs"].update(parts)


def _nested(depth: int) -> dict:
    return {"items": _nested(depth - 1)} if depth else {}


def _chain(count: int, name: str = "r") -> dict:
    """*count* references, each to the next, and what the last one leads to."""
    return {**{f"{name}{n}": {"$ref": f"#/$defs/{name}{n + 1}"} for n in range(count)}, f"{name}{count}": {"type": "string"}}


def _numbered(number: str) -> dict:
    """The rules' file with *number* written for a bound, as JSON's own writer would not."""
    return {garden_plans.RULES_FILE: json.dumps(garden_plans.rules()).replace('"spacing": {', f'"spacing": {{"exclusiveMaximum": {number}, ')}


#: Each way the files do not hold the grammars: what changes in the test
#: package, and what the refusal says after naming the grammar.
FILES = {
    "no-file": ({"files": {garden_plans.RULES_FILE: None}}, "garden-plan: grammars/garden-plan.schema.json is missing"),
    "no-json": ({"files": {garden_plans.RULES_FILE: "{,}"}}, "garden-plan.schema.json is no JSON: Expecting property name"),
    "a-list": ({"files": {garden_plans.RULES_FILE: "[]"}}, "the rules must be an object, a JSON Schema"),
    "a-number-without-an-end": ({"files": _numbered("Infinity")}, "is no JSON: Infinity is no number that JSON can hold"),
    "a-number-too-large-to-hold": ({"files": _numbered("1e999")}, "is no JSON: 1e999 is no number that JSON can hold"),
    "too-large": ({"change_rules": lambda rules: rules.update({"$comment": "x" * (256 * 1024)})}, "is larger than 256 KB"),
    "nested-too-deep": ({"change_rules": _with(deep=_nested(41))}, "is nested more than 40 deep"),
    "a-keyword-one-reader-lacks": ({"change_rules": _crop(enums=["Beans"])},
                                   "$defs.bed.properties.crop.enums is no keyword that both the editor and the check read"),
    "a-keyword-of-the-whole-file": ({"change_rules": _crop(**{"$id": "x"})}, "$defs.bed.properties.crop.$id is no keyword"),
    "a-name-of-the-file-that-is-no-text": ({"change_rules": lambda rules: rules.update({"$id": 5})}, "$id must be a text"),
    "a-type-that-is-none": ({"change_rules": _crop(type="text")},
                            "crop.type must be one or several of string, number, integer, boolean, array, object, null"),
    "a-choice-of-nothing": ({"change_rules": _crop(enum=[], enumDescriptions=[])}, "crop.enum must be a list of the values"),
    "too-few-meanings": ({"change_rules": _crop(enumDescriptions=["climb"])},
                         "crop: enumDescriptions must say what each choice of its enum means, one text for each"),
    "meanings-of-no-choice": ({"change_rules": lambda rules: rules["properties"]["title"].update(enumDescriptions=["x"])},
                              "properties.title: enumDescriptions must say what each choice"),
    "a-bound-that-is-no-number": ({"change_rules": lambda rules: rules["properties"]["spacing"].update(maximum="10")},
                                  "properties.spacing.maximum must be a number"),
    "a-count-below-zero": ({"change_rules": lambda rules: rules["properties"]["beds"].update(minItems=-1)},
                           "properties.beds.minItems must be a whole number from 0"),
    "a-name-required-twice": ({"change_rules": lambda rules: rules.update(required=["beds", "beds"])},
                              "required must be a list of different names"),
    "no-shapes": ({"change_rules": _with(shape={"anyOf": []})}, "$defs.shape.anyOf must be a list of rules"),
    "rules-that-are-none": ({"change_rules": _with(shape="bed")}, "$defs.shape must be rules: an object, or true or false"),
    "a-reference-to-another-site": ({"change_rules": _with(shape={"$ref": "https://example.org/plan.json"})},
                                    "$defs.shape.$ref must lead to a part of the same file"),
    "a-reference-to-nothing": ({"change_rules": _with(shape={"$ref": "#/$defs/plot"})},
                               "$defs.shape.$ref: there are no rules at #/$defs/plot in the file"),
    "a-reference-to-what-is-no-rule": (
        {"change_rules": _with(shape={"$ref": "#/$defs/far/default"}, far={"default": {"$ref": "https://example.org/plan.json"}})},
        "$defs.shape.$ref: there are no rules at #/$defs/far/default in the file"),
    "41-references-one-after-the-other": ({"change_rules": _with(**_chain(41))},
                                          "$defs.r0.$ref leads through more than 40 references, one after the other"),
    "41-references-from-their-end": ({"change_rules": _with(**dict(reversed(_chain(41).items())))},
                                     "leads through more than 40 references, one after the other"),
    "a-reference-in-a-circle": ({"change_rules": _with(a={"$ref": "#/$defs/b"}, b={"$ref": "#/$defs/a"})},
                                "$defs.a.$ref: #/$defs/b leads back to itself"),
    "a-keyword-on-both-sides-of-a-reference": (
        {"change_rules": _with(shape={"$ref": "#/$defs/bed", "required": ["rows"]})},
        "$defs.shape.$ref: required stands beside it and in #/$defs/bed too"),
    "rules-a-document-names-itself": (
        {"change_rules": lambda rules: rules["properties"].update({"$schema": {"type": "string"}})},
        "properties.$schema: a document that names its own rules loses these in the editor"),
    "a-module-it-does-not-ship": ({"change": _plan(run="gardens:plan")},
                                  "garden-plan names gardens:plan, and the package ships no module gardens in sources/"),
    "a-module-of-pythons": ({"change": _plan(run="os:getcwd")}, "the package ships no module os in sources/"),
    "a-name-its-all-lacks": ({"change": _plan(run="garden_plan:DoesNotGrow")}, "which the module's __all__ does not list"),
    "a-module-that-does-not-parse": ({"files": garden_plans.module("def plan(document):", "def plan(document:")},
                                     "garden_plan does not parse"),
    "a-function-that-takes-nothing": ({"files": garden_plans.module("def plan(document):", "def plan():")},
                                      "which takes no document: its first parameter does"),
    "a-function-that-needs-more": ({"files": garden_plans.module("def plan(document):", "def plan(document, garden):")},
                                   "which cannot be called with a document alone: it needs garden too"),
    "a-function-that-says-nothing": (
        {"files": garden_plans.module('    """The first day to sow each crop."""\n', "")},
        "sowing-days names garden_plan:sowing_days, whose docstring is empty"),
}


@pytest.mark.parametrize("name", FILES)
def test_a_package_whose_files_do_not_hold_its_grammars_is_refused_everywhere(tmp_curio, tmp_path, name):
    """An install and a publish name the problem and leave nothing behind, and
    an agent's build and a draft built from the package fail with it too."""
    from utk_curio.backend.app.packages.application.store_install import install_package_from_archive
    from utk_curio.backend.app.packages.builder.factory import FactoryError, build_package_archive
    from utk_curio.backend.app.packages.builder.packager import PackagerError, validate_archive
    from utk_curio.backend.app.packages.repositories.catalog_dir import publish_package_archive_to_catalog_dir
    from utk_curio.backend.app.packages.repositories.store import package_dir

    broken, said = FILES[name]
    root = garden_plans.copied(tmp_path / "package", **broken)
    archive = zip_package_tree(root)
    catalog = tmp_path / "catalog"
    raw = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    for refused, call in (
        (InstallerError, lambda: install_package_from_archive("guest", archive)),
        (InstallerError, lambda: publish_package_archive_to_catalog_dir(archive, catalog)),
        (PackagerError, lambda: validate_archive(archive)),
        (FactoryError, lambda: build_package_archive({"manifest": raw, "sources": {}}, onto=root)),
    ):
        with pytest.raises(refused) as raised:
            call()
        assert "the package's grammars cannot be used: the grammar " in str(raised.value)
        assert said in str(raised.value), str(raised.value)
    assert not package_dir("guest", garden_plans.GARDEN_PLANS).exists()
    assert not (catalog / garden_plans.GARDEN_PLANS).exists()


def test_every_problem_of_every_grammar_is_named_at_once(tmp_path):
    from utk_curio.backend.app.packages.repositories.grammars import refusal

    root = garden_plans.copied(tmp_path, change=_plan(run="gardens:plan"), files={"grammars/sowing-days.schema.json": "{"})
    said = refusal(root, load_package_manifest(root))
    assert "garden-plan names gardens:plan" in said and "sowing-days.schema.json is no JSON" in said


def test_rules_in_every_keyword_are_taken_and_a_bed_may_hold_beds(tmp_path):
    """The list is what a refusal offers, so each of its keywords is taken. A
    reference may lead back to rules it is a part of: a tree of beds."""
    from utk_curio.backend.app.packages.domain.grammars import KEYWORDS, rules_problem

    every = {
        "$schema": "https://json-schema.org/draft/2020-12/schema", "$id": "garden", "$comment": "every keyword",
        "title": "A garden", "description": "Beds of beds", "type": ["object", "null"], "default": {}, "examples": [{}],
        "required": ["bed"], "dependentRequired": {"bed": ["size"]}, "minProperties": 1, "maxProperties": 9,
        "propertyNames": {"pattern": "^[a-z]+$"}, "patternProperties": {"^x": True}, "additionalProperties": False,
        "properties": {
            "bed": {"$ref": "#/$defs/bed"},
            "size": {"type": "number", "minimum": 0, "maximum": 9, "exclusiveMinimum": -1, "exclusiveMaximum": 10, "multipleOf": 0.5},
            "name": {"type": "string", "minLength": 1, "maxLength": 9},
            "crop": {"enum": ["Beans", 1, None], "enumDescriptions": ["climb", "one", "none"]},
            "rows": {"type": "array", "minItems": 1, "maxItems": 3, "uniqueItems": True,
                     "prefixItems": [{"const": 1}], "items": {"not": {"const": 2}}},
        },
        "if": {"required": ["size"]}, "then": {"allOf": [{}]}, "else": {"anyOf": [{}, {"oneOf": [True]}]},
        "$defs": {"bed": {"type": "object", "properties": {"beds": {"type": "array", "items": {"$ref": "#/$defs/bed"}}}}},
        "definitions": {"plot": False},
    }

    def keywords(rules, named=False) -> set:
        if isinstance(rules, list):
            return set().union(*(keywords(one) for one in rules)) if rules else set()
        if not isinstance(rules, dict):
            return set()
        inner = {key: value for key, value in rules.items() if named or key not in ("default", "examples", "const", "enum")}
        found = set() if named else set(rules)
        for key, value in inner.items():
            by_name = not named and key in ("properties", "patternProperties", "$defs", "definitions")
            found |= keywords(value, by_name) if key != "dependentRequired" else set()
        return found

    assert rules_problem(every) is None
    assert keywords(every) == set(KEYWORDS)


def test_each_reference_is_looked_up_once_however_they_follow_one_another(monkeypatch):
    """An install, every page and every run of such a node read the shape of
    the rules, so a file made to take long takes no longer than its size."""
    from utk_curio.backend.app.packages.domain import grammars

    rules = {"$defs": {name: part for n in range(150) for name, part in _chain(39, f"way{n}-").items()}}
    looked_up = []
    real = grammars._part
    monkeypatch.setattr(grammars, "_part", lambda root, ref: looked_up.append(ref) or real(root, ref))
    assert grammars.rules_problem(rules) is None
    assert len(looked_up) == len(set(looked_up)) == 150 * 39


def test_nobody_on_the_server_tries_a_pattern_of_the_rules(tmp_path, monkeypatch):
    """A pattern can be made to run for hours, and a few processes serve
    everybody: an install reads the rules' shape alone (``rules_problem``)."""
    from utk_curio.backend.app.packages.repositories.grammars import refusal

    pattern = "^(a+)+$"
    root = garden_plans.copied(
        tmp_path, change_rules=lambda rules: rules["properties"]["title"].update(pattern=pattern, default="a" * 64 + "!"))
    manifest = load_package_manifest(root)
    tried = []
    real = re.compile
    monkeypatch.setattr(re, "compile", lambda text, *args: tried.append(text) or real(text, *args))
    assert refusal(root, manifest) is None
    assert pattern not in tried


# --- The rules travel with their package ---------------------------------------------------


def _held(root: Path) -> tuple:
    """The grammars a package's manifest names and the files of their rules, as its folder holds them."""
    raw = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    return raw.get("grammars"), {path.name: path.read_text(encoding="utf-8") for path in sorted((root / "grammars").iterdir())}


@pytest.fixture()
def installed(tmp_curio):
    """The test package installed for the guest, from its archive."""
    from utk_curio.backend.app.packages.application.store_install import install_package_from_archive
    from utk_curio.backend.app.packages.repositories.store import package_dir

    install_package_from_archive("guest", zip_package_tree(garden_plans.GARDEN_PLANS_DIR))
    return package_dir("guest", garden_plans.GARDEN_PLANS)


def test_an_install_an_export_and_another_install_keep_the_rules(installed):
    from utk_curio.backend.app.packages.application.store_install import (
        export_package_archive,
        install_package_from_archive,
    )
    from utk_curio.backend.app.packages.repositories.store import package_dir

    written = _held(garden_plans.GARDEN_PLANS_DIR)
    assert _held(installed) == written
    assert garden_plans.RULES_FILE in json.loads((installed / "integrity.json").read_text(encoding="utf-8"))["sha256"]
    archive = export_package_archive("guest", garden_plans.GARDEN_PLANS)
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        assert garden_plans.RULES_FILE in zf.namelist()
    install_package_from_archive("7", archive)
    assert _held(package_dir("7", garden_plans.GARDEN_PLANS)) == written


def _draft(template: dict, document: str, *, into: dict | None = None) -> dict:
    """What Save as package node sends for a Garden Plan node holding
    *document*: the manifest it saves into, the test package's own when *into*
    is None, the node's template in it, and no word of the grammars."""
    raw = into if into is not None else garden_plans.manifest()
    raw.pop("grammars", None)
    source = f"{template['id']}.json"
    template["source"] = f"sources/{source}"
    raw["templates"] = [*(t for t in raw["templates"] if t["id"] != template["id"]), template]
    return {"manifest": raw, "saved": template["id"], "savedFrom": garden_plans.GARDEN_PLANS,
            "sources": {template["id"]: {"filename": source, "code": document}}}


@pytest.mark.parametrize("template_id", ["garden-plan", "my-garden"], ids=["in-place", "beside"])
def test_a_node_saved_into_its_package_keeps_the_grammars_and_runs(installed, template_id):
    from utk_curio.backend.app.packages.application.factory_install import install_draft
    from utk_curio.backend.app.packages.repositories.grammars import refusal

    before, document = _held(installed), '{\n  "season": "fall",\n  "beds": [{ "name": "a", "crop": "Maize" }]\n}'
    node = {**garden_plans.manifest()["templates"][0], "id": template_id, "label": "My Garden"}
    install_draft("guest", _draft(node, document), replace=True)
    assert _held(installed) == before
    manifest = load_package_manifest(installed)
    (saved,) = [template for template in manifest.templates if template.template_id == template_id]
    assert (saved.label, saved.document_run) == ("My Garden", garden_plans.TAKES_A_PLAN)
    assert (installed / saved.source).read_text(encoding="utf-8") == document
    assert refusal(installed, manifest) is None


def test_a_node_saved_into_another_package_is_refused_in_words_for_people(installed):
    """Its rules and the function that takes it stay behind, and a copy of the node would hold words nobody reads."""
    from utk_curio.backend.app.packages.application.factory_install import install_draft
    from utk_curio.backend.app.packages.domain.errors import PackageServiceError
    from utk_curio.backend.app.packages.repositories.store import package_dir

    mine = {**garden_plans.manifest(), "id": "me.garden", "name": "Mine", "templates": []}
    node = {**garden_plans.manifest()["templates"][0], "label": "My Garden"}
    with pytest.raises(PackageServiceError) as raised:
        install_draft("guest", _draft(node, garden_plans.starter(), into=mine), replace=False)
    assert str(raised.value) == (
        "This node's document is written in the words of Garden Plans, whose functions read it, so it cannot be saved "
        "into another package. Duplicate the node to have the document twice.")
    assert not package_dir("guest", "me.garden@1").exists()


# --- What the page and a run get of them ---------------------------------------------------


def test_the_page_gets_the_function_and_the_rules_as_their_author_ordered_them(installed, caplog):
    from utk_curio.backend.app.packages.application.catalog import installed_package_payloads

    def listed() -> dict:
        (payload,) = [row for row in installed_package_payloads("guest") if row["dirName"] == garden_plans.GARDEN_PLANS]
        return payload["grammars"]

    grammars = listed()
    assert {grammar_id: grammar["run"] for grammar_id, grammar in grammars.items()} == {
        "garden-plan": garden_plans.TAKES_A_PLAN, "sowing-days": garden_plans.TAKES_SOWING}
    sent = json.loads(grammars["garden-plan"]["rules"])
    assert sent == garden_plans.rules()
    # As text: an answer of the server's sorts the names of every object in it.
    assert list(sent["properties"]) == ["title", "season", "spacing", "plots", "beds"]
    # Rules that can be read no more leave the node its function.
    (installed / garden_plans.RULES_FILE).write_text("{", encoding="utf-8")
    assert "rules" not in listed()["garden-plan"] and "rules" in listed()["sowing-days"]
    assert any("goes without the rules" in record.getMessage() for record in caplog.records)


def test_a_package_that_brings_no_grammar_lists_none(installed):
    from utk_curio.backend.app.packages.application.catalog import installed_package_payloads

    assert [row["dirName"] for row in installed_package_payloads("guest") if "grammars" in row] == [garden_plans.GARDEN_PLANS]


def test_a_run_gets_the_rules_of_its_nodes_document_and_no_other(installed, monkeypatch):
    """And it reads them beside the account's other runs: never alone in its store."""
    from utk_curio.backend.app.packages.application import python_modules
    from utk_curio.backend.app.packages.application.python_modules import document_rules_for_node

    shared, real = [], python_modules.package_seed_lock
    monkeypatch.setattr(python_modules, "package_seed_lock", lambda key, **how: shared.append(how.get("shared")) or real(key, **how))
    assert document_rules_for_node("guest", f"{garden_plans.PLAN}@1") == garden_plans.rules()
    assert document_rules_for_node("guest", garden_plans.SOWING)["title"] != garden_plans.rules()["title"]
    for other in ("curio.builtin/python-computation", "curio.builtin/vis-vega", "nobody.here/node", None):
        assert document_rules_for_node("guest", other) is None
    # Every document fits rules that can be read no more: the function still says what it cannot take.
    (installed / garden_plans.RULES_FILE).unlink()
    assert document_rules_for_node("guest", garden_plans.PLAN) == {}
    assert shared and all(shared)


def test_above_the_document_stands_the_one_function_that_takes_it(installed):
    """With no call to write: nobody writes it there. None of Curio's own
    functions, and not the package's other one."""
    from utk_curio.backend.app.packages.application.function_nodes import functions_on_the_node

    assert functions_on_the_node("guest", garden_plans.PLAN) == {"engine": "python", "curio": [], "modules": [{
        "package": garden_plans.GARDEN_PLANS, "module": "garden_plan", "problem": None, "functions": [
            {"name": "plan", "call": "plan(document)", "doc": "Each bed's plants, from the plan of a garden."}],
    }]}


# --- The guide -----------------------------------------------------------------------------


@pytest.mark.checkout
def test_the_package_the_guide_writes_keeps_the_rules_it_gives(tmp_path):
    """Authoring nodes, "A document of your own": the package made of its own
    blocks is one that installs, its document fits its rules, the mistakes it
    shows are said so, and its keywords and its limits are those there are."""
    from utk_curio.backend.app.agents.domain.dataflow_block import MAX_RULES_CHARS
    from utk_curio.backend.app.packages.domain.grammars import KEYWORDS, MAX_RULES_BYTES
    from utk_curio.backend.app.packages.repositories.grammars import refusal
    from utk_curio.sandbox.util.documents import problems_in, wrong_choice

    guide = (REPO_ROOT / "docs" / "AUTHORING-NODES.md").read_text(encoding="utf-8")
    section = guide.split("### A document of your own\n", 1)[1].split("\n### ", 1)[0]
    blocks = re.findall(r"^```(\w*)\n(.*?)^```$", section, re.MULTILINE | re.DOTALL)
    _tree, says = [body for kind, body in blocks if not kind]
    manifest, rules, document = [json.loads(body) for kind, body in blocks if kind == "json"]
    (module,) = [body for kind, body in blocks if kind == "python"]
    raw = {**garden_plans.manifest(), **manifest}
    root = tmp_path / "me.garden@1"
    for name, text in (("manifest.json", json.dumps(raw)), ("grammars/garden-plan.schema.json", json.dumps(rules)),
                       ("sources/garden-plan.json", json.dumps(document)), ("sources/garden_plan.py", module)):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")

    assert refusal(root, load_package_manifest(root)) is None
    assert _schema_errors(lambda test_package: test_package.update(raw)) == []
    assert problems_in(document, rules) == []
    north, _south = document["beds"]
    assert problems_in({"season": "sprng", "beds": [north, {"name": "south"}]}, rules) == says.splitlines()
    words = " ".join(section.split())
    assert wrong_choice("Bean", rules["$defs"]["bed"]["properties"]["crop"]["enum"]) in words
    listed = words.split("in these keywords:", 1)[1].split("a text for each choice", 1)[0]
    assert sorted(re.findall(r"`([^`]+)`", listed)) == sorted(KEYWORDS)
    assert f"at most {MAX_RULES_BYTES // 1024} KB" in words and f"up to {MAX_RULES_CHARS:,} characters" in words
