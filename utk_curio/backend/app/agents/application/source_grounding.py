"""Source grounding for agent-authored node content (memo dev/114, DEC-072).

The ONE gate every agent-authored node content passes before it can land as
the agent's change or be written by Solve. Issue #298: the Node Builder proposed
``pd.read_csv("bras_ibge_data.csv")`` — a file that never existed — because
nothing between "load this data" and the review card resolved, verified, or
checked the source. DEC-053 already made "the runtime verifies, never the
model" the rule for the Dataset Finder's candidate rows; this module extends
the same rule to the code that consumes them.

The rules (all runtime-enforced; prompt wording only teaches them):

- a **local path** is grounded only when the user typed it in this
  conversation, a node of the dataflow already reads it, written whole
  (:func:`paths_read`: an agent's own writes pass this same gate, so none of
  them is a path an agent made up) or the Data Catalog resolved it (an installed
  dataset's real path, the same truth ``catalog.search`` serves); the portable
  ``curio_data_path("<id>")`` call the loader recipe emits is grounded
  when the id is a dataset of this project's catalog, and a folder's or a
  file's whole path in the id's place (:data:`PATH_CALL`), a chip's too, as
  any local path is, or when the node's own code names it now;
- a path only the dataflow's nodes read is no source where a run of the same
  Solve found no file there (:func:`found_no_file`), nor of a loader whose
  source is known (:func:`_dataflow_refusal`);
- when the user asked for catalog datasets by id (or confirmed some for the
  node), code that reads catalog data, or a file only the dataflow's nodes
  read, must read one of those (#411);
- a **URL** is grounded only when the runtime probed it this run (the dev/67-4
  gate: ``verified``, or ``401``/``403`` = the endpoint exists behind a
  credential) or an already-verified candidate row in this session carries
  it — a URL in the user's text is NOT evidence (the DEC-047 handoff prompt
  is model-suggested text the user forwards);
- a **data-loading node with no source** is grounded when the USER asked
  for synthetic data (or the model declared ``synthetic: true`` for such a
  request) and is labeled synthetic — inline invented values are the same
  fabrication class as an invented filename;
- such a node is grounded too when the values its code adds to those the
  node holds now are values the user typed in this conversation's own
  messages (:func:`added_values`), labeled user-provided values; a value the
  user did not type and the node did not hold is refused by name. A node's
  goal, the dataflow's task and a delegate's intent never count here: a
  model often writes them;
- values a data-loading node's code **makes up** with a call (a draw from a
  random number generator, a fake-data library, a sample-dataset maker:
  :func:`generated_calls`) are grounded only when the user asked for
  synthetic data, beside any source or typed values; a call the node holds
  now is its own, and what the code computes from what it loads is not made
  up;
- a **catalog item** a function names (the functions page,
  ``skills/node-functions/SKILL.md``, says which argument names a Data Catalog
  dataset or collection, a Model Catalog model or a Node code key) is one the
  account has, written as a string in the call, since the runtime reads it
  from the code before the node runs; a chip there is read as the run writes
  it (:attr:`GroundingContext.chips`), and one the gate cannot resolve is
  not judged;
- a **function** the page gives is called only in code of an engine its
  ``Engines:`` line names, the engine of the node's template when its nodes
  hold code (:func:`code_engine`); a ``curio_`` name it does not give, which
  the code neither defines nor imports, is no function at all;
- an **import** of a module a package ships is grounded only in a node a run
  hands that module to (``packages.modules_for_node``): a built-in Python node
  gets the built-in package's. An import of a library is the sandbox's to judge;
- anything else is **refused with the correction named**: never landed,
  never written, never described as existing.

Pure by construction: no Flask, no provider, no store. The catalog read, the
session read, and the egress-budgeted probe are supplied by the caller
through :class:`GroundingContext`, so the same verdict runs at every boundary
(node.create, node.insert, node.content.write, the dev/73 runtime review
mint, Solve, plan-carried content, the code of each template a package
draft adds).
"""

from __future__ import annotations

import ast
import importlib.machinery
import json
import os
import re
import sys
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

from utk_curio.backend.app.agents.domain import node_functions

# File extensions that make a string literal read as a data file. Deliberately
# a data-file list, not "anything with a dot": column names, format strings,
# and module paths must never be mistaken for sources.
DATA_EXTENSIONS: tuple[str, ...] = (
    ".csv", ".tsv", ".json", ".geojson", ".topojson", ".shp", ".gpkg",
    ".parquet", ".feather", ".tif", ".tiff", ".xlsx", ".xls", ".nc",
    ".zip", ".gz", ".pbf", ".pmtiles", ".kml", ".kmz", ".gml", ".las", ".laz",
)

# Words that, in the USER's own text, mean "I want made-up data". The model's
# text never counts — it may not authorize itself.
SYNTHETIC_MARKERS: tuple[str, ...] = (
    "synthetic", "fake data", "mock data", "dummy data", "sample data",
    "made-up", "made up data", "fabricated", "simulated data", "random data",
    "generate data", "generate some data", "toy data", "placeholder data",
    "invent some data", "example data",
)
# The same ask in the words people use, each whole and in any case: "fake
# trees", "invent a few stations", "fictional parcels", "dummy values", "made
# up numbers". "Make up" asks only as a request ("Make up 50 roofs", "can you
# make some readings up"), so "the tracts that make up downtown" asks nothing.
_DATA_WORDS = r"(?:data|dataset|datasets|values|numbers|readings|rows|records|entries|points|tables?)"
SYNTHETIC_ASKS: tuple[re.Pattern, ...] = (
    re.compile(r"\b(?:fake|faked|fakes|fictional|fictitious|imaginary|invent|invented|inventing|fabricate)\b",
               re.IGNORECASE),
    re.compile(rf"\b(?:dummy|mock|toy|placeholder|pretend|simulated|made[\s-]up)\s+(?:\w+\s+)?{_DATA_WORDS}\b",
               re.IGNORECASE),
    re.compile(r"(?:^|[.!?;:]\s*|\b(?:please|just|can you|could you|would you|will you|go ahead and|let's)\s+)"
               r"mak(?:e|ing)\s+(?:\w+\s+){0,3}?up\b", re.IGNORECASE),
)
#: The words that say no to the ask they come before, in its clause and among
#: the :data:`_NO_REACH` words before it: "No synthetic data", "do not use
#: fake data", "without dummy data", "non-synthetic". A word ending in "n't"
#: says no too.
_NO_WORDS = frozenset({
    "no", "not", "never", "nor", "without", "non", "dont", "doesnt", "didnt", "cant", "wont", "cannot", "none",
    "nothing", "neither", "avoid", "unacceptable", "forbidden",
})
#: The pairs of words that do the same: "instead of made-up numbers".
_NO_PAIRS = (("instead", "of"), ("rather", "than"))
_NO_REACH = 5
#: The words that start over after a no said of something else ("No real data
#: exists yet, so use synthetic data"); the verbs that do in a sentence that
#: lists nothing with "or"; those a clause says something of its subject by;
#: and those that say a no after the ask is of another thing, or say yes.
_STARTS_OVER = frozenset({
    "so", "but", "then", "just", "please", "instead", "therefore", "can", "could", "would", "will", "go", "let's",
})
_ASKING = frozenset({
    "use", "make", "making", "generate", "create", "give", "fill", "add", "need", "want", "try", "build", "load", "take",
    "invent", "inventing", "fabricate",
})
_SAYS_OF_IT = frozenset({
    "is", "are", "was", "were", "will", "would", "can", "could", "should", "must", "may", "do", "does", "cannot",
    "now", "instead",
})
_OF_ANOTHER = frozenset({
    "that", "which", "who", "whose", "where", "when", "if", "because", "since", "as", "while", "until", "unless",
    "though", "so", "but", "fine", "ok", "okay", "good", "enough", "instead",
})
#: The markers that also name a file of the user's: "the sample data I
#: uploaded" is no ask for made-up data when an upload or an import is said
#: right around it.
_OWN_FILE_MARKERS = ("sample data", "example data")
_BROUGHT_IN = frozenset({"upload", "uploads", "uploaded", "uploading", "import", "imports", "imported", "importing"})
_CLAUSE_END_RE = re.compile(r"[.!?;:,\n]")
_SENTENCE_END_RE = re.compile(r"[.!?;:\n]")
_SAID_WORD_RE = re.compile(r"[a-z0-9]+(?:['’][a-z]+)?")

#: Bounds — a source list is display metadata, never a document.
MAX_REFS = 32
_VALUE_MAX_CHARS = 300  # the candidate URL bound (content._CANDIDATE_URL_MAX_CHARS)
_LABEL_MAX_CHARS = 200
_TITLE_MAX_CHARS = 120

_URL_SCHEMES = ("http://", "https://")
# The portable catalog references the datasets domain's loader recipe emits
# and the sandbox resolves at run time: ``curio_load_data``, ``curio_data_path``
# and ``curio_load_collection``. One pattern, owned by the datasets domain, so
# execution and lineage find the same ids; the page of the functions node code
# calls says which they are, and test_node_functions.py pins the two together.
from utk_curio.backend.app.datasets.domain.code_refs import DATASET_PATH_CALL_RE, ITEM_ID  # noqa: E402,F401
from utk_curio.backend.app.datasets.domain.code_refs import dataset_widget_ids, is_whole_path  # noqa: E402
# The first segments of the ids Curio gives an account's own datasets and its
# layer groups, which a goal may write (:func:`written_dataset_ids`).
from utk_curio.backend.app.datasets.domain.constants import (  # noqa: E402
    ACCOUNT_FOLDER_ORIGINS,
    LAYER_GROUP_ID_PREFIXES,
)

#: The kinds of catalog item a function's argument names that the Data Catalog
#: holds (``node_functions.CATALOG_PHRASES``): a call of one is a dataset read.
DATA_CATALOG_KINDS = ("dataset", "collection")

# dev/116 (DEC-074): connection keys. The value side is owned by
# users/connection_keys; a credential-shaped literal is what the gate refuses
# so a pasted key never executes, never reaches the journal and never lands in
# a proposal. The calls that name a key are the page's.
from utk_curio.backend.app.users.connection_keys import (  # noqa: E402
    HOST_RE as _HOST_RE,
    SECRET_CALL_RE,
    secret_names as _secret_names,
)
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import failure_text
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.execution import workflow_spec

# KEEP IN SYNC with the editor's twin (dev/117):
# frontend/urban-workflows/src/services/connectionKeys/credentialLiterals.ts —
# both sides assert the same fixture list (test_source_grounding.py ↔
# credentialLiterals.test.ts).
_CRED_NAME_RE = re.compile(
    r"^(?:api[_-]?key|apikey|key|token|access[_-]?token|secret|api[_-]?secret|"
    r"password|passwd|auth(?:orization)?|bearer|client[_-]?secret|x[_-]api[_-]key)$",
    re.IGNORECASE,
)
#: A value that looks like a credential: long, one token, no spaces — and not
#: a URL or a path (those are sources, judged by the other rules).
_CRED_VALUE_RE = re.compile(r"^(?:Bearer\s+)?[A-Za-z0-9_\-.~+/=]{20,}$")
_CRED_LITERAL_FALLBACK_RE = re.compile(
    r"""(?P<name>api[_-]?key|apikey|key|token|access[_-]?token|secret|password|authorization|x-api-key)"""
    r"""["']?\s*[:=]\s*["'](?P<value>(?:Bearer\s+)?[A-Za-z0-9_\-.~+/=]{20,}|[^"'\n]*«redacted[^"'\n]*)["']""",
    re.IGNORECASE,
)

_STRING_LITERAL_RE = re.compile(
    r"""(?P<q>['"])(?P<body>(?:\\.|(?!(?P=q)).)*)(?P=q)""", re.DOTALL
)
_TOKEN_SPLIT_RE = re.compile(r"""[\s"'`<>()\[\]{},;]+""")
_TRAILING_PUNCT = ".,;:!?"


@dataclass(frozen=True)
class SourceRef:
    """One source-shaped literal found in code."""

    kind: str  # "path" | "url" | "catalog-id"
    literal: str
    line: int
    partial: bool = False  # the constant prefix of an f-string
    piece: bool = False  # a text the code adds another to, as in ``folder + ".csv"``
    call: str = "curio_load_data"  # for a "catalog-id", or a path PATH_CALL names: which call named it


@dataclass(frozen=True)
class CatalogRef:
    """A dataset of the Data Catalog listing, with the path the runtime
    resolved for it. *installed*: whether the dataflow holds it (Add to
    project), which a dataset the listing only offers, such as one Curio
    ships, does not. *computed*: whether it is a saved node output, of any
    dataflow of the account, which the listing titles after its node, rather
    than a dataset the user or Curio put in the Data Catalog."""

    dataset_id: str
    title: str
    format: str
    path: str
    installed: bool = False
    computed: bool = False

    @property
    def use_line(self) -> str:
        """The line that reads the dataset by its id. A collection's own file
        only lists its files: read by its path, it gives rows that do not say
        which collection they are of, which a map of them needs."""
        if self.format == "collection":
            return f'collection = curio_load_collection("{self.dataset_id}")'
        return f'dataset_path = curio_data_path("{self.dataset_id}")'


@dataclass(frozen=True)
class SecretRef:
    """A saved connection key as the gate and the delegate see it: the name
    code uses, the host it is for, how the API expects it — never the value."""

    name: str
    host: str
    delivery: str = "code"

    @property
    def use_line(self) -> str:
        return f'api_key = curio_secret("{self.name}")'

    @property
    def origin(self) -> tuple[str, str, int] | None:
        """The one origin the key goes to: its host over https, on the
        default port. A key is saved with its host alone
        (``connection_keys.normalize_host``); one saved for no host, or for
        anything but a hostname, goes to none."""
        from utk_curio.backend.app.common.egress_policy import url_origin

        if not self.host or not _HOST_RE.match(self.host):
            return None
        return url_origin(f"https://{self.host}/")


@dataclass
class GroundingContext:
    """Everything the verdict needs, supplied by the caller."""

    catalog_paths: dict[str, CatalogRef] = field(default_factory=dict)
    #: dataset id → ref, for the portable ``curio_data_path("<id>")`` form.
    catalog_ids: dict[str, CatalogRef] = field(default_factory=dict)
    #: For a catalog read before this judgment (a Solve's, when it started,
    #: or the one a build's rounds or a chat's write read as they started):
    #: reads it again, ``(by path, by id)`` as the two maps above hold it, or
    #: None when it cannot be read. Called when the code names a Data Catalog
    #: id, or the user picked a dataset, those maps do not hold
    #: (:func:`_read_catalog_for`), and before the code is refused for
    #: leaving out a pick (:func:`_picks_left_out`). None reads nothing.
    read_catalog: Callable[[], tuple[dict, dict] | None] | None = None
    user_paths: set[str] = field(default_factory=set)
    #: The folders and files the user typed from the root or a drive
    #: (:func:`whole_paths`), a lone ``/data`` among them, which may be a
    #: skill's name and so is none of ``user_paths``.
    user_folders: set[str] = field(default_factory=set)
    #: Reads the local paths the dataflow's nodes read now
    #: (``grounding._dataflow_paths``), asked only for a path nothing else
    #: grounds: one of them is grounded too, unless :func:`_dataflow_refusal`
    #: says why not. None reads none, as for a package's code, which other
    #: dataflows use too.
    dataflow_paths: Callable[[], frozenset[str]] | None = None
    #: The paths, normalized, a run of this Solve found no file at while only
    #: the dataflow grounded them (:func:`found_no_file`): they ground nothing
    #: for the rest of it. One set for all the Solve's nodes
    #: (``VerifiedRounds._loop_grounding_ctx``).
    missing_paths: set[str] = field(default_factory=set)
    verified_urls: dict[str, dict] = field(default_factory=dict)
    synthetic_requested: bool = False
    is_data_loading: bool = False
    #: The run-budgeted DEC-053 prober (``verify.verify_external_source``
    #: behind a per-run budget + cache), or None when no probe is possible.
    probe: Callable[[str], dict] | None = None
    #: Grant-aware corrective routes to name in a refusal (DEC-067): each is
    #: named ONLY when the refusing run can actually take it.
    hints: list[str] = field(default_factory=list)
    #: dev/116: the user's saved connection keys, by name — refs only.
    secrets: dict[str, SecretRef] = field(default_factory=dict)
    #: dev/116: resolves names → values for a keyed probe (the ONE reader of
    #: values on the agent path); None when no store is reachable.
    secret_values: Callable[[list[str]], dict] | None = None
    #: #411: the Data Catalog datasets the user asked for: the ids named in the
    #: message this run answers (or in a Solve node's own goal; #867: for a
    #: message that names none, in the user's previous message), and the
    #: catalog rows the user confirmed for the node. Empty restricts nothing.
    requested_dataset_ids: set[str] = field(default_factory=set)
    #: The catalog rows the user picked for a loader on its Dataset Finder's
    #: card, as its confirmed source names them (``confirmed_dataset_ids``):
    #: its code loads every one of them the Data Catalog lists
    #: (:func:`_picks_left_out`). Empty holds the code to no pick.
    picked_dataset_ids: frozenset[str] = frozenset()
    #: The engine the node's code runs in (:func:`code_engine`): a function
    #: of the functions page another engine has is refused in it. None, for a
    #: document or a note, judges no engine.
    code_engine: str | None = None
    #: The models the account has added, ``{model id: (major, ...)}``, as
    #: ``models.search`` lists them: a ``curio_load_model`` of any other is
    #: refused. None judges no model.
    models: dict[str, tuple[int, ...]] | None = None
    #: The modules a run hands this node (``packages.modules_for_node``), and
    #: every module a package ships, by name (``packages.module_index``): an
    #: import of a package's module the node does not get is refused. None
    #: judges no import.
    reachable_modules: frozenset[str] | None = None
    package_modules: dict[str, dict] | None = None
    #: What a run resolves the node's chips with, as ``WorkflowSpec.node_code``
    #: gives them to ``code_references.resolve_references``: ``{"widgets",
    #: "inputs", "selections"}``. None where the gate has no
    #: dataflow; a chip it cannot resolve leaves its argument unjudged.
    chips: dict | None = None
    #: The user's own messages in this conversation, and nothing else: the
    #: values a data-loading node's inline data may add (:func:`added_values`).
    #: Empty where no conversation is read, as in a Solve batch.
    user_messages: tuple[str, ...] = ()
    #: The content the node holds now, which is the user's own; None for a
    #: node the content would create.
    current_content: str | None = None
    #: For a data-loading node whose Dataset Finder, asked before its first
    #: round, found nothing to pick, or whose source the user picked: whether
    #: a dataset of the Data Catalog listing is tied to the node, so that its
    #: rounds may load it
    #: (``grounding.datasets_tied_to``). The listing holds every dataset
    #: Curio ships, which says nothing about the node, so a dataset of it no
    #: tie holds is refused, unless the user asked for datasets by id, whose
    #: own check (#411) names them. None ties every dataset of the listing.
    tied: Callable[[CatalogRef], bool] | None = None
    #: Whether the user picked the source of that node (``tied`` is then the
    #: pick's): such a refusal names the pick as what to load.
    picked: bool = False
    #: The Data Catalog ids a data-loading node a build writes names, by its
    #: dataset widgets and by ids its goal writes, with the choices of a widget
    #: an input picks for, while the user has picked no source for it
    #: (``grounding.datasets_named_by``): ``tied`` is then those alone, so a
    #: read of another dataset is refused, naming them. Empty for any other
    #: node, which no name ties.
    named: frozenset[str] = frozenset()
    #: Of ``named``, those the node names itself: a widget an input picks for
    #: names none of its choices, which only tie it. #1673's rule reads these
    #: (``grounding._names_none_held``), or ``named`` for a node that names
    #: none itself: a loader that loads datasets none of which the listing
    #: holds is sent to its Dataset Finder, and told so.
    named_itself: frozenset[str] = frozenset()
    #: Whether the Data Catalog listing ``catalog_ids`` holds was read. When
    #: it could not be, nothing tells what it holds, so a loader's Dataset
    #: Finder is told nothing of what the loader names
    #: (``grounding.unlisted_named``).
    catalog_read: bool = True
    #: The Data Catalog ids the last read of the listing again gave
    #: (:func:`_read_again`), which the gate refuses code by
    #: (:func:`_picks_left_out`); None until a read again works.
    listed_now: frozenset[str] | None = None


@dataclass(frozen=True)
class FunctionCall:
    """One call, in node code, of a function the functions page gives, or of
    a ``curio_`` name it does not give (*known* False)."""

    name: str
    line: int
    #: The catalog item its first argument names (``dataset``,
    #: ``collection``, ``model`` or ``key``), or None.
    kind: str | None = None
    #: That item's id or name, when the call writes it as a string, first.
    item: str | None = None
    #: Whether the call gives that argument some other way: computed, or by
    #: keyword. Only a parsed Python call can say so.
    computed: bool = False
    #: Whether that argument holds a chip the gate could not resolve: it is
    #: not judged.
    unresolved: bool = False
    #: Whether the page gives the function; a call of a ``curio_`` name it
    #: does not give, which the code neither defines nor imports, is refused.
    known: bool = True


@dataclass
class GroundingVerdict:
    ok: bool
    violations: list[str] = field(default_factory=list)
    #: The proposal ``source`` payload (None when nothing is worth stating —
    #: a non-data-loading node that opens no file).
    source: dict | None = None
    refs: list[SourceRef] = field(default_factory=list)
    #: The violations that are the code's own, among *violations*: a function
    #: its engine lacks, an id it computes, a model the account has not added,
    #: a module the node does not get. The rest are its sources'.
    code_violations: list[str] = field(default_factory=list)


#: The kind of a source that is a path the dataflow's nodes already read.
DATAFLOW_PATH = "dataflow-path"

#: The kinds a Solve round the gate refused fails with (:func:`failure_kind`):
#: a source the node's Dataset Finder can help find, or the code's own
#: violations, which a change of code mends.
SOURCE_KIND = "ungrounded-source"
CODE_KIND = "ungrounded-code"


# --------------------------------------------------------------------------
# The functions page
# --------------------------------------------------------------------------


def page_functions() -> dict[str, node_functions.NodeFunction]:
    """The functions node code calls, by name, as their page gives them
    (``node_functions.read``): the engines that have each, and the argument
    that names an item of a catalog."""
    return {function.name: function for function in node_functions.read()}


def catalog_kind(function: node_functions.NodeFunction) -> str | None:
    """The kind of catalog item *function*'s first argument names, or None.
    The page names one only in a function's first argument, given by
    position, which ``test_node_functions.py`` holds it to."""
    first = function.arguments[0] if function.arguments else None
    return first.catalog if first is not None else None


def data_catalog_calls(functions: dict | None = None) -> tuple[str, ...]:
    """The calls whose first argument, a string, is a Data Catalog dataset or
    collection id: the page's functions whose first argument names one."""
    functions = page_functions() if functions is None else functions
    return tuple(name for name, function in functions.items() if catalog_kind(function) in DATA_CATALOG_KINDS)


@lru_cache(maxsize=8)
def _catalog_call_re(names: tuple[str, ...]) -> re.Pattern | None:
    """The calls *names* with the call's name captured, for the regex
    fallback scan; options may follow the id, as DATASET_PATH_CALL_RE allows."""
    if not names:
        return None
    return re.compile(
        r"\b(" + "|".join(re.escape(name) for name in names) + r")"
        + r"""\(\s*(["'])(""" + ITEM_ID + r""")\2\s*[,)]"""
    )


# --------------------------------------------------------------------------
# Scanning
# --------------------------------------------------------------------------


def classify_literal(text: object) -> str | None:
    """``"url"``, ``"path"``, or None for a string that is not a source."""
    if not isinstance(text, str):
        return None
    value = text.strip()
    if not value or len(value) > _VALUE_MAX_CHARS:
        return None
    lowered = value.lower()
    if lowered.startswith(_URL_SCHEMES):
        return "url"
    if any(ch in value for ch in "\n\r\t"):
        return None
    if " " in value and "/" not in value and "\\" not in value:
        return None  # a sentence, not a filename
    if lowered.endswith(DATA_EXTENSIONS):
        return "path"
    # A rooted or nested path with a dotted file name — any extension — still
    # names a file on disk the code will try to open. A single
    # ``package/module.py``-shaped segment pair is left alone (an identifier,
    # not a data file).
    has_sep = "/" in value or "\\" in value
    dotted_tail = bool(re.search(r"[^/\\]+\.[A-Za-z0-9]{1,5}$", value))
    if has_sep and dotted_tail:
        rooted = value.startswith(("/", "./", "../", "~")) or bool(
            re.match(r"^[A-Za-z]:[\\/]", value)
        )
        nested = (value.count("/") + value.count("\\")) >= 2
        if rooted or nested:
            return "path"
    return None


def _joined_str_parts(node: ast.JoinedStr) -> tuple[str, str, bool]:
    """``(constant_prefix, template, dynamic)`` for an f-string: the leading
    constant text, the whole string with every placeholder rendered as
    ``{…}``, and whether any placeholder exists at all."""
    prefix_parts: list[str] = []
    template_parts: list[str] = []
    dynamic = False
    still_prefix = True
    for value in node.values:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            template_parts.append(value.value)
            if still_prefix:
                prefix_parts.append(value.value)
        else:
            dynamic = True
            still_prefix = False
            template_parts.append("{…}")
    return "".join(prefix_parts), "".join(template_parts), dynamic


def _parse_python(code: str) -> tuple[ast.AST, int] | None:
    """Parse node content. Curio node code is a function BODY (a top-level
    ``return df`` is legal there and a SyntaxError to ``ast.parse``), so a
    failed bare parse retries wrapped in a def; the returned offset corrects
    line numbers back to the content's own."""
    try:
        return ast.parse(code), 0
    except (SyntaxError, ValueError):
        pass
    import textwrap

    wrapped = "def __curio_node__():\n" + textwrap.indent(code, "    ")
    try:
        return ast.parse(wrapped), 1
    except (SyntaxError, ValueError):
        return None


#: The value of a ``"$schema"`` key is the document's own format declaration —
#: vega-lite's ``https://vega.github.io/schema/vega-lite/v6.json``, and the
#: equivalent in any other JSON document a grammar node holds. It is not data
#: the node loads, so grounding it proves nothing, and probing it is a request
#: to a third party on every document the agent writes. Worse, it fails CLOSED:
#: an install with no route to vega.github.io could not write a Vega document
#: at all, because one unverifiable URL refuses the whole candidate.
#:
#: Keyed on the KEY, in both scanners, so this is a rule about what a `$schema`
#: value IS — not a list of schema hosts to trust.
SCHEMA_DECLARATION_KEY = "$schema"
_SCHEMA_KEY_RE = re.compile(r'"\$schema"\s*:\s*$')
#: ``curio_data_path("/data/records")`` names a folder or a file outside Curio
#: by its whole path, in a dataset's id's place: a local path, judged as one.
PATH_CALL = "curio_data_path"
#: ``part="RAIN.nc"`` in a ``curio_load_data`` call names a file inside a
#: catalog dataset (a bundle), not a path on disk; both scanners skip it.
PART_CALL = "curio_load_data"
_PART_KEYWORD_RE = re.compile(r"\bpart\s*=\s*[fFrRbBuU]{0,2}$")
#: ``curio_output_file("heights.tif")`` names a file the node writes and
#: returns (sandbox/util/collections.py), not a source it reads; both scanners
#: skip the name passed to it, literal or f-string.
OUTPUT_FILE_CALL = "curio_output_file"
_OUTPUT_FILE_CALL_RE = re.compile(
    r"""\bcurio_output_file\(\s*[fFrRbBuU]{0,2}(?P<q>["'])(?:\\.|(?!(?P=q))[^\\\n])*(?P=q)\s*\)"""
)
#: ``curio_export(input_0, "trees.csv")`` writes the file its name names
#: (sandbox/util/exports.py): the name, its second argument or ``name=``, is
#: skipped as ``curio_output_file``'s is, and so is ``part=`` (its third),
#: which names a part of the input, not a file. The regex scan takes a first
#: argument with no call in it, as ``input_0``, and a name or a part that is a
#: widget's chip (``[!! file_name !!]``).
EXPORT_CALL = "curio_export"
_EXPORT_NAME = r"""[fFrRbBuU]{0,2}(?P<q>["'])(?:\\.|(?!(?P=q))[^\\\n])*(?P=q)"""
_EXPORT_PART = _EXPORT_NAME.replace("<q>", "<p>").replace("=q)", "=p)")
_WIDGET_CHIP = r"\[!![^\n]*?!!\]"
_EXPORT_CALL_RE = re.compile(
    r"\bcurio_export\([^()\n]*?,\s*(?:name\s*=\s*)?(?:" + _EXPORT_NAME + "|" + _WIDGET_CHIP + ")"
    + r"(?:\s*,\s*(?:part\s*=\s*)?(?:" + _EXPORT_PART + "|" + _WIDGET_CHIP + r"|-?\d+))?\s*\)"
)


#: How many characters before a string the regex scan reads for the key or the
#: keyword it is the value of, the spaces between them among them.
_LOOK_BACK = 64


def _in_part_keyword(code: str, start: int, part_calls: list[int]) -> bool:
    """Whether the literal at *start* is the ``part=`` of a ``curio_load_data``
    call still open there, for the regex scan: an argument of that call, not
    of a call inside it."""
    if not _PART_KEYWORD_RE.search(code, max(0, start - _LOOK_BACK), start):
        return False
    opened = bisect_left(part_calls, start)
    if not opened:
        return False
    depth = 0
    for char in code[code.index("(", part_calls[opened - 1]):start]:
        depth += (char == "(") - (char == ")")
        if depth == 0:
            return False
    return depth == 1


def _kind_of_item(call: str | None, item: str) -> str:
    """The kind of source a call of a Data Catalog function names by *item*."""
    return "path" if call == PATH_CALL and is_whole_path(item) else "catalog-id"


def _scan_python(code: str, loaders: frozenset[str]) -> list[SourceRef] | None:
    parsed = _parse_python(code)
    if parsed is None:
        return None
    tree, offset = parsed
    refs: list[SourceRef] = []
    # Constant children of an f-string are scanned through the f-string —
    # never a second time as bare constants; the id inside a
    # ``curio_data_path("<id>")`` call is a catalog reference, not a path,
    # unless it is one (``_kind_of_item``).
    fstring_children: set[int] = set()
    call_ids: set[int] = set()
    schema_values: set[int] = set()
    pieces: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp):
            pieces.update((id(node.left), id(node.right)))
        if isinstance(node, ast.Dict):
            # A grammar document parses as a dict literal, so it reaches the
            # AST scanner rather than the regex one; see SCHEMA_DECLARATION_KEY.
            for key, value in zip(node.keys, node.values):
                if (
                    isinstance(key, ast.Constant)
                    and key.value == SCHEMA_DECLARATION_KEY
                    and isinstance(value, ast.Constant)
                ):
                    schema_values.add(id(value))
        if isinstance(node, ast.JoinedStr):
            for child in ast.walk(node):
                if child is not node:
                    fstring_children.add(id(child))
        elif isinstance(node, ast.Call) and _call_name(node) in loaders:
            first = node.args[0] if node.args else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                call_ids.add(id(first))
                item = first.value.strip()
                refs.append(SourceRef(
                    _kind_of_item(_call_name(node), item), item, max(1, getattr(node, "lineno", 1) - offset),
                    call=_call_name(node),
                ))
            # ``curio_load_data("<id>", part="RAIN.nc")`` names a file inside
            # the catalog dataset, not a path the node reads from disk.
            if _call_name(node) == PART_CALL:
                for keyword in node.keywords:
                    if keyword.arg == "part" and isinstance(keyword.value, (ast.Constant, ast.JoinedStr)):
                        call_ids.add(id(keyword.value))
        elif isinstance(node, ast.Call) and _call_name(node) == OUTPUT_FILE_CALL:
            # ``curio_output_file("heights.tif")`` names a file the node
            # writes, not one it reads.
            name = node.args[0] if node.args else None
            if isinstance(name, (ast.Constant, ast.JoinedStr)):
                call_ids.add(id(name))
        elif isinstance(node, ast.Call) and _call_name(node) == EXPORT_CALL:
            # So does ``curio_export(input_0, "trees.csv")``'s name, and its
            # ``part=`` names a part of its input.
            names = node.args[1:3] + [k.value for k in node.keywords if k.arg in ("name", "part")]
            for name in names:
                if isinstance(name, (ast.Constant, ast.JoinedStr)):
                    call_ids.add(id(name))
    for node in ast.walk(tree):
        line = max(1, getattr(node, "lineno", 1) - offset)
        if isinstance(node, ast.JoinedStr):
            if id(node) in call_ids:
                continue
            prefix, template, dynamic = _joined_str_parts(node)
            if not dynamic:
                kind = classify_literal(template)
                if kind:
                    refs.append(SourceRef(kind, template.strip(), line, piece=id(node) in pieces))
                continue
            if classify_literal(prefix) == "url":
                # ``f"https://host/path/{year}"`` — the constant prefix is the
                # probeable part; the rest is the request the node composes.
                refs.append(SourceRef("url", prefix.strip(), line, partial=True))
            elif classify_literal(template) in ("path", "url"):
                # ``f"{dir}/file.csv"`` — the file name is composed at run
                # time from a prefix the runtime cannot resolve: a partial ref
                # is refused with the correction named.
                refs.append(SourceRef("path", template.strip(), line, partial=True))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if (
                id(node) in fstring_children
                or id(node) in call_ids
                or id(node) in schema_values
            ):
                continue
            kind = classify_literal(node.value)
            if kind:
                refs.append(SourceRef(kind, node.value.strip(), line, piece=id(node) in pieces))
    return refs


def _call_name(node: ast.Call) -> str | None:
    func = node.func
    return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None


def _lines_of(code: str) -> Callable[[int], int]:
    """The line of each place of *code*, asked for in the places' order, so
    each of its characters is read once."""
    line, read = 1, 0

    def line_at(place: int) -> int:
        nonlocal line, read
        line, read = line + code.count("\n", read, place), place
        return line

    return line_at


def _scan_regex(code: str, loaders: tuple[str, ...]) -> list[SourceRef]:
    refs: list[SourceRef] = []
    call_spans: list[tuple[int, int]] = []
    part_calls: list[int] = []
    catalog_calls, line_at = _catalog_call_re(loaders), _lines_of(code)
    for match in (catalog_calls.finditer(code) if catalog_calls is not None else ()):
        call_spans.append(match.span())
        if match.group(1) == PART_CALL:
            part_calls.append(match.start())
        refs.append(SourceRef("catalog-id", match.group(3), line_at(match.start()), call=match.group(1)))
    call_spans.extend(match.span() for match in _OUTPUT_FILE_CALL_RE.finditer(code))
    call_spans.extend(match.span() for match in _EXPORT_CALL_RE.finditer(code))
    call_spans.sort()
    # The calls begun before the string read now, and where the last of them ends.
    begun, ends, line_at = 0, 0, _lines_of(code)
    for match in _STRING_LITERAL_RE.finditer(code):
        start = match.start()
        while begun < len(call_spans) and call_spans[begun][0] <= start:
            ends = max(ends, call_spans[begun][1])
            begun += 1
        if start < ends:
            continue
        # Keyed on the KEY, not on the host: any document's own `$schema`, not
        # a list of schema sites to trust.
        if _SCHEMA_KEY_RE.search(code, max(0, start - _LOOK_BACK), start):
            continue
        if _in_part_keyword(code, start, part_calls):
            continue
        body = match.group("body")
        kind = classify_literal(body)
        if kind:
            refs.append(SourceRef(kind, body.strip(), line_at(start)))
    return refs


def scan_sources(code: object, engine: str | None = "python") -> list[SourceRef]:
    """Every source-shaped string literal in *code*, in order, bounded.

    Python content is walked with :mod:`ast` (string constants and the
    constant prefix of f-strings); a syntax error — or a non-python engine —
    falls back to a regex over quoted literals with the same classifier. The
    id a Data Catalog loader names (:func:`data_catalog_calls`) is a
    ``catalog-id``, not a path.
    """
    if not isinstance(code, str) or not code.strip():
        return []
    loaders = data_catalog_calls()
    refs: list[SourceRef] | None = None
    if (engine or "python") == "python":
        refs = _scan_python(code, frozenset(loaders))
    if refs is None:
        refs = _scan_regex(code, loaders)
    seen: set[tuple[str, str]] = set()
    unique: list[SourceRef] = []
    for ref in refs:
        key = (ref.kind, ref.literal)
        if key in seen:
            continue
        seen.add(key)
        unique.append(ref)
        if len(unique) >= MAX_REFS:
            break
    return unique


def paths_read(content: object, template: dict | None) -> set[str]:
    """The local paths a node of *template*, a roster row, reads in its
    *content*, where Curio parses what the node holds: Python code
    (:func:`_scan_python`), and the addresses of a chart's or a map's
    document (:func:`_addresses`). Only a path the content writes whole is
    one: what a widget's chip or another text of the code completes may name
    any file, and no gate judges a widget's value. A note, JavaScript and
    content that does not parse give none: their text may only name a file,
    as a comment's does."""
    from utk_curio.backend.app.execution.code_references import with_chip_placeholders

    if not isinstance(content, str) or not content.strip() or not isinstance(template, dict):
        return set()
    paths: list[str] = []
    try:
        if code_engine(template) == "python":
            refs = _scan_python(_with_chips_resolved(content), frozenset(data_catalog_calls()))
            paths = [ref.literal for ref in refs or () if ref.kind == "path" and not (ref.partial or ref.piece)]
        elif template.get("contentKind") == workflow_spec.CONTENT_KIND_GRAMMAR:
            document = json.loads(with_chip_placeholders(content))
            paths = [address.strip() for address in _addresses(document) if classify_literal(address) == "path"]
    except (ValueError, RecursionError, MemoryError):  # it does not parse, or nests too deep to
        pass
    return {path for path in paths if UNRESOLVED_CHIP not in _with_chips_resolved(path)}


#: The keys that hold a document's own rows, inline or by name, and its
#: author's notes. Nothing under them is loaded: a ``url`` there is a column.
_ROWS_AND_NOTES = frozenset({"values", "datasets", "usermeta"})


def _addresses(document: object) -> list[str]:
    """Each address a chart's or a map's *document* loads: the text a key
    that ends in "url" gives, as Vega-Lite's ``url`` and Autark's
    ``pbfFileUrl`` and its other files' do, outside its rows and notes
    (:data:`_ROWS_AND_NOTES`). Its other texts, a title or a description
    among them, load nothing."""
    found: list[str] = []
    pending = [document]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            found += [text for key, text in value.items() if key.lower().endswith("url") and isinstance(text, str)]
            pending += [held for key, held in value.items() if key not in _ROWS_AND_NOTES]
        elif isinstance(value, list):
            pending += value
    return found


#: A call of a function Curio gives node code, for the scan of a text.
_FUNCTION_CALL_RE = re.compile(r"\b(curio_[a-z][a-z0-9_]*)\s*\(")
#: A call's first argument written as a string, which a comma or the call's end closes.
_FIRST_STRING_RE = re.compile(r"""\s*(["'])((?:(?!\1)[^\\\n]){1,200})\1\s*[,)]""")


#: What a chip the gate cannot resolve reads as: a name in code, a word in a
#: string. An argument that holds it is not judged.
UNRESOLVED_CHIP = "__curio_chip__"


def _with_chips_resolved(code: str, language: str = "python", chips: dict | None = None) -> str:
    """*code* with each chip (``[!! season !!]``, ``[!! input_0 !!]``) written
    as a run writes it before the node runs, from *chips* (the node's
    widgets, wired inputs and selection tags, :attr:`GroundingContext.chips`,
    through ``code_references.resolve_references``), and each it cannot
    resolve as :data:`UNRESOLVED_CHIP`, so the code parses."""
    from utk_curio.backend.app.execution.code_references import REFERENCE_RE, resolve_references

    if chips is not None and REFERENCE_RE.search(code):
        try:
            code, _problems = resolve_references(
                code, chips.get("widgets") or (), language, chips.get("inputs") or (),
                selections=chips.get("selections") or (),
            )
        except Exception:  # noqa: BLE001 - a chip the resolver cannot write stays unresolved
            pass
    return REFERENCE_RE.sub(UNRESOLVED_CHIP, code)


def _holds_unresolved_chip(node: ast.AST) -> bool:
    return any(
        (isinstance(part, ast.Name) and part.id == UNRESOLVED_CHIP)
        or (isinstance(part, ast.Constant) and isinstance(part.value, str) and UNRESOLVED_CHIP in part.value)
        for part in ast.walk(node)
    )


def _bound_names(tree: ast.AST) -> set[str] | None:
    """The names *tree*, node code, binds itself: what it defines, assigns,
    takes as a parameter or imports. None when it imports ``*``, which may
    bind any name."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name == "*":
                    return None
                names.add(alias.asname or alias.name.split(".", 1)[0])
    return names


def _without_comments_and_strings(code: str, engine: str) -> str:
    """*code* with each comment and string literal turned into spaces, its line
    breaks kept, so that a call a comment or a string only names is not read
    as one: JavaScript's ``//`` and ``/* */`` comments and its three quotes,
    or Python's ``#`` comments and its quotes, one or three at a time."""
    python = engine == "python"
    out = list(code)
    at, end = 0, len(code)
    while at < end:
        char = code[at]
        if (python and char == "#") or (not python and code.startswith("//", at)):
            stop = code.find("\n", at)
            stop = end if stop < 0 else stop
        elif not python and code.startswith("/*", at):
            stop = code.find("*/", at + 2)
            stop = end if stop < 0 else stop + 2
        elif char in "'\"" or (char == "`" and not python):
            quote = code[at:at + 3] if python and code[at:at + 3] in ("'''", '"""') else char
            stop = at + len(quote)
            while stop < end and not code.startswith(quote, stop):
                if code[stop] == "\n" and quote in ("'", '"'):
                    break
                stop += 2 if code[stop] == "\\" else 1
            stop = min(end, stop + len(quote))
        else:
            at += 1
            continue
        out[at:stop] = ["\n" if c == "\n" else " " for c in code[at:stop]]
        at = stop
    return "".join(out)


def _python_call(node: ast.Call, function: node_functions.NodeFunction, line: int) -> FunctionCall:
    kind = catalog_kind(function)
    first = node.args[0] if node.args else None
    keyword = next((k.value for k in node.keywords if kind is not None and k.arg == function.arguments[0].name), None)
    given = first if first is not None else keyword
    unresolved = kind is not None and given is not None and _holds_unresolved_chip(given)
    item = first.value.strip() if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
    item = None if unresolved or kind is None else item
    return FunctionCall(
        function.name, line, kind, item,
        computed=kind is not None and item is None and given is not None and not unresolved,
        unresolved=unresolved,
    )


def _python_calls(code: str, functions: dict) -> list[FunctionCall] | None:
    parsed = _parse_python(code)
    if parsed is None:
        return None
    tree, offset = parsed
    bound = _bound_names(tree)
    calls: list[FunctionCall] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        line = max(1, node.lineno - offset)
        function = functions.get(_call_name(node))
        if function is not None:
            calls.append(_python_call(node, function, line))
        elif (
            isinstance(node.func, ast.Name) and node.func.id.startswith("curio_")
            and bound is not None and node.func.id not in bound
        ):
            calls.append(FunctionCall(node.func.id, line, known=False))
    return sorted(calls, key=lambda call: call.line)


#: A ``curio_`` name JavaScript node code binds itself.
_JS_BINDING_RE = re.compile(r"\b(?:function\s*\*?|const|let|var|class)\s+(curio_[a-z][a-z0-9_]*)\b")
#: A ``const``, ``let`` or ``var`` that destructures, ``const { a, curio_x } = ...``
#: or ``let [curio_x] = ...``: every ``curio_`` name in its pattern counts as bound.
_JS_DESTRUCTURING_RE = re.compile(r"\b(?:const|let|var)\s*([\[{][^;]*?[\]}])\s*(?:=(?!=)|of\b|in\b)")
_JS_CURIO_NAME_RE = re.compile(r"\bcurio_[a-z][a-z0-9_]*\b")


def _js_bound_names(text: str) -> set[str]:
    """The ``curio_`` names JavaScript *text* (its comments and strings
    blanked) declares itself: by name, or in a destructuring pattern."""
    bound = set(_JS_BINDING_RE.findall(text))
    for match in _JS_DESTRUCTURING_RE.finditer(text):
        bound.update(_JS_CURIO_NAME_RE.findall(match.group(1)))
    return bound
#: A call of a bare name, not of a member, in JavaScript.
_JS_BARE_CALL_RE = re.compile(r"(?<![\w.$])(curio_[a-z][a-z0-9_]*)\s*\(")


def _text_calls(code: str, functions: dict, engine: str) -> list[FunctionCall]:
    text = _without_comments_and_strings(code, engine)
    calls: list[FunctionCall] = []
    for match in _FUNCTION_CALL_RE.finditer(text):
        function = functions.get(match.group(1))
        if function is None:
            continue
        kind = catalog_kind(function)
        written = _FIRST_STRING_RE.match(code, match.end()) if kind else None
        item = written.group(2).strip() if written else None
        unresolved = item is not None and UNRESOLVED_CHIP in item
        calls.append(FunctionCall(
            function.name, text.count("\n", 0, match.start()) + 1, kind,
            None if unresolved else item, unresolved=unresolved,
        ))
    if engine != "python":
        # A Python text that does not parse says nothing sure of its names.
        bound = _js_bound_names(text)
        for match in _JS_BARE_CALL_RE.finditer(text):
            if match.group(1) not in functions and match.group(1) not in bound:
                calls.append(FunctionCall(match.group(1), text.count("\n", 0, match.start()) + 1, known=False))
    return sorted(calls, key=lambda call: call.line)


def function_calls(
    code: object, engine: str | None = "python", functions: dict | None = None, chips: dict | None = None,
) -> list[FunctionCall]:
    """Every call in *code* of a function the functions page gives (or
    *functions*, by name), in the code's order, each with the catalog item
    its first argument names, and every call of a ``curio_`` name the page
    does not give that the code neither defines nor imports.

    The code's chips are written as a run writes them, from *chips*
    (:attr:`GroundingContext.chips`); one it cannot resolve leaves its
    argument unresolved. Python content is parsed; a syntax error, or a
    non-python engine, falls back to the code's text without its comments and
    strings, where only an item written as a string, first, is read."""
    if not isinstance(code, str) or not code.strip():
        return []
    functions = page_functions() if functions is None else functions
    engine = engine or "python"
    code = _with_chips_resolved(code, engine if engine in ("python", "javascript") else "python", chips)
    calls = _python_calls(code, functions) if engine == "python" else None
    return calls if calls is not None else _text_calls(code, functions, engine)


def python_imports(code: object) -> list[tuple[str, int]]:
    """``(module, line)`` for each top-level module Python *code* imports,
    in the code's order: ``import a.b`` and ``from a.b import c`` import
    ``a``. A relative import names no module of a package. Empty for code
    that does not parse, which the sandbox reports itself."""
    if not isinstance(code, str) or "import" not in code:
        return []
    parsed = _parse_python(_with_chips_resolved(code))
    if parsed is None:
        return []
    tree, offset = parsed
    found: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names = [node.module]
        else:
            continue
        line = max(1, node.lineno - offset)
        for name in names:
            top = name.split(".", 1)[0]
            found[top] = min(line, found.get(top, line))
    return sorted(found.items(), key=lambda item: item[1])


def _is_a_library(name: str) -> bool:
    """Whether Python or a library installed here has a module *name*: a
    package's module of that name is that library's in any other node."""
    if name in sys.stdlib_module_names:
        return True
    try:
        return importlib.machinery.PathFinder.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


MAX_COMPOSED_REQUESTS = 4
_REQUEST_METHODS = ("get", "request")


def _const_value(node: ast.AST):
    """A JSON-ish constant (str/int/float/bool) or None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float, bool)):
        return node.value
    return None


#: dev/116 live fix (2026-09-09): a ``curio_secret("<name>")`` used as a
#: request parameter is composable — as a PLACEHOLDER. The composed URL carries
#: it; the keyed probe swaps the saved value in (never the bare probe, never the
#: display). ``<``/``:``/``>`` survive urlencode as %3C/%3A/%3E.
SECRET_SENTINEL = "<curio_secret:{name}>"
_SENTINEL_RE = re.compile(r"^<curio_secret:([a-z0-9][a-z0-9_-]{0,39})>$")
_ENCODED_SENTINEL_RE = re.compile(r"%3Ccurio_secret%3A([a-z0-9][a-z0-9_-]{0,39})%3E")


def _secret_call_name(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
    if name != "curio_secret" or not node.args:
        return None
    first = node.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str) and SECRET_CALL_RE.match(
        f'curio_secret("{first.value}")'
    ):
        return first.value
    return None


def _dict_literal(node: ast.AST, names: dict | None = None) -> dict | None:
    if not isinstance(node, ast.Dict):
        return None
    out: dict = {}
    for key, value in zip(node.keys, node.values):
        k = _const_value(key) if key is not None else None
        v = _const_value(value)
        if v is None:
            secret = _secret_call_name(value)
            if secret is not None:
                v = SECRET_SENTINEL.format(name=secret)
            elif isinstance(value, ast.Name) and names and _SENTINEL_RE.match(str(names.get(value.id, ""))):
                v = names[value.id]
        if k is None or v is None:
            return None  # a computed key/value: the request is not composable here
        out[str(k)] = v
    return out


def split_secret_params(url: str) -> tuple[str, dict[str, str]]:
    """``(url without the placeholder parameters, {param: secret name})`` for a
    composed URL. Everything else in the query string stays as it was."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    parts = urlsplit(url)
    keep: list[tuple[str, str]] = []
    secrets: dict[str, str] = {}
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        match = _SENTINEL_RE.match(value)
        if match:
            secrets[key] = match.group(1)
        else:
            keep.append((key, value))
    if not secrets:
        return url, {}
    bare = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(keep), parts.fragment))
    return bare, secrets


def display_composed_url(url: str) -> str:
    """The composed URL for people: the placeholder reads as the call it was."""
    return _ENCODED_SENTINEL_RE.sub(lambda m: f'curio_secret("{m.group(1)}")', url)


def composed_requests(code: object) -> list[str]:
    """dev/115 field fix (2026-09-08): the requests a loader actually MAKES —
    ``requests.get(url, params={...})`` with the URL and the params both
    literal (directly or through a name bound once to a literal) — composed
    into the URL the server saw, in order, bounded and deduplicated.

    The base URL of a parameterised API almost always answers 200 while the
    composed request is what fails (the Census API redirects a key-less query
    to an HTML "Missing Key" page); probing the composed request is the
    evidence a correction needs. Anything dynamic is skipped — a guess is
    never composed."""
    if not isinstance(code, str) or not code.strip():
        return []
    parsed = _parse_python(code)
    if parsed is None:
        return []
    tree, _offset = parsed
    strings: dict[str, str] = {}
    dicts: dict[str, dict] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            continue
        name = node.targets[0].id
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            strings.setdefault(name, node.value.value)
        elif isinstance(node.value, ast.JoinedStr):
            _prefix, template, dynamic = _joined_str_parts(node.value)
            if not dynamic:
                strings.setdefault(name, template)
        elif _secret_call_name(node.value) is not None:
            # ``api_key = curio_secret("census")`` — a placeholder the request
            # composer carries by name.
            strings.setdefault(name, SECRET_SENTINEL.format(name=_secret_call_name(node.value)))
        else:
            literal = _dict_literal(node.value, strings)
            if literal is not None:
                dicts.setdefault(name, literal)

    def _string_of(node: ast.AST | None) -> str | None:
        if node is None:
            return None
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return strings.get(node.id)
        return None

    def _dict_of(node: ast.AST | None) -> dict | None:
        if node is None:
            return None
        literal = _dict_literal(node, strings)
        if literal is not None:
            return literal
        if isinstance(node, ast.Name):
            return dicts.get(node.id)
        return None

    from urllib.parse import urlencode

    out: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in _REQUEST_METHODS:
            continue
        positional = list(node.args)
        if node.func.attr == "request":
            positional = positional[1:]  # ("GET", url, ...)
        keywords = {kw.arg: kw.value for kw in node.keywords if kw.arg}
        url = _string_of(positional[0] if positional else keywords.get("url"))
        params = _dict_of(keywords.get("params"))
        if not url or params is None or classify_literal(url) != "url":
            continue
        composed = url.strip() + ("&" if "?" in url else "?") + urlencode(params)
        if composed not in out:
            out.append(composed)
        if len(out) >= MAX_COMPOSED_REQUESTS:
            break
    return out


def secret_calls(code: object, engine: str | None = "python") -> list[tuple[str, int]]:
    """``(name, line)`` for each Node code key *code* names as a string, in a
    call whose argument the functions page says names one, such as
    ``curio_secret("<name>")``, first seen first."""
    out: list[tuple[str, int]] = []
    for call in function_calls(code, engine):
        if call.kind == "key" and call.item and all(call.item != name for name, _line in out):
            out.append((call.item, call.line))
    return out


def secret_names(code: object) -> list[str]:
    return _secret_names(code)


#: Where a text a model read held a saved key, the mark it holds instead
#: (``redaction.REDACTED_TEMPLATE``, ``common/sink_keys.py``): code that writes
#: one writes a key it was never shown, which it reads by name with
#: ``curio_secret``, so the gate counts it as the literal it stands for.
_KEY_MARK_RE = re.compile(r"«redacted(?::[^»\s]{1,100})?»")


def _is_credential_value(value: object) -> bool:
    return isinstance(value, str) and (
        (bool(_CRED_VALUE_RE.match(value.strip())) and classify_literal(value) is None)
        or bool(_KEY_MARK_RE.search(value))
    )


def credential_literals(code: object, engine: str | None = "python") -> list[tuple[str, int]]:
    """``(name, line)`` for every credential-shaped literal: a long single
    token assigned to, keyed by, or passed as a name like ``api_key``,
    ``token``, ``Authorization``. The value itself is never returned."""
    if not isinstance(code, str) or not code.strip():
        return []
    found: list[tuple[str, int]] = []
    parsed = _parse_python(code) if (engine or "python") == "python" else None
    if parsed is not None:
        tree, offset = parsed
        for node in ast.walk(tree):
            line = max(1, getattr(node, "lineno", 1) - offset)
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (isinstance(target, ast.Name) and _CRED_NAME_RE.match(target.id)
                            and isinstance(node.value, ast.Constant)
                            and _is_credential_value(node.value.value)):
                        found.append((target.id, line))
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if (isinstance(key, ast.Constant) and isinstance(key.value, str)
                            and _CRED_NAME_RE.match(key.value)
                            and isinstance(value, ast.Constant)
                            and _is_credential_value(value.value)):
                        found.append((key.value, line))
            elif isinstance(node, ast.Call):
                for kw in node.keywords:
                    if (kw.arg and _CRED_NAME_RE.match(kw.arg)
                            and isinstance(kw.value, ast.Constant)
                            and _is_credential_value(kw.value.value)):
                        found.append((kw.arg, line))
    else:
        for match in _CRED_LITERAL_FALLBACK_RE.finditer(code):
            if _is_credential_value(match.group("value")):
                found.append((match.group("name"), code.count("\n", 0, match.start()) + 1))
    unique: list[tuple[str, int]] = []
    for item in found:
        if item not in unique:
            unique.append(item)
    return unique[:MAX_REFS]


def _host_of(url: str) -> str:
    """*url*'s host as every HTTP client Curio sends through reads it
    (``egress_policy.url_host``), or "" for a URL with no host or no single
    reading."""
    from utk_curio.backend.app.common.egress_policy import url_host

    return url_host(url) or ""


def key_for(ctx: "GroundingContext", name: str, url: str) -> "SecretRef | None":
    """The saved key *name* when it may be sent to *url*, else None.

    The one rule of where a saved key goes: only to the origin it is saved
    for (:attr:`SecretRef.origin`, its host over https on the default port),
    *url*'s origin as every HTTP client Curio sends through reads it
    (``egress_policy.url_origin``). So it never goes over http or to another
    port of its host, a key saved for no host goes to none, a URL with no
    single reading takes none, and a name the run's saved keys do not list
    (``ctx.secrets``) is sent nowhere."""
    from utk_curio.backend.app.common.egress_policy import url_origin

    ref = (getattr(ctx, "secrets", None) or {}).get(name)
    if ref is None or ref.origin is None:
        return None
    return ref if url_origin(url) == ref.origin else None


def secret_for_host(ctx: "GroundingContext", url: str) -> "SecretRef | None":
    """The saved key bound to *url*'s origin, if any: the first of the run's
    saved keys that :func:`key_for` sends to *url*."""
    for name in getattr(ctx, "secrets", None) or {}:
        ref = key_for(ctx, name, url)
        if ref is not None:
            return ref
    return None


# --------------------------------------------------------------------------
# Context helpers (pure over texts the caller gathered)
# --------------------------------------------------------------------------


def path_literals(text: object) -> set[str]:
    """Path-shaped tokens in free text (the user's own messages)."""
    return _literals_of(text, "path")


def url_literals(text: object) -> set[str]:
    """The URLs free text writes, such as a node's goal."""
    return _literals_of(text, "url")


def _literals_of(text: object, kind: str) -> set[str]:
    """The tokens of free text that :func:`classify_literal` reads as *kind*."""
    if not isinstance(text, str) or not text:
        return set()
    out: set[str] = set()
    for token in _TOKEN_SPLIT_RE.split(text):
        candidate = token.strip().rstrip(_TRAILING_PUNCT)
        if candidate and classify_literal(candidate) == kind:
            out.add(candidate)
    return out


def user_paths(texts: list[str] | tuple[str, ...]) -> set[str]:
    """Every path the user typed — the one human-trusted source of a local path."""
    out: set[str] = set()
    for text in texts or ():
        out |= path_literals(text)
    return out


def whole_paths(texts: list[str] | tuple[str, ...]) -> set[str]:
    """Every path the user typed from the root or a drive, a folder's too, which
    has no file name to tell it by (:func:`classify_literal`)."""
    tokens = (token.rstrip(_TRAILING_PUNCT) for text in texts or () for token in _TOKEN_SPLIT_RE.split(str(text)))
    return {token for token in tokens if is_whole_path(token) and token.strip("/\\")}


# #411: a dataset id as free text writes it: letters and digits joined by dots,
# dashes or underscores, perhaps with an ``@<version>`` suffix.
_DATASET_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]*")
_VERSION_SUFFIX_RE = re.compile(r"@\d+$")


def bare_dataset_id(value: str) -> str:
    """*value*, a dataset id as a text writes it, without the punctuation
    that ends it or its ``@<version>``: the one form every reading of an id
    here compares, so ``x@1`` and ``x`` name one dataset, as a pick's renaming
    of the words that write it (:func:`renamed_dataset_ids`) reads them."""
    return _VERSION_SUFFIX_RE.sub("", value.rstrip("._-@"))


def named_dataset_ids(texts, catalog_ids) -> set[str]:
    """#411: the ids of *catalog_ids* that *texts* name. A whole token must be
    the id: a version suffix and trailing punctuation are ignored, and an id
    that only begins a longer one is not named by it."""
    by_bare: dict[str, set[str]] = {}
    for dataset_id in catalog_ids or {}:
        by_bare.setdefault(bare_dataset_id(str(dataset_id)), set()).add(str(dataset_id))
    named: set[str] = set()
    for text in texts or ():
        if not isinstance(text, str):
            continue
        for token in _DATASET_TOKEN_RE.findall(text):
            named |= by_bare.get(bare_dataset_id(token), set())
    return named


def _written_as_an_id(bare: str) -> bool:
    """Whether *bare*, a whole token, is written as a Data Catalog id Curio
    gives an account's own dataset (``constants.ACCOUNT_FOLDER_ORIGINS``: an
    import's ``imported.``, a saved output's ``computed.``) or a layer group
    (``constants.LAYER_GROUP_ID_PREFIXES``): one of those first segments, then
    a lowercase letter or a digit, as such an id goes on. A layer group's id
    holds a digit too, as the ids Curio gives an account's groups do (``x``
    and hex digits), so a host such as ``osm.org`` is no id."""
    for family in ACCOUNT_FOLDER_ORIGINS:
        after = bare[len(family):len(family) + 1] if bare.startswith(family) else ""
        if after.isdigit() or after.islower():
            return True
    for family in LAYER_GROUP_ID_PREFIXES:
        rest = bare[len(family):] if bare.startswith(family) else ""
        if rest[:1].isdigit() or (rest[:1].islower() and any(ch.isdigit() for ch in rest)):
            return True
    return False


def written_dataset_ids(texts) -> set[str]:
    """The words of *texts* written as a Data Catalog id Curio gives an
    account's own dataset or a layer group (:func:`_written_as_an_id`),
    whether any listing holds it or not: whole tokens, read as
    :func:`named_dataset_ids` reads one, its version suffix and trailing
    punctuation left out. A URL or a path a text holds is no such word, though
    its host or its file name may start the same way. The id a dataset Curio
    ships goes by is read only by :func:`named_dataset_ids`, against a
    listing, since the same words also write a portal's host."""
    written: set[str] = set()
    for text in texts or ():
        if not isinstance(text, str):
            continue
        for word in _TOKEN_SPLIT_RE.split(text):
            if classify_literal(word.strip().rstrip(_TRAILING_PUNCT)) in ("url", "path"):
                continue
            written |= {bare for bare in map(bare_dataset_id, _DATASET_TOKEN_RE.findall(word))
                        if _written_as_an_id(bare)}
    return written


def dataset_ids_named_by(node: dict | None, *, choices: bool = False) -> set[str]:
    """The Data Catalog ids a data-loading *node* names in its own words,
    whatever listing holds them: what its dataset widgets hold
    (``code_refs.dataset_widget_ids``) and the ids its goal writes as Curio
    gives them to an account's datasets and layer groups
    (:func:`written_dataset_ids`). The one reader of what a node names:
    ``grounding.datasets_named_by`` splits it by a listing, and the end of a
    loader's wait for another search reads it of the loader as it is now
    (``dataset_resolution.search_ended``).

    A widget an input picks for (``options.pickedBy``) names none of its
    choices: the node loads whichever of them its input picks, so none of
    them gives way to a pick on its card, and beside an id the node names
    itself none of them counts for #1673's rule, which reads them only for a
    node that names none itself (``grounding._what_it_loads``). They tie it
    all the same, since it loads one of them: with *choices*, they are read
    too, as what ties the node's rounds (``grounding._tie_to_what_it_names``),
    ends its wait for another search (``dataset_resolution.search_ended``)
    and marks a Solve's progress on it (``session._blocker_signature``)."""
    node = node if isinstance(node, dict) else {}
    if choices:
        return set(dataset_widget_ids(node)) | written_dataset_ids([str(node.get("goal") or "")])
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    widgets = metadata.get("widgets") if isinstance(metadata.get("widgets"), list) else []
    own = {**node, "metadata": {**metadata, "widgets": [
        widget for widget in widgets
        if not (isinstance(widget, dict) and isinstance(widget.get("options"), dict)
                and "pickedBy" in widget["options"])
    ]}}
    return set(dataset_widget_ids(own)) | written_dataset_ids([str(node.get("goal") or "")])


#: The words :data:`_TOKEN_SPLIT_RE` splits a text into.
_WORD_RE = re.compile(r"""[^\s"'`<>()\[\]{},;]+""")


def renamed_dataset_ids(text: str, gone, new) -> str:
    """*text* with each word it writes as one of the ids *gone*, read as
    :func:`written_dataset_ids` reads a word (a whole token, its version
    suffix and trailing punctuation left out; a URL or a path holds none),
    written as *new* instead: a pick names its dataset in the goal of the
    loader it is for (``dataset_resolution.name_the_pick``). *new* is one
    text for every such word, or a list of them, one for each word in turn
    (the last for any past them), as a goal that writes an id once for each
    widget that held it names each widget's own dataset in its place. An id
    of *gone* is read the same way (:func:`bare_dataset_id`), so ``x@1``
    renames the words ``x`` and ``x@1`` alike. The punctuation after such a
    word and every other word stay as they were, so an id that begins
    another, longer one renames only itself."""
    return _dataset_id_words(text, gone, new)[0]


def dataset_id_places(text: str, gone) -> int:
    """How many words of *text* :func:`renamed_dataset_ids` reads as one of
    the ids *gone*: the places where it writes them, read by the same walk."""
    return _dataset_id_words(text, gone, None)[1]


def _dataset_id_words(text: str, gone, new) -> tuple[str, int]:
    """``(text renamed, places)``: *text* with each word it writes as one of
    the ids *gone* written as *new* (:func:`renamed_dataset_ids`), and how
    many such words it writes; with *new* None, *text* as it is."""
    gone = {bare_dataset_id(str(dataset_id)) for dataset_id in gone or ()}
    if not gone or not isinstance(text, str):
        return text, 0
    places = [0]

    def _token(found: re.Match) -> str:
        token = found.group(0)
        if bare_dataset_id(token) not in gone:
            return token
        at = places[0]
        places[0] += 1
        if new is None:
            return token
        written = new if isinstance(new, str) else new[min(at, len(new) - 1)]
        return written + token[len(token.rstrip("._-@")):]

    def _word(found: re.Match) -> str:
        word = found.group(0)
        if classify_literal(word.strip().rstrip(_TRAILING_PUNCT)) in ("url", "path"):
            return word
        return _DATASET_TOKEN_RE.sub(_token, word)

    return _WORD_RE.sub(_word, text), places[0]


def confirmed_dataset_ids(confirmed: object) -> set[str]:
    """#411: the catalog datasets among the sources the user confirmed for a
    node (the shape ``dataset_resolution.confirmed_source`` returns)."""
    picks = confirmed.get("picks") if isinstance(confirmed, dict) else None
    return {
        str(pick["datasetId"]) for pick in picks or ()
        if isinstance(pick, dict) and pick.get("datasetId")
    }


def picks_listed(confirmed: object, ctx: GroundingContext | None) -> object:
    """*confirmed*, the source the user confirmed for a loader, in the shape
    :func:`confirmed_dataset_ids` reads, as its builder is handed it: with
    only the catalog picks the Data Catalog lists, as the gate's last read of
    the listing again gave it, the read it refuses code that leaves a pick
    out by (``GroundingContext.listed_now``, :func:`_picks_left_out`), else
    as *ctx* read it. With no such read yet, a pick *ctx*'s listing does not
    hold, such as a download that landed since, has the listing read again
    first, once, and kept in *ctx* as the gate keeps it
    (:func:`_read_catalog_for`). A pick the listing no longer holds, such as
    a dataset deleted since, is one no code can load. None when no pick is
    left; *confirmed* itself when it holds no catalog pick, or the listing
    could not be read."""
    picks = confirmed.get("picks") if isinstance(confirmed, dict) else None
    picked = confirmed_dataset_ids(confirmed)
    if ctx is None or not picked:
        return confirmed
    if ctx.listed_now is None:
        _read_catalog_for([], ctx, picked)
    if ctx.listed_now is None and not ctx.catalog_read:
        return confirmed
    listed = {bare_dataset_id(dataset_id)
              for dataset_id in (ctx.catalog_ids if ctx.listed_now is None else ctx.listed_now)}
    kept = [pick for pick in picks if not (isinstance(pick, dict) and pick.get("datasetId"))
            or bare_dataset_id(str(pick["datasetId"])) in listed]
    if len(kept) == len(picks):
        return confirmed
    return {**confirmed, "picks": kept} if kept else None


def synthetic_requested(texts: list[str] | tuple[str, ...], params: dict | None = None) -> bool:
    """True when the USER asked for made-up data in their own words: a
    marker or an ask of one of *texts* that its sentence does not say no to
    (:func:`_said_no_to`), and, for "sample data" or "example data", that
    names no file the user uploaded or imported (:func:`_brought_in`). A
    model's ``synthetic`` declaration counts for nothing: *params* is
    accepted so every caller passes the same shape, and is not read."""
    return any(_asks_for_made_up_data(text) for text in texts or () if isinstance(text, str))


def _asks_for_made_up_data(text: str) -> bool:
    """Whether *text* asks for made-up data somewhere (:func:`synthetic_requested`)."""
    lowered = text.lower()
    for marker in SYNTHETIC_MARKERS:
        for found in re.finditer(re.escape(marker), lowered):
            if _said_no_to(lowered, *found.span()):
                continue
            if marker in _OWN_FILE_MARKERS and _brought_in(lowered[:found.start()], lowered[found.end():]):
                continue
            return True
    for ask in SYNTHETIC_ASKS:
        for found in ask.finditer(lowered):
            # An ask's match may start with the punctuation that ends the
            # clause before it: the words before are read from its own.
            start = found.start() + len(found.group()) - len(found.group().lstrip(" \t\n.!?;:"))
            if not _said_no_to(lowered, start, found.end()):
                return True
    return False


def _words_said(text: str) -> list[str]:
    return [word.replace("’", "'") for word in _SAID_WORD_RE.findall(text)]


def _says_no(word: str) -> bool:
    return word in _NO_WORDS or word.endswith("n't")


def _said_no_to(text: str, start: int, end: int) -> bool:
    """Whether the sentence of the ask at *start* to *end* of *text*,
    lowercased, says no to it:

    - before it: a word of :data:`_NO_WORDS`, or one ending in "n't", among the
      last :data:`_NO_REACH` words of its clause, or a pair of
      :data:`_NO_PAIRS` there, or any such word since the last "and";
    - before the list it is in: "not estimated, made-up or synthetic". A no
      said of something else is followed by a word that starts over, or asks:
      "No real data exists yet, so use synthetic data" asks;
    - after it, of it: "synthetic data is not acceptable".

    Nor does a question of what is there ask: "Is this data synthetic?". One
    that can be read both ways is a no: rows made up for a person who asked for
    real ones are worse than a question."""
    before, ask = _SENTENCE_END_RE.split(text[:start])[-1], _words_said(text[start:end])
    near = _words_said(before.split(",")[-1])[-_NO_REACH:]
    if any(map(_says_no, near + ask)) or any(pair in _NO_PAIRS for pair in zip(near, near[1:])):
        return True
    *earlier, clause = map(_words_said, re.split(r",|\band\b", before))
    rest, *later = map(_words_said, _SENTENCE_END_RE.split(text[end:])[0].split(","))
    noes = [at for at, word in enumerate(clause) if _says_no(word)]
    if _STARTS_OVER.intersection(clause[noes[-1]:] if noes else clause + ask[:1]):
        return False
    after, asks, said_of_it = sum(later, rest), _ASKING.intersection(clause), _SAYS_OF_IT.intersection(rest)
    listed = bool({"or", "nor"}.intersection(clause + after))
    if noes or any(map(_says_no, sum(earlier, []))) and (listed or not (asks or said_of_it)):
        return True
    if asks or ask[0] in _ASKING:
        return False
    ends = _SENTENCE_END_RE.search(text, end)
    goes_on = not said_of_it and (listed or any(part and part[0] in _SAYS_OF_IT for part in later))
    said = after if goes_on else rest
    at = next((at for at, word in enumerate(said) if _says_no(word)), None)
    return bool(ends) and ends.group() == "?" or at is not None and not _OF_ANOTHER.intersection(said[:at]) and (
        said[at].endswith("n't") or bool(_SAYS_OF_IT.intersection(said[:at + 1])))


def _brought_in(before: str, after: str) -> bool:
    """Whether an upload or an import is said right around a marker, in its
    clause: among the two words before it or the three after it ("my
    uploaded sample data", "the example data I imported")."""
    said = (_SAID_WORD_RE.findall(_CLAUSE_END_RE.split(before)[-1])[-2:]
            + _SAID_WORD_RE.findall(_CLAUSE_END_RE.split(after)[0])[:3])
    return any(word in _BROUGHT_IN for word in said)


# A number as the user types it: a run of digits with its decimals, and a
# minus sign written right before it. A digit run inside a word ("J2") or
# after a decimal point is not one; "1,200" is read both ways, as 1 and 200
# and as 1200 (``_GROUPED_NUMBER_RE``).
_TYPED_NUMBER_RE = re.compile(r"(?<![\w.])(-?)(\d+(?:\.\d+)?)")
_GROUPED_NUMBER_RE = re.compile(r"(?<![\w.,])(-?)(\d{1,3}(?:,\d{3})+(?:\.\d+)?)")


def _number(value: object) -> Decimal | None:
    """*value* as a number compared by its value (60 and 60.0 are one), or
    None for anything else; ``True`` and ``False`` are no numbers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def typed_numbers(messages: tuple[str, ...] | list[str]) -> set[Decimal]:
    """Every number *messages*, the user's own, write, by its value."""
    numbers: set[Decimal] = set()
    for message in messages or ():
        if not isinstance(message, str):
            continue
        for pattern in (_TYPED_NUMBER_RE, _GROUPED_NUMBER_RE):
            for sign, digits in pattern.findall(message):
                try:
                    numbers.add(Decimal(sign + digits.replace(",", "")))
                except InvalidOperation:
                    continue
    return numbers


def _is_word_char(char: str) -> bool:
    return char.isalnum() or char == "_"


def typed_text(value: str, messages: tuple[str, ...] | list[str]) -> bool:
    """Whether one of *messages*, the user's own, writes *value* whole, as
    written: "J" in "J with 60", never in "Jay" or "jet"."""
    if not value:
        return False
    for message in messages or ():
        if not isinstance(message, str):
            continue
        start = message.find(value)
        while start >= 0:
            end = start + len(value)
            before = start == 0 or not (_is_word_char(message[start - 1]) and _is_word_char(value[0]))
            after = end == len(message) or not (_is_word_char(message[end]) and _is_word_char(value[-1]))
            if before and after:
                return True
            start = message.find(value, start + 1)
    return False


def inline_values(code: object) -> list[tuple[object, int]] | None:
    """The values Python node *code* writes in itself, in the code's order,
    each with its line: every string and number literal, a number with the
    sign written before it. ``True``, ``False``, ``None`` and empty strings
    are no values, and nor is a chip. None when the code does not parse."""
    if not isinstance(code, str) or not code.strip():
        return []
    parsed = _parse_python(_with_chips_resolved(code))
    if parsed is None:
        return None
    tree, offset = parsed
    signed: dict[int, object] = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd))
            and isinstance(node.operand, ast.Constant) and _number(node.operand.value) is not None
        ):
            value = node.operand.value
            signed[id(node.operand)] = -value if isinstance(node.op, ast.USub) else value
    found: list[tuple[int, int, object]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant):
            continue
        value = signed.get(id(node), node.value)
        if value is None or value is Ellipsis or isinstance(value, bool):
            continue
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        if isinstance(value, str) and (not value.strip() or UNRESOLVED_CHIP in value):
            continue
        found.append((max(1, node.lineno - offset), node.col_offset, value))
    found.sort(key=lambda item: (item[0], item[1]))
    return [(value, line) for line, _column, value in found]


def _shown_value(value: object, line: int | None = None) -> str:
    """A value as a refusal or a card names it: a string quoted, a number bare."""
    shown = repr(value) if isinstance(value, str) else str(value)
    return f"{shown} (line {line})" if line is not None else shown


def typed_values(ctx: "GroundingContext", engine: str | None = None) -> set[Decimal]:
    """The numbers a data-loading node's inline data may add as the user's
    own (:func:`added_values`): every number the user's own messages in this
    conversation write (:func:`typed_numbers`), in Python code; none where
    no conversation is read."""
    if (engine or "python") != "python" or not ctx.user_messages:
        return set()
    return typed_numbers(ctx.user_messages)


def added_values(code: object, engine: str | None, ctx: "GroundingContext") -> tuple[list, list]:
    """``(typed, made up)``: the values data-loading node *code* adds to those
    the node holds now (``ctx.current_content``, the user's own), each with
    its line, split by whether the user's own messages in this conversation
    (``ctx.user_messages``) write it. A number the node holds is its own as
    many times as the node holds it, so one of its values moved to a new row
    is added; any other value the node holds is its own wherever it is
    written, such as a column's name. Both are empty for code that is not
    Python or does not parse, and where no conversation is read."""
    if (engine or "python") != "python" or not ctx.user_messages:
        return [], []
    values = inline_values(code)
    if not values:
        return [], []
    held_numbers: Counter = Counter()
    held_texts: set[str] = set()
    for value, _line in inline_values(ctx.current_content) or []:
        number = _number(value)
        if number is not None:
            held_numbers[number] += 1
        else:
            held_texts.add(value if isinstance(value, str) else repr(value))
    numbers = typed_values(ctx, engine)
    typed: list[tuple[object, int]] = []
    made_up: list[tuple[object, int]] = []
    for value, line in values:
        number = _number(value)
        if number is not None:
            if held_numbers[number] > 0:
                held_numbers[number] -= 1
                continue
            given = number in numbers
        else:
            text = value if isinstance(value, str) else repr(value)
            if text in held_texts:
                continue
            held_texts.add(text)
            given = isinstance(value, str) and typed_text(value, ctx.user_messages)
        (typed if given else made_up).append((value, line))
    return typed, made_up


#: The modules whose calls make values up: random number generators and
#: fake-data libraries. Every call of one, and of a generator one makes (a
#: class, or ``numpy.random.default_rng``), writes values no source gives,
#: but making or seeding a generator, which draws none (:data:`_DRAWS_NONE`).
GENERATOR_MODULES: tuple[str, ...] = ("numpy.random", "random", "faker", "mimesis")
#: The functions that make a sample dataset up: scikit-learn's ``make_*``.
SAMPLE_MAKERS: tuple[str, ...] = ("sklearn.datasets.make_",)
#: What a generator does that draws no value.
_DRAWS_NONE = frozenset({"seed", "get_state", "set_state", "getstate", "setstate", "seed_instance", "seed_locale"})
#: The names node code reaches a module by without importing it: the sandbox
#: binds ``np`` and ``numpy`` (``sandbox/app/worker.py``), and a node sees
#: the modules the nodes before it imported (#158), so ``random`` is Python's.
_PRESET_MODULES = {"np": "numpy", "numpy": "numpy", "random": "random"}
_SHOWN_CALL_MAX_CHARS = 80


def _module_names(tree: ast.AST) -> dict[str, str]:
    """The dotted path each name of *tree*, node code, stands for when it
    names a module or what a module holds: what the code imports, and the
    names of :data:`_PRESET_MODULES` the code binds no other way."""
    imported: dict[str, str] = {}
    bound: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".", 1)[0]
                imported[alias.asname or top] = alias.name if alias.asname else top
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            for alias in node.names:
                if alias.name != "*":
                    imported[alias.asname or alias.name] = f"{node.module}.{alias.name}"
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
    names = {name: path for name, path in _PRESET_MODULES.items() if name not in bound}
    names.update(imported)
    return names


def _dotted(expr: ast.AST, names: dict[str, str]) -> str | None:
    """``numpy.random.normal`` for ``np.random.normal``: *expr*, a name or the
    attributes of one, on the path *names* gives that name, or None."""
    attrs: list[str] = []
    while isinstance(expr, ast.Attribute):
        attrs.append(expr.attr)
        expr = expr.value
    if not isinstance(expr, ast.Name) or expr.id not in names:
        return None
    return ".".join([names[expr.id], *reversed(attrs)])


def _of_a_generator_module(path: str) -> bool:
    return any(path == module or path.startswith(module + ".") for module in GENERATOR_MODULES)


def _makes_a_generator(path: str) -> bool:
    """Whether a call of *path*, a generator module's, makes a generator: a
    class (``Faker``, ``random.Random``, ``numpy.random.RandomState``) or
    ``numpy.random.default_rng``. It draws nothing itself."""
    last = path.rsplit(".", 1)[-1]
    return last == "default_rng" or last[:1].isupper()


def _made_up_calls(code: object) -> list[tuple[str, str, int]] | None:
    """``(key, shown, line)`` for each call Python *code* makes values up
    with, in the code's order: a call of a module of
    :data:`GENERATOR_MODULES`, or of a generator one makes, that draws values,
    and a sample maker of :data:`SAMPLE_MAKERS`. *key* is the call as its
    module names it, *shown* as the code writes it. None when the code does
    not parse."""
    if not isinstance(code, str) or not code.strip():
        return []
    parsed = _parse_python(_with_chips_resolved(code))
    if parsed is None:
        return None
    tree, offset = parsed
    names = _module_names(tree)

    def _generator_made_by(expr: ast.AST) -> str | None:
        """The path of the call that makes the generator *expr* is, when the
        code makes one: ``np.random.default_rng(0)``, or a name it binds to
        such a call (``rng``, :data:`makers`)."""
        if isinstance(expr, ast.Name):
            return makers.get(expr.id)
        if isinstance(expr, ast.Call):
            path = _dotted(expr.func, names)
            if path is not None and _of_a_generator_module(path) and _makes_a_generator(path):
                return path
        return None

    makers: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            made = _generator_made_by(node.value)
            for target in node.targets:
                if made is not None and isinstance(target, ast.Name):
                    makers[target.id] = made
    found: list[tuple[int, int, str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        key = None
        path = _dotted(node.func, names)
        if path is not None:
            if (
                _of_a_generator_module(path) and not _makes_a_generator(path)
                and path.rsplit(".", 1)[-1] not in _DRAWS_NONE
            ) or path.startswith(SAMPLE_MAKERS):
                key = path
        elif isinstance(node.func, ast.Attribute) and node.func.attr not in _DRAWS_NONE:
            # A call of a generator the code makes: ``rng.normal(...)``,
            # ``np.random.default_rng(0).integers(...)``, ``fake.unique.name()``.
            attrs: list[str] = []
            owner: ast.AST = node.func
            while isinstance(owner, ast.Attribute):
                attrs.append(owner.attr)
                owner = owner.value
            made = _generator_made_by(owner)
            if made is not None:
                key = f"{made}()." + ".".join(reversed(attrs))
        if key is not None:
            shown = ast.unparse(node.func)
            if len(shown) > _SHOWN_CALL_MAX_CHARS:
                shown = shown[:_SHOWN_CALL_MAX_CHARS - 3] + "..."
            found.append((max(1, node.lineno - offset), node.col_offset, key, shown))
    found.sort(key=lambda item: (item[0], item[1]))
    return [(key, shown, line) for line, _column, key, shown in found]


def generated_calls(code: object, engine: str | None, ctx: "GroundingContext") -> list[tuple[str, int]]:
    """``(call, line)`` for each call data-loading node *code* makes values up
    with (:func:`_made_up_calls`: a draw from a random number generator, a
    fake-data library, a sample-dataset maker) that it adds to those the node
    holds now (``ctx.current_content``, the user's own), as the code writes
    it. A call the node holds is its own as many times as the node holds it.
    What the code computes from what it loads is no such call: a derived
    column, a join, a filter, an aggregation, ``DataFrame.sample``. Empty for
    code that is not Python or does not parse."""
    if (engine or "python") != "python":
        return []
    calls = _made_up_calls(code)
    if not calls:
        return []
    held = Counter(key for key, _shown, _line in _made_up_calls(ctx.current_content) or [])
    added: list[tuple[str, int]] = []
    for key, shown, line in calls:
        if held[key] > 0:
            held[key] -= 1
            continue
        added.append((shown, line))
    return added


def loads_dataset(node_type: object, templates: dict | None = None) -> bool:
    """Whether a node of *node_type* loads a dataset: its template declares
    ``loadsDataset``, in the project's roster snapshot *templates* or in the
    package catalog (``packages.template_flags``). Such a node is grounded on
    a real source, and Solve finds it one before writing its code."""
    from utk_curio.backend.app.packages import service as packages_services

    return "loadsDataset" in packages_services.template_flags(node_type, templates)


def code_engine(template: dict | None) -> str | None:
    """The engine a node of *template*, a roster row, runs its code in: the
    template's ``engine`` when its nodes hold code (``contentKind`` ``code``,
    which ``hasCode`` declares and ``editor: code`` implies), else None. A
    Vega-Lite or Autark template names ``python``, and its nodes hold a
    document, not code. A code template that names no engine is read in the
    language a run of its nodes runs (``workflow_spec.legacy_engine``, by its
    id), never Python for want of a name."""
    if not isinstance(template, dict) or template.get("contentKind") != "code":
        return None
    return str(template.get("engine") or workflow_spec.legacy_engine(template.get("id")))


# --------------------------------------------------------------------------
# The verdict
# --------------------------------------------------------------------------


def _norm_path(value: str) -> str:
    return os.path.normpath(value.strip())


def _norm_url(value: str) -> str:
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return value.strip()
    path = parts.path.rstrip("/") or ""
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


def _catalog_match(literal: str, ctx: GroundingContext) -> CatalogRef | None:
    wanted = _norm_path(literal)
    for path, ref in ctx.catalog_paths.items():
        if _norm_path(path) == wanted:
            return ref
    return None


def _user_match(literal: str, ctx: GroundingContext) -> bool:
    wanted = _norm_path(literal)
    return any(_norm_path(p) == wanted for p in ctx.user_paths | ctx.user_folders)


def _dataflow_match(literal: str, ctx: GroundingContext) -> bool:
    """Whether a node of the dataflow already reads the path *literal*."""
    wanted = _norm_path(literal)
    return ctx.dataflow_paths is not None and any(_norm_path(p) == wanted for p in ctx.dataflow_paths())


def _held_match(ref: SourceRef, ctx: GroundingContext) -> bool:
    """Whether the node's own code names the path of *ref* in a
    :data:`PATH_CALL` now, its widgets' values written in: the folder a person
    gave its widget stays the node's when an agent changes its code."""
    return ref.call == PATH_CALL and any(
        call.name == PATH_CALL and call.item == ref.literal
        for call in function_calls(ctx.current_content, "python", chips=ctx.chips)
    )


def _dataflow_refusal(literal: str, ctx: GroundingContext, where: str) -> str | None:
    """Why the path *literal*, which only the dataflow grounds, is no source
    of the node, read at *where*, or None: a run of this Solve found no file
    there, or the node is a loader whose source is known
    (``GroundingContext.tied``), which a file nobody gave it is not. Where
    the user asked for datasets by id, their own check judges the read too
    (:func:`_unrequested_catalog_reads`)."""
    if _norm_path(literal) in ctx.missing_paths:
        return agent_text.message("grounding.local-file-missing", where=where)
    if ctx.tied is not None:
        return agent_text.message("grounding.file-not-tied-to-the-loader", where=where)
    return None


def usable_dataflow_paths(ctx: GroundingContext) -> list[str]:
    """The paths the dataflow's nodes read that the node may read too, in
    order (:func:`_dataflow_refusal`)."""
    paths = ctx.dataflow_paths() if ctx.dataflow_paths is not None else ()
    return sorted(path for path in paths if _dataflow_refusal(path, ctx, path) is None)


def found_no_file(verdict: GroundingVerdict, failure: object, ctx: GroundingContext) -> bool:
    """Whether *failure*, the traceback of a run of the code *verdict*
    judged, says that a file is not there whose path only the dataflow
    grounded (``failure_text.missing_path``). The path then grounds nothing
    for the rest of the Solve (``ctx.missing_paths``)."""
    missing = failure_text.missing_path(failure, [ref.literal for ref in verdict.refs if ref.kind == "path"])
    if missing is None or not any(
        ref["kind"] == DATAFLOW_PATH and ref["value"] == missing for ref in (verdict.source or {}).get("refs") or ()
    ):
        return False
    ctx.missing_paths.add(_norm_path(missing))
    return True


def _verified_match(literal: str, ctx: GroundingContext) -> dict | None:
    wanted = _norm_url(literal)
    for url, evidence in ctx.verified_urls.items():
        if _norm_url(url) == wanted and (evidence or {}).get("status") == "verified":
            return evidence
    return None


def _http_status(evidence: dict | None) -> int | None:
    status = (evidence or {}).get("httpStatus")
    return status if isinstance(status, int) else None


def _not_tied(catalog: CatalogRef, ctx: GroundingContext) -> bool:
    """Whether *catalog*, a dataset of the Data Catalog listing, is one the
    node may not load because nothing ties it to the node
    (``GroundingContext.tied``). Datasets the user asked for by id are held
    by their own check, which names them (:func:`_unrequested_catalog_reads`)."""
    return ctx.tied is not None and not ctx.requested_dataset_ids and not ctx.tied(catalog)


def _not_tied_message(read_at: str, catalog: CatalogRef, ctx: GroundingContext) -> str:
    """Why the loader may not load *catalog*, read at *read_at* (:func:`_not_tied`):
    it is not the source the user picked for the loader (``ctx.picked``), it
    is none of the datasets the loader names (``ctx.named``), or the loader's
    Dataset Finder found nothing to pick and nothing ties it."""
    if ctx.picked:
        return agent_text.message(
            "grounding.not-tied-to-the-picked-loader", read_at=read_at, dataset=repr(catalog.dataset_id),
            title=labels.fit(catalog.title, _TITLE_MAX_CHARS),
        )
    if ctx.named:
        return agent_text.message(
            "grounding.not-tied-to-the-named-loader", read_at=read_at, dataset=repr(catalog.dataset_id),
            title=labels.fit(catalog.title, _TITLE_MAX_CHARS), named=", ".join(repr(d) for d in sorted(ctx.named)),
        )
    return agent_text.message(
        "grounding.not-tied-to-the-loader", read_at=read_at, dataset=repr(catalog.dataset_id),
        title=labels.fit(catalog.title, _TITLE_MAX_CHARS),
    )


def _unrequested_catalog_reads(catalog_reads: list[tuple[str, str | None]], ctx: GroundingContext) -> list[str]:
    """#411: the user asked for particular catalog datasets. Code that reads
    catalog data, or a file only the dataflow grounds (a read that names no
    dataset), but none of those put another source in their place, so each
    read is refused with both named. A requested dataset read beside another
    one (a boundary to clip by) stays grounded."""
    requested = ctx.requested_dataset_ids or set()
    if not requested or not catalog_reads or any(d in requested for _, d in catalog_reads):
        return []
    asked = ", ".join(repr(d) for d in sorted(requested))
    return [
        agent_text.message("grounding.unrequested-file", read_at=read_at, asked=asked) if dataset_id is None else
        agent_text.message("grounding.unrequested-dataset", read_at=read_at, dataset=repr(dataset_id), asked=asked)
        for read_at, dataset_id in catalog_reads
    ]


#: What :func:`_read_catalog_for` gives when it did not read the Data Catalog
#: again: :func:`_picks_left_out` then reads it, so one check reads it at most once.
_NOT_READ = object()


def _picks_left_out(
    refs: list[SourceRef], calls: list[FunctionCall], ctx: GroundingContext, read_again: object = _NOT_READ,
) -> list[str]:
    """The refusal of a loader's code that leaves out a dataset the user
    picked for it (``GroundingContext.picked_dataset_ids``), naming each pick
    no read of the code names: by its id, a chip's as the run resolves it
    among them, or by its file's path in the listing, each read bare
    (:func:`bare_dataset_id`). No source is missing, so the refusal is the
    code's own (:func:`failure_kind`). A read whose chip the gate could not
    resolve may load any pick, so code that holds one is not judged, as #411's
    check does not judge it. The code is held to the picks the Data Catalog
    lists: before it is refused, *ctx* reads the listing again
    (:func:`_read_again`), unless this check read it already (*read_again*,
    :func:`_read_catalog_for`), and a pick that read does not list, such as a
    dataset deleted since, is one no code can load; with no read again, or
    one that fails, *ctx*'s listing judges. Empty for code that loads every
    pick."""
    listed = {bare_dataset_id(dataset_id) for dataset_id in ctx.catalog_ids}
    picked = {
        bare_dataset_id(dataset_id): dataset_id for dataset_id in sorted(ctx.picked_dataset_ids)
        if bare_dataset_id(dataset_id) in listed
    }
    if not picked or any(call.kind in DATA_CATALOG_KINDS and call.unresolved for call in calls):
        return []
    read: set[str] = set()
    for ref in refs:
        if ref.kind == "catalog-id":
            read.add(bare_dataset_id(ref.literal))
        elif ref.kind == "path" and not ref.partial:
            catalog = _catalog_match(ref.literal, ctx)
            if catalog is not None:
                read.add(bare_dataset_id(catalog.dataset_id))
    left = [dataset_id for bare, dataset_id in picked.items() if bare not in read]
    if not left:
        return []
    now = _read_again(ctx) if read_again is _NOT_READ else read_again
    if now is not None:
        listed_now = {bare_dataset_id(dataset_id) for dataset_id in now[1]}
        left = [dataset_id for dataset_id in left if bare_dataset_id(dataset_id) in listed_now]
    if not left:
        return []
    return [agent_text.message("grounding.picks-left-out", left=", ".join(repr(d) for d in left))]


def _files_of_the_loaded(refs: list[SourceRef], ctx: GroundingContext) -> set[str]:
    """The names of the files of each dataset of several files *refs* load by
    its id, which ``part`` of ``curio_load_data`` takes."""
    from utk_curio.backend.app.datasets.domain.catalog_item import bundle_files

    loaded = [ctx.catalog_ids.get(ref.literal) for ref in refs if ref.kind == "catalog-id"]
    return {file["name"] for catalog in loaded if catalog is not None
            for file in bundle_files({"format": catalog.format, "path": catalog.path})[1]}


def _judge_refs(
    refs: list[SourceRef], ctx: GroundingContext, functions: dict,
) -> tuple[list[str], list[dict], list[tuple[str, str | None]]]:
    """``(violations, source refs, catalog reads)`` for the scan's literals:
    a Data Catalog id must be one of this project's, of the kind the call's
    argument names on the functions page; a path must be user-, dataflow- or
    catalog-known, or name a file of a dataset the code loads by its id
    (:func:`_files_of_the_loaded`); a URL must be verified (session evidence
    or a probe now)."""
    files = _files_of_the_loaded(refs, ctx) if any(ref.kind == "path" for ref in refs) else set()
    violations: list[str] = []
    source_refs: list[dict] = []
    # #411: (where, dataset id), None for a file only the dataflow grounds.
    catalog_reads: list[tuple[str, str | None]] = []
    for ref in refs:
        where = f"{ref.literal!r} (line {ref.line})"
        if ref.kind == "catalog-id":
            catalog = ctx.catalog_ids.get(ref.literal)
            if catalog is None:
                kind = catalog_kind(functions[ref.call]) if ref.call in functions else "dataset"
                violations.append(
                    agent_text.message(
                        "grounding.not-in-catalog", call=ref.call, literal=repr(ref.literal), line=ref.line, kind=kind,
                    )
                )
            elif _not_tied(catalog, ctx):
                violations.append(_not_tied_message(f"{ref.call}({ref.literal!r}) (line {ref.line})", catalog, ctx))
            else:
                catalog_reads.append((f"{ref.call}({ref.literal!r}) (line {ref.line})", catalog.dataset_id))
                source_refs.append({
                    "kind": "catalog",
                    "value": f'{ref.call}("{ref.literal}")',
                    "datasetId": catalog.dataset_id,
                    "title": labels.fit(catalog.title, _TITLE_MAX_CHARS),
                    "format": catalog.format,
                })
            continue
        if ref.kind == "path":
            if ref.partial:
                violations.append(
                    agent_text.message("grounding.path-from-prefix", where=where)
                )
                continue
            if ref.literal in files and not ref.piece:
                continue
            catalog = _catalog_match(ref.literal, ctx)
            if catalog is not None and _not_tied(catalog, ctx) and not _user_match(ref.literal, ctx):
                violations.append(_not_tied_message(where, catalog, ctx))
            elif catalog is not None:
                if not _user_match(ref.literal, ctx):  # a path the user typed is theirs to load
                    catalog_reads.append((where, catalog.dataset_id))
                source_refs.append({
                    "kind": "catalog",
                    "value": ref.literal[:_VALUE_MAX_CHARS],
                    "datasetId": catalog.dataset_id,
                    "title": labels.fit(catalog.title, _TITLE_MAX_CHARS),
                    "format": catalog.format,
                })
            elif _user_match(ref.literal, ctx):
                source_refs.append({"kind": "user-path", "value": ref.literal[:_VALUE_MAX_CHARS]})
            elif not ref.piece and (_dataflow_match(ref.literal, ctx) or _held_match(ref, ctx)):
                refusal = _dataflow_refusal(ref.literal, ctx, where)
                if refusal is not None:
                    violations.append(refusal)
                    continue
                catalog_reads.append((where, None))
                source_refs.append({"kind": DATAFLOW_PATH, "value": ref.literal[:_VALUE_MAX_CHARS]})
            elif ctx.dataflow_paths is None:  # whether a node reads it was not asked
                violations.append(agent_text.message("grounding.local-file-unseen", where=where))
            else:
                violations.append(agent_text.message("grounding.local-file-no-node-reads", where=where))
            continue
        # URL
        evidence = _verified_match(ref.literal, ctx)
        if evidence is None:
            if ctx.probe is None:
                violations.append(
                    agent_text.message("grounding.url-unverified-no-probe", where=where)
                )
                continue
            try:
                evidence = ctx.probe(ref.literal) or {}
            except Exception as exc:  # a broken prober is a refusal, never a claim
                evidence = {"status": "unreachable", "detail": str(exc)[:200]}
        status = evidence.get("status")
        http_status = _http_status(evidence)
        if status == "verified":
            source_refs.append({
                "kind": "external",
                "value": ref.literal[:_VALUE_MAX_CHARS],
                "verification": evidence,
            })
        elif http_status in (401, 403):
            gated = {
                "kind": "external",
                "value": ref.literal[:_VALUE_MAX_CHARS],
                "verification": evidence,
                "requirement": "credential-gated",
            }
            saved = secret_for_host(ctx, ref.literal)
            if saved is not None:
                gated["hint"] = (
                    f"a connection key {saved.name!r} is saved for this host: use "
                    f"{saved.use_line}"
                )
            source_refs.append(gated)
        else:
            detail = evidence.get("detail") or ""
            if http_status == 400:
                why = agent_text.message("grounding.url-400")
            elif http_status is not None:
                why = agent_text.message("grounding.url-answered", status=http_status)
            elif status == "refused":
                why = agent_text.message("grounding.egress-refused-detail", detail=detail) if detail else agent_text.message("grounding.egress-refused")
            elif status == "unverified":
                why = detail or agent_text.message("grounding.url-unchecked")
            else:
                why = detail or "unreachable"
            violations.append(agent_text.message("grounding.url-unverified", where=where, why=why))
    return violations, source_refs, catalog_reads


def _listed(names, none: str, limit: int = 8) -> str:
    """``a, b`` for *names*, sorted, at most *limit* of them, else *none*."""
    names = sorted(names)
    if not names:
        return none
    more = " " + agent_text.message("grounding.list-more", count=len(names) - limit) if len(names) > limit else ""
    return ", ".join(names[:limit]) + more


def _holds_model(models: dict[str, tuple[int, ...]], model_id: str) -> bool:
    """Whether *models* holds the model *model_id* names, ``<id>`` or
    ``<id>@<major>``, as a node's ``curio_load_model`` finds it
    (``packages.find_model_package``)."""
    wanted, at, major = model_id.partition("@")
    majors = models.get(wanted)
    if majors is None:
        return False
    return not at or (major.isdigit() and int(major) in majors)


def _engine_refusals(calls: list[FunctionCall], engine: str, functions: dict) -> list[str]:
    """One refusal per function *calls* call that code in *engine* lacks: a
    function of the page's another engine has, or a ``curio_`` name the page
    does not give. Each names the functions *engine* code has, from the page."""
    has = _listed([name for name, function in functions.items() if engine in function.engines], "none")
    refusals: dict[str, str] = {}
    for call in calls:
        if call.name in refusals or (call.known and engine in functions[call.name].engines):
            continue
        if not call.known:
            refusals[call.name] = agent_text.message(
                "grounding.unknown-function", name=call.name, line=call.line, engine=engine, has=has,
            )
            continue
        refusals[call.name] = agent_text.message(
            "grounding.function-not-in-engine", name=call.name, line=call.line, engine=engine,
            engines=' and '.join(functions[call.name].engines), has=has,
        )
    return list(refusals.values())


def _item_refusal(call: FunctionCall, ctx: GroundingContext, functions: dict) -> str | None:
    """Why the catalog item *call* names is not one to read: computed, a
    model the account has not added or a key it has not saved. A Data
    Catalog id is judged with the scan's literals (:func:`_judge_refs`)."""
    argument = functions[call.name].arguments[0]
    if call.computed:
        return agent_text.message(
            "grounding.item-computed", call=call.name, line=call.line, argument=argument.name,
            reads=argument.text.rstrip("."),
        )
    if call.item is None or call.kind in DATA_CATALOG_KINDS:
        return None
    if call.kind == "model" and ctx.models is not None and not _holds_model(ctx.models, call.item):
        listed = _listed(ctx.models, agent_text.message("grounding.model-none-added"))
        return agent_text.message(
            "grounding.model-unknown", call=call.name, item=repr(call.item), line=call.line,
            models=agent_text.message("grounding.model-added", names=listed) if ctx.models else listed,
        )
    if call.kind == "key" and call.item not in (ctx.secrets or {}):
        listed = _listed(ctx.secrets or {}, agent_text.message("grounding.secret-none-saved"))
        return agent_text.message(
            "grounding.secret-unknown", call=call.name, item=repr(call.item), line=call.line,
            saved=agent_text.message("grounding.secret-saved", names=listed) if ctx.secrets else listed,
        )
    return None


def _judge_calls(
    calls: list[FunctionCall], ctx: GroundingContext, functions: dict,
) -> tuple[list[str], list[str], list[dict]]:
    """``(the code's own violations, the keys' violations, source refs)`` for
    *calls* (:func:`function_calls`): each a function of the page, in code of
    an engine that has it, and the catalog item each names one the account
    has, written as a string. dev/116: a saved connection key is a grounded
    ref; an unknown one is refused with the saved names listed (DEC-067)."""
    code_violations: list[str] = []
    key_violations: list[str] = []
    if ctx.code_engine is not None:
        code_violations += _engine_refusals(calls, ctx.code_engine, functions)
        calls = [call for call in calls if call.known and ctx.code_engine in functions[call.name].engines]
    source_refs: list[dict] = []
    judged: set[tuple[str, str]] = set()
    for call in calls:
        if not call.known or call.kind is None or (call.item is not None and (call.name, call.item) in judged):
            continue
        if call.item is not None:
            judged.add((call.name, call.item))
        refusal = _item_refusal(call, ctx, functions)
        if refusal is not None:
            (key_violations if call.kind == "key" and not call.computed else code_violations).append(refusal)
        elif call.kind == "key" and call.item and all(ref["name"] != call.item for ref in source_refs):
            saved = ctx.secrets[call.item]
            source_refs.append({
                "kind": "secret",
                "value": f'{call.name}("{call.item}")',
                "name": call.item,
                "host": saved.host,
                "delivery": saved.delivery,
            })
    return code_violations, key_violations, source_refs


def _import_refusals(code: object, ctx: GroundingContext) -> list[str]:
    """One refusal per module a package ships that *code* imports and that a
    run does not hand this node: the nodes that import it are named, and a
    module only the catalog's copy of a package the account has ships names
    that copy's version (``module_index``'s ``another_version``)."""
    if ctx.code_engine != "python" or ctx.reachable_modules is None or not ctx.package_modules:
        return []
    refusals: list[str] = []
    for name, line in python_imports(code):
        home = ctx.package_modules.get(name)
        if home is None or name in ctx.reachable_modules or _is_a_library(name):
            continue
        nodes = _listed([f"{t['label']} ({t['id']})" for t in home.get("templates") or []], "none", limit=4)
        if home.get("added"):
            refusals.append(
                agent_text.message(
                    "grounding.import-not-reachable", name=name, line=line, package=home['package'], nodes=nodes,
                )
            )
        elif home.get("another_version"):
            refusals.append(
                agent_text.message(
                    "grounding.import-package-version", name=name, line=line, package=home['package'],
                    version=home.get('version'), nodes=nodes,
                )
            )
        else:
            refusals.append(
                agent_text.message(
                    "grounding.import-package-not-added", name=name, line=line, package=home['package'], nodes=nodes,
                )
            )
    return refusals


def _read_catalog_for(refs: list[SourceRef], ctx: GroundingContext, picked: object = None) -> object:
    """When *refs* name a Data Catalog id *ctx* does not hold, or the user
    picked for the loader a dataset it does not hold (*picked*, else
    ``picked_dataset_ids``, read bare), and *ctx* can read its catalog again
    (``read_catalog``), *ctx* also holds what the catalog lists now: a
    dataset added since it was read, by the Dataset Finder's Apply, an
    install or a download that landed between two of a Solve's nodes, is
    judged as one it held. A read that
    fails leaves *ctx* as it was. Gives what it read again
    (:func:`_read_again`, None for a read that fails), or :data:`_NOT_READ`."""
    if ctx.read_catalog is None:
        return _NOT_READ
    held = {bare_dataset_id(dataset_id) for dataset_id in ctx.catalog_ids}
    if all(ref.literal in ctx.catalog_ids for ref in refs if ref.kind == "catalog-id") and all(
        bare_dataset_id(dataset_id) in held
        for dataset_id in (ctx.picked_dataset_ids if picked is None else picked)
    ):
        return _NOT_READ
    read = _read_again(ctx)
    if read is None:
        return None
    by_path, by_id = read
    ctx.catalog_paths = {**ctx.catalog_paths, **by_path}
    ctx.catalog_ids = {**ctx.catalog_ids, **by_id}
    return read


def _read_again(ctx: GroundingContext) -> tuple[dict, dict] | None:
    """What the Data Catalog lists now, ``(by path, by id)``, as *ctx*'s
    reader of it reads it again (``read_catalog``), its ids kept as *ctx*'s
    ``listed_now``; None with no reader, or a read that fails, which leaves
    the catalog read before to judge."""
    if ctx.read_catalog is None:
        return None
    try:
        read = ctx.read_catalog()
    except Exception:  # noqa: BLE001 - the catalog read before still judges
        return None
    if not read:
        return None
    ctx.listed_now = frozenset(read[1])
    return read


def check_grounding(code: object, engine: str | None, ctx: GroundingContext) -> GroundingVerdict:
    """The gate. Every path ref must be user-, dataflow- or catalog-known; every URL ref
    must be verified (session evidence or a probe now); every catalog item a
    call of the functions page names must be the account's, every such call
    in an engine that has it, and every module a package ships one the node
    gets; a data-loading node with no refs needs the synthetic request, or
    adds values the user typed (:func:`added_values`) and no other; and a
    data-loading node's code adds no call that makes values up
    (:func:`generated_calls`) unless the user asked for synthetic data, which
    then labels them; and a loader's code loads every dataset the user picked
    for it (:func:`_picks_left_out`). A node that nothing grounds keeps its one refusal, no
    grounded source. Deterministic, model-free. *engine* is the language the
    content is read in; ``ctx.code_engine`` the one its code runs in, when it
    is code."""
    functions = page_functions()
    calls = function_calls(code, engine, functions, ctx.chips)
    refs = scan_sources(code, engine)
    # A Data Catalog id a chip names, resolved as the run resolves it, is
    # judged as one the code writes, and so is a PATH_CALL's path; the scan
    # reads the code's own literals.
    written = {(ref.call, ref.literal) for ref in refs if ref.kind == "catalog-id" or ref.call == PATH_CALL}
    for call in calls:
        if call.kind in DATA_CATALOG_KINDS and call.item and (call.name, call.item) not in written:
            written.add((call.name, call.item))
            refs.append(SourceRef(_kind_of_item(call.name, call.item), call.item, call.line, call=call.name))
    read_again = _read_catalog_for(refs, ctx)
    violations, source_refs, catalog_reads = _judge_refs(refs, ctx, functions)
    violations.extend(_unrequested_catalog_reads(catalog_reads, ctx))  # #411
    code_violations, key_violations, key_refs = _judge_calls(calls, ctx, functions)
    code_violations += _picks_left_out(refs, calls, ctx, read_again)
    violations += code_violations + key_violations
    source_refs += key_refs
    # A pasted key never executes, never reaches the journal, never lands in a
    # proposal: the literal is refused and the saved-key route is named.
    for name, line in credential_literals(code, engine):
        violations.append(
            agent_text.message("grounding.credential-literal", name=name, line=line)
        )
    import_violations = _import_refusals(code, ctx)
    violations += import_violations
    code_violations += import_violations
    # A chip the gate could not resolve may name the dataset the node loads.
    unjudged_read = any(call.kind in DATA_CATALOG_KINDS and call.unresolved for call in calls)
    # The calls a data-loading node's code makes values up with, beyond those
    # the node holds: values no source gives, beside a source or not.
    generated = generated_calls(code, engine, ctx) if ctx.is_data_loading else []
    made_up_calls = agent_text.message(
        "grounding.values-generated",
        calls=_listed([f"{shown} (line {line})" for shown, line in generated], "none"),
    ) if generated else None
    if not refs and not unjudged_read and ctx.is_data_loading:
        typed, made_up = ([], []) if ctx.synthetic_requested else added_values(code, engine, ctx)
        if ctx.synthetic_requested:
            source_refs.append({"kind": "synthetic"})
        elif typed and not made_up and not generated:
            # The values the code adds are the user's own, typed in this
            # conversation, beside those the node already held.
            source_refs.append({
                "kind": "user-values",
                "value": ", ".join(_shown_value(value) for value, _line in typed)[:_VALUE_MAX_CHARS],
            })
        else:
            # The values named first: a delegate's refusal is cut short.
            if made_up:
                violations.append(agent_text.message(
                    "grounding.values-not-typed",
                    values=_listed([_shown_value(value, line) for value, line in made_up], "none"),
                ))
            if typed and made_up_calls:
                # Beside values the user typed, the calls that make the rest
                # up; a node nothing grounds keeps its one refusal below.
                violations.append(made_up_calls)
            violations.append(
                agent_text.message("grounding.no-source")
            )
    elif generated and ctx.synthetic_requested:
        # Beside a source, the values the user asked to have made up, labeled.
        source_refs.append({
            "kind": "synthetic",
            "value": ", ".join(dict.fromkeys(shown for shown, _line in generated))[:_VALUE_MAX_CHARS],
        })
    elif made_up_calls:
        violations.append(made_up_calls)
    verdict = GroundingVerdict(ok=not violations, violations=violations, refs=refs, code_violations=code_violations)
    if verdict.ok and source_refs:
        verdict.source = source_payload(source_refs)
    return verdict


def failure_kind(verdict: GroundingVerdict) -> str:
    """The kind a Solve round refused by *verdict* fails with:
    :data:`CODE_KIND` when every violation is the code's own, which only a
    change of code mends, else :data:`SOURCE_KIND`, which the node's Dataset
    Finder can help with."""
    if verdict.code_violations and len(verdict.code_violations) == len(verdict.violations):
        return CODE_KIND
    return SOURCE_KIND


def source_payload(refs: list[dict]) -> dict:
    """The bounded proposal ``source`` payload — plain data for the card."""
    kinds = {r.get("kind") for r in refs}
    kind = next(iter(kinds)) if len(kinds) == 1 else "mixed"
    named: list[str] = []
    for ref in refs[:2]:
        named.append(_ref_label(ref))
    if len(refs) > 2:
        named.append(f"…and {len(refs) - 2} more")
    return {
        "kind": kind,
        "label": labels.fit(" · ".join(named), _LABEL_MAX_CHARS),
        "refs": refs[:MAX_REFS],
    }


def _ref_label(ref: dict) -> str:
    kind = ref.get("kind")
    if kind == "catalog":
        fmt = f" ({ref['format']})" if ref.get("format") else ""
        return f"Data Catalog · {ref.get('title') or ref.get('datasetId')}{fmt}"
    if kind == "external":
        status = (ref.get("verification") or {}).get("status", "unverified")
        gate = " · credential-gated" if ref.get("requirement") else ""
        return f"External · {ref.get('value')} · {status}{gate}"
    if kind == "user-path":
        return f"User-provided path · {ref.get('value')}"
    if kind == DATAFLOW_PATH:
        return f"Path in the dataflow · {ref.get('value')}"
    if kind == "user-values":
        return f"User-provided values · {ref.get('value')}"
    if kind == "secret":
        return f"Connection key · {ref.get('name')} · {ref.get('host')}"
    if kind == "synthetic":
        if ref.get("value"):
            # Beside another source: the calls that made values up, as asked.
            return f"Synthetic · {ref.get('value')}"
        return "Synthetic · generated in the node, no external source"
    return str(kind)


def refusal_text(verdict: GroundingVerdict, ctx: GroundingContext) -> str:
    """The model-correctable refusal (DEC-067): every violating literal, why,
    and only the routes this run can actually take. A refusal of the code's
    own calls and imports alone (:func:`failure_kind`) names no source route:
    each violation says what to change in the code."""
    if failure_kind(verdict) == CODE_KIND:
        count = len(verdict.violations)
        return " ".join([
            agent_text.message("grounding.code-refused", count=count, s='s' if count != 1 else ''),
            *(f"({i}) {violation}" for i, violation in enumerate(verdict.violations, 1)),
            agent_text.message("grounding.code-change"),
        ])
    lines = [
        agent_text.message(
            "grounding.refused", count=len(verdict.violations), s='s' if len(verdict.violations) != 1 else '',
        )
    ]
    for i, violation in enumerate(verdict.violations, 1):
        lines.append(f"({i}) {violation}")
    allowed = [agent_text.message("grounding.allowed-user-path")]
    if usable_dataflow_paths(ctx):
        allowed.append(agent_text.message("grounding.allowed-dataflow-path"))
    if ctx.is_data_loading and ctx.user_messages:
        allowed.append(agent_text.message("grounding.allowed-user-values"))
    allowed.extend(ctx.hints)
    lines.append(agent_text.message("grounding.allowed", sources="; ".join(allowed)))
    lines.append(
        agent_text.message("grounding.never-invent")
    )
    return " ".join(lines)
