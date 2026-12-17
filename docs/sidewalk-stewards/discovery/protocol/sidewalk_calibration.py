"""Calibration on the development windows of the Sequential Discovery of
Sidewalk Error Types protocol, before discovery.

``compare_judgments`` sets independent human and agent novelty judgments of
the same draft catalogue side by side: missed and overcalled novelties,
unresolved cases on each side, agreement and processing and review time.
``repeatability`` compares the agent's reruns of a prespecified subset in
novelty and assessability. ``propose_unresolved_limits`` turns the
development run into maximum unresolved shares by sector and band and a
minimum reporting count, which ``adopt_limits`` writes into the city's
settings with the lead's sign-off before formal sampling.

Development windows stay apart from discovery, audit and confirmation:
``check_development_only`` refuses any other block.
"""

from __future__ import annotations

import math
import time

from sidewalk_frame import FramePartition
from sidewalk_stats import cohen_kappa, wilson_upper

#: What node code calls.
__all__ = [
    "check_development_only",
    "judgment_from_assessment",
    "compare_judgments",
    "repeatability",
    "propose_unresolved_limits",
    "adopt_limits",
]


def check_development_only(block_ids: list[str], partition: FramePartition) -> None:
    """Raise unless every block is a development block."""
    dev = set(partition.order["development"])
    others = [b for b in block_ids if b not in dev]
    if others:
        raise ValueError(f"calibration uses development windows only; not development: {others}")


def judgment_from_assessment(assessment: dict, seconds: float | None = None) -> dict:
    """A judgment (assessable, novelty, pairs, seconds) from the agent's
    disposition as ``LocalVisionAgent.assess`` returns it."""
    disposition = assessment.get("disposition")
    return {
        "assessable": disposition in ("assessable", "proposed_novelty"),
        "novelty": disposition == "proposed_novelty",
        "pairs": assessment.get("proposals") or [],
        "reason": assessment.get("reason"),
        "seconds": seconds,
    }


def compare_judgments(rows: list[dict]) -> dict:
    """Human against agent on the development windows.

    Each row has ``block_id``, ``sector``, ``band`` and two judgments,
    ``human`` and ``agent``, each ``{assessable, novelty, seconds}`` made
    independently against the same draft catalogue.
    """
    out = {"windows": len(rows), "both_assessable": 0, "agree": 0, "missed": [], "overcalled": [],
           "unresolved_human": [], "unresolved_agent": [], "unresolved_disagreement": [],
           "seconds_human": 0.0, "seconds_agent": 0.0}
    pairs = []
    for r in rows:
        h, a = r["human"], r["agent"]
        out["seconds_human"] += float(h.get("seconds") or 0)
        out["seconds_agent"] += float(a.get("seconds") or 0)
        if not h["assessable"]:
            out["unresolved_human"].append(r["block_id"])
        if not a["assessable"]:
            out["unresolved_agent"].append(r["block_id"])
        if h["assessable"] != a["assessable"]:
            out["unresolved_disagreement"].append(r["block_id"])
        if h["assessable"] and a["assessable"]:
            out["both_assessable"] += 1
            pairs.append((bool(h["novelty"]), bool(a["novelty"])))
            if h["novelty"] and not a["novelty"]:
                out["missed"].append(r["block_id"])
            elif a["novelty"] and not h["novelty"]:
                out["overcalled"].append(r["block_id"])
            else:
                out["agree"] += 1
        status = lambda j: "unresolved" if not j["assessable"] else ("novelty" if j["novelty"] else "zero")  # noqa: E731
        r.setdefault("_status", (status(h), status(a)))
    out["novelty_kappa"] = cohen_kappa(pairs) if pairs else float("nan")
    out["status_kappa"] = cohen_kappa([r["_status"] for r in rows]) if rows else float("nan")
    human_yes = sum(1 for h, _ in pairs if h)
    out["agent_sensitivity"] = (human_yes - len(out["missed"])) / human_yes if human_yes else float("nan")
    for r in rows:
        r.pop("_status", None)
    return out


def repeatability(first: dict[str, dict], rerun: dict[str, dict]) -> dict:
    """Agreement between the agent's first run and its rerun of the same
    windows, in novelty and in assessability (proportion and kappa)."""
    ids = sorted(set(first) & set(rerun))
    if not ids:
        return {"windows": 0}
    nov = [(first[i]["novelty"], rerun[i]["novelty"]) for i in ids]
    ass = [(first[i]["assessable"], rerun[i]["assessable"]) for i in ids]
    return {
        "windows": len(ids),
        "novelty_agreement": sum(x == y for x, y in nov) / len(ids),
        "assessability_agreement": sum(x == y for x, y in ass) / len(ids),
        "novelty_kappa": cohen_kappa(nov),
        "assessability_kappa": cohen_kappa(ass),
        "changed": [i for i, (n, a) in zip(ids, zip(nov, ass)) if n[0] != n[1] or a[0] != a[1]],
    }


def _round_up(x: float, step: float) -> float:
    return min(1.0, math.ceil(x / step - 1e-9) * step)


def propose_unresolved_limits(rows: list[dict], *, ceiling: float = 0.5, step: float = 0.05,
                              min_reporting_count: int = 3) -> dict:
    """Maximum unresolved shares by band and by sector from the development
    run: the Wilson 95% upper bound of the agent's observed unresolved share
    in each stratum, rounded up to *step* and held at most *ceiling*; ``*`` is
    the pooled limit for a stratum the run did not cover. The minimum
    reporting count is the researcher's choice, recorded with them."""
    def limits_by(key: str) -> dict:
        cells: dict[str, list[int]] = {}
        for r in rows:
            cell = cells.setdefault(str(r[key]), [0, 0])
            cell[0] += int(not r["agent"]["assessable"])
            cell[1] += 1
        out = {k: _round_up(min(ceiling, wilson_upper(u, n)), step) for k, (u, n) in cells.items()}
        u_all = sum(v[0] for v in cells.values())
        n_all = sum(v[1] for v in cells.values())
        out["*"] = _round_up(min(ceiling, wilson_upper(u_all, n_all)), step)
        return out

    return {
        "max_share_by_band": limits_by("band"),
        "max_share_by_sector": limits_by("sector"),
        "min_reporting_count": int(min_reporting_count),
        "rule": (f"Wilson 95% upper bound of the development unresolved share, rounded up to {step}, "
                 f"at most {ceiling}; whole-frame claim withheld when a stratum passes its limit or has "
                 f"fewer than {min_reporting_count} assessable windows"),
    }


def adopt_limits(config_dict: dict, limits: dict, lead: str, reason: str) -> dict:
    """The city's settings with the limits recorded, signed off by the lead,
    before formal sampling."""
    if not lead:
        raise ValueError("the protocol lead signs off the limits")
    out = dict(config_dict)
    out["unresolved_limits"] = {**limits, "signed_off_by": lead, "reason": reason, "at": time.time()}
    return out
