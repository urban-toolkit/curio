"""A call of a tool a node package defines (``tools.PackageTool``), and its answer.

The turn's one way to run such a tool (``tool_rounds._own_tool_result``),
whether it reads or changes, and from whichever copy of its package the run
holds it (``run_tools``).
"""

from __future__ import annotations

from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.domain import agent_text


def run(
    user_key: str, project_id: str, loop_ctx: dict, contract: tools.PackageTool, params: dict, minted: list,
) -> tuple[str, str]:
    """The ``(status, text)`` a call of *contract*'s tool with *params* answers
    the model, its cards added to *minted*: no such tool runs yet, so each
    call is refused with a line that says so."""
    return "refused", agent_text.message("package-tool.cannot-run-yet")
