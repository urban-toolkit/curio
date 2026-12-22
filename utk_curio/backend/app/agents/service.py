"""Public facade of the agents application layer (memo dev/142, B2; re-derived on enh/agent-catalog).

The implementation lives in the layered ``application/`` subpackages; this
module is the single stable entry point. Routes and ``projects`` import the
service API from here, never from a layer module.
Nothing is defined here. Mirrors ``datasets/service.py`` and ``packages/service.py``.
"""

from __future__ import annotations

from utk_curio.backend.app.agents.application.attachment_management import (
    attach_agent,
    clear_attachment_session,
    detach_agent,
    get_attachment_session,
    list_project_attachments,
    update_attachment_intent,
    update_attachment_title,
)
from utk_curio.backend.app.agents.application.catalog import (
    agent_catalog_facets,
    builtin_definition_bundle,
    catalog_settings_listing,
    choosable_agents,
    list_global_catalog,
    list_installed_in_project,
    list_my_imports,
    read_definition_bundle_anywhere,
)
from utk_curio.backend.app.agents.application.dataset_selection import (
    record_dataset_selection,
)
from utk_curio.backend.app.agents.application.editors import (
    ACCOUNT_INSTALL_TOOLS,
    download_refusal,
    install_refusal,
)
from utk_curio.backend.app.agents.application.errors import (
    AgentServiceError,
)
from utk_curio.backend.app.agents.application.lifecycle import (
    agents_for_new_dataflows,
    default_agent_coords,
    import_agent,
    install_in_project,
    publish_agent,
    remove_import,
    seed_default_agents,
    seed_spec_with_imported_agents,
    uninstall_from_project,
    unpublish_agent,
)
from utk_curio.backend.app.agents.application.proposals.apply import (
    apply_proposal,
    dismiss_proposal,
)
from utk_curio.backend.app.agents.application.skill_catalog import (
    add_skill,
    agent_skill_rows,
    remove_skill,
    restore_skills,
    run_skills,
    skill_picture,
    skill_text,
    skills_listing,
)
from utk_curio.backend.app.agents.application.skill_lifecycle import (
    check_import,
    export_skill,
    import_skill,
    publish_skill,
    remove_own_skill,
    unpublish_skill,
)
from utk_curio.backend.app.agents.application.upload_import import (
    SKILL_UPLOAD,
)
from utk_curio.backend.app.agents.application.proposals.changes import (
    undo as undo_change,
)
from utk_curio.backend.app.agents.application.solve.budgets import (
    DEFAULT_SOLVE_ATTEMPTS,
    DEFAULT_SOLVE_BATCH_DEADLINE_S,
    DEFAULT_SOLVE_NODE_BUDGET_S,
    DEFAULT_SOLVE_SESSION_DEADLINE_S,
    DEFAULT_SOLVE_SESSION_WAIT_S,
    MAX_SOLVE_ATTEMPTS,
    solve_batch_deadline_s,
    solve_correction_rounds,
    solve_max_attempts,
    solve_node_budget_s,
    solve_session_deadline_s,
    solve_session_wait_s,
)
from utk_curio.backend.app.agents.application.solve.node_solve import (
    solve_node_stream,
)
from utk_curio.backend.app.agents.application.solve.rounds import (
    STOPPED_BY_PHRASES,
)
from utk_curio.backend.app.agents.application.solve.run_node import (
    run_node_stream,
)
from utk_curio.backend.app.agents.application.solve.session import (
    request_solve_cancel,
    solve_attachment,
    solve_attachment_stream,
    stop_agent_jobs,
)
from utk_curio.backend.app.agents.application.solve.simulation import (
    follow_ended_searches,
    request_simulate_cancel,
    simulate_stream,
)
from utk_curio.backend.app.agents.application.solve.validate import (
    validate_node_stream,
)
from utk_curio.backend.app.agents.application.spec_reads import (
    attachment_agent_id,
)
from utk_curio.backend.app.agents.application.tool_rounds import (
    MUTATE_PROPOSAL_TOOLS,
    ParamRefusal,
)
from utk_curio.backend.app.agents.application.tools import (
    search_provider,
    web_search_outcome,
)
from utk_curio.backend.app.agents.infrastructure.provider_config import (
    deployment_endpoint_configs,
    deployment_model_configs,
)
from utk_curio.backend.app.agents.infrastructure.providers import (
    model_listing_outcome,
    model_reply_outcome,
)
from utk_curio.backend.app.agents.application.turns.attachment_turn import (
    run_attachment,
    stream_attachment,
)
from utk_curio.backend.app.agents.application.turns.turn_jobs import (
    ask_at_once as ask_turn,
    follow as follow_turn,
    stop as stop_turn,
    stop_all as stop_turns,
    withdraw as withdraw_turn,
)
from utk_curio.backend.app.agents.application.turns.delegates import (
    PACKAGE_AUTHORING_CAPABILITIES,
)
from utk_curio.backend.app.agents.application.turns.policy import (
    CONTEXT_MAX_CHARS,
)
from utk_curio.backend.app.agents.application.turns.titles import (
    TITLE_MAX_OUTPUT_TOKENS,
    sanitize_title,
    title_prompt,
)
from utk_curio.backend.app.agents.application.upload_import import (
    upload_import,
)
from utk_curio.backend.app.agents.application.turns.turn_jobs import (
    answer_picture,
)
from utk_curio.backend.app.agents.application.view_pictures import (
    answer_of as picture_answer_of,
    picture_kept,
    start_sweep as start_picture_sweep,
)

__all__ = [
    "attach_agent",
    "clear_attachment_session",
    "detach_agent",
    "get_attachment_session",
    "list_project_attachments",
    "update_attachment_intent",
    "update_attachment_title",
    "agent_catalog_facets",
    "builtin_definition_bundle",
    "catalog_settings_listing",
    "choosable_agents",
    "list_global_catalog",
    "list_installed_in_project",
    "list_my_imports",
    "read_definition_bundle_anywhere",
    "record_dataset_selection",
    "ACCOUNT_INSTALL_TOOLS",
    "download_refusal",
    "install_refusal",
    "AgentServiceError",
    "agents_for_new_dataflows",
    "default_agent_coords",
    "import_agent",
    "install_in_project",
    "publish_agent",
    "remove_import",
    "seed_default_agents",
    "seed_spec_with_imported_agents",
    "uninstall_from_project",
    "unpublish_agent",
    "apply_proposal",
    "dismiss_proposal",
    "add_skill",
    "agent_skill_rows",
    "remove_skill",
    "restore_skills",
    "run_skills",
    "skill_picture",
    "skill_text",
    "skills_listing",
    "check_import",
    "export_skill",
    "import_skill",
    "publish_skill",
    "remove_own_skill",
    "unpublish_skill",
    "SKILL_UPLOAD",
    "undo_change",
    "DEFAULT_SOLVE_ATTEMPTS",
    "DEFAULT_SOLVE_BATCH_DEADLINE_S",
    "DEFAULT_SOLVE_NODE_BUDGET_S",
    "DEFAULT_SOLVE_SESSION_DEADLINE_S",
    "DEFAULT_SOLVE_SESSION_WAIT_S",
    "MAX_SOLVE_ATTEMPTS",
    "solve_batch_deadline_s",
    "solve_correction_rounds",
    "solve_max_attempts",
    "solve_node_budget_s",
    "solve_session_deadline_s",
    "solve_session_wait_s",
    "solve_node_stream",
    "STOPPED_BY_PHRASES",
    "run_node_stream",
    "request_solve_cancel",
    "solve_attachment",
    "solve_attachment_stream",
    "stop_agent_jobs",
    "follow_ended_searches",
    "request_simulate_cancel",
    "simulate_stream",
    "validate_node_stream",
    "attachment_agent_id",
    "MUTATE_PROPOSAL_TOOLS",
    "ParamRefusal",
    "search_provider",
    "web_search_outcome",
    "deployment_endpoint_configs",
    "deployment_model_configs",
    "model_listing_outcome",
    "model_reply_outcome",
    "run_attachment",
    "stream_attachment",
    "ask_turn",
    "follow_turn",
    "stop_turn",
    "stop_turns",
    "withdraw_turn",
    "PACKAGE_AUTHORING_CAPABILITIES",
    "CONTEXT_MAX_CHARS",
    "TITLE_MAX_OUTPUT_TOKENS",
    "sanitize_title",
    "title_prompt",
    "upload_import",
    "answer_picture",
    "picture_answer_of",
    "picture_kept",
    "start_picture_sweep",
]
