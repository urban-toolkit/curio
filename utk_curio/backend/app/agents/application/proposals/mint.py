"""Minting proposals from tool params: node content, dataset/package/project installs, package drafts, node create, row access.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import contextlib
import uuid

from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import source_grounding
from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.agents.domain import dashboards
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.domain import map_edits
from utk_curio.backend.app.agents.domain import node_settings
from utk_curio.backend.app.agents.domain import widget_grammar
from utk_curio.backend.app.agents.domain.counts import count_label
from utk_curio.backend.app.agents.application import loader_datasets as agents_loader_datasets
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application.proposals import acquire as agents_acquire
from utk_curio.backend.app.agents.application.proposals import cards as agents_cards
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.application.proposals import dashboard_writes as agents_dashboard_writes
from utk_curio.backend.app.agents.application.proposals import duplicates as agents_duplicates
from utk_curio.backend.app.agents.application.proposals import network_fixes as agents_network_fixes
from utk_curio.backend.app.agents.application.proposals import node_inputs as agents_node_inputs
from utk_curio.backend.app.agents.application.proposals import plans as agents_plans
from utk_curio.backend.app.agents.application.proposals import store as agents_store
from utk_curio.backend.app.agents.application.proposals import view_selects as agents_view_selects
from utk_curio.backend.app.agents.application.turns import delegates as agents_delegates
from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.application.turns import roster as agents_roster
from utk_curio.backend.app.execution.code_references import (
    REFERENCE_RE, effective_value, is_picked, normalize_widgets, parse_reference,
)
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.execution import workflow_spec
from utk_curio.backend.app.execution.workflow_spec import CONTENT_KIND_NONE
from utk_curio.backend.app.agents.domain import agent_text


def _resolve_catalog_dataset(project_id: str, dataset_id: object) -> tuple[dict | None, str]:
    """Resolve a dataset id against the project's Data Catalog (dev/50 —
    the datasets domain is the single truth; `ADR-AG-007`). Returns
    ``(item | None, error_text)``. The acting user rides the request context
    (the datasets service is user-object keyed)."""
    from flask import g

    from utk_curio.backend.app.datasets.application.catalog_service import (
        DatasetCatalogService,
    )
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError

    if not isinstance(dataset_id, str) or not dataset_id.strip():
        return None, agent_text.message("mint.dataset-id-required")
    try:
        item = DatasetCatalogService(getattr(g, "user", None)).get_dataset(
            dataset_id.strip(), dataflow_id=project_id
        )
    except DatasetCatalogError:
        return None, agent_text.message("mint.dataset-not-in-catalog", dataset_id=repr(dataset_id))
    except Exception as exc:  # a broken catalog is data, not a run error
        return None, agent_text.message("mint.data-catalog-unavailable", exc=exc)
    return item, ""


def _mint_dataset_install(
    user_key: str, project_id: str, loop_ctx: dict, req: dict
) -> tuple[str, str, dict | None]:
    """The dev/50 catalog-lane mutation: propose installing ONE catalog
    dataset through the existing dataset-only install flow. An
    already-installed dataset refuses at mint with the existing state —
    honest chat instead of a dead proposal (docs/06 idempotence)."""
    from utk_curio.backend.app.datasets.domain.manifest import shown_format

    params = req.get("params") or {}
    item, err = _resolve_catalog_dataset(project_id, params.get("datasetId"))
    if item is None:
        return "refused", err, None
    if item.get("installed"):
        return (
            "refused",
            agent_text.message("mint.dataset-already-installed", title=repr(item.get('title'))),
            None,
        )
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    dataset_id = str(params.get("datasetId")).strip()
    name = str(item.get("title") or dataset_id)
    proposal_id = uuid.uuid4().hex
    summary = f"Install dataset · {name}"
    preview_bits = [name]
    if item.get("format"):
        preview_bits.append(shown_format(str(item["format"]), item.get("collection")))
    if item.get("origin"):
        preview_bits.append(str(item["origin"]))
    part = content.make_proposal_part(
        proposal_id=proposal_id,
        tool="dataset.install",
        summary=summary,
        preview=" · ".join(preview_bits),
        pins={"datasetId": dataset_id},
    )
    agents_store._store_proposal(
        user_key,
        project_id,
        spec,
        loop_ctx,
        {
            "proposalId": proposal_id,
            "tool": "dataset.install",
            "datasetId": dataset_id,
            "datasetName": name,
            "summary": summary,
            "status": "pending",
        },
        part,
    )
    return (
        "proposed",
        agent_text.message("mint.dataset-install-proposed", proposal_id=proposal_id, name=repr(name)),
        part,
    )


# The model's why-needed rationale rides the proposal card — bounded so a
# runaway reply can't bloat the persisted mirror (dev/84).
_PACKAGE_REASON_MAX_CHARS = 300


def _resolve_catalog_dir_name(dir_name: str, rows: dict[str, dict]) -> tuple[dict | None, list[str]]:
    """Any spelling the roster teaches → the one Nodes Catalog row (dev/105 D1).

    The roster shows a package three ways — ``curio.notes@1`` (the dirName the
    proposal takes), ``curio.notes`` (the manifest id the model reads in
    prose), and ``curio.notes/note-surface`` (the template id the roster line
    LEADS with, optionally ``@major``). The live failure this fixes: a model
    quoted the second, the mint exact-matched the first, and the refusal
    pointed at a tool the agent did not hold. A spelling the system itself
    produced must never be refused for being that spelling (the dev/93
    posture, extended from node.create to package.install).

    Returns ``(row, [])`` on a unique hit, ``(None, candidates)`` when a bare
    package id matches more than one major — never guess a major — and
    ``(None, [])`` on a true miss. Pure: no store access, no second parser —
    the template-id form goes through :func:`canonical_template_id`.
    """
    from utk_curio.backend.app.packages.service import canonical_template_id

    row = rows.get(dir_name)
    if row is not None:
        return row, []
    package_id = dir_name
    if "/" in dir_name:  # a template id: keep only the package half
        package_id = canonical_template_id(dir_name).split("/", 1)[0]
    elif "@" in dir_name:  # a dirName whose major is not in the catalog
        return None, []
    candidates = sorted(
        name for name in rows if name.rsplit("@", 1)[0] == package_id
    )
    if len(candidates) == 1:
        return rows[candidates[0]], []
    return None, candidates


def _package_install_miss_hint(granted) -> str:
    """The way out of a dirName miss, naming ONLY sources this run can read
    (DEC-063: an instruction must be executable on the path it is given).
    The enlist roster is composed for every run holding package.install, so
    it is always nameable; packages.catalog only when granted."""
    hint = agent_text.message("mint.package-miss-hint")
    if "packages.catalog" in (granted or []):
        hint += ", " + agent_text.message("mint.package-miss-hint-catalog")
    return hint


def _mint_package_install(
    user_key: str, project_id: str, loop_ctx: dict, req: dict
) -> tuple[str, str, dict | None]:
    """The dev/84 reviewed-install lane: propose installing ONE Nodes Catalog
    package through the existing package flow. Built-ins are never proposable
    (always present) and an already-installed package refuses at mint with
    the state: honest chat instead of a dead proposal (dev/16 idempotence).
    It mints against the rows ``packages.catalog`` lists the run: for an
    invited editor's, what his runs can use (``askers.editors_store``)."""
    from utk_curio.backend.app.packages import service as packages_services

    params = req.get("params") or {}
    dir_name = params.get("dirName")
    if not isinstance(dir_name, str) or not dir_name.strip():
        return agents_tool_rounds._refuse_params(agent_text.message("mint.dir-name-required"))
    dir_name = dir_name.strip()
    try:
        rows = {
            r["dirName"]: r
            for r in packages_services.agent_catalog_overview(
                user_key, project_id, editor_key=agents_askers.editors_store(user_key, loop_ctx.get("asker")),
            )
        }
    except Exception as exc:  # a broken catalog is data, not a run error
        return "refused", agent_text.message("mint.nodes-catalog-unavailable", exc=exc), None
    row, candidates = _resolve_catalog_dir_name(dir_name, rows)
    if row is None and candidates:
        return agents_tool_rounds._refuse_params(
            agent_text.message(
                "mint.package-ambiguous-major", dir_name=repr(dir_name), candidates=', '.join(candidates),
            )
        )
    if row is None:
        return agents_tool_rounds._refuse_params(
            agent_text.message(
                "mint.package-not-in-catalog", dir_name=repr(dir_name),
                hint=_package_install_miss_hint(loop_ctx.get('granted')),
            )
        )
    dir_name = row["dirName"]  # the canonical dirName is what gets pinned
    if row["builtin"]:
        return agents_tool_rounds._refuse_params(
            agent_text.message("mint.package-built-in", name=repr(row['name']))
        )
    if row["installed"]:
        return agents_tool_rounds._refuse_params(
            agent_text.message("mint.package-already-installed", name=repr(row['name']))
        )
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    reason = params.get("reason")
    reason = reason.strip()[:_PACKAGE_REASON_MAX_CHARS] if isinstance(reason, str) else ""
    # dev/105 A3: the findings ride the ENLIST request as the A12 rows the
    # AUTHOR rung already carries — Apply enlists the package and then queues
    # one node.create card per row below this one (one parser: the dev/90
    # reader). Absent rows → enlist only, said so at Apply.
    notes = agents_delegates._notes_from_delegate_inputs({"notes": params.get("notes")}) or []
    proposal_id = uuid.uuid4().hex
    summary = f"Install package · {row['name']}" + (
        f" · {len(notes)} note{'s' if len(notes) != 1 else ''} to follow" if notes else ""
    )
    preview = reason or (row.get("description") or dir_name)
    if notes:
        preview += "\n\nNotes to follow:\n" + "\n".join(
            f"- {n.get('title') or 'Note'} · {n['content'][:80]}"
            + ("…" if len(n["content"]) > 80 else "")
            for n in notes
        )
    part = content.make_proposal_part(
        proposal_id=proposal_id,
        tool="package.install",
        summary=summary,
        preview=preview,
        pins={"dirName": dir_name},
    )
    proposal = {
        "proposalId": proposal_id,
        "tool": "package.install",
        "dirName": dir_name,
        "packageName": row["name"],
        "reason": reason,
        "summary": summary,
        "status": "pending",
    }
    if notes:
        proposal["notes"] = notes
    agents_store._store_proposal(user_key, project_id, spec, loop_ctx, proposal, part)
    return (
        "proposed",
        agent_text.message("mint.package-install-proposed", proposal_id=proposal_id, name=repr(row['name'])),
        part,
    )


#: How long a draft's justification may be: the review card shows it whole.
_JUSTIFICATION_MAX_CHARS = 2000


def _draft_new_templates(user_key: str, request) -> list[dict]:
    """The templates a package draft adds, as its manifest writes them: every
    template of a create, and the templates of an extend that its installed
    target does not declare (the build's merge plan counts additions the same
    way). An extend whose target cannot be read adds none here: its build
    refuses it."""
    from utk_curio.backend.app.packages import service as packages_services

    templates = [
        t for t in request.manifest.get("templates") or []
        if isinstance(t, dict) and isinstance(t.get("id"), str)
    ]
    if request.mode != "extend":
        return templates
    try:
        target = packages_services.load_package_manifest(
            packages_services.package_dir(user_key, request.target))
    except (packages_services.ManifestError, OSError):
        return []
    kept = {t.template_id for t in target.templates}
    return [t for t in templates if t["id"] not in kept]


def _reuse_twin(template: dict, existing: list[dict]) -> dict | None:
    """The available template a new one would duplicate (reuse territory):
    one with the same label, or one whose id is the slug of the new label."""
    from utk_curio.backend.app.packages import service as packages_services

    label = str(template.get("label") or template["id"]).strip()
    slug = packages_services.template_slug(label)
    for entry in existing:
        if str(entry.get("label") or "").strip().lower() == label.lower():
            return entry
        if slug and str(entry.get("id") or "").rsplit("/", 1)[-1] == slug:
            return entry
    return None


def _new_template_code(request, template: dict) -> list[tuple[str, str, str]]:
    """``(where, code, engine)`` for the code a new template brings, when its
    nodes hold code (derived from the manifest's own facts, never from a list
    of names): its source file and the content of each node the draft
    creates from it. A template the manifest rules refuse brings none here:
    its build refuses it."""
    from utk_curio.backend.app.packages import service as packages_services
    from utk_curio.backend.app.packages.domain.manifest import TemplateManifest

    try:
        parsed = TemplateManifest.from_json(template, where=f"template {template['id']!r}")
    except packages_services.ManifestError:
        return []
    if packages_services.template_content_kind(parsed) != packages_services.CONTENT_KIND_CODE:
        return []
    pieces: list[tuple[str, str, str]] = []
    source = request.files.get(parsed.source or "")
    if source is not None:
        with contextlib.suppress(UnicodeDecodeError):
            pieces.append((agent_text.message("mint.new-template-where-source", source=parsed.source), source.decode("utf-8"), parsed.engine))
    for index, node in enumerate(request.nodes):
        if node.template_id == parsed.template_id and node.content:
            pieces.append((f"nodes[{index}].content", node.content, parsed.engine))
    return pieces


def _new_template_checks(
    user_key: str, project_id: str, loop_ctx: dict, request, justification: object,
) -> tuple[tuple[str, str, None] | None, str, dict | None]:
    """What every template a package draft adds must pass before it is built,
    since a draft is the one way an agent makes a node type: a justification
    the user judges on the review card, a label no available template has,
    and code that reads only grounded sources.

    Returns ``(refusal, justification, source)``: the mint's refusal, or None
    with the reviewed justification (empty when the draft adds no template)
    and the ``source`` payload of what the new code reads. Each refusal says
    what to change and is a free correction."""
    from utk_curio.backend.app.packages import service as packages_services

    added = _draft_new_templates(user_key, request)
    if not added:
        return None, "", None
    names = ", ".join(t["id"] for t in added)
    reason = justification.strip() if isinstance(justification, str) else ""
    if not reason:
        return agents_tool_rounds._refuse_params(
            agent_text.message("mint.draft-justification-required", s='s' if len(added) > 1 else '', names=names)
        ), "", None
    if len(reason) > _JUSTIFICATION_MAX_CHARS:
        return agents_tool_rounds._refuse_params(
            agent_text.message(
                "mint.draft-justification-too-long", length=len(reason), max_chars=_JUSTIFICATION_MAX_CHARS,
            )
        ), "", None
    try:
        existing = packages_services.available_templates(user_key, project_id)
    except Exception as exc:  # noqa: BLE001: a broken registry is data, not a run error
        return ("refused", agent_text.message("mint.template-registry-unavailable", exc=exc), None), "", None
    for template in added:
        twin = _reuse_twin(template, existing)
        if twin is not None:
            return agents_tool_rounds._refuse_params(
                agent_text.message(
                    "mint.draft-template-duplicates", template_id=repr(template['id']), twin_id=twin['id'],
                    twin_label=repr(twin['label']),
                )
            ), "", None
    refs: list[dict] = []
    for template in added:
        for where, code, engine in _new_template_code(request, template):
            # dev/114 (DEC-072): the gate for path and URL literals. The
            # no-source rule needs a known data-loading type, which a new
            # template is not.
            verdict, refusal = agents_grounding._gate_generated_content(
                user_key, project_id, loop_ctx,
                code=code, engine=engine, node_type=None, is_data_loading=False, for_a_package=True,
            )
            if refusal:
                return agents_tool_rounds._refuse_params(
                    agent_text.message(
                        "mint.new-template-ungrounded", template_id=repr(template['id']), where=where, refusal=refusal,
                    )
                ), "", None
            if verdict.source:
                refs.extend(verdict.source.get("refs") or [])
    return None, reason, (source_grounding.source_payload(refs) if refs else None)


def _build_details(details) -> str:
    """*details* of a build that did not complete, on one line for a message
    that ends them with its own period: each without a period of its own."""
    return "; ".join(detail.removesuffix(".") for detail in details)


def _mint_package_draft_apply(
    user_key: str, project_id: str, loop_ctx: dict, req: dict
) -> tuple[str, str, dict | None]:
    """The dev/89 authoring lane: validate the typed build request, run the
    isolated build service (resolve → compile → preview → package — all
    staged, content-addressed, digest-idempotent), and mint the reviewed
    package-draft proposal from its provenance.

    Every template the draft adds first passes :func:`_new_template_checks`,
    before anything is built. The ``justification`` is review prose, not
    build input: it never reaches the build request or its digest, so a
    reworded justification reuses the same build.

    A build failure is a refusal carrying the findings — the model revises
    the draft; nothing dangles. The proposal persists only bounded
    provenance (digests, diff, findings, preview digests, requested nodes)
    — the artifact itself stays in private staging until Apply promotes the
    exact reviewed digest.
    """
    from utk_curio.backend.app.packages.builder import models as build_models
    from utk_curio.backend.app.packages.builder import pipeline as build_pipeline

    params = req.get("params") or {}
    justification = None
    if isinstance(params, dict):
        params = dict(params)
        justification = params.pop("justification", None)
    try:
        request = build_models.parse_build_request(params)
    except (build_models.BuildRequestError, ValueError) as exc:
        return "refused", agent_text.message("mint.draft-request-invalid", exc=exc), None
    refusal, justification, source = _new_template_checks(
        user_key, project_id, loop_ctx, request, justification,
    )
    if refusal is not None:
        return refusal
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    try:
        job = build_pipeline.run_build(user_key, request)
    except Exception as exc:  # noqa: BLE001 — a broken build service is data
        return "refused", agent_text.message("mint.draft-build-unavailable", exc=exc), None
    if job.phase != "ready":
        result = job.result
        details = ""
        if result is not None:
            details = _build_details(list(result.warnings)[:2] + list(result.policy_findings)[:3])
        if not details:
            details = _build_details(e["message"] for e in job.events[-2:])
        return "refused", agent_text.message("mint.draft-build-incomplete", phase=job.phase, details=details), None

    result = job.result
    manifest_name = str(request.manifest.get("name") or request.target)
    action = "Extend" if request.mode == "extend" else "Build"
    summary = f"{action} package · {manifest_name}"
    diff = result.diff or {}
    files_diff = diff.get("files") or {}
    preview_line = (
        f"{len(files_diff.get('added') or [])} added / "
        f"{len(files_diff.get('modified') or [])} modified / "
        f"{len(files_diff.get('preserved') or [])} preserved files; "
        f"{count_label(len(request.nodes), 'node')} after install"
    )
    # memo dev/91 §5: the trust edge is stated ON the card, before Apply —
    # a backend-bearing draft names its handlers and declared permissions.
    backend_card = None
    if result.backend is not None:
        permissions = [
            p for p in (request.manifest.get("permissions") or [])
            if isinstance(p, str)
        ]
        backend_card = {
            "handlers": list(result.backend.get("handlers") or []),
            "permissions": permissions,
            "network": "server-network" in permissions,
        }
        names = ", ".join(h.get("name", "?") for h in backend_card["handlers"])
        preview_line += (
            f"; runs server-side code in the package sandbox, with the handlers {names}"
            + ("; may reach the network (server-network declared)"
               if backend_card["network"] else "")
        )
    proposal_id = uuid.uuid4().hex
    part = content.make_proposal_part(
        proposal_id=proposal_id,
        tool="package.draft.apply",
        summary=summary,
        preview=preview_line,
        pins={"artifactDigest": result.artifact_digest, "target": request.target},
    )
    if backend_card is not None:
        part["backend"] = backend_card
    # dev/96: the diff/dependencies/preview slice rides the PART (the card's
    # reload-safe render source) — the Apply text's review claim, finally true.
    draft_card = agents_cards._draft_card_payload(request, result)
    part["draft"] = draft_card
    proposal = {
        "proposalId": proposal_id,
        "tool": "package.draft.apply",
        "mode": request.mode,
        "target": request.target,
        "draftCard": draft_card,  # mirror copy: listing symmetry (dev/96)
        "packageName": manifest_name,
        "buildId": job.build_id,
        "artifactDigest": result.artifact_digest,
        "baseDigest": request.base_digest,
        "diff": diff,
        "policyFindings": list(result.policy_findings),
        "preview": result.preview,
        # dev/91: full backend provenance (probe rows, scan findings)
        # persists with the proposal for reload and the apply record.
        "backend": result.backend,
        "requestedNodes": [n.to_payload() for n in request.nodes],
        "summary": summary,
        "status": "pending",
    }
    # The justification is what the user judges first, and the source block
    # says what the new code reads: both ride the card and the record.
    for key, value in (("justification", justification), ("source", source)):
        if value:
            part[key] = value
            proposal[key] = value
    agents_store._store_proposal(user_key, project_id, spec, loop_ctx, proposal, part)
    return (
        "proposed",
        agent_text.message(
            "mint.draft-proposed", proposal_id=proposal_id, summary=summary.lower(), digest=result.artifact_digest[:12],
        ),
        part,
    )


def _mint_proposal(
    user_key: str, project_id: str, loop_ctx: dict, req: dict
) -> tuple[str, str, dict | None]:
    """Run a granted mutate toolRequest (memos dev/41, dev/48: a per-tool
    dispatch). Its checks come first, and a failure comes back as a tool
    result the model recovers from. A change to the dataflow then lands at
    once, as the agent's change (``changes.land``): its ``change`` part rides
    the turn. An install changes the account, so it becomes a ``proposal``
    part, persisted with the turn, plus the attachment's ``activeProposal``
    mirror, which the person applies (`REQ-REVIEW-001`).
    Returns ``(status, text_for_model, part | None)``."""
    session_id = loop_ctx.get("session_id")
    if not isinstance(session_id, str):
        return "refused", agent_text.message("mint.no-conversation"), None
    tool = req.get("tool")
    if tool == agents_dashboard_writes.TOOL:
        return agents_dashboard_writes.mint(user_key, project_id, loop_ctx, req)
    if tool == agents_view_selects.TOOL:
        return agents_view_selects.mint(user_key, project_id, loop_ctx, req)
    if tool == agents_network_fixes.TOOL:
        return agents_network_fixes.mint(user_key, project_id, loop_ctx, req)
    if tool == "node.content.write":
        return _mint_node_content_write(user_key, project_id, loop_ctx, req)
    if tool == "node.settings.write":
        return _mint_node_settings_write(user_key, project_id, loop_ctx, req)
    if tool == "node.create":
        return _mint_node_create(user_key, project_id, loop_ctx, req)
    if tool == agents_duplicates.TOOL:
        return agents_duplicates.mint(user_key, project_id, loop_ctx, req)
    if tool == "dataset.install":
        return _mint_dataset_install(user_key, project_id, loop_ctx, req)
    if tool == "discovery.acquire":
        return agents_acquire._mint_discovery_acquire(user_key, project_id, loop_ctx, req)
    if tool == "package.install":
        return _mint_package_install(user_key, project_id, loop_ctx, req)
    if tool == "package.draft.apply":
        return _mint_package_draft_apply(user_key, project_id, loop_ctx, req)
    if tool == "dataflow.plan.write":
        return _mint_plan_from_params(user_key, project_id, loop_ctx, req)
    return "refused", agent_text.message("mint.no-proposal-flow", tool=repr(tool)), None


def _mint_plan_from_params(
    user_key: str, project_id: str, loop_ctx: dict, req: dict
) -> tuple[str, str, dict | None]:
    """The plan's toolRequest form (dev/55): the grants paragraph teaches the
    generic toolRequest syntax, so the runtime honors it as a first-class
    equivalent of the dataflowPlan block. The payload is ``params.dataflowPlan``
    (the nested shape models produce) or ``params`` itself; validation errors
    return as the tool refusal — the existing tool-result round feeds them
    back, so an imperfect attempt self-corrects on the shared budget."""
    params = req.get("params") or {}
    raw = params.get("dataflowPlan", params)
    plan, errors = content.parse_dataflow_plan_verbose(raw)
    if errors:
        listed = "\n".join(f"- {e}" for e in errors[:10])
        return (
            "refused",
            agent_text.message("mint.plan-params-invalid", listed=listed),
            None,
        )
    return agents_plans._mint_dataflow_plan(user_key, project_id, loop_ctx, plan)


def _node_display_name(node: dict, entry: dict | None) -> str:
    """The words a card uses for an existing node: "Python Computation node",
    or "Python Computation node · Load boundaries" when the node's title is
    not its template's label."""
    from utk_curio.backend.app.execution.node_names import saved_node_title

    label = (entry or {}).get("label")
    name = f"{label} node" if isinstance(label, str) and label.strip() else "node"
    title = saved_node_title(node)
    return name + (f" · {title}" if title and title != (label or "").strip() else "")


def _holds_document(entry: dict | None, node_type: object) -> bool:
    """Whether a node of *entry*'s template holds a JSON document, as a chart
    or a map does: its content kind is ``grammar``, as the roster derives it
    from the template's manifest (``packages.template_content_kind``), else as
    the offline tables answer for *node_type* (``workflow_spec.content_kind``)."""
    kind = (entry or {}).get("contentKind") or workflow_spec.content_kind(str(node_type or ""))
    return kind == workflow_spec.CONTENT_KIND_GRAMMAR


def _content_refusal(raw: object, proposed: str, entry: dict | None) -> str | None:
    """Why *proposed*, the content a request gave as *raw*
    (``content.extract_node_content``), cannot be a node's, or None when it
    can: none given, or too long. A JSON object or array given to a node that
    holds code is told what to send in its place."""
    if not proposed:
        engine = source_grounding.code_engine(entry)
        if engine is not None and isinstance(raw, (dict, list)):
            return agent_text.message(
                "mint.content-object-for-code", json_type="object" if isinstance(raw, dict) else "array",
                label=entry.get("label") or entry.get("id"), engine=engine,
            )
        return agent_text.message("mint.content-required")
    if len(proposed) > content.PROPOSAL_CONTENT_MAX_CHARS:
        return agent_text.message("mint.content-too-large")
    return None


def _target_node_id(loop_ctx: dict, params: dict) -> str | None:
    """The node a request names in ``nodeId``, else the node the agent is
    attached to, else None."""
    node_id = params.get("nodeId")
    if isinstance(node_id, str) and node_id:
        return node_id
    target = loop_ctx.get("target")
    return target.get("targetId") if isinstance(target, dict) and target.get("kind") == "node" else None


def _mint_node_content_write(
    user_key: str, project_id: str, loop_ctx: dict, req: dict, *, widgets: list = (),
) -> tuple[str, str, dict | None]:
    """The dev/41 mutation: replace one existing node's content, digest-pinned.
    *widgets*, the widgets content a ``node.content.generate`` run wrote
    declares beside those the node holds (a Solve's rounds, or a chat's
    delegation), are judged as ``widget_grammar.content_widgets`` judges them, its
    references read over both, and they land with the content in one write
    (``apply.land_content``). The tool itself declares none."""

    params = req.get("params") or {}
    node_id = _target_node_id(loop_ctx, params)
    if not node_id:
        return "refused", agent_text.message("tools.no-node-id"), None
    raw_content = params.get("content")
    if not isinstance(raw_content, (dict, list)):
        # A text is judged now, before any read, as it always was; a JSON
        # object or array once the node's template says whether the node
        # holds a document, below.
        refusal = _content_refusal(raw_content, content.extract_node_content(raw_content), None)
        if refusal:
            return "refused", refusal, None
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == node_id), None)
    if node is None:
        return "refused", agent_text.message("tools.node-not-in-spec", node_id=repr(node_id)), None
    # dev/114 (DEC-072): the gate, keyed on the EXISTING node's type — the
    # dev/73 runtime review mint inherits it (a refusal is its honest text).
    # The content the node holds now is the user's own: inline data may add
    # to it the values the user typed.
    from utk_curio.backend.app.packages import service as packages_services

    entry, _err = packages_services.resolve_template(user_key, project_id, node.get("type"))
    # A chart's or a map's node takes its document as an object too, as its
    # text, as node.create does.
    proposed = content.extract_node_content(raw_content, document=_holds_document(entry, node.get("type")))
    refusal = _content_refusal(raw_content, proposed, entry)
    if refusal:
        return "refused", refusal, None
    engine = source_grounding.code_engine(entry)
    # A node whose template holds no widgets has no Widgets tab: no one gives
    # it one, Solve declares none on it, and the run's words say so.
    no_widgets = entry is not None and not entry.get("hasWidgets")
    chips = agents_grounding._chip_context(spec, node_id, widgets_tab=not no_widgets)
    held = [w for w in (node.get("metadata") or {}).get("widgets") or [] if isinstance(w, dict)]
    declared = (list(widgets) if isinstance(widgets, tuple) else widgets) or None
    # A reply that declares none reads no template's widgets.
    widgets, problems = widget_grammar.content_widgets(
        entry or {"id": node.get("type")}, declared, held,
        _declared_widgets(user_key, project_id, entry) if entry and not widget_grammar.declares_none(declared) else [],
    )
    if problems:
        return agents_tool_rounds._refuse_params("\n".join(problems))
    if widgets and chips is not None:
        chips = {**chips, "widgets": [*(chips.get("widgets") or []), *widgets]}
    current = str(node.get("content") or "")
    # Before the gate, which may probe a source: a reference the node's run
    # would refuse. The tool declares no widget, so writing the code again
    # could never mend the node; a Solve's code declares its own.
    unresolved = agents_grounding._reference_problems(proposed, current, engine, chips)
    if unresolved:
        return agents_tool_rounds._refuse_params(
            agent_text.message("mint.content-references-no-widgets", problems="\n".join(unresolved),
                               label=entry.get("label") or node.get("type"))
            if no_widgets else agent_text.message("mint.content-references", problems="\n".join(unresolved))
        )
    verdict, refusal = agents_grounding._gate_generated_content(
        user_key, project_id, loop_ctx,
        code=proposed, engine=engine,
        node_type=node.get("type"), params=params,
        # The intents a validated round's check read beside the chat (the
        # node's goal and the dataflow's task), which its landing reads too.
        extra_texts=tuple(loop_ctx.get("_intent_texts") or ()),
        base=loop_ctx.get("_grounding_base"), chips=chips,
        node_id=node_id, current=current,
    )
    if refusal:
        return agents_tool_rounds._refuse_params(refusal)
    # A Map Editor node's code is held to what the node reads; the code it
    # holds already is the user's own.
    unreadable = map_edits.refusal(
        user_key, project_id, node.get("type"), proposed, current=node.get("content") or "",
        circles=map_edits.circles_into(node_id, spec["dataflow"].get("edges")),
    )
    if unreadable:
        return agents_tool_rounds._refuse_params(unreadable)
    # A pinned tile's spec is held to what its dashboard publishes.
    unpublishable = dashboards.refusal(user_key, project_id, node, proposed)
    if unpublishable:
        return agents_tool_rounds._refuse_params(unpublishable)
    # An editor's write of a loader whose code reads a dataset the dataflow
    # does not list waits for the owner's review; hers asks or adds once it
    # landed.
    held = agents_loader_datasets.before_a_write(user_key, project_id, loop_ctx, node, proposed)
    if held is not None:
        return held
    # The node as the user knows it, the way node.create names one: its kind,
    # and its title when it has one (#506).
    node_name = _node_display_name(node, entry)
    summary = f"Replaced the content of the {node_name}"
    part = {"tool": "node.content.write", "summary": summary, "preview": proposed}
    change = {
        "tool": "node.content.write",
        "nodeId": node_id,
        "nodeName": node_name,
        "content": proposed,
        "summary": summary,
        **({"widgets": widgets} if widgets else {}),
    }
    if verdict.source:
        part["source"] = verdict.source
    landed = agents_changes.land(user_key, project_id, loop_ctx, spec, change, part)
    if landed[0] == agents_changes.LANDED:
        agents_loader_datasets.after_a_write(user_key, project_id, loop_ctx, node, proposed)
    return landed


#: What node.settings.write changes, in the order its schema lists them: the
#: settings ``node_settings`` walks, then the node's widget values.
_SETTING_PARAMS = ("dataPool", "simpleVis", "widgets")


def _settable_widgets(user_key: str, project_id: str, node: dict) -> tuple[dict | None, str, list, list]:
    """What a change of the saved *node*'s widget values is judged by, as its
    Widgets tab judges one: its template's entry, its label, the widgets it
    holds, and the widgets a value may be set on. A node with neither code
    nor a spec, a Simple View, is set through its template's widgets, which
    its body reads: one saved before its template declared one shows the
    template's, which the change gives it. ``node.settings.write`` and
    ``scenario.duplicate``'s values are judged by it."""
    from utk_curio.backend.app.packages import service as packages_services

    entry, _err = packages_services.resolve_template(user_key, project_id, node.get("type"))
    label = (entry or {}).get("label") or node.get("type")
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    held = normalize_widgets(metadata.get("widgets"))
    widgets = held
    if entry and entry.get("contentKind") not in widget_grammar.PLACES_WIDGETS:
        widgets = widget_grammar.with_declared(held, _declared_widgets(user_key, project_id, entry))
    return entry, label, held, widgets


def _feeds(user_key: str, project_id: str, spec: dict, node: dict) -> dict:
    """The saved *node*'s name, and the node of *spec* on each of its input
    circles, with its name, its id and its widgets: what the refusal of a
    value an input picks names (``widget_grammar.picked_problem``)."""
    from utk_curio.backend.app.execution.node_names import template_labels

    templates = template_labels(user_key, project_id)
    nodes = {n.get("id"): n for n in (spec.get("dataflow") or {}).get("nodes") or [] if isinstance(n, dict)}
    flow = workflow_spec.parse_workflow_dict(spec)
    inputs = {}
    for slot, source_id in zip(flow.input_slots(node["id"]), flow.upstream_nodes(node["id"])):
        source = nodes.get(source_id) or {}
        inputs.setdefault(slot, {"id": source_id, "name": labels.node_label(source, templates=templates) or source_id,
                                 "widgets": normalize_widgets((source.get("metadata") or {}).get("widgets"))})
    return {"name": labels.node_label(node, templates=templates), "inputs": inputs}


def _mint_node_settings_write(
    user_key: str, project_id: str, loop_ctx: dict, req: dict, *, of: dict | None = None, unless=None,
) -> tuple[str, str, dict | None]:
    """A change of one existing node's settings: a Data Pool's modes, a Simple
    View's image column and the values of its widgets, a Spatial Join's
    operation and output among them, each judged by its node's own rule on a
    node whose template keeps it, worded for the card as the node words it,
    then landed as the agent's change (``apply.land_settings``). A Simple
    View's Time column is its template's widget on a view saved before it.
    *of* is what the card says of a package's tool that makes the change
    (``package_changes.card_of``), and *unless* why it does not land after
    all (``changes.as_it_is_now``)."""
    params = req.get("params") or {}
    taken = ("nodeId", *_SETTING_PARAMS)
    unknown = sorted(str(key) for key in set(params) - set(taken))
    if unknown:
        return agents_tool_rounds._refuse_params(agent_text.message(
            "node-settings.unknown-params", unknown=", ".join(unknown), keys=", ".join(taken),
        ))
    if all(params.get(key) is None for key in _SETTING_PARAMS):
        return agents_tool_rounds._refuse_params(agent_text.message(
            "node-settings.nothing-given", keys=", ".join(_SETTING_PARAMS[:-1]) + " or " + _SETTING_PARAMS[-1],
        ))
    node_id = _target_node_id(loop_ctx, params)
    if not node_id:
        return "refused", agent_text.message("tools.no-node-id"), None
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == node_id), None)
    if node is None:
        return "refused", agent_text.message("tools.node-not-in-spec", node_id=repr(node_id)), None
    from utk_curio.backend.app.packages import service as packages_services

    entry, label, held, widgets = _settable_widgets(user_key, project_id, node)
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    # Each setting by its node's rule, on a node whose template keeps it.
    change, problems = node_settings.parse_change(params, "params")
    if change:
        behavior = packages_services.template_behavior(user_key, project_id, node.get("type"))
        problems += node_settings.template_problems(change, behavior, label, lambda key: f"params.{key}")
    # Each value by its widget's rule, as the Widgets tab takes it.
    values, widget_problems = widget_grammar.parse_values(
        params.get("widgets"), widgets, "params.widgets", label, lambda: _feeds(user_key, project_id, spec, node))
    problems += widget_problems
    if problems:
        return agents_tool_rounds._refuse_params("; ".join(problems))
    by_name = {widget["name"]: widget for widget in widgets}
    lines = node_settings.describe_change(change) + [
        widget_grammar.describe_value(by_name[name], value) for name, value in (values or {}).items()
    ]
    if not node_settings.changes_anything(metadata, change) and not widget_grammar.changes_anything(widgets, values or {}):
        return agents_tool_rounds._refuse_params(agent_text.message(
            "node-settings.changes-nothing", label=label, settings="; ".join(lines),
        ))
    if values is not None:
        change["widgets"] = values
    node_name, of = _node_display_name(node, entry), of or {"tool": "node.settings.write"}
    summary = of.get("summary") or f"Changed the settings of the {node_name}"
    # The card's lines, each change in its node's own words.
    part = {**of, "summary": summary, "preview": "\n".join(lines), "settingLines": lines}
    landing = {
        "tool": of["tool"],
        "kind": agents_changes.SETTINGS,
        "nodeId": node_id,
        "nodeName": node_name,
        "settings": change,
        "settingLines": lines,
        "summary": summary,
        "unless": unless,
    }
    # New widget values on a node whose code or document reads them leave it
    # and the nodes below it out of date, as the canvas judges a change
    # (``settingsChangeOutput``): what the model is told says whether they
    # run again by themselves (``apply.land_settings``).
    if "widgets" in change and (entry is None or entry.get("hasCode") or entry.get("hasGrammar")):
        landing["leavesStale"] = True
    # The template's widgets the change sets that the node holds none of yet:
    # the node takes each as it lands (``apply.land_settings``).
    held_names = {widget["name"] for widget in held}
    adds = [widget for widget in widgets if widget["name"] not in held_names and widget["name"] in (values or {})]
    if adds:
        landing["addsWidgets"] = adds
    return agents_changes.land(user_key, project_id, loop_ctx, spec, landing, part)


def _node_create_widgets(
    entry: dict, raw: object, template_widgets: list, *, places: bool = True,
) -> tuple[list, list[str]]:
    """#662: the widgets a created node holds, its template's (*template_widgets*)
    with the ones the request declares set over them, or why they are
    refused: one its template declares keeps the template's type, choices and
    bounds and is judged as the node will hold it, as a planned node's is
    (``widget_grammar.parse_widgets``). A widget of another name is placed by
    a node's code or spec, so a node with neither, a Simple View, takes only
    its template's (``widget_grammar.PLACES_WIDGETS``), and so does a node
    whose template holds no widgets (``hasWidgets``), a Map Editor, which has
    no Widgets tab, and one whose request writes no content that would place
    it (not *places*), which starts from its template's own."""
    widgets, problems = widget_grammar.parse_widgets(raw, "params.widgets", template_widgets)
    if problems:
        return [], problems
    label = entry.get('label') or entry.get('id')
    if (raw and entry.get("contentKind") in widget_grammar.PLACES_WIDGETS and not entry.get("hasWidgets")
            and widget_grammar.undeclared(widgets, template_widgets)):
        return [], [agent_text.message("mint.widgets-not-held", label=label)]
    if raw and (not places or entry.get("contentKind") not in widget_grammar.PLACES_WIDGETS):
        if places and not template_widgets:
            return [], [agent_text.message("mint.widgets-not-placeable", label=label)]
        others = widget_grammar.undeclared(widgets, template_widgets)
        if others:
            return [], [agent_text.message(
                "mint.widgets-not-declared", label=label,
                widgets=", ".join(w["name"] for w in template_widgets) or "none", others=", ".join(others),
            )]
    return widgets, []


def _empty_data(widgets: list) -> list[str]:
    """The dataset widgets among *widgets*, by their labels, that hold no
    dataset yet: a node whose code loads what they hold waits for it."""
    return [w.get("label") or w["name"] for w in widgets
            if w.get("type") == "dataset" and not is_picked(w) and not effective_value(w)]


def _node_create_settings(
    user_key: str, project_id: str, entry: dict, params: dict,
) -> tuple[dict, list[str]]:
    """A created node's settings, by key (a Data Pool's conflict modes, a
    Simple View's image column), or why they are refused: each node's own
    rule, on a node whose template keeps the setting."""
    from utk_curio.backend.app.packages import service as packages_services

    settings, problems = node_settings.parse(params, "params")
    if problems or not settings:
        return {}, problems
    behavior = packages_services.template_behavior(user_key, project_id, entry["id"])
    problems = node_settings.template_problems(
        settings, behavior, entry.get("label") or entry["id"], lambda key: f"params.{key}",
    )
    return ({}, problems) if problems else (settings, [])


def _node_create_content(
    user_key: str, project_id: str, entry: dict, raw: object, inputs: object,
) -> tuple[str, dict | None, bool, str | None]:
    """A created node's content; what of its template it starts from in place
    of content of the request's, the starter and the template's widgets, or
    None; whether that starter is its whole content; and why its content is
    refused, or None.

    A node of a template whose starter is its whole content
    (``starterIsContent``), such as each chart of the Vega-Lite package,
    starts from it, as a planned node of it does
    (``plans._content_starters``), and the request gives none. With none
    given, a node of any other template that comes with working code starts
    from that code, as one dropped from the palette does
    (``starters.working_starter``), a Map Editor from the call with no edits
    it then writes for itself, over the request's *inputs*
    (``map_edits.new_node_code``), and the refusal of one that comes with
    none says so."""
    from utk_curio.backend.app.packages import service as packages_services

    # A chart's or a map's node takes its document as an object too, as its
    # text: the document check judges it as it judges the text.
    given = content.extract_node_content(raw, document=_holds_document(entry, entry["id"]))
    whole = packages_services.content_starters(user_key, project_id, [entry["id"]]).get(entry["id"])
    if whole is not None and given:
        return "", None, True, agent_text.message(
            "mint.starter-is-content", label=entry.get("label") or entry["id"],
            widgets=", ".join(w["name"] for w in whole["widgets"]),
        )
    starter = whole
    gave_none = whole is None and not given and (raw is None or isinstance(raw, str))
    if gave_none:
        starter = packages_services.working_starter(user_key, project_id, entry["id"])
        if starter is None and map_edits.is_map_edits(user_key, project_id, entry["id"]):
            fed_by = len(inputs) if isinstance(inputs, list) else 1
            starter = {"content": map_edits.new_node_code(fed_by), "widgets": []}
    proposed = starter["content"] if starter is not None else given
    refusal = _content_refusal(raw, proposed, entry)
    if not proposed and entry.get("contentKind") == CONTENT_KIND_NONE:
        refusal = None  # A node that holds no content, such as a Data Pool, is added without it.
    elif not proposed and gave_none:
        refusal = agent_text.message("mint.no-code-to-start-from", label=entry.get("label") or entry["id"])
    return proposed, starter, whole is not None, refusal


def _declared_widgets(user_key: str, project_id: str, entry: dict) -> list:
    """The widgets *entry*'s template declares (a roster row): a created node
    of it starts with them, as a planned node of it does
    (``plans._declared_widgets``), and a node of it with neither code nor a
    spec is set through them."""
    from utk_curio.backend.app.packages import service as packages_services

    return packages_services.declared_widgets(user_key, project_id, [entry["id"]]).get(entry["id"]) or []


def _template_circles(code: str, entry: dict) -> list[dict]:
    """The input circles a created node's run reads once they are wired, as
    the user or a plan's edges wire them: each circle its template has
    (``maxIncomingEdges``), or, for a template that takes any number, each
    one *code* names."""
    capacity = entry.get("maxIncomingEdges")
    if isinstance(capacity, int):
        return [{"slot": slot} for slot in range(capacity)]
    named = {parse_reference(ref.group(1)).get("slot") for ref in REFERENCE_RE.finditer(code)}
    return [{"slot": slot} for slot in sorted(slot for slot in named if isinstance(slot, int))]


def _node_create_chips(spec: dict, entry: dict, code: str, widgets: list, inputs: list) -> tuple[dict | None, dict | None]:
    """What the gate resolves a new node's chips with, and the dataflow it
    reads the node's document in: with *inputs*, the node as it is once it
    lands, those nodes feeding it (``grounding._with_proposed_node``), whose
    chips are a wired node's; else the widgets it starts with alone, and
    None, for the gate to read the saved dataflow."""
    if not inputs:
        return agents_grounding._chip_context(spec, widgets=widgets), None
    fed = agents_grounding._with_proposed_node(spec, entry["id"], code, widgets, inputs)
    return agents_grounding._chip_context(fed, agents_grounding._PROPOSED_NODE_ID), fed


def _create_references_refusal(
    code: str, engine: str | None, entry: dict, widgets: list, circles: list | None = None,
) -> str | None:
    """Why a new node of *entry*'s template is refused for a reference in
    *code* its run would refuse once the node is wired, or None: its chips
    are the widgets it starts with (*widgets*) and its input circles, those
    the request's inputs feed (*circles*), else every one its template has,
    for the user to connect. A node whose template holds no widgets has no
    Widgets tab, and is told so rather than to declare one."""
    widgets_tab = bool(entry.get("hasWidgets"))
    unresolved = agents_grounding._reference_problems(
        code, "", engine, {"widgets": widgets, "inputs": _template_circles(code, entry) if circles is None else circles,
                           "selections": [], "widgetsTab": widgets_tab},
    )
    if not unresolved:
        return None
    if widgets_tab:
        return agent_text.message("mint.create-references", problems="\n".join(unresolved))
    return agent_text.message("mint.create-references-no-widgets", problems="\n".join(unresolved),
                              label=entry.get("label") or entry["id"])


def _node_create_appearance(loop_ctx: dict, entry: dict, raw: object) -> tuple[dict | None, str | None]:
    """A created node's appearance (dev/89), normalized by the ONE shared
    utility, or why it is refused: an invalid or inaccessible color refuses
    at mint, loudly."""
    from utk_curio.backend.app.packages.application.note_palette import NOTE_PALETTE
    from utk_curio.backend.app.packages.domain import node_appearance

    if raw is None and agents_delegates._notes_agent_run(loop_ctx) and entry.get("presentation"):
        # dev/105 A2: the A13 default on the Researcher's OWN attachment path
        # (dev/95 already filled it on the delegate path). First note of the
        # run yellow (the question), the rest green (answers). Only a
        # note-composing run on a PRESENTATION template; a supplied color
        # always wins; every other agent/template is byte-unchanged.
        k = loop_ctx.get("_note_creates", 0)
        raw = {"backgroundColor": agents_delegates._NOTES_DEFAULT_COLORS[min(k, 1)]}
    try:
        return node_appearance.normalize_appearance(raw, NOTE_PALETTE), None
    except node_appearance.AppearanceError as exc:
        return None, agent_text.message("mint.appearance-invalid", exc=exc)


def _mint_node_create(
    user_key: str, project_id: str, loop_ctx: dict, req: dict
) -> tuple[str, str, dict | None]:
    """The dev/48 graph-shape mutation: add ONE new node of an existing,
    project-available template. No digest pin — the node id is server-minted
    at apply (there is no target whose drift can corrupt); the template is
    re-validated at apply instead (`REQ-REVIEW-001` stays structural)."""
    params = req.get("params") or {}
    # Any model-supplied "id" is ignored: ids are server-minted at apply only.
    entry, err = agents_roster._available_template(user_key, project_id, params.get("nodeType"))
    if entry is None:
        return agents_tool_rounds._refuse_params(err)
    proposed, starter, whole, refusal = _node_create_content(
        user_key, project_id, entry, params.get("content"), params.get("inputs"))
    if refusal:
        return agents_tool_rounds._refuse_params(refusal)
    settings, setting_errors = _node_create_settings(user_key, project_id, entry, params)
    if setting_errors:
        return agents_tool_rounds._refuse_params("; ".join(setting_errors))
    # The dataflow the nodes that feed the new one are in, and the gate
    # resolves its chips in.
    now = dataflow_docs.live(user_key, project_id)
    if now is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    inputs, refusal = agents_node_inputs.read(user_key, project_id, now, entry, params.get("inputs"))
    if refusal:
        return agents_tool_rounds._refuse_params(refusal)
    # The template's widgets, each the request names set as it says, at mint,
    # so the change card shows what lands: a starter's, which it places, or
    # the ones any other template declares, which a node of it starts with on
    # the canvas and the roster names (Data Loading's Data).
    template_widgets = starter["widgets"] if starter is not None else _declared_widgets(
        user_key, project_id, entry,
    )
    # Read before the gate: a chart's or a map's document is checked with the
    # widgets the node holds.
    widgets, widget_errors = _node_create_widgets(entry, params.get("widgets"), template_widgets,
                                                  places=starter is None)
    if widget_errors:
        return agents_tool_rounds._refuse_params("; ".join(widget_errors))
    # dev/114 (DEC-072): the source-grounding gate — BEFORE any store write.
    # A same-run node.create after the runtime minted dataset candidates is
    # refused too: the user reviews and confirms a source first (DEC-006).
    if loop_ctx.get("_candidates_pending_review"):
        return agents_tool_rounds._refuse_params(agent_text.message("grounding.candidates-pending"))
    engine = source_grounding.code_engine(entry)
    chips, fed = _node_create_chips(now, entry, proposed, widgets, inputs)
    # Code of the template's own may read an input the request does not feed,
    # which the result then names.
    unresolved = None if whole else _create_references_refusal(
        proposed, engine, entry, widgets, (chips or {}).get("inputs") if inputs and starter is None else None,
    )
    if unresolved:
        return agents_tool_rounds._refuse_params(unresolved)
    # A starter that is the whole content is the template's own, which a plan
    # does not gate either; any other content passes the gate.
    verdict, refusal = (None, None) if whole else agents_grounding._gate_generated_content(
        user_key, project_id, loop_ctx,
        code=proposed, engine=engine, node_type=entry["id"], params=params, chips=chips, widgets=widgets, proposed=fed,
    )
    if refusal:
        return agents_tool_rounds._refuse_params(refusal)
    unreadable = None if whole else map_edits.refusal(user_key, project_id, entry["id"], proposed, circles=len(inputs))
    if unreadable:
        return agents_tool_rounds._refuse_params(unreadable)
    loader = {"type": entry["id"], "metadata": {"widgets": widgets}}
    held = agents_loader_datasets.before_a_write(user_key, project_id, loop_ctx, loader, proposed, created=True)
    if held is not None:
        return held
    goal = params.get("goal")
    goal = goal.strip() if isinstance(goal, str) and goal.strip() else None
    # dev/105 A2 (additive): the node's HEADER. The note behavior renders
    # `title` (falling back to "Note"); `goal` is the purpose line. The mint
    # used to drop this param while the prompt asked for it — the second
    # live test's notes were all headed "Note".
    title = params.get("title")
    title = (
        labels.fit(title.strip(), agents_delegates.NODE_TITLE_MAX_CHARS)
        if isinstance(title, str) and title.strip() else None
    )
    appearance, refusal = _node_create_appearance(loop_ctx, entry, params.get("appearance"))
    if refusal:
        return agents_tool_rounds._refuse_params(refusal)
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    summary = f"Created a new {entry['label']} node" + (f" · {title}" if title else "")
    if widgets:
        summary += " · widgets " + ", ".join(w["name"] for w in widgets)
    for words in node_settings.describe(settings):
        summary += " · " + words
    # dev/119 (DEC-076): the roster's own answer to "can the sandbox run this
    # kind" rides the card, so no frontend file keeps a list of executable kinds.
    part = {"tool": "node.create", "summary": summary, "preview": proposed,
            "nodeType": entry["id"], "executable": bool(entry.get("executable"))}
    landing = {
        "tool": "node.create",
        "nodeType": entry["id"],
        "label": entry["label"],
        "content": proposed,
        "summary": summary,
    }
    if verdict is not None and verdict.source:
        # dev/114: what the code opens/fetches and how it was grounded: the
        # card's Source block, display and provenance.
        part["source"] = verdict.source
    if goal:
        landing["goal"] = goal
    if title:
        landing["title"] = title
    if appearance:
        landing["appearance"] = appearance
    if widgets:
        landing["widgets"] = widgets
    if inputs:
        landing["inputs"] = inputs
    # What the result tells the model of it (``apply.land_node``): the inputs
    # it reads that nothing feeds and, of code of its template's own, which
    # the request did not write, that code and the data it waits for.
    landing["unfed"] = agents_node_inputs.circles_unfed(proposed, entry, inputs)
    if starter is not None and not whole:
        landing["ownCode"], landing["emptyData"] = True, _empty_data(widgets)
    landing.update(settings)
    outcome = agents_changes.land(user_key, project_id, loop_ctx, spec, landing, part)
    if outcome[0] == agents_changes.LANDED:
        loop_ctx["_note_creates"] = loop_ctx.get("_note_creates", 0) + 1  # A13 index
        agents_loader_datasets.after_a_write(user_key, project_id, loop_ctx, loader, proposed)
    return outcome


def _mint_row_access(row: dict) -> None:
    """dev/132: what the user can DO with this row, minted from the probe.

    The owner's instruction splits the external lane: a row code can fetch is
    delegated automatically, a row a person must download from a portal
    carries the steps and an Import button. Both halves need the same thing
    first — a verdict, recorded by the runtime from what it observed
    (``DEC-053``), never a claim the model made. ``access`` is that verdict;
    ``downloadSteps`` rides only the manual answer.
    """
    # acquire._probed_again mints a row again with a copy of these lines: change both.
    outcome = row.get("verification") if isinstance(row.get("verification"), dict) else {}
    verdict = verify.classify_access(outcome, row.get("url"))
    row["access"] = verdict["access"]
    row["accessWhy"] = verdict["why"]
    if verdict["access"] == verify.ACCESS_MANUAL:
        steps = verify.download_steps(row, outcome)
        if steps:
            row["downloadSteps"] = steps


def _mint_project_install(
    user_key: str, project_id: str, loop_ctx: dict, coord: str, name: str, capability: str
) -> tuple[str, str, dict | None]:
    """The missing-specialist proposal (dev/48 §3.4, `REQ-ORCH-001`): a
    reviewed ``Install in project`` — never a silent install, never an
    install call from the loop. Returns ``(status, text, part | None)``."""
    session_id = loop_ctx.get("session_id")
    if not isinstance(session_id, str):
        return (
            "refused",
            agent_text.message("mint.specialist-no-conversation", coord=coord),
            None,
        )
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    proposal_id = uuid.uuid4().hex
    summary = f"Install {name} in this project"
    preview = (
        f"Capability {capability} is handled by {name} ({coord}), which is not "
        "installed in this project. Applying installs only this project template: "
        "it does not import, attach, run, publish, or grant anything."
    )
    part = content.make_proposal_part(
        proposal_id=proposal_id,
        tool="project.install",
        summary=summary,
        preview=preview,
        pins={"coord": coord},
    )
    agents_store._store_proposal(
        user_key,
        project_id,
        spec,
        loop_ctx,
        {
            "proposalId": proposal_id,
            "tool": "project.install",
            "coord": coord,
            "summary": summary,
            "status": "pending",
        },
        part,
    )
    return (
        "proposed",
        agent_text.message("mint.specialist-install-proposed", coord=coord, proposal_id=proposal_id),
        part,
    )
