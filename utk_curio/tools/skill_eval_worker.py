#!/usr/bin/env python3
"""One worker of ``agent_eval.py skills``: Curio's backend in this process, and its agents' chats on an evaluation account.

``agent_eval.py skills`` starts its workers and hands each its runs, one JSON
line on stdin each; the worker writes each run's files under the run's folder
and answers with one line, ``{"done": <path>, ...}``, on its own copy of
stdout (everything else this process prints goes to stderr). It needs no
web stack: the app answers through Flask's test client, on an in-memory
database and a state folder of its own (``CURIO_STATE_DIR``), and no node
runs, so no sandbox either.

- **The model:** the endpoint of ``CURIO_EVAL_BASE_URL``, ``CURIO_EVAL_API_KEY``
  and ``CURIO_EVAL_MODEL`` becomes the Deployment default every account
  answers with, set in this process's settings (``config.DEFAULT_LLM_ENDPOINTS``),
  as an operator's endpoint file sets it. So every call goes through the provider code API
  Settings uses, and the key is written nowhere: not in an LLM configuration,
  not in the state folder.
- **A run:** a new evaluation account, made for it and for each try of it,
  so it holds nothing an earlier run's case added, and of the accounts before
  it keeps only what the endpoint was found to do (:meth:`Worker._sign_in`);
  the model packages its test case names (``models``) added to the account
  first, as the Model Catalog's Add adds one; a fresh dataflow (the test
  case's, or an empty one) under a
  name that says nothing of the skill, its agent installed and attached, the
  message sent to the chat route a browser sends it to, with the context a
  browser's chat composes beside it (``evaluation/run_context.py``: the node
  the agent is attached to, as the agent's reads say; the route adds the
  dataflow's graph, as it does for a browser's), and the session read back.
- **Without the skill:** the run's skills leave it out wherever a run gets
  one (``skill_runs._pool``: its catalog, which its pick reads too, what it
  is handed, its instruction's and its capabilities' skills, the dataflow's
  packages'), and the preamble leaves out its text
  (``prompts._resolve_prompt_text``), for a delegated run too.
- **The pick:** the chat's model is asked which skills its message needs
  before its first round, as Curio asks it (``skill_picks``), whatever the
  runs before met: each begins with no endpoint spared the pick
  (``providers.forget_spared``). A skill it picks is the model's own choice,
  as one it loads with skill.read is, and counts as loaded; the record names
  what it picked (``pickedSkills``: null when it gave no answer or was asked
  nothing) and says how many seconds the run waited for it (``pickSeconds``:
  null when it was asked nothing). A capture, which asks no model, asks for
  none.
- **Used:** a run used the skill when it reached a model: loaded, handed or
  in the preamble, handed to a delegate, or handed to a chat on the canvas
  with a view tool's result (``skill_runs.handed_on_touch``,
  ``handedWithAView`` in its record), which is no load of the chat's own.
- **Checked on every run:** a run with the skill held it (listed, handed or
  in its preamble, or handed to a run it delegated to); a run without it held
  it nowhere, and the skill's text is in no system turn its model calls were
  sent; a trigger run's chat listed it and was not handed it, judged by the
  chat's own system turn (a run the chat delegates to may be handed it, as
  Curio hands it). A run that breaks this is an error, and counts nowhere.
- **A trigger run** stops once its chat picks or loads the skill, as
  agentskills.io's guide suggests, or once it delegates its work, before
  loading it, to a run Curio hands the skill (a node's content writer, say):
  the chat handed the work to the skill without consulting it, which counts
  as not loading it, and that run never starts. Any other delegation runs on,
  and the chat may still load the skill after it. ``--full-trigger-runs``
  lets every run finish; a delegated run handed the skill before the chat
  loaded it then makes the run an error.
- **Retried:** a run whose own model call the server failed (a 5xx, 408 or
  429 it answered, a lost connection) runs again in a new account, on a fresh
  dataflow, after :data:`RETRY_WAITS_S`; the grader waits the same. Its
  record counts the attempts. A run or a grade that Curio's own error failed,
  or whose model's server stopped sending, is not tried again
  (:func:`_server_failed`), so a broken seam shows at once. Each seam takes
  the parameters of the function it wraps (:data:`SEAMS`).
- **Not run:** the title call a conversation's first turn makes, which
  nothing here reads, and the kept outputs' sweep, which needs a sandbox.
- **The calls:** each tool call a run makes is noted where a native call and
  a fenced block meet (``tool_rounds._execute_tool_request`` for a call or a
  toolRequest, ``plans._mint_dataflow_plan`` for a plan block), with its
  tool, its status and the arguments it gave. A run's record keeps the
  arguments of refused calls only, and what landed holds a plan's duplicate
  scenario only as its copies, so the grader is shown what each call whose
  change landed wrote (:meth:`Worker._calls`), and ``outputs/calls.json``
  keeps the same.
- **The delegations:** a task a run delegates is no tool call, and a run's
  record keeps none of its inputs. Each one is noted among the calls, where a
  native ``delegate`` call and a fenced delegateRequest meet: as it starts
  (``turns.delegates._resolve_delegate_request``), with the capability it
  asks for, the inputs the model wrote for it and the agent that takes it,
  and as it ends (``turns.delegates._delegation_part_for``, its card), with
  its outcome as the card says it. The grader and ``outputs/calls.json`` are
  shown each one in its place among the calls.
- **The web searches:** a run's web.search asks the search the app asks, or,
  in a test case that names recorded results, answers from them with no
  search made (:meth:`Worker._searching`). ``outputs/searches.json`` keeps
  each query of a test case's run with the results it gave, which later
  recorded results can be made from.
- **Graded:** a test case's answer goes to the grader through the same code,
  with the words of the base entry's ``skill-evals.md``: the model measured,
  or the one ``CURIO_EVAL_GRADER_MODEL`` names on the same endpoint, the
  benchmark's one grader for every model. The grader is asked with no output
  limit of its own, as a run's turn is, so it may think as long as its model
  thinks and then write its grade. A grader reply its server cut is not
  read, however much of it parses: the grader is asked again, and a grade
  that never came whole says its server stopped it, and whether the grader
  was still thinking. A whole reply that is no list of one result per
  assertion is asked again too, and the grade keeps it (``unreadable``), cut
  to :data:`UNREADABLE_MAX_CHARS`. The grade records what the grader's last
  answered try spent: its output tokens (``outputTokens``), and ``thinking``
  when its server streamed the model's thinking apart from its reply.
- **Each model call** of a run, its delegates' among them, is recorded in
  its ``run.json`` (``modelCalls``, :func:`_model_call`): whether it was the
  pick's, its output tokens, the output limit it was asked with when it
  carried one (an Anthropic model's longest reply, a small request's limit
  with its room for thinking), whether its model's thinking came apart,
  whether its server cut it and whether its server refused the room, so how
  long a model thinks can be read call by call.

**The visual set** (``evals/visual.json``) is asked by a :class:`VisualWorker`,
whose dataflow has run and is open in a Chrome tab when its question is asked.
Beside this backend it has a sandbox, which the runner starts, a database in a
file, its backend served on a port and a browser (``skill_eval_tab.py``). The
question goes through the same route, seams and grader, whom the base entry's
``visual-evals.md`` tells how to judge an answer about results it is not shown.
What went wrong with the test itself, a node that failed, a view that did not
draw, a tab that sent no picture or did not answer, a photo the server did not
find or draw, a tool that raised, or a network that could not be checked
again, is a fault: the run is tried once more in a new browser, then ends as
an error that says so (``fault``), and is never graded. None of this is
started or imported for the text set.

Every file is scrubbed of the key, the base URL and its host before it is
written (``report.scrub``), and so is every log line. A failed model call's
words lose every other host they name (``skill_evals.without_hosts``) where
Curio takes its own endpoint out of them (``providers.redacted_text``): a
gateway's error names the model's own server behind it.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import json
import logging
import os
import sys
import time
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from utk_curio.backend import config as backend_config  # noqa: E402
from utk_curio.backend.app import create_app  # noqa: E402
from utk_curio.backend.app.agents.application import askers, attachments, skill_runs, tool_rounds  # noqa: E402
from utk_curio.backend.app.agents.application import output_pictures, view_pictures  # noqa: E402
from utk_curio.backend.app.agents.application import tools as agents_tools  # noqa: E402
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes  # noqa: E402
from utk_curio.backend.app.agents.application.proposals import plans as agents_plans  # noqa: E402
from utk_curio.backend.app.agents.application.turns import delegates as agents_delegates  # noqa: E402
from utk_curio.backend.app.agents.application.turns import prompts, titles  # noqa: E402
from utk_curio.backend.app.agents.domain import agent_text, pictures, tool_names  # noqa: E402
from utk_curio.backend.app.agents.domain import skills as skill_format  # noqa: E402
from utk_curio.backend.app.agents.evaluation import benchmark, run_context, skill_evals  # noqa: E402
from utk_curio.backend.app.agents.evaluation.report import scrub  # noqa: E402
from utk_curio.backend.app.agents.infrastructure import provider_config, providers  # noqa: E402
from utk_curio.backend.extensions import db  # noqa: E402
from utk_curio.common import env_flags, llm_endpoint  # noqa: E402

#: The base entry's page that holds the grader's words, its two sections, and
#: the one that tells the report card a reply ends with.
GRADER_PAGE = "skill-evals.md"
GRADER_SECTION = "grader"
GRADER_TASK_SECTION = "grader-task"
GRADER_REPORT_SECTION = "grader-report"
#: How many times the grader is asked for JSON. It is asked with no output
#: limit: a whole grade of five results is under about 600 tokens, yet a
#: model whose server counts its thinking against a limit thought past every
#: one the grader was given (gemma4 on vLLM past 2,048 tokens in nine tries of
#: twelve, scenarios' case 2, 11-03; Qwen3.8-27B past 8,192 on one grade of
#: each of the 11-05 runs), each of them a run left in an error.
GRADER_ATTEMPTS = 3
#: The variable that names one grader for every model measured, on the same endpoint.
ENV_GRADER = "CURIO_EVAL_GRADER_MODEL"
#: How long a run, or the grader, waits before each new try after the model's
#: server failed it (a 5xx or a lost connection): two more tries at most.
RETRY_WAITS_S = (15, 45)
#: The most characters of one text of a change the grader is shown.
PREVIEW_MAX_CHARS = 16000
#: The most characters kept of a grader's reply that could not be read.
UNREADABLE_MAX_CHARS = 4000
#: The name every run's dataflow has, which says nothing of what it tests.
PROJECT_NAME = "My dataflow"
#: Each run's evaluation account: its display name, the same for every one,
#: and the handle its username and email are made from.
ACCOUNT_NAME = "Skill evaluation"
ACCOUNT_HANDLE = "evaluation"
#: The endpoint a Deployment default is read from (``provider_config``).
OPENAI_COMPATIBLE = "openai_compatible"
EVAL_ENDPOINT_NAME = "Evaluation endpoint"
#: Loggers that print each request's URL at their INFO level, and the
#: connection libraries below httpx2 and httpx. Gemini's SDK (google-genai)
#: sends through httpx2, and its own loggers print no URL. Werkzeug's prints
#: each request a visual worker's backend is served.
_URL_LOGGERS = ("httpx2", "httpx", "httpcore2", "httpcore", "openai", "anthropic", "urllib3", "werkzeug")
#: What ``view.picture`` answers when the tab that should have drawn the view
#: did not: in a visual run, the test's fault and not its agent's.
_NO_PICTURE = ("view-picture.no-tab", "view-picture.no-tab-read-instead", "view-picture.no-answer",
               "view-picture.not-drawn", "view-picture.draw-failed")
#: What any tool that raised answers (``tool_rounds._tool_failure``): in a
#: visual run, the test's fault too.
_RAISED = "tools.tool-failed"
#: How many times in all a model that misreads the picture trial's picture is
#: shown it, before a visual run believes that it takes none.
PICTURE_TRIALS = 3
#: How the error of a run the test itself failed starts.
FAULT = "a fault of the test, not of the model: "
#: How long a visual run's dataflow may run, and how often it is asked how far
#: it is, in seconds.
DATAFLOW_S, POLL_S = 600, 0.5
#: How often an open dataflow is read, until two reads agree, and at most how many times.
SETTLE_S, SETTLES = 1.0, 30
#: The most lines of a network whose ids are kept, as many as a check takes
#: (``sandbox/reads/networks.py``).
NETWORK_LINES = 10_000


class _Config:
    """The app's settings: an in-memory database, as the unit tests' app has."""

    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = uuid.uuid4().hex
    WTF_CSRF_ENABLED = False


class _Loaded(BaseException):
    """A trigger run picked or loaded the skill it watches for: its outcome is known.

    A ``BaseException``, so no ``except Exception`` of the turn takes it for
    a failure of the model or of a tool."""


class _HandedOff(BaseException):
    """A trigger run's chat delegated its work, before it loaded the skill, to
    a run Curio hands the skill: it handed the work to the skill without
    consulting it, so its outcome is known too. The delegated run never
    starts."""


#: What only a chat's system turn holds: the list of skills it may load.
_CATALOG_MARK = "<available_skills>"
#: The tool a fenced reply's plan block calls, written as a block.
_PLAN_TOOL = "dataflow.plan.write"
#: Each function a run's seams take the place of (:meth:`_Seams.install`), by
#: its module and its name. Each wrapper takes what its function takes, by
#: the same parameters, so no call of it fails as Curio's own error.
SEAMS = (
    (skill_runs, "_pool"),
    (prompts, "_resolve_prompt_text"),
    (skill_runs, "for_chat"),
    (skill_runs, "for_delegated"),
    (skill_runs, "to_pick"),
    (skill_runs, "hold_picked"),
    (skill_runs, "read"),
    (skill_runs, "handed_on_touch"),
    (providers, "run_chat_turn"),
    (providers, "redacted_text"),
    (tool_rounds, "_execute_tool_request"),
    (agents_plans, "_mint_dataflow_plan"),
    (agents_delegates, "_resolve_delegate_request"),
    (agents_delegates, "_delegation_part_for"),
    (titles, "_generate_conversation_title"),
)


def _starts_as(text, *names: str) -> bool:
    """Whether *text*, what a call of a tool answered, starts as one of the
    messages *names* does, up to the first value it is filled with."""
    starts = (agent_text.section(agent_text.MESSAGES_PAGE, name).split("{", 1)[0] for name in names)
    return str(text).startswith(tuple(starts))


class _Seams:
    """What one run changes of the backend, and what it saw of it."""

    def __init__(self):
        self.reset()

    def reset(self, *, left_out: str | None = None, left_out_text: str | None = None,
              watch: str | None = None, stop_at_hand_off: bool = False) -> None:
        self.left_out = left_out
        self.left_out_text = left_out_text
        self.watch = watch
        self.stop_at_hand_off = stop_at_hand_off
        self.handed_off: str | None = None
        self.capturing = True
        #: What the chat's model picked for its message, or None when it gave
        #: no answer, or was asked nothing.
        self.picked: list[str] | None = None
        #: When it was asked for that pick, until the pick is over, and the
        #: seconds it took (:meth:`pick_over`), or None when it was asked nothing.
        self.pick_asked: float | None = None
        self.pick_seconds: float | None = None
        #: The skills the chat's own model took: picked for its message, then loaded.
        self.loaded: list[str] = []
        #: The skills a view tool's result handed the run's chat, which its chat never loaded.
        self.handed_with_a_view: list[str] = []
        self.runs: list[dict] = []
        #: Each system turn a model call was sent, as (whether a chat's, its text).
        self.systems: list[tuple[bool, str]] = []
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        #: Each model call's own record (:func:`_model_call`), in call order.
        self.model_calls: list[dict] = []
        #: Each tool call the run made, in call order (:meth:`called`).
        self.tool_calls: list[dict] = []
        #: Each web search the run made, in order, with the results it gave (:meth:`Worker._searching`).
        self.searches: list[dict] = []
        #: How many tool requests are running now: a plan made while none is
        #: was a fenced reply's plan block.
        self.requests = 0
        #: The delegation an agent runs now, noted as it started
        #: (:meth:`delegated`), which gets its outcome as it ends.
        self.delegating: dict | None = None
        #: What the run's own last model call raised, a delegate's apart, or
        #: None once one answered: a run that failed is tried again only when
        #: its model's server failed it so (:func:`_transient`).
        self.failed: BaseException | None = None
        #: The pictures the run's model calls carried, each once, in the order they were sent.
        self.pictures: list = []
        #: The pictures the chat holds: each one's card, the picture, and
        #: what the call that added it asked for.
        self.drawn: list[tuple] = []
        #: The first call the test itself failed, such as a look it left
        #: without a picture: what the agent did, and what the tab or the
        #: server said of it; or None.
        self.no_picture: str | None = None
        #: The turns a model that is none answers with (:class:`VisualWorker`'s
        #: captures), or None for a run the endpoint answers.
        self.script: list | None = None

    def texts(self, *, chat: bool | None = None) -> list[str]:
        """The system turns sent: the chat's, the others', or all of them."""
        return [text for is_chat, text in self.systems if chat is None or is_chat == chat]

    def pick_over(self) -> None:
        """The pick the chat's model was asked for, when one is out, ended:
        with its answer, or with none once the turn goes on without it."""
        if self.pick_asked is not None:
            self.pick_seconds, self.pick_asked = round(time.monotonic() - self.pick_asked, 3), None

    def called(self, tool, status, arguments) -> None:
        """Note one tool call of the run: its tool, its status and the
        arguments it gave, as the turn reads them: a node's id the model wrote
        marks around is the plain id."""
        self.tool_calls.append({"tool": tool, "status": status, "arguments": arguments})

    def looked(self, tool, text, arguments, cards, loop_ctx) -> None:
        """Note what a call of a tool saw: the picture of each of *cards*, the
        parts it added to the chat, and, for a call the test itself failed,
        what the agent did and what it was told: a tool that raised
        (:data:`_RAISED`), or a look the tab or the server should have
        answered with a picture and did not. A tab's words tell
        (:data:`_NO_PICTURE`); the server's start as those of a look that
        asks for an image there is not, so what the tool noted on the turn
        tells (``output_pictures.NOT_DRAWN``)."""
        for card in cards:
            if card.get("type") == "picture":
                self.drawn.append((card, loop_ctx[view_pictures._SEEN][1], arguments or {}))
        said = None
        if output_pictures.NOT_DRAWN in loop_ctx:
            said = ("the agent looked at an image a node made, and the server sent "
                    f"{loop_ctx.pop(output_pictures.NOT_DRAWN)}")
        elif _starts_as(text, _RAISED):
            said = f"the agent called {tool}, and the server answered {text}"
        elif tool == view_pictures.TOOL and _starts_as(text, *_NO_PICTURE):
            said = f"the agent looked at a view, and the tab sent {text}"
        if said and self.no_picture is None:
            self.no_picture = said.partition("\n")[0]

    def delegated(self, capability, inputs) -> dict:
        """Note one delegation of the run as it starts, among its tool calls,
        as a call of ``delegate``: the capability it asks for and the inputs
        the model wrote for it. The agent that takes it and its status are
        set once they are known."""
        entry = {"tool": tool_names.DELEGATE_TOOL, "capability": capability, "agent": None, "status": None,
                 "inputs": inputs}
        self.tool_calls.append(entry)
        return entry

    def install(self) -> None:
        """Wrap the functions a run's skills, model calls, tool calls and
        delegations go through, once: each of :data:`SEAMS`, by a wrapper
        that takes the same parameters, passed on as they came."""
        seams = self
        pool, resolve, read = skill_runs._pool, prompts._resolve_prompt_text, skill_runs.read
        to_pick, hold_picked, handed_on_touch = skill_runs.to_pick, skill_runs.hold_picked, skill_runs.handed_on_touch
        for_chat, for_delegated, chat_turn = skill_runs.for_chat, skill_runs.for_delegated, providers.run_chat_turn
        redacted_text = providers.redacted_text
        execute, mint_plan = tool_rounds._execute_tool_request, agents_plans._mint_dataflow_plan
        resolve_delegate = agents_delegates._resolve_delegate_request
        delegation_part = agents_delegates._delegation_part_for

        def _pool(user_key, manifest, preamble, spec=None, *, project_id=None, asker=None):
            named, placed, found, packages = pool(user_key, manifest, preamble, spec, project_id=project_id,
                                                  asker=asker)
            name = seams.left_out
            if name:
                named = dataclasses.replace(
                    named, usable={key: skill for key, skill in named.usable.items() if key != name},
                    packages={key: value for key, value in named.packages.items() if key != name},
                )
                placed = frozenset(placed - {name})
                found = tuple(skill for skill in found if skill.name != name)
                packages = {key: value for key, value in packages.items() if key != name}
            return named, placed, found, packages

        def _resolve(user_key, coord, name):
            text = resolve(user_key, coord, name)
            if seams.left_out_text and isinstance(text, str):
                text = text.replace(seams.left_out_text, "")
            return text

        def _record(run, kind, **more):
            seams.runs.append({"kind": kind, **more, **run.pins(), "placed": sorted(run.placed)})
            return run

        def _for_chat(user_key, project_id, manifest, spec, target, preamble, prior_turns, *, message=None,
                      asker=None):
            return _record(for_chat(user_key, project_id, manifest, spec, target, preamble, prior_turns,
                                    message=message, asker=asker), "chat")

        def _for_delegated(user_key, project_id, manifest, capability, inputs, spec, preamble, *, refused=None,
                           asker=None):
            run = for_delegated(user_key, project_id, manifest, capability, inputs, spec, preamble,
                                refused=refused, asker=asker)
            holds = bool(seams.watch) and (seams.watch in run.placed
                                           or any(skill.name == seams.watch for skill in run.handed))
            stop = holds and seams.stop_at_hand_off
            _record(run, "delegated", capability=capability, loadedBefore=list(seams.loaded), started=not stop)
            if stop:
                seams.handed_off = str(capability)
                raise _HandedOff()
            return run

        def _to_pick(run):
            # A capture asks no model, so its chat has nothing to pick from.
            offered = to_pick(run) if seams.script is None else ()
            seams.pick_asked = time.monotonic() if offered else None
            return offered

        def _hold_picked(run, names):
            seams.pick_over()
            hold_picked(run, names)
            chat = next(record for record in reversed(seams.runs) if record["kind"] == "chat")
            if names is None:
                # The turn goes on without them: they reached the model only if a round read them before.
                if not seams.texts(chat=True):
                    seams.loaded.clear()
                    chat["picked"] = []
                return
            seams.picked = chat["picked"] = list(names)
            # The same names again once a refusal turned out not to be of them.
            seams.loaded += [name for name in names if name not in seams.loaded]
            if seams.watch in names:
                raise _Loaded()

        def _read(run, params):
            before = list(run.loaded)
            status, text = read(run, params)
            for name in run.loaded[len(before):]:
                seams.loaded.append(name)
                if name == seams.watch:
                    raise _Loaded()
            return status, text

        def _handed_on_touch(user_key, project_id, run, spec, node_id):
            handed = handed_on_touch(user_key, project_id, run, spec, node_id)
            seams.handed_with_a_view += [skill.name for skill in handed if skill.name not in seams.handed_with_a_view]
            return handed

        def _chat_turn(config, messages, max_output_tokens=None, usage_out=None, *, tools=None, tool_choice="auto",
                       reply_schema=None, thinking_tokens=None):
            usage: dict = {}
            # The run's own call, or a delegate's (a delegation runs now).
            own = seams.delegating is None
            if messages[0].get("role") == "system":
                # A turn's call, which the pick's is not: a pick that gave no answer is over.
                seams.pick_over()
            # The pick's own, which is out until a turn's call.
            pick = seams.pick_asked is not None
            try:
                if seams.script is not None:
                    turn = seams.script.pop(0) if seams.script else providers.ChatTurn("Done.")
                else:
                    turn = chat_turn(config, messages, max_output_tokens, usage, tools=tools, tool_choice=tool_choice,
                                     reply_schema=reply_schema, thinking_tokens=thinking_tokens)
            except BaseException as exc:
                if own:
                    seams.failed = exc
                raise
            finally:
                # A call that raised spent its tokens too, such as a reply its
                # provider withheld: its caller gets them either way.
                if usage_out is not None:
                    usage_out.update(usage)
            if own:
                seams.failed = None
            if seams.capturing:
                seams.calls += 1
                seams.input_tokens += int(usage.get("inputTokens") or 0)
                seams.output_tokens += int(usage.get("outputTokens") or 0)
                seams.model_calls.append(_model_call(usage, providers.ChatTurn.of(turn), pick=pick))
                for message in messages:
                    if message.get("role") == "system":
                        text = str(message.get("content") or "")
                        seams.systems.append((_CATALOG_MARK in text, text))
                    seams.pictures += [seen for seen in message.get("pictures") or () if seen not in seams.pictures]
            return turn

        def _redacted_text(text, config):
            # A failed model call's words, before a record, a transcript, a
            # delegate's caller or a grade holds them.
            return skill_evals.without_hosts(redacted_text(text, config))

        def _execute(user_key, project_id, loop_ctx, req, tool_calls, minted, *, made_again=False):
            # A native call or a fenced toolRequest, its params as given:
            # copied first, as a check may change what it reads. Whether the
            # turn made the call already (made_again) is passed on as it came.
            arguments = copy.deepcopy(req.get("params"))
            cards = len(minted)
            seams.requests += 1
            try:
                status, text = execute(user_key, project_id, loop_ctx, req, tool_calls, minted, made_again=made_again)
            finally:
                seams.requests -= 1
            seams.called(req.get("tool"), status, arguments)
            seams.looked(req.get("tool"), text, arguments, minted[cards:], loop_ctx)
            return status, text

        def _mint_plan(user_key, project_id, loop_ctx, plan):
            # The plan of a call or a toolRequest is noted as its call; one
            # made while no request runs is a fenced reply's plan block.
            block = not seams.requests
            written = copy.deepcopy(plan) if block else None
            outcome = mint_plan(user_key, project_id, loop_ctx, plan)
            if block:
                seams.called(_PLAN_TOOL, outcome[0], {key: value for key, value in written.items() if key != "type"})
            return outcome

        def _resolve_delegate(user_key, project_id, loop_ctx, req, minted):
            # A native delegate call or a fenced delegateRequest, as it
            # starts: its inputs as the model wrote them, copied first, as the
            # runtime adds its own to what it hands the agent. One that no
            # agent takes ends here: refused, or with that agent's install
            # proposed.
            entry = seams.delegated(req.get("capability"), copy.deepcopy(req.get("inputs")))
            status, text, resolution = resolve_delegate(user_key, project_id, loop_ctx, req, minted)
            if resolution is None:
                entry["status"] = status
            else:
                entry["agent"] = resolution.coord
                seams.delegating = entry
            return status, text, resolution

        def _delegation_part(resolution, capability, status, text, home_attachment_id, child=None):
            # The card of a delegation an agent took, made as it ends: its
            # outcome, as the card says it.
            if seams.delegating is not None:
                seams.delegating["status"] = status
                seams.delegating = None
            return delegation_part(resolution, capability, status, text, home_attachment_id, child=child)

        def _no_title(user_key, project_id, attachment_id, message, config):
            # Nothing here reads a conversation's title, and it is one more call.
            return None

        wrappers = {
            "_pool": _pool, "_resolve_prompt_text": _resolve, "for_chat": _for_chat,
            "for_delegated": _for_delegated, "to_pick": _to_pick, "hold_picked": _hold_picked,
            "read": _read, "handed_on_touch": _handed_on_touch,
            "run_chat_turn": _chat_turn,
            "redacted_text": _redacted_text,
            "_execute_tool_request": _execute, "_mint_dataflow_plan": _mint_plan,
            "_resolve_delegate_request": _resolve_delegate, "_delegation_part_for": _delegation_part,
            "_generate_conversation_title": _no_title,
        }
        for module, name in SEAMS:
            setattr(module, name, wrappers[name])


class _ScrubbingFilter(logging.Filter):
    def __init__(self, secrets: dict):
        super().__init__()
        self.secrets = secrets

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = scrub(record.getMessage(), values=self.secrets)
        record.args = ()
        return True


def _quiet_logs(secrets: dict) -> None:
    """Log warnings and worse to stderr, scrubbed, and no request's URL."""
    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(_ScrubbingFilter(secrets))
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.WARNING)
    for name in _URL_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def _write(path: Path, data) -> None:
    """Write *data* (text, or JSON for anything else) at *path*, whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


#: What a kept proposal holds for its review's bookkeeping, which the grader is not shown.
_BOOKKEEPING = ("proposalId", "mintSequenceId", "contentSha256", "pins", "status")
#: What a node holds of where the canvas draws it, which no change the grader reads is about.
_LAYOUT = frozenset({"x", "y", "position", "positionAbsolute", "width", "height", "measured", "selected",
                     "dragging", "zIndex", "style"})


def _node_view(node: dict) -> dict:
    return {key: _clip(value) for key, value in node.items() if key not in _LAYOUT}


def _by_id(items) -> dict:
    return {str(item.get("id")): item for item in items or [] if isinstance(item, dict) and item.get("id") is not None}


def _differences(before: dict, after: dict) -> dict:
    """What differs between two views of one node, key by key, and inside its
    ``metadata``, each as its value before and after."""
    found = {}
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        if key == "metadata" and isinstance(old, dict) and isinstance(new, dict):
            for inner in sorted(set(old) | set(new)):
                if old.get(inner) != new.get(inner):
                    found[f"metadata.{inner}"] = {"before": _clip(old.get(inner)), "after": _clip(new.get(inner))}
        else:
            found[key] = {"before": _clip(old), "after": _clip(new)}
    return found


def _dataflow_changes(before: dict, after: dict) -> dict:
    """The nodes, connections and scenarios *after* added, changed or removed
    against *before*, two specs of one dataflow; only the kinds that hold one."""
    flows = [(spec.get("dataflow") if isinstance(spec.get("dataflow"), dict) else {}) for spec in (before, after)]
    out: dict = {}
    for key in ("nodes", "edges", "scenarios"):
        old, new = _by_id(flows[0].get(key)), _by_id(flows[1].get(key))
        added = [_node_view(new[i]) for i in new if i not in old]
        removed = [{k: old[i].get(k) for k in ("id", "type", "title", "name", "source", "target") if k in old[i]}
                   for i in old if i not in new]
        changed = []
        for i in new:
            if i in old:
                differs = _differences(_node_view(old[i]), _node_view(new[i]))
                if differs:
                    changed.append({"id": i, **{k: new[i].get(k) for k in ("type", "title", "name") if k in new[i]},
                                    "changes": differs})
        for name, found in (("added", added), ("changed", changed), ("removed", removed)):
            if found:
                out.setdefault(key, {})[name] = found
    return out


def _clip(value):
    """*value*, its texts cut to :data:`PREVIEW_MAX_CHARS`."""
    if isinstance(value, str):
        return value[:PREVIEW_MAX_CHARS]
    if isinstance(value, dict):
        return {key: _clip(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clip(item) for item in value]
    return value


#: A model server's answers that say "try again later".
_TRY_AGAIN = (408, 429)
#: What the run route answers when the turn failed (``run_attachment``), or a
#: proxy before it did; a 500 is Curio's own failure, which a new try repeats.
_PROVIDER_FAILED = (502, 503, 504)
#: The errors of the HTTP library the SDKs are built on (httpx2's), by their
#: class's name or a base's, that say a model's server failed a call: a
#: connection it refused or dropped, a connection, a read or a write it left
#: waiting, a reply it broke off. The library's other errors say Curio's own
#: request was wrong, such as a base URL's scheme it cannot send
#: (``UnsupportedProtocol``) or a request built wrong on this side
#: (``LocalProtocolError``).
_SERVER_FAILED = frozenset({
    "ConnectError", "ConnectTimeout", "ReadError", "ReadTimeout", "WriteError", "WriteTimeout",
    "RemoteProtocolError",
})
#: The SDKs' own errors for a call that failed as it was sent, which an SDK
#: raises from the error that failed it, whatever it was.
_SDK_CONNECTION = frozenset({"APIConnectionError", "APITimeoutError"})
#: The errors that say a call is not to be made again, by their class's name
#: or a base's: a server that stopped sending, a call Stop or the clock ended.
_NOT_AGAIN = frozenset({providers.ServerStoppedSending.__name__, providers.CallEnded.__name__})
#: The errors that say a connection was lost, refused or timed out, a reply
#: cut short before the model finished among them: Python's own and Curio's,
#: told by their class, so another library's class of one of their names,
#: such as requests' ``ConnectionError`` or urllib3's ``TimeoutError``, is not
#: one of them.
_LOST = (ConnectionError, TimeoutError, providers.ReplyCutShort)
#: :data:`_LOST` as a key's scrub keeps the kinds of the errors a failure was
#: raised from (``providers.cause_kinds``): each class's module and name.
_LOST_KINDS = frozenset((klass.__module__, klass.__name__) for klass in _LOST)


def _said_by(names: set | frozenset, lost: bool) -> bool | None:
    """Whether an error says its model's server failed a call
    (:func:`_server_failed`), by *names*, those of its class and of the
    class's bases, and *lost*, whether it is one of :data:`_LOST`: True or
    False, or None for an SDK's own connection error, which the error it was
    raised from says."""
    if names & _NOT_AGAIN:
        return False
    if lost or names & _SERVER_FAILED:
        return True
    if names & _SDK_CONNECTION:
        return None
    return False


def _server_failed(failure: BaseException | None) -> bool:
    """Whether *failure*, what a model call raised, is its model's server
    failing it in a way a later try may not meet: a 5xx, 408 or 429 the
    server answered, or a connection to it lost, refused or timed out, a
    reply it ended before the model finished among them, which the HTTP
    library says by the kind of its error (:data:`_SERVER_FAILED`), and
    Python by its class (:data:`_LOST`). An SDK's own connection error is
    read by the error it was raised from, which says whose failure it was,
    by its kind (:func:`_said_by`), on it or, once a call that sent a key had
    it scrubbed off, by the kinds it kept (``providers.cause_kinds``), where
    Python's class is told by its module and name (:data:`_LOST_KINDS`); one
    raised from none is a connection the SDK lost. A 4xx it answered for a
    request it refused, such as one too long, is not one, nor is a server
    that stopped sending (``providers.ServerStoppedSending``), whose new try
    would only wait out its silence again, a call Stop or the clock ended
    (``providers.CallEnded``), or any error of Curio's own, a request the
    HTTP library would not send as Curio built it among them, or another
    library's error of a name Python's has."""
    seen: set[int] = set()
    while failure is not None and id(failure) not in seen:
        seen.add(id(failure))
        names = {klass.__name__ for klass in type(failure).__mro__}
        if not names & _NOT_AGAIN:
            status = providers._status_code_of(failure)
            if status is not None:
                return status >= 500 or status in _TRY_AGAIN
        said = _said_by(names, isinstance(failure, _LOST))
        if said is not None:
            return said
        if failure.__cause__ is None:
            for raised_from in providers.cause_kinds(failure):
                kinds = set(raised_from)
                said = _said_by({name for _, name in kinds}, bool(kinds & _LOST_KINDS))
                if said is not None:
                    return said
            return True
        failure = failure.__cause__
    return False


def _transient(status: int | None, error: str | None, failure: BaseException | None) -> bool:
    """Whether a run that answered *status* with *error* failed because its
    model's server failed it in a way a later try may not meet
    (:func:`_server_failed`), *failure* what the run's own last model call
    raised, or None once that call answered (``_Seams.failed``). The route
    answers 502 for every turn that failed: one that Curio's own error
    failed, with a call that answered or none at all, is never tried again,
    so a broken seam shows at once; nor is one whose model's server stopped
    sending."""
    if status not in _PROVIDER_FAILED or providers.says_server_stopped_sending(error):
        return False
    return _server_failed(failure)


def _json_object(text: str):
    """The JSON object *text* holds, alone or inside other text, or None."""
    text = (text or "").strip()
    for candidate in (text, text[text.find("{"): text.rfind("}") + 1] if "{" in text else ""):
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _model_call(usage: dict, turn: "providers.ChatTurn", *, pick: bool = False) -> dict:
    """One model call of a run, for its ``run.json``: ``pick`` when it asked
    for the pick of the message's skills, a short call of its own limit, which
    the share of calls cut leaves out (``benchmark.py``); its output tokens
    when the provider reported them (its thinking among them, on a server
    that counts it, and both tries of a call asked again with room to think);
    the output limit its answer was asked with when it carried one
    (``outputLimit``); ``thinking`` when its model's thinking came apart from
    its reply; ``cut`` when its server cut it; and ``thinkingRoomRefused``
    when its server refused the room for thinking, so it was asked
    without."""
    call: dict = {"pick": True} if pick else {}
    if isinstance(usage.get("outputTokens"), int):
        call["outputTokens"] = usage["outputTokens"]
    if turn.output_limit:
        call["outputLimit"] = turn.output_limit
    if turn.thinking:
        call["thinking"] = True
    if turn.cut_at_output_cap:
        call["cut"] = True
    if turn.thinking_room_refused:
        call["thinkingRoomRefused"] = True
    return call


def _grader_spent(usage: dict, turn: "providers.ChatTurn") -> dict:
    """What one try of the grader spent, for its grade's record: its input
    and output tokens, when the provider reported them (its thinking among
    the output, on a server that counts it), and ``thinking`` when the server
    streamed the model's thinking apart from its reply."""
    spent: dict = {}
    if isinstance(usage.get("inputTokens"), int):
        spent["inputTokens"] = usage["inputTokens"]
    if isinstance(usage.get("outputTokens"), int):
        spent["outputTokens"] = usage["outputTokens"]
    if turn.thinking:
        spent["thinking"] = True
    return spent


def _graded_reply(body: dict) -> str:
    """The reply a grader reads: its words, then the report card the chat
    shows under them when the reply ends with one (``skill_evals.report_cards``),
    told in the grader page's own words. A reply with none reads as it is."""
    reply = str(body.get("reply") or "").strip()
    reports = skill_evals.report_cards(body.get("content") or [])
    if not reports:
        return reply
    told = agent_text.fill(agent_text.section(GRADER_PAGE, GRADER_REPORT_SECTION),
                           {"report": json.dumps(reports, indent=2, ensure_ascii=False)},
                           f"{agent_text.PAGE_PREFIX}{GRADER_PAGE}")
    return f"{reply}\n\n{told}" if reply else told


class Worker:
    """Curio's backend, its runs' evaluation accounts and the seams of its runs."""

    #: How many evaluation accounts this worker has signed in to.
    accounts = 0
    #: Whether its backend is served, to a tab beside its own runs.
    served = False
    #: What a run's context says beside its dataflow (``run_context.compose``).
    beside: dict = {}
    #: The page whose section :data:`GRADER_SECTION` tells the grader how to judge.
    judged_by = GRADER_PAGE

    @property
    def grader(self) -> str:
        """The model that grades each answer: CURIO_EVAL_GRADER_MODEL, the
        benchmark's one grader on the same endpoint, or the model measured."""
        return os.environ.get(ENV_GRADER, "").strip() or self.endpoint.model

    def __init__(self, endpoint: skill_evals.Endpoint, results: Path, *, stop_early: bool):
        from utk_curio.backend.app.collaboration import dataflow_docs

        self.endpoint = endpoint
        self.secrets = endpoint.secrets()
        self.results = results
        self.stop_early = stop_early
        self.folders = {folder.name: folder for folder in skill_evals.skill_folders()}
        if not self.served:
            # Writes in this thread, at once, as the unit tests' app makes them.
            dataflow_docs.BACKGROUND = False
        self.app = create_app(self._settings())
        # No text run keeps outputs or has a sandbox, and a visual run's are
        # all new, so the kept outputs' sweep the backend schedules a minute
        # after it starts is called off.
        from utk_curio.backend.app.runs import kept

        if kept._prune_timer is not None:
            kept._prune_timer.cancel()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self._sign_in()
        self.client = self.app.test_client()
        # The endpoint, as an operator's endpoint file's one endpoint: its
        # model is the Deployment default, read at each call.
        backend_config.DEFAULT_LLM_ENDPOINTS = (llm_endpoint.Endpoint(
            name=EVAL_ENDPOINT_NAME, api_type=OPENAI_COMPATIBLE, base_url=endpoint.base_url,
            api_key=endpoint.api_key, models=(endpoint.model,),
        ),)
        self.seams = _Seams()
        self.seams.install()

    def _settings(self) -> type:
        """The settings its app is made with."""
        return _Config

    def close(self) -> None:
        """End what the worker started beside its backend: nothing, in the text set."""

    # --- one run ----------------------------------------------------------------------

    def _sign_in(self) -> None:
        """Sign in to a new evaluation account, the next run's own: an account
        made as the worker's first is, so nothing an earlier run's case added
        to its account, a model or a package of its dataflow, is in this one's
        catalogs or stores, and no result hangs on which worker a run lands on
        or after which runs. Each account has the same display name.

        Of the account before it, it keeps what the endpoint was found to do
        (:meth:`_carry_endpoint`), so a run asks the endpoint nothing a run
        before it found. Nothing else a run reads of its account needs
        setting up: the endpoint is the Deployment default, which every
        account answers with; each run installs and attaches its agent on its
        own dataflow; the seams are the process's; and no account holds agent
        skills of its own (``agent-skills.json``)."""
        from utk_curio.backend.app.projects.services import _user_dir_key
        from utk_curio.backend.app.users.models import User, UserSession

        before = getattr(self, "user_key", None)
        self.accounts += 1
        handle = ACCOUNT_HANDLE if self.accounts == 1 else f"{ACCOUNT_HANDLE}-{self.accounts}"
        user = User(username=handle, name=ACCOUNT_NAME, email=f"{handle}@localhost")
        db.session.add(user)
        db.session.flush()
        token = uuid.uuid4().hex
        db.session.add(UserSession(user_id=user.id, token=token))
        db.session.commit()
        self.user_key = _user_dir_key(user)
        self.headers = {"Authorization": f"Bearer {token}"}
        if before is not None:
            self._carry_endpoint(before)

    def _carry_endpoint(self, before: str) -> None:
        """Give the account just signed in to what account *before* found the
        endpoint does beyond text (``chat_capabilities``): whether its model
        calls tools natively, which Curio asks an endpoint its table does not
        know with a charged request and each account remembers, and a refusal
        of a run's native tools. So no run asks the endpoint again what a run
        before it found, and each speaks the protocol they found."""
        from utk_curio.backend.app.agents.repositories import model_catalog

        config = provider_config.deployment_config(before)
        if config is None:
            return
        found = model_catalog.remembered_chat_capabilities(before, config.api_type, config.base_url, config.model)
        if found is not None:
            model_catalog.remember_chat_capabilities(
                self.user_key, config.api_type, config.base_url, config.model, found)

    def _json(self, method: str, path: str, payload=None) -> tuple[int, dict]:
        resp = self.client.open(path, method=method, json=payload, headers=self.headers)
        body = resp.get_json(silent=True)
        return resp.status_code, body if isinstance(body, dict) else {}

    def _hold_models(self, context: skill_evals.Context) -> None:
        """Add each model package *context* names to the evaluation account, as
        the Model Catalog's Add adds one (``POST /api/packages/catalog/install``),
        unless the account holds it already, so ``models.search`` lists it and
        the grounding gate lets node code load it."""
        if not context.models:
            return
        status, body = self._json("GET", "/api/packages/catalog?kind=model")
        if status >= 400:
            raise RuntimeError(f"the Model Catalog could not be read ({status}): {body.get('error')}")
        held = {row.get("dirName") for row in body.get("packages") or [] if isinstance(row, dict) and row.get("installed")}
        for name in context.models:
            if name in held:
                continue
            status, body = self._json("POST", "/api/packages/catalog/install", {"dirName": name})
            if status >= 400:
                raise RuntimeError(f"the model {name} could not be added ({status}): {body.get('error')}")

    def _project(self, context: skill_evals.Context) -> str:
        spec = {"dataflow": {"nodes": [], "edges": [], "packages": []}}
        if context.dataflow is not None:
            spec = json.loads(context.dataflow.read_text(encoding="utf-8"))
        status, body = self._json("POST", "/api/projects", {"name": PROJECT_NAME, "spec": spec, "outputs": []})
        if status >= 400 or "id" not in body:
            raise RuntimeError(f"the dataflow could not be created ({status}): {body.get('error')}")
        project_id = body["id"]
        for package in (spec.get("dataflow") or {}).get("packages") or []:
            dir_name = package.get("id") if isinstance(package, dict) else package
            if isinstance(dir_name, str) and dir_name:
                self._json("POST", f"/api/packages/projects/{project_id}/install", {"dirName": dir_name})
        return project_id

    def _attach(self, project_id: str, context: skill_evals.Context) -> dict:
        """The attachment of *context*'s agent to its target, as the attach
        route answers it: its id, its target and the reads its agent declares."""
        base = f"/api/agents/projects/{project_id}"
        status, body = self._json("POST", f"{base}/install", {"coord": context.agent})
        if status >= 400:
            raise RuntimeError(f"{context.agent} could not be installed ({status}): {body.get('error')}")
        target = {"kind": "canvas"} if context.target == skill_evals.CANVAS else {
            "kind": "node", "targetId": context.node}
        status, body = self._json("POST", f"{base}/attachments", {"coord": context.agent, "target": target})
        if status >= 400 or "attachmentId" not in body:
            raise RuntimeError(f"{context.agent} could not be attached ({status}): {body.get('error')}")
        return body

    def _request(self, message: str, attachment: dict, spec: dict) -> dict:
        """What a browser sends to run *message* on *attachment*: the message,
        and beside it the context its chat composes of the canvas, when the
        agent's reads compose any (``agentsApi.runAttachment``)."""
        flow = spec.get("dataflow") if isinstance(spec.get("dataflow"), dict) else {}
        context = run_context.compose(attachment.get("reads") or [], attachment.get("target"), spec,
                                      name=str(flow.get("name") or ""), goal=str(flow.get("task") or ""),
                                      **self.beside)
        return {"message": message, "context": context} if context else {"message": message}

    def _text_of(self, name: str) -> str | None:
        """The skill *name* as a run holds it, to look for in what it was sent."""
        folder = self.folders.get(name)
        if folder is None:
            return None
        if skill_format.is_shipped(skill_format.parse(folder)):
            return agent_text.skill_text(name)
        return skill_format.parse(folder).body.rstrip("\n")

    def _delegates_held(self, name: str, text: str | None) -> list[dict]:
        """The delegated runs that were handed the skill *name*, by their records."""
        started = [run for run in self.seams.runs if run["kind"] == "delegated" and run.get("started")]
        held = [run for run in started if any(name in run.get(key, []) for key in ("handed", "placed"))]
        if not held and text and any(text in system for system in self.seams.texts(chat=False)):
            held = started[:1]
        return held

    def _held(self, task: skill_evals.Task, text: str | None) -> tuple[str | None, str | None]:
        """How the run's chat held the skill (``listed``, ``handed`` or
        ``placed``, or None), and why that breaks the run's condition, or None.
        The chat is judged by its own system turn alone: a run it delegated
        to may be handed the skill, as Curio hands it, without the chat
        holding it. A skill its model picked was listed to it, and its text
        is in the system turn by that pick."""
        name = task.skill
        chat = next((run for run in self.seams.runs if run["kind"] == "chat"), None)
        if chat is None:
            return None, "the run built no chat"
        in_text = bool(text) and any(text in system for system in self.seams.texts(chat=True))
        placed = name in chat["placed"] or (in_text and name not in chat.get("picked", []))
        handed = any(name in chat.get(key, []) for key in ("handed", "kept", "named", "asked"))
        how = "handed" if handed else "placed" if placed else "listed" if name in chat.get("catalog", []) else None
        if task.kind == skill_evals.TRIGGER:
            if how != "listed":
                return how, (f"the chat does not list {name}" if how is None
                             else f"the chat is {how} {name}, so loading it measures nothing")
            early = [run for run in self._delegates_held(name, text) if name not in run.get("loadedBefore", [])]
            if early:
                return how, f"a delegated run ({early[0].get('capability')}) held {name} before the chat loaded it"
            return how, None
        if task.condition == skill_evals.WITH_SKILL:
            return how, None if how or self._delegates_held(name, text) else f"the run did not hold {name}"
        held_by = ("catalog", "handed", "kept", "named", "asked", "picked", "placed")
        for run in self.seams.runs:
            if any(name in run.get(key, []) for key in held_by):
                return how, f"a {run['kind']} run still held {name}"
        if text and any(text in system for system in self.seams.texts()):
            return how, f"a system turn still held the text of {name}"
        if name in self.seams.loaded:
            return how, f"the run loaded {name}"
        return None, None

    def _before(self, task: skill_evals.Task, project_id: str, record: dict) -> dict:
        """The run's dataflow as its question finds it."""
        return self._spec(project_id)

    def _ask(self, url: str, request: dict) -> tuple[int, dict]:
        """Ask *request* of the run's agent and wait for its turn to end."""
        return self._json("POST", url, request)

    @contextlib.contextmanager
    def _searching(self, task: skill_evals.Task):
        """The block's web searches (``tools._execute_web_search``) are noted,
        each with the results it gave, and answered from the recorded results
        *task* names (``skill_evals.recorded_results``), when it names them:
        those that hold a word of the query, the most of its words first, in
        the form a provider's take, and no search is made. Of a search that
        failed its status alone is noted."""
        rows = skill_evals.recorded_results(task.searches) if task.searches else None
        search = agents_tools._execute_web_search

        def _execute_web_search(params):
            query = params.get("q")
            if rows is None or not isinstance(query, str) or not query.strip():
                status, text = search(params)
            else:
                status, text = agents_tools.search_answer(skill_evals.ranked(rows, query))
            answer = {"answer": _json_object(text) or text} if status == "ok" else {}
            self.seams.searches.append({"q": query, "status": status, **answer})
            return status, text

        agents_tools._execute_web_search = _execute_web_search
        try:
            yield
        finally:
            agents_tools._execute_web_search = search

    def _attempt(self, task: skill_evals.Task, message: str, folder: Path, record: dict):
        """One attempt at *task*'s run, on a dataflow and an attachment of its
        own; returns ``(the run's status or None, its reply, project id, the
        dataflow before the message)``, and notes on *record* how it ended."""
        body: dict = {}
        before: dict = {}
        status = project_id = attachment_id = None
        for key in ("error", "stoppedEarly", "handedOff"):
            record.pop(key, None)
        try:
            self._hold_models(task.context)
            project_id = self._project(task.context)
            attachment = self._attach(project_id, task.context)
            attachment_id = attachment["attachmentId"]
            before = self._before(task, project_id, record)
            url = f"/api/agents/projects/{project_id}/attachments/{attachment_id}/run"
            request = self._request(message, attachment, before)
            record["contextChars"] = len(request.get("context") or "")
            try:
                with self._searching(task):
                    status, body = self._ask(url, request)
                record["stoppedEarly"] = False
                if status >= 400:
                    record["error"] = f"the run answered {status}: {body.get('error') or body}"
            except _Loaded:
                record["stoppedEarly"] = True
            except _HandedOff:
                record["stoppedEarly"] = True
                record["handedOff"] = self.seams.handed_off
            _, session = self._json("GET", f"/api/agents/projects/{project_id}/attachments/{attachment_id}/session")
            _write(folder / "transcript.json", scrub(session.get("turns") or [], values=self.secrets))
        except Exception as exc:  # noqa: BLE001 - a run that cannot start is an error, not a crash
            record["error"] = f"{type(exc).__name__}: {exc}"
        return status, body, project_id, before

    def _tried_again(self, status: int | None, record: dict, failed: list) -> float | None:
        """How long to wait before a run that ended so, after the tries that
        *failed*, is tried again; None for one that stays as it ended."""
        if len(failed) < len(RETRY_WAITS_S) and _transient(status, record.get("error"), self.seams.failed):
            return RETRY_WAITS_S[len(failed)]
        return None

    def _keep_evidence(self, folder: Path) -> None:
        """Keep what the checks of a visual run read; a text run keeps no more than its outputs."""

    def run(self, task: skill_evals.Task, *, hand: bool = False) -> dict:
        """Run *task* and write its files; returns its record. A run the model's
        server failed (a 5xx, a lost connection) is run again, in a new account
        on a fresh dataflow, after each wait of :data:`RETRY_WAITS_S`; one
        Curio's own error failed is not (:func:`_transient`)."""
        if task.kind == skill_evals.GRADE:
            return self._grade_answer(task)
        folder = self.results / task.path
        record: dict = {key: value for key, value in task.as_dict().items()
                        if key in ("kind", "skill", "key", "condition", "run", "query", "should_trigger", "case")}
        started = time.monotonic()
        text = self._text_of(task.skill)
        without = task.condition == skill_evals.WITHOUT_SKILL
        trigger = task.kind == skill_evals.TRIGGER
        message = f"/{task.skill} {task.message}" if hand and not trigger and not without else task.message
        failed: list[str] = []
        while True:
            self.seams.reset(left_out=task.skill if without else None, left_out_text=text if without else None,
                             watch=task.skill if trigger and self.stop_early else None,
                             stop_at_hand_off=trigger and self.stop_early)
            # Each run, and each try of it, on an account of its own, and
            # asked for its pick whatever the one before it met.
            self._sign_in()
            providers.forget_spared()
            attempt_started = time.monotonic()
            status, body, project_id, before = self._attempt(task, message, folder, record)
            wait = self._tried_again(status, record, failed)
            if wait is None:
                break
            failed.append(record["error"])
            time.sleep(wait)
        record["attempts"] = len(failed) + 1
        if failed:
            record["failedAttempts"] = failed
        self.seams.capturing = False
        record["pickedSkills"], record["pickSeconds"] = self.seams.picked, self.seams.pick_seconds
        record["loadedSkills"] = list(self.seams.loaded)
        record["loaded"] = task.skill in self.seams.loaded
        record["skills"] = self.seams.runs
        how, problem = self._held(task, text)
        record["held"] = how
        record["handedWithAView"] = list(self.seams.handed_with_a_view)
        # What reached a model of the skill: picked or loaded, handed or
        # placed, handed with a view's result, or handed to a delegate.
        record["used"] = (record["loaded"] or how in ("handed", "placed") or task.skill in record["handedWithAView"]
                          or bool(self._delegates_held(task.skill, text)))
        if problem and "error" not in record:
            record["error"] = f"the condition was not met: {problem}"
        record["calls"] = self.seams.calls
        record["modelCalls"] = list(self.seams.model_calls)
        record["seconds"] = round(time.monotonic() - started, 3)
        timing = {"total_tokens": self.seams.input_tokens + self.seams.output_tokens,
                  "duration_ms": int((time.monotonic() - attempt_started) * 1000),
                  "input_tokens": self.seams.input_tokens, "output_tokens": self.seams.output_tokens}
        record["timing"] = timing
        if task.kind == skill_evals.TRIGGER:
            record["triggered"] = record["loaded"]
        else:
            changes = self._changes(before, project_id, body)
            calls = self._calls()
            self._outputs(folder, body, changes, calls)
            if self.seams.searches:
                _write(folder / "outputs" / "searches.json", scrub(self.seams.searches, values=self.secrets))
            self._keep_evidence(folder)
            _write(folder / "timing.json", timing)
            # A capture asks nothing, so it has no assertion to grade.
            if "error" not in record and task.assertions:
                grading = self._grade(task, body, changes, calls)
                record["grading"] = grading
                if grading.get("error"):
                    record["error"] = f"the grader failed: {grading['error']}"
                _write(folder / "grading.json", scrub(grading, values=self.secrets))
        record = scrub(record, values=self.secrets)
        _write(folder / "run.json", record)
        return record

    def _grade_answer(self, task: skill_evals.Task) -> dict:
        """Grade *task*'s prepared answer, a grade run: no run of the agent,
        and the grade every task run gets, by the model measured, whatever
        CURIO_EVAL_GRADER_MODEL names, since that model is the grader measured."""
        folder = self.results / task.path
        answer = task.answer or {}
        record: dict = {key: value for key, value in task.as_dict().items()
                        if key in ("kind", "skill", "key", "condition", "run", "case")}
        record.update({"answer": answer.get("name"), "answerKind": answer.get("kind"),
                       "fails": list(answer.get("fails") or [])})
        started = time.monotonic()
        body = {"reply": str(answer.get("reply") or "")}
        changes = answer.get("changes") if isinstance(answer.get("changes"), dict) else {}
        calls = list(answer.get("calls") or [])
        self._outputs(folder, body, changes, calls)
        grading = self._grade(task, body, changes, calls, own=True)
        record["grading"] = grading
        if grading.get("error"):
            record["error"] = f"the grader failed: {grading['error']}"
        _write(folder / "grading.json", scrub(grading, values=self.secrets))
        record["seconds"] = round(time.monotonic() - started, 3)
        record = scrub(record, values=self.secrets)
        _write(folder / "run.json", record)
        return record

    # --- the answer, and its grade ----------------------------------------------------

    def _spec(self, project_id: str | None) -> dict:
        """The run's dataflow as the server keeps it now."""
        if not project_id:
            return {}
        _, project = self._json("GET", f"/api/projects/{project_id}")
        return project.get("spec") if isinstance(project.get("spec"), dict) else {}

    def _changes(self, before: dict, project_id: str | None, body: dict) -> dict:
        """What the run did to its dataflow, which landed when the agent made it
        (``changed``: the nodes, connections and scenarios it added, changed or
        removed, with what it gave them; ``cards``: what its turn's change cards
        say), and the installs it asked for, which wait for the user's review
        (``awaiting_review``). The dataflow is the run's own, so all of it is the
        run's: a node's code a delegate wrote lands on that node too."""
        after = self._spec(project_id)
        pending = []
        for record in attachments.list_attachments(after):
            for proposal in (record.get("planProposal"), record.get("activeProposal"),
                             *(record.get("queuedProposals") or [])):
                if isinstance(proposal, dict) and proposal.get("status") == "pending":
                    pending.append({key: _clip(value) for key, value in proposal.items() if key not in _BOOKKEEPING})
        cards = skill_evals.change_cards(body.get("content") or [])
        return {"changed": _dataflow_changes(before, after), "cards": cards, "awaiting_review": pending}

    def _outputs(self, folder: Path, body: dict, changes: dict, calls: list) -> None:
        _write(folder / "outputs" / "reply.md", scrub(str(body.get("reply") or ""), values=self.secrets) + "\n")
        _write(folder / "outputs" / "changes.json", scrub(changes, values=self.secrets))
        _write(folder / "outputs" / "calls.json", calls)

    def _calls(self) -> list[dict]:
        """The tools the run called, in call order, as the grader and
        ``outputs/calls.json`` show them: each call's tool and status, and
        the arguments of each call whose change landed, which say what it
        wrote. A task the run delegated is a call of ``delegate`` in its
        place: the capability it asked for, the agent that took it, its
        status and the inputs the model wrote for that agent. Each text is
        scrubbed, then cut as a change's texts are (:func:`_clip`): scrubbed
        first, so no cut leaves part of a secret. A call that landed nothing
        shows no arguments, and a delegation no agent took shows its
        capability and status alone. skill.read is left out: a run without
        the skill seldom calls it, so the grader is not shown it, and judges
        the answer blind to its condition."""
        shown = []
        for call in self.seams.tool_calls:
            if call["tool"] == skill_runs.TOOL:
                continue
            if call["tool"] == tool_names.DELEGATE_TOOL:
                entry = {"tool": call["tool"], "capability": call["capability"], "agent": call["agent"],
                         "status": call["status"], "inputs": _clip(scrub(call["inputs"], values=self.secrets))}
                if call["agent"] is None:
                    # No agent took it, so its inputs reached none.
                    del entry["agent"], entry["inputs"]
            else:
                entry = {"tool": call["tool"], "status": call["status"]}
                if call["status"] == agents_changes.LANDED:
                    entry["arguments"] = _clip(scrub(call["arguments"], values=self.secrets))
            shown.append(entry)
        return scrub(shown, values=self.secrets)

    def _grade(self, task: skill_evals.Task, body: dict, changes: dict, calls: list | None = None, *,
               own: bool = False) -> dict:
        """The grade of *task*'s answer: its reply, *changes*, what it changed,
        and *calls*, the tools it called (:meth:`_calls`). *own* grades with
        the model measured, never the benchmark's one grader. Each reply of
        the grader's that is no list of one result per assertion is kept
        (``unreadable``): scrubbed, then cut, so no cut leaves part of a
        secret."""
        unreadable: list[str] = []

        def told(**grade) -> dict:
            return {**grade, **({"unreadable": unreadable} if unreadable else {})}

        values = {
            "prompt": task.message,
            "expected_output": task.expected_output or "",
            "assertions": "\n".join(f"{at}. {text}" for at, text in enumerate(task.assertions, start=1)),
            "reply": _graded_reply(body),
            "changes": json.dumps(changes, indent=2, ensure_ascii=False),
            "tools": json.dumps(calls or [], ensure_ascii=False),
        }
        where = f"{agent_text.PAGE_PREFIX}{GRADER_PAGE}"
        system = agent_text.section(self.judged_by, GRADER_SECTION)
        message = agent_text.fill(agent_text.section(GRADER_PAGE, GRADER_TASK_SECTION), values, where)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": message}]
        config = provider_config.resolve_llm(self.user_key)
        named = "" if own else os.environ.get(ENV_GRADER, "").strip()
        if named and named != config.model:
            # One grader for every model a benchmark measures: the same endpoint, its model.
            config = dataclasses.replace(config, model=named)
        grader = self.endpoint.model if own else self.grader
        problem = "no reply"
        spent: dict = {}
        waits = list(RETRY_WAITS_S)
        for attempt in range(1, GRADER_ATTEMPTS + 1):
            usage: dict = {}
            try:
                turn = providers.ChatTurn.of(providers.run_chat_turn(config, messages, usage_out=usage))
            except Exception as exc:  # noqa: BLE001 - a grader that fails is an error of the run
                problem = provider_config.redact_error(exc, config)
                if not _server_failed(exc):
                    # Not asked again: Curio's own error, or a server that
                    # stopped sending, whose new try would wait out its silence.
                    return told(error=problem, grader={"model": grader, "attempts": attempt, **spent})
                if attempt < GRADER_ATTEMPTS and waits:
                    time.sleep(waits.pop(0))
                continue
            spent = _grader_spent(usage, turn)
            if turn.cut_at_output_cap:
                limit = f"its limit of {turn.cut_at:,} tokens" if turn.cut_at else "its own limit"
                problem = f"its reply was cut off: the grader's server stopped it at {limit}"
                if turn.thinking and not turn.text.strip():
                    problem += ", while it was still thinking, before it wrote its grade"
                continue
            parsed = _json_object(turn.text)
            results = parsed.get("assertion_results") if parsed else None
            if isinstance(results, list) and len(results) == len(task.assertions):
                graded = [{"text": text, "passed": item.get("passed") is True,
                           "evidence": str(item.get("evidence") or "")}
                          for text, item in zip(task.assertions, results) if isinstance(item, dict)]
                if len(graded) == len(task.assertions):
                    return told(assertion_results=graded, summary=skill_evals.grading_summary(graded),
                                grader={"model": grader, "attempts": attempt, **spent})
            problem = "its reply was no list of one result per assertion"
            unreadable.append(scrub(turn.text, values=self.secrets)[:UNREADABLE_MAX_CHARS])
        return told(error=problem, grader={"model": grader, "attempts": GRADER_ATTEMPTS, **spent})


def _asked_again(probe):
    """*probe* (``providers.probe_pictures``) for a worker whose every later
    run goes by its answer: a model that misread the picture is shown it again,
    :data:`PICTURE_TRIALS` times in all. A refusal by the endpoint is believed
    at once."""
    def probe_pictures(config, usage_out=None):
        for _ in range(PICTURE_TRIALS):
            answer = probe(config, usage_out)
            if answer[2] != providers.TRIAL_MISREAD:
                break
        return answer

    return probe_pictures


def _looks_at(look: dict, number: int) -> providers.ChatTurn:
    """The turn of a capture that looks at *look*, one of its views or photos
    (``VisualWorker.looks``), the *number*th."""
    tool = pictures.OUTPUT_TOOL if "row" in look else pictures.TOOL
    asked = {"nodeId": look["node"], **{key: look[key] for key in ("view", "row") if look.get(key) is not None}}
    call = providers.ToolCall(f"look-{number}", tool_names.wire_name(tool), asked)
    return providers.ChatTurn("", tool_calls=(call,))


class VisualWorker(Worker):
    """The worker of the visual set: when a question is asked, its dataflow
    has run in the sandbox beside this backend, and is open in a Chrome tab
    signed in as the run's account (``skill_eval_tab.py``)."""

    served = True
    judged_by = benchmark.VISUAL_GRADER_PAGE
    #: The views each node of the run's dataflow draws (:meth:`_views_of`).
    views: dict = {}
    #: What a capture looks at: each view, its ``node`` and its id there
    #: (``view``), and each photo, its ``node`` and its ``row``. None for a run
    #: that asks a model.
    looks: list | None = None
    #: What the last attempt left for the checks to read (:meth:`_state`).
    left: dict | None = None

    def __init__(self, endpoint: skill_evals.Endpoint, results: Path, *, page: str, blind: bool = False):
        from utk_curio.tools import skill_eval_tab

        self.blind = blind
        super().__init__(endpoint, results, stop_early=True)
        providers.probe_pictures = _asked_again(providers.probe_pictures)
        self.tab = skill_eval_tab.Tab(page, skill_eval_tab.serve(self.app))

    def _settings(self) -> type:
        """A database in a file, opened as a served backend opens its own: in
        memory every thread shares one connection."""
        from utk_curio.backend.app.common.user_storage import curio_root

        curio_root().mkdir(parents=True, exist_ok=True)
        return type("_ServedConfig", (_Config,), {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{curio_root() / 'evaluation.db'}",
            "SQLALCHEMY_ENGINE_OPTIONS": backend_config.Config.SQLALCHEMY_ENGINE_OPTIONS,
        })

    def close(self) -> None:
        from utk_curio.tools.skill_eval_tab import Fault

        with contextlib.suppress(Fault):  # one that does not close is ended
            self.tab.close(browser=True)

    # Each request, and each read of its own, has a database session of its
    # own, as those of the tab have beside it.

    def _sign_in(self) -> None:
        with self.app.app_context():
            super()._sign_in()

    def _json(self, method: str, path: str, payload=None) -> tuple[int, dict]:
        with self.app.app_context():
            return super()._json(method, path, payload)

    @property
    def _token(self) -> str:
        return self.headers["Authorization"].split()[1]

    @contextlib.contextmanager
    def _as_the_account(self):
        """The block reads as the tools of the run's turn do, in a request
        signed in as its account (``askers.as_asked``): that account."""
        with self.app.app_context(), askers.as_asked(askers.Asking(int(self.user_key), self._token)):
            yield askers.person()

    # --- what the model can see ---------------------------------------------------------

    def _carry_endpoint(self, before: str) -> None:
        """What the text set carries, and whether the model takes pictures,
        which each account asks it once (``chat_capabilities.picture_capability``)."""
        from utk_curio.backend.app.agents.repositories import model_catalog

        super()._carry_endpoint(before)
        config = provider_config.deployment_config(before)
        if config is None:
            return
        found = model_catalog.remembered_picture_capability(before, config.api_type, config.base_url, config.model)
        if found is not None:
            model_catalog.remember_picture_capability(
                self.user_key, config.api_type, config.base_url, config.model, found)

    def _ready_pictures(self, task: skill_evals.Task, record: dict) -> None:
        """Say on *record* whether the model takes pictures, asked before the
        run's own question. A blind run treats it as one that takes none, and
        a capture, which no model answers, asks nothing. A model that cannot
        be asked says nothing of pictures, so its run ends as an error."""
        from utk_curio.backend.app.agents.infrastructure import chat_capabilities
        from utk_curio.backend.app.agents.repositories import model_catalog

        config = provider_config.resolve_llm(self.user_key)
        whose = (self.user_key, config.api_type, config.base_url, config.model)
        if task.kind == skill_evals.CAPTURE:
            model_catalog.remember_chat_capabilities(*whose, {"tools": True, "reason": "a capture asks no model"})
        if self.blind or task.kind == skill_evals.CAPTURE:
            model_catalog.remember_picture_capability(
                *whose, {"pictures": not self.blind, "reason": "a blind run" if self.blind else "a capture"})
            if self.blind:
                record["blind"] = True
            return
        for wait in (0, *RETRY_WAITS_S):
            time.sleep(wait)
            found = chat_capabilities.picture_capability(config, self.user_key)
            if found.source != chat_capabilities.SOURCE_UNKNOWN:
                record["takesPictures"], record["takesPicturesWhy"] = found.pictures, found.reason
                return
        raise RuntimeError(f"the model did not say whether it takes pictures: {found.reason}")

    # --- the dataflow, run and open -----------------------------------------------------

    def _before(self, task: skill_evals.Task, project_id: str, record: dict) -> dict:
        from utk_curio.tools.skill_eval_tab import Fault

        self.beside, self.views, self.looks = {}, {}, None
        with self.app.app_context():
            self._ready_pictures(task, record)
        try:
            labels = self._run_dataflow(project_id)
            spec = self._spec(project_id)
            with self.app.app_context():
                self.views = self._views_of(spec)
            named = {node["id"]: labels.get(node["id"]) or node["id"] for node in spec["dataflow"]["nodes"]}
            held = self.tab.open(project_id, self._token, named, self.views)
            spec = self._settled(project_id)
            if task.kind == skill_evals.CAPTURE:
                # A Simple View draws none: what it shows is seen as its rows' photos.
                self.looks = [{"node": node, "view": view} for node, drawn in self.views.items() for view in drawn]
                self.looks += [{"node": node, "row": row} for node, row in task.photos]
                record["looks"] = [{"name": named[look["node"]], **look} for look in self.looks]
        except Fault as fault:
            record["fault"] = str(fault)
            raise
        stored = self._stored(project_id, spec)
        self.beside = {"selected": task.selected, "live": {
            node: {"input": shown["input"], "output": shown["output"], "stored": stored.get(node)}
            for node, shown in held.items()}}
        return spec

    def _run_dataflow(self, project_id: str) -> dict:
        """Run the dataflow on the server and wait for its end: each node's
        label, by its id. Raises ``Fault`` unless every node finished."""
        from utk_curio.cli import examples
        from utk_curio.tools.skill_eval_tab import Fault

        until = time.monotonic() + DATAFLOW_S
        status, run = self._json("POST", f"/api/projects/{project_id}/runs", {})
        while status < 400:
            status, run = self._json("GET", f"/api/runs/{run['id']}")
            if run.get("status") not in examples.GOING:
                break
            if time.monotonic() > until:
                raise Fault(f"the dataflow still ran after {DATAFLOW_S} s")
            time.sleep(POLL_S)
        if status >= 400:
            raise Fault(f"the dataflow did not run ({status}): {run.get('error')}")
        wrong = examples.problems(run) + [f"{step['label']}: only a browser runs it, or what it reads"
                                          for step in run["steps"] if step["status"] in examples.LEFT]
        if wrong:
            raise Fault("the dataflow did not finish: " + "; ".join(wrong))
        return {step["nodeId"]: step["label"] for step in run["steps"]}

    def _views_of(self, spec: dict) -> dict:
        """The views each node of *spec* draws, by its id: those of an Autark
        node of several by their own ids, its maps before its plots, and None
        for the one view of any other. A node that draws none is left out."""
        from utk_curio.backend.app.agents.application import networks
        from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
        from utk_curio.backend.app.projects import dashboard_payload
        from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

        packages, workflow, found = TemplateGrammars.for_account(self.user_key), parse_workflow_dict(spec), {}
        for node in workflow.nodes:
            if packages.node(node.raw_type).view is None:
                continue
            saved, drawn = {"type": node.raw_type, "content": node.content}, [None]
            if (dashboard_payload._is_autark_node(saved, packages)
                    and not dashboard_payload.draws_a_starter(saved, packages)):
                # One whose document does not read is waited for, so its tab says why it draws nothing.
                views = networks.document_views(workflow, node)
                drawn = [None] if views is None else [view.id for view in views]
            if drawn:
                found[node.id] = drawn if len(drawn) > 1 else [None]
        return found

    def _settled(self, project_id: str) -> dict:
        """The dataflow once two reads of it agree: a run records outputs in
        it, and a tab may write to it as it opens."""
        from utk_curio.tools.skill_eval_tab import Fault

        spec = self._spec(project_id)
        for _ in range(SETTLES):
            time.sleep(SETTLE_S)
            last, spec = spec, self._spec(project_id)
            if spec == last:
                return spec
        raise Fault("the dataflow went on changing in its tab")

    def _stored(self, project_id: str, spec: dict) -> dict:
        """The stored output each node of *spec* shows, by its id: a chart's
        or a map's is what it is given."""
        from utk_curio.backend.app.projects import output_reads
        from utk_curio.backend.app.runs.reopen import shown_outputs

        with self._as_the_account() as account:
            to = output_reads.shown_to(account, self.user_key, project_id)
            outputs, _roles = shown_outputs(to.owner, self.user_key, to.planned, spec, to.saved, **to.terms)
        return outputs

    # --- the question -------------------------------------------------------------------

    def _ask(self, url: str, request: dict) -> tuple[int, dict]:
        """The run's question, or a capture's looks at every view and photo,
        at most as many in a turn as a turn sees. A dataflow with none to look
        at has a turn that looks at nothing."""
        if self.looks is None:
            return super()._ask(url, request)
        status, body = 0, {}
        for at in range(0, len(self.looks) or 1, pictures.MAX_PER_TURN):
            self.seams.script = [
                _looks_at(look, number)
                for number, look in enumerate(self.looks[at:at + pictures.MAX_PER_TURN], start=at)
            ]
            status, body = super()._ask(url, request)
            if status >= 400:
                break
        return status, body

    def _attempt(self, task: skill_evals.Task, message: str, folder: Path, record: dict):
        """One attempt: what it left is read while it can still be tried again,
        and its tab is closed whatever happened. One the test itself failed
        says so (``fault``), and keeps how the tab looked."""
        from utk_curio.tools.skill_eval_tab import Fault

        for key in ("fault", "tabSaid"):
            record.pop(key, None)
        try:
            ended = super()._attempt(task, message, folder, record)
            if self.seams.no_picture and "fault" not in record:
                record["fault"] = self.seams.no_picture
            self.left = self._read_what_it_left(task, ended[2], record)
            if "fault" in record:
                record["error"] = FAULT + record["fault"]
                record["tabSaid"] = self.tab.picture(folder / "outputs" / "tab.png")
            return ended
        finally:
            try:
                # After a fault the next tab opens in a new browser.
                self.tab.close(browser="fault" in record)
            except Fault as fault:
                if "error" not in record:
                    record.update(fault=str(fault), error=f"{FAULT}{fault}")

    def _tried_again(self, status: int | None, record: dict, failed: list) -> float | None:
        """A fault of the test is tried once more, at once."""
        faults = [error for error in failed if error.startswith(FAULT)]
        if "fault" in record:
            return None if faults else 0.0
        return super()._tried_again(status, record, [error for error in failed if error not in faults])

    def _held(self, task: skill_evals.Task, text: str | None) -> tuple[str | None, str | None]:
        return (None, None) if task.kind == skill_evals.CAPTURE else super()._held(task, text)

    # --- what the checks read -----------------------------------------------------------

    def _read_what_it_left(self, task: skill_evals.Task, project_id: str | None, record: dict) -> dict | None:
        """What an attempt left (:meth:`_state`), or None when that cannot be
        read. Then nothing can judge the attempt, which is the test's fault,
        unless it ended as an error already."""
        from utk_curio.tools.skill_eval_tab import Fault

        if project_id is None:
            return None
        try:
            with self._as_the_account() as account:
                return self._state(task, project_id, account)
        except Exception as exc:  # noqa: BLE001 - whatever it is, the attempt cannot be judged
            if "error" not in record:
                record.setdefault("fault", str(exc) if isinstance(exc, Fault) else (
                    f"what the run left could not be read: {type(exc).__name__}: {exc}"))
            return None

    def _files(self) -> list:
        """The file each picture a model call carried is kept in, in the order they were sent."""
        return [f"pictures/{number:02d}.{'png' if picture.media_type == pictures.MEDIA_TYPE else 'jpg'}"
                for number, picture in enumerate(self.seams.pictures, start=1)]

    def _keep_evidence(self, folder: Path) -> None:
        """Keep, for the checks and for people and shown to no grader, each
        picture a model call carried, every tool call with its arguments and
        what the dataflow and the chat held at the end (``checks.py``)."""
        outputs = folder / "outputs"
        for file, picture in zip(self._files(), self.seams.pictures):
            (outputs / file).parent.mkdir(parents=True, exist_ok=True)
            (outputs / file).write_bytes(picture.data)
        _write(outputs / "all-calls.json", scrub(self.seams.tool_calls, values=self.secrets))
        if self.left is not None:
            _write(outputs / "state.json", scrub(self.left, values=self.secrets))

    def _state(self, task: skill_evals.Task, project_id: str, account) -> dict:
        """The agents' selections in the dataflow as it is now, by node and
        view; the pictures the chat holds, each with its file when a model
        call carried it; and, for a case that names a network, what a new
        check of it finds."""
        from utk_curio.backend.app.collaboration import dataflow_docs, shared_selections

        spec, selections, files = dataflow_docs.read(self.user_key, project_id), {}, self._files()
        for node in spec["dataflow"]["nodes"]:
            held = shared_selections.entries(node.get("metadata"))
            if held:
                selections[node["id"]] = {
                    view: {key: entry[key] for key in ("field", "layer", "values") if key in entry}
                    for view, entry in held.items()}
        shown = []
        for card, picture, asked in self.seams.drawn:
            node, view = card["nodeId"], card.get("view")
            if view is None and "tool" not in card:
                # A look that names no view of an Autark node of several sees its first.
                view = self.views.get(node, [None])[0]
            shown.append({
                "node": node, "view": view, "row": card.get("row"), "column": asked.get("column"), "at": card.get("at"),
                "title": card.get("title"), "width": card.get("width"), "height": card.get("height"),
                "file": files[self.seams.pictures.index(picture)] if picture in self.seams.pictures else None,
                "credit": self._credit(spec, project_id, account, card, asked),
            })
        state = {"selections": selections, "pictures": shown}
        if task.network:
            state["network"] = self._network(task.network, project_id, spec, account)
        return state

    def _credit(self, spec: dict, project_id: str, account, card: dict, asked: dict) -> str | None:
        """Who made the photo of *card*, as the row that names it says (``creator``)."""
        from utk_curio.backend.app.agents.application import node_outputs, output_rows

        if card.get("row") is None:
            return None
        found = node_outputs.to_read(spec, card["nodeId"], user_key=self.user_key, project_id=project_id,
                                     reader=account)
        part = int(asked.get("part") or 0)
        source = output_rows.Source(found.reads[part], found.reader, found.dataflow,
                                    part if len(found.reads) > 1 else None)
        creator = (output_rows.row_at(source, card["row"]).get("cells") or {}).get("creator")
        return creator if isinstance(creator, str) and creator.strip() else None

    def _network(self, asked: dict, project_id: str, spec: dict, account) -> dict:
        """What ``network.check`` finds now in the map *asked* names, by its
        own code, and the ids of the lines that map draws. Raises ``Fault``
        when it is refused."""
        from utk_curio.backend.app.agents.application import networks
        from utk_curio.backend.app.projects.output_reads import MatchRefused
        from utk_curio.tools.skill_eval_tab import Fault

        params = {"nodeId": asked["node"], **{key: value for key, value in asked.items() if key != "node"}}
        loop_ctx = {"asker": account}
        try:
            named = networks.named_by(self.user_key, project_id, loop_ctx, spec, params)
            found, listed, first = None, [], 1
            while first:
                found = networks.find(self.user_key, project_id, loop_ctx, spec, named,
                                      {"check": {**networks.lines_asked(params), "from": first}})
                listed += map(networks.networks.listed, found.answer["problems"])
                first = found.answer["next"]
            answer = found.answer
            table = named.drawn.table_of(answer["layer"], answer.get("workspace"))
            lines = networks.ask(
                named.workflow, found.who, named.drawn, found.feed, table and [table], found.results.held,
                {"match": {"field": answer["key"],
                           "top": {"column": answer["key"], "n": NETWORK_LINES, "order": "smallest"}}})
        except (networks.Refused, MatchRefused) as refused:
            raise Fault(f"the network could not be checked again: {refused}") from refused
        return {"layer": answer["layer"], "key": answer["key"], "tolerance": answer["tolerance"],
                "problems": listed, "lines": lines["values"]}


def _protocol() -> "object":
    """This process's stdout for the protocol alone: anything else printed
    goes to stderr."""
    stream = os.fdopen(os.dup(sys.stdout.fileno()), "w", buffering=1, encoding="utf-8")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdout = sys.stderr
    return stream


def main(argv: list | None = None) -> int:
    protocol = _protocol()
    try:
        endpoint = skill_evals.Endpoint.from_env()
    except LookupError as exc:
        print(f"the worker cannot start: {exc}", file=sys.stderr)
        return 2
    _quiet_logs(endpoint.secrets())
    results = Path(os.environ["CURIO_EVAL_RESULTS"])
    stop_early = os.environ.get("CURIO_EVAL_FULL_TRIGGER_RUNS") != "1"
    hand = os.environ.get("CURIO_EVAL_HAND") == "1"
    if os.environ.get("CURIO_EVAL_SET") == skill_evals.VISUAL:
        worker = VisualWorker(endpoint, results, page=os.environ["CURIO_EVAL_PAGE"],
                              blind=env_flags.flag("CURIO_EVAL_BLIND"))
    else:
        worker = Worker(endpoint, results, stop_early=stop_early)
    try:
        protocol.write(json.dumps({"ready": True}) + "\n")
        for line in sys.stdin:
            if not line.strip():
                continue
            message = json.loads(line)
            if message.get("stop"):
                break
            task = skill_evals.Task.from_dict(message["task"])
            try:
                record = worker.run(task, hand=hand)
            except Exception as exc:  # noqa: BLE001 - the worker goes on to the next run
                record = {"error": f"{type(exc).__name__}: {exc}"}
            protocol.write(json.dumps({"done": task.path, "error": bool(record.get("error")),
                                       "seconds": record.get("seconds")}) + "\n")
    finally:
        worker.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
