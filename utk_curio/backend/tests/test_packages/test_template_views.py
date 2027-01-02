"""``view``: a template whose nodes draw a view the agents see, and the views skill each ships.

A template declares in its manifest that its node draws a view, and where
the node's document names the fields a selection of the view is keyed by
(``keyFields``). ``view.picture`` asks a tab of the asker's for a picture of
a node whose template declares a view, and only of such a node
(``test_agents/test_view_picture_turns.py``), reading the declaration
through ``TemplateGrammars``: the account's copy of a package first, then
the catalog's. The built-in Vega-Lite and Autark templates, the Vega-Lite
package's, Media's Mosaic Map and the seven maps of Street Marks declare it as
any package would, and no other shipped template does.

The rule for new nodes: a template that declares a view ships a views skill,
one whose ``curio-categories`` names the view category, which tells an
agent how to read, see and select in the node's views. For a template that
draws by a built-in behavior, Curio's ``skills/`` holds it, naming the
behavior in ``curio-behaviors``; for any other, the package's own
``skills/`` holds it, naming the template in ``curio-templates``. Every
shipped package keeps the rule.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from utk_curio.backend.app.agents.application import skill_runs
from utk_curio.backend.app.agents.domain import skills as skill_format
from utk_curio.backend.app.packages.domain.manifest import ManifestError, TemplateManifest
from utk_curio.backend.app.packages.repositories.skills import skill_folders
from utk_curio.backend.app.projects import services as projects_services
from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
from utk_curio.backend.tests.test_packages.conftest import _manifest_dict
from utk_curio.backend.tests.test_packages.test_available_templates import _template, _write_package

REPO_ROOT = Path(__file__).resolve().parents[4]
PACKAGES = REPO_ROOT / "packages"
SCHEMA = json.loads((REPO_ROOT / "docs/schemas/node-package.v4.json").read_text(encoding="utf-8"))
#: The category a views skill names in its ``curio-categories``.
VIEW_CATEGORY = "view"
#: The paths the built-in Vega-Lite template's view names, and the Autark one's.
VEGA_VIEW = ("/params/*/select/fields", "/layer/*/params/*/select/fields")
AUTK_VIEW = ("/map/*/layerRefs/*/selectFields", "/plot/*/selectFields")


def _chart(**fields) -> dict:
    """A package's chart template, which draws with Vega-Lite by a behavior of its own."""
    template = {
        "id": "ring-chart", "label": "Ring chart", "category": "vis_grammar", "engine": "javascript",
        "editor": "grammar", "grammarId": "vega-lite", "behavior": "ring-chart",
        "inputPorts": [{"types": ["DATAFRAME"], "cardinality": "1"}],
        "outputPorts": [{"types": ["DATAFRAME"], "cardinality": "1"}],
    }
    template.update(fields)
    return template


def _views_skills(folders) -> tuple:
    """The views skills of the skill folders *folders*, read strictly: each
    whose ``curio-categories`` names the view category."""
    found = []
    for folder in folders:
        skill = skill_format.parse(folder)
        if VIEW_CATEGORY in (skill_format.categories_of(skill) or ()):
            found.append(skill)
    return tuple(found)


def _builtin_behaviors() -> set[str]:
    """The built-in behaviors: those the templates of curio.builtin name."""
    manifest = json.loads((PACKAGES / "curio.builtin@1" / "manifest.json").read_text(encoding="utf-8"))
    return {template["behavior"] for template in manifest["templates"] if isinstance(template.get("behavior"), str)}


def _unserved_views(package_root: Path, curios: tuple) -> list[str]:
    """The ids of the templates of the package at *package_root* that declare
    a view no views skill serves, as a run is handed its node's skills
    (``skill_runs.serving``): a template of a built-in behavior is served by a
    views skill of Curio's, *curios*, that names the behavior in
    ``curio-behaviors``, and any template by a views skill of the package's
    own ``skills/`` that names it in ``curio-templates``."""
    manifest = json.loads((package_root / "manifest.json").read_text(encoding="utf-8"))
    own = _views_skills(skill_folders(package_root))
    builtin = _builtin_behaviors()
    unserved = []
    for template in manifest.get("templates") or []:
        if not isinstance(template, dict) or "view" not in template:
            continue
        behavior = template.get("behavior")
        by_curio = behavior in builtin and skill_runs.serving(curios, category=VIEW_CATEGORY, behaviors=[behavior])
        by_its_package = skill_runs.serving(
            own, category=VIEW_CATEGORY, templates=[f"{manifest['id']}/{template['id']}"],
            packages={skill.name: package_root.name for skill in own},
        )
        if not (by_curio or by_its_package):
            unserved.append(template["id"])
    return unserved


def _package_skill(root: Path, name: str, *, templates: str, categories: str | None) -> None:
    """A skill in the ``skills/`` of the package at *root* that names
    *templates* in ``curio-templates``, and *categories* in
    ``curio-categories`` when given."""
    folder = root / "skills" / name
    folder.mkdir(parents=True)
    metadata = f'  author: acme\n  version: "1.0.0"\n  curio-templates: {templates}\n'
    if categories is not None:
        metadata += f"  curio-categories: {categories}\n"
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Use this skill when a ring chart's views are read, seen or selected in.\n"
        f"metadata:\n{metadata}---\n## Ring charts\n\nEach ring is a row of the chart's input.\n",
        encoding="utf-8",
    )


def _stand_in(tmp_path: Path, templates: list[dict]) -> Path:
    """A package's folder of *templates*, as a package ships one."""
    root = tmp_path / "acme.rings@1"
    root.mkdir()
    manifest = _manifest_dict("acme.rings", kinds=templates)
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


# --- The declaration ------------------------------------------------------------


def test_the_parser_keeps_a_view_and_its_key_fields():
    parsed = TemplateManifest.from_json(_chart(view={"keyFields": list(VEGA_VIEW)}), where="t")
    assert parsed.view == VEGA_VIEW
    assert TemplateManifest.from_json(_chart(view={}), where="t").view == ()
    assert TemplateManifest.from_json(_chart(view={"keyFields": []}), where="t").view == ()
    assert TemplateManifest.from_json(_chart(), where="t").view is None


@pytest.mark.parametrize("view, said", [
    ([], "t.view must be an object when present"),
    ("chart", "t.view must be an object when present"),
    ({"keyFields": ["/rows"], "picture": True}, "t.view holds picture, where it holds keyFields alone"),
    ({"keyFields": "/params/*/select/fields"}, "t.view.keyFields must be a list of different paths"),
    ({"keyFields": ["params/*/select/fields"]}, "t.view.keyFields must be a list of different paths"),
    ({"keyFields": ["/rows//fields"]}, "t.view.keyFields must be a list of different paths"),
    ({"keyFields": ["/rows/"]}, "t.view.keyFields must be a list of different paths"),
    ({"keyFields": ["/rows", "/rows"]}, "t.view.keyFields must be a list of different paths"),
    ({"keyFields": [3]}, "t.view.keyFields must be a list of different paths"),
])
def test_the_parser_refuses_a_view_of_any_other_shape(view, said):
    with pytest.raises(ManifestError) as refused:
        TemplateManifest.from_json(_chart(view=view), where="t")
    assert said in str(refused.value)


def test_the_schema_describes_a_view():
    view = SCHEMA["$defs"]["template"]["properties"]["view"]
    assert view["type"] == "object" and view["description"] and view["additionalProperties"] is False
    assert view["properties"]["keyFields"]["description"]
    validator = Draft202012Validator(SCHEMA)
    for good in ({"keyFields": list(VEGA_VIEW)}, {"keyFields": []}, {}):
        assert not list(validator.iter_errors(_manifest_dict("test.views", kinds=[_chart(view=good)]))), good
    for bad in ([], {"keyFields": ["params"]}, {"keyFields": ["/rows", "/rows"]}, {"keyFields": ["/rows/"]},
                {"picture": True}):
        assert list(validator.iter_errors(_manifest_dict("test.views", kinds=[_chart(view=bad)]))), bad


def test_the_shipped_views_are_the_vega_lite_and_autark_templates():
    """The built-in Vega-Lite chart and the Vega-Lite package's charts name
    their point selections' fields, and the Autark node, Media's Mosaic Map
    and the maps of Street Marks their pick layers' and plots'
    ``selectFields``; no other shipped template declares a view."""
    declared = {}
    for path in sorted(PACKAGES.glob("*/manifest.json")):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        for template in manifest.get("templates") or []:
            if "view" in template:
                declared[f"{manifest['id']}/{template['id']}"] = (
                    template.get("behavior"), tuple(template["view"]["keyFields"]),
                )
    autark = [declared.pop(name) for name in (
        "curio.builtin/autk-grammar", "curio.media/mosaic-map",
        *(f"curio.street-marks/{name}" for name in (
            "street-lines", "street-bristles", "street-bars", "street-patterns", "street-grid", "street-charts", "corner-rings")),
    )]
    assert autark == [("autk-grammar", AUTK_VIEW)] * 9
    assert set(declared.values()) == {("vega", VEGA_VIEW)}
    charts = json.loads((PACKAGES / "curio.vega-lite@1" / "manifest.json").read_text(encoding="utf-8"))
    assert set(declared) == {
        "curio.builtin/vis-vega", *(f"curio.vega-lite/{template['id']}" for template in charts["templates"]),
    }


def test_a_documents_key_fields_are_read_at_the_paths_its_template_declares():
    """``key_fields_at`` reads the lists of field names a node's document
    holds at its template's paths, in their order: ``*`` is each item of a
    list, and a value that is no list stands for itself, as an Autark
    document's one map or plot does. A value that is no list of names is
    left out, and a declaration of no paths reads none."""
    from utk_curio.backend.app.projects.template_grammars import key_fields_at

    chart = {"params": [{"name": "pick", "select": {"type": "point", "fields": ["building_id"]}}],
             "layer": [{"params": [{"select": {"type": "point", "fields": ["zip", "year"]}}]}, {"mark": "rule"}]}
    assert key_fields_at(chart, VEGA_VIEW) == [["building_id"], ["zip", "year"]]
    one_map = {"map": {"layerRefs": [{"dataRef": "parks", "selectFields": ["park_id"]}, {"dataRef": "roads"}]},
               "plot": {"dataRef": "input_0", "selectFields": ["zip"]}}
    assert key_fields_at(one_map, AUTK_VIEW) == [["park_id"], ["zip"]]
    maps = {"map": [{"layerRefs": [{"selectFields": ["park_id"]}]}, {"layerRefs": [{"selectFields": ["road"]}]}],
            "plot": [{"selectFields": ["zip"]}]}
    assert key_fields_at(maps, AUTK_VIEW) == [["park_id"], ["road"], ["zip"]]
    unnamed = {"params": [{"select": "point"}, {"select": {"type": "point", "fields": []}},
                          {"select": {"fields": ["", "x"]}}, {"select": {"fields": "x"}}, {"select": {"fields": [3]}}]}
    assert key_fields_at(unnamed, VEGA_VIEW) == []
    assert key_fields_at(chart, ()) == [] and key_fields_at("not a document", VEGA_VIEW) == []


def test_the_agents_read_a_view_from_the_accounts_copy_or_the_catalogs(user_and_token, tmp_curio):
    """An account's copy of the built-in package from before its chart
    declared a view keeps the catalog's declaration, and a package only the
    account holds declares its own."""
    user, _ = user_and_token
    key = projects_services._user_dir_key(user)
    _write_package(key, "curio.builtin", 1, [_template("vis-vega", "Vega-Lite")])
    _write_package(key, "acme.rings", 1, [
        _chart(view={"keyFields": ["/rings/*/selectFields"]}),
        _chart(id="ring-notes"),
    ])
    grammars = TemplateGrammars.for_account(key)
    assert grammars.node("curio.builtin/vis-vega").view == VEGA_VIEW
    assert grammars.node("curio.builtin/autk-grammar").view == AUTK_VIEW
    assert grammars.node("acme.rings/ring-chart").view == ("/rings/*/selectFields",)
    assert grammars.node("acme.rings/ring-chart@1").view == ("/rings/*/selectFields",)
    assert grammars.node("acme.rings/ring-notes").view is None
    assert grammars.node("curio.builtin/python-computation").view is None
    assert grammars.node("acme.nothing/chart").view is None


# --- The rule for new nodes -------------------------------------------------------


def test_every_shipped_template_that_declares_a_view_ships_a_views_skill():
    curios = _views_skills(skill_format.shipped_folders())
    assert {"vega-lite-views", "autark-views"} <= {skill.name for skill in curios}
    unserved = {
        root.name: _unserved_views(root, curios)
        for root in sorted(PACKAGES.iterdir()) if (root / "manifest.json").is_file()
    }
    assert {name: ids for name, ids in unserved.items() if ids} == {}


def test_a_package_whose_chart_declares_a_view_ships_a_views_skill_of_its_own(tmp_path):
    """A stand-in package's Vega-Lite chart that draws by a behavior of its
    own and declares a view breaks the rule until the package's own
    ``skills/`` holds a views skill naming the chart: a skill of the package
    that names it and is no views skill serves nothing, and Curio's views
    skills serve only built-in behaviors. Its template that declares no view
    needs none."""
    curios = _views_skills(skill_format.shipped_folders())
    root = _stand_in(tmp_path, [_chart(view={"keyFields": ["/rings/*/selectFields"]}), _chart(id="ring-notes")])
    assert _unserved_views(root, curios) == ["ring-chart"]
    _package_skill(root, "ring-writing", templates="ring-chart", categories=None)
    assert _unserved_views(root, curios) == ["ring-chart"]
    _package_skill(root, "ring-views", templates="ring-notes", categories="view evaluate")
    assert _unserved_views(root, curios) == ["ring-chart"]
    _package_skill(root, "ring-chart-views", templates="ring-chart", categories="view evaluate")
    assert _unserved_views(root, curios) == []


def test_a_packages_chart_of_the_builtin_vega_lite_behavior_is_served_by_curios_views_skill(tmp_path):
    """A package's chart that draws by the built-in Vega-Lite behavior, as the
    Vega-Lite package's do, is served by ``vega-lite-views``; without a
    views skill of Curio's naming that behavior it breaks the rule."""
    curios = _views_skills(skill_format.shipped_folders())
    root = _stand_in(tmp_path, [_chart(behavior="vega", view={"keyFields": list(VEGA_VIEW)})])
    assert _unserved_views(root, curios) == []
    assert _unserved_views(root, tuple(skill for skill in curios if skill.name != "vega-lite-views")) == ["ring-chart"]
