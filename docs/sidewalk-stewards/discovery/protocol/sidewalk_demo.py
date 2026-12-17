"""The synthetic demonstration of the Sequential Discovery of Sidewalk Error
Types workflow: a made-up city of 12 sectors × 3 uncertainty bands, a
scripted stand-in for the local vision agent, and a named protocol lead,
run through every stage the protocol defines (``run_synthetic_demo``).

Each scenario returns what it shows and the facts behind it, so the tests
and the written report read the same run. ``python sidewalk_demo.py OUT``
writes ``OUT/synthetic_demo.json`` and ``OUT/synthetic_demo.md``.
"""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

from sidewalk_agent import LocalVisionAgent, ScriptedBackend, prompt_hash
from sidewalk_audit import AuditError, AuditSession, AuditVerdict
from sidewalk_catalogue import Catalogue, ErrorType
from sidewalk_config import CityConfig, config_hash
from sidewalk_confirm import Registry, RegistryError, error_susceptibility, recurrence_gate
from sidewalk_discovery import DiscoveryRun, ProtocolError, RunPlan
from sidewalk_frame import Block, blind_view, check_capacity, check_spatial_separation, partition_frame
from sidewalk_stats import boundary_table, stop_probability, zero_finding_upper_bound

#: What node code calls.
__all__ = ["synthetic_config", "synthetic_blocks", "new_run", "answer", "run_synthetic_demo",
           "write_report"]

LEAD = "Protocol Lead (synthetic)"


def synthetic_config(**overrides) -> CityConfig:
    """Illustrative settings for a synthetic city of 12 sectors."""
    data = {
        "city": "Synthetic",
        "sectors": [f"S{i:02d}" for i in range(1, 13)],
        "uncertainty": {"grayscale_threshold": 200, "band_names": ["zero", "low", "high"], "band_cuts": [0, 6470]},
        "novelty": {"delta": 0.05, "alpha_agent": 0.025, "alpha_audit": 0.025},
        "partitions": {"discovery_cap": 360, "exploration_per_cell": 3, "development_per_cell": 1,
                       "audit_assessable": 72, "audit_blocks": 110, "confirmation_blocks": 60},
        "confirmation": {"recurrence_min_features": 6, "recurrence_min_blocks": 3,
                         "recurrence_min_agreement": 0.80, "family_alpha": 0.05},
        "unresolved_limits": None,
        "seed": 7,
    }
    data.update(overrides)
    return CityConfig.from_dict(data)


def synthetic_blocks(config: CityConfig, per_cell: int = 22) -> list[Block]:
    """*per_cell* blocks in every (sector, band) cell, each with its own focal
    tile and saved layers, plus one previously reviewed block and one that
    overlaps another's tile, which the exclusions take out."""
    band_pixels = {"zero": 0, "low": 3000, "high": 9000}
    blocks = []
    counter = itertools.count(1)
    for sector, band in config.cells:
        for _ in range(per_cell):
            n = next(counter)
            blocks.append(Block(
                block_id=f"B{n:04d}", sector=sector, neighborhood=f"{sector}-N{n % 4}",
                flagged_pixels=band_pixels[band], band=band, tiles=[f"t{n:05d}"],
                context_tiles=[f"t{n:05d}-n", f"t{n:05d}-s"], imagery_path=f"synthetic/{n}.png",
                mask_path=f"synthetic/{n}-mask.png", network_path="" if n % 50 == 0 else f"synthetic/{n}-net.geojson",
            ))
    blocks.append(Block(block_id="X-reviewed", sector="S01", band="zero", tiles=["tx1"], previously_reviewed=True))
    blocks.append(Block(block_id="X-overlap", sector="S01", band="zero", tiles=[blocks[0].tiles[0]]))
    return blocks


def answer(kind: str, block_id: str = "", **extra) -> dict:
    """A well-formed scripted assessment: ``zero`` (assessable, correctly
    mapped or a known type), ``novel`` (a supported proposal), ``unresolved``,
    or ``unsupported`` (a proposal that cites no visible evidence)."""
    base = {
        "feature": {"feature_id": f"{block_id}:focal", "description": "sidewalk along the block face",
                    "visible_extent": "full window", "curb_buffer_context": "curb with planting strip",
                    "visibility_limits": "none"},
        "conditions": ["planting strip buffer"],
        "mask": {"status": "correct", "findings": [], "evidence": []},
        "network": {"status": "correct", "findings": [], "evidence": []},
        "reference": None, "known_types": [], "proposed_novelties": [],
        "review_status": "assessable", "unresolved_reason": None,
    }
    if kind == "unresolved":
        base.update(review_status="unresolved", unresolved_reason=extra.get("reason", "dense canopy"))
    elif kind in ("novel", "unsupported"):
        evidence = [{"layer": "network", "location": [120, 80], "note": "network ends at plaza edge"}]
        if kind == "novel":
            evidence.insert(0, {"layer": "image", "location": [118, 84], "note": "paving continues into plaza"})
        base["conditions"].append("path enters paved plaza")
        base["network"] = {"status": "discrepancy", "findings": ["route ends at the plaza edge"], "evidence": evidence}
        base["proposed_novelties"] = [{
            "feature_id": f"{block_id}:focal", "condition": extra.get("condition", "sidewalk continues through a paved transition"),
            "discrepancy": "network ends at the transition's edge", "layer": "network", "kind": "termination",
            "why_outside_catalogue": "no frozen type covers a network ending at a paved transition",
            "evidence": evidence,
        }]
    return base


def new_run(config: CityConfig | None = None, *, clock=None):
    """A fresh run on the synthetic frame: (run, partition, config)."""
    config = config or synthetic_config()
    partition = partition_frame(synthetic_blocks(config), config)
    plan = RunPlan(protocol_lead=LEAD, model={"backend": "scripted", "model": "scripted", "temperature": 0.0, "seed": 0},
                   prompt_hash=prompt_hash(), frame_hash=partition.frame_hash, config_hash=config_hash(config),
                   seed=partition.seed)
    ticks = itertools.count()
    run = DiscoveryRun(config, partition, plan, Catalogue(), clock=clock or (lambda: float(next(ticks))))
    return run, partition, config


def _first_catalogue(run: DiscoveryRun) -> None:
    for t in (
        ErrorType("T1", "planting strip between curb and walk", "mask spills into the planting strip", "mask",
                  "mask pixels on vegetation beside the walk"),
        ErrorType("T2", "driveway apron crossing the walk", "network breaks at the apron", "network",
                  "same route visible on both sides of the apron"),
    ):
        run.catalogue.add(t)


def explore(run: DiscoveryRun, agent: LocalVisionAgent, script=lambda i, b: "zero") -> None:
    """Screen the whole exploration wave with the agent and build the first
    catalogue."""
    i = 0
    while True:
        try:
            block_id = run.next_window()
        except ProtocolError:
            break
        view = blind_view(run.partition.blocks[block_id])
        agent.backend.answers = lambda user, k=script(i, block_id), b=block_id: answer(k, b)
        run.record_exploration(block_id, agent.assess(view, run.catalogue.definitions()))
        i += 1
    _first_catalogue(run)
    run.open_formal_stream(LEAD)


def screen(run: DiscoveryRun, agent: LocalVisionAgent, kinds) -> list[dict]:
    """Screen formal windows in the locked order, one per entry of *kinds*,
    each through the agent; stops early when discovery closes or pauses."""
    out = []
    for kind in kinds:
        block_id = run.next_window()
        view = blind_view(run.partition.blocks[block_id])
        agent.backend.answers = lambda user, k=kind, b=block_id: answer(k, b)
        out.append(run.record_window(block_id, agent.assess(view, run.catalogue.definitions())))
        if run.stage != "formal" or run.pending is not None:
            break
    return out


def _agent() -> LocalVisionAgent:
    ticks = itertools.count()
    return LocalVisionAgent(ScriptedBackend(lambda user: answer("zero")), clock=lambda: float(next(ticks)))


# -- scenarios ------------------------------------------------------------------

def scenario_first_attempt() -> dict:
    run, partition, config = new_run()
    agent = _agent()
    explore(run, agent)
    screen(run, agent, ["zero"] * 85)
    at_85 = run.status()
    screen(run, agent, ["zero"])
    at_86 = run.status()
    return {
        "shows": "The first attempt continues at 85 qualifying windows and freezes at 86.",
        "at_85": {k: at_85[k] for k in ("stage", "attempt", "zero_count", "boundary")},
        "at_86": {k: at_86[k] for k in ("stage", "attempt", "zero_count", "boundary")},
        "stop_decision": run.stop_decision,
        "screened_including_exploration": run.screened,
        "exploration_windows": len(partition.order["exploration"]),
        "agent_calls_logged": len(agent.log),
        "agent_saw_band": any("band" in json.loads(e["prompt"]["user"])["window"] for e in agent.log),
        "passed": at_85["stage"] == "formal" and at_86["stage"] == "frozen" and at_86["zero_count"] == 86,
    }


def scenario_verified_novelty() -> dict:
    run, _, _ = new_run()
    agent = _agent()
    explore(run, agent)
    screen(run, agent, ["zero"] * 39 + ["novel"])
    paused = run.status()
    draw_refused = False
    try:
        run.next_window()
    except ProtocolError:
        draw_refused = True
    non_lead_refused = False
    try:
        run.verify_proposal("agent", "verified", "self-verification", ErrorType("X", "c", "d", "network"))
    except ProtocolError:
        non_lead_refused = True
    run.verify_proposal(LEAD, "verified", "frozen catalogue leaves this condition-error pair uncoded",
                        ErrorType("T3", "sidewalk continues through a paved transition",
                                  "network ends at the transition's edge", "network",
                                  "paving visible past the network's end"))
    after = run.status()
    screen(run, agent, ["zero"] * 106)
    at_106 = run.status()
    screen(run, agent, ["zero"])
    return {
        "shows": "A verified novelty starts a new attempt (worked example: freeze at assessable window 147).",
        "paused_after_proposal": paused["paused"],
        "draw_refused_while_paused": draw_refused,
        "non_lead_verification_refused": non_lead_refused,
        "after_verification": {k: after[k] for k in ("attempt", "boundary", "zero_count", "catalogue_version")},
        "first_attempt_zeros_kept": run.attempts[0]["closed_at_assessable"],
        "at_106_of_107": at_106["stage"],
        "stop_decision": run.stop_decision,
        "passed": (paused["paused"] and draw_refused and non_lead_refused and after["attempt"] == 2
                   and after["boundary"] == 107 and at_106["stage"] == "formal"
                   and run.stop_decision["assessable_window"] == 147),
    }


def scenario_unresolved_budget() -> dict:
    run, _, config = new_run()
    agent = _agent()
    explore(run, agent)
    # 60 zeros, then a verified novelty opens attempt 2 (boundary 107); after it two of every three
    # draws are unresolved, so the 360 ceiling is spent before the boundary.
    screen(run, agent, ["zero"] * 60 + ["novel"])
    run.verify_proposal(LEAD, "verified", "outside the frozen definitions",
                        ErrorType("T3", "sidewalk continues through a paved transition",
                                  "network ends at the transition's edge", "network"))
    screen(run, agent, itertools.islice(itertools.cycle(["unresolved", "unresolved", "zero"]), 400))
    st = run.status()
    unresolved = sum(1 for r in run.records if r["stage"] == "formal" and r["disposition"] == "unresolved")
    refused = False
    try:
        run.next_window()
    except ProtocolError:
        refused = True
    return {
        "shows": ("Unresolved draws count toward the 360-window ceiling; with saturation unestablished the "
                  "provisional catalogue is kept and the remaining requirement reported."),
        "screened": st["screened"],
        "ceiling": config.discovery_cap,
        "formal_unresolved": unresolved,
        "zero_count": st["zero_count"],
        "stop_decision": run.stop_decision,
        "catalogue_types_kept": sorted(run.catalogue.types),
        "further_draws_refused": refused,
        "coverage": run.coverage_report(),
        "passed": (st["stage"] == "saturation_unestablished" and st["screened"] == 360 and unresolved > 0
                   and st["attempt"] == 2
                   and run.stop_decision["remaining_evidence"] == 107 - st["zero_count"] > 0
                   and run.stop_decision["catalogue_status"] == "provisional"
                   and sorted(run.catalogue.types) == ["T1", "T2", "T3"] and refused),
    }


def scenario_rejections_and_duplicates() -> dict:
    run, partition, _ = new_run()
    agent = _agent()
    explore(run, agent)
    screen(run, agent, ["zero"] * 10 + ["novel"])
    run.verify_proposal(LEAD, "rejected_supported", "evidence shows it is type T2")
    after_reject = run.zero_count
    screen(run, agent, ["novel"])
    run.verify_proposal(LEAD, "inconclusive", "shadow hides the plaza edge")
    after_inconclusive = run.zero_count
    unsupported = screen(run, agent, ["unsupported"])[0]
    # a later discovery block that shows an already-reviewed feature
    nxt = run.next_window()
    first = run.records[-1]["block_id"]
    partition.blocks[nxt].feature_id = partition.blocks[first].feature_id
    dup = screen(run, agent, ["zero"])[0]
    blocked = False
    try:
        run.next_window()
    except ProtocolError:
        blocked = True
    run.resolve_frame_defect(LEAD, "feature ids reassigned; overlap rule rerun on the remaining frame")
    run.material_change(LEAD, "split T1 into strip and verge variants",
                        revise=lambda c: c.revise("T1", condition="planting strip or grass verge"))
    return {
        "shows": ("A rejected proposal counts as zero only with supporting evidence, an inconclusive check and an "
                  "unsupported proposal count as unresolved, a duplicate feature leaves the count unchanged and "
                  "pauses for the frame fix, and a material change opens a new attempt."),
        "zero_after_rejected_supported": after_reject,
        "zero_after_inconclusive": after_inconclusive,
        "unsupported_disposition": unsupported["disposition"],
        "duplicate_disposition": dup["disposition"],
        "blocked_until_frame_fixed": blocked,
        "attempt_after_material_change": run.attempt,
        "boundary_after_material_change": run.boundary(),
        "passed": (after_reject == 11 and after_inconclusive == 11 and unsupported["disposition"] == "unresolved"
                   and dup["disposition"] == "duplicate" and blocked and run.attempt == 2 and run.boundary() == 107),
    }


def _frozen_run():
    run, partition, config = new_run()
    agent = _agent()
    explore(run, agent)
    screen(run, agent, ["zero"] * 86)
    return run, partition, config


def scenario_blind_audit() -> dict:
    run, partition, config = _frozen_run()
    findings = {b: answer("zero", b) | {"known_types": [{"type_id": "T1"}]} for b in partition.order["audit"]}
    audit = AuditSession(partition, run.catalogue, run.stop_decision["catalogue_hash"],
                         assessable_target=config.audit_assessable, agent_findings=findings)
    first = audit.next_window()
    card = audit.card()
    concealed_before_lock = False
    try:
        audit.agent_finding(first)
    except AuditError:
        concealed_before_lock = True
    leaks = [k for k in ("band", "flagged_pixels", "confidence_path", "agent", "known_types") if k in card]
    for layer, ok in audit.current.layers_available.items():
        if ok:
            audit.record(AuditVerdict(layer, "looks_right"))
    audit.lock("Reviewer A")
    revealed_after_lock = bool(audit.agent_finding(first))
    unclear = 0
    while not audit.finished():
        audit.next_window()
        win = audit.current
        for layer, ok in win.layers_available.items():
            if ok:
                verdict = "unclear" if len(audit.windows) % 9 == 0 else "looks_right"
                audit.record(AuditVerdict(layer, verdict))
        audit.lock("Reviewer A")
        unclear += int(not win.comparison["assessable"])
    passed_result = audit.result()

    # a second audit where the reviewer finds a supported uncatalogued pair
    audit2 = AuditSession(partition, run.catalogue, run.stop_decision["catalogue_hash"],
                          assessable_target=config.audit_assessable, agent_findings=findings)
    audit2.next_window()
    audit2.record(AuditVerdict("mask", "mark_error", location=(40.0, 22.0), note="mask misses the ramp",
                               condition="curb ramp at mid-block crossing", discrepancy="mask omits the ramp"))
    if audit2.current.layers_available["network"]:
        audit2.record(AuditVerdict("network", "looks_right"))
    comp = audit2.lock("Reviewer B")
    audit2.verify_uncatalogued(LEAD, comp["block_id"], True, "no frozen type covers mid-block ramps")
    unmet = audit2.result()
    return {
        "shows": "Audit results stay blind until the reviewer locks a verdict; 72 clean assessable windows pass.",
        "card_keys": sorted(card),
        "card_leaks": leaks,
        "concealed_before_lock": concealed_before_lock,
        "revealed_after_lock": revealed_after_lock,
        "audit_upper_bound": zero_finding_upper_bound(config.audit_assessable, config.alpha_audit),
        "result_clean": passed_result,
        "unclear_windows_drawn_extra": unclear,
        "result_with_uncatalogued": unmet,
        "passed": (concealed_before_lock and revealed_after_lock and not leaks
                   and passed_result["outcome"] == "passed" and passed_result["assessable"] == 72
                   and passed_result["drawn"] == 72 + unclear and unmet["outcome"] == "unmet"),
    }


def scenario_publication() -> dict:
    run, partition, config = new_run()
    agent = _agent()
    explore(run, agent)
    early = Registry(run.catalogue, run.stop_decision)
    refused_before_freeze = False
    try:
        early.open()
    except RegistryError:
        refused_before_freeze = True
    screen(run, agent, ["zero"] * 86)
    reg = Registry(run.catalogue, run.stop_decision)
    reg.open()
    reg.record_lookup("T1", "local_variant", "vegetation_overspill")
    steps = {}
    for label, action in (
        ("publish_unconfirmed", lambda: reg.publish("T1", confirm=True)),
    ):
        try:
            action()
            steps[label] = "allowed"
        except RegistryError as exc:
            steps[label] = f"refused: {exc}"
    conf_blocks = partition.order["confirmation"]
    judgments = [{"feature_id": f"{b}:f", "block_id": b, "rater_a": "R1", "rater_b": "R2",
                  "a": i < 8, "b": i < 8 or i == 9} for i, b in enumerate(conf_blocks[:20])]
    gate = recurrence_gate(judgments)
    opportunities = [{"block_id": b, "T1": int(i % 2 == 0), "mask_error": int(i % 2 == 0 and i % 3 != 0),
                      "network_error": int(i % 5 == 0)} for i, b in enumerate(conf_blocks)]
    susceptibility = error_susceptibility(opportunities, ["T1"])
    reg.record_confirmation("T1", gate, susceptibility)
    try:
        reg.publish("T1", confirm=True)
        steps["publish_unapproved"] = "allowed"
    except RegistryError as exc:
        steps["publish_unapproved"] = f"refused: {exc}"
    reg.approve("T1", "Researcher (synthetic)")
    try:
        reg.publish("T1")
        steps["publish_unconfirmed_flag"] = "allowed"
    except RegistryError as exc:
        steps["publish_unconfirmed_flag"] = f"refused: {exc}"
    published = reg.publish("T1", confirm=True)
    # a definition changed after lookup blocks further publication
    run.catalogue.next_version()
    run.catalogue.revise("T2", condition="driveway apron or alley mouth")
    try:
        reg.record_confirmation("T2", gate)
        reg.approve("T2", "Researcher (synthetic)")
        reg.publish("T2", confirm=True)
        steps["publish_after_change"] = "allowed"
    except RegistryError as exc:
        steps["publish_after_change"] = f"refused: {exc}"
    return {
        "shows": "Registry lookup waits for the freeze; publication requires confirmation and approval.",
        "registry_refused_before_freeze": refused_before_freeze,
        "steps": steps,
        "recurrence_gate": gate,
        "susceptibility": {k: {kk: v[kk] for kk in ("difference", "ci", "p_value", "holm_adjusted", "significant")}
                           for k, v in susceptibility.items()},
        "published": published["type_id"],
        "passed": (refused_before_freeze and gate["passed"]
                   and all(steps[k].startswith("refused") for k in steps)),
    }


def scenario_frame() -> dict:
    config = synthetic_config()
    blocks = synthetic_blocks(config)
    partition = partition_frame(blocks, config)
    again = partition_frame(list(reversed(blocks)), config)
    return {
        "shows": "The frame excludes documented cases, keeps partitions spatially separate and reproduces its draw.",
        "excluded": partition.excluded,
        "counts": {k: v["blocks"] for k, v in partition.counts().items()},
        "separation_problems": check_spatial_separation(partition),
        "capacity": check_capacity(partition, config),
        "reproduced": again.order == partition.order and again.frame_hash == partition.frame_hash,
        "boundaries": boundary_table(5),
        "stop_probability_at_1pct": stop_probability(0.01),
        "passed": (not check_spatial_separation(partition) and again.order == partition.order
                   and [r["boundary"] for r in boundary_table(3)] == [86, 107, 121]
                   and {e["rule"] for e in partition.excluded} == {"previous_review_exposure", "overlap"}),
    }


SCENARIOS = {
    "frame": scenario_frame,
    "first_attempt": scenario_first_attempt,
    "verified_novelty": scenario_verified_novelty,
    "unresolved_budget": scenario_unresolved_budget,
    "rejections_and_duplicates": scenario_rejections_and_duplicates,
    "blind_audit": scenario_blind_audit,
    "publication": scenario_publication,
}


def run_synthetic_demo() -> dict:
    """Every scenario's result, and whether all passed."""
    results = {name: fn() for name, fn in SCENARIOS.items()}
    return {"scenarios": results, "all_passed": all(r["passed"] for r in results.values())}


def _facts(name: str, r: dict) -> list[str]:
    """The numbers behind a scenario, as lines for the report."""
    stop = r.get("stop_decision") or {}
    if name == "frame":
        return [f"boundaries {[b['boundary'] for b in r['boundaries']]}; stop chance at a 1% true rate "
                f"{r['stop_probability_at_1pct']:.1%}", f"partitions {r['counts']}",
                f"exclusions {[e['rule'] for e in r['excluded']]}; draw reproduced: {r['reproduced']}"]
    if name == "first_attempt":
        return [f"after 85: {r['at_85']}", f"after 86: {r['at_86']}",
                f"screened incl. 108 exploration: {r['screened_including_exploration']}; agent saw band: {r['agent_saw_band']}"]
    if name == "verified_novelty":
        return [f"paused {r['paused_after_proposal']}, draw refused {r['draw_refused_while_paused']}, "
                f"non-lead refused {r['non_lead_verification_refused']}",
                f"after verification {r['after_verification']}; frozen at assessable window {stop.get('assessable_window')}"]
    if name == "unresolved_budget":
        return [f"screened {r['screened']} of {r['ceiling']}, {r['formal_unresolved']} formal unresolved",
                f"decision {stop.get('decision')} ({stop.get('why')}), attempt {stop.get('attempt')}, "
                f"{stop.get('zero_count')}/{stop.get('boundary')} zeros, {stop.get('remaining_evidence')} more needed",
                f"provisional catalogue kept: {r['catalogue_types_kept']}"]
    if name == "rejections_and_duplicates":
        return [f"zero after supported rejection {r['zero_after_rejected_supported']}, after inconclusive "
                f"{r['zero_after_inconclusive']}; unsupported -> {r['unsupported_disposition']}; "
                f"duplicate -> {r['duplicate_disposition']}, blocked {r['blocked_until_frame_fixed']}",
                f"material change -> attempt {r['attempt_after_material_change']}, boundary {r['boundary_after_material_change']}"]
    if name == "blind_audit":
        c = r["result_clean"]
        return [f"concealed before lock {r['concealed_before_lock']}, revealed after {r['revealed_after_lock']}, "
                f"card keys {r['card_keys']}",
                f"clean audit {c['outcome']}: {c['assessable']} assessable of {c['drawn']} drawn; upper bound "
                f"{r['audit_upper_bound']:.4f}", f"with a verified uncatalogued pair: {r['result_with_uncatalogued']['outcome']}"]
    if name == "publication":
        return [f"registry refused before freeze {r['registry_refused_before_freeze']}",
                *[f"{k}: {v}" for k, v in r["steps"].items()], f"published after all gates: {r['published']}"]
    return []


def write_report(out_dir: str | Path) -> dict:
    """Run the demonstration and write its JSON and a short Markdown report."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    report = run_synthetic_demo()
    (out / "synthetic_demo.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    lines = ["# Sidewalk Typology Reviewer: synthetic demonstration", ""]
    for name, r in report["scenarios"].items():
        lines.append(f"- **{name}**: {'PASS' if r['passed'] else 'FAIL'}. {r['shows']}")
        for fact in _facts(name, r):
            lines.append(f"  - {fact}")
    lines += ["", f"All scenarios passed: {report['all_passed']}"]
    (out / "synthetic_demo.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    result = write_report(sys.argv[1] if len(sys.argv) > 1 else "synthetic-demo")
    print(json.dumps({k: v["passed"] for k, v in result["scenarios"].items()}, indent=2))
    sys.exit(0 if result["all_passed"] else 1)
