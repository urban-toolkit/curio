"""Every shipped package node's code is its settings and one call, and names no
dataset.

A package node's logic is functions of its package's modules, and its code,
its template's source, holds its settings and returns one call of one of
them; a node that loads is one read of the Data Catalog and its return
(EXTENDING.md, "A node's logic is in its package's functions"). This test
holds every template of every shipped package to that, the built-in
package's left out: its nodes are Curio's own, whose code a person writes.
The tests of each package pin its nodes' code line by line; this one holds
all of them, and the next package's, to one shape.

A template's source is read as the sandbox runs it, inside a function, each
chip (``[!! ... !!]``, as ``code_references`` reads it) standing for the
value or the input it writes. The code holds:

- a docstring first, if any;
- ``from <module> import <names>``, the module one of its package's or of a
  package its manifest names in ``dependencies.packages``, each name one
  that module's ``__all__`` offers;
- settings, ``NAME = <value>``: a literal, a widget chip, a call of one of
  Curio's catalog functions, or a list, tuple or dict of those;
- one line at most for map tiles, ``NAME = curio_load_tiles(input_<k>, ...)``,
  each argument after the input a literal, a widget chip, a plain cast of one,
  or a whole number times one of these. Curio downloads the tiles before the
  node runs, so the line holds no more than what reads it from the code can
  read (``execution/tile_calls.py``), and the function is never handed whole;
- one ``return`` of a call of a function it imports, each argument a
  literal, an input or its chip, a setting, a widget chip or a plain cast of
  one (``int``, ``float``, ``str``, ``bool``), one of Curio's functions
  handed whole, a catalog call, or a list, tuple or dict of those. An
  argument may also be ``curio_load_runs(input_<k>)``, just so, since Curio
  asks the server that the input names before the node runs, and that
  function is never handed whole either;
- or, for a loader, nothing but one ``return`` of a read of the Data
  Catalog.

Curio's catalog functions are those whose argument names an item of a
catalog, as ``skills/node-functions/SKILL.md`` says (read by
``node_functions.read``): Curio reads the id from the code before the node
runs, so a call has the id written in it or a widget that holds it, and such
a function is never handed whole. A read of the Data Catalog is one whose item
is a dataset or a collection. Its id is always a widget's: a dataset is one
city's, and a package names no city, so any city's data can take its place. A
model's id may be written, as a package's node runs the package's own model.

The source of a template that draws with a grammar is a document of that
grammar, a Vega-Lite chart's ``.vl.json`` or an Autark map's ``.json``, not
code, so it is left out. So is a document of a grammar the package brings
(``packages/domain/grammars.py``), which is the node's settings, and whose one
call Curio writes: it has to fit the grammar's own rules, so a new node runs as
it opens.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from utk_curio.backend.app.packages.domain.package_id import BUILTIN_PACKAGE_ID
from utk_curio.backend.tests._support import garden_plans

REPO = Path(__file__).resolve().parents[4]
PACKAGES = REPO / "packages"
#: The source of a template that is code, and of one that draws with a grammar,
#: a document of it, by the template's ``grammarId``.
CODE_SUFFIX = ".py"
DOCUMENT_SUFFIXES = {"vega-lite": ".vl.json", "autk-grammar": ".json"}
#: The casts a widget chip's value may take as an argument.
CASTS = ("int", "float", "str", "bool")
#: The function whose tiles Curio downloads before the node runs, and the one
#: whose runs it asks a server about then.
TILES, RUNS = "curio_load_tiles", "curio_load_runs"
#: The catalog items a read of the Data Catalog names (``node_functions``).
DATA_CATALOG = ("dataset", "collection")
#: The name a chip stands as while the code is parsed, and how to read it back.
CHIP = "_curio_chip_{}_"
CHIP_RE = re.compile(r"^_curio_chip_(\d+)_$")
INPUT_RE = re.compile(r"^input_\d+$")


def _manifests() -> list[tuple[Path, dict]]:
    return [
        (path.parent, json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(PACKAGES.glob("*/manifest.json"))
    ]


def _source_suffix(raw: dict, template: dict) -> str:
    """How the source file of *template*, one of the manifest *raw*'s, ends."""
    grammar = template.get("grammarId")
    return ".json" if grammar in raw.get("grammars", {}) else DOCUMENT_SUFFIXES.get(grammar, CODE_SUFFIX)


def _documents() -> list[tuple[Path, str]]:
    """``(package folder, template id)`` of each template whose nodes hold a
    document of their package's own grammar: the shipped packages', and the
    test package's, so the rule is read whatever Curio ships."""
    return [
        (folder, template["id"])
        for folder, raw in [*_manifests(), (garden_plans.GARDEN_PLANS_DIR, garden_plans.manifest())]
        for template in raw.get("templates", []) if template.get("grammarId") in raw.get("grammars", {})
    ]


def _templates() -> list[tuple[str, str, str]]:
    """``(package folder, template id, node type)`` of each shipped template
    whose source is Python code, the built-in package's left out."""
    return [
        (folder.name, template["id"], f"{raw['id']}/{template['id']}")
        for folder, raw in _manifests()
        if raw["id"] != BUILTIN_PACKAGE_ID
        for template in raw.get("templates", [])
        if str(template.get("source") or "").endswith(CODE_SUFFIX)
    ]


TEMPLATES = _templates()


def _source(folder: str, template_id: str) -> str:
    raw = json.loads((PACKAGES / folder / "manifest.json").read_text(encoding="utf-8"))
    (template,) = [t for t in raw["templates"] if t["id"] == template_id]
    return (PACKAGES / folder / template["source"]).read_text(encoding="utf-8")


def _all_of(path: Path) -> tuple[str, ...]:
    """The names a module's ``__all__`` lists; none when it has no ``__all__``."""
    for statement in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__all__" for target in statement.targets
        ):
            return tuple(ast.literal_eval(statement.value))
    return ()


class Rule:
    """What the code of a node of the package in *folder* may name: the
    modules it may import from, with what each offers, and Curio's
    functions."""

    def __init__(self, folder: str):
        from utk_curio.backend.app.agents.domain import node_functions
        from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
        from utk_curio.backend.app.packages.repositories.python_modules import module_files

        manifest = load_package_manifest(PACKAGES / folder)
        #: Each module of the package, and of each package it names, by its
        #: dotted name: what its ``__all__`` offers.
        self.offered: dict[str, tuple[str, ...]] = {}
        for package in (folder, *manifest.package_deps):
            root = PACKAGES / package
            for dotted, path in module_files(root, load_package_manifest(root)):
                self.offered[dotted] = _all_of(path)
        python = [function for function in node_functions.read() if "python" in function.engines]
        self.catalog = {function.name for function in python if function.catalog_arguments}
        #: Each read of the Data Catalog, with the place and the name of the
        #: argument that names its dataset or collection.
        self.reads = {
            function.name: (place, argument.name)
            for function in python
            for place, argument in enumerate(function.arguments)
            if argument.catalog in DATA_CATALOG
        }
        self.handed_whole = {function.name for function in python if not function.catalog_arguments} - {TILES, RUNS}


def code_problems(code: str, rule: Rule) -> list[str]:
    """Each way *code* is more than its settings and one call, or than a
    loader's one read, and each dataset it names; none when it is just that
    and names none."""
    from utk_curio.backend.app.execution.code_references import REFERENCE_RE, parse_reference
    from utk_curio.backend.app.execution.tile_calls import calls_in

    chips: list[tuple[str, dict]] = []

    def stand_in(match: re.Match) -> str:
        chips.append((match.group(0), parse_reference(match.group(1))))
        return CHIP.format(len(chips) - 1)

    text = REFERENCE_RE.sub(stand_in, code)
    try:
        tree = ast.parse("def node():\n" + "\n".join("    " + line for line in text.splitlines()))
    except SyntaxError as error:
        return [f"the code does not parse: {error}"]

    def written(node: ast.AST) -> str:
        """*node* as code, each chip as it is written."""
        return re.sub(r"_curio_chip_(\d+)_", lambda m: chips[int(m.group(1))][0], ast.unparse(node))

    def at(node: ast.AST) -> str:
        return f"line {node.lineno - 1}: {written(node).splitlines()[0]}"

    def chip_of(node: ast.AST) -> dict | None:
        found = CHIP_RE.match(node.id) if isinstance(node, ast.Name) else None
        return chips[int(found.group(1))][1] if found else None

    def literal(node: ast.AST) -> bool:
        try:
            ast.literal_eval(node)
        except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
            return False
        return True

    def as_literal(node: ast.AST) -> bool:
        """A literal, or a chip a run writes as one: any but an input's."""
        chip = chip_of(node)
        return literal(node) or (chip is not None and chip["kind"] != "input")

    def catalog_call(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in rule.catalog
            and all(as_literal(arg) for arg in node.args)
            and all(keyword.arg is not None and as_literal(keyword.value) for keyword in node.keywords)
        )

    def collection_of(node: ast.AST, each) -> bool:
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return all(each(element) for element in node.elts)
        if isinstance(node, ast.Dict):
            return all(key is not None and literal(key) for key in node.keys) and all(
                each(value) for value in node.values
            )
        return False

    def setting(node: ast.AST) -> bool:
        return as_literal(node) or catalog_call(node) or collection_of(node, setting)

    def cast_of_widget(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in CASTS
            and len(node.args) == 1 and not node.keywords and (chip_of(node.args[0]) or {}).get("kind") == "widget"
        )

    def of_tiles(node: ast.AST) -> bool:
        """What an argument of ``curio_load_tiles`` after its photo may be."""
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            if not (isinstance(node.left, ast.Constant) and type(node.left.value) is int):
                return False
            node = node.right
        return literal(node) or (chip_of(node) or {}).get("kind") == "widget" or cast_of_widget(node)

    def tiles_of_an_input(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == TILES
            and bool(node.args) and isinstance(node.args[0], ast.Name) and INPUT_RE.match(node.args[0].id) is not None
            and all(of_tiles(arg) for arg in node.args[1:])
            and all(keyword.arg is not None and of_tiles(keyword.value) for keyword in node.keywords)
        )

    def runs_of_an_input(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == RUNS
            and len(node.args) == 1 and not node.keywords
            and isinstance(node.args[0], ast.Name) and INPUT_RE.match(node.args[0].id) is not None
        )

    def argument(node: ast.AST, settings: set) -> bool:
        if as_literal(node) or catalog_call(node):
            return True
        if isinstance(node, ast.Name):
            return (
                chip_of(node) is not None  # an input's chip, a layer's among them
                or INPUT_RE.match(node.id) is not None
                or node.id in settings
                or node.id in rule.handed_whole
            )
        return cast_of_widget(node) or collection_of(node, lambda element: argument(element, settings))

    problems: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in rule.reads):
            continue
        place, name = rule.reads[node.func.id]
        items = [*node.args[place:place + 1], *(k.value for k in node.keywords if k.arg == name)]
        problems += [
            f"{at(node)}: the code names {written(item)}: a package names no dataset, and a widget holds the "
            "one its node reads"
            for item in items if literal(item)
        ]
    statements = list(tree.body[0].body)
    first = statements[0] if statements else None
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
        statements = statements[1:]
    if not statements or not isinstance(statements[-1], ast.Return):
        return ["the code does not end in a return"]
    *head, last = statements
    imported: set = set()
    settings: set = set()
    of_map_tiles: list = []
    for statement in head:
        if isinstance(statement, ast.ImportFrom) and statement.level == 0 and statement.module:
            offered = rule.offered.get(statement.module)
            if offered is None:
                problems.append(
                    f"{at(statement)}: {statement.module} is no module of the package or of a package its "
                    "manifest names in dependencies.packages"
                )
                continue
            for alias in statement.names:
                if alias.name in offered:
                    imported.add(alias.asname or alias.name)
                else:
                    problems.append(f"{at(statement)}: {statement.module}'s __all__ does not offer {alias.name}")
        elif isinstance(statement, (ast.Import, ast.ImportFrom)):
            problems.append(f"{at(statement)}: the code imports only functions of its package's modules")
        elif (
            isinstance(statement, ast.Assign) and len(statement.targets) == 1
            and isinstance(statement.targets[0], ast.Name)
        ):
            if setting(statement.value):
                settings.add(statement.targets[0].id)
            elif tiles_of_an_input(statement.value):
                settings.add(statement.targets[0].id)
                of_map_tiles.append(statement)
            else:
                problems.append(
                    f"{at(statement)}: no setting: a setting is a literal, a widget, a catalog call of an id "
                    "or a widget, or a list, tuple or dict of those, and the one line beside them is "
                    f"{TILES} of an input, each other argument a literal, a widget, its cast, or a whole number "
                    "times one of these"
                )
        else:
            problems.append(
                f"{at(statement)}: this {type(statement).__name__} statement is no import, setting or return"
            )
    problems += [f"{at(second)}: a node's code has one line of map tiles" for second in of_map_tiles[1:]]
    if of_map_tiles:
        # Each chip stands for a number, but in the place of a list or a box for none.
        filled = REFERENCE_RE.sub(
            lambda chip: "None" if chip.string[:chip.start()].endswith(("tiles=", "bounds=")) else "1", code,
        )
        problems += [
            f"{at(of_map_tiles[0])}: Curio cannot read {tiles.unread} from the code before the node runs"
            for tiles in calls_in(filled) if tiles.unread is not None
        ]
    call = last.value
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)):
        returned = written(call) if call is not None else "nothing"
        problems.append(f"{at(last)}: returns {returned}, not a call of a function the code imports")
    elif call.func.id in imported:
        for given in [*call.args, *call.keywords]:
            value = given.value if isinstance(given, ast.keyword) else given
            unnamed = isinstance(given, ast.Starred) or (isinstance(given, ast.keyword) and given.arg is None)
            if unnamed or not (argument(value, settings) or runs_of_an_input(value)):
                problems.append(
                    f"{at(last)}: the argument {written(given)} is no literal, input, setting, widget or its "
                    "cast, Curio function handed whole, catalog call of an id or a widget, a list, tuple or "
                    f"dict of those, or {RUNS} of an input"
                )
    elif call.func.id in rule.reads:
        if head:
            problems.append(f"{at(last)}: a loader's whole code is one read of the Data Catalog and its return")
        if not catalog_call(call):
            problems.append(f"{at(last)}: no widget holds what the read loads")
    else:
        problems.append(
            f"{at(last)}: returns {call.func.id}(...), which the code does not import and which is no read "
            "of the Data Catalog"
        )
    return problems


@pytest.mark.parametrize(
    ("folder", "template_id"), [(folder, template) for folder, template, _ in TEMPLATES],
    ids=[node_type for _, _, node_type in TEMPLATES],
)
def test_each_package_nodes_code_is_its_settings_and_one_call(folder, template_id):
    code = _source(folder, template_id)
    assert code_problems(code, Rule(folder)) == [], code


def test_the_rule_reads_every_shipped_packages_code_but_the_built_in_packages():
    """Each shipped package with a node of Python code is read, the built-in
    package left out, and the source of every template that draws with a
    grammar is a document of that grammar: no other kind of code goes
    unread."""
    read = {folder for folder, _template, _node_type in TEMPLATES}
    with_code, builtin = set(), set()
    for folder, raw in _manifests():
        sources = [
            (t["source"], _source_suffix(raw, t))
            for t in raw.get("templates", []) if isinstance(t.get("source"), str)
        ]
        if raw["id"] == BUILTIN_PACKAGE_ID:
            builtin.add(folder.name)
            continue
        assert all(source.endswith(suffix) for source, suffix in sources), (folder.name, sources)
        if any(suffix == CODE_SUFFIX for _source, suffix in sources):
            with_code.add(folder.name)
    assert builtin and not builtin & read, builtin
    assert read and read == with_code, (read, with_code)


def _document_value(node: ast.expr) -> object:
    """What a document's Python literal holds, as its run reads it: an input, or
    a layer of one, is a thing that is no JSON, which the rules are not asked of."""
    if isinstance(node, ast.Dict):
        return {ast.literal_eval(key): _document_value(value) for key, value in zip(node.keys, node.values)}
    if isinstance(node, ast.List):
        return [_document_value(item) for item in node.elts]
    return object() if isinstance(node, (ast.Name, ast.Call)) else ast.literal_eval(node)


@pytest.mark.parametrize(
    ("folder", "template_id"), _documents(), ids=[f"{folder.name}-{template_id}" for folder, template_id in _documents()],
)
def test_each_document_a_package_node_opens_with_fits_its_own_rules(folder, template_id):
    """Its chips name widgets its template declares and circles it has, and the
    rules take it with the widgets' defaults in it."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.backend.app.execution.document_call import as_call
    from utk_curio.backend.app.packages.application.templates import _template_entry
    from utk_curio.backend.app.packages.repositories.grammars import refusal, rules
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.sandbox.util.documents import problems_in

    manifest = load_package_manifest(folder)
    assert refusal(folder, manifest) is None
    (template,) = [t for t in manifest.templates if t.template_id == template_id]
    capacity = _template_entry(manifest.package_id, template)["maxIncomingEdges"]
    call, mistake = as_call((folder / template.source).read_text(encoding="utf-8"), template.document_run)
    assert mistake is None
    circles = [{"slot": slot} for slot in range(capacity if capacity is not None else 8)]
    code, problems = resolve_references(call, list(template.widgets or []), "python", circles)
    assert problems == []
    (given,) = ast.parse(code.replace("\nreturn ", "\n")).body[-1].value.args
    assert problems_in(_document_value(given.args[0]), rules(folder, manifest.grammars[template.grammar_id])) == []


def _plant(code: str, old: str, new: str) -> str:
    assert code.count(old) == 1, f"{old!r} is not once in the code"
    return code.replace(old, new)


def _sample_video_frames(*replacements: tuple[str, str], then: str = "") -> tuple[str, str, str]:
    """Media's Sample Video Frames with *replacements* made and *then* added
    at its end: ``(package folder, code, its unplanted code)``."""
    code = original = _source("curio.media@1", "video-frames")
    for old, new in replacements:
        code = _plant(code, old, new)
    return "curio.media@1", code + then, original


def _extract_sidewalks(*replacements: tuple[str, str]) -> tuple[str, str, str]:
    """Tile2Net's Extract Sidewalks, which reads map tiles, with
    *replacements* made, as :func:`_sample_video_frames` gives its own."""
    code = original = _source("model.curio.tile2net@1", "extract-sidewalks")
    for old, new in replacements:
        code = _plant(code, old, new)
    return "model.curio.tile2net@1", code, original


def _wrf_runs(*replacements: tuple[str, str]) -> tuple[str, str, str]:
    """Weather Simulations' WRF Runs, which hands on what a server has of an
    input's runs, with *replacements* made, as :func:`_sample_video_frames`
    gives its own."""
    code = original = _source("curio.weather-simulations@1", "wrf-runs")
    for old, new in replacements:
        code = _plant(code, old, new)
    return "curio.weather-simulations@1", code, original


IMPORT = "from media_collections import sample_video_frames"
CALL = "return sample_video_frames("
EVERY = "every_seconds=float([!! every_seconds !!])"
OF_TILES = "photo = curio_load_tiles(input_0, tiles=None, zoom=19, most=16 * [!! max_windows !!])"
MOST = "most=16 * [!! max_windows !!]"
OF_RUNS = "curio_load_runs(input_0)"
#: Code planted with one break of the rule each: how to make it, and the
#: words the problem it must raise holds. Loaders are written whole.
PLANTED = {
    "a-loop": (
        lambda: _sample_video_frames((CALL, "for _ in range(2):\n    pass\n" + CALL)),
        "this For statement is no import, setting or return",
    ),
    "an-import-of-a-function-its-module-keeps": (
        lambda: _sample_video_frames((IMPORT, IMPORT + ", _timed")),
        "media_collections's __all__ does not offer _timed",
    ),
    "an-import-from-a-package-its-manifest-does-not-name": (
        lambda: _sample_video_frames((IMPORT, IMPORT + "\nfrom weather_zones import utci_zonal_mean")),
        "weather_zones is no module of the package",
    ),
    "an-import-of-a-library": (
        lambda: _sample_video_frames((IMPORT, "import numpy as np\n" + IMPORT)),
        "import numpy as np: the code imports only functions",
    ),
    "two-calls": (
        lambda: _sample_video_frames(
            (IMPORT, IMPORT + ", split_audio"), (CALL, "frames = sample_video_frames("),
            then="return split_audio(frames, curio_derived_file)\n",
        ),
        "frames = sample_video_frames(input_0",
    ),
    "a-library-call-in-an-argument": (
        lambda: _sample_video_frames((EVERY, "every_seconds=max(float([!! every_seconds !!]), 1.0)")),
        "the argument every_seconds=max(float([!! every_seconds !!]), 1.0)",
    ),
    "a-cast-of-an-input": (
        lambda: _sample_video_frames((EVERY, "every_seconds=float(input_0)")),
        "the argument every_seconds=float(input_0)",
    ),
    "a-catalog-function-handed-whole": (
        lambda: _sample_video_frames(("input_0, curio_derived_file,", "input_0, curio_load_collection,")),
        "the argument curio_load_collection",
    ),
    "a-catalog-read-of-an-id-the-code-does-not-write": (
        lambda: _sample_video_frames((IMPORT, IMPORT + "\nROWS = curio_load_collection(input_0)")),
        "ROWS = curio_load_collection(input_0): no setting",
    ),
    "the-tiles-of-what-is-no-input": (
        lambda: _extract_sidewalks(("curio_load_tiles(input_0,", "curio_load_tiles(model,")),
        "photo = curio_load_tiles(model, tiles=None, zoom=19, most=16 * [!! max_windows !!]): no setting",
    ),
    "the-tiles-of-a-photo-the-code-names": (
        lambda: _extract_sidewalks((
            "curio_load_tiles(input_0,", 'curio_load_tiles(curio_load_collection("data.example.photo"),')),
        "photo = curio_load_tiles(curio_load_collection('data.example.photo')",
    ),
    "tiles-the-code-works-out": (
        lambda: _extract_sidewalks(("tiles=None", 'tiles=[f"19/{x}/194864" for x in range(134528, 134532)]')),
        "photo = curio_load_tiles(input_0, tiles=[f'19/{x}/194864' for x in range(134528, 134532)]",
    ),
    "tiles-a-setting-holds": (
        lambda: _extract_sidewalks(
            (OF_TILES, 'TILES = ["19/134528/194864"]\n' + OF_TILES), ("tiles=None", "tiles=TILES")),
        "photo = curio_load_tiles(input_0, tiles=TILES, zoom=19, most=16 * [!! max_windows !!]): no setting",
    ),
    "tiles-out-of-a-dict": (
        lambda: _extract_sidewalks((OF_TILES, "photo = curio_load_tiles(input_0, **{'zoom': 19})")),
        "photo = curio_load_tiles(input_0, **{'zoom': 19}): no setting",
    ),
    "another-function-of-curios-in-the-place-of-its-tiles": (
        lambda: _extract_sidewalks((OF_TILES, "photo = curio_derived_file(input_0, tag=None)")),
        "photo = curio_derived_file(input_0, tag=None): no setting",
    ),
    "a-second-line-of-tiles": (
        lambda: _extract_sidewalks((OF_TILES, OF_TILES + "\nmore = curio_load_tiles(input_0, tiles=None, zoom=18)")),
        "more = curio_load_tiles(input_0, tiles=None, zoom=18): a node's code has one line of map tiles",
    ),
    "the-tiles-function-handed-whole": (
        lambda: _extract_sidewalks(("photo, model, curio_output_file,", "photo, model, curio_load_tiles,")),
        "the argument curio_load_tiles",
    ),
    "a-number-of-tiles-that-is-not-whole": (
        lambda: _extract_sidewalks((MOST, "most=1.5 * [!! max_windows !!]")),
        "most=1.5 * [!! max_windows !!]): no setting",
    ),
    "a-cast-of-a-number-of-tiles-that-is-not-read": (
        lambda: _extract_sidewalks((MOST, "most=float([!! max_windows !!])")),
        "Curio cannot read most from the code before the node runs",
    ),
    "the-runs-of-what-is-no-input": (
        lambda: _wrf_runs((OF_RUNS, 'curio_load_runs({"server": "wrf.example.org"})')),
        "the argument curio_load_runs({'server': 'wrf.example.org'})",
    ),
    "the-runs-of-a-part-of-an-input": (
        lambda: _wrf_runs((OF_RUNS, 'curio_load_runs(input_0["ensemble"])')),
        "the argument curio_load_runs(input_0['ensemble'])",
    ),
    "the-runs-with-a-second-argument": (
        lambda: _wrf_runs((OF_RUNS, "curio_load_runs(input_0, send=True)")),
        "the argument curio_load_runs(input_0, send=True)",
    ),
    "the-runs-in-a-list": (
        lambda: _wrf_runs((OF_RUNS, f"[{OF_RUNS}]")),
        "the argument [curio_load_runs(input_0)]",
    ),
    "the-runs-on-a-line-of-their-own": (
        lambda: _wrf_runs(("return runs_of(", f"folder = {OF_RUNS}\nreturn runs_of("), (f"    {OF_RUNS},", "    folder,")),
        "folder = curio_load_runs(input_0): no setting",
    ),
    "the-runs-function-handed-whole": (
        lambda: _wrf_runs((OF_RUNS, "curio_load_runs, input_0")),
        "the argument curio_load_runs is no literal",
    ),
    "a-loader-that-reads-a-catalog-path-with-a-library": (
        lambda: (
            "curio.weather@1",
            'import rasterio\n\ndataset_path = curio_data_path("data.example.mrt")\n'
            "src = rasterio.open(dataset_path)\n\nreturn src\n",
            None,
        ),
        "returns src, not a call",
    ),
    "a-loader-that-reads-twice": (
        lambda: (
            "curio.weather@1",
            'rows = curio_load_data("data.example.weather")\nreturn curio_load_data("data.example.census")\n',
            None,
        ),
        "a loader's whole code is one read of the Data Catalog and its return",
    ),
    "a-loader-that-names-its-dataset": (
        lambda: ("curio.weather@1", 'return curio_load_data("data.example.mrt")\n', None),
        "the code names 'data.example.mrt': a package names no dataset",
    ),
    "a-loader-that-names-its-collection": (
        lambda: ("curio.weather@1", 'return curio_load_collection("data.example.photos")\n', None),
        "the code names 'data.example.photos': a package names no dataset",
    ),
    "a-dataset-named-by-keyword": (
        lambda: ("curio.weather@1", 'return curio_load_data(dataset_id="data.example.mrt")\n', None),
        "the code names 'data.example.mrt': a package names no dataset",
    ),
    "a-setting-that-names-a-dataset": (
        lambda: _sample_video_frames((IMPORT, IMPORT + '\nFILES = {"RAIN": curio_data_path("data.example.rain")}')),
        "the code names 'data.example.rain': a package names no dataset",
    ),
    "a-loader-whose-id-the-code-does-not-write": (
        lambda: ("curio.weather@1", "return curio_load_data(input_0)\n", None),
        "no widget holds what the read loads",
    ),
}


@pytest.mark.parametrize("planted", sorted(PLANTED))
def test_the_rule_refuses_code_planted_with(planted):
    """Each planted break fails the rule with its own problem, where the
    shipped code it was planted in passes."""
    make, words = PLANTED[planted]
    folder, code, original = make()
    rule = Rule(folder)
    if original is not None:
        assert code_problems(original, rule) == [], original
    problems = code_problems(code, rule)
    assert any(words in problem for problem in problems), (problems, code)


@pytest.mark.parametrize("arguments", [
    'tiles=["19/134528/194864", "19/134529/194864"], zoom=19',
    "bounds=(-87.6269, 41.8820, -87.6242, 41.8840), zoom=19, most=16 * [!! max_windows !!]",
    "tiles=None, zoom=19, most=int([!! max_windows !!])",
    "None, None, 19, 16 * int([!! max_windows !!])",
    "tiles=[!! tiles !!], zoom=[!! zoom !!]",
], ids=["a-list-of-ids", "a-box", "a-cast-of-a-widget", "in-their-order", "widgets"])
def test_a_nodes_map_tiles_are_named_in_one_line_curio_can_read(arguments):
    """The one line of map tiles, however a person writes out which tiles it
    names, is part of a node's code: its settings, that line and one call."""
    folder, code, _original = _extract_sidewalks((OF_TILES, f"photo = curio_load_tiles(input_0, {arguments})"))
    assert code_problems(code, Rule(folder)) == [], code


@pytest.mark.parametrize("code", [
    "return curio_load_data([!! dataset !!])\n",
    '"""A loader."""\n\nreturn curio_load_data([!! dataset !!])\n',
    "return curio_load_collection([!! photos !!])\n",
], ids=["a-dataset", "a-dataset-after-a-docstring", "a-collection"])
def test_a_loader_is_one_read_of_the_data_catalog_and_its_return(code):
    """A loader's whole code, a docstring aside, is the return of one read of
    the Data Catalog, of the item a widget holds."""
    assert code_problems(code, Rule("curio.weather@1")) == []


def _dataset_ids() -> list[str]:
    """Every id a shipped dataset is read by: its own, and its group's."""
    ids = set()
    for path in (REPO / "datasets").glob("*/manifest.json"):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        ids |= {manifest["id"], manifest.get("groupId")}
    return sorted(ids - {None, ""})


@pytest.mark.parametrize("folder", [folder.name for folder, _manifest in _manifests()])
def test_no_file_of_a_packages_code_names_a_shipped_dataset(folder):
    """Nor does any other file of a package's code, its modules among them: a
    dataset is one city's data, which a dataflow loads, or a widget holds."""
    ids = _dataset_ids()
    assert "data.utk.milan-mrt" in ids and "netcdf.scout-wrf" in ids, ids
    pattern = re.compile(rf"(?<![\w.-])(?:{'|'.join(map(re.escape, ids))})(?![\w-])")
    named = {
        path.relative_to(PACKAGES).as_posix(): found
        for path in sorted((PACKAGES / folder / "sources").rglob("*"))
        if path.suffix in {".py", ".json", ".js", ".ts", ".tsx"}
        and (found := sorted(set(pattern.findall(path.read_text(encoding="utf-8")))))
    }
    assert named == {}, named
