"""Server-authoritative tool contracts + grant resolution + read execution
(memos ``dev/39``/``dev/41``).

Manifest ``tools`` entries are untrusted *requirements*, never grants
(`DEC-017`, `REQ-PERM-001`); this module owns what actually exists and what a
run may be granted. Per `ADR-AG-007` a contract only *names* a domain-owned
operation: the read executors below are thin wrappers over the owning
domain's functions (``projects.storage``, ``project_agents``), and a mutate
contract runs through its mint (``proposals/mint.py``), never here.

Grant policy: ``granted = requested ∩ registry ∩ policy``. ``read`` contracts
execute inside the bounded run loop; a granted ``mutate`` contract runs its
mint's checks, and then a change to the dataflow lands as the agent's change
(``proposals/changes.py``), while an install becomes a proposal whose only
execution authority is the authenticated apply endpoint (`DEC-006`/
`REQ-REVIEW-001`: the gate is structural, not a flag). Granted ids are pinned
on the execution record (``pins.tools``, `REQ-CAP-002`).

**Native tools.** Each contract carries the JSON Schema of its params. A run
whose LLM configuration calls tools natively (``chat_capabilities``) is offered
its grants as native tools (:func:`native_tools`), named by the reversible
:func:`wire_name`; every other run asks for a tool in a fenced ``toolRequest``
block (``content.tail_instruction``). Either way the request passes the same
parser, budgets, grant check and mint: the schema tells the model the shape,
and never replaces the server's own validation.

**What a run is told.** A contract's description and the text of each of its
params are the base entry's ``tools.md``, the section named by its id
(:func:`tool_text`); this module holds each schema's shape.

**Tools of packages.** :data:`REGISTRY` holds Curio's own tools. A run's map of
contracts (``run_tools``) adds those of node packages, and every function here
that lists, offers or reads a call takes that map (:data:`Contracts`).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Iterable

from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import dashboard_reads
from utk_curio.backend.app.agents.application import dashboard_tries
from utk_curio.backend.app.agents.application import node_outputs
from utk_curio.backend.app.agents.application.turns import examples as worked_examples
from utk_curio.backend.app.agents.domain import (
    agent_text,
    builtin,
    contracts,
    data_pool_settings,
    kept_text,
    network_fixes,
    networks,
    node_settings,
    plan_topology,
    tool_pages,
    upstream_schema,
    widget_grammar,
)
from utk_curio.backend.app.agents.domain.tool_names import (
    DELEGATE_TOOL,
    tool_id_of,
    wire_name,
)
from utk_curio.backend.app.agents.domain.tool_pages import SHARED_PARAMETERS, ToolText
from utk_curio.backend.app.agents.domain.manifest import ToolRequirement
from utk_curio.backend.app.agents.domain import content as agents_content
from utk_curio.backend.app.agents.domain import dashboards
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.domain import skills as skill_format
from utk_curio.backend.app.collaboration import shared_selections
from utk_curio.backend.app.common import service_checks
from utk_curio.backend.app.execution.autk_spec_kind import is_unwritten
from utk_curio.backend.app.execution.code_references import WIDGET_KINDS
from utk_curio.common.redaction import redact_text

if TYPE_CHECKING:
    from utk_curio.backend.app.packages.service import PackageTools, ToolManifest

_EFFECTS = ("read", "mutate")

# Tool results are untrusted context data: bounded, truncated with a marker.
TOOL_RESULT_MAX_CHARS = 32_000


def _object(properties: dict, *required: str) -> dict:
    """A JSON Schema object. Keys it does not list stay allowed: the reader or
    the mint refuses a wrong call, with a reason the model can act on."""
    schema: dict = {"type": "object", "properties": properties}
    if required:
        schema["required"] = list(required)
    return schema


def _text(description: str) -> dict:
    return {"type": "string", "description": description}


def _texts(description: str) -> dict:
    return {"type": "array", "items": {"type": "string"}, "description": description}


def _map(description: str) -> dict:
    """An object whose keys the tool does not fix and whose values are texts,
    or objects of texts, such as a package draft's files. A server whose tool
    parser reads a call by its schema keeps a text as it was written, so none
    of it needs a type; an object that holds other values is JSON text
    (:func:`_json_value`)."""
    return {"type": "object", "description": description}


#: What a schema says of a string that holds a JSON document: the value a
#: native call gives as JSON text, which :func:`native_arguments` reads back.
JSON_TEXT = "application/json"


def _json_value(description: str | None = None) -> dict:
    """A value whose type the schema cannot fix, such as a widget's, whose
    type is its widget's: a native call gives it as JSON text.

    A server whose tool parser reads a call by its schema, as vLLM's parser
    for Gemma 4 does, keeps a value's JSON type only where the schema names
    one, so a number or a list it cannot type arrives as its text. JSON text
    survives every parser, and is read back into the value it encodes before
    the call takes the fenced request's path."""
    schema: dict = {"type": "string", "contentMediaType": JSON_TEXT}
    if description is not None:
        schema["description"] = description
    return schema


def _values_map(description: str, depth: int = 1) -> dict:
    """An object whose keys the tool does not fix, holding *depth* levels of
    objects whose leaves are values (:func:`_json_value`), such as widget
    values by widget name."""
    leaf = _json_value()
    for _ in range(depth - 1):
        leaf = {"type": "object", "additionalProperties": leaf}
    return {"type": "object", "description": description, "additionalProperties": leaf}


#: models.search bounds: the most rows a call returns, and the most labels per
#: row (``contracts``, which the tool's text reads them from too).
_MODELS_SEARCH_MAX_ROWS = contracts.MODELS_SEARCH_MAX_ROWS
_MODEL_LABELS_MAX = contracts.MODEL_LABELS_MAX


# --- What a run is told of each tool -------------------------------------------
#
# The base entry's tools.md, a page of tools (``domain/tool_pages.py``): one
# section per tool by its id, the native delegation tool's (``delegate``),
# ``parameters``, the texts of the parameters several tools take, and
# ``package-tool``, those of the parameters Curio adds to a package's tool.

#: The section with the texts of the parameters Curio adds to a package's tool
#: (``run_tools``).
PACKAGE_TOOL = "package-tool"


def tool_texts() -> Mapping[str, ToolText]:
    """Every section of the base entry's ``tools.md``, by name, read as an
    agent reads the page (``agent_text``)."""
    return tool_pages.read(agent_text.page_text(builtin.TOOLS_FILE), agent_text.PAGE_PREFIX + builtin.TOOLS_FILE)


def tool_text(tool_id: str) -> ToolText:
    """What ``tools.md`` says of the tool *tool_id*, or of the native
    delegation tool. Raises ``agent_text.AgentTextError`` when it has no
    section for it."""
    texts = tool_texts()
    if tool_id not in texts:
        raise agent_text.AgentTextError(
            f"{agent_text.PAGE_PREFIX}{builtin.TOOLS_FILE} has no section for the tool {tool_id!r}"
        )
    return texts[tool_id]


class _Say:
    """The text of each parameter one tool's schema asks for, by its path:
    the first of *texts* that gives one, for a package's tool its page's then
    Curio's (``run_tools``); without them the tool's own, else one several
    tools share. ``asked`` keeps each path asked for."""

    def __init__(self, tool_id: str, *texts: Mapping[str, str]) -> None:
        self.tool_id = tool_id
        self.texts = texts or (tool_text(tool_id).parameters, tool_text(SHARED_PARAMETERS).parameters)
        self.asked: list[str] = []

    def __call__(self, path: str) -> str:
        self.asked.append(path)
        for found in self.texts:
            if path in found:
                return found[path]
        raise agent_text.AgentTextError(
            f"{agent_text.PAGE_PREFIX}{builtin.TOOLS_FILE} gives no text for the parameter {path!r} "
            f"of {self.tool_id}, in its section or in {SHARED_PARAMETERS}"
        )


Say = Callable[[str], str]


def _no_parameters(_say: Say) -> dict:
    return _object({})


def _node_id(say: Say) -> dict:
    return _text(say("nodeId"))


def _node_checks(description: str) -> dict:
    """``node.check``'s list of checks, each named by ``check`` from the
    tool's own lists (``contracts.NODE_CHECKS``, which ``node_checks``
    reads too), its bounds and values typed as a widget's value is
    (:func:`_json_value`). ``dataflow.try``'s checks are such lists by node,
    each given as JSON text (:func:`_values_map`)."""
    return {"type": "array", "description": description, "items": _object({
        "check": {"type": "string", "enum": list(contracts.NODE_CHECKS)},
        "column": {"type": "string"},
        "type": {"type": "string", "enum": list(contracts.NODE_CHECK_TYPES)},
        **{bound: _json_value() for bound in ("min", "above", "max", "below")},
        "values": {"type": "array", "items": _json_value()},
    }, "check")}


def _network_fixes(description: str) -> dict:
    """``network.fix``'s list of fixes, each named by ``fix`` from the tool's
    own list (``network_fixes.FIXES``), with the lines it names, by their ids,
    and the length a removal stays under."""
    return {"type": "array", "description": description, "items": _object({
        "fix": {"type": "string", "enum": list(network_fixes.FIXES)},
        "line": {"type": "string"},
        "to": {"type": "string"},
        "shorterThan": {"type": "number"},
    }, "fix")}


def _appearance(say: Say) -> dict:
    return _object({"backgroundColor": _text(say("appearance.backgroundColor"))})


def _widget_options() -> dict:
    """A widget's options as ``$defs.widget`` types them, so a server that
    reads a call by its schema keeps their numbers. Its choices, a choice
    widget's list or the map of a dataset widget an input picks, have the
    type of their widget's kind, so a native call gives them as JSON text."""
    return _object({
        "choices": _json_value(),
        "pickedBy": {"type": "string"},
        "display": {"type": "string", "enum": list(widget_grammar.CHOICE_DISPLAYS)},
        "min": {"type": "number"},
        "max": {"type": "number"},
        "step": {"type": "number"},
        "units": {"type": "string"},
    })


def _widgets(say: Say) -> dict:
    """#662: the widgets a node declares (``$defs.widget``): every key a run is
    told of, each typed, its default and its value as JSON text; the server
    checks the rest."""
    return {
        "type": "array",
        "items": {
            **_object(
                {
                    "name": _text(say("widgets.name")),
                    "type": {"type": "string", "enum": list(WIDGET_KINDS)},
                    "label": _text(say("widgets.label")),
                    "default": _json_value(say("widgets.default")),
                    "value": _json_value(say("widgets.value")),
                    "options": _widget_options(),
                },
                "name", "type",
            ),
            "description": say("widgets[]"),
        },
        "description": say("widgets"),
    }


def _data_pool(say: Say) -> dict:
    """A Data Pool's conflict modes (``$defs.nodeMetadata.dataPool``), with the
    pool's own modes; the server checks the rest."""
    def mode(text: str) -> dict:
        return {"type": "string", "enum": list(data_pool_settings.MODES), "description": text}

    return {
        **_object({
            "insideChart": mode(say("dataPool.insideChart")),
            "betweenCharts": mode(say("dataPool.betweenCharts")),
        }),
        "description": say("dataPool"),
    }


def _simple_vis(say: Say) -> dict:
    """A Simple View's image column (``$defs.nodeMetadata.simpleVis``); the
    server checks the rest."""
    return {
        **_object({"imageColumn": _text(say("simpleVis.imageColumn"))}),
        "description": say("simpleVis"),
    }


#: The tool a chat run loads a skill with (``skill_runs``).
SKILL_TOOL = "skill.read"


def _skill_read(say: Say) -> dict:
    """``skill.read``'s params: the name of a skill, one Curio ships unless
    the run gives its own list (:func:`native_tools`), and one of its files."""
    names = [folder.name for folder in skill_format.shipped_folders()]
    return _object(
        {
            "name": {"type": "string", "enum": names, "description": say("name")},
            "path": _text(say("path")),
        },
        "name",
    )


def _scenario(say: Say) -> dict:
    """#662: one scenario a plan saves, a selection or a duplicate of one, or
    one already in the dataflow that the plan's new nodes join (``scenario``,
    with ``nodes`` alone, and no ``name``)."""
    return _object(
        {
            "name": _text(say("scenarios.name")),
            "nodes": _texts(say("scenarios.nodes")),
            "duplicateOf": _text(say("scenarios.duplicateOf")),
            # Each node to its copy's ref: texts (_map).
            "copies": _map(say("scenarios.copies")),
            # A copy's ref to its widget values by name.
            "values": _values_map(say("scenarios.values"), depth=2),
            "description": _text(say("scenarios.description")),
            "color": _text(say("scenarios.color")),
            "scenario": _text(say("scenarios.scenario")),
        },
    )


@dataclass(frozen=True)
class ToolContract:
    """A typed, versioned reference to one domain-owned operation.

    What a run is told of it is the section of ``tools.md`` named by its id
    (:func:`tool_text`). ``parameters`` is the JSON Schema of its params,
    offered to a model that calls tools natively: its shape is
    ``parameter_schema``'s and each parameter's text the section's.
    ``native_description`` replaces ``description`` there when the fenced one
    teaches a block syntax a native call does not use, or spells out params
    the schema already gives: a native description holds at most 1,024
    characters (OpenAI's limit)."""

    id: str
    contract_version: str
    effect: str  # "read" | "mutate"
    #: The JSON Schema of its params, given the text of each (``_Say``).
    parameter_schema: Callable[[Say], dict] = field(default=_no_parameters, compare=False)
    #: What the tool does, in plain words for people, where the agent details
    #: window lists an agent's tools. An install's starts "Propose"; a
    #: change's says what it does.
    label: str = ""
    #: The kind of change a call lands at once as the agent's
    #: (``proposals/changes.py``); None for a read, and for a tool that
    #: proposes an install, which a person reviews.
    change: str | None = None

    @property
    def lands(self) -> bool:
        """Whether a call lands a change of the dataflow."""
        return self.change is not None

    def __post_init__(self):
        if self.effect not in _EFFECTS:
            raise ValueError(f"tool effect must be one of {_EFFECTS}, got {self.effect!r}")

    @property
    def description(self) -> str:
        return tool_text(self.id).description

    @property
    def native_description(self) -> str | None:
        return tool_text(self.id).native_description

    @property
    def parameters(self) -> dict:
        return self.parameter_schema(_Say(self.id))


@dataclass(frozen=True, kw_only=True)
class PackageTool(ToolContract):
    """The contract of a tool a node package defines, made for each run that
    holds it (``run_tools``).

    What a run is told of it is its section of the package's ``tools.md``.
    Its parameters are its manifest's own between those Curio adds
    (``ToolManifest.added``): where the call works before them, which rows it
    lists and its save after. The package's page gives each its text, or, for
    one Curio adds, the section :data:`PACKAGE_TOOL` of Curio's."""

    #: What the package's manifest says of the tool.
    tool: ToolManifest = field(compare=False)
    #: The copy of the package the run holds it from.
    package: PackageTools = field(compare=False)

    @property
    def lands(self) -> bool:
        """Whether a call lands a change: of which kind, what its function
        gives says (``proposals/package_changes.py``)."""
        return self.tool.changes

    @property
    def text(self) -> ToolText:
        """The tool's section of the package's page."""
        return self.package.texts[self.tool.tool_id]

    @property
    def description(self) -> str:
        return self.text.description

    @property
    def native_description(self) -> str | None:
        return self.text.native_description

    @property
    def parameters(self) -> dict:
        shared = self.package.texts.get(SHARED_PARAMETERS)
        page = {**(shared.parameters if shared is not None else {}), **self.text.parameters}
        say = _Say(self.id, page, tool_text(PACKAGE_TOOL).parameters, tool_text(SHARED_PARAMETERS).parameters)
        added = {name: {**schema, "description": say(name)} for name, schema in self.tool.offered_curios.items()}
        where = {name: added.pop(name) for name in ("nodeId", "view", "layer", "key") if name in added}
        own = {name: tool_pages.described(schema, name, page) for name, schema in self.tool.offered.items()}
        # A call that saves gives none of the tool's own.
        return _object({**where, **own, **added}, *(() if self.tool.saves else self.tool.required))


#: The text of :data:`PACKAGE_TOOL`'s section that says what the ``problems``
#: of ``view.select`` take of a package's tool (:class:`_SelectsRows`).
ROWS_OF_A_TOOL = "problems.tool"


@dataclass(frozen=True, kw_only=True)
class _SelectsRows(ToolContract):
    """``view.select`` in a run that holds packages' tools that list rows of
    the lines a map draws, *listing*. Its ``problems`` take the ``tool`` whose
    rows they are, that tool's kinds and its own parameters, beside those of
    ``network.check`` in a run that *checks*. A run on the fenced protocol is
    told so after what the tool does, and a native one by its parameters."""

    listing: tuple = field(compare=False)
    checks: bool = field(compare=False)

    @property
    def description(self) -> str:
        return f"{super().description} {tool_text(PACKAGE_TOOL).parameters[ROWS_OF_A_TOOL]}"

    @property
    def parameters(self) -> dict:
        found = super().parameters
        inside = found["properties"]["problems"]["properties"]
        inside["tool"] = {"type": "string", "enum": [contract.id for contract in self.listing],
                          "description": tool_text(PACKAGE_TOOL).parameters[ROWS_OF_A_TOOL]}
        kinds = inside["kinds"]["items"]["enum"]
        if not self.checks:
            kinds.clear()
            del inside["tolerance"]
        for contract in self.listing:
            kinds += [kind for kind in contract.tool.rows.kinds if kind not in kinds]
            its = contract.parameters["properties"]
            for name in contract.tool.parameters:
                inside.setdefault(name, its[name])
        if not kinds:
            del inside["kinds"]
        return found


def selecting_the_rows_of(select: ToolContract, listing: Iterable[PackageTool], *, checks: bool) -> ToolContract:
    """*select*, the contract of ``view.select``, for a run that holds the
    tools *listing*, and ``network.check`` when it *checks*
    (:class:`_SelectsRows`)."""
    return _SelectsRows(id=select.id, contract_version=select.contract_version, effect=select.effect,
                        parameter_schema=select.parameter_schema, label=select.label, listing=tuple(listing), checks=checks)


# The server-owned allowlist (DEC-017). Each contract has a named consumer in
# the built-in roster (dev/41 §4.3, dev/48): nothing speculative.
REGISTRY: dict[str, ToolContract] = {
    "dataflow.read": ToolContract(
        id="dataflow.read",
        contract_version="2",
        effect="read",
        label="Read the dataflow",
        parameter_schema=lambda say: _object({
            "include": {
                "type": "array",
                "items": {"type": "string", "enum": ["content"]},
                "description": say("include"),
            },
        }),
    ),
    # dev/67-4 (DEC-053), consumer: the Researcher, in its chat. Policy-gated
    # egress (SSRF guards, byte caps, per-run budget): verification of
    # external dataset APIs, never crawling.
    "web.fetch": ToolContract(
        id="web.fetch",
        contract_version="1",
        effect="read",
        label="Read a web page",
        parameter_schema=lambda say: _object({"url": _text(say("url"))}, "url"),
    ),
    "web.search": ToolContract(
        id="web.search",
        contract_version="1",
        effect="read",
        label="Search the web",
        parameter_schema=lambda say: _object({"q": _text(say("q"))}, "q"),
    ),
    # dev/67-2 (DEC-052), consumers: the builder/debug/explainer agents. The
    # runtime journal's read surface: why a node's last run failed.
    "node.runtime.read": ToolContract(
        id="node.runtime.read",
        contract_version="1",
        effect="read",
        label="Read a node's last run",
        parameter_schema=lambda say: _object({"nodeId": _node_id(say)}),
    ),
    "node.read": ToolContract(
        id="node.read",
        contract_version="1",
        effect="read",
        label="Read a node",
        parameter_schema=lambda say: _object({"nodeId": _node_id(say)}),
    ),
    # Consumers: the Node Builder and the Dataflow Builder, in their chats.
    # What changed in a node: its runs and edits as its Provenance drawer
    # lists them, from the saved dataflow (the projects domain keys them as a
    # load does).
    "node.history.read": ToolContract(
        id="node.history.read",
        contract_version="1",
        effect="read",
        label="Read a node's history",
        parameter_schema=lambda say: _object({
            "nodeId": _node_id(say),
            "entryId": {"type": "integer", "description": say("entryId")},
        }),
    ),
    # Consumers: the View Analyst and the Evaluator. The dataflow's dashboard
    # as its page shows it: each tile with its controls, place and data
    # (``dashboard_reads.py``).
    "dashboard.read": ToolContract(
        id="dashboard.read",
        contract_version="1",
        effect="read",
        label="Read the dashboard",
        parameter_schema=_no_parameters,
    ),
    # Consumer: the View Analyst. The dashboard's tiles pinned, unpinned,
    # placed and sized, as the agent's change (``proposals/dashboard_writes.py``).
    "dashboard.write": ToolContract(
        id="dashboard.write",
        contract_version="1",
        effect="mutate",
        change="dashboard",
        label="Change the dashboard",
        parameter_schema=lambda say: _object({
            "pin": _texts(say("pin")),
            "unpin": _texts(say("unpin")),
            # A list of objects whose properties name their types, so a parser
            # that types a call by its schema (vLLM's for Gemma 4) hands over numbers.
            "place": {
                "type": "array",
                "description": say("place"),
                "items": _object({
                    "node": {"type": "string"},
                    **{name: {"type": "number"} for name in ("x", "y", "width", "height")},
                }, "node"),
            },
        }),
    ),
    # Consumers: the View Analyst and the Evaluator. The dashboard run with
    # control values the agent picks, as a viewer's run that keeps nothing
    # (``dashboard_tries.py``).
    "dashboard.try": ToolContract(
        id="dashboard.try",
        contract_version="1",
        effect="read",
        label="Try the dashboard's controls",
        parameter_schema=lambda say: _object({"values": _values_map(say("values"), depth=2)}, "values"),
    ),
    # Consumers: the View Analyst, the Network Fixer and the Evaluator. What a
    # node made, as the canvas of the person the run asks for shows it
    # (``node_outputs.py``), or its rows by a condition (``output_rows.py``).
    "node.output.read": ToolContract(
        id="node.output.read",
        contract_version="1",
        effect="read",
        label="Read a node's output",
        parameter_schema=lambda say: _object({
            "nodeId": _node_id(say),
            "where": {**_object({
                "column": {"type": "string"},
                "op": {"type": "string", "enum": ["=", "!=", "<", "<=", ">", ">=", "in"]},
                "value": _json_value(),
            }, "column", "op", "value"), "description": say("where")},
            "top": {**_object({
                "column": {"type": "string"},
                "n": {"type": "integer"},
                "order": {"type": "string", "enum": ["largest", "smallest"]},
            }, "column", "n"), "description": say("top")},
            "values": {"type": "array", "items": _json_value(), "description": say("values")},
            "column": _text(say("column")),
            "selected": {"type": "boolean", "description": say("selected")},
            "view": _text(say("view")),
            "part": {"type": "integer", "description": say("part")},
        }),
    ),
    # Consumers: the View Analyst and the Evaluator. A picture of a file a
    # node's output names, or of a raster it returned, drawn on the server
    # (``output_pictures.py``).
    "node.output.picture": ToolContract(
        id="node.output.picture",
        contract_version="1",
        effect="read",
        label="See an image a node made",
        parameter_schema=lambda say: _object({
            "nodeId": _node_id(say),
            "row": {"type": "integer", "description": say("row")},
            "column": _text(say("column")),
            "index": {"type": "integer", "description": say("index")},
            "at": {"type": "number", "description": say("at")},
            "area": {"type": "array", "items": {"type": "number"}, "description": say("area")},
            "part": {"type": "integer", "description": say("part")},
        }),
    ),
    # Consumers: the View Analyst and the Network Fixer. Rows of a chart or a
    # map selected for everyone in the dataflow, as the agent's change
    # (``proposals/view_selects.py``).
    "view.select": ToolContract(
        id="view.select",
        contract_version="1",
        effect="mutate",
        change="selection",
        label="Select in a chart or map",
        parameter_schema=lambda say: _object({
            "nodeId": _node_id(say),
            "view": _text(say("view")),
            "layer": _text(say("layer")),
            "values": {"type": "array", "items": _json_value(), "description": say("values")},
            "where": {**_object({
                "column": {"type": "string"},
                "op": {"type": "string", "enum": ["=", "!=", "<", "<=", ">", ">=", "in"]},
                "value": _json_value(),
            }, "column", "op", "value"), "description": say("where")},
            "top": {**_object({
                "column": {"type": "string"},
                "n": {"type": "integer"},
                "order": {"type": "string", "enum": ["largest", "smallest"]},
            }, "column", "n"), "description": say("top")},
            "problems": {**_object({
                "kinds": {"type": "array", "items": {"type": "string", "enum": list(networks.KINDS)}},
                "tolerance": {"type": "number"},
                "key": {"type": "string"},
            }), "description": say("problems")},
            "clear": {"type": "boolean", "description": say("clear")},
        }),
    ),
    "node.content.write": ToolContract(
        id="node.content.write",
        contract_version="1",
        effect="mutate",
        change="content",
        label="Write a node's content",
        parameter_schema=lambda say: _object(
            {"nodeId": _node_id(say), "content": _text(say("content"))},
            "content",
        ),
    ),
    # Consumers: the Node Builder and the Dataflow Builder. A node already on
    # the canvas: a Data Pool's modes, a Simple View's image column and its
    # widget values, a Spatial Join's operation and output among them, each
    # judged by its node's own rule; the change lands at once, and the canvas
    # makes it through the node's own setters.
    "node.settings.write": ToolContract(
        id="node.settings.write",
        contract_version="1",
        effect="mutate",
        change="settings",
        label="Change a node's settings",
        parameter_schema=lambda say: _object({
            "nodeId": _node_id(say),
            "dataPool": _data_pool(say),
            "simpleVis": _simple_vis(say),
            "widgets": _values_map(say("widgets")),
        }),
    ),
    # Consumer: the Dataflow Builder. The In project card's Duplicate
    # scenario, on the server: a scenario's nodes copied below them, with
    # their code, widgets and settings, as a new scenario of its set
    # (``scenario_catalog.domain.duplicate_scenario``); the change lands at
    # once (``proposals/duplicates.py``).
    "scenario.duplicate": ToolContract(
        id="scenario.duplicate",
        contract_version="1",
        effect="mutate",
        change="scenario",
        label="Duplicate a scenario",
        parameter_schema=lambda say: _object(
            {
                "scenario": _text(say("scenario")),
                "name": _text(say("name")),
                # An original node's id to its copy's widget values by name.
                "values": _values_map(say("values"), depth=2),
            },
            "scenario",
        ),
    ),
    # dev/50, consumer: the Dataset Finder. Grounds the "From your Data
    # Catalog" lane in the real catalog (the datasets domain owns the data;
    # this module owns none of its own).
    "catalog.search": ToolContract(
        id="catalog.search",
        contract_version="1",
        effect="read",
        label="Search the Data Catalog",
        parameter_schema=lambda say: _object({
            "q": _text(say("q")),
            "format": _text(say("format")),
            "origin": _text(say("origin")),
        }),
    ),
    # Consumer: the Node Builder, in its chat and its content mode. Grounds a
    # node that runs a model in the model packages this account holds (the
    # packages domain owns the data and the loader line; this module owns
    # none of its own).
    "models.search": ToolContract(
        id="models.search",
        contract_version="1",
        effect="read",
        label="Search the Model Catalog",
        parameter_schema=lambda say: _object({
            "q": _text(say("q")),
            "limit": {"type": "integer", "description": say("limit")},
        }),
    ),
    # Consumer: the Dataflow Builder. Any worked example on request, beside
    # the ones its runs are given (turns/examples owns the index and the view).
    "examples.read": ToolContract(
        id="examples.read",
        contract_version="1",
        effect="read",
        label="Read worked examples",
        parameter_schema=lambda say: _object({"key": _text(say("key"))}),
    ),
    # Consumer: the Dataflow Builder. A scenario of another project is one the
    # user drags in from the Scenario Catalog, which owns the listing (this
    # module owns none of its own).
    "scenarios.search": ToolContract(
        id="scenarios.search",
        contract_version="1",
        effect="read",
        label="Search the Scenario Catalog",
        parameter_schema=lambda say: _object({"q": _text(say("q"))}),
    ),
    # Consumers: every chat run whose system turn lists skills, an agent's
    # Curio ships or a user's (``skill_runs.grants``): it is granted exactly
    # then, never by a manifest, and executed against the run's skills
    # (``skill_runs.read``), never here.
    SKILL_TOOL: ToolContract(
        id=SKILL_TOOL,
        contract_version="1",
        effect="read",
        label="Read a skill",
        parameter_schema=_skill_read,
    ),
    # Discovery Catalog, consumer: the Dataset Finder. Three contracts, not
    # two, and deliberately the same roster/detail/reviewed-mutate shape
    # packages.catalog + packages.resolve + package.install already has: it is
    # the shape that stops the model inventing a source id.
    "discovery.sources": ToolContract(
        id="discovery.sources",
        contract_version="1",
        effect="read",
        label="List the data portals",
    ),
    "discovery.search": ToolContract(
        id="discovery.search",
        contract_version="1",
        effect="read",
        label="Search the data portals",
        parameter_schema=lambda say: _object({
            "q": _text(say("q")),
            "sourceId": _text(say("sourceId")),
            "format": _text(say("format")),
        }),
    ),
    "discovery.acquire": ToolContract(
        id="discovery.acquire",
        contract_version="1",
        effect="mutate",
        label="Propose a download or an endpoint",
        parameter_schema=lambda say: _object(
            {
                "sourceId": _text(say("sourceId")),
                "resourceId": _text(say("resourceId")),
                "format": _text(say("format")),
            },
            "sourceId", "resourceId",
        ),
    ),
    # dev/84, consumer: the Node Builder, in its chat. Grounds package
    # recommendations in the real Nodes Catalog + this project's lockfile
    # (the packages domain owns the data; this module owns none of its own).
    "packages.catalog": ToolContract(
        id="packages.catalog",
        contract_version="1",
        effect="read",
        label="Search the Node Catalog",
        parameter_schema=lambda say: _object({"q": _text(say("q"))}),
    ),
    # dev/84, consumer: the Node Builder, in its chat.
    # deps/permissions/conflicts come from the real resolver, never invented.
    "packages.resolve": ToolContract(
        id="packages.resolve",
        contract_version="1",
        effect="read",
        label="Check a package's dependencies and permissions",
        parameter_schema=lambda say: _object({"dirNames": _texts(say("dirNames"))}, "dirNames"),
    ),
    # dev/52, consumer: the Dataflow Builder. The DR-1 graph-level
    # mutation: the model emits a `dataflowPlan` tail block (not a
    # toolRequest), and the runtime checks the plan whole and lands it whole,
    # as the agent's change (``proposals/plans._land_dataflow_plan``).
    "dataflow.plan.write": ToolContract(
        id="dataflow.plan.write",
        contract_version="1",
        effect="mutate",
        change="plan",
        label="Write a plan",
        parameter_schema=lambda say: _object(
            {
                "goal": _text(say("goal")),
                "nodes": {
                    "type": "array",
                    "items": _object(
                        {
                            "ref": _text(say("nodes.ref")),
                            "nodeType": _text(say("nodes.nodeType")),
                            "title": _text(say("nodes.title")),
                            "intent": _text(say("nodes.intent")),
                            "expects": _text(say("nodes.expects")),
                            "widgets": _widgets(say),
                            "dataPool": _data_pool(say),
                            "simpleVis": _simple_vis(say),
                        },
                        "ref", "nodeType", "title", "intent",
                    ),
                },
                "edges": {
                    "type": "array",
                    "items": _object(
                        {
                            "from": _text(say("edges.from")),
                            "to": _text(say("edges.to")),
                            "kind": {"type": "string", "enum": ["data", "interaction"]},
                            "toHandle": _text(say("edges.toHandle")),
                            "fromView": _text(say("edges.fromView")),
                            "toView": _text(say("edges.toView")),
                        },
                        "from", "to",
                    ),
                },
                "scenarios": {"type": "array", "items": _scenario(say)},
                "removeNodes": _texts(say("removeNodes")),
                "removeEdges": _texts(say("removeEdges")),
            },
            "goal",
        ),
    ),
    # dev/50, consumer: the Dataset Finder. The catalog lane's reviewed
    # handoff: applying installs ONE dataset through the existing
    # dataset-only flow; never an agent.
    "dataset.install": ToolContract(
        id="dataset.install",
        contract_version="1",
        effect="mutate",
        label="Propose adding a dataset",
        parameter_schema=lambda say: _object({"datasetId": _text(say("datasetId"))}, "datasetId"),
    ),
    # dev/84, consumers: the Node Builder and the Researcher. The reviewed install
    # lane: applying routes through the existing package install flow
    # (permissions + dependencies + conflicts); never a silent install,
    # never a built-in.
    "package.install": ToolContract(
        id="package.install",
        contract_version="1",
        effect="mutate",
        label="Propose a package install",
        parameter_schema=lambda say: _object(
            {
                "dirName": _text(say("dirName")),
                "reason": _text(say("reason")),
                "notes": {
                    "type": "array",
                    "items": _object(
                        {
                            "title": _text(say("notes.title")),
                            "content": _text(say("notes.content")),
                            "color": _text(say("notes.color")),
                        },
                        "content",
                    ),
                    "description": say("notes"),
                },
            },
            "dirName",
        ),
    ),
    # dev/48, consumer: the Node Builder. Reuse-first: nodeType must come
    # from the run's "Available node templates" list (composed at run time
    # from the packages registry; this module owns no template knowledge).
    "node.create": ToolContract(
        id="node.create",
        contract_version="1",
        effect="mutate",
        change="node",
        label="Add a node",
        parameter_schema=lambda say: _object(
            {
                "nodeType": _text(say("nodeType")),
                "content": _text(say("content")),
                # The nodes that feed it, judged and drawn as a plan's
                # connections are (``proposals/node_inputs.py``).
                "inputs": _texts(say("inputs")),
                "title": _text(say("title")),
                "goal": _text(say("goal")),
                "appearance": _appearance(say),
                "widgets": _widgets(say),
                "dataPool": _data_pool(say),
                "simpleVis": _simple_vis(say),
            },
            "nodeType",
        ),
    ),
    # dev/89, consumers: the Node Builder (its package-writing mode's drafts),
    # the Researcher and the Dataflow Builder (the drafts they ask for). The
    # ONE package-authoring mutate contract, and the one way an agent makes a
    # node type: requesting it checks every template the draft adds
    # (justification, label, grounded code), runs the isolated build service
    # (validate, resolve, compile, preview, package, all staged and
    # content-addressed) and mints the reviewed package-draft proposal; Apply
    # promotes the exact reviewed artifact digest through the promotion
    # coordinator, never a silent install.
    "package.draft.apply": ToolContract(
        id="package.draft.apply",
        contract_version="1",
        effect="mutate",
        label="Propose a package draft",
        parameter_schema=lambda say: _object(
            {
                "mode": {"type": "string", "enum": ["create", "extend"]},
                "baseDigest": _text(say("baseDigest")),
                "target": _text(say("target")),
                # Its numbers and true/false (compatibility.major, a
                # template's hasCode) as JSON text: typed from the package
                # schema, the manifest would cost every turn about 1,500
                # characters, and a widget's default has no type there.
                "manifest": _json_value(say("manifest")),
                # A file's text or base64: texts (_map).
                "files": _map(say("files")),
                "behaviorEntries": _texts(say("behaviorEntries")),
                # A dependency's constraint: a text (_map).
                "dependencies": _map(say("dependencies")),
                "previewTemplates": _texts(say("previewTemplates")),
                "nodes": {
                    "type": "array",
                    "items": _object(
                        {
                            "templateId": _text(say("nodes.templateId")),
                            "title": _text(say("nodes.title")),
                            "content": _text(say("nodes.content")),
                            "appearance": _appearance(say),
                        },
                        "templateId",
                    ),
                    "description": say("nodes"),
                },
                "justification": _text(say("justification")),
            },
            "mode", "manifest",
        ),
    ),
    # A picture of a chart or a map as the asker's tab draws it, asked of
    # the tab through the turn's events (view_pictures).
    "view.picture": ToolContract(
        id="view.picture",
        contract_version="1",
        effect="read",
        label="See a chart or map",
        parameter_schema=lambda say: _object({"nodeId": _node_id(say), "view": _text(say("view"))}),
    ),
    # Nodes run on the server with other widget values, as a run of the
    # asker's own that keeps nothing, and what they made read (dataflow_tries).
    "dataflow.try": ToolContract(
        id="dataflow.try",
        contract_version="1",
        effect="read",
        label="Try other values",
        parameter_schema=lambda say: _object({
            "nodeIds": _texts(say("nodeIds")),
            "values": _values_map(say("values"), depth=2),
            # Each node's list as JSON text: an object keyed by node ids lists
            # no properties, and vLLM's parser for Gemma 4 types none of its
            # values, so its lists of checks would not arrive as lists.
            "checks": _values_map(say("checks")),
        }),
    ),
    # Checks from a fixed list run on all of what a node made, as its asker's
    # canvas shows it, by the sandbox's read beside a selection's (node_checks).
    "node.check": ToolContract(
        id="node.check",
        contract_version="1",
        effect="read",
        label="Check a node's output",
        parameter_schema=lambda say: _object({
            "nodeId": _node_id(say),
            "checks": _node_checks(say("checks")),
            "part": {"type": "integer", "description": say("part")},
        }, "checks"),
    ),
    # Consumer: the Network Fixer. Where the lines a map draws do not join,
    # found by the sandbox on the Map Editor's stored input with the edits its
    # code holds (networks).
    "network.check": ToolContract(
        id="network.check",
        contract_version="1",
        effect="read",
        label="Check a network of lines",
        parameter_schema=lambda say: _object({
            "nodeId": _node_id(say),
            "layer": _text(say("layer")),
            "key": _text(say("key")),
            "tolerance": {"type": "number", "description": say("tolerance")},
            "kind": {"type": "string", "enum": list(networks.KINDS), "description": say("kind")},
            "from": {"type": "integer", "description": say("from")},
        }),
    ),
    # Consumer: the Network Fixer. The lines a check found mended, as edits in
    # the list of the Map Editor that feeds the map, which the sandbox works
    # out from the lines' ids (``proposals/network_fixes.py``).
    "network.fix": ToolContract(
        id="network.fix",
        contract_version="1",
        effect="mutate",
        change="network",
        label="Fix a network of lines",
        parameter_schema=lambda say: _object({
            "nodeId": _node_id(say),
            "layer": _text(say("layer")),
            "key": _text(say("key")),
            "tolerance": {"type": "number", "description": say("tolerance")},
            "kinds": {"type": "array", "description": say("kinds"),
                      "items": {"type": "string", "enum": list(network_fixes.MENDED)}},
            "fixes": _network_fixes(say("fixes")),
            "left": {"type": "array", "description": say("left"), "items": _object({
                "lines": {"type": "array", "items": {"type": "string"}},
                "why": {"type": "string"},
            }, "lines", "why")},
            "save": {"type": "boolean", "description": say("save")},
        }),
    ),
}


#: The contracts a run may call, by id: a run's own map (``run_tools``), which
#: adds the tools of packages to Curio's, or :data:`REGISTRY`, Curio's alone,
#: where none is given.
Contracts = Mapping[str, ToolContract]


def resolve_grants(requested: Iterable[ToolRequirement], held: Contracts | None = None) -> list[str]:
    """The tool ids this run is granted: requested ∩ *held* ∩ policy.

    Both effects are grantable (dev/41): ``read`` executes inside the bounded
    loop; ``mutate`` runs its mint's checks, then a change lands as the
    agent's change, and an install's only execution authority is the apply
    endpoint. Anything unregistered resolves to "not granted" silently
    (required-ness is :func:`missing_required`'s concern)."""
    held = REGISTRY if held is None else held
    granted: list[str] = []
    for req in requested:
        contract = held.get(req.id)
        if contract is not None and contract.id not in granted:
            granted.append(contract.id)
    return granted


def missing_required(requested: Iterable[ToolRequirement], held: Contracts | None = None) -> list[str]:
    """Required tool ids that resolve no grant — each one refuses the run
    (fail-closed, same posture as a missing instruction prompt)."""
    requested = list(requested)
    granted = set(resolve_grants(requested, held))
    return [r.id for r in requested if r.required and r.id not in granted]


def grant_descriptions(granted: Iterable[str], held: Contracts | None = None) -> list[tuple[str, str]]:
    """(id, description) pairs for the grant-aware tail instruction."""
    held = REGISTRY if held is None else held
    out: list[tuple[str, str]] = []
    for tool_id in granted:
        contract = held.get(tool_id)
        if contract is not None:
            out.append((contract.id, contract.description))
    return out


def delegate_tool(capabilities: Iterable[str]) -> dict:
    """The native delegation tool, its ``capability`` limited to *capabilities*
    (the delegates this agent may use), described by ``tools.md``'s section
    ``delegate``. Who handles each one is in the run's delegation paragraph
    (``content.delegation_instruction``)."""
    say = _Say(DELEGATE_TOOL)
    return {
        "name": DELEGATE_TOOL,
        "description": tool_text(DELEGATE_TOOL).description,
        "parameters": _object(
            {
                "capability": {
                    "type": "string",
                    "enum": list(capabilities),
                    "description": say("capability"),
                },
                # Whatever the delegate needs, keys and values, so no schema
                # can type them: JSON text keeps each value's type.
                "inputs": _json_value(say("inputs")),
            },
            "capability",
        ),
    }


def native_tools(
    granted: Iterable[str], delegate_capabilities: Iterable[str] = (), skills: Iterable[str] | None = None,
    held: Contracts | None = None,
) -> list[dict]:
    """The run's grants as native tools, ``{name, description, parameters}``
    each, in grant order, then the delegation tool when there is something to
    delegate. ``skill.read``'s ``name`` takes exactly *skills*, the skills the
    run lists, when it gives them. Copies: a provider's conversion never
    reaches the contracts."""
    held = REGISTRY if held is None else held
    specs: list[dict] = []
    for tool_id in granted:
        contract = held.get(tool_id)
        if contract is None:
            continue
        parameters = copy.deepcopy(contract.parameters)
        if contract.id == SKILL_TOOL and skills is not None:
            parameters["properties"]["name"]["enum"] = list(skills)
        specs.append({
            "name": wire_name(contract.id),
            "description": contract.native_description or contract.description,
            "parameters": parameters,
        })
    capabilities = list(dict.fromkeys(delegate_capabilities))
    if capabilities:
        specs.append(delegate_tool(capabilities))
    return specs


def native_arguments(tool_id: str, arguments: dict, held: Contracts | None = None) -> dict:
    """The params a native call of *tool_id*, or the arguments of a call of
    the delegation tool (:data:`DELEGATE_TOOL`), gives, as its fenced block
    would hold them: each value its schema gives as JSON text
    (:func:`_json_value`) read back into the value it encodes, with
    ``json.loads`` as a fenced block is read. A text that is no JSON stays a
    text, which the tool's own reader then judges, as it judges every other
    value. Copies: the call keeps its arguments as the model sent them."""
    if tool_id == DELEGATE_TOOL:
        schema = delegate_tool(())["parameters"]
    else:
        contract = (REGISTRY if held is None else held).get(tool_id)
        if contract is None:
            return arguments
        schema = contract.parameters
    if not isinstance(arguments, dict):
        return arguments
    return _read_json_text(arguments, schema)


def _read_json_text(value, schema):
    if not isinstance(schema, dict):
        return value
    if schema.get("contentMediaType") == JSON_TEXT:
        if not isinstance(value, str):
            return value
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            return value
    if isinstance(value, dict):
        properties = schema.get("properties") or {}
        others = schema.get("additionalProperties")
        return {key: _read_json_text(item, properties.get(key, others)) for key, item in value.items()}
    if isinstance(value, list):
        return [_read_json_text(item, schema.get("items")) for item in value]
    return value


def _truncate(text: str) -> str:
    """A tool's result within :data:`TOOL_RESULT_MAX_CHARS`: a longer one
    is cut by the one rule for a kept text (``kept_text.kept``) and marked."""
    if len(text) <= TOOL_RESULT_MAX_CHARS:
        return text
    return kept_text.kept(text, None, TOOL_RESULT_MAX_CHARS) + ("\n" + agent_text.message("tools.result-truncated"))


def tried_text(answer: dict) -> str:
    """*answer*, what a try answers (``dataflow.try``, ``dashboard.try``), as
    a tool's result. A try shows more rows of each output than a read does, so
    an answer past :data:`TOOL_RESULT_MAX_CHARS` goes back to a read's
    (``upstream_schema.with_fewer_rows``) before it is cut: no row takes the
    place of a node or a tile."""
    text = json.dumps(answer, ensure_ascii=False)
    if len(text) > TOOL_RESULT_MAX_CHARS:
        text = json.dumps(upstream_schema.with_fewer_rows(answer), ensure_ascii=False)
    return _truncate(text)


# catalog.search bounds (dev/50): plenty for ranking, small enough to never
# crowd the context; description is display metadata, not a document.
#: Bounds for the discovery tools, matching the catalog ones above. A portal can
#: answer with hundreds; a model needs the first handful.
_DISCOVERY_MAX_ROWS = 20
_DISCOVERY_DESC_MAX_CHARS = 200

_CATALOG_SEARCH_MAX_ROWS = 40
_CATALOG_DESC_MAX_CHARS = 200
_CATALOG_PARAM_MAX_CHARS = 200
#: How many files of one dataset a row names, and how much of a file's label.
_DATASET_FILES_MAX = 10
_FILE_LABEL_MAX_CHARS = 80
#: scenarios.search bounds, as the Data Catalog's.
_SCENARIOS_SEARCH_MAX_ROWS = 40


def _cut(key: str, rows: list, bound: int) -> dict:
    """``{key: the first *bound* rows}``, and, when it left rows out,
    ``{key}Elided``: how many, so a model shown a cut list knows it is one
    (the ``columnsElided`` of ``upstream_schema``). The count comes first, so
    a result cut at the tool output bound still carries it."""
    payload: dict = {}
    if len(rows) > bound:
        payload[f"{key}Elided"] = len(rows) - bound
    payload[key] = rows[:bound]
    return payload


def _catalog_search_rows(user_key: str, project_id: str, params: dict) -> list[dict]:
    """Bounded catalog rows for the dev/50 read tool: the first
    ``_CATALOG_SEARCH_MAX_ROWS`` of :func:`_catalog_listing_rows`."""
    return _catalog_listing_rows(user_key, project_id, params)[:_CATALOG_SEARCH_MAX_ROWS]


def _catalog_listing_rows(user_key: str, project_id: str, params: dict, *, user=None) -> list[dict]:
    """Every row of the Data Catalog listing *params* filters, as the
    catalog.search tool shows a row. A candidate row is checked against
    these, all of them, since a dataset past the rows a search shows is
    still one the Data Catalog holds.

    Thin wrapper over the datasets domain (`ADR-AG-007`): the acting user
    rides the request context (the datasets service is user-object keyed,
    unlike the key-based agents/packages stores), and the listing is the
    same `list_catalog` the Data Catalog drawer browses: one truth. *user*,
    when given, lists it as that account instead: the dataflow's owner, for
    an editor's pick of a dataset of hers.
    """
    from flask import g

    from utk_curio.backend.app.datasets.application.catalog_service import (
        DatasetCatalogService,
    )

    if user is None:
        user = getattr(g, "user", None)

    def _param(name: str) -> str | None:
        value = params.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()[:_CATALOG_PARAM_MAX_CHARS]
        return None

    # No usage counts: a row shows none, and counting reads every dataflow of
    # the account.
    listing = DatasetCatalogService(user).list_catalog(
        dataflow_id=project_id,
        q=_param("q"),
        fmt=_param("format"),
        origin=_param("origin"),
        consumer_counts=False,
    )
    return _catalog_rows_of(listing.get("items") or [])


def dataset_loads(item: dict) -> dict:
    """What an agent is told of loading a Data Catalog listing's *item*, in
    each place it reads a dataset: ``loader``, the line that loads it by its
    id, and for a dataset of several files, all of which that line loads,
    ``files``: what reads each from what the line gives, with the file's name
    and label, and the call that loads one alone. Empty for one no line loads
    by its id."""
    from utk_curio.backend.app.datasets.domain.catalog_item import LOADED_VARIABLES, bundle_files, loader_line_by_id

    loader = loader_line_by_id(item)
    container, files = bundle_files(item) if loader else ("", [])
    if not files:
        return {"loader": loader} if loader else {}

    def quoted(value) -> str:
        return json.dumps(value, ensure_ascii=False)

    def read(file: dict) -> str:
        label = labels.fit(file.get("label"), _FILE_LABEL_MAX_CHARS)
        said = f"{LOADED_VARIABLES['bundle']}[{quoted(file['place'])}] {file['name']}"
        return f"{said} ({label})" if label else said

    listed = "; ".join(map(read, files[:_DATASET_FILES_MAX]))
    if len(files) > _DATASET_FILES_MAX:
        listed = agent_text.message("view-select.and-more", values=listed, more=len(files) - _DATASET_FILES_MAX)
    return {"loader": loader, "files": agent_text.message(
        "dataset.files", container=container, files=listed,
        alone=f"curio_load_data({quoted(item['id'])}, part={quoted(files[0]['name'])})",
    )}


def _catalog_rows_of(items) -> list[dict]:
    """Each item of a Data Catalog listing *items* as the catalog.search tool
    shows a row (:func:`_catalog_listing_rows`)."""
    rows = []
    for item in items:
        row = {
            "id": item.get("id"),
            "name": item.get("title"),
            "format": item.get("format"),
            "origin": item.get("origin"),
            "installed": bool(item.get("installed")),
            "description": (item.get("description") or "")[:_CATALOG_DESC_MAX_CHARS],
        }
        # dev/114 (DEC-072): a row whose data file the listing resolved (it
        # confined the file to the allowed read roots, the #143 chokepoint)
        # carries the domain's ONE loader recipe, by the dataset's id, which
        # the sandbox resolves at run time; the grounding gate checks against
        # the same listing, so a row here is grounded by construction. Never
        # the file's path on the server: it names the store of the account
        # that holds the dataset, the dataflow owner's for an editor, and a
        # Dataset Finder said it back to one (dev check of 11-30, side
        # finding 5).
        path = item.get("path")
        if isinstance(path, str) and path.strip():
            row.update(dataset_loads(item))
        rows.append(row)
    return rows


def _request_user():
    """The signed-in account the request runs as (``g.user``), as
    :func:`_catalog_listing_rows` reads it; None outside a request or with no
    one signed in."""
    from flask import g, has_app_context

    return getattr(g, "user", None) if has_app_context() else None


def _execute_scenarios_search(project_id: str, params: dict) -> tuple[str, str]:
    """``scenarios.search``: the Scenario Catalog's own listing, the one its
    drawer browses (``ScenarioCatalogService.list_catalog``), read as the
    signed-in account, as :func:`_catalog_listing_rows` reads the Data
    Catalog's. One row per scenario, never its project's graph preview, the
    first ``_SCENARIOS_SEARCH_MAX_ROWS`` with how many were left out
    (:func:`_cut`). The catalog is an account's, so a run with none is told
    so before anything is read."""
    from utk_curio.backend.app.scenario_catalog.service import ScenarioCatalogService

    user = _request_user()
    if user is None:
        return "error", agent_text.message("tools.scenarios-no-account")
    query = params.get("q")
    q = query.strip()[:_CATALOG_PARAM_MAX_CHARS] if isinstance(query, str) and query.strip() else None
    rows = [
        {
            "key": item["key"],
            "name": item["name"],
            "description": (item.get("description") or "")[:_CATALOG_DESC_MAX_CHARS],
            "project": item["project"]["name"],
            "nodeCount": item["nodeCount"],
            "inThisDataflow": item["project"]["id"] == project_id,
        }
        for item in ScenarioCatalogService(user).list_catalog(q=q).get("items") or []
    ]
    return "ok", _truncate(json.dumps(_cut("scenarios", rows, _SCENARIOS_SEARCH_MAX_ROWS), ensure_ascii=False))


def _whole_number(value: object) -> int | None:
    """*value* as a whole number, however a model wrote it (``5``, ``"5"``, or
    ``5.0``: Gemini's arguments carry every number as a float), or None."""
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _row_limit(value: object, bound: int) -> int:
    """A ``limit`` param as a row count from 1 to *bound*; *bound* when absent or not a whole number."""
    number = _whole_number(value)
    return bound if number is None else max(1, min(number, bound))


def _models_search_rows(user_key: str, params: dict, *, project_id: str | None = None, reader=None) -> list[dict]:
    """Bounded rows for ``models.search``: the first *limit* (at most
    ``_MODELS_SEARCH_MAX_ROWS``) of :func:`_models_search_all`."""
    return _models_search_all(user_key, params, project_id=project_id, reader=reader)[
        :_row_limit(params.get("limit"), _MODELS_SEARCH_MAX_ROWS)
    ]


def _models_search_all(user_key: str, params: dict, *, project_id: str | None = None, reader=None) -> list[dict]:
    """Every row ``models.search`` matches: the model packages a run of the
    dataflow loads (``packages.RunsPackages``; for an invited editor's run,
    ``askers.editors_store``, *reader* the asker a job names), the only
    models its node code runs, each with the line that loads it, and its
    labels up to ``_MODEL_LABELS_MAX``, with ``labelsElided`` when it has
    more.

    A thin wrapper over the packages domain (`ADR-AG-007`), which owns the
    listing and the loader line.
    """
    from utk_curio.backend.app.packages import service as packages

    query = params.get("q")
    needle = query.strip()[:_CATALOG_PARAM_MAX_CHARS].lower() if isinstance(query, str) and query.strip() else ""
    rows = []
    runs = packages.RunsPackages(user_key, project_id, agents_askers.editors_store(user_key, reader))
    for held in runs.models():
        manifest, block = held.manifest, held.manifest.model
        publisher = block.publisher or manifest.publisher
        haystack = " ".join([manifest.name, manifest.package_id, manifest.description, publisher]).lower()
        if needle and needle not in haystack:
            continue
        rows.append({
            "id": manifest.package_id,
            "name": manifest.name,
            "task": block.type,
            "runtime": block.runtime,
            "origin": "downloaded" if held.in_store else "shipped",
            "description": (manifest.description or "")[:_CATALOG_DESC_MAX_CHARS],
            **_cut("labels", list(block.labels), _MODEL_LABELS_MAX),
            "loader": packages.model_loader_line(manifest.package_id),
        })
    rows.sort(key=lambda row: (row["origin"] != "shipped", row["name"].lower()))
    return rows


def _execute_examples_read(user_key: str, project_id: str, params: dict) -> tuple[str, str]:
    """``examples.read``: the list of worked examples, or one by key.

    The project's spec decides what is left out, by the rule the per-run block
    follows (``excluded_by``): an evaluation project never shows the example it
    is scored against, nor one that shares part of it. A project with no saved
    spec leaves nothing out.
    """
    from utk_curio.backend.app.projects import storage as projects_storage

    key = params.get("key")
    if key is not None and not isinstance(key, str):
        return "error", agent_text.message("tools.example-key-invalid")
    exclude = worked_examples.excluded_by(projects_storage.read_spec(user_key, project_id))
    if not (key or "").strip():
        return "ok", _truncate(json.dumps({"examples": worked_examples.listing(exclude=exclude)}, ensure_ascii=False))
    try:
        example = worked_examples.find(key.strip(), exclude=exclude)
    except LookupError as exc:
        return "error", str(exc)
    return "ok", _truncate(worked_examples.shown(example))


# packages.catalog bounds (dev/84): mirrors the catalog.search posture —
# plenty for ranking, small enough to never crowd the context.
_PACKAGES_CATALOG_MAX_ROWS = 40
_PACKAGES_DESC_MAX_CHARS = 200
_PACKAGES_RESOLVE_MAX_DIRNAMES = 8


def _packages_catalog_rows(user_key: str, project_id: str, params: dict, reader=None) -> list[dict]:
    """Every package row the dev/84 read tool matches, each description
    bounded; the tool shows the first ``_PACKAGES_CATALOG_MAX_ROWS``. A thin
    wrapper over the packages domain's agent overview (`ADR-AG-007`: one
    truth, owned there), for an invited editor's run over what his runs can
    use (``askers.editors_store``, *reader* the asker a job names)."""
    from utk_curio.backend.app.packages import service as packages_services

    rows = packages_services.agent_catalog_overview(
        user_key, project_id, editor_key=agents_askers.editors_store(user_key, reader),
    )
    query = params.get("q")
    if isinstance(query, str) and query.strip():
        needle = query.strip().lower()[:_CATALOG_PARAM_MAX_CHARS]
        rows = [
            r for r in rows
            if needle in f"{r['dirName']} {r['packageId']} {r['name']} {r['description']}".lower()
        ]
    return [{**r, "description": r["description"][:_PACKAGES_DESC_MAX_CHARS]} for r in rows]


def _execute_packages_resolve(
    user_key: str, params: dict, project_id: str | None = None, reader=None,
) -> tuple[str, str]:
    """The dev/84 identify surface: real resolver output, never invented. For
    an invited editor's run (``askers.editors_store``, *reader* the asker a
    job names), over what his runs can use."""
    from utk_curio.backend.app.packages import service as packages_services

    dir_names = params.get("dirNames")
    if not isinstance(dir_names, list) or not dir_names or not all(
        isinstance(d, str) and d.strip() for d in dir_names
    ):
        return "error", agent_text.message("tools.dir-names-invalid")
    cleaned = [d.strip() for d in dir_names[:_PACKAGES_RESOLVE_MAX_DIRNAMES]]
    try:
        report = packages_services.agent_resolve_report(
            user_key, cleaned, project_id=project_id, editor_key=agents_askers.editors_store(user_key, reader),
        )
    except packages_services.PackageServiceError as exc:
        return "error", str(exc)
    return "ok", _truncate(json.dumps(report, ensure_ascii=False))


def _selections_outlined(node: dict) -> dict:
    """*node* as a read gives it whole: the selections agents made in its
    views (``metadata.sharedSelections``) each as its view, field and count,
    ``agentSelections``, never their values (``shared_selections.outline``)."""
    metadata = node.get("metadata")
    if not isinstance(metadata, dict) or shared_selections.KEY not in metadata:
        return node
    outlined = shared_selections.outline(metadata)
    node = {**node, "metadata": {key: value for key, value in metadata.items() if key != shared_selections.KEY}}
    if outlined:
        node["agentSelections"] = outlined
    return node


def _selections_outlined_in(spec: dict) -> dict:
    """*spec* with each of its nodes as :func:`_selections_outlined` gives it."""
    flow = spec.get("dataflow")
    if not isinstance(flow, dict) or not isinstance(flow.get("nodes"), list):
        return spec
    nodes = [_selections_outlined(node) if isinstance(node, dict) else node for node in flow["nodes"]]
    return {**spec, "dataflow": {**flow, "nodes": nodes}}


def node_as_read(node: dict) -> str:
    """*node* as node.read gives it: its JSON, with the agents' selections in
    its views outlined (:func:`_selections_outlined`), cut to the bound of a
    tool's result. view.picture gives a model that takes no pictures the
    same text."""
    return _truncate(json.dumps(_selections_outlined(node), ensure_ascii=False))


def _node_row(node: dict, goal_cap: int | None, *, lineage: bool = True, values: bool = True) -> dict:
    """One node as dataflow.read lists it, its goal cut to *goal_cap*
    characters. A read past the tool output bound sheds parts of it
    (:func:`_fit_projection`): with no *goal_cap* its goal, without *lineage*
    the nodes it was copied from, and without *values* its widgets, selection
    tags, agents' selections and settings."""
    from utk_curio.backend.app.execution.code_references import (
        effective_value,
        normalize_selections,
        normalize_widgets,
    )
    from utk_curio.backend.app.execution.node_names import saved_node_title

    content = str(node.get("content") or "")
    row: dict = {"id": node.get("id"), "type": node.get("type")}
    # The name the canvas shows it by, only when it has one.
    title = saved_node_title(node)
    if title:
        row["title"] = title
    if goal_cap is not None:
        row["goal"] = labels.fit(node.get("goal"), goal_cap)
    row["hasContent"] = bool(content.strip())
    row["contentChars"] = len(content)
    # A node pinned to the dataflow's dashboard is one of its tiles.
    if dashboards.is_pinned(node):
        row["pinned"] = True
    if values:
        # #662: the values its code reads through widget references, only
        # when there are some.
        widgets = normalize_widgets((node.get("metadata") or {}).get("widgets"))
        if widgets:
            row["widgets"] = [{"name": w["name"], "type": w["type"], "value": effective_value(w)} for w in widgets]
        # The selection tags its code reads as [!! selection <name> !!]: each
        # names its view and the column that identifies the view's rows. How
        # many ids each holds, never the ids (up to SELECTION_ID_CAP of them).
        selections = normalize_selections((node.get("metadata") or {}).get("selections"))
        if selections:
            row["selections"] = [
                {"name": tag["name"], "view": tag["node"],
                 # The view of that node it reads, an Autark node of several views.
                 **({"viewId": tag["view"]} if tag.get("view") else {}),
                 "column": tag["column"],
                 "selected": len(tag["ids"]) if "ids" in tag else tag["count"]}
                for tag in selections
            ]
        # The rows agents selected in its views for everyone (view.select):
        # each view's field and how many, never the values.
        outlined = shared_selections.outline(node.get("metadata"))
        if outlined:
            row["agentSelections"] = outlined
    # The node a copy was copied from, only for a copy.
    copied_from = (node.get("metadata") or {}).get("copiedFrom")
    if lineage and isinstance(copied_from, list) and copied_from:
        row["copiedFrom"] = [str(i) for i in copied_from]
    if values:
        # What its body's settings make it do, each only when it is not the
        # node's default: a Data Pool's conflict modes, a Simple View's image
        # column.
        row.update(node_settings.saved(node.get("metadata")))
    return row


def _scenario_rows(stripped: dict) -> list[dict]:
    """#662: the dataflow's scenarios, each with its scenario set's name
    ("set") and its parts as the Scenario Catalog's details list them
    (``scenario_parts``): its Scenario-specific nodes ("nodes"), its Shared
    context ("context") and its Shared outcomes ("outcomes"). They are read as
    a save keeps them, so a dataflow saved before sets reads with its sets and
    lists filled in. A scenario dragged in from another project also names
    where it came from (:func:`_scenario_sources`)."""
    from utk_curio.backend.app.projects.scenarios import kept_scenarios
    from utk_curio.backend.app.scenario_catalog.domain.parts import scenario_parts, spec_nodes_and_edges

    nodes, edges = spec_nodes_and_edges(stripped)
    scenarios, sets = kept_scenarios(stripped)
    set_names = {x["id"]: x["name"] for x in sets}
    sources = _scenario_sources([scenario["source"] for scenario in scenarios if "source" in scenario])
    rows = []
    for scenario in scenarios:
        parts = scenario_parts(scenario, nodes, edges, scenarios)
        row = {"id": scenario["id"], "name": scenario["name"], "color": scenario["color"]}
        if scenario.get("description"):
            row["description"] = scenario["description"]
        row = {
            **row,
            "set": set_names.get(scenario.get("set"), ""),
            "nodes": parts["nodes"],
            "context": parts["context"],
            "outcomes": parts["outcomes"],
        }
        source = scenario.get("source")
        if source is not None and (source["project"], source["scenario"]) in sources:
            row["source"] = sources[(source["project"], source["scenario"])]
        rows.append(row)
    return rows


def _scenario_sources(sources: list[dict]) -> dict[tuple[str, str], dict]:
    """Where each scenario dragged in from another project came from, by
    ``(projectId, scenarioId)``, the ids its ``source`` keeps: that project's
    and that scenario's names as they are now, ``{"project", "scenario"}``;
    ``{"project", "status": "scenario-gone"}`` when the project no longer holds
    the scenario; ``{"status": "project-gone"}`` when the project is gone or is
    neither the account's nor Curio's.

    Reads only the projects *sources* name, each once, as the signed-in
    account's catalog lists them (``listed_project``). dataflow.read runs on
    every turn, so with no source nothing is read, not even the request's
    account; with no signed-in account no source is named."""
    if not sources:
        return {}
    user = _request_user()
    if user is None:
        return {}
    from utk_curio.backend.app.projects.scenarios import scenario_summaries
    from utk_curio.backend.app.scenario_catalog.infrastructure import projects as scenario_projects

    held: dict[str, tuple[str, dict[str, str]] | None] = {}
    named: dict[tuple[str, str], dict] = {}
    for source in sources:
        project_id, scenario_id = source["project"], source["scenario"]
        if project_id not in held:
            try:
                row, spec, _is_example = scenario_projects.listed_project(user, project_id)
            except scenario_projects.ProjectNotFound:
                held[project_id] = None
            else:
                held[project_id] = (row.name, {s["id"]: s["name"] for s in scenario_summaries(spec)})
        project = held[project_id]
        if project is None:
            named[(project_id, scenario_id)] = {"status": "project-gone"}
        elif scenario_id in project[1]:
            named[(project_id, scenario_id)] = {"project": project[0], "scenario": project[1][scenario_id]}
        else:
            named[(project_id, scenario_id)] = {"project": project[0], "status": "scenario-gone"}
    return named


def dataflow_view(user_key: str, project_id: str, *, bound: int = TOOL_RESULT_MAX_CHARS) -> str | None:
    """The dataflow's graph as dataflow.read answers with it, as JSON text
    within *bound* characters, or None when the dataflow has no spec.

    It reads the dataflow as it is now (``dataflow_docs.read``): an open
    doc's changes, saved or not, over the spec file, which alone is read
    when no doc of it is open and its log holds nothing the file lacks. A
    chat's context takes its graph from here (``turns/canvas_context.py``),
    with the bound left in the run context, so the two read the same."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.read(user_key, project_id)
    if spec is None:
        return None
    return _graph_text(spec, user_key, project_id, bound)


def _graph_text(spec: dict, user_key: str, project_id: str, bound: int) -> str:
    """*spec*'s projection (:func:`_dataflow_projection`) as JSON text, its
    agent sections left out first."""
    from utk_curio.backend.app.agents.repositories import project_agents

    stripped = project_agents.strip_agent_state(spec)
    return json.dumps(_dataflow_projection(stripped, user_key, project_id, bound=bound), ensure_ascii=False)


def _dataflow_projection(stripped: dict, user_key: str, project_id: str, *,
                         bound: int = TOOL_RESULT_MAX_CHARS) -> dict:
    """Structure-first dataflow.read payload (dev/67-2).

    Edges are NEVER the truncation casualty: node content is elided to lengths
    (node.read serves any one node's content), goals are bounded, and the
    runtime journal's status map rides along so one call answers "what exists,
    how it is wired, what ran, what failed". A projection past *bound*
    sheds parts in a stated order (:func:`_fit_projection`), never its edges
    or its scenarios, so it is never cut mid-JSON.
    """
    from utk_curio.backend.app.execution import runtime_journal

    dataflow = stripped.get("dataflow") or {}
    nodes_raw = [n for n in dataflow.get("nodes") or [] if isinstance(n, dict)]
    edges = []
    for edge in dataflow.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        row = {"id": edge.get("id"), "source": edge.get("source"), "target": edge.get("target")}
        for key in ("sourceHandle", "targetHandle"):
            if edge.get(key) is not None:
                row[key] = edge.get(key)
        # dev/125 §3.6: the edge KIND, in the plan grammar's own vocabulary and
        # with its byte-absent default (present only when "interaction"). The
        # instruction tells the builder to re-read the graph and confirm the
        # topology before claiming a repair; without this the projection could
        # not show that the feedback edge it just asked for is in fact an
        # interaction edge, so the read-back was not executable — the same
        # DEC-063 defect the plan grammar had, one layer up.
        if plan_topology.is_interaction_edge(edge):
            row["kind"] = "interaction"
        edges.append(row)
    projection = {
        "name": dataflow.get("name"),
        "goal": dataflow.get("task"),
        "nodes": [_node_row(n, goal_cap=200) for n in nodes_raw],
        "edges": edges,
        "datasets": dataflow.get("datasets") or [],
        "runtime": runtime_journal.status_map(user_key, project_id),
    }
    scenarios = _scenario_rows(stripped)
    if scenarios:
        projection["scenarios"] = scenarios
    return _fit_projection(projection, nodes_raw, bound)


def _fit_projection(projection: dict, nodes_raw: list[dict], bound: int = TOOL_RESULT_MAX_CHARS) -> dict:
    """*projection* within *bound* characters, the tool output bound unless
    a caller names another (a chat's context names its own), its parts shed
    in this order, each only while it is still past the bound:

    1. node goals cut to 40 characters;
    2. the nodes a copy was copied from;
    3. node goals;
    4. the dataflow's datasets, each to its id;
    5. the nodes' widgets, selection tags and settings;
    6. the node rows past the bound, from the last, counted in
       ``nodesElided``: the edges still name each.

    node.read gives any one node whole. Its ``elided`` lists, in that order,
    a message for each part it shed. The edges and the scenarios are never
    shed, so a dataflow whose edges and scenarios alone pass the bound reads
    whole past it rather than cut mid-JSON."""
    elided: list[str] = []

    def over() -> bool:
        shown = {**projection, "elided": elided} if elided else projection
        return len(json.dumps(shown, ensure_ascii=False)) > bound

    if over():
        elided.append(agent_text.message("tools.goals-shortened"))
        projection["nodes"] = [_node_row(n, goal_cap=40) for n in nodes_raw]
    if over():
        elided.append(agent_text.message("tools.lineage-left-out"))
        projection["nodes"] = [_node_row(n, goal_cap=40, lineage=False) for n in nodes_raw]
    if over():
        elided.append(agent_text.message("tools.goals-left-out"))
        projection["nodes"] = [_node_row(n, goal_cap=None, lineage=False) for n in nodes_raw]
    if over():
        elided.append(agent_text.message("tools.datasets-shortened"))
        projection["datasets"] = [
            {"datasetId": d.get("datasetId")} if isinstance(d, dict) else d for d in projection["datasets"]
        ]
    if over():
        elided.append(agent_text.message("tools.values-left-out"))
        projection["nodes"] = [_node_row(n, goal_cap=None, lineage=False, values=False) for n in nodes_raw]
    if over():
        elided.append(agent_text.message("tools.nodes-left-out"))
        rows = projection["nodes"]
        # The most rows that fit, found by halving.
        low, high = 0, len(rows)
        while low < high:
            middle = (low + high + 1) // 2
            projection["nodes"], projection["nodesElided"] = rows[:middle], len(rows) - middle
            if over():
                high = middle - 1
            else:
                low = middle
        projection["nodes"], projection["nodesElided"] = rows[:low], len(rows) - low
    if elided:
        projection["elided"] = elided
    return projection


def _resolve_node_id(target: dict | None, params: dict) -> str | None:
    node_id = params.get("nodeId")
    if isinstance(node_id, str) and node_id:
        return node_id
    if isinstance(target, dict) and target.get("kind") == "node":
        return target.get("targetId")
    return None


#: node.history.read bounds: the newest entries a list shows, and the most of
#: one entry's code, and of the code it replaced, that a read gives.
_NODE_HISTORY_MAX_ENTRIES = 40
_NODE_HISTORY_CODE_MAX_CHARS = 12_000


def _cut_text(key: str, text: str, bound: int) -> dict:
    """``{key: the first *bound* characters of text}``, and, when it left
    characters out, ``{key}Elided``: how many, first, as :func:`_cut` says of
    rows."""
    payload: dict = {}
    if len(text) > bound:
        payload[f"{key}Elided"] = len(text) - bound
    payload[key] = text[:bound]
    return payload


def _history_row(record: dict) -> dict:
    """One entry of a node's history as node.history.read lists it: its id and
    parent, run or edit, an edit's label (whoever made it, or what it
    changed), who made it as the drawer names them (``by``), when it started
    and ended, the kinds of data it read and returned, and how long its code
    is."""
    from utk_curio.backend.app.projects.services import history_author

    edit = record.get("kind") == "edit"
    row: dict = {"id": record.get("id"), "parentId": record.get("parentId"), "kind": "edit" if edit else "run"}
    if edit and isinstance(record.get("label"), str):
        row["label"] = record["label"]
    by = history_author(record["by"]) if isinstance(record.get("by"), dict) else None
    if by:
        row["by"] = by
    code = record.get("code")
    return {
        **row,
        "startTime": record.get("startTime"),
        "endTime": record.get("endTime"),
        "inputs": record["inputs"] if isinstance(record.get("inputs"), list) else [],
        "outputs": record["outputs"] if isinstance(record.get("outputs"), list) else [],
        "codeChars": len(code) if isinstance(code, str) else 0,
    }


def _execute_node_history_read(spec: dict, target: dict | None, params: dict,
                               user_key: str = "", project_id: str = "") -> tuple[str, str]:
    """``node.history.read``: a node's entries, newest first, or with
    ``entryId`` that entry's code. A dataflow whose history the server keeps
    as points reads the node's entries there, named as its Provenance drawer
    names them (``projects/services.node_entries``); another reads the saved
    dataflow's ``nodeProvenance``, keyed by node id as a load keys it
    (``projects/node_provenance``, the twin of ``utils/nodeProvenanceKeys.ts``)."""
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.projects import services as projects_services
    from utk_curio.backend.app.projects.node_provenance import rekey_node_provenance

    node_id = _resolve_node_id(target, params)
    if not node_id:
        return "error", agent_text.message("tools.no-node-id")
    nodes = [n for n in (spec.get("dataflow") or {}).get("nodes") or [] if isinstance(n, dict)]
    node = next((n for n in nodes if n.get("id") == node_id), None)
    if node is None:
        return "error", agent_text.message("tools.node-not-in-spec", node_id=repr(node_id))
    if user_key and project_id and history.has_points(user_key, project_id):
        code = node.get("content") if isinstance(node.get("content"), str) else None
        found = projects_services.node_entries(user_key, project_id, node_id, code=code)["entries"]
    else:
        saved = spec.get("nodeProvenance")
        keyed = rekey_node_provenance(saved if isinstance(saved, dict) else {}, [str(n.get("id")) for n in nodes])
        found = keyed.get(node_id) or []
    records = sorted(
        (record for record in found if isinstance(record, dict)),
        key=lambda record: _whole_number(record.get("id")) or 0,
        reverse=True,
    )
    if not records:
        note = agent_text.message("tools.node-history-none", node_id=repr(node_id))
        return "ok", json.dumps({"nodeId": node_id, "entries": [], "note": note}, ensure_ascii=False)
    asked = params.get("entryId")
    if asked is None:
        rows = [_history_row(record) for record in records]
        return "ok", _truncate(json.dumps(
            {"nodeId": node_id, **_cut("entries", rows, _NODE_HISTORY_MAX_ENTRIES)}, ensure_ascii=False,
        ))
    entry_id = _whole_number(asked)
    record = next((r for r in records if entry_id is not None and _whole_number(r.get("id")) == entry_id), None)
    if record is None:
        return "error", agent_text.message("tools.node-history-no-entry", node_id=repr(node_id), entry_id=repr(asked))
    payload = {
        "nodeId": node_id,
        "entry": _history_row(record),
        **_cut_text("code", str(record.get("code") or ""), _NODE_HISTORY_CODE_MAX_CHARS),
    }
    # An edit whose parent does not hold the code it replaced holds it itself.
    if isinstance(record.get("before"), str):
        payload.update(_cut_text("before", record["before"], _NODE_HISTORY_CODE_MAX_CHARS))
    return "ok", _truncate(json.dumps(payload, ensure_ascii=False))


def _discovery_service():
    """The discovery service for the acting user.

    Thin wrapper over the discovery domain (`ADR-AG-007`), the same way
    ``_catalog_search_rows`` wraps the datasets one: the user rides the request
    context, and the service is the same one the Discovery Catalog pages use.
    """
    from flask import g

    return _discovery_service_as(getattr(g, "user", None))


def _discovery_service_as(user, *, store_reads=None):
    """The discovery service for *user*: the request's account, or the
    account a job's thread runs for, which no request names there (a Solve's
    ``acting_user``). Its reads of the account's store are made under
    *store_reads* when given: the lock a Solve batch's threads take around
    such reads (``SolveBatch.dataset_lookups``)."""
    from utk_curio.backend.app.discovery.service import DiscoveryService
    from utk_curio.backend.app.projects.services import _user_dir_key

    return DiscoveryService(_user_dir_key(user) if user is not None else None, user=user, store_reads=store_reads)


def _portal_rows(sources) -> list[dict]:
    """The portals among *sources*: what a search asks over the network. A
    storage or a service source declares what it holds, so a search of it asks
    no one, and a model source adds models, not data."""
    return [s for s in sources or [] if s.get("kind") not in ("storage", "service", "model")]


def _offered_resources(source: dict) -> list[dict]:
    """The resources *source*, a row of the roster, declares that an agent may
    find and propose to add, as its manifest says
    (``DiscoverySourceManifest.offered_to_agents``): a service's whose add
    requires no answer of a person. The others are added from their source's
    page in the Discovery Catalog, where a row is narrowed and an area set.
    Each as an agent reads it: its id, its name and, of an endpoint, what its
    request answers with and where it lies (``content.ENDPOINT_FIELDS``)."""
    return [
        {"resourceId": resource.get("resourceId"), "name": resource.get("name"),
         **agents_content.endpoint_fields(resource)}
        for resource in source.get("resources") or [] if resource.get("offeredToAgents")
    ]


def _discovery_source_rows() -> list[dict]:
    """The roster: every portal, then every service that declares something an
    agent may propose to add, with those resources. Disk only - no portal is
    contacted."""
    sources = _discovery_service().list_catalog().get("sources") or []
    rows = [_discovery_source_row(source) for source in _portal_rows(sources)]
    for source in sources:
        offered = _offered_resources(source)
        if offered:
            rows.append({**_discovery_source_row(source), **_cut("resources", offered, _DISCOVERY_MAX_ROWS)})
    return rows


def _discovery_offers(*, user=None) -> list[dict]:
    """What each service of the roster offers (:func:`_offered_resources`), by
    the id the roster keys it by, read as *user* when given (a job's thread),
    else as the request's account: for a run that calls no tool, whose one
    search holds all that it needs. What a source declares is found only when
    it says every word of a search. Disk only."""
    service = _discovery_service_as(user if user is not None else _request_user())
    offers = [(source.get("dirName"), _offered_resources(source)) for source in _listed_sources(service)]
    return [
        {"sourceId": source_id, **_cut("resources", offered, _DISCOVERY_MAX_ROWS)}
        for source_id, offered in offers if offered
    ]


def _credential_said(auth: dict) -> str:
    """What an agent reads of the credential a source takes, *auth* its row's:
    in words, never the credential. Words, since an agent took a plain yes,
    of a source that needs none, for a credential the account holds. One that
    reads ``missing`` can say the source is unusable instead of proposing
    it."""
    if auth.get("present"):
        return "in place"
    return "missing" if auth.get("required") else "none needed"


def _discovery_source_row(source: dict) -> dict:
    """What an agent reads of a *source* of the roster."""
    return {
        "sourceId": source.get("dirName"),
        "name": source.get("name"),
        "provider": source.get("provider"),
        "publisher": source.get("publisher"),
        "description": (source.get("description") or "")[:_DISCOVERY_DESC_MAX_CHARS],
        "formats": (source.get("capabilities") or {}).get("formats") or [],
        "searchable": bool((source.get("capabilities") or {}).get("search")),
        "credential": _credential_said(source.get("auth") or {}),
    }


def _discovery_search_rows(params: dict, *, user=None, store_reads=None) -> tuple[list[dict], list[dict]]:
    """The rows a discovery.search with *params* answers, and the sources that
    did not answer, searched as *user* when given (a job's thread), else as
    the request's account, its reads of what the account holds made under
    *store_reads* when given (:func:`_discovery_service_as`). Each row names
    its source by the id the roster keys it by (``discovery.sources``'
    ``sourceId``, its id with its major): the search names it by its
    manifest's id alone, which no roster lookup, describe or download takes,
    so a candidates row copied from a search lost its coordinate. A service is
    searched for what an agent may propose to add of it alone
    (``offered_to_agents``), and an endpoint's row says what its request
    answers with and where it lies (``content.ENDPOINT_FIELDS``)."""
    def _param(name: str) -> str | None:
        value = params.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()[:_CATALOG_PARAM_MAX_CHARS]
        return None

    service = (
        _discovery_service() if user is None and store_reads is None
        else _discovery_service_as(user if user is not None else _request_user(), store_reads=store_reads)
    )
    query = _param("q") or ""
    source_id = _param("sourceId")
    fmt = _param("format")
    if source_id:
        from utk_curio.backend.app.discovery.domain.errors import DiscoveryError

        try:
            manifest = service.get_manifest(source_id)
            portal = not (manifest.is_storage or manifest.is_service or manifest.is_model)
            offered = manifest.is_service and manifest.offered_to_agents()
        except DiscoveryError:
            # The search below says what is wrong with it.
            portal, offered = True, False
        if portal:
            payload = service.search_source(
                source_id, q=query, fmt=fmt, limit=_DISCOVERY_MAX_ROWS
            )
        elif offered:
            payload = service.search_all(
                q=query, fmt=fmt, limit=_DISCOVERY_MAX_ROWS, source=manifest.dir_name, include_storage=False
            )
        else:
            return [], [{"sourceId": source_id, "status": "unsupported"}]
    else:
        payload = service.search_all(
            q=query, fmt=fmt, limit=_DISCOVERY_MAX_ROWS, include_storage=False
        )
    roster_ids = _roster_ids(service)
    rows = []
    # The rows only their source's words find come after as many as were asked
    # for, and are at most as many again (``DiscoveryService.search_all``).
    for row in (payload.get("resources") or [])[:2 * _DISCOVERY_MAX_ROWS]:
        rows.append(
            {
                "sourceId": roster_ids.get(row.get("sourceId")) or row.get("sourceId"),
                "sourceName": row.get("sourceName"),
                "resourceId": row.get("resourceId"),
                "name": row.get("name"),
                "publisher": row.get("publisher"),
                "description": (row.get("description") or "")[:_DISCOVERY_DESC_MAX_CHARS],
                "formats": row.get("formats") or [],
                "updatedAt": row.get("updatedAt"),
                "alreadyInDataCatalog": bool(row.get("alreadyHeldDatasetId")),
                **agents_content.endpoint_fields(row),
            }
        )
    # The per-source statuses ride along: a model told that one portal did not
    # answer can say so, instead of reporting a short list as the whole truth.
    return rows, [
        {"sourceId": roster_ids.get(leg.get("sourceId")) or leg.get("sourceId"), "status": leg.get("status")}
        for leg in (payload.get("sources") or [])
        if leg.get("status") != "ok"
    ]


def _listed_sources(service) -> list[dict]:
    """The sources *service*'s roster lists; none when it cannot be read, so
    what a search found goes out all the same."""
    try:
        return service.list_catalog().get("sources") or []
    except Exception:  # noqa: BLE001 - a search's rows go out without what the roster adds to them
        return []


def _roster_ids(service) -> dict:
    """Each source's id with its major (``dirName``), the one the roster keys
    it by, by its manifest's id; empty when the roster cannot be read, so a
    search's rows keep the ids it gave them."""
    return {
        source.get("sourceId"): source.get("dirName")
        for source in _listed_sources(service) if source.get("sourceId") and source.get("dirName")
    }


def discovery_sources_contacted(params: dict) -> int:
    """How many portals a ``discovery.search`` with these params will contact.

    The budget is charged per portal, so a fan-out costs what it costs. Counted
    here rather than assumed to be one: charging a fan-out a single tick would
    let one tool call issue five requests against a budget of four. A search
    that asks no portal costs nothing: of a source that declares what it holds,
    or of one no search is made of. One whose source or roster cannot be read
    counts one, and never raises.
    """
    source_id = params.get("sourceId")
    try:
        service = _discovery_service()
        if isinstance(source_id, str) and source_id.strip():
            manifest = service.get_manifest(source_id.strip()[:_CATALOG_PARAM_MAX_CHARS])
            asks = manifest.capabilities.search and not (
                manifest.is_storage or manifest.is_service or manifest.is_model
            )
            return 1 if asks else 0
        return sum(
            1
            for s in _portal_rows(service.list_catalog().get("sources"))
            if (s.get("capabilities") or {}).get("search")
        )
    except Exception:  # noqa: BLE001 - a count must never fail a run
        return 1


def _execute_dashboard_read(spec: dict, user_key: str, project_id: str, reader) -> tuple[str, str]:
    """``dashboard.read``: the dashboard's tiles, as its page shows them
    (``dashboard_reads.read``)."""
    status, text = dashboard_reads.read(spec, user_key=user_key, project_id=project_id, reader=reader)
    return status, _truncate(text)


def _execute_dashboard_try(spec: dict, params: dict, user_key: str, project_id: str, reader) -> tuple[str, str]:
    """``dashboard.try``: the dashboard run with the call's control values as
    a viewer's run that keeps nothing, read tile by tile
    (``dashboard_tries.try_``)."""
    status, answer = dashboard_tries.try_(spec, params, user_key=user_key, project_id=project_id, reader=reader)
    return status, tried_text(answer) if isinstance(answer, dict) else _truncate(answer)


def _execute_node_output_read(spec: dict, target: dict | None, params: dict, user_key: str,
                              project_id: str, reader) -> tuple[str, str]:
    """``node.output.read``: its node's id checked against the dataflow, then
    what the node made, as its asker's canvas shows it (``node_outputs.read``).
    A call that names rows by a condition is the tool round's
    (``output_rows.execute``)."""
    node_id = _resolve_node_id(target, params)
    if not node_id:
        return "error", agent_text.message("tools.no-node-id")
    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    if not any(isinstance(n, dict) and n.get("id") == node_id for n in nodes):
        return "error", agent_text.message("tools.node-not-in-spec", node_id=repr(node_id))
    status, text = node_outputs.read(spec, node_id, user_key=user_key, project_id=project_id, reader=reader)
    return status, _truncate(text)


def execute_read_tool(
    tool_id: str, *, user_key: str, project_id: str, target: dict | None, params: dict, reader=None,
) -> tuple[str, str]:
    """Execute one granted read contract; returns ``(status, text)``, never
    raises (a tool failure is data the model recovers from, not a run error).

    Implementations stay domain-owned (`ADR-AG-007`): these are thin wrappers
    over the dataflow as it is now (``dataflow_docs.read``: a change nobody
    saved yet is in it, as in a chat's context) and the dev/67-2 runtime
    journal. Output is untrusted context data: bounded, and the dataflow
    read passes ``strip_agent_state`` so agent-private sections never enter
    model context (the rule-9 posture applies to tool output too).

    *reader* is the account the run asks for, which a job's thread names
    (its asker); else the request's account; with neither, no one, who reads
    no run's text. ``node.runtime.read`` hands it what a run printed only when
    it may read every dataset the run read (``execution/run_text.py``).
    """
    from utk_curio.backend.app.agents.repositories import project_agents
    from utk_curio.backend.app.collaboration import dataflow_docs

    try:
        # dev/67-4: the web tools need no project spec — handled first.
        if tool_id == "web.fetch":
            return _execute_web_fetch(params)
        if tool_id == "web.search":
            return _execute_web_search(params)
        # dev/84: the package tools read through the packages domain (which
        # does its own project/lockfile reads) — handled before the spec read.
        # The discovery tools read the discovery domain, which does its own
        # manifest reads - handled before the project spec read, like the
        # package tools below.
        if tool_id == "discovery.sources":
            return "ok", _truncate(
                json.dumps(_cut("sources", _discovery_source_rows(), _DISCOVERY_MAX_ROWS), ensure_ascii=False)
            )
        if tool_id == "discovery.search":
            rows, unavailable = _discovery_search_rows(params)
            payload = {"resources": rows}
            if unavailable:
                payload["unavailableSources"] = unavailable
            return "ok", _truncate(json.dumps(payload, ensure_ascii=False))
        if tool_id == "models.search":
            payload = _cut(
                "models", _models_search_all(user_key, params, project_id=project_id, reader=reader),
                _row_limit(params.get("limit"), _MODELS_SEARCH_MAX_ROWS),
            )
            return "ok", _truncate(json.dumps(payload, ensure_ascii=False))
        if tool_id == "examples.read":
            return _execute_examples_read(user_key, project_id, params)
        if tool_id == "packages.catalog":
            rows = _packages_catalog_rows(user_key, project_id, params, reader=reader)
            return "ok", _truncate(json.dumps(_cut("packages", rows, _PACKAGES_CATALOG_MAX_ROWS), ensure_ascii=False))
        if tool_id == "packages.resolve":
            return _execute_packages_resolve(user_key, params, project_id, reader)
        if tool_id == "scenarios.search":
            return _execute_scenarios_search(project_id, params)
        spec = dataflow_docs.read(user_key, project_id)
        if spec is None:
            return "error", agent_text.message("mint.no-saved-spec")
        if tool_id == "dataflow.read":
            include = params.get("include")
            if isinstance(include, list) and "content" in include:
                # The pre-dev/67-2 full dump, on request (large; may truncate).
                return "ok", _truncate(json.dumps(_selections_outlined_in(project_agents.strip_agent_state(spec)),
                                                  ensure_ascii=False))
            # Fit to the bound by the parts it sheds, never cut.
            return "ok", _graph_text(spec, user_key, project_id, TOOL_RESULT_MAX_CHARS)
        if tool_id == "node.read":
            node_id = _resolve_node_id(target, params)
            if not node_id:
                return "error", agent_text.message("tools.no-node-id")
            nodes = (spec.get("dataflow") or {}).get("nodes") or []
            node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == node_id), None)
            if node is None:
                return "error", agent_text.message("tools.node-not-in-spec", node_id=repr(node_id))
            return "ok", node_as_read(node)
        if tool_id == "node.runtime.read":
            from utk_curio.backend.app.execution import run_text, runtime_journal

            node_id = _resolve_node_id(target, params)
            if not node_id:
                return "error", agent_text.message("tools.no-node-id")
            nodes = (spec.get("dataflow") or {}).get("nodes") or []
            node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == node_id), None)
            if node is None:
                return "error", agent_text.message("tools.node-not-in-spec", node_id=repr(node_id))
            # dev/137: two origins describe two different things about one node
            # — what its CODE did and what its RENDER drew. The run leads when
            # there is one; a grammar node has only its render; and a code node
            # that also rendered carries both, because a run that passed can
            # still have drawn nothing (dev/136). Step 5.11: each as the asker
            # reads it, what it printed withheld when they may not read it.
            text = run_text.RunText(reader, store_key=user_key, dataflow_id=project_id)
            ran = runtime_journal.read_record(user_key, project_id, node_id)
            render = runtime_journal.read_render_record(user_key, project_id, node_id)
            if ran is None and render is None:
                return "ok", json.dumps(
                    {"nodeId": node_id, "status": "never-executed"}, ensure_ascii=False
                )
            text.prepare([ran, render])
            ran, render = text.shown(ran), text.shown(render)
            record = dict(ran or render or {})
            if ran is not None and render is not None:
                record["render"] = render
            executed_sha = record.get("executedCodeSha256")
            content = node.get("content")
            # A chart or a map nobody has written reports no content, whatever
            # it drew (``hook/useNodeState.ts``), and may hold an empty document.
            if ran is None and is_unwritten(content):
                content = ""
            current_sha = runtime_journal.normalized_code_sha256(str(content or ""))
            # Best-effort staleness signal: the run predates the current content.
            record["contentChangedSinceRun"] = bool(executed_sha) and executed_sha != current_sha
            return "ok", _truncate(json.dumps(record, ensure_ascii=False))
        if tool_id == "node.history.read":
            return _execute_node_history_read(spec, target, params, user_key, project_id)
        if tool_id == "dashboard.read":
            return _execute_dashboard_read(spec, user_key, project_id, reader)
        if tool_id == "dashboard.try":
            return _execute_dashboard_try(spec, params, user_key, project_id, reader)
        if tool_id == "node.output.read":
            return _execute_node_output_read(spec, target, params, user_key, project_id, reader)
        if tool_id == "catalog.search":
            rows = _catalog_listing_rows(user_key, project_id, params)
            return "ok", _truncate(json.dumps(_cut("datasets", rows, _CATALOG_SEARCH_MAX_ROWS), ensure_ascii=False))
        return "error", agent_text.message("tools.unknown-read-tool", tool_id=repr(tool_id))
    except Exception as exc:  # tool failures are data, never run errors
        return "error", agent_text.message("tools.tool-failed", exc=exc)


# web.fetch preview bound: enough to judge an API's shape, small enough to
# never crowd the context (the tool-result cap still applies on top).
_WEB_BODY_PREVIEW_MAX_CHARS = 4000
_WEB_SEARCH_MAX_ROWS = 8


def _execute_web_fetch(params: dict) -> tuple[str, str]:
    """dev/67-4 (DEC-053): one policy-gated fetch, framed as bounded data,
    whatever the page answered: its ``status`` says that. A call with no URL
    is ``refused`` for its params, and fetches nothing."""
    from utk_curio.backend.app.agents.infrastructure import egress

    url = params.get("url")
    if not isinstance(url, str) or not url.strip():
        return "refused", agent_text.message("tools.url-required")
    try:
        # Every key of the run's scope is out of the page before any cut of
        # it, fetch's or the preview's, so no cut keeps a part of one.
        result = egress.fetch(url.strip(), scope_keys=True, headers={"User-Agent": egress.USER_AGENT})
    except egress.EgressDeadlinePassed:
        return "error", agent_text.message("tools.request-past-deadline")
    except egress.EgressRefused as exc:
        return "error", f"{agent_text.message("tools.egress-refused")}: {exc}"
    except Exception as exc:
        return "error", agent_text.message("tools.endpoint-unreachable", exc=exc)
    return "ok", _truncate(json.dumps({
        "url": result.url,
        "finalUrl": result.final_url,
        "status": result.status,
        "contentType": result.content_type[:100],
        "bodyPreview": result.body[:_WEB_BODY_PREVIEW_MAX_CHARS],
        "truncated": result.truncated or len(result.body) > _WEB_BODY_PREVIEW_MAX_CHARS,
    }, ensure_ascii=False))


def _execute_web_search(params: dict) -> tuple[str, str]:
    """Web search - ``CURIO_SEARCH_URL`` is a URL template with ``{q}``
    (GET; any API key rides the URL) returning JSON. Unset, it falls back to
    :data:`DEFAULT_SEARCH_URL`, so search works without configuration.

    Accepted response shapes (dev/90 A3 — the common public search APIs over
    a plain keyed GET, so no provider server is ever required): a top-level
    list, or rows under ``results`` (SearXNG), ``organic_results`` (SerpAPI,
    SearchApi.io), ``items`` (Google Programmable Search), or
    ``web.results`` (Brave-shaped proxies); row fields ``title``,
    ``url|link|href``, ``snippet|content|description``. Header-authenticated
    APIs are NOT supported — the contract is key-in-URL, stated honestly.
    DuckDuckGo's ``RelatedTopics`` is handled too, since that is the default.
    Results flow through the egress policy either way; the provider host is
    trusted because configuration (or this module's default) named it, never
    because a model asked for it. A call with no query is ``refused`` for its
    params, and asks nothing; ``ok`` is a provider's answer of 200 with JSON,
    and any other answer an ``error``, whose words say what kind of failure it
    was and no part of the URL asked."""
    from urllib.parse import quote

    from utk_curio.backend.app.agents.infrastructure import egress

    query = params.get("q")
    if not isinstance(query, str) or not query.strip():
        return "refused", agent_text.message("tools.query-required")
    if search_provider() is None:
        return "error", agent_text.message("tools.search-not-configured", q="{q}")
    template = search_url()
    provider = egress.trusted_host_of(template)
    try:
        # dev/90 A2: the provider host is OPERATOR configuration, so it is
        # exempt from the address policy (a local SearXNG works); redirects
        # off it — and every web.fetch URL — keep the full default-deny gate.
        result = egress.fetch(
            template.replace("{q}", quote(query.strip())),
            trusted_host=provider,
            headers={"User-Agent": egress.USER_AGENT},
        )
    except egress.EgressDeadlinePassed:
        return "error", agent_text.message("tools.request-past-deadline")
    except egress.EgressRefused as exc:
        # The policy's words can name a host: where a redirect led, but never the provider's own.
        said = redact_text(str(exc), {"search-provider": provider[1]})
        return "error", f"{agent_text.message("tools.egress-refused")}: {said}"
    except Exception as exc:
        # Read by its kind, as /monitor's check reads it (:func:`web_search_outcome`).
        if service_checks.timed_out(exc):
            return "error", agent_text.message("tools.request-past-deadline")
        return "error", agent_text.message("tools.search-provider-failed")
    # A provider that limits a caller can answer with no results at all, such as
    # an empty 202 or a page of HTML: say so with its status, never as a JSON error.
    body = (result.body or "").strip()
    if not body:
        return "error", agent_text.message("tools.search-provider-empty", status=result.status)
    try:
        payload = json.loads(body)
    except ValueError:
        return "error", agent_text.message("tools.search-provider-not-json", status=result.status)
    if result.status != 200:
        return "error", agent_text.message("tools.search-provider-error", status=result.status)
    return search_answer(_search_rows_of(payload))


def search_answer(found: list | None) -> tuple[str, str]:
    """web.search's answer of the result rows *found*, as a provider gives
    them: the first :data:`_WEB_SEARCH_MAX_ROWS`, each its title, its URL and
    its snippet. The rows are read as they came; each field is out of every
    key of the run's scope before it is cut, so no cut keeps a part of one."""
    from utk_curio.backend.app.common import sink_keys

    keys = sink_keys.keys()
    rows = []
    for row in (found or [])[:_WEB_SEARCH_MAX_ROWS]:
        if not isinstance(row, dict):
            continue
        rows.append({
            "title": keys(str(row.get("title") or ""))[:160],
            "url": keys(str(row.get("url") or row.get("link") or row.get("href") or ""))[:300],
            "snippet": keys(str(row.get("snippet") or row.get("content")
                                or row.get("description") or ""))[:300],
        })
    return "ok", _truncate(json.dumps({"results": rows}, ensure_ascii=False))


#: Where ``web.search`` looks when the deployment names no provider.
#:
#: DuckDuckGo's Instant Answer API needs no key and no signup, so an install
#: nobody configured still has a working search tool. Two honest caveats: it
#: returns instant-answer topics rather than ranked web results, so coverage
#: is thinner than a real search API; and, like any default endpoint, a query
#: reaches a third party. That is narrower than it sounds - the tool runs only
#: when a user runs an agent that declares a search capability, never on its
#: own - but an operator who wants somewhere else (a local SearXNG, SerpAPI,
#: Google Programmable Search) sets ``CURIO_SEARCH_URL`` or
#: ``--agent-search-url``.
DEFAULT_SEARCH_URL = "https://api.duckduckgo.com/?q={q}&format=json&no_html=1"


def search_url() -> str:
    """The URL template ``web.search`` asks: ``CURIO_SEARCH_URL``, which
    ``--agent-search-url`` sets, else :data:`DEFAULT_SEARCH_URL`."""
    import os

    return os.environ.get("CURIO_SEARCH_URL") or DEFAULT_SEARCH_URL


def search_provider() -> str | None:
    """The host of the URL ``web.search`` asks, with ``:port`` when the URL
    names one, as ``/api/monitor`` and each skill evaluation's ``run.json``
    (``skill_eval_runner._search``) name it: nothing else of the URL, which
    can carry a provider's key. None when ``web.search`` can ask no URL: one
    with no ``{q}``, no host, a port that is not a number, or a scheme but
    http and https."""
    from utk_curio.backend.app.agents.infrastructure import egress

    template = search_url()
    if "{q}" not in template:
        return None
    try:
        provider = egress.trusted_host_of(template)
    except ValueError:
        # urllib reads the port only when asked, and raises on one that is
        # not a number.
        return None
    if provider is None or provider[0] not in egress.ALLOWED_SCHEMES:
        return None
    host, port = provider[1], provider[2]
    if ":" in host:
        host = f"[{host}]"
    return host if port is None else f"{host}:{port}"


def _search_rows_of(payload) -> list | None:
    """The result rows of one provider response."""
    if not isinstance(payload, dict):
        return payload if isinstance(payload, list) else None
    for key in ("results", "organic_results", "items"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    web = payload.get("web")
    if isinstance(web, dict) and isinstance(web.get("results"), list):
        return web["results"]
    related = payload.get("RelatedTopics")
    if isinstance(related, list):
        return _duckduckgo_rows(related)
    return None


def _duckduckgo_rows(related: list) -> list:
    """Flatten DuckDuckGo's ``RelatedTopics`` into the common row shape.

    The default provider answers in its own format: a flat list of
    ``{FirstURL, Text}``, interleaved with category groups that nest the same
    thing under ``{Name, Topics}``. One level of nesting is all the API
    produces, so this flattens exactly one level rather than recursing.

    ``Text`` is a single string that leads with the title, so it serves as
    both title and snippet; the title is clipped at the first sentence-like
    break so a card is not the whole paragraph twice over.
    """
    rows: list = []
    for entry in related:
        if not isinstance(entry, dict):
            continue
        nested = entry.get("Topics")
        if isinstance(nested, list):
            rows.extend(
                item for item in nested
                if isinstance(item, dict) and item.get("FirstURL")
            )
        elif entry.get("FirstURL"):
            rows.append(entry)
    out = []
    for row in rows:
        text = str(row.get("Text") or "")
        title = text.split(" - ", 1)[0] if " - " in text else text
        out.append({"title": title, "url": row.get("FirstURL"), "snippet": text})
    return out


#: What /monitor's status row searches for (:func:`web_search_outcome`): a
#: name every search provider knows, DuckDuckGo's instant answers among them,
#: so a provider that answers it with no rows is not searching.
STATUS_QUERY = "OpenStreetMap"


def web_search_outcome(*, seconds: float, request_fn, resolver) -> service_checks.Outcome:
    """web.search's provider asked once, as web.search asks it, within
    *seconds*, and its answer read as web.search reads it: /monitor's check of
    the agents' search. Online for a 200 whose JSON holds result rows; Offline
    for no answer or another status; Query issue for JSON web.search cannot
    read, or no rows. It sends Curio's user agent.

    *request_fn* and *resolver* are ``egress.fetch``'s, None for the network:
    every caller names them, so a test that forgot its fakes fails rather than
    asking a provider."""
    from urllib.parse import quote

    from utk_curio.backend.app.agents.infrastructure import egress

    template = search_url()
    if "{q}" not in template:
        # The agents' search cannot ask this URL either (search_provider).
        return service_checks.query_issue(service_checks.UNREADABLE)
    try:
        result = egress.fetch(
            template.replace("{q}", quote(STATUS_QUERY)),
            trusted_host=egress.trusted_host_of(template),
            headers={"User-Agent": service_checks.USER_AGENT},
            deadline_s=seconds,
            request_fn=request_fn,
            resolver=resolver,
        )
    except Exception as exc:  # noqa: BLE001 - every failure is an outcome, read by its kind alone
        return service_checks.network_outcome(exc)
    if result.status != 200:
        return service_checks.offline(service_checks.HTTP_STATUS, http_status=result.status)
    try:
        rows = _search_rows_of(json.loads((result.body or "").strip()))
    except (ValueError, RecursionError):
        # Not JSON, or JSON nested past what the parser reads.
        return service_checks.query_issue(service_checks.UNREADABLE)
    if rows is None:
        return service_checks.query_issue(service_checks.UNREADABLE)
    if not any(isinstance(row, dict) for row in rows):
        return service_checks.query_issue(service_checks.NO_RESULTS)
    return service_checks.online()
