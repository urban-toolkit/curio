"""Provider-neutral chat-completion port.

This is the one place raw LLM-provider SDKs are used, so LLM/provider behavior
stays out of the route/flow/node modules (the ``agents/`` ownership boundary in
the plan's module-encapsulation memo). Callers resolve a :class:`ProviderConfig`
(``provider_config.resolve_llm``: an LLM configuration, Curio's default, a
pick of one of this Curio's models, or the guest configuration) and hand it
to :func:`run_chat_turn`; they never
import ``openai`` / ``anthropic`` / ``google.genai`` directly.

A turn is typed (:class:`ChatTurn`), and a run loop takes one from
:func:`run_chat_turn` or :func:`stream_chat_turn`. :func:`run_chat_completion`
and :func:`stream_chat_completion` are their text-only forms.

**The system turn.** A message list is OpenAI-shaped (``[{"role",
"content"}]``). A system message built by ``contracts.system_message`` also
carries its ``slots`` (preamble, instruction, configuration, tool protocol,
runtime blocks), and each provider receives them its own way: Anthropic as one
text block per slot with the preamble marked cacheable, Gemini as a list of
system instructions, and an OpenAI-compatible server as the one joined system
message (some local chat templates reject several). A system message without
slots is sent as its text, as it always was.

**Usage.** ``inputTokens`` counts every input token, cached or not, on every
provider (Anthropic reports cache reads and writes apart from its input
count), and ``outputTokens`` every output token, the model's thinking among
them (Gemini reports its thoughts apart from its reply's tokens).
``cacheReadTokens`` and ``cacheWriteTokens`` are added when the provider
reports them. A reply Gemini withheld counts what its request spent too.

**The monitor.** Each request on this Curio's own endpoint
(``ProviderConfig.on_deployment``) reaches the monitor once, as it ends
(:func:`_counted`, ``monitor/llm_performance.py``): its time, from before it
was asked to its end; a stream's time to its first word or call; the input
and output tokens its provider reported; and whether it raised. A request asked again
after a cut reply counts each time it was asked, a stream its caller stopped
counts as it stood, not as failed, and the scripted provider's turn counts as
one request. A request the endpoint refused (400 or 422, or 413 for one that
carries a picture) is not counted: Curio asks again without what it refused
(room for thinking, native tools, a reply schema, a turn's pictures, or a
turn's older tool results when the request was too long for the model's
context window), and the request it asks again counts. A request on a key a
user set for their own is not counted.

**Native tools.** ``tools`` offers the model tools, each ``{name, description,
parameters}`` (``tools.native_tools``), and ``tool_choice`` is ``"auto"`` or
``"none"``. The turn then carries the calls the model made
(:class:`ToolCall`). The conversation stays one list with two more message
shapes: an assistant message may carry ``tool_calls`` (``[{id, name,
arguments}]``, and ``signature`` for a call that came with one), and a
``{"role": "tool", "tool_call_id", "name", "content", "is_error"}`` message
answers one call. Each provider receives them its own way: OpenAI's
``tool_calls`` and ``tool`` messages, Anthropic's ``tool_use`` and
``tool_result`` blocks, Gemini's function calls and responses. A Gemini call
keeps the thought signature of the part it came in (:class:`Signature`), and
goes back with it on its part, since Gemini 3 refuses a call without it; the
other providers ignore it. Gemini's schema has no open objects, so an object
whose keys a tool does not fix is offered as a JSON string and read back as
an object. An endpoint that answers a request
offering tools with a 400 or 422 raises :class:`NativeToolsRefused`, and the
run carries on with the fenced protocol, unless the request carries a picture
(below). Without ``tools`` a request is exactly what it was before tools
existed.

**A reply schema.** ``reply_schema`` (``{name, schema}``, from
``reply_schemas``) holds the reply to a JSON schema: OpenAI's strict
``json_schema`` ``response_format``, Anthropic's ``output_config.format``. The
schema arrives already in the provider's flavor. An endpoint that answers such a
request with a 400 or 422 raises :class:`ReplySchemaRefused`, and the caller asks
again without one.

**A picture.** A message may show the model pictures (:class:`Picture`), each
placed where its provider's API takes one. An endpoint that answers a request
that carries one with a 400, a 413 or a 422 raises :class:`PicturesRefused`,
whatever else the request carried, and even when its text says the request
was too long for the model's context window: the picture may be what it
refused, or what made the request too large. The caller asks again with a
line in place of each picture, so only a refusal of a request with no picture
says anything of its tools, its reply schema or its length.

**An OpenAI-compatible turn is always streamed.** A server answers a request
that is not streamed only once the model has written the whole reply, and a
proxy before the server may cut a request that has sent nothing back for a
while (nginx cuts one silent for 60 s by default). A reply that took longer to
write then never arrived, and the SDK asked again twice, so the model wrote it
three times before the call failed with "Connection error.". So
:func:`run_chat_turn` asks for the same stream :func:`stream_chat_turn` reads,
whose pieces keep the connection busy while the model writes, and puts the turn
together from it. A stream that ends with no finish reason was cut: the turn
raises :class:`ReplyCutShort` rather than pass a part of the reply off as all
of it, whether it was asked for whole or streamed.

**A server that stops sending.** A server may stop feeding a stream it has
begun and leave the connection open, and the SDK alone waits 600 s for each
read. So every read of an OpenAI-compatible request waits at most
:data:`FIRST_CHUNK_S`, which bounds the wait for the answer's first chunk while
the server reads a long prompt in; once a chunk has come, a stream that sends
nothing for :data:`STREAM_SILENCE_S` is ended (:class:`_Silence`). Either
raises :class:`ServerStoppedSending`, whose message says the model's server
stopped sending, and for how long. The SDK sends the request once:
:func:`_ask_for_stream` sends it again when the server turned it down (a
refused or dropped connection, a 429, a 5xx other than a 504), never after a
read waited out :data:`FIRST_CHUNK_S`, and nothing is sent again once the
answer has begun.

**Stop and the clock.** A run's calls are made under its bound
(:func:`bounded`): a chat turn's Stop and 15 minutes, its delegates' calls
among them, and a Solve round's Stop and time budget. Such a call ends once
its bound says so, within :data:`CALL_WATCH_S`, and raises
:class:`CallEnded`, whatever it waits for: its request is sent, and its
stream read, on a thread of its own while the caller waits and asks
(:func:`_abortable`, :func:`_pumped`), so a call that blocks until its whole
reply is written is not turned into a stream to be ended. The ended call's
connections are shut, so its server stops working on it, whether it began
to answer or not, as a model server drops a request only when its client
disconnects: its client hands the call each connection it opens, as it
opens it (:func:`_shut_at_its_end`), on an OpenAI-compatible server, on
Anthropic's API and on Gemini's, whole or streamed. Its clients are closed,
and nothing is sent again. A call that answered keeps its answer, and the
clients it was sent with are closed as it returns, as they are when it
raises.

**A Gemini request.** Each is asked through a client of its own
(:func:`_gemini_client`), made with the key of the configuration it runs on,
so no request goes out on another's key, as one could when the SDK kept one
client for the process. Each wait of a request is at most
:data:`GEMINI_WAIT_S`, which the SDK also sends Google's server as the
longest the request may take, and a listing's wait at most its caller's
limit, 20 s unless it names another, as the other providers' listings wait.
The SDK sends a request once: one Gemini's server turns down at once as busy
(a 503) is sent again after each wait of :data:`_RESEND_WAITS_S`
(:func:`_gemini_resent`), or as often as a listing's caller names, and
nothing is sent again once its reply has begun. A prompt Gemini blocked raises
:class:`ReplyWithheld`, and so does a turn Gemini stopped for another reason
than the reply's end or the output cap, a streamed one after its last piece. A
stream that ends with no finish reason raises :class:`ReplyCutShort` after its
last piece, as an OpenAI-compatible one does.

**A turn the server cut.** A turn carries its provider's stop reason
(``ChatTurn.stop_reason``), on both paths: :func:`stream_chat_turn` writes it,
once the stream has ended, into the ``finish`` dict its caller hands it, as
:func:`run_chat_turn` reads it into its turn. A run's turn asks for no output
limit of its own (only the four small requests below do), so its reply ends
where the model ends it, or where the model's server stops it at its own
limit: the model's longest reply, or the end of its context window. A reply
its server stopped says so by that reason: an OpenAI-compatible server's
``length``, Anthropic's ``max_tokens`` or ``model_context_window_exceeded``,
Gemini's ``MAX_TOKENS``; its text and calls are then only the start of the
reply (``ChatTurn.cut_at_output_cap``, and ``ChatTurn.cut_at_context_window``
for the end of the context window). This module only reports it; what the
reply then says is the run's (``turns/turn_loop.py``, ``delegation.py``). A
server that streams the model's thinking apart from its reply (an
OpenAI-compatible delta's ``reasoning_content`` or ``reasoning``, as vLLM's
reasoning parsers, Ollama and DeepSeek send it) never has it read as the
reply: the turn notes only that it came (``ChatTurn.thinking``), so a turn
stopped while its model still thought can say so.

**An Anthropic turn's limit.** Anthropic's API takes no request without a
``max_tokens``. A turn that asks for no limit is sent its model's own longest
reply, as Anthropic's Models API lists it (``models.retrieve``, its
``max_tokens``), per model and base URL (:func:`_anthropic_max_tokens`): a
listing that answered is kept for the process, one that failed is asked
again after 10 minutes, and until then, or for a model the listing gives no
number for, the turn gets :data:`ANTHROPIC_FALLBACK_MAX_TOKENS`. The SDK
sends so large a request only as a stream, so every such request is
streamed, and a whole turn is read from its stream's final message.
``ChatTurn.output_limit`` is that number: a run's turn carries no other.

**A model that thinks.** A model's thinking may count against a request's
output limit: vLLM counts gemma4's, Gemini 2.5 and later count their
thoughts, and Anthropic counts Claude's, which is on by default from Claude
5. Such a model can spend a small limit thinking before it writes a word of
its reply. Four requests still carry a small limit of their own: the
conversation's title (``turns/titles.py``), the pick of a message's skills
(``skill_picks.py``), the native-tools trial and /monitor's check of a model
(below). The title, the pick and the trial offer
``thinking_tokens``, the room a model that thinks gets on top of the limit.
An endpoint whose model was seen thinking is asked for ``max_output_tokens +
thinking_tokens`` from then on in this process (:func:`_room_for`). It is
seen thinking by its stream's thinking, by an Anthropic thinking block, or by
a reply a limit cut before it wrote anything, whose tokens went to output
that does not show, on any request, a run's turns among them. A reply the
limit cut before it wrote anything, asked without the room, is asked again
once with it: nothing of it reached the caller, which sees only the second,
and the tokens of both are counted. A model that never thinks is asked as
before. A request given the room that its server refuses (a 400 or a 422,
such as a context window the room does not fit in) is asked again without
it, and that endpoint gets no room again in this process; the turn says so
(``ChatTurn.thinking_room_refused``), and the refusal is never read as one of
the tools or the reply schema. ``ChatTurn.output_limit`` is the limit the
request that answered carried, the room included.

**An endpoint that is spared.** A turn can do without some of its requests,
such as the pick of its message's skills (``skill_picks.py``), which asks
:func:`spared` first. An endpoint, its API type, base URL and model as one key
asks it (:func:`_on_its_key`), is spared them for :data:`SPARED_S` in this
process, once its server answered any request there with a 429, as each of
them takes the place of one the turn needs: the one a request ended with
(:func:`_note_the_end`), or, of a call made under a bound, one its SDK or
Curio then waits out and asks again after (:func:`_heard_by`). So it is once
:data:`SPARED_AFTER` of them in a row got no answer (:func:`note_optional`),
as each had its turn wait for nothing. Another key's requests to the same
model go on.

**The model's context window.** A request too long for its model's context
window is refused by its server: an OpenAI-compatible server's 400 that names
the context length (OpenAI's ``context_length_exceeded``, the "maximum context
length" of vLLM's and DeepSeek's, the "available context size" of
llama.cpp's), Anthropic's "prompt is too long" (and, for a model older than
Claude Sonnet 4.5, input and ``max_tokens`` that "exceed context limit"), and
Gemini's 400 whose input token count exceeds the model's maximum. A turn and
a stream raise :class:`ContextWindowExceeded`
for it, before it could be read as a refusal of the tools or of the reply
schema; what the run does then is its own (``turns/turn_loop.py``).

**What a failed model call says.** On an endpoint a person configured it keeps
the words its server gave, without the keys. On one of this Curio's own
endpoints (``ProviderConfig.on_deployment``) it says one of Curio's own
sentences (``messages.md``), by how the request ended, its reason and its
HTTP status, which the failure keeps as codes from where it leaves this
module (:func:`_note_the_outcome`), and a failure no request made, a fault of
Curio's own code among them, names its class alone
(:func:`redacted_text`). The words a server of Curio's own endpoints gave go to
the backend's log, with the turn or the delegate they failed
(:func:`log_failure`), or where another failure takes their place
(:func:`_in_its_place`). Neither writes what a person's endpoint said.

**The native-tools trial.** :func:`probe_native_tools` asks an
OpenAI-compatible endpoint whether its model calls tools natively, as a turn
is asked: one request offering one tool, streamed through the same reading
of thinking, calls and finish reasons, with the room a model that thinks
gets. Only its sizes are its own: a cap of :data:`TRIAL_MAX_TOKENS`, a room
of :data:`TRIAL_THINKING_TOKENS`, and reads that wait at most
:data:`TRIAL_WAIT_S`, since it runs before the run's first call. A trial its
limit still cut before a call answers nothing about the tools, nor does one
its bound ended: a run's preparation asks it in the run's Stop and clock, a
turn's and a delegate's alike, which end it as they end a turn's call.

**/monitor's check of a model.** :func:`model_reply_outcome` asks one of this
Curio's own models for one short reply each hour, as a turn is asked, since
only a reply tells whether a model's server answers: a gateway lists the
models its settings name whether or not their servers answer. Its sizes are
its own: a cap of :data:`REPLY_CHECK_MAX_TOKENS` with no room for thinking,
reads that wait at most the check's limit, and no request sent again
(:func:`_ask_for_stream`'s *resend* off). It never counts on the monitor, and
what failed is read by its kind and status, never its text.

**Where a user's endpoint may be.** Every client of a provider's SDK is made
by :func:`_sdk`. An OpenAI-compatible configuration a user chose sends each
request to the server its base URL names, at any address, as this Curio's own
endpoints do; an Anthropic or Gemini one sends to its provider's own API
(:func:`_provider_base_url`).

The words the trial and the check send, the trial's tool's description among
them, are sections of the base entry's :data:`CHECKS_PAGE`, read through
``agent_text`` when they are sent, as every text a model reads is. The code
writes the trial's tool's name, :data:`_TRIAL_TOOL_NAME`, where its two
sections say ``{tool}``.

The dispatch below was extracted verbatim from ``app/api/routes.py::_call_llm``
(behavior-preserving) and is the seam a future LangChain adapter would sit behind.

User-facing overview: ``docs/AGENT-CATALOG.md``.
"""

from __future__ import annotations

import base64
import contextvars
import hashlib
import itertools
import json
import logging
import queue
import re
import secrets
import socket
import threading
import time
import traceback
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.common import service_checks, sink_keys
from utk_curio.backend.app.monitor import llm_performance as monitor_llm_performance
from utk_curio.common.redaction import map_texts

log = logging.getLogger(__name__)


class NativeToolsRefused(RuntimeError):
    """The endpoint refused a request that offered native tools (a 400 or a
    422). The message is what :func:`redacted_text` says of the refusal."""


class ReplySchemaRefused(RuntimeError):
    """The endpoint refused a request that carried a reply schema (a 400 or a
    422). The message is what :func:`redacted_text` says of the refusal."""


class PicturesRefused(RuntimeError):
    """The endpoint refused a request that carried a picture (a 400, a 413 or
    a 422), which says nothing of the tools it offered, its reply schema or
    its length (see the module docstring). The message is what
    :func:`redacted_text` says of the refusal."""


class ContextWindowExceeded(RuntimeError):
    """The endpoint refused a request too long for its model's context window
    (see the module docstring). The message is what :func:`redacted_text`
    says of the refusal."""


class ReplyCutShort(RuntimeError):
    """The endpoint's stream ended before the model finished its reply: no
    finish reason came. What arrived is only a part of the reply, so a caller
    that waits for the whole turn gets this instead, and a streamed turn
    raises it after its last piece."""


class ServerStoppedSending(RuntimeError):
    """The model's server stopped sending: an OpenAI-compatible request that
    got no chunk of its answer for :data:`FIRST_CHUNK_S`, or a stream that sent
    nothing for :data:`STREAM_SILENCE_S` once a chunk had come. The message
    says which, and for how long; :func:`says_server_stopped_sending` finds it
    in the error a run answered."""


class ReplyWithheld(RuntimeError):
    """Gemini withheld the model's reply: it blocked the prompt, or it
    stopped a turn for another reason than the reply's end or the output
    cap, such as ``SAFETY`` or ``RECITATION``. The message names the reason
    Gemini gave. A streamed turn Gemini stopped raises it after its last
    piece, as one cut short raises :class:`ReplyCutShort`: what came is only
    a part of the reply."""


class CallEnded(RuntimeError):
    """A model call its caller ended before the model answered
    (:func:`bounded`): Stop was pressed, or the time the call's work had ran
    out. Nothing the call received is the caller's, and its connection is
    closed. Its message is always ``call.ended``'s, a copy's too."""

    def __init__(self) -> None:
        super().__init__(agent_text.message("call.ended"))

    def __reduce__(self):
        return type(self), (), self.__dict__ or None


#: The stop reasons that say the model stopped at an output limit, the
#: request's or its server's own: an OpenAI-compatible server's ``length``,
#: Anthropic's ``max_tokens`` and Gemini's ``MAX_TOKENS`` (its finish reason's
#: name).
_OUTPUT_CAP_STOP_REASONS = frozenset({"length", "max_tokens", "MAX_TOKENS"})
#: Anthropic's stop reason for a reply that reached the end of the model's
#: context window, which no output limit stopped.
_CONTEXT_WINDOW_STOP_REASON = "model_context_window_exceeded"
#: The stop reasons of a reply its server cut: an output limit's, and the
#: end of the model's context window.
_CUT_STOP_REASONS = _OUTPUT_CAP_STOP_REASONS | {_CONTEXT_WINDOW_STOP_REASON}
#: What a server's refusal of a request too long for its model's context
#: window says (see the module docstring), each matched in its error's text:
#: OpenAI's code, the words of vLLM's and DeepSeek's and those of llama.cpp's,
#: Anthropic's two, and Gemini's.
_CONTEXT_WINDOW_WORDS = (
    "context_length_exceeded",
    "maximum context length",
    "exceeds the available context size",
    "prompt is too long",
    "exceed context limit",
    "exceeds the maximum number of tokens",
)

#: How long one read of an OpenAI-compatible request may wait: for the first
#: chunk of its answer, while the server reads a long prompt in, and, where no
#: silence can be watched, between two chunks. A proxy before the server cuts
#: sooner (nginx: 60 s of silence); a slow local server reading a long prompt
#: in may need minutes.
FIRST_CHUNK_S = 300.0
#: How long a stream may send nothing once a chunk has come. A healthy stream
#: sends a chunk every fraction of a second (a live vLLM stream at 47 tokens a
#: second was never silent for more than 1.1 s). A server that holds a reply
#: back while the model writes it, as a tool parser may hold a call, is
#: silent for as long as the model writes, and a turn's request carries no
#: output limit to bound that: a call of 5,600 tokens at that pace takes this
#: long, and a longer one held back ends as a server that stopped sending.
STREAM_SILENCE_S = 120.0
#: How often a call made under a bound (:func:`bounded`) asks whether it must
#: end, while it waits for its server: the longest it goes on past Stop or
#: its clock.
CALL_WATCH_S = 0.25
#: How long connecting may take: the SDK's own limit.
_CONNECT_S = 5.0
#: The waits before each new try of a request its server turned down at once
#: (:func:`_ask_for_stream`): the SDK's own first two.
_RESEND_WAITS_S = (0.5, 1.0)
#: The longest wait a server's ``retry-after`` may ask for: the SDK's own.
_RETRY_AFTER_MAX_S = 60.0
#: How long each wait of a Gemini request may be: the deadline the old SDK
#: (google-generativeai) gave each request, and the limit Anthropic's SDK
#: gives each of its own. Gemini's SDK has none of its own.
GEMINI_WAIT_S = 600.0
#: Where a Gemini request goes when no section of ``--llm-endpoint-file``
#: names another place (:func:`_provider_base_url`): the Gemini API's own
#: address, in the version of its API the old SDK asked, named so no setting
#: of the SDK's environment moves it.
_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/"
_GEMINI_API_VERSION = "v1beta"
#: Where an Anthropic request goes when no section of the endpoint file
#: names another place: the address Anthropic's SDK sends to by default,
#: named so no setting of the SDK's environment (``ANTHROPIC_BASE_URL``)
#: moves it.
_ANTHROPIC_BASE_URL = "https://api.anthropic.com/"
#: The ``max_tokens`` of an Anthropic turn whose model the Models API gives
#: no number for, or that could not be asked (:func:`_anthropic_max_tokens`):
#: 64,000, Claude Haiku 4.5's longest reply.
ANTHROPIC_FALLBACK_MAX_TOKENS = 64_000
#: How long the Models API's answer for a model may take, once per model.
_ANTHROPIC_LISTING_S = 20.0
#: How long a listing that failed stands before the model is asked again:
#: until then its turns carry :data:`ANTHROPIC_FALLBACK_MAX_TOKENS`.
_ANTHROPIC_LOOKUP_RETRY_S = 600.0
#: Each Anthropic model's longest reply, by ``(model, base URL)``, as the
#: Models API listed it, or :data:`ANTHROPIC_FALLBACK_MAX_TOKENS` when its
#: listing gave no number: read once in this process.
_anthropic_maxima: dict[tuple[str, str], int] = {}
#: When the listing of each model whose listing failed failed, by
#: ``(model, base URL)``, on :func:`_lookup_clock`.
_anthropic_failed_at: dict[tuple[str, str], float] = {}
_anthropic_maxima_lock = threading.Lock()
#: How long an endpoint is asked for nothing a turn can do without (see the
#: module docstring), and how many such requests in a row get no answer
#: before it is.
SPARED_S = 600.0
SPARED_AFTER = 2
#: Since when each such endpoint is spared, on :func:`_lookup_clock`, and how
#: many such requests in a row each left with no answer, by
#: :func:`_on_its_key`.
_spared_at: dict[tuple[str, str, str, str], float] = {}
_missed: dict[tuple[str, str, str, str], int] = {}
_spared_lock = threading.Lock()
#: What a key's hash is salted with there, new at each start.
_KEY_SALT = secrets.token_bytes(16)


def _lookup_clock() -> float:
    """The clock a failed listing's wait (:data:`_ANTHROPIC_LOOKUP_RETRY_S`)
    and an endpoint's being spared (:data:`SPARED_S`) run on:
    ``time.monotonic``, which a test moves on through this name."""
    return time.monotonic()
#: The finish reasons a whole Gemini turn is taken with, by their names: none
#: given, the reply's end, and the output cap. The old SDK raised on any other.
_GEMINI_WHOLE_REASONS = frozenset({"", "FINISH_REASON_UNSPECIFIED", "STOP", "MAX_TOKENS"})

#: The endpoints whose model was seen thinking in this process, and those
#: whose server refused a request given room for it, each as
#: ``(api_type, base_url, model)`` (see the module docstring).
_thinking_endpoints: set[tuple[str, str, str]] = set()
_room_refused: set[tuple[str, str, str]] = set()
_thinking_lock = threading.Lock()

#: The clock the monitor times each request by (:func:`_counted`), apart from
#: the one the reads' waits run on.
_clock = time.monotonic


@dataclass(frozen=True)
class ProviderConfig:
    """Resolved, provider-neutral connection config for one chat completion.

    ``api_type`` selects the backend: ``"anthropic"``, ``"gemini"``, or
    ``"openai_compatible"`` (the default, used by OpenAI, Ollama, vLLM, a
    LiteLLM gateway, etc.). ``base_url`` is the openai-compatible backend's
    endpoint. An Anthropic or Gemini request, a turn, /monitor's check of a
    model and a listing of the models alike, goes to it only on a section of
    ``--llm-endpoint-file`` (``on_deployment``), else to the provider's own
    API (:func:`_provider_base_url`): a user's configuration of either
    takes none (``llm_configs``), and API Settings' listing of their models,
    which holds what a person typed, asks the provider's own API too.

    The rest say where the config came from (``provider_config.resolve_llm``):
    the LLM configuration's id and label, and ``source`` (``default``,
    ``deployment`` or ``guest``). ``on_deployment`` is True when it runs on
    this Curio's own endpoint, whose host never leaves the server. The key and
    the URL are left out of the repr, so a logged config never shows them.
    """

    api_key: str = field(repr=False)
    api_type: str
    base_url: str = field(repr=False)
    model: str
    config_id: str | None = None
    label: str = ""
    source: str = ""
    on_deployment: bool = False


#: A picture's bytes as a request holds them, which a server that repeats the
#: request puts in its error: base64, in either of its alphabets, that starts
#: as a PNG's (``iVBOR...``) or a JPEG's (``/9j/...``) does.
_PICTURE_AS_TEXT = re.compile(r"(?:iVBORw0KGgo|[/_]9j[/_])[A-Za-z0-9+/_-]*=*")


def redacted_text(text: object, config: ProviderConfig | None) -> str:
    """What *text*, a failure or its words, says to whoever reads it: the
    one path of a failed model call's words to a chat, a card, a transcript
    and another model, which a tool's, a job's or a node run's failure does
    not take. On one of this Curio's own endpoints
    (``ProviderConfig.on_deployment``) a failure of a class Curio did not
    define says one of Curio's own sentences and nothing of its text
    (:func:`_in_curios_words`). Any other text, a failure of an endpoint a
    person configured among them, keeps its words, as
    :func:`without_secrets` leaves them."""
    if getattr(config, "on_deployment", False) and isinstance(text, BaseException) and not _is_curios(text):
        return _in_curios_words(text)
    return without_secrets(text, config)


def without_secrets(text: object, config: ProviderConfig | None) -> str:
    """Provider error text without the call's own key, without any of this
    Curio's own endpoints (their keys, their URLs, their hosts and ports, or
    their hosts), and without the bytes of a picture (:data:`_PICTURE_AS_TEXT`)."""
    from utk_curio.backend import config as settings
    from utk_curio.common.llm_endpoint import redact_endpoints
    from utk_curio.common.redaction import REDACTED_TEMPLATE, redact

    endpoints = tuple(settings.DEFAULT_LLM_ENDPOINTS or ())
    message = str(text)
    keys = {"llm-api-key": config.api_key if config is not None else ""}
    for number, endpoint in enumerate(endpoints, start=1):
        keys[f"llm-deployment-key-{number}"] = endpoint.api_key
    message = redact(message, {name: value for name, value in keys.items() if value}) or message
    message = _PICTURE_AS_TEXT.sub(REDACTED_TEMPLATE.format(name="picture"), message)
    return redact_endpoints(message, (endpoint.base_url for endpoint in endpoints))


#: What the name of a module of Curio's begins with.
_CURIOS = "utk_curio."
#: The attribute on which a failure a model call raised keeps how the call
#: ended (:func:`_note_the_outcome`).
_OUTCOME = "curio_call_outcome"
#: Why a call its server refused as too long for its model ended, beside the
#: reasons of ``service_checks``.
_TOO_LONG = "too_long"
#: The most characters of a server's words one entry of the log holds: a
#: server may answer with a whole page.
_LOGGED_CHARS = 4000


def _is_curios(failure: BaseException) -> bool:
    """Whether Curio defines the class of *failure*, whose words are then
    Curio's own."""
    return type(failure).__module__.startswith(_CURIOS)


def _note_the_outcome(exc: BaseException) -> None:
    """Keep on *exc*, what a request to a model's server raised, how the
    request ended: a ``service_checks.Outcome``, a reason and an HTTP status
    and no word of *exc*, read as /monitor's check reads one
    (:func:`_reply_outcome`), or :data:`_TOO_LONG`. Read before a key's scrub
    takes off the errors *exc* was raised from (:func:`_without_keys`). One
    Curio's own code raised (:func:`_raised_by_curio`) says nothing of the
    server and keeps none, nor does one that takes no attribute: either is
    told as a failure no request made."""
    if _raised_by_curio(exc):
        return
    outcome = service_checks.query_issue(_TOO_LONG) if _too_long(exc) else _reply_outcome(exc)
    try:
        setattr(exc, _OUTCOME, outcome)
    except Exception:  # a failure that takes no attribute is told as one no request made
        return


def _raised_by_curio(exc: BaseException) -> bool:
    """Whether a line of Curio's own code raised *exc*, not one of an SDK, of
    the HTTP library or of Python's own library it called."""
    raised_at = None
    for raised_at, _line in traceback.walk_tb(exc.__traceback__):
        pass
    return raised_at is not None and str(raised_at.f_globals.get("__name__")).startswith(_CURIOS)


def _in_curios_words(failure: BaseException) -> str:
    """The sentence of ``messages.md`` that says how *failure* ended a
    request to a model's server, by the outcome it keeps
    (:func:`_note_the_outcome`), or, for a failure no request made, that
    Curio could not finish, naming the failure's class."""
    outcome = getattr(failure, _OUTCOME, None)
    if outcome is None:
        return agent_text.message("turn.not-finished", kind=type(failure).__name__)
    if outcome.reason == service_checks.NO_ANSWER:
        return agent_text.message("turn.server-unreachable")
    if outcome.reason == service_checks.TIMED_OUT:
        return agent_text.message("turn.server-too-slow")
    if outcome.reason == _TOO_LONG:
        return agent_text.message("turn.too-long-for-the-model")
    if outcome.http_status == 429:
        return agent_text.message("turn.server-busy")
    if outcome.http_status is not None and outcome.http_status >= 500:
        return agent_text.message("turn.server-failed", status=outcome.http_status)
    if outcome.http_status is not None:
        return agent_text.message("turn.server-refused", status=outcome.http_status)
    return agent_text.message("turn.answer-unreadable")


def _note_the_end(exc: BaseException, config: ProviderConfig) -> None:
    """Note how a request on *config* that raised *exc* ended: on *exc*
    (:func:`_note_the_outcome`), and, when its server gets too many requests,
    of the endpoint, which is spared from now on (:func:`spare`)."""
    _note_the_outcome(exc)
    if is_too_many_requests(exc):
        spare(config)


def _redacted(exc: BaseException, config: ProviderConfig) -> str:
    """*exc*, what a request to a model's server raised, as
    :func:`redacted_text` tells it, once how it ended is noted."""
    _note_the_end(exc, config)
    return redacted_text(exc, config)


def _in_its_place(exc: BaseException, config: ProviderConfig) -> str:
    """The words of *exc* for what goes on in its place, another failure or
    a trial's answer (:func:`_redacted`). On one of this Curio's own
    endpoints the words its server gave go no further, so the backend's log
    gets them here."""
    if getattr(config, "on_deployment", False):
        log.warning("the model %s refused a request: %s", config.model, _as_logged(exc, config))
    return _redacted(exc, config)


def _as_logged(failure: BaseException, config: ProviderConfig | None) -> str:
    """The class and the words of *failure* for the backend's log, the words
    without the keys and the endpoints :func:`without_secrets` takes out, then
    cut to :data:`_LOGGED_CHARS`."""
    return f"{type(failure).__name__}: {without_secrets(failure, config)[:_LOGGED_CHARS]}"


def log_failure(what: str, failure: BaseException, config: ProviderConfig | None) -> None:
    """Write *failure*, which ended *what*, a turn, a delegate's run or a
    Solve's work on a node, on *config*, one of this Curio's own endpoints
    (``ProviderConfig.on_deployment``), to the backend's log, for whoever
    runs this Curio, who finds there what :func:`redacted_text` leaves
    unsaid: its class and its words (:func:`_as_logged`), or, for a fault no
    request to the model's server made and no class of Curio's tells, its
    traceback. /monitor shows no line of that log. Of an endpoint a person
    configured nothing is written: its server's words may name its host, and
    the person reads them where the failure is told. A call Stop or the clock
    ended (:class:`CallEnded`) is no failure, and is not written either."""
    if not getattr(config, "on_deployment", False) or isinstance(failure, CallEnded):
        return
    if _is_curios(failure) or getattr(failure, _OUTCOME, None) is not None:
        told = _as_logged(failure, config)
    else:
        told = without_secrets("".join(traceback.format_exception(failure)), config)
    log.error("%s failed: %s", what, told)


def _call_keys(config: ProviderConfig):
    """The scrubber of every key a model may not read, nor a call's failure
    hold: the call's own key, this Curio's own and every key of the scope's
    (``sink_keys``), each member's of the dataflow a turn works on."""
    api_key = getattr(config, "api_key", None)
    return sink_keys.keys(also={"llm-api-key": api_key} if isinstance(api_key, str) and api_key else None)


#: The attribute on which a failure a call that sent keys raised keeps the
#: kinds of the errors it was raised from (:func:`cause_kinds`).
_CAUSE_KINDS = "curio_cause_kinds"


def _without_keys(exc: Exception, keys) -> Exception:
    """*exc*, what a call that sent *keys* raised, holding none of them
    (``sink_keys.failure_without``), which takes off the errors it was raised
    from, words and all, and keeping their kinds alone (:func:`cause_kinds`),
    read before."""
    kinds = []
    seen = {id(exc)}
    cause = exc.__cause__
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        kinds.append(tuple((klass.__module__, klass.__name__) for klass in type(cause).__mro__))
        cause = cause.__cause__
    failure = sink_keys.failure_without(exc, keys)
    try:
        setattr(failure, _CAUSE_KINDS, tuple(kinds))
    except Exception:  # a failure that takes no attribute keeps no kinds: read as raised from none
        pass
    return failure


def cause_kinds(failure: BaseException | None) -> tuple[tuple[tuple[str, str], ...], ...]:
    """The kinds of the errors *failure*, what a model call that sent a key
    raised, was raised from, the nearest first, though the key's scrub took
    those errors off it: each the module and the name of its class and of
    each of the class's bases, nearest first, so a class is told apart from
    another module's of the same name, and nothing of its words. Empty for
    any other failure, whose errors it was raised from are still on it
    (``__cause__``)."""
    kinds = getattr(failure, _CAUSE_KINDS, ())
    return kinds if isinstance(kinds, tuple) else ()


#: The longest texts of models' requests kept scrubbed, by the scrubber and
#: the text, so a conversation's earlier messages are scrubbed once: the
#: shortest are scrubbed again, and :data:`_READ_CHARS` bounds the rest.
_READ_MEMO_FROM = 256
_READ_CHARS = 32 * 1024 * 1024
_read_texts: "OrderedDict[tuple, str]" = OrderedDict()
_read_chars = 0
_read_lock = threading.Lock()


def _as_read(messages: list, keys) -> list:
    """*messages* as the model reads them: each text they hold without any
    of *keys*, a line at a time (``redaction.Scrubber``), each long one
    scrubbed once while it is kept (:data:`_READ_CHARS`)."""
    if not keys:
        return messages

    def scrubbed(text: str) -> str:
        global _read_chars
        if len(text) < _READ_MEMO_FROM:
            return keys.text(text)
        held_at = (keys, text)
        with _read_lock:
            held = _read_texts.get(held_at)
            if held is not None:
                _read_texts.move_to_end(held_at)
                return held
        held = keys.text(text)
        with _read_lock:
            if held_at not in _read_texts:
                _read_texts[held_at] = held
                _read_chars += len(text)
            while _read_chars > _READ_CHARS and _read_texts:
                # The oldest kept: its (keys, text) and what the text was read as.
                gone = _read_texts.popitem(last=False)[0][1]
                _read_chars -= len(gone)
        return held

    return map_texts(messages, scrubbed)


@dataclass(frozen=True)
class Signature:
    """What a provider asks to get back with a call, as it came: the thought
    signature Gemini put on the part a call came in, which Gemini 3 refuses a
    call sent back without. No text the model reads, so the scrubber of a
    request's texts (:func:`_as_read`) leaves it as it is, and a provider
    that takes none ignores it."""

    data: bytes = field(repr=False)


@dataclass(frozen=True)
class Picture:
    """A picture a message shows the model: a PNG's bytes, as a tab of the
    asker's drew them (``view.picture``), a JPEG's, as the server drew
    them (``node.output.picture``), or either's, as a skill holds them
    (``skill.read``), of *media_type*. A message holds its pictures as its
    ``pictures``, and each provider places them as it takes one
    (:func:`_anthropic_messages`, :func:`_gemini_contents`,
    :func:`_openai_messages`). No text the model reads, so the scrubber of a
    request's texts (:func:`_as_read`) leaves it as it is: no saved key is
    scrubbed from a picture."""

    data: bytes = field(repr=False)
    media_type: str = "image/png"

    def encoded(self) -> str:
        """The bytes in base64, as a request writes them."""
        return base64.b64encode(self.data).decode("ascii")

    def data_url(self) -> str:
        """The picture as a ``data:`` URL, as an OpenAI-compatible server
        takes one."""
        return f"data:{self.media_type};base64,{self.encoded()}"


def _pictures_of(message: dict) -> list:
    """The pictures *message* shows (:class:`Picture`), in their order."""
    return [picture for picture in message.get("pictures") or () if isinstance(picture, Picture)]


#: The statuses of an endpoint's refusal of a request that carries a picture
#: (:class:`PicturesRefused`): a 400 or a 422, as for anything else a request
#: carries, and a 413, a request too large for the endpoint or a proxy before it.
_PICTURE_REFUSALS = (400, 413, 422)


def _carries_pictures(messages: list) -> bool:
    """Whether a message of *messages* shows a picture (:class:`Picture`)."""
    return any(_pictures_of(message) for message in messages if isinstance(message, dict))


@dataclass(frozen=True)
class ToolCall:
    """A tool the model asked for natively: the provider's call id, the tool's
    name and its arguments. Never persisted: a session keeps role and text, so
    an agent can move to another LLM mid-conversation."""

    id: str
    name: str
    arguments: dict = field(default_factory=dict)
    #: Why the arguments could not be read (not JSON, not an object), or "".
    error: str = ""
    #: The :class:`Signature` the call goes back to its provider with, or
    #: None: every call but a Gemini call whose part carried one.
    signature: Signature | None = field(default=None, repr=False, compare=False)


def _call_from_json(call_id: str, name: str, raw: str) -> ToolCall:
    """A call whose arguments arrived as JSON text (OpenAI's form)."""
    if not (raw or "").strip():
        return ToolCall(call_id, name, {})
    try:
        arguments = json.loads(raw)
    except ValueError as exc:
        return ToolCall(call_id, name, {}, error=agent_text.message("request.call-arguments-not-json", exc=exc))
    if not isinstance(arguments, dict):
        return ToolCall(call_id, name, {}, error=agent_text.message("request.call-arguments-not-json-object"))
    return ToolCall(call_id, name, arguments)


def _call_id() -> str:
    """An id for a call whose provider names none (Gemini)."""
    return f"call-{uuid.uuid4().hex[:12]}"


@dataclass(frozen=True)
class ChatTurn:
    """One model turn: its text, the native tool calls it made (none while no
    tools are offered), the provider's stop reason, and whether the endpoint
    sent the model's thinking apart from its reply (``thinking``; the text
    never holds it). ``output_limit`` is the output limit the request that
    answered carried: a small request's, the room for thinking included, or
    an Anthropic turn's model's longest reply; None when it carried none, as
    a run's turn on any other provider does, or for a turn no provider made.
    ``thinking_room_refused`` says the server refused that room, so the turn
    was asked without it (see the module docstring). Those two say how the
    turn was asked, not what it holds, so two turns that hold the same are
    equal whatever they say."""

    text: str
    tool_calls: tuple = ()
    stop_reason: str = ""
    thinking: bool = False
    output_limit: int | None = field(default=None, compare=False)
    thinking_room_refused: bool = field(default=False, compare=False)

    @property
    def cut_at_output_cap(self) -> bool:
        """Whether the model's server cut its reply: at an output limit, the
        request's or its own, or at the end of its context window. Its text
        and calls are then only the start of its reply. A turn with no stop
        reason, such as a scripted one, is whole."""
        return self.stop_reason in _CUT_STOP_REASONS

    @property
    def cut_at(self) -> int | None:
        """The output limit a cut turn's reply stopped at, when its request
        carried one and that limit stopped it; None when the server's own
        limit did, which no request named."""
        if self.stop_reason in _OUTPUT_CAP_STOP_REASONS and self.output_limit:
            return self.output_limit
        return None

    @property
    def cut_at_context_window(self) -> bool:
        """Whether a cut turn's reply stopped at the end of the model's
        context window (Anthropic's ``model_context_window_exceeded``), not
        at an output limit."""
        return self.stop_reason == _CONTEXT_WINDOW_STOP_REASON

    @classmethod
    def of(cls, value) -> "ChatTurn":
        """*value* as a turn. A bare string is a text-only turn: what a
        fenced-protocol reply is, and what a scripted test fake returns."""
        if isinstance(value, ChatTurn):
            return value
        return cls(text="" if value is None else str(value))


def _capture_usage(usage_out: dict | None, input_tokens, output_tokens, *,
                   cache_read=None, cache_write=None) -> None:
    """Record Actual token usage into the caller's sink (memo dev/37).

    Best-effort: only populated when the provider reports both counts; the sink
    stays empty otherwise. Never estimated (memo dev/11's labeling rule). The
    cache counts are added when reported."""
    if usage_out is None:
        return
    if isinstance(input_tokens, int) and isinstance(output_tokens, int):
        usage_out["inputTokens"] = input_tokens
        usage_out["outputTokens"] = output_tokens
        if isinstance(cache_read, int):
            usage_out["cacheReadTokens"] = cache_read
        if isinstance(cache_write, int):
            usage_out["cacheWriteTokens"] = cache_write


def _anthropic_usage(usage_out: dict | None, usage) -> None:
    """Anthropic's ``input_tokens`` leaves out cache reads and writes; the
    record's ``inputTokens`` is every input token, as for the others."""
    if usage is None:
        return
    base = getattr(usage, "input_tokens", None)
    read = getattr(usage, "cache_read_input_tokens", None)
    write = getattr(usage, "cache_creation_input_tokens", None)
    total = base
    if isinstance(base, int):
        total = base + sum(n for n in (read, write) if isinstance(n, int))
    _capture_usage(usage_out, total, getattr(usage, "output_tokens", None),
                   cache_read=read, cache_write=write)


def _openai_usage(usage_out: dict | None, usage) -> None:
    """``prompt_tokens`` already counts cached input; the cached part is in
    ``prompt_tokens_details.cached_tokens`` when the server says."""
    if usage is None:
        return
    details = getattr(usage, "prompt_tokens_details", None)
    _capture_usage(
        usage_out, getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None),
        cache_read=getattr(details, "cached_tokens", None) if details is not None else None,
    )


def _gemini_usage(usage_out: dict | None, meta) -> None:
    """Gemini's output is its reply's tokens and its thoughts', which Gemini
    2.5 and later write by default and bill as output. Its API leaves a
    count of 0 out, so beside the prompt's count a count left out is 0: a
    reply the cap cut while the model still thought names its thoughts
    alone, and a prompt Gemini blocked names neither."""
    if meta is None:
        return
    prompt = getattr(meta, "prompt_token_count", None)
    output = None
    if isinstance(prompt, int):
        output = sum(
            count for count in (getattr(meta, "candidates_token_count", None),
                                getattr(meta, "thoughts_token_count", None))
            if isinstance(count, int)
        )
    _capture_usage(usage_out, prompt, output, cache_read=getattr(meta, "cached_content_token_count", None))


def _has_slots(messages: list) -> bool:
    return any(m.get("role") == "system" and m.get("slots") for m in messages)


def _system_parts(messages: list) -> list[tuple[str, str]]:
    """``(kind, text)`` for the system turn: a system message's slots when it
    carries them, else its text as one part with no kind."""
    parts: list[tuple[str, str]] = []
    for m in messages:
        if m.get("role") != "system":
            continue
        slots = m.get("slots")
        if slots:
            parts.extend(
                (str(slot.get("kind") or ""), str(slot.get("text") or ""))
                for slot in slots if slot.get("text")
            )
        elif m.get("content"):
            parts.append(("", m["content"]))
    return parts


#: The slots a system turn opens with that an agent's runs share
#: (``contracts.compose_system``): the end of the last is the first place
#: Anthropic caches the turn up to.
_SHARED_SLOTS = ("preamble", "skill-catalog")
#: The slot of the skills a run is handed: the end of it is the second place.
_SKILLS_SLOT = "skills"


def _cache_breakpoints(kinds: list[str]) -> list[int]:
    """Which of the system turn's blocks, by their slots' *kinds*, end a part
    Anthropic caches: the last of the slots an agent's runs share, the
    longest part every run of the agent repeats, and the skills a run is
    handed, which every run on the same kind of node repeats."""
    shared = [at for at, kind in enumerate(kinds) if kind in _SHARED_SLOTS]
    handed = [at for at, kind in enumerate(kinds) if kind == _SKILLS_SLOT]
    return sorted({*shared[-1:], *handed[-1:]})


def _provider_base_url(config: ProviderConfig) -> str:
    """Where every Anthropic or Gemini request on *config* goes: a turn,
    whole or streamed, /monitor's check of a model, and a listing of the
    models. On a section of ``--llm-endpoint-file`` (``config.on_deployment``)
    that names a ``base_url``, that URL, ending in one slash, so each SDK
    keeps its path when it adds its own (``v1/messages``, ``v1beta/models``);
    on any other configuration, a user's own and the one API Settings lists
    models with among them, the provider's own API
    (:data:`_ANTHROPIC_BASE_URL`, :data:`_GEMINI_BASE_URL`), whatever URL it
    holds."""
    named = (config.base_url or "").strip() if config.on_deployment else ""
    if named:
        return named.rstrip("/") + "/"
    return _ANTHROPIC_BASE_URL if (config.api_type or "").strip() == "anthropic" else _GEMINI_BASE_URL


def _sdk(kind: str, config: ProviderConfig, **settings):
    """A client of a provider's SDK: ``"openai"`` (an OpenAI-compatible
    endpoint), ``"anthropic"`` or ``"gemini"``, made with *settings* for
    requests on *config*. The one place in Curio such a client is made, for a
    turn, whole or streamed, the native-tools trial, a listing of the models
    and /monitor's check of a model alike.

    A client made for a call under a bound is closed when the call ends
    (:meth:`_Call.closes`), so neither its SDK nor Curio sends the request
    again, or as the call returns (:meth:`_Call.returned`), and sends through
    an HTTP client that hands the call each connection it opens, as it opens
    it (:func:`_shut_at_its_end`): the call's end shuts it, whether its
    server began to answer or not. It also reads the status of each answer
    (:func:`_heard_by`). That client is its SDK's
    ``DefaultHttpxClient``, or for Gemini an httpx2 client of its own, with
    no wait of its own, as the SDK names each request's, in its
    ``HttpOptions``, whose other options, the timeout among them, are kept;
    either is closed with the call, as its SDK's client is. A client made
    outside a bound is made with *settings* as they are."""
    call = _current_call()
    hooks = {"request": [_shut_at_its_end], "response": [_heard_by(config)]} if call is not None else None
    if kind == "gemini":
        from google import genai

        if hooks is not None:
            import httpx2

            http_client = httpx2.Client(timeout=None)
            http_client.event_hooks = hooks
            call.closes(http_client.close)
            settings["http_options"] = settings["http_options"].model_copy(update={"httpx_client": http_client})
        client = genai.Client(**settings)
    elif kind == "anthropic":
        import anthropic

        if hooks is not None:
            settings["http_client"] = anthropic.DefaultHttpxClient(event_hooks=hooks)
            call.closes(getattr(settings["http_client"], "close", None))
        client = anthropic.Anthropic(**settings)
    else:
        import openai

        if hooks is not None:
            settings["http_client"] = openai.DefaultHttpxClient(event_hooks=hooks)
            call.closes(getattr(settings["http_client"], "close", None))
        client = openai.OpenAI(**settings)
    if call is not None:
        call.closes(getattr(client, "close", None))
    return client


def _anthropic_client(config: ProviderConfig, **settings):
    """A client of Anthropic's SDK on *config*'s key, made with *settings*
    (a limit, retries), for each request on Anthropic: a turn, whole or
    streamed, with the lookup of its model's longest reply on a copy of the
    turn's client (:func:`_anthropic_max_tokens`), /monitor's check of a
    model and a listing of the models, each sent to
    :func:`_provider_base_url`."""
    return _sdk("anthropic", config, api_key=config.api_key, base_url=_provider_base_url(config), **settings)


def _anthropic_max_tokens(config: ProviderConfig, client) -> int:
    """The ``max_tokens`` of an Anthropic turn on *config* that asks for no
    limit: its model's longest reply, as Anthropic's Models API lists it
    (``models.retrieve``, its ``max_tokens``), per model and base URL. It is
    asked on the turn's own *client*, so on its key, its base URL and its
    HTTP client, with no retry and within :data:`_ANTHROPIC_LISTING_S`.
    A listing that answered is kept for the process, and a model it gives no
    number for gets :data:`ANTHROPIC_FALLBACK_MAX_TOKENS`. A listing that
    fails gets the fallback too, and its model is asked again once
    :data:`_ANTHROPIC_LOOKUP_RETRY_S` have passed: whatever the listing
    raises stays here, so the turn is asked all the same."""
    key = (config.model, _provider_base_url(config))
    with _anthropic_maxima_lock:
        known = _anthropic_maxima.get(key)
        failed_at = _anthropic_failed_at.get(key)
    if known is not None:
        return known
    if failed_at is not None and _lookup_clock() - failed_at < _ANTHROPIC_LOOKUP_RETRY_S:
        return ANTHROPIC_FALLBACK_MAX_TOKENS
    try:
        listed = getattr(
            client.with_options(timeout=_ANTHROPIC_LISTING_S, max_retries=0).models.retrieve(config.model),
            "max_tokens", None,
        )
    except Exception:  # noqa: BLE001 - a listing that fails gives the fallback
        with _anthropic_maxima_lock:
            _anthropic_failed_at[key] = _lookup_clock()
        return ANTHROPIC_FALLBACK_MAX_TOKENS
    if not isinstance(listed, int) or isinstance(listed, bool) or listed <= 0:
        listed = ANTHROPIC_FALLBACK_MAX_TOKENS
    with _anthropic_maxima_lock:
        _anthropic_failed_at.pop(key, None)
        return _anthropic_maxima.setdefault(key, listed)


def _anthropic_system(messages: list, not_given):
    """Anthropic's ``system``: a text block per slot, with a cache breakpoint
    after the slots an agent's runs share and a second after the skills a run
    is handed (:func:`_cache_breakpoints`); without slots, the joined text as
    before."""
    parts = _system_parts(messages)
    if not parts:
        return not_given
    if not _has_slots(messages):
        return "\n".join(text for _, text in parts)
    blocks = [{"type": "text", "text": text} for _, text in parts]
    for at in _cache_breakpoints([kind for kind, _ in parts]):
        blocks[at]["cache_control"] = {"type": "ephemeral"}
    return blocks


def _gemini_system(messages: list):
    """Gemini's ``system_instruction``: a list of the slots' texts, or the
    joined text of a system turn without slots."""
    parts = _system_parts(messages)
    if not parts:
        return None
    if not _has_slots(messages):
        return "\n".join(text for _, text in parts)
    return [text for _, text in parts]


def _without_slots(message: dict) -> dict:
    """*message* without what only Curio reads of it: a system turn's slots,
    and the pictures a message shows, which each provider places in its own
    shape (:class:`Picture`)."""
    return {k: v for k, v in message.items() if k not in ("slots", "pictures")}


def _openai_picture(picture: Picture) -> dict:
    return {"type": "image_url", "image_url": {"url": picture.data_url()}}


def _openai_pictures_message(pictures: list) -> dict:
    """The user message that shows an OpenAI-compatible server the pictures
    of one round's tool messages, sent right after them: a tool message there
    holds text alone."""
    return {"role": "user", "content": [
        {"type": "text", "text": agent_text.message("view-picture.after-the-results")},
        *(_openai_picture(picture) for picture in pictures),
    ]}


def _openai_message(m: dict) -> dict:
    if m.get("role") == "tool":
        # No error flag in OpenAI's shape: the content says the status.
        return {"role": "tool", "tool_call_id": m.get("tool_call_id") or "", "content": m.get("content") or ""}
    if m.get("role") == "assistant" and m.get("tool_calls"):
        return {
            "role": "assistant",
            # Empty rather than null: some local chat templates concatenate it.
            "content": m.get("content") or "",
            "tool_calls": [
                {
                    "id": call["id"],
                    "type": "function",
                    "function": {"name": call["name"], "arguments": json.dumps(call.get("arguments") or {})},
                }
                for call in m["tool_calls"]
            ],
        }
    pictures = _pictures_of(m)
    if pictures:
        text = [] if _blank(m.get("content")) else [{"type": "text", "text": m["content"]}]
        return {"role": m.get("role"), "content": text + [_openai_picture(picture) for picture in pictures]}
    return _without_slots(m)


def _openai_messages(messages: list) -> list:
    """The list as an OpenAI-compatible server takes it: one system message,
    its slots left behind (its content is their joined text). An assistant
    turn with no text and no call, an empty reply the turn asked again after
    (``turn_loop``), is left out, as Anthropic's and Gemini's are: the line
    after it follows the user turn before it, as the canvas context follows
    the dataflow block. A message's pictures are image parts of its content,
    and those of a round's tool messages, which hold text alone, a user
    message's right after them (:func:`_openai_pictures_message`)."""
    out: list = []
    pending: list = []
    for m in messages:
        if m.get("role") == "assistant" and not m.get("tool_calls") and _blank(m.get("content")):
            continue
        if m.get("role") != "tool" and pending:
            out.append(_openai_pictures_message(pending))
            pending = []
        out.append(_openai_message(m))
        if m.get("role") == "tool":
            pending.extend(_pictures_of(m))
    if pending:
        out.append(_openai_pictures_message(pending))
    return out


def _chat_messages(messages: list) -> list:
    """The conversation without the system turn, for Anthropic and Gemini,
    each message as the run holds it, its pictures among it, for the
    provider's builder to place."""
    return [m for m in messages if m.get("role") != "system"]


def _blank(text) -> bool:
    """Whether a turn's *text* holds nothing but white space, or nothing."""
    return not str(text or "").strip()


def _anthropic_messages(messages: list) -> list:
    """The conversation as Anthropic takes it: a call is a ``tool_use`` block
    of its assistant turn, and the results of one turn's calls are the
    ``tool_result`` blocks of the user turn that follows. Anthropic takes no
    text block that is blank, nor an assistant turn with nothing in it, so an
    empty reply the turn asked again after (``turn_loop``) is left out, and
    the line after it joins the user turn before it, as Anthropic joins two
    user turns in a row. A message's pictures are image blocks: in a tool's
    result, beside its text, and in a turn of text, after it."""
    out: list = []
    for m in _chat_messages(messages):
        pictures = [_anthropic_picture(picture) for picture in _pictures_of(m)]
        if m.get("role") == "tool":
            result = _anthropic_blocks(m.get("content"), pictures) if pictures else m.get("content") or ""
            block = {"type": "tool_result", "tool_use_id": m.get("tool_call_id") or "", "content": result}
            if m.get("is_error"):
                block["is_error"] = True
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) and all(
                held.get("type") == "tool_result" for held in out[-1]["content"]
            ):
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        elif m.get("role") == "assistant" and m.get("tool_calls"):
            blocks = [] if _blank(m.get("content")) else [{"type": "text", "text": m["content"]}]
            blocks.extend(
                {"type": "tool_use", "id": call["id"], "name": call["name"],
                 "input": call.get("arguments") or {}}
                for call in m["tool_calls"]
            )
            out.append({"role": "assistant", "content": blocks})
        elif m.get("role") == "assistant" and _blank(m.get("content")):
            continue
        elif pictures:
            out.append({"role": m.get("role"), "content": _anthropic_blocks(m.get("content"), pictures)})
        else:
            out.append(_without_slots(m))
    return out


def _anthropic_picture(picture: Picture) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": picture.media_type,
                                        "data": picture.encoded()}}


def _anthropic_blocks(text, pictures: list) -> list:
    """*text*'s block, none when it is blank (Anthropic takes no blank text
    block), then the image blocks *pictures*."""
    return ([] if _blank(text) else [{"type": "text", "text": text}]) + pictures


def _anthropic_tools(tools: list) -> list:
    return [
        {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
        for t in tools
    ]


def _openai_tools(tools: list) -> list:
    return [
        {"type": "function", "function": {
            "name": t["name"], "description": t["description"], "parameters": t["parameters"],
        }}
        for t in tools
    ]


def _open_object(schema: dict) -> bool:
    """An object whose keys the schema does not fix."""
    return schema.get("type") == "object" and not schema.get("properties")


def _gemini_schema(schema: dict) -> dict:
    """*schema* in the subset a Gemini function declaration takes: types,
    descriptions, string enums, items, properties and required keys. Gemini's
    schema has no open objects, so one is offered as a JSON string
    (:func:`_gemini_arguments` reads it back)."""
    if _open_object(schema):
        description = schema.get("description") or ""
        return {"type": "string", "description": (
            f"{description} Write it as a JSON object in a string.".strip()
        )}
    kind = schema.get("type") or "string"
    out: dict = {"type": kind}
    if schema.get("description"):
        out["description"] = schema["description"]
    if kind == "string" and schema.get("enum"):
        out["enum"] = [str(v) for v in schema["enum"]]
        out["format"] = "enum"
    if kind == "array":
        out["items"] = _gemini_schema(schema.get("items") or {"type": "string"})
    if kind == "object":
        out["properties"] = {k: _gemini_schema(v) for k, v in schema["properties"].items()}
        required = [k for k in schema.get("required") or () if k in out["properties"]]
        if required:
            out["required"] = required
    return out


def _gemini_tools(tools: list) -> list:
    declarations = []
    for t in tools:
        declaration = {"name": t["name"], "description": t["description"]}
        if (t.get("parameters") or {}).get("properties"):
            declaration["parameters"] = _gemini_schema(t["parameters"])
        declarations.append(declaration)
    return [{"function_declarations": declarations}]


def _gemini_arguments(value, schema):
    """A Gemini call's arguments as the tool's own schema reads them: a JSON
    string sent for an open object is parsed back into it."""
    if not isinstance(schema, dict):
        return value
    if _open_object(schema):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except ValueError:
                return value  # left for the reader to refuse, with the reason
        return value
    if schema.get("type") == "object" and isinstance(value, dict):
        properties = schema.get("properties") or {}
        return {k: _gemini_arguments(v, properties.get(k)) for k, v in value.items()}
    if schema.get("type") == "array" and isinstance(value, list):
        return [_gemini_arguments(v, schema.get("items")) for v in value]
    return value


def _plain(value):
    """Gemini's call arguments as plain Python: each map and list in them
    read through. Gemini keeps every number as a float, so a whole one is
    read back as an int."""
    if isinstance(value, (str, bytes, bool)) or value is None:
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if hasattr(value, "items"):
        return {str(k): _plain(v) for k, v in value.items()}
    try:
        return [_plain(v) for v in value]
    except TypeError:
        return value


def _gemini_call_part(call: dict) -> dict:
    """A call of the conversation as a part of Gemini's model turn: its
    function call, with the thought signature the part it came in carried
    (:class:`Signature`), sent back as it came."""
    part: dict = {"function_call": {"name": call["name"], "args": call.get("arguments") or {}}}
    signature = call.get("signature")
    if isinstance(signature, Signature):
        part["thought_signature"] = signature.data
    return part


def _gemini_contents(messages: list) -> list:
    """The conversation as Gemini contents: a text turn is one ``text``
    part, a call is a ``function_call`` part of its model turn, with its
    thought signature (:func:`_gemini_call_part`), and one turn's results are
    the ``function_response`` parts of the user turn that follows. A model
    turn with no text and no call, an empty reply the turn asked again after
    (``turn_loop``), is left out, as Gemini takes no empty text. A message's
    pictures are ``inline_data`` parts: those of one turn's results after
    all its ``function_response`` parts, in the same user turn, and those of
    a turn of text after its text."""
    contents: list = []
    pending: list = []
    for m in _chat_messages(messages):
        if m.get("role") != "tool" and pending:
            contents[-1]["parts"].extend(pending)
            pending = []
        if m.get("role") == "tool":
            key = "error" if m.get("is_error") else "result"
            part = {"function_response": {"name": m.get("name") or "",
                                          "response": {key: m.get("content") or ""}}}
            last = contents[-1] if contents else None
            if last is not None and last["role"] == "user" and all(
                isinstance(p, dict) and "function_response" in p for p in last["parts"]
            ):
                last["parts"].append(part)
            else:
                contents.append({"role": "user", "parts": [part]})
            pending.extend(_gemini_picture(picture) for picture in _pictures_of(m))
        elif m.get("role") == "assistant" and m.get("tool_calls"):
            parts: list = [] if _blank(m.get("content")) else [{"text": m["content"]}]
            parts.extend(_gemini_call_part(call) for call in m["tool_calls"])
            contents.append({"role": "model", "parts": parts})
        elif m.get("role") == "assistant" and _blank(m.get("content")):
            continue
        else:
            role = "user" if m["role"] == "user" else "model"
            pictures = [_gemini_picture(picture) for picture in _pictures_of(m)]
            text = [] if pictures and _blank(m.get("content")) else [{"text": m["content"]}]
            contents.append({"role": role, "parts": text + pictures})
    if pending:
        contents[-1]["parts"].extend(pending)
    return contents


def _gemini_picture(picture: Picture) -> dict:
    return {"inline_data": {"mime_type": picture.media_type, "data": picture.data}}


def _anthropic_text(resp) -> str:
    return "".join(
        getattr(block, "text", "") or ""
        for block in getattr(resp, "content", None) or []
        if getattr(block, "type", "text") == "text"
    )


def _anthropic_thinking(resp) -> bool:
    """Whether an Anthropic reply holds thinking: a ``thinking`` block (its
    text left out unless asked for, as on Claude 5 and later) or a
    ``redacted_thinking`` one."""
    return any(
        getattr(block, "type", "") in ("thinking", "redacted_thinking")
        for block in getattr(resp, "content", None) or []
    )


def _anthropic_calls(resp) -> tuple:
    calls = []
    for block in getattr(resp, "content", None) or []:
        if getattr(block, "type", "") != "tool_use":
            continue
        arguments = getattr(block, "input", None)
        calls.append(ToolCall(
            str(getattr(block, "id", "") or _call_id()), str(getattr(block, "name", "") or ""),
            dict(arguments) if isinstance(arguments, dict) else {},
            error="" if isinstance(arguments, dict) else agent_text.message("request.call-arguments-not-object"),
        ))
    return tuple(calls)


def _gemini_parts(response) -> list:
    candidates = getattr(response, "candidates", None) or []
    content = getattr(candidates[0], "content", None) if candidates else None
    return list(getattr(content, "parts", None) or [])


def _gemini_text(response) -> str:
    """The text of a Gemini reply: its parts' text, a call's part holding
    none, and a part the model thought in left out, which a request that
    asks for no thoughts never gets. A reply with no part, such as one the
    cap cut while the model still thought (Gemini 2.5 and later think, and
    their thoughts count against the cap), holds none."""
    return "".join(
        getattr(part, "text", "") or ""
        for part in _gemini_parts(response)
        if not getattr(part, "thought", False)
    )


#: A reason of Gemini's API, as its enums name each (``MAX_TOKENS``).
_REASON_NAME = re.compile(r"[A-Z][A-Z0-9_]*")


def _reason_name(reason) -> str:
    """A reason Gemini gives by its name (``MAX_TOKENS``): an enum, whose
    text is not its name. One that is no name, as a server before Gemini may
    write one, is ``OTHER``, the API's own for a reason it does not name."""
    name = str(getattr(reason, "name", None) or reason)
    return name if not name or _REASON_NAME.fullmatch(name) else "OTHER"


def _gemini_stop_reason(response) -> str:
    """The first candidate's finish reason by its name (``MAX_TOKENS``), or
    "" when it names none."""
    candidates = getattr(response, "candidates", None) or []
    reason = getattr(candidates[0], "finish_reason", None) if candidates else None
    if reason is None:
        return ""
    return _reason_name(reason)


def _gemini_withheld(response, *, whole: bool) -> None:
    """Raise :class:`ReplyWithheld` for a Gemini reply whose prompt Gemini
    blocked (its prompt feedback names a block reason), or, for a whole
    turn, one Gemini stopped (:func:`_gemini_stopped`), as the old SDK raised
    for both. Only a stream's first chunk says whether the prompt was
    blocked, and a stream says why it ended only once it has."""
    feedback = getattr(response, "prompt_feedback", None)
    blocked = getattr(feedback, "block_reason", None) if feedback is not None else None
    if blocked is not None and _reason_name(blocked) not in ("", "BLOCKED_REASON_UNSPECIFIED"):
        raise ReplyWithheld(agent_text.message("turn.prompt-blocked", reason=_reason_name(blocked)))
    if whole:
        _gemini_stopped(_gemini_stop_reason(response))


def _gemini_stopped(reason: str) -> None:
    """Raise :class:`ReplyWithheld` for a Gemini turn that ended for
    *reason*, its finish reason's name, when Gemini stopped it for another
    reason than the reply's end or the output cap
    (:data:`_GEMINI_WHOLE_REASONS`), such as ``SAFETY`` or ``RECITATION``:
    what came is then only a part of the reply. A streamed turn raises it
    after its last piece, as a stream cut short raises
    :class:`ReplyCutShort`."""
    if reason not in _GEMINI_WHOLE_REASONS:
        raise ReplyWithheld(agent_text.message("turn.reply-stopped", reason=reason))


def _gemini_client(config: ProviderConfig, seconds: float):
    """A client of Gemini's SDK (google-genai) for one request on *config*'s
    key, to be closed once the request ends: the key goes in that request's
    own header, never in its URL. Each wait of the request is at most
    *seconds*. A configuration with no key sends one Google refuses, never
    a key of the server's environment, which the SDK reads when given none.
    The request goes to the Gemini API, never Vertex AI, in
    :data:`_GEMINI_API_VERSION`, at :func:`_provider_base_url`: a turn, a
    check and a listing alike."""
    from google.genai import types

    return _sdk(
        "gemini",
        config,
        api_key=(config.api_key or "").strip() or "no-key",
        vertexai=False,
        http_options=types.HttpOptions(
            base_url=_provider_base_url(config), api_version=_GEMINI_API_VERSION,
            timeout=round(seconds * 1000),
        ),
    )


def _gemini_config(messages: list, max_output_tokens, tools, tool_choice) -> dict:
    """The config of a Gemini request: its system instruction, its output
    limit when it asks for one, the tools it offers and how. The SDK calls none of the tools
    itself, and sends the request once: a reply Gemini ends to be continued
    is not asked for again in pieces (its automatic continuation)."""
    config: dict = {"automatic_function_calling": {"disable": True}, "automatic_continuation": False}
    system = _gemini_system(messages)
    if system is not None:
        config["system_instruction"] = system
    if max_output_tokens:
        config["max_output_tokens"] = max_output_tokens
    if tools:
        config["tools"] = _gemini_tools(tools)
        config["tool_config"] = _gemini_tool_config(tool_choice)
    return config


def _gemini_resent(send, waits: tuple | None = None):
    """What ``send()`` returns, sent again after each of *waits* (seconds,
    :data:`_RESEND_WAITS_S` when None) while Gemini's server turns it down at
    once as busy (a 503), as the old SDK sent such a request again. Nothing
    else is sent again: not a request that waited out its time, nor one
    whose reply has begun, nor one whose call ended in a wait (:func:`_pause`)."""
    from google.genai import errors

    for wait in (*(_RESEND_WAITS_S if waits is None else waits), None):
        try:
            return send()
        except errors.APIError as exc:
            if wait is None or exc.code != 503:
                raise
        _pause(wait)
    return None


def _gemini_waits(max_retries: int | None) -> tuple:
    """The waits before each new try of a Gemini request its server turned
    down at once as busy, with a 503 (:func:`_gemini_resent`):
    :data:`_RESEND_WAITS_S`, or *max_retries* waits when a caller names how
    often to ask again, the last of :data:`_RESEND_WAITS_S` for each try past
    them. A 503 is the one answer Gemini's request is sent again for, where
    the OpenAI and Anthropic SDKs' own ``max_retries`` also sends theirs again
    after a 408, 409 or 429, any other 5xx, a refused or dropped connection,
    or a timeout."""
    if max_retries is None:
        return _RESEND_WAITS_S
    return tuple(_RESEND_WAITS_S[min(at, len(_RESEND_WAITS_S) - 1)] for at in range(max(0, max_retries)))


def _gemini_begun(stream, usage_out: dict | None):
    """*stream*, a Gemini reply as the SDK streams it, once its first chunk
    has come: the SDK sends the request when the stream is first read, so a
    server that turns it down raises here, before anything is yielded, and
    so does a prompt Gemini blocked (:func:`_gemini_withheld`), once what it
    spent is in *usage_out*."""
    first = next(stream, None)
    if first is None:
        return iter(())
    _gemini_usage(usage_out, getattr(first, "usage_metadata", None))
    _gemini_withheld(first, whole=False)
    return itertools.chain((first,), stream)


def _gemini_calls(response, tools: list | None) -> tuple:
    """The calls of a Gemini reply, each with the thought signature of the
    part it came in, when that part carries one (:class:`Signature`): only
    Gemini reads it, once it goes back with the call."""
    schemas = {t["name"]: t.get("parameters") for t in tools or ()}
    calls = []
    for part in _gemini_parts(response):
        function_call = getattr(part, "function_call", None)
        name = str(getattr(function_call, "name", "") or "") if function_call is not None else ""
        if not name:
            continue
        data = getattr(part, "thought_signature", None)
        signature = Signature(bytes(data)) if isinstance(data, (bytes, bytearray)) and data else None
        arguments = _plain(getattr(function_call, "args", None) or {})
        if not isinstance(arguments, dict):
            calls.append(ToolCall(_call_id(), name, {}, error=agent_text.message("request.call-arguments-not-object"),
                                  signature=signature))
            continue
        calls.append(ToolCall(_call_id(), name, _gemini_arguments(arguments, schemas.get(name)), signature=signature))
    return tuple(calls)


def _gemini_tool_config(tool_choice: str) -> dict:
    return {"function_calling_config": {"mode": "NONE" if tool_choice == "none" else "AUTO"}}


# -- a model that thinks (see the module docstring) ---------------------------

def _endpoint(config: ProviderConfig) -> tuple[str, str, str]:
    return (config.api_type, config.base_url or "", config.model)


def _note_thinking(config: ProviderConfig) -> None:
    """*config*'s model was seen thinking: its later turns get their room."""
    with _thinking_lock:
        _thinking_endpoints.add(_endpoint(config))


def _note_room_refused(config: ProviderConfig) -> None:
    """*config*'s server refused a request given room for thinking, and took
    it without: its later turns are asked without the room."""
    with _thinking_lock:
        _room_refused.add(_endpoint(config))


def _may_give_room(config: ProviderConfig, max_output_tokens, thinking_tokens) -> bool:
    """Whether a turn on *config* may be given room for thinking: its caller
    offers some, the turn asks for a cap, and the endpoint never refused it."""
    if not (max_output_tokens and thinking_tokens):
        return False
    with _thinking_lock:
        return _endpoint(config) not in _room_refused


def _room_for(config: ProviderConfig, max_output_tokens, thinking_tokens) -> int:
    """The room a turn on *config* is first asked with: *thinking_tokens*
    once its model was seen thinking, else none."""
    if not _may_give_room(config, max_output_tokens, thinking_tokens):
        return 0
    with _thinking_lock:
        seen = _endpoint(config) in _thinking_endpoints
    return int(thinking_tokens) if seen else 0


# -- an endpoint that is spared (see the module docstring) ----------------------

def _on_its_key(config: ProviderConfig) -> tuple[str, str, str, str]:
    """*config*'s endpoint as its key asks it: :func:`_endpoint`, and a hash
    of the key that says nothing outside this process (:data:`_KEY_SALT`) and
    that nothing writes or logs."""
    key = (config.api_key or "").encode("utf-8", "surrogatepass")
    return *_endpoint(config), hashlib.blake2b(key, key=_KEY_SALT, digest_size=16).hexdigest()


def spare(config: ProviderConfig) -> None:
    """*config*'s endpoint is asked for nothing a turn can do without from
    now on, for :data:`SPARED_S`."""
    with _spared_lock:
        _spared_at[_on_its_key(config)] = _lookup_clock()


def spared(config: ProviderConfig) -> bool:
    """Whether *config*'s endpoint is asked for nothing a turn can do without
    now."""
    with _spared_lock:
        since = _spared_at.get(_on_its_key(config))
    return since is not None and _lookup_clock() - since < SPARED_S


def note_optional(config: ProviderConfig, *, answered: bool) -> None:
    """Keep whether *config*'s model gave a request a turn can do without its
    answer: :data:`SPARED_AFTER` in a row it did not, or one more after the
    endpoint was spared for that, spare it (:func:`spare`)."""
    asked = _on_its_key(config)
    with _spared_lock:
        missed = _missed[asked] = 0 if answered else _missed.get(asked, 0) + 1
    if missed >= SPARED_AFTER:
        spare(config)


def forget_spared() -> None:
    """Spare no endpoint, as a new process does: each run of an evaluation
    asks for what a person's own does, whatever a run before it met."""
    with _spared_lock:
        _spared_at.clear()
        _missed.clear()


def _wrote_nothing(text: str, calls) -> bool:
    """Whether a reply holds neither text nor a call."""
    return not (text or "").strip() and not calls


def _summed_usage(usage_out: dict | None, sinks: list[dict]) -> None:
    """The usage of every request a turn sent, summed into *usage_out*: one
    request's usage as it was, two requests' added up."""
    if usage_out is None:
        return
    total: dict = {}
    for sink in sinks:
        for key, value in sink.items():
            if isinstance(value, int):
                total[key] = total.get(key, 0) + value
    usage_out.update(total)


def _counted(config: ProviderConfig, sink: dict, *, started: float, first: float | None = None,
             error: BaseException | None = None, pictures: bool = False) -> None:
    """One request on the monitor (``monitor/llm_performance.py``), counted
    once, as it ends: its time, from *started* (:data:`_clock`, read before
    it was asked) to now; a stream's time to its first word or call (*first*,
    None for a request that is not streamed or that wrote none); the input
    and output tokens its provider reported, which a failed or stopped
    request may have too; and whether it raised (*error*), a call its caller
    ended (:class:`CallEnded`) counting as it stood, not as failed, as a
    stream its caller stopped does. Only a request on
    this Curio's own endpoint (``config.on_deployment``) is counted: one on a
    key a user set for their own records nothing, and so does one the
    endpoint refused (400 or 422, or for a request that carried a picture,
    *pictures*, a 413 too: :data:`_PICTURE_REFUSALS`), which Curio asks
    again without what it refused. Never raises."""
    try:
        if not config.on_deployment:
            return
        if error is not None and _status_code_of(error) in (_PICTURE_REFUSALS if pictures else (400, 422)):
            return
        now = _clock()
        monitor_llm_performance.record(
            config.model,
            ms=(now - started) * 1000,
            first_token_ms=None if first is None else (first - started) * 1000,
            input_tokens=_reported(sink.get("inputTokens")),
            output_tokens=_reported(sink.get("outputTokens")),
            failed=error is not None and not isinstance(error, CallEnded),
        )
    except Exception:  # noqa: BLE001
        # A request never fails over its bookkeeping.
        return


def _reported(count) -> int | None:
    """A token count as its provider reported it, a whole number; None for
    anything else."""
    return count if isinstance(count, int) and not isinstance(count, bool) else None


def _asked_with_room(config: ProviderConfig, max_output_tokens, thinking_tokens, usage_out, ask, *,
                     pictures: bool = False) -> ChatTurn:
    """A whole turn, asked through ``ask(limit, usage_sink)``, with the room
    a model that thinks gets (see the module docstring). Each request is
    timed from before it is asked to its end (:func:`_counted`), *pictures*
    saying whether it carries a picture."""
    room = _room_for(config, max_output_tokens, thinking_tokens)
    refused = False
    sinks: list[dict] = []
    while True:
        limit = max_output_tokens + room if max_output_tokens else max_output_tokens
        sink: dict = {}
        sinks.append(sink)
        started = _clock()
        error = None
        try:
            turn = ask(limit, sink)
        except Exception as exc:
            error = exc
            if room and _status_code_of(exc) in (400, 422):
                room, refused = 0, True
                continue
            raise
        finally:
            _summed_usage(usage_out, sinks)
            _counted(config, sink, started=started, error=error, pictures=pictures)
        if refused:
            _note_room_refused(config)
        if turn.thinking:
            _note_thinking(config)
        if turn.stop_reason in _OUTPUT_CAP_STOP_REASONS and _wrote_nothing(turn.text, turn.tool_calls):
            _note_thinking(config)
            if not room and not refused and _may_give_room(config, max_output_tokens, thinking_tokens):
                room = int(thinking_tokens)
                continue
        # A request that asked for no limit keeps the one its provider sent (Anthropic's).
        return replace(turn, output_limit=limit or turn.output_limit, thinking_room_refused=refused)


def _streamed_with_room(config: ProviderConfig, max_output_tokens, thinking_tokens, usage_out, finish, ask, *,
                        pictures: bool = False):
    """A streamed turn, asked through ``ask(limit, usage_sink, ended)``, with
    the room a model that thinks gets (see the module docstring). A request
    is asked again only before it showed a word or a call, so its caller
    reads the second as the turn. *finish*, when given, gets how the turn
    ended once it has: the stop reason, ``thinking``, ``limit`` and
    ``thinking_room_refused``. Each request is timed from before it is
    asked to its end, its first token when its first word or call comes out
    of it (:func:`_counted`), *pictures* saying whether it carries a
    picture."""
    room = _room_for(config, max_output_tokens, thinking_tokens)
    refused = False
    sinks: list[dict] = []
    while True:
        limit = max_output_tokens + room if max_output_tokens else max_output_tokens
        sink: dict = {}
        ended: dict = {}
        sinks.append(sink)
        wrote = False
        started = _clock()
        first = None
        error = None
        events = ask(limit, sink, ended)
        try:
            for event in events:
                if isinstance(event, ToolCall) or (isinstance(event, str) and event.strip()):
                    if first is None:
                        # Before the caller has it: its time with the piece is not the server's.
                        first = _clock()
                    wrote = True
                yield event
        except Exception as exc:
            error = exc
            if room and not wrote and _status_code_of(exc) in (400, 422):
                room, refused = 0, True
                continue
            raise
        finally:
            # A caller that stops reading ends the stream at its last piece:
            # what the provider reported by then is the turn's and the
            # monitor's, and the stream did not fail.
            try:
                events.close()
            finally:
                _summed_usage(usage_out, sinks)
                _counted(config, sink, started=started, first=first, error=error, pictures=pictures)
        if refused:
            _note_room_refused(config)
        if ended.get("thinking"):
            _note_thinking(config)
        if ended.get("reason") in _OUTPUT_CAP_STOP_REASONS and not wrote:
            _note_thinking(config)
            if not room and not refused and _may_give_room(config, max_output_tokens, thinking_tokens):
                room = int(thinking_tokens)
                continue
        if finish is not None:
            finish.update(ended)
            if limit:
                finish["limit"] = limit
            if refused:
                finish["thinking_room_refused"] = True
        return


def run_chat_turn(
    config: ProviderConfig,
    messages: list,
    max_output_tokens: int | None = None,
    usage_out: dict | None = None,
    *,
    tools: list | None = None,
    tool_choice: str = "auto",
    reply_schema: dict | None = None,
    thinking_tokens: int | None = None,
) -> ChatTurn:
    """One model turn from the configured provider.

    ``messages`` is the OpenAI-style ``[{"role", "content"}, ...]`` list, whose
    system message may carry ``slots`` (see the module docstring).
    ``max_output_tokens`` is the request's output limit, which only a small
    request gives (the conversation's title, the pick of a message's skills,
    the native-tools trial); unset,
    the request carries none, and an Anthropic one its model's longest reply
    (see the module docstring). ``thinking_tokens`` is the room a model that
    thinks gets on top of a limit (see the module docstring); none when
    unset. ``tools`` and ``tool_choice`` offer native tools, and
    ``reply_schema`` holds the reply to a schema (see the module docstring);
    an endpoint that refuses either raises :class:`NativeToolsRefused` or
    :class:`ReplySchemaRefused`, and one that refuses a request too long for
    its model's context window raises :class:`ContextWindowExceeded`, but
    for a request that carries a picture, whose refusal (a 400, 413 or 422)
    raises :class:`PicturesRefused` (see the module docstring). An
    OpenAI-compatible endpoint is asked for a stream, read whole; one that
    ends it before the model finished raises :class:`ReplyCutShort`, and one
    that stops sending raises :class:`ServerStoppedSending`. A turn its
    server cut is returned as it came, its stop reason saying so
    (:attr:`ChatTurn.cut_at_output_cap`). A call made under a bound ends
    once the bound says so, raising :class:`CallEnded` (:func:`bounded`).

    The model reads no saved key: every text of *messages* is scrubbed of
    the call's own key, this Curio's and the scope's (:func:`_call_keys`),
    as is what it raises, whole, before anything cuts it, which keeps of the
    errors it was raised from their kinds alone (:func:`cause_kinds`).
    """
    keys = _call_keys(config)
    messages = _as_read(messages, keys)
    try:
        with _watched():
            return _run_chat_turn(
                config, messages, max_output_tokens, usage_out, tools, tool_choice, reply_schema, thinking_tokens
            )
    except CallEnded:
        raise
    except Exception as exc:
        # How it ended goes on with it, as codes, whatever a key's scrub takes off.
        _note_the_end(exc, config)
        # With a key sent, no failure it was raised in goes on with it.
        cause = None if keys else exc
        if _status_code_of(exc) in _PICTURE_REFUSALS and _carries_pictures(messages):
            raise PicturesRefused(keys.text(_in_its_place(exc, config))) from cause
        if _too_long(exc):
            raise ContextWindowExceeded(keys.text(_in_its_place(exc, config))) from cause
        if _status_code_of(exc) in (400, 422):
            if tools:
                raise NativeToolsRefused(keys.text(_in_its_place(exc, config))) from cause
            if reply_schema:
                raise ReplySchemaRefused(keys.text(_in_its_place(exc, config))) from cause
        if not keys:
            raise
        raise _without_keys(exc, keys) from None


def _run_chat_turn(
    config, messages, max_output_tokens, usage_out, tools, tool_choice, reply_schema=None, thinking_tokens=None
) -> ChatTurn:
    if config.api_type == "testing":
        # Scripted, deterministic, no network. Guarded on CURIO_TESTING inside
        # run_scripted_turn, so this branch cannot be reached on a real
        # deployment even if a config names it. See agents/testing_provider.py.
        sink: dict = {}
        turn = _scripted_turn(config, messages, sink, tools=tools, tool_choice=tool_choice,
                              reply_schema=reply_schema)
        _summed_usage(usage_out, [sink])
        return turn
    return _asked_with_room(
        config, max_output_tokens, thinking_tokens, usage_out,
        lambda limit, sink: _abortable(
            lambda: _one_turn(config, messages, limit, sink, tools, tool_choice, reply_schema)
        ),
        pictures=_carries_pictures(messages),
    )


def _scripted_turn(config, messages, sink: dict, **asked) -> ChatTurn:
    """The scripted provider's turn (``testing_provider.run_scripted_turn``),
    its usage in *sink*, counted on the monitor as one request, timed from
    before it was asked to its end. Its whole reply comes at once, before
    a streamed turn yields any of it, so no first token is stamped. One that
    raises counts as failed, but for a refusal (:func:`_counted`)."""
    from utk_curio.backend.app.agents.infrastructure.testing_provider import run_scripted_turn

    started = _clock()
    error = None
    try:
        return run_scripted_turn(messages, usage_out=sink, config=config, **asked)
    except Exception as exc:
        error = exc
        raise
    finally:
        _counted(config, sink, started=started, error=error, pictures=_carries_pictures(messages))


def _one_turn(config, messages, max_output_tokens, usage_out, tools, tool_choice, reply_schema) -> ChatTurn:
    """One request of a whole turn, *max_output_tokens* its limit, or none."""
    api_type = config.api_type
    if api_type == "anthropic":
        import anthropic
        client = _anthropic_client(config)
        create_kwargs = {}
        if tools:
            create_kwargs = {"tools": _anthropic_tools(tools), "tool_choice": {"type": tool_choice}}
        if reply_schema:
            create_kwargs["output_config"] = {
                "format": {"type": "json_schema", "schema": reply_schema["schema"]}
            }
        asked = {
            "model": config.model,
            "system": _anthropic_system(messages, anthropic.NOT_GIVEN),
            "messages": _anthropic_messages(messages),
            **create_kwargs,
        }
        limit = max_output_tokens or _anthropic_max_tokens(config, client)
        if max_output_tokens:
            # A small request's own limit, which the SDK sends whole.
            resp = client.messages.create(max_tokens=limit, **asked)
        else:
            # The model's longest reply, which the SDK sends only as a stream:
            # the turn is its final message.
            with client.messages.stream(max_tokens=limit, **asked) as stream:
                _reads_from(stream)
                resp = stream.get_final_message()
        _anthropic_usage(usage_out, getattr(resp, "usage", None))
        return ChatTurn(
            text=_anthropic_text(resp),
            tool_calls=_anthropic_calls(resp) if tools else (),
            stop_reason=str(getattr(resp, "stop_reason", "") or ""),
            thinking=_anthropic_thinking(resp),
            output_limit=limit,
        )
    elif api_type == "gemini":
        contents = _gemini_contents(messages)
        asked = _gemini_config(messages, max_output_tokens, tools, tool_choice)
        with _gemini_client(config, GEMINI_WAIT_S) as client:
            response = _gemini_resent(
                lambda: client.models.generate_content(model=config.model, contents=contents, config=asked)
            )
        # What the request spent counts, a reply Gemini withheld too.
        _gemini_usage(usage_out, getattr(response, "usage_metadata", None))
        _gemini_withheld(response, whole=True)
        return ChatTurn(
            text=_gemini_text(response),
            tool_calls=_gemini_calls(response, tools) if tools else (),
            stop_reason=_gemini_stop_reason(response),
        )
    else:  # openai_compatible (default)
        return _openai_whole_turn(
            config, messages, max_output_tokens, usage_out, tools, tool_choice, reply_schema
        )


def _openai_whole_turn(config, messages, max_output_tokens, usage_out, tools, tool_choice,
                       reply_schema, *, first_chunk_s: float | None = None, resend: bool = True) -> ChatTurn:
    """One OpenAI-compatible turn, read whole from its stream (see the module
    docstring): its text, its native calls, its finish reason and whether the
    model's thinking came apart. A stream that ends with no finish reason
    raises :class:`ReplyCutShort`. *first_chunk_s* is the longest any one
    read waits (:data:`FIRST_CHUNK_S` when None); without *resend*, a request
    the server turned down is not sent again (:func:`_ask_for_stream`)."""
    started = time.monotonic()
    finish: dict = {}
    texts: list[str] = []
    calls: list = []
    for event in _openai_events(config, messages, max_output_tokens, usage_out, tools, tool_choice,
                                reply_schema=reply_schema, finish=finish, first_chunk_s=first_chunk_s,
                                resend=resend):
        if isinstance(event, ToolCall):
            calls.append(event)
        else:
            texts.append(event)
    _finished(finish, started)
    # A reply that only calls tools has no content.
    return ChatTurn(text="".join(texts), tool_calls=tuple(calls), stop_reason=finish["reason"],
                    thinking=bool(finish.get("thinking")))


def _finished(finish: dict, started: float) -> None:
    """Raise :class:`ReplyCutShort` for an OpenAI-compatible or a Gemini
    stream, begun at *started*, that ended with no finish reason (*finish*,
    as its reader filled it: :func:`_openai_events`, or :func:`_one_stream`
    for Gemini)."""
    if not finish.get("reason"):
        raise ReplyCutShort(agent_text.message(
            "turn.reply-cut-short", seconds=f"{time.monotonic() - started:.0f}"))


def _openai_events(config, messages, max_output_tokens, usage_out, tools, tool_choice, *,
                   reply_schema=None, finish: dict | None = None, first_chunk_s: float | None = None,
                   resend: bool = True):
    """An OpenAI-compatible turn as the endpoint streams it: each text delta
    as it arrives, then each native call whole. *finish* gets the choice's
    finish reason (``reason``), and ``thinking`` once a delta carries the
    model's thinking apart from its reply (``reasoning_content``, or
    ``reasoning``), which is never yielded. A server that stops sending raises
    :class:`ServerStoppedSending` (see the module docstring). A streamed turn
    and a whole one both ask through here, and so do the native-tools trial,
    whose reads wait less (*first_chunk_s*, :data:`FIRST_CHUNK_S` for a
    turn), and /monitor's check of a model, which also sends nothing again
    (*resend* off, :func:`_ask_for_stream`)."""
    import openai
    first_chunk_s = FIRST_CHUNK_S if first_chunk_s is None else first_chunk_s
    kwargs = {"api_key": config.api_key or "no-key", "max_retries": 0,
              "timeout": openai.Timeout(first_chunk_s, connect=_CONNECT_S)}
    if config.base_url:
        kwargs["base_url"] = config.base_url
    client = _sdk("openai", config, **kwargs)
    create_kwargs = {
        "model": config.model,
        "messages": _openai_messages(messages),
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if max_output_tokens:
        create_kwargs["max_tokens"] = max_output_tokens
    if tools:
        create_kwargs["tools"] = _openai_tools(tools)
        create_kwargs["tool_choice"] = tool_choice
    if reply_schema:
        create_kwargs["response_format"] = {"type": "json_schema", "json_schema": {
            "name": reply_schema["name"], "schema": reply_schema["schema"], "strict": True,
        }}
    stream = _ask_for_stream(client, create_kwargs, first_chunk_s, resend=resend)
    _reads_from(stream)
    silence = _Silence(stream)
    # A call arrives in pieces, by index: its id and name first, then its
    # arguments as fragments of one JSON text.
    pending: dict = {}
    chunks = 0
    finished = False
    try:
        for chunk in stream:
            chunks += 1
            silence.heard()
            _openai_usage(usage_out, getattr(chunk, "usage", None))
            choices = getattr(chunk, "choices", None) or []
            choice = choices[0] if choices else None
            delta = getattr(choice, "delta", None)
            reason = getattr(choice, "finish_reason", None)
            if reason:
                finished = True
                if finish is not None:
                    finish["reason"] = str(reason)
            if delta is not None and finish is not None and (
                getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
            ):
                finish["thinking"] = True
            text = getattr(delta, "content", None) if delta is not None else None
            if text:
                # The time the caller takes with a piece is not the server's.
                silence.hold()
                yield text
                silence.heard()
            for piece in (getattr(delta, "tool_calls", None) or []) if tools else ():
                slot = pending.setdefault(getattr(piece, "index", None) or 0,
                                          {"id": "", "name": "", "arguments": ""})
                if getattr(piece, "id", None):
                    slot["id"] = piece.id
                function = getattr(piece, "function", None)
                if function is not None:
                    if getattr(function, "name", None) and not slot["name"]:
                        slot["name"] = function.name
                    if getattr(function, "arguments", None):
                        slot["arguments"] += function.arguments
    except Exception as exc:
        # A reply that finished before the cut is whole: the cut only ended
        # what follows its finish reason (the usage, the end of the stream).
        if not (silence.cut and finished):
            stopped = _stopped_reading(exc, cut=silence.cut, chunks=chunks, first_chunk_s=first_chunk_s)
            if stopped is None:
                raise
            raise stopped from exc
    finally:
        silence.end()
    if silence.cut and not finished:
        # A server that ends its answer by closing the connection ends it
        # cleanly when its socket is shut: the stream simply stopped.
        raise _stopped_sending(STREAM_SILENCE_S, began=True)
    for index in sorted(pending):
        slot = pending[index]
        yield _call_from_json(slot["id"] or _call_id(), slot["name"], slot["arguments"])


def _ask_for_stream(client, create_kwargs, first_chunk_s: float, *, resend: bool = True):
    """The stream an OpenAI-compatible server answers *create_kwargs* with.

    The SDK sends the request once (``max_retries=0``). A request the server
    turned down is sent again, after each wait of :data:`_RESEND_WAITS_S` or
    what its ``retry-after`` asks, up to :data:`_RETRY_AFTER_MAX_S`, as the
    SDK's own retries did: a refused or dropped connection, a 408, 409 or 429,
    or a 5xx other than a 504. A request held past the limit is not: a read
    that waited out *first_chunk_s* (:data:`FIRST_CHUNK_S` for a turn) raises
    :class:`ServerStoppedSending`, and a 504 says a gateway gave up waiting on
    the server, which a new try would wait on as long. A connection a proxy
    drops while it holds the request (after 60 s of silence, say) is a
    dropped connection like any other, and is sent again, as the SDK sent
    it. Without *resend*, as /monitor's check of a model asks, nothing is
    sent again: the first answer is the one read. A wait ends with its call,
    which then sends nothing again (:func:`_pause`)."""
    import openai

    for wait in (*_RESEND_WAITS_S, None) if resend else (None,):
        try:
            return client.chat.completions.create(**create_kwargs)
        except openai.APIStatusError as exc:
            status = exc.status_code
            if wait is None or not (status in (408, 409, 429) or (status >= 500 and status != 504)):
                raise
            wait = _asked_wait(exc.response, wait)
        except openai.APIConnectionError as exc:  # APITimeoutError is one
            if _read_timed_out(exc):
                raise _stopped_sending(first_chunk_s, began=False) from exc
            if wait is None:
                raise
        _pause(wait)
    return None


def _asked_wait(response, default: float) -> float:
    """The wait, in seconds, a server's ``retry-after`` header asks for, when
    it asks for one up to :data:`_RETRY_AFTER_MAX_S`; else *default*."""
    try:
        asked = float(response.headers.get("retry-after"))
    except (AttributeError, TypeError, ValueError):
        return default
    return asked if 0 < asked <= _RETRY_AFTER_MAX_S else default


class _Silence:
    """Ends an OpenAI-compatible stream its server stopped feeding without
    closing it. Once a chunk has come, a thread waits for the next one: when
    none comes for :data:`STREAM_SILENCE_S`, it shuts the stream's socket down,
    which wakes the read waiting on it, and :attr:`cut` says so. Only the time
    the stream waits on its server counts (:meth:`hold`). A stream whose socket
    cannot be reached (a test's fake) is never cut; each of its reads still
    waits at most :data:`FIRST_CHUNK_S`."""

    def __init__(self, stream):
        self._socket = _socket_of(stream)
        self._lock = threading.Lock()
        self._deadline: float | None = None
        self._ended = threading.Event()
        self._thread: threading.Thread | None = None
        self.cut = False

    def heard(self) -> None:
        """A chunk came, or the caller handed the stream back: the server has
        :data:`STREAM_SILENCE_S` to send the next."""
        if self._socket is None:
            return
        with self._lock:
            self._deadline = time.monotonic() + STREAM_SILENCE_S
        if self._thread is None:
            self._thread = threading.Thread(target=self._watch, name="model-stream-silence", daemon=True)
            self._thread.start()

    def hold(self) -> None:
        """The caller has a piece: no silence counts until :meth:`heard`."""
        with self._lock:
            self._deadline = None

    def end(self) -> None:
        """The stream ended, by any way: the watch ends."""
        self._ended.set()

    def _watch(self) -> None:
        while True:
            with self._lock:
                deadline = self._deadline
                if deadline is not None and time.monotonic() >= deadline:
                    self.cut = True
                    break
            if self._ended.wait(STREAM_SILENCE_S if deadline is None else deadline - time.monotonic()):
                return
        try:
            # The socket's own shutdown, not an SSL socket's: that one would
            # also unwrap it under the read in progress.
            socket.socket.shutdown(self._socket, socket.SHUT_RDWR)
        except OSError:
            pass  # the connection is gone already


def _socket_of(stream):
    """The socket an SDK stream reads from, or None: its HTTP response's
    ``network_stream`` (an HTTP/1.1 connection of httpx2, which both SDKs are
    built on), which a test's fake has none of."""
    try:
        network_stream = stream.response.extensions.get("network_stream")
    except Exception:  # noqa: BLE001 - a stream without one is only not watched
        return None
    return _stream_socket(network_stream)


def _stream_socket(network_stream):
    """The socket of *network_stream*, a connection of httpx2's, or None for
    anything else."""
    try:
        sock = network_stream.get_extra_info("socket")
    except Exception:  # noqa: BLE001 - a stream without one is only not watched
        return None
    return sock if isinstance(sock, socket.socket) else None


#: The events of httpx2's trace of a request (its ``trace`` extension) that
#: hand over a connection just made: a TCP one, and the TLS one around it.
_CONNECTED = ("connect_tcp.complete", "start_tls.complete")


def _shut_at_its_end(request) -> None:
    """The request hook of the HTTP client a call under a bound sends with
    (:func:`_sdk`): each connection the request opens is one the call's
    answer is read from (:meth:`_Call.reads_from`), from the moment it is
    made, so the call's end shuts it even before its server answered
    anything, its headers among them, and the server stops working on a
    request no one waits for. Through httpx2's trace of the request, which
    runs on the thread that makes the call; a trace the request had
    already runs first."""
    before = request.extensions.get("trace")
    if getattr(before, "shuts_at_its_end", False):
        return

    def trace(name, info):
        if before is not None:
            before(name, info)
        if not str(name).endswith(_CONNECTED):
            return
        call = _current_call()
        if call is not None:
            call.reads_from(_stream_socket((info or {}).get("return_value")))

    trace.shuts_at_its_end = True
    request.extensions["trace"] = trace


def _heard_by(config: ProviderConfig):
    """The response hook of the HTTP client a call under a bound on *config*
    sends with (:func:`_sdk`): an answer of 429, one its SDK then waits and
    asks again after among them, spares *config*'s endpoint
    (:func:`spare`)."""
    def heard(response) -> None:
        if response.status_code == 429:
            spare(config)

    return heard


# -- Stop and the clock: a call made under a bound ------------------------------

#: What each thread holds (:func:`_held`): the bounds it is in (``ends``) and
#: the model calls it makes now (``calls``), innermost last.
_held_here = threading.local()


def _held(name: str) -> list:
    """This thread's list *name* (:data:`_held_here`)."""
    held = getattr(_held_here, name, None)
    if held is None:
        held = []
        setattr(_held_here, name, held)
    return held


def _let_go(held: list, item) -> None:
    """Take *item* out of *held*, the list it was put in, by identity: the
    block that put it there may end on another thread, as a stream closed
    there does, or after a block it began before."""
    for at in range(len(held) - 1, -1, -1):
        if held[at] is item:
            del held[at]
            return


@contextmanager
def bounded(ends):
    """Every model call this thread makes in the block, whole or streamed,
    ends once ``ends()`` answers true: before anything is sent when it does
    as the call begins, else within :data:`CALL_WATCH_S`, whatever the call
    waits for. The call raises :class:`CallEnded`; one that answered keeps
    its answer. A real provider's request is sent, and its stream read, on a
    thread of their own while the caller waits and asks
    (:func:`_abortable`, :func:`_pumped`), and a stream is asked again
    between two of its pieces. An ended call's connections are shut, so its
    server stops working on it, whether it began to answer or not: each one
    a client of :func:`_sdk` opens is the call's from the moment it is made
    (:func:`_shut_at_its_end`, :meth:`_Call.end`). Bounds nest: a call ends once any
    bound it is in says so. ``ends`` is asked only on the thread that makes
    the call, while the call waits (:meth:`_Call.must_end`)."""
    held = _held("ends")
    held.append(ends)
    try:
        yield
    finally:
        _let_go(held, ends)


def bound_ended() -> bool:
    """Whether a bound this thread is in says its work ends now
    (:func:`bounded`): a turn's Stop or clock, which a tool that waits asks
    between its waits, as ``dashboard.try`` waits for its run. False in no
    bound."""
    return any(ends() for ends in tuple(_held("ends")))


def _shut(sock) -> None:
    """Shut *sock*'s connection both ways, which wakes a read waiting on it:
    the socket's own shutdown, not an SSL socket's (:class:`_Silence`)."""
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except OSError:
        pass  # the connection is gone already


def _quietly(close) -> None:
    """``close()``, whatever it raises: what an ended call leaves, which no
    one waits for."""
    try:
        close()
    except Exception:  # noqa: BLE001 - nothing waits for what an ended call closes
        return


def _close(value) -> None:
    """Close *value*, a stream or an answer an ended call was given, when it
    can be closed."""
    close = getattr(value, "close", None)
    if callable(close):
        _quietly(close)


class _Call:
    """One model call made under the bounds its thread was in as it began
    (:func:`bounded`): whether it must end, and what ending it ends, the
    sockets its answer is read from and the clients it was sent with."""

    def __init__(self, ends: tuple):
        self._ends = ends
        #: The thread that makes the call, the one that asks its bounds.
        self._maker = threading.get_ident()
        self._lock = threading.Lock()
        #: Set once the call ended (:meth:`end`).
        self.over = threading.Event()
        #: Whether the call returned and closed its clients (:meth:`returned`).
        self._returned = False
        self._sockets: list = []
        self._closes: list = []

    def must_end(self) -> bool:
        """Whether the call must end: it did, or, asked on the thread that
        makes it, a bound says so now, the innermost asked first. A bound
        that raises says nothing. Another thread, such as the one its
        request is sent on, learns it only once the call ended
        (:attr:`over`): a bound reads what its own thread may."""
        if self.over.is_set():
            return True
        if threading.get_ident() != self._maker:
            return False
        for ends in reversed(self._ends):
            try:
                if ends():
                    return True
            except Exception:  # noqa: BLE001 - a bound that fails ends no call
                continue
        return False

    def end(self) -> None:
        """End the call: shut each connection its answer is read from, so a
        read waiting on one wakes and its server stops writing, and close
        each client it was sent with, so nothing is sent again."""
        with self._lock:
            if self.over.is_set():
                return
            self.over.set()
            sockets, closes = list(self._sockets), list(self._closes)
        for sock in sockets:
            _shut(sock)
        for close in closes:
            _quietly(close)

    def reads_from(self, sock) -> None:
        """The call's answer is read from *sock*, a connection its client
        opened (:func:`_shut_at_its_end`) or its stream's (:func:`_reads_from`),
        None for a socket that cannot be reached: shut at the call's end, or
        at once once it ended."""
        if sock is None:
            return
        with self._lock:
            if not self.over.is_set():
                self._sockets.append(sock)
                return
        _shut(sock)

    def returned(self) -> None:
        """The call returned, whatever it gave, its answer read or a failure
        raised: close each client it was sent with, as its end does, so none
        stays open until the garbage collector frees it, but shut no
        connection, which nothing reads from any more. A call that ended
        closed them already."""
        with self._lock:
            if self.over.is_set() or self._returned:
                return
            self._returned = True
            closes, self._closes = list(self._closes), []
        for close in closes:
            _quietly(close)

    def closes(self, close) -> None:
        """``close()`` closes a client the call is sent with: at the call's
        end, or as it returns (:meth:`returned`), or at once once it did
        either."""
        if not callable(close):
            return
        with self._lock:
            if not (self.over.is_set() or self._returned):
                self._closes.append(close)
                return
        _quietly(close)


def _current_call() -> _Call | None:
    """The model call this thread makes now, under a bound; None outside one."""
    calls = getattr(_held_here, "calls", None)
    return calls[-1] if calls else None


def _end_if_ended() -> None:
    """Raise :class:`CallEnded` when the model call this thread makes now
    must end (:func:`bounded`), ending it."""
    call = _current_call()
    if call is not None and call.must_end():
        call.end()
        raise CallEnded()


def _reads_from(stream) -> None:
    """The model call this thread makes now reads its answer from *stream*'s
    socket (:func:`_socket_of`), which its end shuts, when the call is made
    under a bound."""
    call = _current_call()
    if call is not None:
        call.reads_from(_socket_of(stream))


def _pause(seconds: float) -> None:
    """Wait *seconds* before a request is sent again, within the call it is
    for: a call made under a bound that must end raises :class:`CallEnded`
    then, and sends nothing again."""
    call = _current_call()
    if call is None:
        time.sleep(seconds)
        return
    ends_at = time.monotonic() + seconds
    while not call.over.wait(min(CALL_WATCH_S, max(0.0, ends_at - time.monotonic()))):
        _end_if_ended()
        if time.monotonic() >= ends_at:
            return
    raise CallEnded()


@contextmanager
def _watched():
    """The model call the block makes, under every bound this thread is in
    (:func:`bounded`), or None in none, which is the thread's current call
    (:func:`_current_call`) until the block ends, a stream's while it is
    read. A call a bound ends already raises :class:`CallEnded` before
    anything is sent. As the block ends, the clients the call was sent with
    are closed (:meth:`_Call.returned`), whether it answered or raised."""
    ends = tuple(_held("ends"))
    call = _Call(ends) if ends else None
    if call is not None and call.must_end():
        raise CallEnded()
    calls = _held("calls")
    calls.append(call)
    try:
        yield call
    finally:
        _let_go(calls, call)
        if call is not None:
            call.returned()


class _Handoff:
    """One request of a call made under a bound, sent on a thread of its own,
    and what it gave (:func:`_abortable`)."""

    def __init__(self, call: _Call):
        self.call = call
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._left = False
        self._value = None
        self._error: BaseException | None = None

    def send(self, send) -> None:
        """``send()`` on this thread, as the call's: what it gives goes to the
        waiting thread, or is closed once that thread left; what it raises,
        the waiting thread raises."""
        _held("calls").append(self.call)
        try:
            value = send()
        except Exception as exc:
            self._raised(exc)
            return
        except BaseException as exc:
            # What no Exception handler takes, such as SystemExit, goes to the
            # waiting thread too, and ends this thread as well.
            self._raised(exc)
            raise
        with self._lock:
            if not self._left:
                self._value = value
                self._done.set()
                return
        _close(value)

    def _raised(self, exc: BaseException) -> None:
        """What ``send()`` raised, for the waiting thread to raise."""
        with self._lock:
            self._error = exc
            self._done.set()

    def wait(self):
        """What the request gave, or :class:`CallEnded` once the call must end."""
        while not self._done.wait(CALL_WATCH_S):
            if self.call.must_end():
                with self._lock:
                    self._left = not self._done.is_set()
                if self._left:
                    self.call.end()
                    raise CallEnded()
        if self._error is not None:
            raise self._error
        return self._value


def _abortable(send):
    """``send()``, one request of a call made under a bound (:func:`bounded`),
    sent on a thread of its own while this thread waits for it and asks
    every :data:`CALL_WATCH_S` whether the call must end: once it must, the
    call ends at once (:class:`CallEnded`), whatever the request still waits
    for. Outside a bound, ``send()`` as it is."""
    call = _current_call()
    if call is None:
        return send()
    handoff = _Handoff(call)
    context = contextvars.copy_context()
    threading.Thread(target=context.run, args=(handoff.send, send), name="model-call", daemon=True).start()
    return handoff.wait()


class _Pipe:
    """The stream of a call made under a bound, read on a thread of its own,
    each piece handed to the thread that reads the call (:func:`_pumped`)."""

    def __init__(self, call: _Call):
        self.call = call
        self._pieces: queue.SimpleQueue = queue.SimpleQueue()
        self._left = threading.Event()

    def read(self, events) -> None:
        """Read *events* on this thread, as the call's, until they end or the
        reader left; then close them."""
        _held("calls").append(self.call)
        try:
            for event in events:
                if self._left.is_set():
                    return
                self._pieces.put(("event", event))
            self._pieces.put(("end", None))
        except Exception as exc:
            self._pieces.put(("error", exc))
        except BaseException as exc:
            # What no Exception handler takes, such as SystemExit, goes to the
            # reading thread too, and ends this thread as well.
            self._pieces.put(("error", exc))
            raise
        finally:
            _close(events)

    def next(self) -> tuple:
        """The next ``(kind, value)``: a piece (``event``), the stream's end
        (``end``) or its error (``error``); :class:`CallEnded` instead of a
        piece, or while none comes, once the call must end."""
        while True:
            try:
                piece = self._pieces.get(timeout=CALL_WATCH_S)
            except queue.Empty:
                piece = None
            if (piece is None or piece[0] == "event") and self.call.must_end():
                self.leave()
                raise CallEnded()
            if piece is not None:
                return piece

    def leave(self) -> None:
        """The reader reads no more: the call ends, its stream at the next
        piece it reads, or at once where its connection was reached."""
        self._left.set()
        self.call.end()


def _pumped(events):
    """*events*, the stream of one request of a call made under a bound
    (:func:`bounded`), read on a thread of its own and each piece handed on
    as it comes: before it hands a piece on, and every :data:`CALL_WATCH_S`
    while it waits for one, this thread asks whether the call must end, and
    once it must, the call ends at once (:class:`CallEnded`). Outside a
    bound, *events* as they come."""
    call = _current_call()
    if call is None:
        yield from events
        return
    pipe = _Pipe(call)
    context = contextvars.copy_context()
    threading.Thread(target=context.run, args=(pipe.read, events), name="model-stream", daemon=True).start()
    over = False
    try:
        while True:
            kind, value = pipe.next()
            if kind == "event":
                yield value
                continue
            over = True
            if kind == "error":
                raise value
            return
    finally:
        if not over:
            pipe.leave()


def _read_timed_out(exc: BaseException | None) -> bool:
    """Whether *exc*, or an error it was raised from, is a read that waited
    out its timeout: the HTTP library's ``ReadTimeout`` (httpx2's), which the
    SDK raises bare from a stream or wraps in its
    ``APITimeoutError``. A connection that could not be made is not one."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if type(exc).__name__ == "ReadTimeout":
            return True
        exc = exc.__cause__
    return False


def _stopped_reading(exc: BaseException, *, cut: bool, chunks: int, first_chunk_s: float):
    """The :class:`ServerStoppedSending` a stream's failed read means, after
    *chunks* chunks, or None: the stream :class:`_Silence` *cut*, or a read
    that waited out *first_chunk_s*."""
    if cut:
        return _stopped_sending(STREAM_SILENCE_S, began=True)
    if _read_timed_out(exc):
        return _stopped_sending(first_chunk_s, began=chunks > 0)
    return None


def _stopped_sending(seconds: float, *, began: bool) -> ServerStoppedSending:
    """The error of a server that sent nothing for *seconds*: after a piece of
    the reply when the reply *began*, else after the request."""
    shown = f"{seconds:g}"
    if began:
        return ServerStoppedSending(agent_text.message("turn.server-stopped-sending", seconds=shown))
    return ServerStoppedSending(agent_text.message("turn.server-sent-nothing", seconds=shown))


def says_server_stopped_sending(text: str | None) -> bool:
    """Whether *text*, such as the error a run answered, holds the message of
    a :class:`ServerStoppedSending`: either of its messages, up to the place
    of its seconds."""
    openings = (
        agent_text.message("turn.server-stopped-sending", seconds="\0"),
        agent_text.message("turn.server-sent-nothing", seconds="\0"),
    )
    return bool(text) and any(opening.split("\0")[0] in text for opening in openings)


def run_chat_completion(
    config: ProviderConfig,
    messages: list,
    max_output_tokens: int | None = None,
    usage_out: dict | None = None,
) -> str:
    """The text of one model turn (:func:`run_chat_turn`), for a caller that
    needs nothing else."""
    return run_chat_turn(config, messages, max_output_tokens, usage_out).text


def stream_chat_turn(
    config: ProviderConfig,
    messages: list,
    max_output_tokens: int | None = None,
    usage_out: dict | None = None,
    *,
    tools: list | None = None,
    tool_choice: str = "auto",
    finish: dict | None = None,
    thinking_tokens: int | None = None,
):
    """Streaming twin of :func:`run_chat_turn`: yields the turn's events as they
    arrive. A text delta is a bare string; a native tool call is a
    :class:`ToolCall`, yielded once the call is complete. *finish*, when
    given, gets what the whole turn's :class:`ChatTurn` carries besides them
    once the stream has ended: the stop reason (``reason``), ``thinking``
    when the model's thinking came apart from its reply, the limit the
    request that answered carried, when it carried one (``limit``), and
    ``thinking_room_refused``. ``thinking_tokens`` is the room a model that
    thinks gets on top of a limit (see the module docstring).

    Same provider dispatch and message handling. Callers that stop iterating
    close the underlying provider stream. A refusal of the offered tools raises
    :class:`NativeToolsRefused`, and one of a request too long for the
    model's context window :class:`ContextWindowExceeded`, which an endpoint
    gives before any event; a refusal of a request that carries a picture
    raises :class:`PicturesRefused` instead, as in :func:`run_chat_turn`. An
    OpenAI-compatible or a Gemini stream that ends with no finish reason
    raises :class:`ReplyCutShort` after its last event, and an
    OpenAI-compatible one whose server stops sending raises
    :class:`ServerStoppedSending`. A Gemini stream Gemini
    stopped for another reason than the reply's end or the output cap raises
    :class:`ReplyWithheld` after its last event, as a whole turn raises it.
    A stream made under a bound ends once the bound says so, between two
    events or while it waits for one, raising :class:`CallEnded`
    (:func:`bounded`).

    The model reads no saved key, and what it raises holds none, as in
    :func:`run_chat_turn`.
    """
    keys = _call_keys(config)
    with _watched():
        events = _stream_chat_turn(config, _as_read(messages, keys), max_output_tokens, usage_out, tools,
                                   tool_choice, finish, thinking_tokens)
        started = False
        try:
            for event in events:
                started = True
                yield event
        except CallEnded:
            raise
        except Exception as exc:
            _note_the_end(exc, config)
            if not started and _status_code_of(exc) in _PICTURE_REFUSALS and _carries_pictures(messages):
                raise PicturesRefused(keys.text(_in_its_place(exc, config))) from (None if keys else exc)
            if not started and _too_long(exc):
                raise ContextWindowExceeded(keys.text(_in_its_place(exc, config))) from (None if keys else exc)
            if tools and not started and _status_code_of(exc) in (400, 422):
                raise NativeToolsRefused(keys.text(_in_its_place(exc, config))) from (None if keys else exc)
            if not keys:
                raise
            raise _without_keys(exc, keys) from None
        finally:
            events.close()


def _stream_chat_turn(config, messages, max_output_tokens, usage_out, tools, tool_choice, finish=None,
                      thinking_tokens=None):
    if config.api_type == "testing":
        # The scripted reply, delivered as a single chunk. Splitting it would
        # only test the splitter: what the SSE runtime needs from a provider
        # is a deterministic sequence of deltas, and one is a sequence.
        sink: dict = {}
        turn = _scripted_turn(config, messages, sink, tools=tools, tool_choice=tool_choice)
        _summed_usage(usage_out, [sink])
        if turn.text or not turn.tool_calls:
            yield turn.text
        yield from turn.tool_calls
        if finish is not None:
            finish.update(reason=turn.stop_reason, thinking=turn.thinking)
        return
    yield from _streamed_with_room(
        config, max_output_tokens, thinking_tokens, usage_out, finish,
        lambda limit, sink, ended: _pumped(_one_stream(config, messages, limit, sink, tools, tool_choice, ended)),
        pictures=_carries_pictures(messages),
    )


def _one_stream(config, messages, max_output_tokens, usage_out, tools, tool_choice, finish):
    """One request of a streamed turn, *max_output_tokens* its limit, or
    none: its events, and how it ended, in *finish*. An Anthropic request
    that asks for none carries its model's longest reply, which *finish*
    names (``limit``)."""
    api_type = config.api_type
    if api_type == "anthropic":
        import anthropic
        client = _anthropic_client(config)
        create_kwargs = {}
        if tools:
            create_kwargs = {"tools": _anthropic_tools(tools), "tool_choice": {"type": tool_choice}}
        limit = max_output_tokens or _anthropic_max_tokens(config, client)
        if not max_output_tokens:
            finish["limit"] = limit
        with client.messages.stream(
            model=config.model,
            system=_anthropic_system(messages, anthropic.NOT_GIVEN),
            messages=_anthropic_messages(messages),
            max_tokens=limit,
            **create_kwargs,
        ) as stream:
            _reads_from(stream)
            for text in stream.text_stream:
                if text:
                    yield text
            try:
                final = stream.get_final_message()
            except Exception:
                final = None  # usage is best-effort; the reply already streamed
            if final is not None:
                _anthropic_usage(usage_out, getattr(final, "usage", None))
                finish["reason"] = str(getattr(final, "stop_reason", "") or "")
                if _anthropic_thinking(final):
                    finish["thinking"] = True
                if tools:
                    yield from _anthropic_calls(final)
    elif api_type == "gemini":
        contents = _gemini_contents(messages)
        asked = _gemini_config(messages, max_output_tokens, tools, tool_choice)
        calls: list = []
        reason = ""
        started = time.monotonic()
        # The client stays open while its stream is read, and closes it when
        # its reader stops.
        with _gemini_client(config, GEMINI_WAIT_S) as client:
            chunks = _gemini_resent(lambda: _gemini_begun(
                client.models.generate_content_stream(model=config.model, contents=contents, config=asked),
                usage_out,
            ))
            for chunk in chunks:
                # The usage a chunk reports counts every chunk before it.
                _gemini_usage(usage_out, getattr(chunk, "usage_metadata", None))
                # The last chunk that names a finish reason has the turn's.
                reason = _gemini_stop_reason(chunk) or reason
                text = _gemini_text(chunk)
                if text:
                    yield text
                if tools:
                    calls.extend(_gemini_calls(chunk, tools))
        # A finish reason the API leaves unspecified is none at all.
        finish["reason"] = "" if reason == "FINISH_REASON_UNSPECIFIED" else reason
        yield from calls
        # Ended with no finish reason, it was cut short; stopped by Gemini, it
        # is only a part of the reply. Either raises after its last piece, as
        # an OpenAI-compatible stream cut short does.
        _finished(finish, started)
        _gemini_stopped(reason)
    else:  # openai_compatible (default)
        started = time.monotonic()
        yield from _openai_events(config, messages, max_output_tokens, usage_out, tools, tool_choice,
                                  finish=finish)
        _finished(finish, started)


def stream_chat_completion(
    config: ProviderConfig,
    messages: list,
    max_output_tokens: int | None = None,
    usage_out: dict | None = None,
):
    """The text deltas of :func:`stream_chat_turn`, for a caller that needs
    nothing else."""
    for event in stream_chat_turn(config, messages, max_output_tokens, usage_out):
        if isinstance(event, str):
            yield event


#: The base entry's page of the words the native-tools trial and /monitor's
#: check of a model send, a section each, read when they are sent: the
#: trial's message, the description of the tool it offers, and the check's
#: message.
CHECKS_PAGE = "model-checks.md"
#: The name of the one tool a native-tools trial offers, which both of the
#: trial's sections of :data:`CHECKS_PAGE` say where they hold ``{tool}``.
#: The tool does nothing: the trial only learns whether the model calls it.
_TRIAL_TOOL_NAME = "ping"


def _checks_section(name: str, **values: str) -> str:
    """The section *name* of :data:`CHECKS_PAGE`, each place it holds, such
    as ``{tool}``, filled from *values*. Raises ``AgentTextError``, naming
    the page and the section, when the section has no place for a value or
    keeps one no value fills."""
    where = f"{agent_text.PAGE_PREFIX}{CHECKS_PAGE}, section {name}"
    return agent_text.fill(agent_text.section(CHECKS_PAGE, name), values, where)


def _trial_tool() -> dict:
    """The one tool a native-tools trial offers, in the shape a run's tools
    are given, its description the section ``native-tools-trial-tool`` of
    :data:`CHECKS_PAGE`, which names the tool."""
    return {
        "name": _TRIAL_TOOL_NAME,
        "description": _checks_section("native-tools-trial-tool", tool=_TRIAL_TOOL_NAME),
        "parameters": {"type": "object", "properties": {}},
    }


def _trial_messages() -> list:
    """What a native-tools trial asks: the section ``native-tools-trial`` of
    :data:`CHECKS_PAGE`, which names the tool."""
    return [{"role": "user", "content": _checks_section("native-tools-trial", tool=_TRIAL_TOOL_NAME)}]


def _reply_check_messages() -> list:
    """What /monitor's check of each of this Curio's own models asks it
    (:func:`model_reply_outcome`): the section ``reply-check`` of
    :data:`CHECKS_PAGE`, one short reply, capped as the trial is."""
    return [{"role": "user", "content": _checks_section("reply-check")}]


#: The trial's output cap, and the room a model that thinks gets on top of it
#: (see the module docstring). On 11-03 gemma4 behind vLLM, which counts its
#: thinking against the cap, spent the trial's 32 tokens thinking (finish
#: ``length``, no call) when the trial had no room, so every account on it
#: kept "fenced"; with the room it called the tool after 47 tokens, in 0.6 s.
#: The trial runs before the run's first call, so its room stays small, as
#: the title's does.
TRIAL_MAX_TOKENS = 32
TRIAL_THINKING_TOKENS = 1024
#: The output cap of /monitor's check of a model: the trial's, with no room
#: for thinking, as the check needs only an answer, not a whole reply.
REPLY_CHECK_MAX_TOKENS = TRIAL_MAX_TOKENS
#: How long any one read of the trial waits, where a turn waits
#: :data:`FIRST_CHUNK_S`. The trial's whole reply with the room, 1,056 tokens,
#: takes 22 s at the 48 tokens a second that vLLM server streamed gemma4 at,
#: so a server that holds the whole reply back until it ends, as a tool
#: parser may hold a call, answers inside this wait at half that pace; a
#: proxy before the server cuts a request silent this long anyway (nginx:
#: 60 s). It is half of :data:`STREAM_SILENCE_S`, so the trial never comes to
#: that limit.
TRIAL_WAIT_S = 60.0
#: Why a trial answered as it did (``probe_native_tools``): the model called
#: the tool; the endpoint refused it (a 400 or a 422); the model ended its
#: reply without calling it; the trial's limit cut the reply before a call,
#: the room included; the endpoint could not be asked; or a bound the trial
#: was made under ended it before the endpoint answered (:func:`bounded`).
TRIAL_CALLED = "called"
TRIAL_REFUSED = "refused"
TRIAL_IGNORED = "ignored"
TRIAL_CUT = "cut"
TRIAL_UNANSWERED = "unanswered"
TRIAL_ENDED = "ended"


def probe_native_tools(config: ProviderConfig, usage_out: dict | None = None) -> tuple[bool | None, str, str]:
    """Ask an OpenAI-compatible endpoint whether ``config.model`` calls tools
    natively: a short request offering one tool, asked as a turn is
    (:func:`_openai_whole_turn`, streamed) with the room a model that thinks
    gets (:func:`_asked_with_room`). A trial the cap cut before a word or a
    call is asked again once with :data:`TRIAL_THINKING_TOKENS` of room, and
    an endpoint seen thinking is asked with it at once. Each read waits at
    most :data:`TRIAL_WAIT_S`. A trial made under a bound (:func:`bounded`),
    as a run's preparation makes it, a turn's or a delegate's, is a call the
    bound ends as it ends a turn's: within :data:`CALL_WATCH_S` of Stop or
    the clock, whatever it waits for, its connection shut.

    Returns ``(tools, reason, cause)``, the cause one of the ``TRIAL_*``
    values: ``True`` when the reply calls the tool; ``False`` on a 400 or 422
    (the server takes no tools for this model) or a reply that ends without
    calling it; ``None`` when the trial's limit still cut the reply before a
    call, which says nothing of the tools, when the endpoint could not
    answer at all, or when a bound ended the trial before it answered. The
    requests are charged; their usage, summed, lands in *usage_out*. The
    trial's words are read before it is asked, so a page that cannot be read
    raises rather than read as an answer.
    """
    messages, tool = _trial_messages(), _trial_tool()
    try:
        with _watched():
            turn = _asked_with_room(
                config, TRIAL_MAX_TOKENS, TRIAL_THINKING_TOKENS, usage_out,
                lambda limit, sink: _abortable(lambda: _openai_whole_turn(
                    config, list(messages), limit, sink, [tool],
                    # As a run asks: some servers take tools but refuse a stated choice.
                    "auto", None, first_chunk_s=TRIAL_WAIT_S,
                )),
            )
    except CallEnded as exc:
        # Stop or the clock: the endpoint said nothing of the tools.
        return None, str(exc), TRIAL_ENDED
    except Exception as exc:  # noqa: BLE001 - every failure is an answer here
        if _status_code_of(exc) in (400, 422):
            return False, f"the endpoint refused a tool: {_in_its_place(exc, config)}", TRIAL_REFUSED
        return None, f"could not ask the endpoint: {_redacted(exc, config)}", TRIAL_UNANSWERED
    if turn.tool_calls:
        return True, "the model called the tool it was offered", TRIAL_CALLED
    if turn.cut_at_output_cap:
        how = ("while the model was still thinking" if turn.thinking and _wrote_nothing(turn.text, ())
               else "before the model called the tool")
        return None, f"the trial's output limit of {turn.output_limit:,} tokens ran out {how}", TRIAL_CUT
    return False, "the model answered without calling the tool it was offered", TRIAL_IGNORED


#: Why a picture trial answered as it did (:func:`probe_pictures`), beside
#: the native-tools trial's causes it shares (refused, cut, unanswered,
#: ended): the model read the picture's number, or answered without it.
TRIAL_READ = "read"
TRIAL_MISREAD = "misread"


def _picture_trial_messages() -> list:
    """What a picture trial asks: the section ``picture-trial`` of
    :data:`CHECKS_PAGE`, with a picture of the number it asks for
    (``pictures.TRIAL_NUMBER``)."""
    from utk_curio.backend.app.agents.domain import pictures

    return [{"role": "user", "content": _checks_section("picture-trial"),
             "pictures": [Picture(pictures.drawn_number(pictures.TRIAL_NUMBER))]}]


def _picture_trial_turn(config: ProviderConfig, messages: list, limit, sink: dict) -> ChatTurn:
    """One request of a picture trial, as a turn on *config* asks it: an
    OpenAI-compatible model through a turn's stream, each read waiting at most
    :data:`TRIAL_WAIT_S`, an Anthropic or Gemini model by one whole request."""
    if config.api_type in ("anthropic", "gemini"):
        return _one_turn(config, list(messages), limit, sink, None, "auto", None)
    return _openai_whole_turn(config, list(messages), limit, sink, None, "auto", None, first_chunk_s=TRIAL_WAIT_S)


def probe_pictures(config: ProviderConfig, usage_out: dict | None = None) -> tuple[bool | None, str, str]:
    """Ask *config*'s model whether it sees pictures: a short request with a
    picture of a number and the question ``picture-trial`` of
    :data:`CHECKS_PAGE`, placed as a run's pictures are, asked as a turn is,
    with the room a model that thinks gets (:func:`_asked_with_room`), as the
    native-tools trial is asked (:func:`probe_native_tools`), on every API.

    Returns ``(pictures, reason, cause)``: ``True`` when the reply holds the
    number (:data:`TRIAL_READ`); ``False`` on a 400 or 422, the endpoint
    taking no picture for this model (:data:`TRIAL_REFUSED`), or a reply
    without the number (:data:`TRIAL_MISREAD`), as a gateway that drops a
    picture makes it; ``None`` when the trial's limit cut the reply before a
    word, when the endpoint could not answer at all, or when a bound ended the
    trial before it answered, none of which says anything of pictures. The
    requests are charged; their usage, summed, lands in *usage_out*."""
    from utk_curio.backend.app.agents.domain import pictures

    messages = _picture_trial_messages()
    try:
        with _watched():
            turn = _asked_with_room(
                config, TRIAL_MAX_TOKENS, TRIAL_THINKING_TOKENS, usage_out,
                lambda limit, sink: _abortable(lambda: _picture_trial_turn(config, messages, limit, sink)),
                pictures=True,
            )
    except CallEnded as exc:
        return None, str(exc), TRIAL_ENDED
    except Exception as exc:  # noqa: BLE001 - every failure is an answer here
        if _status_code_of(exc) in (400, 422):
            return False, f"the endpoint refused a picture: {_in_its_place(exc, config)}", TRIAL_REFUSED
        return None, f"could not ask the endpoint: {_redacted(exc, config)}", TRIAL_UNANSWERED
    if pictures.says_number(turn.text, pictures.TRIAL_NUMBER):
        return True, "the model read the number in the picture", TRIAL_READ
    if turn.cut_at_output_cap and _wrote_nothing(turn.text, ()):
        return None, f"the trial's output limit of {turn.output_limit:,} tokens ran out before a word", TRIAL_CUT
    return False, "the model answered without the number in the picture", TRIAL_MISREAD


class ModelListingUnavailable(RuntimeError):
    """The endpoint could not be asked what it serves.

    Carries the reason so API Settings can say *why* the list is missing rather
    than only that it is: a rejected key, an unreachable host and an endpoint
    with no listing route are three different things for the user to fix.
    """


def list_provider_models(config: ProviderConfig, *, timeout: float = 20.0,
                         max_retries: int | None = None) -> list[str]:
    """The model ids *config*'s endpoint says it serves.

    Lives here for the same reason every other provider call does: this module
    is the one place raw provider SDKs are imported (see the module docstring).
    The route used to import ``openai`` directly, which also meant Anthropic and
    Gemini were reported as unlistable when in fact nobody had asked them
    (#241) - both SDKs have had a models endpoint for some time.

    *timeout* bounds each wait of the listing, whichever the provider, and
    *max_retries*, when given, how often a listing is asked again: by the
    OpenAI and Anthropic SDKs' own retries, after a 408, 409 or 429, a 5xx, a
    refused or dropped connection or a timeout; for Gemini, only after a 503,
    the server turning it down at once as busy (:func:`_gemini_waits`).
    Without it, those SDKs retry as they do by default, and a Gemini listing
    turned down with a 503 is sent again after each wait of
    :data:`_RESEND_WAITS_S`.

    An Anthropic or Gemini listing asks where that provider's turns go
    (:func:`_provider_base_url`); an OpenAI-compatible one asks ``base_url``
    whenever it holds one.

    Raises :class:`ModelListingUnavailable` when the endpoint cannot answer. The
    caller decides what to do about that; ``model_catalog`` holds the fallback.
    """
    retries = {} if max_retries is None else {"max_retries": max_retries}
    api_type = (config.api_type or "").strip()

    if not (config.api_key or "").strip():
        # No credential means no listing anywhere: OpenAI, Anthropic and Gemini
        # all authenticate their models endpoint. Refusing here rather than
        # sending "no-key" keeps a user who has not pasted a key yet from
        # waiting out a socket timeout for a foregone 401.
        raise ModelListingUnavailable(
            "Add an API key above to ask this provider what it serves."
        )

    try:
        if api_type == "anthropic":
            client = _anthropic_client(config, timeout=timeout, **retries)
            return sorted(
                {m.id for m in client.models.list() if getattr(m, "id", None)}
            )

        if api_type == "gemini":
            out: set[str] = set()
            with _gemini_client(config, timeout) as client:
                # Each page past the first is asked as the listing is read.
                for m in _gemini_resent(client.models.list, _gemini_waits(max_retries)):
                    methods = getattr(m, "supported_actions", None) or []
                    # Embedding and tuning-only models are listed too, and offering
                    # one as the chat model produces a failure at the first agent
                    # run rather than here.
                    if "generateContent" not in methods:
                        continue
                    name = getattr(m, "name", "") or ""
                    # The API returns "models/gemini-2.0-flash"; every other place
                    # in Curio names the bare id.
                    out.add(name.split("/", 1)[-1] if name.startswith("models/") else name)
            return sorted(n for n in out if n)

        # openai_compatible (default), which also covers Ollama, vLLM, Groq, ...
        kwargs: dict = {"api_key": config.api_key, "timeout": timeout, **retries}
        if config.base_url:
            kwargs["base_url"] = config.base_url
        listing = _sdk("openai", config, **kwargs).models.list()
        return sorted({m.id for m in listing.data if getattr(m, "id", None)})
    except Exception as exc:  # noqa: BLE001 - every SDK failure is one answer here
        # A rejected key, an unreachable host and an endpoint without a models
        # route all mean "cannot offer a live choice".
        raise ModelListingUnavailable(f"Could not list models: {_redacted(exc, config)}") from exc


def model_listing_outcome(config: ProviderConfig, *, seconds: float) -> service_checks.Outcome:
    """Whether *config*'s endpoint lists the models it serves, asked once,
    with no retry, each wait at most *seconds*: /monitor's check of this
    Curio's own endpoints, which spends no tokens. It asks the endpoint
    itself (:func:`list_provider_models`), never the list API Settings
    remembers, so a failing endpoint reads Offline whatever it listed before.

    Read by what failed, its kind and the status it carries, never its text,
    which can name the endpoint's address: Offline with that status, timed
    out or no answer (:func:`_unanswered`); Query issue for an answer the
    SDK could not read, a request the HTTP library would not send as it was,
    or a list of no models."""
    try:
        models = list_provider_models(config, timeout=seconds, max_retries=0)
    except ModelListingUnavailable as exc:
        return _listing_outcome(exc.__cause__)
    if not models:
        return service_checks.query_issue(service_checks.NO_RESULTS)
    return service_checks.online()


def model_reply_outcome(config: ProviderConfig, *, seconds: float) -> service_checks.Outcome:
    """Whether *config*'s model answers: /monitor's check of each of this
    Curio's own models, which a listing cannot tell, as a gateway lists the
    models its settings name whether or not their servers answer. One short
    reply (:func:`_reply_check_messages`, at most
    :data:`REPLY_CHECK_MAX_TOKENS` output tokens), asked as a turn asks it,
    once: no retry, nothing sent again, each wait at most *seconds*. An
    OpenAI-compatible model is asked through a turn's stream
    (:func:`_openai_whole_turn`), an Anthropic or Gemini model by one request
    of a client of that limit. The check never counts on the monitor's LLM
    performance (:func:`_counted`), and its usage reaches no sink.

    Online for any reply that came whole: its text, its thinking alone, or
    one the cap cut. What failed is read by its kind and the status it
    carries, never its text, which can name the endpoint's address or a
    server behind it, as :func:`model_listing_outcome` reads it: Offline with
    that status, timed out (a server that stopped sending among them) or no
    answer; Query issue for an answer that cannot be read, a stream that
    ended before the model finished, or a reply Gemini withheld. An error a
    gateway sends inside a stream it opened with a 2xx, as LiteLLM does when
    a model's server is down, reads Offline: with the HTTP status the error
    names, else no answer. A configuration with no key reads Offline, and
    nothing is sent. The check's words are read before it is asked, so a page
    that cannot be read raises rather than read as the model's state."""
    if not (config.api_key or "").strip():
        # Refused before asking, as the listing refuses: nothing answers a request with no key.
        return service_checks.offline(service_checks.NO_ANSWER)
    messages = _reply_check_messages()
    try:
        _ask_for_a_reply(config, messages, seconds)
    except (ReplyCutShort, ReplyWithheld):
        return service_checks.query_issue(service_checks.UNREADABLE)
    except ServerStoppedSending:
        return service_checks.offline(service_checks.TIMED_OUT)
    except Exception as exc:  # noqa: BLE001 - every failure is an outcome, read by its kind alone
        _note_the_end(exc, config)
        return _reply_outcome(exc)
    return service_checks.online()


def _ask_for_a_reply(config: ProviderConfig, messages: list, seconds: float) -> None:
    """The one request of :func:`model_reply_outcome`, which asks *messages*,
    each wait at most *seconds*. Raises what it failed with."""
    if config.api_type == "anthropic":
        import anthropic

        with _anthropic_client(config, timeout=seconds, max_retries=0) as client:
            client.messages.create(
                model=config.model,
                system=_anthropic_system(messages, anthropic.NOT_GIVEN),
                messages=_anthropic_messages(messages),
                max_tokens=REPLY_CHECK_MAX_TOKENS,
            )
    elif config.api_type == "gemini":
        contents = _gemini_contents(messages)
        asked = _gemini_config(messages, REPLY_CHECK_MAX_TOKENS, None, None)
        with _gemini_client(config, seconds) as client:
            # No waits: a request Gemini turns down as busy is not sent again.
            response = _gemini_resent(
                lambda: client.models.generate_content(model=config.model, contents=contents, config=asked), ()
            )
        _gemini_withheld(response, whole=True)
    else:  # openai_compatible (default)
        _openai_whole_turn(config, messages, REPLY_CHECK_MAX_TOKENS, None, None, None, None,
                           first_chunk_s=seconds, resend=False)


def _reply_outcome(cause: BaseException) -> service_checks.Outcome:
    """What a reply check that raised *cause* found: as a listing's
    (:func:`_listing_outcome`), but for an error a gateway sent inside a
    stream it opened with a 2xx (:func:`_sent_in_the_stream`), which carries
    no status of a response, and reads Offline: with the HTTP status it
    names (:func:`_named_status`), else no answer. Such an error is told
    first, since its ``code``, a number as much as digits, is the event's
    word, never a status the endpoint answered with: a 200, a 0 or a 600 it
    names reads no answer."""
    if _sent_in_the_stream(cause):
        named = _named_status(cause)
        if named is not None:
            return service_checks.offline(service_checks.HTTP_STATUS, http_status=named)
        return service_checks.offline(service_checks.NO_ANSWER)
    return _listing_outcome(cause)


#: The HTTP status of each kind of error of Anthropic's API, which an error
#: event of a stream names by its kind alone.
_ANTHROPIC_STATUSES = {
    "invalid_request_error": 400, "authentication_error": 401, "billing_error": 402, "permission_error": 403,
    "not_found_error": 404, "request_too_large": 413, "rate_limit_error": 429, "api_error": 500,
    "timeout_error": 504, "overloaded_error": 529,
}


def _sent_in_the_stream(exc: BaseException) -> bool:
    """Whether *exc* is an SDK's error for an error event in a stream its
    server opened with a 2xx: the OpenAI SDK's ``APIError`` itself, not one
    of its kinds for a status, a connection, or an answer it could not read,
    or the Anthropic SDK's ``APIStatusError``, which carries that 2xx beside
    the event it holds as its ``body``."""
    if type(exc).__module__.partition(".")[0] == "anthropic":
        import anthropic

        return isinstance(exc, anthropic.APIStatusError) and 200 <= exc.status_code < 300
    import openai

    return isinstance(exc, openai.APIError) and not isinstance(
        exc, (openai.APIStatusError, openai.APIConnectionError, openai.APIResponseValidationError)
    )


def _named_status(exc: BaseException) -> int | None:
    """The HTTP error status (400 to 599) an error event names in its
    ``code``, a number or its digits as LiteLLM writes it (``"500"``), read
    from the SDK's error or the event's body, or by Anthropic's kind of the
    error (:data:`_ANTHROPIC_STATUSES`); None when it names none."""
    body = getattr(exc, "body", None)
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and isinstance(error.get("type"), str) and error["type"] in _ANTHROPIC_STATUSES:
        return _ANTHROPIC_STATUSES[error["type"]]
    for code in (getattr(exc, "code", None), body.get("code") if isinstance(body, dict) else None):
        number = int(code) if isinstance(code, str) and code.isascii() and code.isdigit() else code
        if isinstance(number, int) and not isinstance(number, bool) and 400 <= number <= 599:
            return number
    return None


def _listing_outcome(cause: BaseException | None) -> service_checks.Outcome:
    if cause is None:
        # Refused before asking: an endpoint with no key, which nothing answers.
        return service_checks.offline(service_checks.NO_ANSWER)
    status = _status_code_of(cause)
    if status is not None and 200 <= status < 300:
        # A 2xx whose body the SDK refused (OpenAI's APIResponseValidationError).
        return service_checks.query_issue(service_checks.UNREADABLE)
    if status is not None:
        return service_checks.offline(service_checks.HTTP_STATUS, http_status=status)
    if service_checks.timed_out(cause):
        return service_checks.offline(service_checks.TIMED_OUT)
    if _unanswered(cause):
        return service_checks.offline(service_checks.NO_ANSWER)
    # Neither a status nor a failure to get an answer: an answer the SDK
    # could not read, or a request the HTTP library would not send as it was.
    return service_checks.query_issue(service_checks.UNREADABLE)


#: The kinds of the HTTP library's own errors (``httpx2``'s, which Gemini's
#: SDK raises as they are) that say the endpoint gave no answer, by name: a
#: connection that could not be made or that dropped while it was written or
#: read (``NetworkError``), a server that broke HTTP's protocol, such as one
#: that closed the connection before a whole answer (``RemoteProtocolError``),
#: and a proxy that could not reach the server
#: (``ProxyError``). A request the library refused to send as it was, its
#: own fault (``LocalProtocolError``, ``UnsupportedProtocol``), is none.
_NO_ANSWER_KINDS = frozenset({"NetworkError", "RemoteProtocolError", "ProxyError"})


def _unanswered(exc: BaseException) -> bool:
    """Whether *exc*, or a failure it was raised from, says the endpoint gave
    no answer: an OS error (a refused connection, a name that does not
    resolve), an SDK's connection error, or an HTTP library's error of
    :data:`_NO_ANSWER_KINDS`, by the names of its kinds."""
    seen: set[int] = set()
    cause: BaseException | None = exc
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, OSError) or any(
            "Connect" in kind.__name__ or kind.__name__ in _NO_ANSWER_KINDS for kind in type(cause).__mro__
        ):
            return True
        cause = cause.__cause__ or cause.__context__
    return False


def _too_long(exc: BaseException) -> bool:
    """Whether *exc* is a server's refusal of a request too long for its
    model's context window: a 400 whose text says so
    (:data:`_CONTEXT_WINDOW_WORDS`, see the module docstring)."""
    if _status_code_of(exc) != 400:
        return False
    text = str(exc).lower()
    return any(words in text for words in _CONTEXT_WINDOW_WORDS)


def is_refusal(exc: BaseException) -> bool:
    """Whether *exc* is a model's server refusing the request itself: a 400,
    a 413 or a 422 (:func:`_said`)."""
    return bool(_said(exc) & set(_PICTURE_REFUSALS))


def is_too_many_requests(exc: BaseException) -> bool:
    """Whether *exc* is a model's server that gets too many requests: a 429
    (:func:`_said`)."""
    return 429 in _said(exc)


def _said(exc: BaseException) -> set:
    """The HTTP status a model's server gave the request that raised *exc*:
    the one it answered with, and the one an error it sent in a stream it
    had opened names, which the outcome *exc* keeps has
    (:func:`_note_the_outcome`)."""
    return {_status_code_of(exc), getattr(getattr(exc, _OUTCOME, None), "http_status", None)} - {None}


def _status_code_of(exc: Exception) -> int | None:
    # ``code`` is where Gemini's errors keep it (google-genai's ``APIError``,
    # whose ``status`` is a name).
    for attribute in ("status_code", "status", "http_status", "code"):
        value = getattr(exc, attribute, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None
