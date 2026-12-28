"""Catalog reads: facets, cards, definition bundles, materialized built-ins, and the three listings (global hub, My Imports, installed in project).

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import run_tools as agents_run_tools
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.domain import builtin
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.agents.domain import contracts
from utk_curio.backend.app.agents.domain.manifest import AGENT_CATEGORIES
from utk_curio.backend.app.agents.domain.manifest import AgentManifest
from utk_curio.backend.app.agents.domain.manifest import AgentManifestError
from utk_curio.backend.app.agents.domain.manifest import version_order
from utk_curio.backend.app.agents.repositories import catalog_settings
from utk_curio.backend.app.agents.repositories import imports
from utk_curio.backend.app.agents.repositories import project_agents
from utk_curio.backend.app.agents.repositories import publications
from utk_curio.backend.app.agents.repositories import storage
from utk_curio.backend.app.common.safe_paths import PathTraversalError
from utk_curio.backend.app.projects import storage as projects_storage


def agent_catalog_facets(cards: list[dict]) -> dict[str, dict[str, int]]:
    """Count a card list along the axes the browse page rails on.

    Mirrors ``datasets.domain.dedup.catalog_facets``: every key is seeded at
    zero so a rail renders a complete, stable set of rows rather than only the
    facets that happen to be populated, and the counts come from the same list
    the caller is about to return, never a second query.

    ``category`` is the manifest's own vocabulary. ``origin`` is provenance:
    an agent shipped with Curio, one published into the catalog, or one the
    user imported into their own account.
    """
    facets: dict[str, dict[str, int]] = {
        "category": {c: 0 for c in AGENT_CATEGORIES},
        "origin": {"builtin": 0, "published": 0, "imported": 0},
    }
    for card in cards:
        category = card.get("category")
        if category in facets["category"]:
            facets["category"][category] += 1
        if card.get("published"):
            facets["origin"]["published"] += 1
        elif card.get("imported"):
            facets["origin"]["imported"] += 1
        else:
            facets["origin"]["builtin"] += 1
    return facets


# ── the details window's three words ────────────────────────────────────────
# docs/AGENT-CATALOG.md, "The agents": what you ask an agent in chat (its
# purpose), the tools it uses there, and its modes, with who asks for each.

#: Who asks for what Solve and validate ask for (``content.SOLVE_CAPABILITIES``).
SOLVE = "Solve"
#: When the preamble and the instruction run. A mode's prompt runs when the
#: mode is asked for, and is named by the mode's label.
EVERY_CALL = "every call"
A_MESSAGE_YOU_TYPE = "a message you type"


def _shipped(m: AgentManifest) -> AgentManifest | None:
    """The manifest Curio ships that *m* is, or None for a definition someone
    else wrote, even one at a built-in's coordinate: the shipped manifest's
    words (its labels, its prompts' ``runs``, its ``catalog``) describe the
    built-in, not it."""
    if m.provenance.trust != "built-in":
        return None
    return builtin.get_builtin_manifest(m.dir_name)


def agent_tools(m: AgentManifest) -> list[dict]:
    """The tools *m* uses in a chat, ``{id, label}`` each: its grants, by their
    contracts' labels, what it reads before what it changes and what it
    proposes to install. A tool of a package its manifest names also has its
    ``package``, ``{dirName, name}``. A tool neither Curio nor a package that
    ships with it defines is never granted, so it is not listed."""
    held = agents_run_tools.held_by_agent(m)
    granted = [held[tool_id] for tool_id in tools.resolve_grants(m.tools, held)]
    granted.sort(key=lambda contract: contract.effect != "read")
    rows = []
    for contract in granted:
        row = {"id": contract.id, "label": contract.label or contract.id}
        if isinstance(contract, tools.PackageTool):
            row["package"] = {"dirName": contract.package.manifest.dir_name, "name": contract.package.manifest.name}
        rows.append(row)
    return rows


#: What an agent's chat holds of the tools of its dataflow's packages
#: (``run_tools``), as its details say it.
ALL_TOOLS, READ_TOOLS = "all", "reads"


def package_tools(m: AgentManifest) -> str | None:
    """Which tools of the packages its dataflow uses a chat of *m* holds
    beside its own: all of them, when *m* changes dataflows, else those that
    read. None for an agent with no chat."""
    if builtin.is_internal(m.dir_name) or not m.compatible_targets:
        return None
    return ALL_TOOLS if agents_run_tools.changes_dataflows(m) else READ_TOOLS


def agent_modes(m: AgentManifest) -> list[dict]:
    """What another agent, Solve or *m* itself can ask *m* to do, one entry
    per label: ``{label, capabilities, prompt, askedBy}``, in its manifest's
    order. ``prompt`` is the file the mode runs: its own, else the
    instruction.

    A built-in's modes are its labeled capabilities (``label`` in its shipped
    manifest): one it is never asked for by name has no label and is no mode.
    The labels of a definition Curio does not ship are not read, so each of
    its capabilities is a mode named by its id.
    """
    shipped = _shipped(m)
    labels = {c.id: c.label for c in shipped.capabilities if c.label} if shipped is not None else None
    modes: dict[str, dict] = {}
    for capability in m.capabilities:
        label = capability.id if labels is None else labels.get(capability.id)
        if not label:
            continue
        asset = m.prompts.get(capability.instruction or "instruction")
        mode = modes.setdefault(label, {
            "label": label,
            "capabilities": [],
            "prompt": asset.file if asset is not None else None,
            "askedBy": [],
        })
        mode["capabilities"].append(capability.id)
    roster = builtin.list_builtin_manifests()
    for mode in modes.values():
        mode["askedBy"] = _asked_by(m, mode["capabilities"], roster)
    return list(modes.values())


def _asked_by(m: AgentManifest, capabilities: list[str], roster: list[AgentManifest]) -> list[str]:
    """Who asks *m* for any of *capabilities*: *m* itself, through a
    ``delegatesTo`` entry naming it; then every other built-in whose entry
    covers one (an entry that names capabilities covers only those), in the
    roster's order (``catalog.order``); then Solve."""
    askers = [m, *(other for other in roster if other.agent_id != m.agent_id)]
    names = [
        asker.name for asker in askers
        if any(asker.delegates(m.agent_id, capability) for capability in capabilities)
    ]
    if any(capability in content.SOLVE_CAPABILITIES for capability in capabilities):
        names.append(SOLVE)
    return names


def prompt_runs(m: AgentManifest, modes: list[dict]) -> list[dict]:
    """When each of *m*'s prompt files runs, ``{path, runs}`` in its manifest's
    order: the preamble on every call, the instruction for a message you type
    (a helper has no chat), and each mode's prompt when the mode is asked for
    (*modes*, from :func:`agent_modes`). Any other prompt runs as its key says:
    a built-in's in its shipped manifest's words (``runs``), any other by the
    key itself. A shared prompt is listed by the file a bundle holds it as."""
    shipped = _shipped(m)
    variants = {key: a.runs for key, a in shipped.prompts.items() if a.runs} if shipped is not None else {}
    chats = shipped is None or shipped.catalog.listed
    mode_keys = {c.instruction for c in m.capabilities if c.instruction}
    runs: dict[str, list[str]] = {}

    def note(path: str, label: str | None) -> None:
        labels = runs.setdefault(path, [])
        if label and label not in labels:
            labels.append(label)

    for key, asset in m.prompts.items():
        if key == "system":
            note(asset.file, EVERY_CALL)
        elif key == "instruction":
            note(asset.file, A_MESSAGE_YOU_TYPE if chats else None)
        else:
            note(asset.file, None if key in mode_keys else variants.get(key, key))
    for mode in modes:
        if mode["prompt"] is not None:
            note(mode["prompt"], mode["label"])
    return [{"path": path, "runs": labels} for path, labels in runs.items()]


def _manifest_to_card(
    m: AgentManifest,
    *,
    scope: str,
    imported: bool,
    installed_in_project: bool,
    published: bool = False,
    publishable: bool = False,
    requires_agents: list[dict] | None = None,
) -> dict:
    """Serialize a definition to the camelCase card the drawer consumes.

    ``requires_agents`` (dev/106) is the server-resolved hard-dependency list
    (``_requires_agents_rows``) so the drawer can disclose what an Install
    adds without re-deriving it; absent → ``[]``."""
    modes = agent_modes(m)
    return {
        "id": m.agent_id,
        "version": m.version,
        "dirName": m.dir_name,
        "name": m.name,
        "category": m.category,
        "purpose": m.purpose,
        "capabilities": m.capability_ids,
        # The details window's Tools, Modes (who asks) and Prompts.
        "tools": agent_tools(m),
        "packageTools": package_tools(m),
        "modes": modes,
        "promptRuns": prompt_runs(m, modes),
        "hooks": [t.kind for t in m.compatible_targets],
        "provenance": {"publisher": m.provenance.publisher, "trust": m.provenance.trust},
        "imported": imported,
        "installedInProject": installed_in_project,
        "published": published,
        "publishable": publishable,
        "scope": scope,
        "requiresAgents": list(requires_agents or []),
        # An internal built-in runs only as a delegate; no listing shows one.
        "inCatalog": not builtin.is_internal(m.dir_name),
    }


def _requires_agents_rows(user_key: str, m: AgentManifest, installed: set[str]) -> list[dict]:
    """dev/106: one row per DIRECT hard dependency of *m* — ``{id, name, coord,
    installedInProject, visible}``. ``coord``/``name`` fall back to the id when
    the dependency is visible nowhere (the drawer says so; install refuses)."""
    rows: list[dict] = []
    for agent_id in m.requires_agents:
        coord, dep = delegation.find_visible(user_key, agent_id)
        rows.append({
            "id": agent_id,
            "name": dep.name if dep is not None else agent_id,
            "coord": coord,
            "visible": dep is not None,
            "installedInProject": coord in installed if coord else False,
        })
    return rows


def _required_present(project_id: str | None, installed: set[str], imported: set[str]) -> set[str]:
    """The agents a card's required agents are looked for in: the dataflow's
    lockfile, or, for a dataflow not saved yet, the account's imports, which
    its first save puts in it (``lifecycle.seed_spec_with_imported_agents``)
    and which its drawer and palette list."""
    return installed if project_id else imported


def _resolve_definition(user_key: str, coord: str) -> AgentManifest | None:
    """Resolve a coordinate's canonical metadata.

    An **owned/imported** store definition (trust != ``built-in``) is the
    authority for its coordinate: it may deliberately shadow a built-in id.
    Otherwise the **shipped manifest** (``agents/``) wins, so evolving built-in
    metadata (e.g. a widened ``compatibleTargets``) always takes effect even
    when a stale copy was materialized into the store by an earlier install.
    Falls back to the store copy, then the published catalog. (Runtime prompt
    bytes are resolved separately by ``_resolve_instruction_text``, still
    store-first.)
    """
    store_m = storage.load_installed_agent_definition(user_key, coord)
    if store_m is not None and store_m.provenance.trust != "built-in":
        return store_m
    builtin_m = builtin.get_builtin_manifest(coord)
    if builtin_m is not None:
        return builtin_m
    if store_m is not None:
        return store_m
    return publications.get_published_manifest(coord)


def builtin_definition_bundle(coord: str) -> dict | None:
    """A built-in's ``{manifest, prompts}`` straight from its shipped folder,
    without materializing anything into a store, as an export or an install's
    copy carries it (``builtin.exported_manifest``): no field only Curio's
    own agents use, and the shared preamble as a file of its own."""
    raw = builtin.manifest_dict(coord)
    if raw is None:
        return None
    manifest = builtin.exported_manifest(raw)
    prompts: dict[str, str] = {}
    for key, asset in manifest["prompts"].items():
        text = builtin.read_prompt_text(coord, key)
        if text is not None:
            prompts[asset["path"]] = text
    return {"manifest": manifest, "prompts": prompts}


def read_definition_bundle_anywhere(user_key: str, coord: str) -> dict | None:
    """The exportable definition of *coord* from wherever it is (#275).

    ``GET /api/agents/definitions/<coord>`` read the user store only, so
    "View details -> Export" on the Agent Catalog page - which lists the whole
    roster and the shared catalog - failed for any agent this account had not
    imported or installed, including every built-in. The precedence here is
    :func:`_resolve_definition`'s: an owned import shadows everything, then
    the shipped folder (so a stale materialized copy does not win over the
    current prompts), then a built-in's store copy, then the published catalog.
    """
    try:
        store = storage.read_definition_bundle(user_key, coord)
    except (AgentManifestError, PathTraversalError):
        # A name no agent directory can have: no definition in the store.
        store = None
    if store is not None:
        trust = ((store.get("manifest") or {}).get("provenance") or {}).get("trust")
        if trust != "built-in":
            return store
    roster = builtin_definition_bundle(coord)
    if roster is not None:
        return roster
    if store is not None:
        return store
    try:
        return storage.read_definition_bundle_from_dir(publications.published_agent_dir(coord))
    except (AgentManifestError, PathTraversalError):
        return None


def _require_definition(user_key: str, coord: str) -> AgentManifest:
    m = _resolve_definition(user_key, coord)
    if m is None:
        raise AgentServiceError(f"no agent definition {coord!r} available", 404)
    return m


def _copy_published(user_key: str, coord: str, *, newer_than: str | None = None) -> None:
    """Copy a published definition into the user store, stamped ``global``
    trust: it came from the Global Catalog, so it runs from the adder's own
    copy after its publisher unpublishes it (#438), the way a shared dataset
    or node package does, and it is never this account's to publish. A page
    it names as Curio's (``curio:<path>``) stays a name, read from Curio's
    agent text, as in the publisher's copy.

    With *newer_than*, the version of an earlier copy, the published one
    replaces that copy only when its version is newer: one ``<id>@<major>``
    holds one version, so a new release of the same major reaches the adder.

    Called only by :func:`_materialize_definition`, under the account's
    lock, and written as a built-in's copy is (:func:`_write_copy`)."""
    try:
        bundle = storage.read_definition_bundle_from_dir(
            publications.published_agent_dir(coord), carry_shared=False,
        )
    except (AgentManifestError, PathTraversalError):
        return
    if bundle is None:
        return
    manifest = dict(bundle["manifest"])
    if newer_than is not None and version_order(str(manifest.get("version", ""))) <= version_order(newer_than):
        return
    manifest["provenance"] = {**(manifest.get("provenance") or {}), "trust": "global"}
    _write_copy(user_key, coord, manifest, bundle["prompts"])


def _write_copy(user_key: str, coord: str, manifest: dict, files: dict[str, str]) -> None:
    """Write *coord*'s copy into the account's store whole
    (``storage.write_definition_atomic``), in place of the folder there if
    there is one: a copy of an agent Curio ships and a copy of a published
    one alike. The caller holds the account's lock (``storage.writing``)
    across its look at the store and this write, so no other write of the
    store comes between them."""
    storage.write_definition_atomic(
        user_key, coord, manifest, files,
        replace=storage.agent_definition_dir(user_key, coord).exists(),
    )


def _materialize_definition(user_key: str, coord: str) -> None:
    """Write an added agent's bytes (manifest + prompt assets) into the user
    store, so it is self-contained and runs from its own on-disk assets: a
    built-in's from its shipped folder, as an export carries it
    (:func:`builtin_definition_bundle`), a published one's from the Global
    Catalog (:func:`_copy_published`).

    Heals stale copies (memo dev/44): a built-in store copy that predates a
    shipped asset (e.g. the pre-dev/38 missing system preamble) is rewritten to
    the current shipped set on the next install/import, idempotently. An
    earlier copy of a published one is replaced when the publication's version
    is newer, and an owned import deliberately shadowing a built-in coord keeps
    its own bytes.

    Each copy lands whole (:func:`_write_copy`), so a request that reads the
    store meanwhile, such as the agents listing a page asks for while a first
    visit adds the default agents, finds no copy, the old one or the new one,
    never a part of one. All of it runs under the account's lock
    (``storage.writing``), in every backend process, so two of these at once
    never rewrite one copy together."""
    with storage.writing(user_key):
        existing = storage.load_installed_agent_definition(user_key, coord)
        if existing is not None and existing.provenance.trust == "global":
            _copy_published(user_key, coord, newer_than=existing.version)
            return
        if existing is not None and existing.provenance.trust != "built-in":
            return  # owned/imported shadow: its bytes are authoritative
        bundle = builtin_definition_bundle(coord)
        if bundle is None:
            if existing is None:
                _copy_published(user_key, coord)
            return
        manifest, files = bundle["manifest"], bundle["prompts"]
        if existing is not None:
            base = storage.agent_definition_dir(user_key, coord)
            declared = manifest["prompts"]
            complete = set(existing.prompts) == set(declared) and all(
                (base / asset["path"]).is_file() for asset in declared.values()
            )
            if complete:
                # Completeness isn't freshness (dev/60): a shipped prompt UPDATE
                # must reach the materialized copy too, so rewrite on byte drift.
                fresh = all(
                    (base / asset["path"]).read_text(encoding="utf-8") == files.get(asset["path"], "")
                    for asset in declared.values()
                )
                if fresh:
                    return  # matches the shipped asset set AND bytes
        if builtin.read_prompt_text(coord, "instruction") is None:
            return  # prompt file missing: leave the built-in fallback to handle runtime
        # Every prompt the manifest declares: the preamble, the instruction, and
        # each mode's own.
        _write_copy(user_key, coord, manifest, files)


# ── read ────────────────────────────────────────────────────────────────────
def list_global_catalog(user_key: str, project_id: str | None = None, *,
                        spec_key: str | None = None) -> list[dict]:
    """The Global Catalog: the built-in agent definitions available to import/install.

    *spec_key* is the storage key of the dataflow *project_id* names, which
    says what is in it: its owner's, for an editor the owner invited."""
    imported = imports.load_imported_agents(user_key)
    installed: set[str] = set()
    if project_id:
        spec = projects_storage.read_spec(spec_key or user_key, project_id)
        if spec is not None:
            installed = set(project_agents.project_agents(spec))
    present = _required_present(project_id, installed, imported)
    # Global Catalog = shipped cards ∪ published definitions (published wins on dupes).
    by_dir: dict[str, tuple[AgentManifest, bool]] = {}
    for m in builtin.list_builtin_manifests():
        if not builtin.is_internal(m.dir_name):
            by_dir[m.dir_name] = (m, False)
    for m in publications.list_published():
        by_dir[m.dir_name] = (m, True)
    return [
        _manifest_to_card(
            m,
            scope="browse",
            imported=dir_name in imported,
            installed_in_project=dir_name in installed,
            published=published,
            requires_agents=_requires_agents_rows(user_key, m, present),
        )
        for dir_name, (m, published) in sorted(by_dir.items())
    ]


def list_my_imports(user_key: str, project_id: str | None = None, *,
                    spec_key: str | None = None) -> list[dict]:
    """Account "My Imports": each imported coordinate whose definition resolves.

    With *project_id*, ``installedInProject`` is read from the project's
    lockfile — the same single source of truth the Global scope uses (memo
    dev/47; previously hardcoded False, so an installed agent's row could
    show an active Install on this tab). *spec_key* is the storage key of
    that dataflow, its owner's for an editor the owner invited."""
    imported = imports.load_imported_agents(user_key)
    installed: set[str] = set()
    if project_id:
        spec = projects_storage.read_spec(spec_key or user_key, project_id)
        if spec is not None:
            installed = set(project_agents.project_agents(spec))
    present = _required_present(project_id, installed, imported)
    out: list[dict] = []
    for coord in sorted(imported):
        m = None if builtin.is_internal(coord) else _resolve_definition(user_key, coord)
        if m is None:
            continue
        # Publishable only when it is an owned imported definition (trust=imported) —
        # never a built-in, even after its bytes are materialized into the store.
        out.append(
            _manifest_to_card(
                m,
                scope="imports",
                imported=True,
                installed_in_project=coord in installed,
                published=publications.is_published(coord),
                publishable=(m.provenance.trust == "imported"),
                requires_agents=_requires_agents_rows(user_key, m, present),
            )
        )
    return out


def solve_runs(user_key: str, m: AgentManifest) -> list[str]:
    """The agents *m*'s Solve runs, by name, in the order Solve asks for them
    (``content.SOLVE_CAPABILITIES``): the visible definitions its
    ``delegatesTo`` hands those capabilities to."""
    entries = delegation.visible_capability_entries(user_key, m)
    names: list[str] = []
    for capability in content.SOLVE_CAPABILITIES:
        name = next((n for c, n in entries if c == capability), None)
        if name and name not in names:
            names.append(name)
    return names


def choosable_agents(user_key: str) -> list[dict]:
    """The agents whose LLM configuration this account may choose: the catalog
    cards, the published definitions and the account's imports, one row
    (``{id, name, category, capabilities}``) per agent id, since a choice
    covers every version. An agent with Solve also lists the agents its Solve
    runs (``solveRuns``). Never an internal built-in, which always runs on
    its caller's."""
    internal = builtin.internal_agent_ids()
    rows: dict[str, dict] = {}

    def _add(m: AgentManifest) -> None:
        if m.agent_id in internal or m.agent_id in rows:
            return
        row = {"id": m.agent_id, "name": m.name, "category": m.category,
               "capabilities": list(m.capability_ids)}
        if content.ORCHESTRATE_CAPABILITY in m.capability_ids:
            row["solveRuns"] = solve_runs(user_key, m)
        rows[m.agent_id] = row

    for m in builtin.list_builtin_manifests():
        _add(m)
    for m in publications.list_published():
        _add(m)
    for coord in sorted(imports.load_imported_agents(user_key)):
        m = None if builtin.is_internal(coord) else _resolve_definition(user_key, coord)
        if m is not None:
            _add(m)
    return sorted(rows.values(), key=lambda row: (row["name"].casefold(), row["id"]))


def list_installed_in_project(user_key: str, project_id: str) -> list[dict]:
    """The project's installed templates from its ``dataflow.agents`` lockfile."""
    spec = projects_storage.read_spec(user_key, project_id)
    if spec is None:
        raise AgentServiceError(f"project {project_id!r} has no spec", 404)
    imported = imports.load_imported_agents(user_key)
    installed = set(project_agents.project_agents(spec))
    out: list[dict] = []
    for coord in project_agents.project_agents(spec):
        m = None if builtin.is_internal(coord) else _resolve_definition(user_key, coord)
        if m is None:
            continue
        out.append(
            _manifest_to_card(
                m, scope="installed", imported=coord in imported, installed_in_project=True,
                requires_agents=_requires_agents_rows(user_key, m, installed),
            )
        )
    return out


def catalog_settings_listing(user_key: str) -> list[dict]:
    """Every catalog setting: its schema and default, the account's value, and
    each agent and capability that reads it. Account-level and independent of
    cards: internal agents are listed as readers, and nothing here depends on
    what a project installed."""
    readers = _settings_readers(user_key)
    stored = catalog_settings.stored_values(user_key)
    current = catalog_settings.values(user_key)
    return [
        {
            "key": key,
            "label": setting.label,
            "description": setting.description,
            "schema": setting.schema,
            "default": setting.default,
            "value": current[key],
            "isDefault": key not in stored,
            "readBy": readers.get(key, []),
        }
        for key, setting in contracts.CATALOG_SETTINGS.items()
    ]


def _settings_readers(user_key: str) -> dict[str, list[dict]]:
    """Setting key to the ``{agentId, agentName, capability, internal}`` entries
    that read it, over the built-ins and the account's own definitions. A
    ``capability`` of ``None`` means every run of the agent."""
    manifests = list(builtin.list_builtin_manifests())
    for coord in sorted(imports.load_imported_agents(user_key)):
        m = _resolve_definition(user_key, coord)
        if m is not None and m.provenance.trust != "built-in":
            manifests.append(m)
    readers: dict[str, list[dict]] = {}
    for m in manifests:
        declared = [(None, key) for key in m.inputs_required_config] + [
            (cap.id, key) for cap in m.capabilities for key in cap.required_config
        ]
        for capability, key in declared:
            readers.setdefault(key, []).append({
                "agentId": m.agent_id,
                "agentName": m.name,
                "capability": capability,
                "internal": builtin.is_internal(m.dir_name),
            })
    return readers
