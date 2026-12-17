"""Score one row per pair and reviewer. The first pass is always primary."""

__all__ = ["calibration_table", "compare_reviews"]

QUESTIONS = (
    "Sidewalk at both",
    "Driveway A",
    "Continues A",
    "No driveway B",
    "Comparable",
)


def _decision(items):
    if "N" in items:
        return "Exclude"
    return "Defer" if "?" in items else "Retain"


def _validate(votes):
    if not isinstance(votes, str) or len(votes) != 5 or set(votes) - set("YN?"):
        raise ValueError("Expected five ordered Y, N or ? answers")
    return votes


def _compare(case, human, reviewer, pair):
    h = _validate(human["items"])
    first, repeat = (_validate(pair[k]["items"]) for k in ("first", "repeat"))
    shadow = pair["first"]["shadow_B"]
    noted = human["shadow_B"]
    if any(
        s not in ("Y", "N", "?") for s in (shadow, noted, pair["repeat"]["shadow_B"])
    ):
        raise ValueError("Invalid shadow answer")
    reasons = []
    if _decision(h) != _decision(first):
        reasons.append("Decision differs")
    if _decision(first) != _decision(repeat):
        reasons.append("Decision changed on repeat")
    if "?" in h + first + repeat:
        reasons.append("Unclear evidence")
    if "Y" in (shadow, noted, pair["repeat"]["shadow_B"]):
        reasons.append("Check visibility at B")
    for q, a, b, c in zip(QUESTIONS, h, first, repeat):
        if a != b or b != c:
            reasons.append(q)
    return {
        "case": case,
        "reviewer": reviewer,
        "check": bool(reasons),
        "reason": " · ".join(reasons),
        "human": _decision(h),
        "first": _decision(first),
        "repeat": _decision(repeat),
        "human_items": h,
        "first_items": first,
        "repeat_items": repeat,
        "human_shadow_B": noted,
        "first_shadow_B": shadow,
        "repeat_shadow_B": pair["repeat"]["shadow_B"],
    }


def _metrics(rows):
    # A repeat contributes to stability only. Absence of a shadow note is unknown.
    items = [
        (a, b, c)
        for r in rows
        for a, b, c in zip(r["human_items"], r["first_items"], r["repeat_items"])
    ]
    known = [(a, b) for a, b, _ in items if a != "?"]
    valid = [r for r in rows if r["human"] != "Defer"]
    shadows = [r for r in rows if r["human_shadow_B"] == "Y"]
    return {
        "pairs": len(rows),
        "check": sum(r["check"] for r in rows),
        "known_items": len(known),
        "matches": sum(a == b for a, b in known),
        "always_yes": sum(a == "Y" for a, _ in known),
        "decisive": sum(b != "?" for _, b in known),
        "unclear": sum(b == "?" for _, b, _ in items),
        "known_decisions": len(valid),
        "decision_matches": sum(r["human"] == r["first"] for r in valid),
        "always_retain": sum(r["human"] == "Retain" for r in valid),
        "stable_items": sum(b == c for _, b, c in items),
        "stable_decisions": sum(r["first"] == r["repeat"] for r in rows),
        "reported_shadows": len(shadows),
        "shadows_found": sum(r["first_shadow_B"] == "Y" for r in shadows),
        "by_question": {
            q: {
                "known": sum(a != "?" for a, b, c in items[i::5]),
                "matches": sum(a == b != "?" for a, b, c in items[i::5]),
                "unclear": sum(b == "?" for a, b, c in items[i::5]),
            }
            for i, q in enumerate(QUESTIONS)
        },
    }


def compare_reviews(packet):
    """Compare every reviewer against the same human decisions and return counts and queue."""
    if not isinstance(packet, dict) or packet.get("schema") != "sidewalk-pairs-v1":
        raise ValueError("Load a sidewalk-pairs-v1 calibration packet")
    human = packet.get("human")
    reviewers = packet.get("reviewers")
    if (
        not isinstance(human, dict)
        or not human
        or not isinstance(reviewers, dict)
        or not reviewers
    ):
        raise ValueError("Human and reviewer records are required")
    summary, rows = {}, []
    for name, pairs in reviewers.items():
        if not isinstance(pairs, dict) or pairs.keys() != human.keys():
            raise ValueError("All reviewers must cover exactly the human case set")
        try:
            group = [_compare(case, h, name, pairs[case]) for case, h in human.items()]
        except (KeyError, TypeError) as exc:
            raise ValueError("Incomplete pair or missing repeat") from exc
        summary[name] = _metrics(group)
        rows.extend(group)
    rows.sort(key=lambda r: (not r["check"], r["case"], r["reviewer"]))
    return summary, rows


def calibration_table(packet):
    """Print first-pass agreement counts and return all pairs with human checks first."""
    import pandas as pd

    summary, rows = compare_reviews(packet)
    for name, m in summary.items():
        print(
            f"{name} · {m['matches']}/{m['known_items']} items agree "
            f"({m['always_yes']} if always yes), "
            f"{m['decision_matches']}/{m['known_decisions']} decisions agree, "
            f"{m['stable_decisions']}/{m['pairs']} stable, {m['check']} to check"
        )
    return pd.DataFrame(rows)
