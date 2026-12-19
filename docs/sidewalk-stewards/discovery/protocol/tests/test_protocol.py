"""Protocol decisions, statistical boundaries, and audit gates using synthetic cases."""

from __future__ import annotations

import itertools
import json
import math
from pathlib import Path

import pytest

MODULES = [
    "sidewalk_stats", "sidewalk_config", "sidewalk_frame", "sidewalk_catalogue", "sidewalk_agent",
    "sidewalk_discovery", "sidewalk_audit", "sidewalk_confirm", "sidewalk_calibration", "sidewalk_demo",
]


@pytest.fixture()
def m(monkeypatch):
    """Exercise the offline modules without a Curio installation."""
    import importlib
    import sys
    import types

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    # The standalone protocol and the installable calibration example each
    # provide a sidewalk_calibration module. Keep their import scopes separate.
    previous = {name: sys.modules.pop(name) for name in MODULES if name in sys.modules}
    try:
        yield types.SimpleNamespace(**{
            name.split("_", 1)[1]: importlib.import_module(name) for name in MODULES
        })
    finally:
        for name in MODULES:
            sys.modules.pop(name, None)
        sys.modules.update(previous)


# -- statistics --------------------------------------------------------------

def test_boundaries_and_risks_match_the_protocol(m):
    table = m.stats.boundary_table(5)
    assert [r["boundary"] for r in table] == [86, 107, 121, 131, 139]
    assert [round(r["risk"] * 100, 3) for r in table] == [1.25, 0.417, 0.208, 0.125, 0.083]
    for r in table:  # each boundary is the smallest n with (1 - delta)^n <= alpha_j
        assert 0.95 ** r["boundary"] <= r["risk"] < 0.95 ** (r["boundary"] - 1)
    assert sum(m.stats.attempt_risk(j) for j in range(1, 10_000)) == pytest.approx(0.025, rel=1e-3)


def test_audit_size_and_bound(m):
    assert m.stats.audit_size() == 72
    assert m.stats.zero_finding_upper_bound(72) == pytest.approx(0.04995, abs=1e-4)
    assert m.stats.stop_probability(0.01) == pytest.approx(0.42, abs=0.005)


def test_hypergeometric_bound_is_below_the_binomial_one(m):
    for n_pop, k in ((400, 20), (1000, 60)):
        for n in (10, 86):
            assert m.stats.hypergeometric_zero_probability(n_pop, k, n) <= (1 - k / n_pop) ** n + 1e-12
    assert m.stats.hypergeometric_zero_probability(10, 5, 6) == 0.0


def test_holm_and_agreement(m):
    holm = m.stats.holm_adjust({"a": 0.01, "b": 0.04, "c": 0.03})
    assert holm["a"]["rejected"] and not holm["b"]["rejected"] and not holm["c"]["rejected"]
    assert holm["a"]["adjusted"] == pytest.approx(0.03)
    assert m.stats.positive_agreement([(1, 1)] * 8 + [(1, 0)] + [(0, 1)]) == pytest.approx(16 / 18)
    assert math.isnan(m.stats.holm_adjust({"x": float("nan")})["x"]["adjusted"])


# -- configuration and frame -------------------------------------------------

def test_synthetic_configuration_reads_and_holds_the_protocol(m):
    cfg = m.config.CityConfig.from_dict(m.demo.synthetic_config().to_dict())
    assert cfg.city == "Synthetic" and len(cfg.sectors) == 12 and cfg.band_names == ["zero", "low", "high"]
    assert cfg.exploration_windows == 108 and cfg.development_windows == 36
    assert cfg.discovery_cap == 360 and cfg.formal_capacity == 252
    assert [cfg.boundary(j) for j in (1, 2, 3)] == [86, 107, 121]
    assert cfg.exploration_windows + cfg.boundary(1) + cfg.boundary(2) == 301
    assert cfg.exploration_windows + sum(cfg.boundary(j) for j in (1, 2, 3)) == 422
    assert [m.config.uncertainty_band(p, cfg.band_cuts, cfg.band_names) for p in (0, 1, 6470, 6471)] == [
        "zero", "low", "low", "high"]
    assert m.config.flagged_pixel_count([[0, 199, 200], [255, 10, 250]]) == 3


def test_frame_partitions_are_separate_reproducible_and_documented(m):
    cfg = m.demo.synthetic_config()
    blocks = m.demo.synthetic_blocks(cfg)
    part = m.frame.partition_frame(blocks, cfg)
    assert m.frame.check_spatial_separation(part) == []
    assert m.frame.reproduce_partition(list(reversed(blocks)), cfg, part)
    assert {e["rule"] for e in part.excluded} == {"previous_review_exposure", "overlap"}
    counts = part.counts()
    assert counts["development"]["blocks"] == 36 and counts["exploration"]["blocks"] == 108
    assert all(v == 1 for v in counts["development"]["by_cell"].values())
    assert all(v == 3 for v in counts["exploration"]["by_cell"].values())
    assert m.frame.check_capacity(part, cfg)["ok"]
    assert "band" not in m.frame.blind_view(part.blocks[part.order["discovery"][0]])


def test_a_holdout_group_stays_in_one_partition(m):
    cfg = m.demo.synthetic_config()
    blocks = m.demo.synthetic_blocks(cfg)
    for b in blocks[:5]:  # five blocks of one cell along one corridor
        b.group = "corridor-1"
    part = m.frame.partition_frame(blocks, cfg)
    grouped = [b.block_id for b in blocks if b.group == "corridor-1" and b.block_id in part.blocks]
    assert len(grouped) >= 4
    assert len({part.partition_of(b) for b in grouped}) == 1


# -- the sequential test -----------------------------------------------------

def test_first_attempt_continues_at_85_and_freezes_at_86(m):
    r = m.demo.scenario_first_attempt()
    assert r["at_85"] == {"stage": "formal", "attempt": 1, "zero_count": 85, "boundary": 86}
    assert r["at_86"]["stage"] == "frozen" and r["stop_decision"]["assessable_window"] == 86
    assert r["screened_including_exploration"] == 108 + 86
    assert r["agent_saw_band"] is False


def test_verified_novelty_starts_a_new_attempt_as_in_the_worked_example(m):
    r = m.demo.scenario_verified_novelty()
    assert r["paused_after_proposal"] and r["draw_refused_while_paused"] and r["non_lead_verification_refused"]
    assert r["after_verification"] == {"attempt": 2, "boundary": 107, "zero_count": 0, "catalogue_version": 1}
    assert r["first_attempt_zeros_kept"] == 40
    assert r["at_106_of_107"] == "formal"
    assert r["stop_decision"]["assessable_window"] == 147 and r["stop_decision"]["attempt"] == 2


def test_unresolved_draws_spend_the_ceiling_and_keep_the_provisional_catalogue(m):
    r = m.demo.scenario_unresolved_budget()
    assert r["screened"] == 360 and r["formal_unresolved"] > 0
    stop = r["stop_decision"]
    assert stop["decision"] == "saturation_unestablished" and stop["why"] == "budget_exhausted"
    assert stop["catalogue_status"] == "provisional" and stop["remaining_evidence"] == 107 - r["zero_count"] > 0
    assert r["catalogue_types_kept"] == ["T1", "T2", "T3"] and r["further_draws_refused"]
    assert r["coverage"]["whole_frame_claim"] is False  # no calibrated limits yet


def test_rejections_inconclusive_unsupported_duplicates_and_material_change(m):
    r = m.demo.scenario_rejections_and_duplicates()
    assert r["zero_after_rejected_supported"] == 11 and r["zero_after_inconclusive"] == 11
    assert r["unsupported_disposition"] == "unresolved" and r["duplicate_disposition"] == "duplicate"
    assert r["blocked_until_frame_fixed"]
    assert r["attempt_after_material_change"] == 2 and r["boundary_after_material_change"] == 107


def test_windows_follow_the_locked_order_and_exploration_comes_first(m):
    run, part, _ = m.demo.new_run()
    with pytest.raises(m.discovery.ProtocolError):
        run.open_formal_stream(m.demo.LEAD)  # exploration not screened yet
    second = part.order["exploration"][1]
    with pytest.raises(m.discovery.ProtocolError, match="locked order"):
        run.record_exploration(second, {"disposition": "assessable"})
    with pytest.raises(m.discovery.ProtocolError, match="protocol lead"):
        run.open_formal_stream("someone else")


def test_the_frame_running_out_reports_saturation_unestablished(m):
    cfg = m.demo.synthetic_config(partitions={
        "discovery_cap": 5000, "exploration_per_cell": 3, "development_per_cell": 1,
        "audit_assessable": 72, "audit_blocks": 110, "confirmation_blocks": 60})
    run, part, _ = m.demo.new_run(cfg)
    agent = m.demo._agent()
    m.demo.explore(run, agent)
    with pytest.raises(m.discovery.ProtocolError):
        m.demo.screen(run, agent, itertools.cycle(["unresolved"]))
    assert run.stop_decision["why"] == "frame_exhausted"
    assert run.screened == 108 + len(part.order["discovery"])


def test_run_record_holds_what_the_protocol_asks(m):
    run, _, _ = m.demo.new_run()
    agent = m.demo._agent()
    m.demo.explore(run, agent)
    m.demo.screen(run, agent, ["zero"] * 86)
    rec = run.run_record()
    for key in ("plan", "frame_hash", "seed", "ordered_windows", "holdouts", "excluded", "catalogue",
                "attempts", "records", "log", "coverage", "record_hash"):
        assert key in rec
    assert rec["attempts"][0]["boundary"] == 86 and rec["catalogue"]["frozen"]
    json.dumps(rec, default=str)


def test_calibrated_limits_gate_the_whole_frame_claim(m):
    cfg = m.demo.synthetic_config()
    rows = [{"block_id": f"d{i}", "sector": s, "band": b,
             "human": {"assessable": True, "novelty": i % 7 == 0, "seconds": 60},
             "agent": {"assessable": i % 6 != 0, "novelty": i % 7 == 0 and i % 6 != 0, "seconds": 20}}
            for i, (s, b) in enumerate(cfg.cells)]
    limits = m.calibration.propose_unresolved_limits(rows, min_reporting_count=1)
    calibrated = m.config.CityConfig.from_dict(
        m.calibration.adopt_limits(cfg.to_dict(), limits, m.demo.LEAD, "development run"))
    run, _, _ = m.demo.new_run(calibrated)
    agent = m.demo._agent()
    m.demo.explore(run, agent)
    m.demo.screen(run, agent, ["zero"] * 86)
    assert run.coverage_report()["limits_calibrated"]
    assert run.coverage_report()["whole_frame_claim"] is True


# -- the agent ---------------------------------------------------------------

def test_agent_never_sees_the_band(m):
    with pytest.raises(ValueError, match="blind view"):
        m.agent.build_prompt({"block_id": "b", "band": "high"}, [])
    assert "unresolved" in m.agent.SYSTEM_PROMPT.lower()


def test_unsupported_or_malformed_answers_never_count_as_zero(m):
    a = m.demo.answer
    assert m.agent.agent_disposition(a("zero", "b"))["disposition"] == "assessable"
    assert m.agent.agent_disposition(a("novel", "b"))["disposition"] == "proposed_novelty"
    assert m.agent.agent_disposition(a("unsupported", "b"))["disposition"] == "unresolved"
    assert m.agent.agent_disposition(a("unresolved", "b"))["disposition"] == "unresolved"
    assert m.agent.agent_disposition({"garbage": 1})["disposition"] == "unresolved"
    brk = a("novel", "b")
    brk["proposed_novelties"][0]["kind"] = "continuity"
    assert m.agent.agent_disposition(brk)["disposition"] == "unresolved"
    brk["proposed_novelties"][0]["same_route_both_sides"] = True
    assert m.agent.agent_disposition(brk)["disposition"] == "proposed_novelty"


def test_agent_logs_full_prompts_and_outputs(m):
    agent = m.demo._agent()
    out = agent.assess({"block_id": "b1", "feature_id": "b1:focal"}, [])
    assert out["disposition"] == "assessable"
    entry = agent.log[0]
    assert entry["prompt"]["system"] == m.agent.SYSTEM_PROMPT and entry["raw_output"]
    assert entry["settings"]["prompt_hash"] == m.agent.prompt_hash()


# -- audit and publication ---------------------------------------------------

def test_audit_stays_blind_until_the_verdict_is_locked(m):
    r = m.demo.scenario_blind_audit()
    assert r["concealed_before_lock"] and r["revealed_after_lock"] and r["card_leaks"] == []
    assert r["card_keys"] == ["aerial", "block_id", "choices", "context", "feature_id", "layers"]
    assert r["result_clean"]["outcome"] == "passed" and r["result_clean"]["assessable"] == 72
    assert r["result_with_uncatalogued"]["outcome"] == "unmet"


def test_audit_refuses_a_catalogue_that_is_not_the_frozen_one(m):
    run, part, _ = m.demo._frozen_run()
    with pytest.raises(m.audit.AuditError):
        m.audit.AuditSession(part, run.catalogue, "0" * 64)
    audit = m.audit.AuditSession(part, run.catalogue, run.stop_decision["catalogue_hash"])
    audit.next_window()
    with pytest.raises(m.audit.AuditError, match="lock"):
        audit.next_window()
    with pytest.raises(m.audit.AuditError, match="verdict"):
        audit.lock("Reviewer")


def test_publication_requires_freeze_confirmation_and_approval(m):
    r = m.demo.scenario_publication()
    assert r["registry_refused_before_freeze"]
    assert r["recurrence_gate"]["passed"]
    for step in ("publish_unconfirmed", "publish_unapproved", "publish_unconfirmed_flag", "publish_after_change"):
        assert r["steps"][step].startswith("refused"), step
    assert r["published"] == "T1"


def test_recurrence_gate_needs_independent_raters_and_three_blocks(m):
    same = [{"feature_id": "f", "block_id": "b", "rater_a": "R", "rater_b": "R", "a": 1, "b": 1}]
    with pytest.raises(ValueError):
        m.confirm.recurrence_gate(same)
    few_blocks = [{"feature_id": f"f{i}", "block_id": f"b{i % 2}", "rater_a": "R1", "rater_b": "R2",
                   "a": 1, "b": 1} for i in range(8)]
    assert not m.confirm.recurrence_gate(few_blocks)["passed"]


def test_the_whole_demonstration_passes(m, tmp_path):
    report = m.demo.write_report(tmp_path)
    assert report["all_passed"], {k: v["passed"] for k, v in report["scenarios"].items()}
    assert (tmp_path / "synthetic_demo.md").read_text().count("PASS") == len(report["scenarios"])


def test_matched_blocks_preserve_paired_covariance(m):
    from statistics import stdev

    differences = [1, -1, 0, 1, 0]
    rows = [
        {"block_id": i, "condition": group, "error": int(diff == (1 if group else -1))}
        for i, diff in enumerate(differences)
        for group in (1, 0)
    ]
    result = m.stats.clustered_rate_difference(rows, outcome="error")
    assert result["supported"]
    assert result["difference"] == pytest.approx(0.2)
    assert result["se"] == pytest.approx(stdev(differences) / math.sqrt(len(differences)))


def test_uniform_contrasts_and_constant_ratings_do_not_claim_certainty(m):
    rows = [
        {"block_id": i, "condition": group, "error": group}
        for i in range(3)
        for group in (1, 0)
    ]
    result = m.stats.clustered_rate_difference(rows, outcome="error")
    assert not result["supported"] and math.isnan(result["p_value"])
    assert math.isnan(m.stats.cohen_kappa([("yes", "yes")] * 4))
    with pytest.raises(ValueError, match="binary"):
        m.stats.clustered_rate_difference([{**rows[0], "error": "unknown"}], outcome="error")


@pytest.mark.parametrize("proposals", [123, {}, ["bad"], [{"evidence": [42]}]])
def test_malformed_evidence_never_counts_as_zero(m, proposals):
    answer = m.demo.answer("zero")
    answer["proposed_novelties"] = proposals
    assert m.agent.agent_disposition(answer)["disposition"] == "unresolved"


def test_unavailable_layers_never_count_as_zero(m):
    answer = m.demo.answer("zero")
    answer["mask"]["status"] = "unavailable"
    answer["network"]["status"] = "unclear"
    assert m.agent.agent_disposition(answer)["disposition"] == "unresolved"


def test_invalid_disposition_or_mutated_catalogue_cannot_advance_draw(m):
    run, _, _ = m.demo.new_run()
    m.demo.explore(run, m.demo._agent())
    case = run.next_window()
    with pytest.raises(m.discovery.ProtocolError, match="unknown disposition"):
        run.record_window(case, {"disposition": "typo"})
    assert run.next_window() == case
    run.catalogue.next_version()
    with pytest.raises(m.discovery.ProtocolError, match="locked attempt"):
        run.record_window(case, {"disposition": "assessable"})
    assert run.next_window() == case and run.zero_count == 0


def test_invalid_verification_preserves_pending_proposal(m):
    run, _, _ = m.demo.new_run()
    agent = m.demo._agent()
    m.demo.explore(run, agent)
    m.demo.screen(run, agent, ["novel"])
    with pytest.raises(m.discovery.ProtocolError, match="needs its new type"):
        run.verify_proposal(m.demo.LEAD, "verified", "No type supplied")
    with pytest.raises(m.discovery.ProtocolError, match="paused"):
        run.next_window()
    run.verify_proposal(m.demo.LEAD, "inconclusive", "Needs independent review")
    assert run.pending is None and run.zero_count == 0


def test_overlap_checks_include_context_and_features(m):
    _, part, _ = m.demo.new_run()
    seen = part.blocks[part.order["exploration"][0]]
    future = part.blocks[part.order["audit"][0]]
    future.context_tiles.extend(seen.tiles)
    future.feature_id = seen.feature_id
    findings = m.frame.check_spatial_separation(part)
    assert any(issue.startswith("tile ") for issue in findings)
    assert any(issue.startswith("feature ") for issue in findings)
