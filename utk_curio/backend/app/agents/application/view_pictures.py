"""Pictures of charts and maps for an agent's turn (``view.picture``): asked of a tab of the asker's, waited for, kept and shown to the model.

No server draws a chart or a map: a tab of the asker's draws the view with
the view's own code and sends the PNG. A node's view is one its template
declares (its ``view``, read through ``TemplateGrammars``), and its tab draws
it through the way the template's behavior registers there
(``registry/behaviorRegistry.ts``), named with the ask; a view whose
behavior draws no picture of it is refused one. The tool asks through the turn's own
events (:data:`EVENT`, which every tab of the dataflow's owner and editors
follows), before its call runs (:func:`ask`); only a tab of the asker's
answers, through the route beside the turn's follow, and the first answer
wins (:meth:`PictureAsks.hand`). The call waits for it up to
``pictures.WAIT_S`` seconds, within the turn's Stop and clock (:func:`see`).

A model that takes no pictures, as its endpoint's picture trial found
(``chat_capabilities.picture_capability``), gets the view's node as text
instead and is told no picture was sent; no tab is asked. With no tab of
the asker's open, the call says so, and names the reads the run is granted
that tell of a view without a picture.

A picture a tab sent is kept for the asker alone
(``repositories/view_pictures.py``): the turn's events, its chat and its
ask carry the picture's id, never its bytes. The model gets it with the
call's result (:func:`seen`, ``_RunConversation.show_picture``), and a turn
sees at most ``pictures.MAX_PER_TURN``, ``node.output.picture``'s among them.

A request that carries a picture and that the model's server refuses (a 400,
413 or 422, ``providers.PicturesRefused``) is asked again, each result that
carried a picture saying that none was sent
(``_RunConversation.withhold_pictures``). From then on the turn's pictures
are withheld (:func:`withhold`): each call of the tool, and of
``node.output.picture``, answers at once that no picture can be sent in this
turn, and no tab is asked. The picture trial's answer stays as it was.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional

from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import output_pictures as agents_output_pictures
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import pictures
from utk_curio.backend.app.agents.infrastructure import chat_capabilities
from utk_curio.backend.app.agents.infrastructure.providers import Picture
from utk_curio.backend.app.agents.repositories import view_pictures as picture_store
from utk_curio.backend.app.collaboration import dataflow_docs, room_state
from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

#: The tool that sees a picture of a chart or a map.
TOOL = pictures.TOOL
#: The tool that sees a picture of an image a node made, drawn on the
#: server (``output_pictures.py``); its pictures count with this tool's.
OUTPUT_TOOL = pictures.OUTPUT_TOOL
#: The turn's event that asks a tab of the asker's for a picture:
#: ``{requestId, nodeId, view, behavior, askedBy}``, its bytes never; the
#: behavior is the one the node's template names, whose way the tab draws by.
EVENT = "picture_asked"
#: The reads that tell of a view without a picture, named to a model no tab
#: draws for when its run is granted them.
READS_INSTEAD = ("node.read", "node.output.read")
#: How often a wait looks whether its turn was stopped, in seconds.
_LOOK_S = 0.25

#: Where a turn's loop context keeps what this module decided and saw: the
#: call's plan (:func:`ask`), the picture it saw (:func:`see`), how many
#: pictures the turn saw, and whether its pictures are withheld
#: (:func:`withhold`).
_PLAN = "picturePlan"
_SEEN = "pictureSeen"
_TAKEN = "picturesTaken"
_WITHHELD = "picturesWithheld"


@dataclass(frozen=True)
class Answer:
    """A tab's answer to a picture asked of it: the PNG it drew, *width* by
    *height* pixels, or why it drew none (one of ``pictures.DECLINES``)."""

    png: bytes = field(default=b"", repr=False)
    width: int = 0
    height: int = 0
    declined: Optional[str] = None


@dataclass(eq=False)
class _Waiting:
    """A picture asked of the asker's tabs, waiting for its first answer."""

    request_id: str
    node_id: str
    view: Optional[str]
    answered: threading.Event = field(default_factory=threading.Event)
    answer: Optional[Answer] = None
    #: The behavior the node's template names, by whose way the tab draws.
    behavior: Optional[str] = None


class PictureAsks:
    """The pictures one ask's turn asks of a tab of the asker's, each waiting
    for the first answer the route hands it (:meth:`hand`). *followed* says
    whether a tab follows the ask's own events over HTTP, as a tab no room
    holds does."""

    def __init__(self, followed: Callable[[], bool] = lambda: False):
        self._lock = threading.Lock()
        self._waiting: dict[str, _Waiting] = {}
        self._followed = followed

    def followed(self) -> bool:
        return bool(self._followed())

    def open(self, node_id: str, view: Optional[str]) -> _Waiting:
        waiting = _Waiting(uuid.uuid4().hex, node_id, view)
        with self._lock:
            self._waiting[waiting.request_id] = waiting
        return waiting

    def waits_for(self, request_id: str) -> bool:
        """Whether the picture *request_id* waits for its first answer."""
        with self._lock:
            waiting = self._waiting.get(request_id)
            return waiting is not None and waiting.answer is None

    def hand(self, request_id: str, answer: Answer) -> bool:
        """Hand *answer* to the picture *request_id*: True when it waited for
        one, False once another answer came first or the call stopped
        waiting."""
        with self._lock:
            waiting = self._waiting.get(request_id)
            if waiting is None or waiting.answer is not None:
                return False
            waiting.answer = answer
        waiting.answered.set()
        return True

    def close(self, waiting: _Waiting) -> Optional[Answer]:
        """Stop waiting for *waiting*: no answer is taken after. Returns the
        answer handed before, if any."""
        with self._lock:
            self._waiting.pop(waiting.request_id, None)
            return waiting.answer


@dataclass
class _Plan:
    """What a call of the tool does, decided before it runs (:func:`ask`):
    wait for a tab's answer (*waiting*), or answer at once with *status* and
    *text*."""

    node: dict = field(default_factory=dict)
    waiting: Optional[_Waiting] = None
    status: str = ""
    text: str = ""


def ask(user_key: str, project_id: str, loop_ctx: dict, req: dict, config) -> Optional[dict]:
    """Ask a tab of the asker's for the picture the call *req* asks for,
    before the call runs: the data of the event the turn tells its tabs
    (:data:`EVENT`), or None when no tab is asked. What the call does is
    kept on *loop_ctx* for :func:`see`: wait for the tab's answer, or answer
    at once, as for a model that takes no pictures, with no tab of the
    asker's open, past the turn's pictures, or once they are withheld. Only
    a granted call of the tool asks. A granted call of
    ``node.output.picture`` (:data:`OUTPUT_TOOL`) asks no tab: what it does
    is decided here too, the picture trial among it (``output_pictures.ready``)."""
    if req.get("tool") == OUTPUT_TOOL and OUTPUT_TOOL in (loop_ctx.get("granted") or ()):
        agents_output_pictures.ready(user_key, project_id, loop_ctx, req, config)
        return None
    if req.get("tool") != TOOL or TOOL not in (loop_ctx.get("granted") or ()):
        return None
    try:
        plan = _plan(user_key, project_id, loop_ctx, req.get("params") or {}, config)
    except Exception as exc:  # noqa: BLE001 - a call that could not be readied answers with its failure
        plan = _answer("error", agents_tool_rounds._tool_failure(TOOL, loop_ctx, exc))
    loop_ctx[_PLAN] = plan
    if plan.waiting is None:
        return None
    return {
        "requestId": plan.waiting.request_id,
        "nodeId": plan.waiting.node_id,
        "view": plan.waiting.view,
        "behavior": plan.waiting.behavior,
        "askedBy": dict(agents_room.asker_of(loop_ctx).asked_by or {}),
    }


def _answer(status: str, text: str) -> _Plan:
    return _Plan(status=status, text=text)


def _plan(user_key: str, project_id: str, loop_ctx: dict, params: dict, config) -> _Plan:
    """What the call with *params* does (:class:`_Plan`): once the turn's
    pictures are withheld (:func:`withhold`), the call answers so; the node
    it names (or the node the attachment is on) must be a node of the
    dataflow whose template declares a view; a model that takes no pictures
    gets the node as text; past the turn's pictures, or with no tab of the
    asker's open, the call answers so; else it waits for a tab's answer."""
    if loop_ctx.get(_WITHHELD):
        return _answer("error", agents_tool_rounds.NotRun(_withheld(loop_ctx)))
    view = params.get("view")
    if view is not None and not isinstance(view, str):
        return _answer("refused", agents_tool_rounds.ParamRefusal(agent_text.message("view-picture.view-not-text")))
    # An empty view, as a model fills an optional text, is none.
    view = view.strip() if view else None
    node_id = tools._resolve_node_id(loop_ctx.get("target"), params)
    if not node_id:
        return _answer("error", agent_text.message("tools.no-node-id"))
    spec = dataflow_docs.read(user_key, project_id)
    if spec is None:
        return _answer("error", agent_text.message("mint.no-saved-spec"))
    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == node_id), None)
    if node is None:
        return _answer("error", agent_text.message("tools.node-not-in-spec", node_id=repr(node_id)))
    declared = TemplateGrammars.for_account(user_key).node(node.get("type"))
    if declared.view is None:
        return _answer("error", agent_text.message("view-picture.not-a-view", node_id=repr(node_id)))
    if not chat_capabilities.picture_capability(config, user_key).pictures:
        # The node as node.read gives it: the agents' selections in its views
        # by their counts, never their values.
        return _answer("ok", agent_text.message("view-picture.text-instead", node=tools.node_as_read(node)))
    if loop_ctx.get(_TAKEN, 0) >= pictures.MAX_PER_TURN:
        return _answer("error", agents_tool_rounds.NotRun(
            agent_text.message("view-picture.turn-cap", count=pictures.MAX_PER_TURN)))
    asks = loop_ctx.get("pictures")
    if asks is None or not (_a_tab_of_the_asker(project_id, loop_ctx) or asks.followed()):
        return _answer("error", _no_tab(loop_ctx))
    waiting = asks.open(node_id, view or None)
    waiting.behavior = declared.behavior
    return _Plan(node=node, waiting=waiting)


def withhold(loop_ctx: dict) -> None:
    """Withhold the turn's pictures from now on, the model's server having
    refused a request that carried one (``_RunConversation.withhold_pictures``):
    each call of the tool after answers at once that no picture can be sent
    in this turn, with no tab asked and no card added (:func:`_plan`)."""
    loop_ctx[_WITHHELD] = True


def _a_tab_of_the_asker(project_id: str, loop_ctx: dict) -> bool:
    """Whether a tab of the asker's edits the dataflow in its room: one of
    their account's, and on the guest account one of their sign-in's."""
    who = agents_room.asker_of(loop_ctx)
    account = (who.asked_by or {}).get("account")
    if account is None:
        return False
    room = room_state.room_for(project_id)
    for entry in room_state.users_in(room):
        if str(entry.get("user_id")) != str(account) or entry.get("role") not in room_state.EDIT_ROLES:
            continue
        if who.sign_in is None or room_state.sign_in_of(room, entry.get("participant_id")) == who.sign_in:
            return True
    return False


def _reads_instead(loop_ctx: dict) -> str:
    """The reads the run is granted that tell of a view without a picture,
    as a call's text names them; empty when it is granted none."""
    granted = loop_ctx.get("granted") or ()
    return ", ".join(tool_id for tool_id in READS_INSTEAD if tool_id in granted)


def _no_tab(loop_ctx: dict) -> str:
    """What a call says with no tab of the asker's open, naming the reads the
    run is granted that tell of the view without a picture."""
    instead = _reads_instead(loop_ctx)
    if not instead:
        return agent_text.message("view-picture.no-tab")
    return agent_text.message("view-picture.no-tab-read-instead", tools=instead)


def _withheld(loop_ctx: dict) -> str:
    """What a call says once the turn's pictures are withheld (:func:`withhold`),
    naming the reads the run is granted that tell of the view without a
    picture."""
    instead = _reads_instead(loop_ctx)
    if not instead:
        return agent_text.message("view-picture.withheld")
    return agent_text.message("view-picture.withheld-read-instead", tools=instead)


def see(user_key: str, project_id: str, loop_ctx: dict, minted: list) -> tuple[str, str]:
    """Run the call of the tool as :func:`ask` decided before it ran: answer
    at once, or wait, up to ``pictures.WAIT_S`` seconds and within the
    turn's Stop and clock, for the first answer of a tab of the asker's. A
    picture the tab sent is kept for the asker (``repositories/view_pictures``),
    its card's part added to *minted*, and left on *loop_ctx* for the model
    (:func:`seen`)."""
    plan = loop_ctx.get(_PLAN)
    if plan is None:
        raise RuntimeError("view.picture runs only once view_pictures.ask decided what its call does")
    if plan.waiting is None:
        return plan.status, plan.text
    stopping = loop_ctx.get("stopping") or (lambda: False)
    deadline = time.monotonic() + pictures.WAIT_S
    try:
        while not plan.waiting.answered.wait(_LOOK_S):
            if stopping() or time.monotonic() >= deadline:
                break
    finally:
        answer = loop_ctx["pictures"].close(plan.waiting)
    if answer is None:
        if stopping():
            return "error", agents_tool_rounds.NotRun(agent_text.message("view-picture.stopped"))
        return "error", agent_text.message("view-picture.no-answer", seconds=int(pictures.WAIT_S))
    if answer.declined is not None:
        return "error", _declined(answer.declined, plan.waiting, loop_ctx)
    return _keep(user_key, project_id, loop_ctx, plan, answer, minted)


def _declined(why: str, waiting: _Waiting, loop_ctx: dict) -> str:
    """What a call says of a tab that drew no picture of *waiting*'s view,
    for *why*."""
    if why == "not-drawn":
        return agent_text.message("view-picture.not-drawn")
    if why == "no-view":
        return agent_text.message("view-picture.no-view")
    if why == "no-picture":
        return _no_picture(waiting, loop_ctx)
    return agent_text.message("view-picture.draw-failed")


def _no_picture(waiting: _Waiting, loop_ctx: dict) -> str:
    """What a call says of a view the behavior that draws it draws no picture
    of in the asker's tab: none registered, or none of that view. It names the
    behavior, and the reads the run is granted that tell of the view without a
    picture."""
    granted = loop_ctx.get("granted") or ()
    instead = [tool_id for tool_id in READS_INSTEAD if tool_id in granted]
    node_id, behavior = repr(waiting.node_id), waiting.behavior or "none"
    if not instead:
        return agent_text.message("view-picture.no-picture", node_id=node_id, behavior=behavior)
    return agent_text.message("view-picture.no-picture-read-instead", node_id=node_id, behavior=behavior,
                              tools=", ".join(instead))


def _keep(user_key: str, project_id: str, loop_ctx: dict, plan: _Plan, answer: Answer,
          minted: list) -> tuple[str, str]:
    """Keep the picture *answer* holds for the asker, add its card's part to
    *minted*, and leave it on *loop_ctx* for the model (:func:`seen`)."""
    who = agents_room.asker_of(loop_ctx)
    waiting = plan.waiting
    picture_id = picture_store.keep(
        user_key, project_id, answer.png, width=answer.width, height=answer.height,
        asked_by=who.asked_by, sign_in=who.sign_in, attachment_id=str(loop_ctx.get("attachment_id") or ""),
        session_id=loop_ctx.get("session_id"), node_id=waiting.node_id, view=waiting.view,
    )
    loop_ctx[_TAKEN] = loop_ctx.get(_TAKEN, 0) + 1
    minted.append({
        "type": "picture",
        "pictureId": picture_id,
        "nodeId": waiting.node_id,
        **({"view": waiting.view} if waiting.view else {}),
        "title": str(plan.node.get("title") or ""),
        "width": answer.width,
        "height": answer.height,
        "askedBy": dict(who.asked_by or {}),
    })
    taken = agent_text.message("view-picture.taken", width=answer.width, height=answer.height)
    # What the result says instead once the turn's pictures are withheld
    # (_RunConversation.withhold_pictures): that none was sent.
    not_sent = agent_text.message("view-picture.not-sent", width=answer.width, height=answer.height)
    loop_ctx[_SEEN] = (pictures.view_key(waiting.node_id, waiting.view), Picture(answer.png), taken, not_sent)
    return "ok", taken


def seen(loop_ctx: dict) -> Optional[tuple[str, Picture, str, str]]:
    """What the call just run saw, for the model to get with its result: the
    view it shows (``pictures.view_key``), the picture, what the result says
    of it, and what the result says instead when no picture goes with it, once;
    None when it saw none. A wait :func:`ask` opened that the call never took
    up stops here, so no answer is taken after."""
    plan = loop_ctx.pop(_PLAN, None)
    if plan is not None and plan.waiting is not None and loop_ctx.get("pictures") is not None:
        loop_ctx["pictures"].close(plan.waiting)
    return loop_ctx.pop(_SEEN, None)


def answer_of(read: Callable[[int], bytes], content_type: Optional[str], length: Optional[int]) -> Answer:
    """A tab's answer, read from its request's body by *read* (at most the
    bytes it is given), of type *content_type* and declared *length*: the
    PNG it drew, refused when it takes more than ``pictures.MAX_BYTES``
    (413, unread when its length says so), is no PNG (415), or its header
    gives more than ``pictures.MAX_SIDE`` pixels on a side (422), reading
    only its signature and header, never decoding it; or, as JSON, why it
    drew none (``{"declined": <one of pictures.DECLINES>}``, else 400)."""
    if length is not None and length > pictures.MAX_BYTES:
        raise AgentServiceError(f"a picture takes at most {pictures.MAX_BYTES} bytes", 413)
    body = _read_up_to(read, pictures.MAX_BYTES + 1)
    kind = (content_type or "").split(";", 1)[0].strip().lower()
    if kind == "application/json":
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            payload = None
        declined = payload.get("declined") if isinstance(payload, dict) else None
        if declined not in pictures.DECLINES:
            raise AgentServiceError(f"'declined' must be one of {sorted(pictures.DECLINES)}", 400)
        return Answer(declined=declined)
    if len(body) > pictures.MAX_BYTES:
        raise AgentServiceError(f"a picture takes at most {pictures.MAX_BYTES} bytes", 413)
    size = pictures.png_size(body[:pictures.PNG_HEAD_BYTES])
    if size is None:
        raise AgentServiceError("a picture must be a PNG", 415)
    width, height = size
    if not (0 < width <= pictures.MAX_SIDE and 0 < height <= pictures.MAX_SIDE):
        raise AgentServiceError(f"a picture is at most {pictures.MAX_SIDE} pixels on a side", 422)
    return Answer(png=body, width=width, height=height)


def _read_up_to(read: Callable[[int], bytes], limit: int) -> bytes:
    """What *read* gives until the body ends or *limit* bytes came, a read
    that gives fewer bytes than it was asked for read again."""
    chunks: list[bytes] = []
    total = 0
    while total < limit:
        chunk = read(limit - total)
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


def picture_kept(user_key: str, project_id: str, attachment_id: str, picture_id: str) -> tuple[bytes, str]:
    """The bytes and the media type of a picture a turn of *attachment_id*'s
    chat saw, the PNG a tab drew or the JPEG the server drew
    (``output_pictures``), for its asker alone, as the request names them
    (``in_the_room.asker``): 404 for a picture no longer kept, 403 for
    anyone else."""
    who = agents_room.asker()
    try:
        return picture_store.read_kept(user_key, project_id, picture_id, attachment_id=attachment_id,
                                       account=(who.asked_by or {}).get("account"), sign_in=who.sign_in)
    except picture_store.NotKept:
        raise AgentServiceError("no such picture is kept", 404) from None
    except picture_store.NotYours:
        raise AgentServiceError("only whoever asked for a picture sees it", 403) from None


#: The sweep's timer, once it is started (:func:`start_sweep`).
_sweep_timer: Optional[threading.Timer] = None
#: How often the sweep runs, in seconds.
SWEEP_EVERY_S = 24 * 3600


def start_sweep(app) -> None:
    """Remove the pictures past their days every :data:`SWEEP_EVERY_S`, the
    first time a minute after the backend starts (``picture_store.sweep``).
    Off under ``--testing``, whose tests call the sweep themselves."""
    from utk_curio.backend.config import _is_testing

    global _sweep_timer
    if _is_testing() or _sweep_timer is not None:
        return

    def _sweep():
        try:
            with app.app_context():
                picture_store.sweep()
        except Exception:  # noqa: BLE001 - the next sweep tries again
            app.logger.exception("could not sweep the agents' pictures")
        finally:
            _schedule(SWEEP_EVERY_S)

    def _schedule(seconds: float):
        global _sweep_timer
        _sweep_timer = threading.Timer(seconds, _sweep)
        _sweep_timer.daemon = True
        _sweep_timer.start()

    _schedule(60)
