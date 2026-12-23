"""What a node's template declares, read off the package manifests.

A node is what its template declares, never what its type is named. A
template's ``behavior`` says how the node behaves (:func:`declares_behavior`):
a dashboard walks through the nodes that show what reaches them
(``dashboard_payload``, ``scenario_catalog/domain/parts``), a pinned
comparison is its own dashboard source, a save keeps no output of its own for
a chart (``services._is_sink_node_type``), and a run on the server hands on
what a download or a note receives (``execution/run_plan``).
The Data Catalog counts a dataset's consumers after the node that loads it, one
whose template declares the ``loadsDataset`` flag, as the agents read it
(``datasets/application/export``). A package template that declares a built-in
behavior is that built-in node to every one of these rules, and one that is
only named like a built-in is not. A type whose template declares no behavior,
or that no manifest holds, is a built-in node by its id, the fallback each rule
names.
The canvas reads the same declarations off its registered descriptors
(``registry/declaredNodes.ts``), and ``registry/declaredNodes.cases.json``
holds the cases both sides run.

A template's ``view`` says its node draws a view the agents see
(``view.picture``) and select in (``view.select``), and where its document
names the fields a selection of the view is keyed by (``keyFields``, read by
:func:`key_fields_at`).

A template's ``grammarId`` says what it draws with. A package template can
draw with the Vega-Lite node's grammar and behavior, so every rule keyed on
the Vega-Lite node asks :func:`draws_with_vega_lite`, as the canvas does
through ``registry/vegaLiteNodes.ts``. A dataflow's automatic Vega-Lite and
Autark tags read the same grammars (``categories``), through
:class:`TemplateGrammars`, which also reads what the package manifests
declare for the Projects rail.

A node type is ``<package id>/<template id>``, with or without ``@<major>``:
the major picks the package folder, and without one the highest wins. It is
read only through the package id grammar (``dir_name_from_node_type``), so a
type of any other shape names no folder and reads nothing. A
:class:`TemplateGrammars` reads each manifest once, so one serves one request.
The rules above take one from their caller, which builds it with
:meth:`TemplateGrammars.for_account` for the account whose dataflow it reads:
that account's store, the catalog, then the packages Curio ships.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

#: The grammar a template names to draw as the Vega-Lite node does.
VEGA_LITE = "vega-lite"
#: The grammar a template names to draw as the Autark node does.
AUTK_GRAMMAR = "autk-grammar"

#: ``node type -> the grammar its template draws with``, or None.
TemplateGrammar = Callable[[object], Optional[str]]

_BUILTIN_VEGA = "curio.builtin/vis-vega"


def draws_with_vega_lite(node_type: object, grammar_of: Optional[TemplateGrammar] = None) -> bool:
    """Whether a node of *node_type* is a Vega-Lite chart: the built-in
    Vega-Lite node, or a node of a template whose grammar is ``vega-lite``, as
    *grammar_of* reads it (:meth:`TemplateGrammars.for_account` when None)."""
    from utk_curio.backend.app.packages.service import unversioned_node_type

    if unversioned_node_type(node_type) == _BUILTIN_VEGA:
        return True
    return (grammar_of or TemplateGrammars.for_account())(node_type) == VEGA_LITE


def node_template(node_type: object, packages: Optional["TemplateGrammars"] = None) -> "Declared":
    """What *node_type*'s template declares, read through *packages*
    (:meth:`TemplateGrammars.for_account` when None)."""
    return (packages or TemplateGrammars.for_account()).node(node_type)


def declares_behavior(
    node_type: object,
    behaviors: Iterable[str],
    builtin_types: Iterable[str],
    packages: Optional["TemplateGrammars"] = None,
) -> bool:
    """Whether a node of *node_type* behaves as one of *behaviors*: the
    behavior its template declares, read through *packages*
    (:meth:`TemplateGrammars.for_account` when None), decides. A type whose
    template declares no behavior, or that no manifest holds, is one of the
    built-in nodes *builtin_types* names (unversioned ids) or none. The
    canvas's twin is ``declaresBehavior`` in ``registry/declaredNodes.ts``."""
    from utk_curio.backend.app.packages.service import unversioned_node_type

    if not isinstance(node_type, str) or not node_type:
        return False
    behavior = node_template(node_type, packages).behavior
    if behavior is not None:
        return behavior in behaviors
    return unversioned_node_type(node_type) in builtin_types


@dataclass(frozen=True)
class Declared:
    """What the manifests of one node type, model or dataset tell: the names
    they declare in ``dataflowCategories`` and the core fields the rules in
    ``category_rules.json`` read, and for a node what its template declares
    it is."""

    tags: tuple[str, ...] = ()
    data_types: tuple[str, ...] = ()
    #: The grammar a node's template draws with.
    grammar: Optional[str] = None
    #: The category a node's template declares (``data``, ``computation``,
    #: ``vis_grammar``, ``vis_simple`` or ``flow``), which colors the node's
    #: box in a dataflow's thumbnail.
    category: Optional[str] = None
    #: The behavior a node's template declares (``code``, ``vega``, ``data-pool``, ...).
    behavior: Optional[str] = None
    #: The flags a node's template declares (``TEMPLATE_FLAGS``, such as
    #: ``loadsDataset``), or None when no manifest holds the template.
    flags: Optional[frozenset[str]] = None
    #: The view a node's template declares its node draws (its ``view``):
    #: the paths into the node's document where a selection of the view
    #: names the fields it is keyed by (``keyFields``), none when it names
    #: none. None when the template declares no view.
    view: Optional[tuple[str, ...]] = None
    #: The file a node's template ships as the code or the document its nodes
    #: start with, or None when it ships none.
    source: Optional[str] = None


#: What a node type, a model or a dataset no manifest holds tells.
NOTHING = Declared()


def union_of_declarations(manifests: Iterable[object]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The tags and the data types *manifests* (manifest objects, or templates
    of one) declare together, each name once ignoring case, its first spelling
    kept. A value of the wrong type is skipped."""
    from utk_curio.backend.app.packages.service import declared_dataflow_categories

    found: dict[str, dict[str, str]] = {"tags": {}, "dataTypes": {}}
    for manifest in manifests:
        for section, values in declared_dataflow_categories(manifest).items():
            for value in values:
                found[section].setdefault(value.casefold(), value)
    return tuple(found["tags"].values()), tuple(found["dataTypes"].values())


def _first_string(values: Iterable[object]) -> Optional[str]:
    return next((value for value in values if isinstance(value, str)), None)


def key_fields_at(document: object, paths: Iterable[str]) -> list[list[str]]:
    """The lists of field names *document*, a node's parsed document, holds
    at *paths*, the paths a template's ``view.keyFields`` declares: each step
    after a ``/`` a key of an object, ``*`` each item of a list (a value that
    is no list stands for itself, as an Autark document's one map does). In
    the order of the paths, then of the document; a value that is no list of
    names (non-empty texts, at least one) is left out."""
    found: list[list[str]] = []
    for path in paths:
        values = [document]
        for step in path.split("/")[1:]:
            reached = []
            for value in values:
                if step == "*":
                    reached.extend(value if isinstance(value, list) else [value])
                elif isinstance(value, dict) and step in value:
                    reached.append(value[step])
            values = reached
        found.extend(list(value) for value in values if isinstance(value, list) and value
                     and all(isinstance(name, str) and name for name in value))
    return found


def _first_view(values: Iterable[object]) -> Optional[tuple[str, ...]]:
    """The first view of *values*, the templates' ``view`` declarations, as
    the paths its ``keyFields`` names (each a text); None when none declares
    one."""
    view = next((value for value in values if isinstance(value, dict)), None)
    if view is None:
        return None
    paths = view.get("keyFields")
    return tuple(path for path in paths if isinstance(path, str)) if isinstance(paths, list) else ()


def _account_store(user_key: Optional[str]) -> list[Path]:
    """The package store of the account *user_key* names, or none: without a
    key, or with one that names no account's folder (``user_packages_dir``
    refuses it), a lookup reads the catalog and the shipped packages."""
    if not user_key:
        return []
    from utk_curio.backend.app.packages.service import user_packages_dir

    try:
        return [user_packages_dir(user_key)]
    except ValueError:
        return []


class TemplateGrammars:
    """What the package manifests say about a dataflow's node types and the
    models its code loads, for one account and one request.

    Called with a node type, it gives the grammar the node's template draws
    with. :meth:`node` gives that too, with what the node's package and its
    template declare in ``dataflowCategories``, and the template's
    ``category``, behavior, flags, view and ``source``. :meth:`model` gives
    what the model package a ``curio_load_model`` call names declares.

    A package is read in the account's own store, then in the catalog, as
    ``categories.DatasetKinds`` reads datasets. The account's copy dates from
    when the package was added to the store, so what the two copies declare is
    unioned, a flag either copy declares included, as the agents read flags
    (``packages.template_flags``), and a grammar, a category, a behavior, a
    view or a source is the first copy's that names one. Without a major, a node type
    or a model id takes the highest major the places hold. A node type with no
    package in it, or of any other shape than
    ``<package id>/<template id>[@<major>]``, matches nothing. Each manifest is
    read once, so one instance serves one request.
    """

    def __init__(self, user_key: Optional[str], *, roots: Optional[Iterable[Path]] = None):
        if roots is None:
            from utk_curio.backend.app.packages.service import catalog_root

            roots = _account_store(user_key) + [catalog_root()]
        self._roots: list[Path] = list(roots)
        self._manifests: dict[str, list[dict]] = {}
        self._majors: Optional[dict[str, list[int]]] = None
        self._nodes: dict[str, Declared] = {}
        self._models: dict[str, Declared] = {}

    @classmethod
    def shipped(cls) -> "TemplateGrammars":
        """The packages Curio ships, as they are committed (``utk_curio/shipped.py``)."""
        from utk_curio import shipped

        return cls(None, roots=[shipped.path("packages")])

    @classmethod
    def for_account(cls, user_key: Optional[str] = None) -> "TemplateGrammars":
        """The account's own store when *user_key* names one, the package
        catalog, then the packages Curio ships, which hold the built-in nodes
        wherever the catalog is (``CURIO_PACKAGES_ROOT``). A package that only
        the account's store holds (a "Save as package node" one) is read for
        that account alone."""
        from utk_curio import shipped
        from utk_curio.backend.app.packages.service import catalog_root

        roots = _account_store(user_key) + [catalog_root()]
        committed = shipped.path("packages")
        if all(committed.resolve() != root.resolve() for root in roots):
            roots.append(committed)
        return cls(user_key, roots=roots)

    def __call__(self, node_type: object) -> Optional[str]:
        return self.node(node_type).grammar

    def node(self, node_type: object) -> Declared:
        """What a node of *node_type* gets from its package and its template.
        What the package declares counts even when its manifest no longer
        holds the template."""
        if not isinstance(node_type, str):
            return NOTHING
        if node_type not in self._nodes:
            self._nodes[node_type] = self._read_node(node_type)
        return self._nodes[node_type]

    def provides(self, node_type: object) -> bool:
        """Whether a manifest the places hold has *node_type*'s template: a
        package without that template does not provide it."""
        return self.node(node_type).flags is not None

    def model(self, model_id: object) -> Declared:
        """What a ``curio_load_model`` call naming *model_id* gets from its
        model package: what the package declares."""
        if not isinstance(model_id, str):
            return NOTHING
        if model_id not in self._models:
            self._models[model_id] = self._read_model(model_id)
        return self._models[model_id]

    def _read_node(self, node_type: str) -> Declared:
        from utk_curio.backend.app.packages.service import (
            TEMPLATE_FLAGS,
            dir_name_from_node_type,
            unversioned_node_type,
        )

        dir_name = dir_name_from_node_type(node_type, self._installed_majors())
        if dir_name is None:
            return NOTHING
        template_id = unversioned_node_type(node_type).rpartition("/")[2]
        manifests = self._copies(dir_name)
        templates = [
            template
            for manifest in manifests
            for template in manifest.get("templates") or []
            if isinstance(template, dict) and template.get("id") == template_id
        ]
        tags, data_types = union_of_declarations([*manifests, *templates])
        return Declared(
            tags,
            data_types,
            grammar=_first_string(template.get("grammarId") for template in templates),
            category=_first_string(template.get("category") for template in templates),
            behavior=_first_string(template.get("behavior") for template in templates),
            flags=frozenset(
                key for key in TEMPLATE_FLAGS if any(template.get(key) is True for template in templates)
            ) if templates else None,
            view=_first_view(template.get("view") for template in templates),
            source=_first_string(template.get("source") for template in templates),
        )

    def _read_model(self, model_id: str) -> Declared:
        from utk_curio.backend.app.packages.service import dir_name_from_model_ref

        dir_name = dir_name_from_model_ref(model_id, self._installed_majors())
        if dir_name is None:
            return NOTHING
        tags, data_types = union_of_declarations(self._copies(dir_name))
        return Declared(tags, data_types)

    def _copies(self, dir_name: str) -> list[dict]:
        """The manifests of the package folder *dir_name* that read, the
        account's first."""
        if dir_name not in self._manifests:
            manifests = []
            for root in self._roots:
                try:
                    raw = json.loads((root / dir_name / "manifest.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(raw, dict):
                    manifests.append(raw)
            self._manifests[dir_name] = manifests
        return self._manifests[dir_name]

    def _installed_majors(self) -> dict[str, list[int]]:
        """``{package id: majors}`` of the package folders the two places hold."""
        if self._majors is None:
            from utk_curio.backend.app.packages.service import PACKAGE_DIR_RE

            majors: dict[str, list[int]] = {}
            for root in self._roots:
                try:
                    names = [entry.name for entry in root.iterdir() if entry.is_dir()]
                except OSError:
                    continue
                for name in names:
                    if PACKAGE_DIR_RE.match(name):
                        package_id, _, major = name.rpartition("@")
                        majors.setdefault(package_id, []).append(int(major))
            self._majors = majors
        return self._majors
