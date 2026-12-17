"""The statistics of the Sequential Discovery of Sidewalk Error Types protocol:
the stopping boundary of each catalogue attempt (``attempt_boundary``), the
risk it spends (``attempt_risk``), the fixed audit size and its upper bound
(``audit_size``, ``zero_finding_upper_bound``), the exact zero-finding
probability of a draw without replacement (``hypergeometric_zero_probability``),
the chance of a stop at a true novelty rate (``stop_probability``),
recurrence agreement (``positive_agreement``), block-clustered error-rate
differences (``clustered_rate_difference``) and Holm's correction
(``holm_adjust``).

Standard library only, so the coordinator, the tests and a node run the same
arithmetic.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

#: What node code calls.
__all__ = [
    "attempt_risk",
    "attempt_boundary",
    "boundary_table",
    "audit_size",
    "zero_finding_upper_bound",
    "hypergeometric_zero_probability",
    "stop_probability",
    "positive_agreement",
    "clustered_rate_difference",
    "holm_adjust",
    "wilson_upper",
    "cohen_kappa",
]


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


def boundary_table(attempts: int = 5, delta: float = 0.05, alpha: float = 0.025) -> list[dict]:
    """The protocol's table: each attempt's assigned risk and boundary."""
    return [
        {"attempt": j, "risk": attempt_risk(j, alpha), "boundary": attempt_boundary(j, delta, alpha)}
        for j in range(1, attempts + 1)
    ]


def audit_size(delta: float = 0.05, alpha: float = 0.025) -> int:
    """The fixed audit's assessable windows: the smallest ``n`` whose zero
    findings put the one-sided ``1 - alpha`` upper bound at or below *delta*
    (72 at the protocol's settings)."""
    _check_rate("delta", delta)
    _check_rate("alpha", alpha)
    n = math.ceil(math.log(alpha) / math.log1p(-delta))
    while (1.0 - delta) ** n > alpha:
        n += 1
    return n


def zero_finding_upper_bound(n: int, alpha: float = 0.025) -> float:
    """The exact one-sided ``1 - alpha`` upper bound of a rate after *n*
    independent draws with zero findings: ``1 - alpha ** (1 / n)``."""
    if n < 1:
        raise ValueError("n must be positive")
    _check_rate("alpha", alpha)
    return 1.0 - alpha ** (1.0 / n)


def hypergeometric_zero_probability(population: int, novel: int, draws: int) -> float:
    """The chance that *draws* windows taken uniformly without replacement from
    *population*, of which *novel* would yield a verified novelty, hold none:
    ``C(N - K, n) / C(N, n)``."""
    if not (0 <= novel <= population) or not (0 <= draws <= population):
        raise ValueError("need 0 <= novel <= population and 0 <= draws <= population")
    if draws > population - novel:
        return 0.0
    return math.comb(population - novel, draws) / math.comb(population, draws)


def stop_probability(true_rate: float, attempt: int = 1, delta: float = 0.05, alpha: float = 0.025) -> float:
    """The chance that attempt *attempt* reaches its boundary when each fresh
    assessable window yields a novelty with probability *true_rate*,
    independently (about 42% for the first attempt at a 1% rate)."""
    if not (0.0 <= true_rate <= 1.0):
        raise ValueError("true_rate must lie in [0, 1]")
    return (1.0 - true_rate) ** attempt_boundary(attempt, delta, alpha)


def positive_agreement(pairs: Iterable[tuple[bool, bool]]) -> float:
    """Positive agreement of two raters' paired yes/no judgments,
    ``2a / (2a + b + c)``; NaN when neither rater says yes."""
    a = b = c = 0
    for first, second in pairs:
        if first and second:
            a += 1
        elif first:
            b += 1
        elif second:
            c += 1
    denominator = 2 * a + b + c
    return float("nan") if denominator == 0 else 2 * a / denominator


def cohen_kappa(pairs: Iterable[tuple[object, object]]) -> float:
    """Cohen's kappa of two sets of categorical judgments of the same items;
    undefined if both raters give only one identical category."""
    pairs = list(pairs)
    if not pairs:
        return float("nan")
    categories = sorted({str(x) for pair in pairs for x in pair})
    n = len(pairs)
    observed = sum(1 for x, y in pairs if str(x) == str(y)) / n
    expected = 0.0
    for cat in categories:
        p1 = sum(1 for x, _ in pairs if str(x) == cat) / n
        p2 = sum(1 for _, y in pairs if str(y) == cat) / n
        expected += p1 * p2
    if expected >= 1.0:
        return float("nan")
    return (observed - expected) / (1.0 - expected)


def wilson_upper(successes: int, trials: int, z: float = 1.959963984540054) -> float:
    """The Wilson score interval's upper end for a proportion; 1.0 with no
    trials."""
    if trials <= 0:
        return 1.0
    p = successes / trials
    centre = p + z * z / (2 * trials)
    spread = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials))
    return min(1.0, (centre + spread) / (1 + z * z / trials))


def _normal_two_sided_p(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2.0))


def clustered_rate_difference(
    opportunities: Sequence[dict],
    *,
    outcome: str,
    exposure: str = "condition",
    block: str = "block_id",
    z: float = 1.959963984540054,
) -> dict:
    """The difference in error rate between opportunities with and without a
    condition, with a confidence interval that accounts for block-level
    sampling.

    Each opportunity is a dict with a 0/1 *outcome* (``mask_error`` or
    ``network_error``), a 0/1 *exposure* and its *block*. Each group's rate is
    a ratio estimator over blocks, and its variance the between-block
    linearization variance (``n / (n - 1)`` corrected), so opportunities in one
    block are not treated as independent. Correctly mapped opportunities count
    in both denominators. Returns the two rates, the difference, its standard
    error, interval, two-sided p-value and the counts of opportunities and
    blocks in each group; ``supported`` is false when a group has fewer than
    two blocks or there is no information about variance. For shared blocks
    (e.g. matched pairs), use a common block score for the contrast.
    This is an unadjusted large-sample estimate, so match controls before
    calling and assess whether there are enough independent blocks.
    """
    groups: dict[int, dict[str, list[int]]] = {0: {}, 1: {}}
    for row in opportunities:
        if row[exposure] not in (0, 1) or row[outcome] not in (0, 1):
            raise ValueError("outcome and exposure must be numeric binary values")
        if row[block] is None or not str(row[block]).strip():
            raise ValueError("a block ID is required")
        g = int(row[exposure])
        groups[g].setdefault(str(row[block]), []).append(1 if row[outcome] else 0)

    def summary(blocks: dict[str, list[int]]) -> tuple[float, float, int, int]:
        totals = [(sum(v), len(v)) for v in blocks.values()]
        m = len(totals)
        y = sum(t[0] for t in totals)
        n = sum(t[1] for t in totals)
        if n == 0:
            return float("nan"), float("nan"), 0, m
        rate = y / n
        if m < 2:
            return rate, float("nan"), n, m
        mean_size = n / m
        resid = [(yi - rate * ni) / mean_size for yi, ni in totals]
        var = (m / (m - 1)) * sum(r * r for r in resid) / (m * m)
        return rate, var, n, m

    r1, v1, n1, m1 = summary(groups[1])
    r0, v0, n0, m0 = summary(groups[0])
    diff = r1 - r0
    supported = m1 >= 2 and m0 >= 2
    if supported and groups[1].keys() & groups[0].keys():
        # Difference of block influence scores retains the within-block covariance.
        ids = groups[1].keys() | groups[0].keys()
        scores = []
        for key in ids:
            exposed = groups[1].get(key, [])
            control = groups[0].get(key, [])
            scores.append((sum(exposed) - r1 * len(exposed)) / n1
                          - (sum(control) - r0 * len(control)) / n0)
        variance = len(ids) / (len(ids) - 1) * sum(s**2 for s in scores)
    else:
        variance = v1 + v0
    se = math.sqrt(variance) if supported else float("nan")
    supported = supported and se > 0
    p = _normal_two_sided_p(diff / se) if supported else float("nan")
    return {
        "outcome": outcome,
        "rate_with": r1,
        "rate_without": r0,
        "difference": diff,
        "se": se,
        "ci": (diff - z * se, diff + z * se) if supported else (float("nan"), float("nan")),
        "p_value": p,
        "opportunities_with": n1,
        "opportunities_without": n0,
        "blocks_with": m1,
        "blocks_without": m0,
        "supported": supported,
    }


def holm_adjust(p_values: dict[str, float], alpha: float = 0.05) -> dict[str, dict]:
    """Holm's step-down correction over a prespecified family: each test's
    adjusted p-value and whether it is rejected at *alpha*. A NaN p-value (an
    unsupported comparison) is never rejected and still counts
    toward the size of the prespecified family."""
    _check_rate("alpha", alpha)
    if any(not math.isnan(p) and not 0 <= p <= 1 for p in p_values.values()):
        raise ValueError("expected p-values between zero and one")
    finite = sorted(((p, k) for k, p in p_values.items() if not math.isnan(p)))
    m = len(p_values)
    out: dict[str, dict] = {}
    running = 0.0
    still_rejecting = True
    for i, (p, key) in enumerate(finite):
        adjusted = min(1.0, (m - i) * p)
        running = max(running, adjusted)
        reject = still_rejecting and p <= alpha / (m - i)
        if not reject:
            still_rejecting = False
        out[key] = {"p": p, "adjusted": running, "rejected": reject}
    for key, p in p_values.items():
        if math.isnan(p):
            out[key] = {"p": p, "adjusted": float("nan"), "rejected": False}
    return out
