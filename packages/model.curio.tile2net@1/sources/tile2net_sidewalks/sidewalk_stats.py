"""The stopping boundary of each catalogue attempt of the screen
(``attempt_boundary``) and the risk it spends (``attempt_risk``).

Standard library only.
"""

from __future__ import annotations

import math

__all__ = []


def _check_rate(name: str, value: float) -> None:
    if not (0.0 < value < 1.0):
        raise ValueError(f"{name} must lie strictly between 0 and 1, got {value!r}")


def attempt_risk(attempt: int, alpha: float = 0.025) -> float:
    """The false-stop risk spent on catalogue attempt *attempt*:
    ``alpha / (j (j + 1))``, whose sum over every attempt is *alpha*."""
    if attempt < 1:
        raise ValueError("attempts are numbered from 1")
    _check_rate("alpha", alpha)
    return alpha / (attempt * (attempt + 1))


def attempt_boundary(attempt: int, delta: float = 0.05, alpha: float = 0.025) -> int:
    """The number of consecutive fresh assessable zero-novelty windows that
    freezes attempt *attempt*: the smallest ``n`` with
    ``(1 - delta) ** n <= alpha_j``.

    At ``delta = 0.05`` and ``alpha = 0.025`` the first five are 86, 107,
    121, 131 and 139. The closed form ``ceil(ln(alpha_j) / ln(1 - delta))``
    is checked against the inequality itself, so a rounding error never
    moves the boundary.
    """
    _check_rate("delta", delta)
    risk = attempt_risk(attempt, alpha)
    n = max(1, math.ceil(math.log(risk) / math.log1p(-delta)))
    while n > 1 and (1.0 - delta) ** (n - 1) <= risk:
        n -= 1
    while (1.0 - delta) ** n > risk:
        n += 1
    return n
