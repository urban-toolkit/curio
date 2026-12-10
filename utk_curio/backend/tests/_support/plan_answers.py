"""A scripted model's answer to its plan's result.

A plan a reply writes as a ``dataflowPlan`` block is answered as a native
call of the plan is: once it lands, its result goes back to the model, which
is asked again, and the turn ends on the model's answer. A scripted model
that writes a plan answers it so, with :data:`PLAN_LANDED`, once the request
it is asked ends with the result of a plan that landed (:func:`after_the_plan`).
"""

from __future__ import annotations

#: What a scripted model answers once its plan landed.
PLAN_LANDED = "The plan is on the canvas."

#: How the request a model is asked after its plan landed begins its last
#: message: the plan's result, ``applied`` (``proposals.changes.LANDED``).
PLAN_RESULT = "[tool result] dataflow.plan.write: applied\n"


def after_the_plan(messages) -> bool:
    """Whether the request *messages* ends with the result of a plan that
    landed, a plan block's among them, which the model then answers."""
    last = list(messages or ())[-1:] or [{}]
    return str(last[0].get("content") or "").startswith(PLAN_RESULT)
