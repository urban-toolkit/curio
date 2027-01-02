"""dev/131 (owner correction): a retry carries the CURRENT error, not the same inputs.

*"the keep attempting it should not carry the same inputs, supossing it doesn't
depend on user's actions, it should carry the currently error that is being
given."*

Two halves. The pure part: what a re-attempt carries (the last failed
candidate and its error) and which nodes are parked on the user at all. The
loop part: seeded with that payload, round 0 asks for a CORRECTION — the child
sees the previous attempt and its traceback — instead of another blank first
draft that fails the same way.
"""

from __future__ import annotations

import pytest

from utk_curio.backend.app.agents.application.solve import budgets
from utk_curio.backend.app.agents.application.solve import rounds
from utk_curio.backend.tests.test_agents._solve_session import _bound_session_by_passes, _on_a_loaded_runner

TRACEBACK = (
    "Traceback (most recent call last):\n"
    '  File "<node>", line 2, in <module>\n    df = input_0.head()\n'
    "AttributeError: 'list' object has no attribute 'head'\n"
)
FAILED_CODE = "df = input_0.head()\nreturn df"


class TestCarryForwardPayload:
    def test_the_last_failed_attempt_is_what_a_retry_carries(self):
        result = {
            "status": "failed",
            "attempts": [
                {"round": 1, "verdict": "fail", "kind": "input-contract",
                 "detail": "input_0 is a list", "code": "df = input_0\nreturn df"},
                {"round": 2, "verdict": "fail", "kind": "execution-error",
                 "detail": "AttributeError", "stderrTail": TRACEBACK, "code": FAILED_CODE},
            ],
        }
        carry = rounds._carry_forward_error(result)
        assert carry["code"] == FAILED_CODE
        assert "'list' object has no attribute 'head'" in carry["error"]
        assert carry["kind"] == "execution-error"

    def test_the_stderr_tail_is_preferred_over_the_short_detail(self):
        carry = rounds._carry_forward_error(
            {"attempts": [{"verdict": "fail", "detail": "short", "stderrTail": TRACEBACK}]}
        )
        assert carry["error"] == TRACEBACK.strip()

    def test_a_passing_attempt_is_skipped_and_a_prose_decline_carries_no_code(self):
        carry = rounds._carry_forward_error({"attempts": [
            {"verdict": "fail", "kind": "source-missing", "detail": "I cannot invent a URL",
             "code": "I cannot invent a URL", "codeIsProse": True},
            {"verdict": "pass", "detail": "", "code": "return input_0[0]"},
        ]})
        assert carry["code"] == ""  # never handed back as code to correct
        assert carry["error"] == "I cannot invent a URL"

    def test_nothing_to_carry_when_there_are_no_attempts_or_no_error(self):
        assert rounds._carry_forward_error(None) is None
        assert rounds._carry_forward_error({"status": "pending"}) is None
        assert rounds._carry_forward_error(
            {"attempts": [{"verdict": "fail", "detail": "  "}]}
        ) is None


class TestWhoIsParkedOnTheUser:
    def test_a_dataset_selection_or_a_missing_key_awaits_the_user(self):
        assert rounds._awaits_user_action(
            {"status": "pending", "remedy": {"kind": "dataset-selection", "attachmentId": "a1"}}
        ) is True
        assert rounds._awaits_user_action(
            {"status": "failed", "remedy": {"kind": "connection-key", "host": "api.census.gov"}}
        ) is True

    def test_an_error_the_agent_can_act_on_does_not(self):
        assert rounds._awaits_user_action({"status": "failed", "error": "boom"}) is False
        assert rounds._awaits_user_action(None) is False
        # dev/116's saved-key remedy is the agent's to use, not the user's to supply.
        assert rounds._awaits_user_action(
            {"remedy": {"kind": "use-connection-key", "host": "api.census.gov", "name": "census"}}
        ) is False


class TestTheLoopStartsFromTheCarriedError:
    def _run(self, app, carry):
        import utk_curio.backend.tests.test_agents.test_verified_rounds as vr

        node = {"id": "n1", "type": vr.CA, "goal": "head of the frame", "content": ""}
        return vr._rounds(
            app, node, replies=["df = input_0[0]\nreturn df.head()"],
            exec_fn=vr._Exec(), carry_forward=carry,
        )

    def test_round_zero_is_a_correction_and_the_trail_says_so(self, app, tmp_curio):
        events, outcome, inputs = self._run(
            app, {"code": FAILED_CODE, "error": TRACEBACK, "kind": "execution-error"}
        )
        assert outcome["verdict"] == "pass"
        assert inputs[0]["previousAttempt"].startswith("df = input_0.head()")
        assert "'list' object has no attribute 'head'" in inputs[0]["validationError"]
        assert any(
            line.startswith("carrying forward the previous attempt's error")
            for line in outcome["roundsTrace"]
        )

    def test_an_error_with_no_code_still_rides(self, app, tmp_curio):
        events, outcome, inputs = self._run(
            app, {"code": "", "error": "the builder declined: no source", "kind": "source-missing"}
        )
        assert "previousAttempt" not in inputs[0]
        assert inputs[0]["validationError"] == "the builder declined: no source"

    def test_an_empty_carry_forward_changes_nothing(self, app, tmp_curio):
        events, outcome, inputs = self._run(app, {"code": "", "error": "   "})
        assert "validationError" not in inputs[0]
        assert not any("carrying forward" in line for line in outcome["roundsTrace"])


class TestWhatAPassIsAllowedToOverwrite:
    def test_a_repeat_only_pass_is_weak_and_a_real_error_is_not(self):
        assert rounds._weak_failure({"attempts": [
            {"verdict": "fail", "kind": "repeated-attempt", "detail": "same code"},
        ]}) is True
        assert rounds._weak_failure({"attempts": [
            {"verdict": "fail", "kind": "infrastructure", "detail": "sandbox is down"},
        ]}) is True
        assert rounds._weak_failure({"attempts": [
            {"verdict": "fail", "kind": "repeated-attempt", "detail": "same code"},
            {"verdict": "fail", "kind": "execution-error", "stderrTail": TRACEBACK},
        ]}) is False
        assert rounds._weak_failure({"attempts": []}) is False

    def test_a_sandbox_outage_is_never_carried_as_code_to_fix(self):
        # The code never ran: handing it back as "the previous attempt" would
        # make the repeat detector fail the node for being right.
        assert rounds._carry_forward_error({"attempts": [
            {"verdict": "fail", "kind": "infrastructure", "detail": "sandbox is down",
             "code": FAILED_CODE},
        ]}) is None
        assert rounds._carry_forward_error({"attempts": [
            {"verdict": "fail", "kind": "precondition", "detail": "the slice has a cycle"},
        ]}) is None

    def test_a_repeat_notice_yields_to_the_error_behind_it(self):
        carry = rounds._carry_forward_error({"attempts": [
            {"verdict": "fail", "kind": "execution-error", "stderrTail": TRACEBACK,
             "code": FAILED_CODE},
            {"verdict": "fail", "kind": "repeated-attempt", "detail": "same code again",
             "code": FAILED_CODE},
        ]})
        assert "'list' object has no attribute 'head'" in carry["error"]
        assert carry["kind"] == "execution-error"

    def test_a_pass_the_stop_ended_leaves_a_failed_nodes_attempts_as_they_were(self):
        """A Solve stopped in a later pass never began this node's rounds, or
        ended them before the next: the chat shows each attempt of the pass
        before once, not twice."""
        from utk_curio.backend.app.agents.application.solve import batch, verified_loop

        solve, made = batch.SolveBatch.__new__(batch.SolveBatch), {"verdict": "fail", "detail": "AttributeError"}
        solve.results = {"n1": {"status": "failed", "error": "AttributeError", "attempts": [made]}}
        solve.weak_passes, solve.unstarted, solve.delegations = {}, [], []
        solve.record_outcome("n1", "unstarted", None, None)
        solve.record_outcome("n1", "verified", {"verdict": verified_loop.STOPPED}, None)
        assert solve.results["n1"] == {"status": "failed", "error": "AttributeError", "attempts": [made]}


class TestASessionPassCarriesTheErrorForward:
    """End to end: pass 2 must not repeat pass 1's blank inputs. The child sees
    the failure the node is stuck on, the whole trail is kept across passes,
    and a builder that keeps handing back the same code stops the spin instead
    of burning the whole budget on it."""

    @pytest.mark.parametrize("sandbox_run_s", [0, 0.6], ids=["idle", "loaded"])
    def test_the_second_pass_is_handed_the_first_pass_error_and_the_trail_grows(
        self, client, user_and_token, tmp_curio, monkeypatch, sandbox_run_s
    ):
        import utk_curio.backend.tests.test_agents.test_verified_rounds as vr

        helper = vr.TestVerifiedSolve()
        user, token = user_and_token
        # The session is bounded by turns, not by a clock (conftest.py). A
        # one-second clock starts when the batch is built, so on a slow runner
        # pass 1 alone outlived it and pass 2, which this test is about, never
        # ran (issue #583). That second was also the node's repair budget, so
        # on a loaded runner pass 1 lost its third round and pass 2 ran that
        # round's code as new code, adding repeats past the bound below (issue
        # #729). The bound here lets pass 1 exhaust its rounds, the weak passes
        # the session allows, and one turn more, so it is the weak-pass limit
        # and not the turn bound that stops the spin below.
        _bound_session_by_passes(monkeypatch, 1 + budgets.MAX_WEAK_PASSES + 1)
        # Every candidate fails at run time: pass 1 exhausts its rounds, and
        # later passes keep attempting — the owner's requirement — rather than
        # ending the session after one pass.
        ctx = helper._setup(
            client, user, token, monkeypatch, with_stats=False,
            dl_replies=[
                vr.TestVerifiedSolve.LOADER.replace("return df", f"always_bad({i})\nreturn df")
                for i in range(3)
            ],
            exec_outcomes={"always_bad": "Traceback: NameError: always_bad"},
        )
        _on_a_loaded_runner(monkeypatch, sandbox_run_s)
        body = helper._solve(client, token, ctx, verify=True)
        load = body["results"][ctx["load"]]
        assert body["passes"] > 1  # the session kept managing the dataflow
        kinds = [a.get("kind") for a in load["attempts"]]
        # Pass 1's real failures AND the later passes' rounds are both kept.
        assert "execution-error" in kinds and len(load["attempts"]) > 3
        # The diagnosis names what the node is stuck on, not how the loop ended.
        assert "NameError: always_bad" in load["error"]
        # Every later pass was handed the previous error: the child's frames say so.
        frames = [f for f in ctx["dl_calls"] if "validationError" in f]
        assert frames and any("always_bad" in f for f in frames)
        # And the spin is bounded: a builder repeating itself does not get the
        # whole budget (three repeat-only passes, then the session moves on).
        repeat_passes = sum(1 for k in kinds if k == "repeated-attempt")
        assert repeat_passes <= 3 * budgets.MAX_WEAK_PASSES, (
            f"(round, kind) per attempt: {[(a.get('round'), a.get('kind')) for a in load['attempts']]}"
        )
        assert helper._node_content(ctx, ctx["load"]) == ""  # nothing failing was written


def _outlive_the_session(batch):
    """The pass took longer than the whole session budget."""
    batch.started -= batch.session_deadline_s + 1


def _press_stop(batch):
    """The user pressed Stop while the pass ran."""
    batch.stop.set()


class TestTheSessionReportsThePassesItRan:
    """``passes`` in the done payload is how many passes ran. The loop numbers
    its next turn before it checks the stop, the session budget and whether
    anything is left, so the payload used to say 2 for a session that made one
    pass, whichever way it ended (issue #583)."""

    @pytest.mark.parametrize("after_pass, ended_by, failing", [
        (_outlive_the_session, "budget", True),
        (_press_stop, "stopped", True),
        (None, "complete", False),
    ], ids=["budget", "stopped", "complete"])
    def test_one_pass_is_reported_as_one(
        self, client, user_and_token, tmp_curio, monkeypatch, after_pass, ended_by, failing
    ):
        import utk_curio.backend.tests.test_agents.test_verified_rounds as vr
        from utk_curio.backend.app.agents.application.solve.batch import SolveBatch

        helper = vr.TestVerifiedSolve()
        user, token = user_and_token
        # A budget no machine spends on its own, so only ``after_pass`` ends
        # the session early, whatever the runner's speed.
        monkeypatch.setenv("CURIO_SOLVE_SESSION_DEADLINE", "900")
        loader = vr.TestVerifiedSolve.LOADER
        ctx = helper._setup(
            client, user, token, monkeypatch, with_stats=False,
            dl_replies=[loader.replace("return df", "always_bad()\nreturn df") if failing else loader],
            exec_outcomes={"always_bad": "Traceback: NameError: always_bad"},
        )
        if after_pass is not None:
            run_pass = SolveBatch._run_pass

            def _run_pass_then(self, *args, **kwargs):
                yield from run_pass(self, *args, **kwargs)
                after_pass(self)

            monkeypatch.setattr(SolveBatch, "_run_pass", _run_pass_then)
        events = helper._stream(client, token, ctx)
        done = events[-1][1]
        assert done["endedBy"] == ended_by
        assert [name for name, _ in events if name == "solve_pass"] == ["solve_pass"]
        assert done["passes"] == 1
