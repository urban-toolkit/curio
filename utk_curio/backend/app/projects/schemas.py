from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, List

VALID_ACCENTS = {"peach", "sky", "mint", "lilac"}

#: Whose a dataflow is, as an answer names it (``ProjectSummary.owner``).
OWNER_CURIO = "curio"
OWNER_YOU = "you"


def _slugify(name: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", name.lower().strip())
    return re.sub(r"[\s_-]+", "-", slug)[:240]


def _refuse_scenario_conflicts(spec) -> None:
    """A spec whose ``dataflow.scenarios`` puts a node in two scenarios, or
    gives two scenarios one id, is refused (#662)."""
    from utk_curio.backend.app.projects.scenarios import scenario_conflicts

    conflicts = scenario_conflicts(spec)
    if conflicts:
        raise ValueError(" ".join(conflicts))


@dataclass
class OutputRef:
    node_id: str
    filename: str
    # Sandbox ``dataType`` (e.g. raster, dataframe) for extensionless DuckDB paths.
    data_type: Optional[str] = None
    # Producing node's friendly display label, resolved client-side. The save-time
    # installer titles the computed dataset with it instead of the raw generated
    # filename (see ``_auto_install_computed_outputs``).
    node_name: Optional[str] = None
    # Producing node's type slug (e.g. ``curio.builtin/autk-grammar``), attached
    # client-side so the computed dataset's manifest records producer lineage even
    # when the spec node lookup can't resolve it.
    node_type: Optional[str] = None
    # Whether something the output was made from changed since, as a canvas
    # opens with it (``runs/reopen.py``).
    stale: bool = False


@dataclass
class ProjectCreate:
    name: str
    spec: dict
    outputs: List[OutputRef] = field(default_factory=list)
    description: Optional[str] = None
    thumbnail_accent: str = "peach"
    #: The dataflow this one copies (Save a copy): a node whose output is the
    #: one that dataflow saved gets that saved output, whichever account owns
    #: it (``services._saved_outputs_to_copy``).
    copy_of: Optional[str] = None
    #: With it, the outputs the page that copies shows as up to date, whatever
    #: their nodes save: each its own runs computed comes too
    #: (``runs/reopen.copy_results``).
    results: List[OutputRef] = field(default_factory=list)

    def __post_init__(self):
        if not self.name or not self.name.strip():
            raise ValueError("name is required")
        _refuse_scenario_conflicts(self.spec)
        if self.thumbnail_accent not in VALID_ACCENTS:
            self.thumbnail_accent = "peach"
        self.outputs = [
            OutputRef(**o) if isinstance(o, dict) else o for o in self.outputs
        ]
        self.results = [
            OutputRef(**o) if isinstance(o, dict) else o for o in self.results
        ]
        if not isinstance(self.copy_of, str) or not self.copy_of:
            self.copy_of = None


@dataclass
class ProjectUpdate:
    spec: Optional[dict] = None
    outputs: Optional[List[OutputRef]] = None
    name: Optional[str] = None
    description: Optional[str] = None
    thumbnail_accent: Optional[str] = None
    #: The spec write counter this client last synced with (memo dev/124).
    #: ``None`` means "no opinion" and is never checked, which is how scripts,
    #: tests and internal callers keep working unchanged.
    base_revision: Optional[int] = None
    #: The hand-set categories (``categories.HAND_SECTIONS``), written into
    #: ``dataflow.categories``. ``None`` leaves them as they are.
    categories: Optional[dict] = None
    #: The dataflow's history alone, its sections as a spec holds them
    #: (``nodeProvenance``, ``dataflowProvenance``): what a tab bound to the
    #: dataflow's doc saves beside its outputs, never the dataflow, which the
    #: doc holds. Sent without a spec.
    history: Optional[dict] = None

    def __post_init__(self):
        if self.spec is not None:
            _refuse_scenario_conflicts(self.spec)
        if self.history is not None:
            from utk_curio.backend.app.projects.storage import HISTORY_KEYS

            if self.spec is not None:
                raise ValueError("send the history inside the spec, or the history alone")
            if not isinstance(self.history, dict) or not set(self.history) <= set(HISTORY_KEYS):
                raise ValueError(f"history holds only {' and '.join(HISTORY_KEYS)}")
        if self.thumbnail_accent and self.thumbnail_accent not in VALID_ACCENTS:
            self.thumbnail_accent = None
        if self.categories is not None:
            if not isinstance(self.categories, dict):
                raise ValueError("categories must be an object")
            from utk_curio.backend.app.projects.categories import normalize_hand

            self.categories = normalize_hand(self.categories)
        if self.outputs is not None:
            self.outputs = [
                OutputRef(**o) if isinstance(o, dict) else o for o in self.outputs
            ]


@dataclass
class ProjectSummary:
    id: str
    name: str
    slug: str
    description: Optional[str]
    thumbnail_accent: str
    spec_revision: int
    last_opened_at: Optional[str]
    created_at: str
    updated_at: str
    graph_preview: Optional[dict] = None
    #: Whose it is to whoever asks: :data:`OWNER_CURIO`, one of the dataflows
    #: Curio ships, which they open and copy, or :data:`OWNER_YOU`. ``None``
    #: for another account's, opened by its link.
    owner: Optional[str] = None
    #: ``{"source", "auto": {"tags", "data_type"}, "hand": {...}}`` - see
    #: ``projects/categories.py``.
    categories: dict = field(default_factory=dict)
    #: The spec's scenarios, ``{id, name, color, description?, nodes}`` each -
    #: see ``projects/scenarios.py``.
    scenarios: list = field(default_factory=list)
    #: A hosted guest's own new dataflow, kept until the server starts again
    #: (``visitor_copies.new_dataflow``), which no account saves.
    kept_for_visit: bool = False


@dataclass
class ProjectDetail(ProjectSummary):
    folder_path: str = ""
    spec: Optional[dict] = None
    outputs: List[OutputRef] = field(default_factory=list)
    # Computed outputs that could NOT be auto-installed on this save (e.g. the
    # artifact was missing at save time). Response-only, never persisted — lets
    # the client warn the user about a silently-skipped dataset.
    dataset_install_warnings: List[dict] = field(default_factory=list)
    # Why a copy's outputs did not come, where their files could not be
    # copied (Save a copy): said once, for the toast that says it is saved.
    files_not_copied: Optional[str] = None


@dataclass
class SaveBody:
    name: str
    spec: dict
    outputs: List[OutputRef] = field(default_factory=list)
    description: Optional[str] = None
    thumbnail_accent: str = "peach"


@dataclass
class LoadResponse:
    project: ProjectDetail
    spec: dict
    outputs: List[OutputRef] = field(default_factory=list)
