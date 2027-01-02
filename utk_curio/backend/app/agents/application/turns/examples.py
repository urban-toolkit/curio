"""Worked examples: shipped dataflows chosen per run, for the run's runtime slot.

``examples.md``, a page of the base entry in ``agents/`` (``agent_text``),
indexes every dataflow Curio ships, one line each,
under "Used" or "Not used". A line links its file and says what the dataflow
shows; the file itself holds the task, categories, node types and datasets,
so a line never repeats them.

A run of a mode that takes worked examples (``builtin.gets_worked_examples``)
gets the "Used" dataflows closest to what it knows: the user's message, the
dataflow's task, the attached node's goal and template type, or a delegated
run's inputs. Plain code: no model call, no network, and the same inputs give
the same block. The block is per run, so it rides the runtime slot and the
cached preamble stays fixed.

The ``examples.read`` tool reads the same "Used" dataflows on request: their
list (``listing``) or one of them by key (``find``), shown as in the block.

The index and the dataflows are files Curio ships. They are read once per
examples folder and index and kept (``used_examples``), as the agents' text is
rendered once when the backend starts; under ``curio.py start --dev`` they are
read at each call, so an edit shows on the next run.
"""

from __future__ import annotations

import json
import logging
import os
import posixpath
import re
import unicodedata
from dataclasses import dataclass
from functools import cached_property, lru_cache
from itertools import islice
from pathlib import Path

from utk_curio import shipped
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import builtin
from utk_curio.backend.app.agents.domain import contracts
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code, dataset_widget_ids
from utk_curio.backend.app.execution.code_references import VEGA_LITE, normalize_widgets, widget_with_default
from utk_curio.backend.app.projects import services as projects_services
from utk_curio.backend.app.projects import shipped as projects_shipped

log = logging.getLogger(__name__)

#: The index: a page of the base entry, by its path there.
INDEX_FILE = "examples.md"
#: The index's two sections: the dataflows a run may be given, and the rest.
USED = "Used"
NOT_USED = "Not used"

#: At most this many examples per run.
TOP_K = 2
#: The block's size bound, in characters, about 3,500 tokens. The block is not
#: cached, so every opted-in run pays for it; at this size it holds one large
#: example or two small ones, and about a third of the "Used" examples never
#: (:attr:`Example.fits`): a run is given the closest of the others.
MAX_BLOCK_CHARS = 14_000
#: The most characters of an example's line in the list (:func:`listing`). The
#: list holds every example and has to fit in what a tool may answer
#: (``tools.TOOL_RESULT_MAX_CHARS``); one read by its key has its whole line.
LISTED_LINE_CHARS = 500
#: Words shorter than this never count.
MIN_WORD_LEN = 3
#: Added to an example's score when it uses the attached node's template type.
TEMPLATE_BONUS = 2
#: Added to an example's score when it uses a dataset the run's dataflow uses.
DATASET_BONUS = 3
#: Words too common to tell one dataflow from another.
STOP_WORDS = frozenset({
    "about", "after", "all", "also", "and", "any", "are", "before", "both", "but",
    "can", "could", "each", "for", "from", "get", "has", "have", "how", "into",
    "its", "just", "like", "make", "more", "most", "need", "not", "one", "only",
    "other", "our", "out", "over", "per", "please", "same", "should", "show",
    "showing", "shown", "shows", "some", "such", "than", "that", "the", "their",
    "them", "then", "there", "these", "they", "this", "those", "two", "use",
    "using", "want", "was", "what", "when", "where", "which", "while", "who",
    "why", "will", "with", "would", "you", "your",
    # Every dataflow has these.
    "builtin", "curio", "data", "dataflow", "dataflows", "dataset", "datasets",
    "docs", "example", "examples", "json", "node", "nodes",
})

#: How long a code line must be to count as part of an evaluation's answer: an
#: example that holds one of the scored dataflow's is not shown to its runs.
#: A line Curio writes into a node, because its template's code or the canvas
#: starts it with it or a dataset's loader snippet writes it whatever the
#: dataset, is no part of an answer (:func:`_answer_parts`).
SHARED_LINE_CHARS = 25

# An evaluation marks the project it builds with ``dataflow.evaluation``
# (``agents/evaluation/authorization.MARKER_KEY``). Its ``fixtureId`` is the
# stem of the example the run is scored against, so no run in that project is
# shown that example, attached, delegated or in a Solve.
_EVALUATION_KEY = "evaluation"

#: The Trill a run is shown: the fields the preamble's Trill block describes,
#: without the layout.
_DATAFLOW_FIELDS = tuple(f for f in contracts.TRILL_PROMPT_FIELDS["dataflowBase"] if f not in ("nodes", "edges"))
_NODE_FIELDS = tuple(f for f in contracts.TRILL_PROMPT_FIELDS["node"] if f not in ("x", "y"))
_EDGE_FIELDS = contracts.TRILL_PROMPT_FIELDS["edge"]

#: The inputs of a delegated run that say what it is for.
_DELEGATED_TEXT_INPUTS = ("subtask", "workflowGoal", "intent", "nodeIntent", "mission")

_LINE_RE = re.compile(r"^- \[(?P<title>[^\]]+)\]\((?P<target>[^)\s]+)\): (?P<text>\S.*)$")
_WORD_RE = re.compile(r"[a-z0-9]+")
_VERSION_RE = re.compile(r"@\d+$")
_SEP = "\n\n"
#: What ``curio.py start --dev`` sets: the agents' text is then rendered at
#: each read (``agent_text.read``), and the worked examples are read at each
#: call.
_DEV_ENV = "CURIO_DEV"

_warned_missing = False


@dataclass(frozen=True)
class IndexEntry:
    """One line of the index: its section, its link and what it says."""

    section: str
    title: str
    #: The link as written, relative to the base entry's folder so it works on GitHub.
    target: str
    text: str

    @cached_property
    def path(self) -> Path:
        """The linked file on this machine: the link names a repository path
        (``docs/examples/...``), found through ``utk_curio/shipped.py``.
        Resolved once per entry: a resolve walks every component of the path
        with an lstat, and a run matches each example by it."""
        base = agent_text.base_dir()
        folder = f"{agent_text.AGENTS_DIR}/{base.name}" if base is not None else agent_text.AGENTS_DIR
        linked = posixpath.normpath(f"{folder}/{self.target}")
        try:
            return shipped.path(linked).resolve()
        except ValueError:
            # Not a file Curio ships, so no shipped dataflow has this path.
            return (shipped.path(folder) / self.target).resolve()

    @property
    def line(self) -> str:
        """The line as a run shows it: the title and what it says, without the link."""
        return f"{self.title}: {self.text}"


@dataclass(frozen=True)
class Example:
    """A "Used" dataflow, read and ready to score."""

    #: Its shipped key: ``09-heterogeneous-data-linked-views``, ``dataflows/regression``.
    key: str
    entry: IndexEntry
    spec: dict
    words: frozenset
    node_types: frozenset
    dataset_ids: frozenset

    @cached_property
    def fits(self) -> bool:
        """Whether a run's block can hold it, alone."""
        return render([self]) is not None

    def is_named_by(self, item: object) -> bool:
        """Whether *item* names this example: its key, its file's stem or name, or a path to it."""
        text = str(item or "").strip()
        if not text:
            return False
        path = self.entry.path
        if text in (self.key, path.stem, path.name):
            return True
        tail = Path(text).as_posix().lstrip("./")
        return bool(tail) and path.as_posix().endswith("/" + tail)


def parse_index(text: str) -> list[IndexEntry]:
    """Every linked line of *text*, in order, with the ``## `` section above it."""
    entries: list[IndexEntry] = []
    section = None
    for raw in text.splitlines():
        if raw.startswith("## "):
            section = raw[3:].strip()
            continue
        match = _LINE_RE.match(raw.strip())
        if section is not None and match:
            entries.append(IndexEntry(section, match["title"], match["target"], match["text"]))
    return entries


def _index_text() -> str | None:
    """The index's text as an agent reads it, like the prompts (``agent_text.read``); None when missing."""
    return builtin.read_page(INDEX_FILE, wanted_by="the worked examples")


def read_index() -> list[IndexEntry]:
    """The index as an agent reads it, like the prompts (``agent_text.read``); empty when missing."""
    text = _index_text()
    return parse_index(text) if text else []


def words(text: object) -> set[str]:
    """The words of *text* that count: folded to ASCII lower case, at least
    ``MIN_WORD_LEN`` long, not a stop word, with a plural ``s`` dropped."""
    if not isinstance(text, str):
        return set()
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    out = set()
    for word in _WORD_RE.findall(folded):
        if len(word) < MIN_WORD_LEN or word in STOP_WORDS:
            continue
        if word.endswith("ies") and len(word) > 4:
            word = word[:-3] + "y"
        elif word.endswith("s") and not word.endswith("ss") and len(word) > MIN_WORD_LEN:
            word = word[:-1]
        if word not in STOP_WORDS:
            out.add(word)
    return out


def dataset_ids_of(spec: object) -> set[str]:
    """The dataset ids a dataflow uses: its node code's catalog calls, what
    its nodes' dataset widgets hold (every choice of one an input picks), and
    its dataset refs."""
    dataflow = _dataflow(spec)
    ids: set[str] = set()
    for node in _dicts(dataflow.get("nodes")):
        ids.update(dataset_ids_in_code(node.get("content")))
        ids.update(dataset_widget_ids(node))
    for ref in _dicts(dataflow.get("datasets")):
        raw = ref.get("id") or ref.get("datasetId") or ref.get("dirName")
        if isinstance(raw, str) and raw:
            ids.add(_VERSION_RE.sub("", raw))
    return ids


def excluded_by(spec: object, examples: list[Example] | None = None) -> set[str]:
    """What a run in this project must not be shown, of *examples* (the
    "Used" dataflows, read now when None).

    A dataflow is never its own worked example: an example that shares a
    node or an edge id with the project's dataflow, as a project made from a
    shipped dataflow keeps them, is left out, since the run reads that
    dataflow already.

    An evaluation scores the run against one shipped dataflow, named by its
    marker's ``fixtureId``. The run is shown neither that dataflow nor any
    example that holds a piece of it (a node or edge id, or a code line of
    ``SHARED_LINE_CHARS`` or more but one Curio writes into a node whatever
    the dataflow, :func:`_answer_parts`): either would hand the run part of
    the answer, and the score would measure copying."""
    own = _ids(spec)
    pool = (used_examples() if examples is None else examples) if own else []
    excluded = {e.key for e in pool if _ids(e.spec) & own}
    marker = _dataflow(spec).get(_EVALUATION_KEY)
    fixture_id = marker.get("fixtureId") if isinstance(marker, dict) else None
    if not isinstance(fixture_id, str) or not fixture_id:
        return excluded
    excluded.add(fixture_id)
    answer = _scored_parts(fixture_id)
    if answer:
        pool = pool or (used_examples() if examples is None else examples)
        excluded.update(e.key for e in pool if _shown_parts(e.spec) & answer)
    return excluded


def _scored_parts(fixture_id: str) -> set[str]:
    """The answer parts of the shipped dataflow *fixture_id* names, if any."""
    for key, path in projects_services.shipped_dataflow_paths().items():
        if fixture_id in (key, Path(key).name, path.stem):
            try:
                return _answer_parts(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                return set()
    return set()


def _ids(spec: object) -> set[str]:
    """A dataflow's node and edge ids."""
    dataflow = _dataflow(spec)
    return {
        item["id"] for item in [*_dicts(dataflow.get("nodes")), *_dicts(dataflow.get("edges"))]
        if isinstance(item.get("id"), str) and item["id"]
    }


def _answer_parts(spec: object) -> set[str]:
    """A scored dataflow's node and edge ids, and its code lines of
    ``SHARED_LINE_CHARS`` or more but those Curio writes into a node: those
    a node holds only because its template's code or the canvas starts it
    with them (:func:`_starter_lines`), such as a Data Loading node's loader
    line, a Vega-Lite spec's ``$schema`` or an Autark layer's coloring, and
    those a dataset's loader snippet writes whatever the dataset is, in any
    node (``catalog_item.generic_loader_lines``). Every node of the template,
    or every node that loads a dataset so, holds those, so they give nothing
    away. A line that names the node's own data, a layer, a table or a
    dataset by its id or path, stays."""
    from utk_curio.backend.app.datasets.domain.catalog_item import generic_loader_lines
    from utk_curio.backend.app.packages import service as packages_services

    dataflow = _dataflow(spec)
    parts = _ids(spec)
    starters = _starter_lines()
    written = generic_loader_lines()
    for node in _dicts(dataflow.get("nodes")):
        own = starters.get(packages_services.canonical_template_id(node.get("type")), frozenset())
        parts.update(line for line in _long_lines(node.get("content")) if line not in own and line not in written)
    return parts


def _shown_parts(spec: object) -> set[str]:
    """What a run shown the dataflow *spec* reads that an answer can hold:
    its node and edge ids and every code line of ``SHARED_LINE_CHARS`` or
    more, those its templates start its nodes with among them."""
    parts = _ids(spec)
    for node in _dicts(_dataflow(spec).get("nodes")):
        parts.update(_long_lines(node.get("content")))
    return parts


def _long_lines(code: object) -> list[str]:
    """The lines of *code* of ``SHARED_LINE_CHARS`` or more, stripped."""
    if not isinstance(code, str):
        return []
    return [line.strip() for line in code.splitlines() if len(line.strip()) >= SHARED_LINE_CHARS]


def _starter_lines() -> dict[str, frozenset[str]]:
    """The code lines of ``SHARED_LINE_CHARS`` or more a node of each
    template starts with, by canonical template id: its template's starter,
    as the starters feed reads it from the package catalog
    (``packages.catalog_starters``), and the lines the canvas starts its
    document with (:func:`_canvas_starter_lines`)."""
    from utk_curio.backend.app.packages import service as packages_services

    lines = {template: set(_long_lines(code)) for template, code in packages_services.catalog_starters().items()}
    for template, canvas in _canvas_starter_lines().items():
        lines.setdefault(template, set()).update(canvas)
    return {template: frozenset(held) for template, held in lines.items()}


def _canvas_starter_lines() -> dict[str, frozenset[str]]:
    """The code lines of ``SHARED_LINE_CHARS`` or more the canvas starts a
    node's document with whatever its input, by canonical template id, for
    each template of the package catalog by its grammar (``grammarId``), from
    the shared contracts:

    - Vega-Lite: the ``$schema`` Curio writes and a mark of the starter
      ladder (``vegaDefaultSpec.ts``; ``contracts.VEGA_SCHEMA_URL``,
      ``contracts.VEGA_STARTER_LADDER``);
    - Autark: the type and color map of a layer the starter colors by a
      column (``autkDefaultSpec.ts``; ``contracts.AUTK_STARTER_COLORING``).

    Each as the canvas's JSON text holds it."""
    from utk_curio.backend.app.packages import service as packages_services

    vega = frozenset(
        line for rule in contracts.VEGA_STARTER_LADDER
        for line in _long_lines(json.dumps({"$schema": contracts.VEGA_SCHEMA_URL, "mark": rule.produces}, indent=2))
    )
    autark = frozenset(
        line for coloring in contracts.AUTK_STARTER_COLORING.values()
        for line in _long_lines(json.dumps(coloring, indent=2))
    )
    by_grammar = {VEGA_LITE: vega, contracts.AUTK_GRAMMAR_ID: autark}
    grammars = packages_services.catalog_template_grammars()
    return {template: by_grammar[grammar] for template, grammar in grammars.items() if grammar in by_grammar}


def used_examples() -> list[Example]:
    """The "Used" dataflows. Empty, with one warning per process, when this
    install has no shipped dataflows.

    They are read once per examples folder and index, and kept
    (:func:`_used_once`): a run asks for them for its block, for what it
    leaves out and for the ``examples.read`` tool, and reading them walks the
    path of every dataflow Curio ships and parses each "Used" one. Under
    ``curio.py start --dev`` they are read at each call. The examples are
    shared: a caller reads them and never changes them."""
    folder = projects_shipped.examples_dir()
    index = _index_text()
    if os.environ.get(_DEV_ENV) == "1":
        return list(_read_used(folder, index))
    return list(_used_once(folder, index))


def _read_used(folder: Path, index: str | None) -> tuple[Example, ...]:
    """The "Used" dataflows of the examples folder *folder* that the index's
    text *index* lists, read now."""
    global _warned_missing
    dataflows = {s.key: s.path for s in projects_shipped.shipped_dataflows(folder)}
    if not dataflows:
        if not _warned_missing:
            _warned_missing = True
            log.warning("No shipped dataflows found, so runs get no worked examples")
        return ()
    keys = {path.resolve(): key for key, path in dataflows.items()}
    out = []
    for entry in parse_index(index) if index else []:
        key = keys.get(entry.path)
        if entry.section != USED or key is None:
            continue
        try:
            spec = json.loads(entry.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("Worked example %s is unreadable (%s); runs go without it", entry.target, exc)
            continue
        out.append(_example(key, entry, spec))
    return tuple(out)


@lru_cache(maxsize=8)
def _used_once(folder: Path, index: str | None) -> tuple[Example, ...]:
    """:func:`_read_used`, once per examples folder and index."""
    return _read_used(folder, index)


def select(query: str, *, node_type: object = None, dataset_ids=(), exclude=(),
           examples: list[Example] | None = None) -> list[Example]:
    """The examples a run asking *query* gets, best first, at most ``TOP_K``.

    An example scores one point per word it shares with the query (its index
    line, file name, task and categories against the query and the node's
    template type), plus ``TEMPLATE_BONUS`` when it uses *node_type* and
    ``DATASET_BONUS`` when it uses one of *dataset_ids*. The bonuses rank the
    examples that share a word; alone they choose nothing. Ties keep index
    order. *exclude* names examples to leave out (``Example.is_named_by``),
    and one no block can hold (``Example.fits``) takes no other's place.
    """
    wanted = words(query) | words(node_type)
    if not wanted:
        return []
    pool = used_examples() if examples is None else examples
    node_type = _unversioned(node_type)
    dataset_ids = set(dataset_ids)
    ranked = []
    for position, example in enumerate(pool):
        if any(example.is_named_by(item) for item in exclude):
            continue
        overlap = len(wanted & example.words)
        if not overlap:
            continue
        score = (
            overlap
            + (TEMPLATE_BONUS if node_type and node_type in example.node_types else 0)
            + (DATASET_BONUS if dataset_ids & example.dataset_ids else 0)
        )
        ranked.append((-score, position, example))
    ranked.sort(key=lambda row: row[:2])
    return list(islice((example for _score, _position, example in ranked if example.fits), TOP_K))


def heading() -> str:
    """What opens the block: the section ``worked-examples`` of the base
    entry's ``frames.md``."""
    return agent_text.section(builtin.FRAMES_FILE, "worked-examples")


def render(chosen: list[Example], *, cap: int = MAX_BLOCK_CHARS) -> str | None:
    """The block for *chosen*, in order: the heading, then each example's line
    and its Trill. An example that would take the block past *cap* is left out;
    None when none fits."""
    head = heading()
    pieces: list[str] = []
    size = len(head)
    for example in chosen:
        piece = shown(example)
        if size + len(_SEP) + len(piece) > cap:
            continue
        pieces.append(piece)
        size += len(_SEP) + len(piece)
    return _SEP.join([head, *pieces]) if pieces else None


def shown(example: Example) -> str:
    """One example as a run is shown it, in the block or by ``examples.read``: its line, then its Trill."""
    return f"{example.entry.line}\n```json\n{trill_text(example.spec)}\n```"


def listing(*, exclude=()) -> list[dict]:
    """The "Used" examples a run may read, in index order: each one's key,
    title and line, a long one by its start (:data:`LISTED_LINE_CHARS`).
    *exclude* leaves examples out, as in ``select``."""
    return [
        {"key": example.key, "title": example.entry.title, "line": labels.fit(example.entry.text, LISTED_LINE_CHARS)}
        for example in used_examples()
        if not any(example.is_named_by(item) for item in exclude)
    ]


def find(key: str, *, exclude=()) -> Example:
    """The "Used" example *key* names (``Example.is_named_by``).

    Raises ``LookupError`` saying how to list the keys when none does, or when
    *exclude* names it; the refusal never describes the excluded example.
    """
    example = next((e for e in used_examples() if e.is_named_by(key)), None)
    if example is None:
        raise LookupError(
            agent_text.message("turn.example-unknown-key", key=repr(key))
        )
    if any(example.is_named_by(item) for item in exclude):
        raise LookupError(
            agent_text.message("turn.example-excluded", key=repr(key))
        )
    return example


def trill_text(spec: object) -> str:
    """*spec* as a run is shown it: name, task, nodes and edges, one line per
    node and per edge, without layout or empty fields. A widget a node holds
    as its template declares it is shown by its name, its type and its value
    (:func:`_shown_node`), as a plan or a node.create sets a template's widget:
    a new node of the template gets the rest from it
    (``widget_grammar.set_over``). Valid JSON."""
    dataflow = _dataflow(spec)
    declared = _declared_widgets()
    head = [f"  {json.dumps(key)}: {_dump(value)}," for key, value in _kept(dataflow, _DATAFLOW_FIELDS).items()]
    nodes = ",\n".join(
        f"    {_dump(_kept(_shown_node(node, declared), _NODE_FIELDS))}" for node in _dicts(dataflow.get("nodes"))
    )
    edges = ",\n".join(f"    {_dump(_kept(edge, _EDGE_FIELDS))}" for edge in _dicts(dataflow.get("edges")))
    return "\n".join(['{"dataflow": {', *head, '  "nodes": [', nodes, "  ],", '  "edges": [', edges, "  ]", "}}"])


#: What a worked example shows of a widget a node holds as its template
#: declares it, as a plan or a node.create sets one by name.
_TEMPLATE_WIDGET_KEYS = ("name", "type", "value")


def _shown_node(node: dict, declared: dict) -> dict:
    """*node* with each widget it holds as its template declares it, but for
    its value, shown by :data:`_TEMPLATE_WIDGET_KEYS`. *declared* is the
    widgets of each template by name (:func:`_declared_widgets`)."""
    template = declared.get(_unversioned(node.get("type")) or "")
    metadata = node.get("metadata")
    if not template or not isinstance(metadata, dict) or not isinstance(metadata.get("widgets"), list):
        return node
    widgets = [
        {key: widget[key] for key in _TEMPLATE_WIDGET_KEYS if key in widget}
        if isinstance(widget, dict) and _as_declared(widget, template.get(widget.get("name"))) else widget
        for widget in metadata["widgets"]
    ]
    return {**node, "metadata": {**metadata, "widgets": widgets}}


def _as_declared(widget: dict, declared: dict | None) -> bool:
    """Whether *widget*, a node's, is *declared*, its template's widget of its
    name, in all but its value."""
    if declared is None:
        return False
    return widget_with_default({k: v for k, v in widget.items() if k != "value"}) == declared


def _declared_widgets() -> dict[str, dict[str, dict]]:
    """The widgets each template of the package catalog declares, by
    canonical template id and then by name, as a node of it starts with them.
    Read once per catalog folder and its modification time."""
    from utk_curio.backend.app.packages import service as packages_services

    root = packages_services.catalog_root()
    try:
        stamp = root.stat().st_mtime_ns
    except OSError:
        return {}
    return _declared_widgets_in(str(root), stamp)


@lru_cache(maxsize=4)
def _declared_widgets_in(root: str, _stamp: int) -> dict[str, dict[str, dict]]:
    """:func:`_declared_widgets` of the catalog folder *root*; a manifest that
    cannot be read declares none."""
    found: dict[str, dict[str, dict]] = {}
    for path in sorted(Path(root).glob("*/manifest.json")):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        package = manifest.get("id") if isinstance(manifest, dict) else None
        if not isinstance(package, str):
            continue
        for template in _dicts(manifest.get("templates")):
            widgets = {
                widget["name"]: {k: v for k, v in widget.items() if k != "value"}
                for widget in normalize_widgets(template.get("widgets"))
            }
            if widgets:
                found.setdefault(f"{package}/{template.get('id')}", widgets)
    return found


def block_for(query: str, *, node_type: object = None, dataset_ids=(), exclude=(),
              examples: list[Example] | None = None) -> str | None:
    """The worked-examples block for one run, or None when nothing matches."""
    try:
        return render(select(query, node_type=node_type, dataset_ids=dataset_ids, exclude=exclude,
                             examples=examples))
    except Exception as exc:  # a broken index or file costs the examples, never the run
        log.warning("Worked examples unavailable (%s: %s); the run goes without them",
                    type(exc).__name__, exc)
        return None


def attached_block(coord: str, spec: object, target: object, message: str) -> str | None:
    """The block an attached run of *coord* carries in its runtime slot, or None.

    The query is the user's message, the dataflow's task, and the attached
    node's goal and template type."""
    if not builtin.gets_worked_examples(coord):
        return None
    dataflow = _dataflow(spec)
    node = _target_node(dataflow, target)
    query = " ".join(_texts(message, dataflow.get("task"), node.get("goal")))
    pool = _pool_or_none()
    if pool is None:
        return None
    return block_for(query, node_type=node.get("type"), dataset_ids=dataset_ids_of(spec),
                     exclude=excluded_by(spec, pool), examples=pool)


def delegated_block(coord: str, capability: str, spec: object, inputs: object) -> str | None:
    """The block a delegated run of *coord* in *capability*'s mode carries, or None.

    The query is what the parent handed it: the subtask, the workflow goal,
    the node's intent and the node context's goals."""
    if not builtin.gets_worked_examples(coord, capability):
        return None
    inputs = inputs if isinstance(inputs, dict) else {}
    context = inputs.get("nodeContext") if isinstance(inputs.get("nodeContext"), dict) else {}
    summary = context.get("graphSummary") if isinstance(context.get("graphSummary"), dict) else {}
    query = " ".join(_texts(*(inputs.get(k) for k in _DELEGATED_TEXT_INPUTS),
                            context.get("intent"), summary.get("goal")))
    pool = _pool_or_none()
    if pool is None:
        return None
    return block_for(query, node_type=inputs.get("nodeType") or context.get("nodeType"),
                     dataset_ids=dataset_ids_of(spec), exclude=excluded_by(spec, pool), examples=pool)


def _pool_or_none() -> list[Example] | None:
    """The "Used" dataflows, read once for a run's block and for what it
    leaves out; None, logged, when they cannot be read, and the run goes
    without the block, as :func:`block_for` has it go."""
    try:
        return used_examples()
    except Exception as exc:  # noqa: BLE001 - a broken index costs the examples, never the run
        log.warning("Worked examples unavailable (%s: %s); the run goes without them",
                    type(exc).__name__, exc)
        return None


def _example(key: str, entry: IndexEntry, spec: dict) -> Example:
    dataflow = _dataflow(spec)
    categories = dataflow.get("categories") if isinstance(dataflow.get("categories"), dict) else {}
    values = [str(v) for vs in categories.values() if isinstance(vs, list) for v in vs]
    text = " ".join([entry.title, entry.path.stem, entry.text,
                     *_texts(dataflow.get("name"), dataflow.get("task")), *values])
    types = {_unversioned(node.get("type")) for node in _dicts(dataflow.get("nodes"))}
    return Example(key=key, entry=entry, spec=spec, words=frozenset(words(text)),
                   node_types=frozenset(t for t in types if t), dataset_ids=frozenset(dataset_ids_of(spec)))


def _target_node(dataflow: dict, target: object) -> dict:
    if not isinstance(target, dict) or target.get("kind") != "node":
        return {}
    return next((n for n in _dicts(dataflow.get("nodes")) if n.get("id") == target.get("targetId")), {})


def _unversioned(node_type: object) -> str | None:
    return _VERSION_RE.sub("", node_type) if isinstance(node_type, str) and node_type else None


def _dataflow(spec: object) -> dict:
    dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
    return dataflow if isinstance(dataflow, dict) else {}


def _dicts(value: object) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _texts(*values: object) -> list[str]:
    return [v for v in values if isinstance(v, str) and v.strip()]


def _kept(item: dict, fields) -> dict:
    return {f: item[f] for f in fields if f in item and not _empty(item[f])}


def _empty(value: object) -> bool:
    if isinstance(value, dict):
        return all(_empty(v) for v in value.values())
    return value is None or value == "" or value == []


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)
