"""What a chat endpoint can do beyond text: call tools natively, take a JSON
schema for its reply, and see pictures (:func:`picture_capability`).

A run speaks the fenced ``curio.v1`` protocol unless its LLM configuration can
do better. No OpenAI-compatible route says whether a server supports tools, and
support varies per model, so the answer comes from one of:

- **the table**: Anthropic's and Gemini's own APIs and OpenAI's own endpoint
  take both, as their APIs define them. An Anthropic or Gemini configuration
  is on its provider's own API when ``providers._provider_base_url`` sends
  its requests to the provider's own host (:func:`_on_the_providers_host`),
  as it does for every user's configuration and for a section of
  ``--llm-endpoint-file`` that names no other base URL;
- **a trial**: any other OpenAI-compatible server is asked once per model, with
  a charged request offering one tool (``providers.probe_native_tools``),
  asked as a turn is, with the room a model that thinks gets. A reply that
  calls it means native tools; a 400, or a reply that ends without calling
  it, means the fenced protocol. The answer is recorded per account with its
  cause (``model_catalog.remember_chat_capabilities``) and the trial's tokens
  go to the ledger with the configuration's id;
- **a gateway**: an Anthropic or Gemini section at a base URL of its own is
  an endpoint the table does not know, which no trial asks, since the trial
  speaks OpenAI's API. It is offered native tools and, as every endpoint the
  table does not know, no reply schema, until it refuses a run's tools
  (:func:`record_native_refusal`), which is recorded as a trial's answer is;
- **the script**: the scripted provider answers what a test scripted, fenced by
  default (``testing_provider.scripted_chat_capabilities``).

An endpoint that cannot be asked right now (offline, a rejected key) gets the
fenced protocol without a record, so it is asked again next time, and so does
a trial its limit cut before the model called the tool, the room included: a
model still thinking says nothing of the tools. So does a trial the run's
Stop or clock ended before the endpoint answered
(``providers.TRIAL_ENDED``).

A record kept before answers kept their cause still answers, but for one: the
fenced protocol because "the model answered without calling the tool it was
offered", which the trial, asked then with 32 tokens and no room, also said of
a reply the cap cut while the model was still thinking. That endpoint is asked
again (:func:`_still_holds`).

A run offered native tools that its endpoint refuses (a 400 or 422), without
the skills picked for its message too when it held some (``turn_loop``),
carries on with the fenced protocol. Once that fenced call succeeds, the
refusal is the answer for an endpoint the table does not know
(:func:`record_native_refusal`), so the next run starts fenced. A refusal of a
request that carries a picture (``providers.PicturesRefused``) is none of the
tools: the run asks again with a line in place of each picture, on the same
protocol, and nothing is recorded, nor is the picture trial's answer changed.

A manifest's ``providerRequirements`` is a preference: nothing here refuses a
run because its configuration lacks a capability.
"""

from __future__ import annotations

from dataclasses import dataclass

from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig

SOURCE_TABLE = "table"
SOURCE_TRIAL = "trial"
SOURCE_REMEMBERED = "remembered"
SOURCE_SCRIPTED = "scripted"
SOURCE_UNKNOWN = "unknown"
SOURCE_GATEWAY = "gateway"

#: The hosts whose OpenAI-compatible API is OpenAI's own.
_OPENAI_HOSTS = ("api.openai.com",)
#: The APIs the table knows only at their provider's own host.
_PROVIDER_APIS = ("anthropic", "gemini")


@dataclass(frozen=True)
class ChatCapabilities:
    tools: bool
    structured_output: bool
    source: str
    reason: str = ""
    seen_at: str | None = None

    @property
    def protocol(self) -> str:
        """``native`` when tools are called natively, else ``fenced``."""
        return "native" if self.tools else "fenced"

    def as_dict(self) -> dict:
        return {
            "tools": self.tools,
            "structuredOutput": self.structured_output,
            "protocol": self.protocol,
            "source": self.source,
            "reason": self.reason,
            "seenAt": self.seen_at,
        }


def _host(base_url: str) -> str:
    from urllib.parse import urlsplit

    try:
        return (urlsplit(base_url or "").hostname or "").lower()
    except ValueError:
        return ""


def _on_the_providers_host(config: ProviderConfig) -> bool:
    """Whether an Anthropic or Gemini request on *config* goes to its
    provider's own host, where ``providers._provider_base_url`` sends it: a
    user's configuration's always does, and a section's unless it names a
    base URL elsewhere, such as a gateway's."""
    from utk_curio.backend.app.agents.infrastructure import providers

    own = providers._ANTHROPIC_BASE_URL if config.api_type == "anthropic" else providers._GEMINI_BASE_URL
    return _host(providers._provider_base_url(config)) == _host(own)


def _from_table(config: ProviderConfig) -> ChatCapabilities | None:
    if config.api_type in _PROVIDER_APIS and not _on_the_providers_host(config):
        return None
    if config.api_type == "anthropic":
        return ChatCapabilities(True, True, SOURCE_TABLE, "Anthropic's API takes tools and a reply schema")
    if config.api_type == "gemini":
        return ChatCapabilities(True, True, SOURCE_TABLE, "Gemini's API takes tools and a reply schema")
    if config.api_type == "openai_compatible" and _host(config.base_url) in _OPENAI_HOSTS:
        return ChatCapabilities(True, True, SOURCE_TABLE, "OpenAI's API takes tools and a reply schema")
    return None


#: The reason the trial gave, before answers kept their cause, for every reply
#: that held no call: one the model ended without calling the tool, and one
#: the trial's 32 tokens cut while the model was still thinking.
_REASON_BEFORE_CAUSES = "the model answered without calling the tool it was offered"


def _still_holds(remembered: dict) -> bool:
    """Whether a remembered answer still answers. One kept with its cause
    does (a cut trial is never kept). One kept before causes were does
    unless it may have been a cut: the fenced protocol, for
    :data:`_REASON_BEFORE_CAUSES`."""
    if remembered.get("cause"):
        return True
    return bool(remembered.get("tools")) or str(remembered.get("reason") or "") != _REASON_BEFORE_CAUSES


def chat_capabilities(config: ProviderConfig, user_key: str, *, refresh: bool = False) -> ChatCapabilities:
    """What *config* can do beyond text (see the module docstring for where the
    answer comes from). ``refresh`` sets aside what was recorded: an
    OpenAI-compatible server is asked again, and a gateway is offered tools
    again."""
    from utk_curio.backend.app.agents.repositories import (
        ledger,
        model_catalog,
    )
    from utk_curio.backend.app.agents.infrastructure import providers

    if config.api_type == "testing":
        from utk_curio.backend.app.agents.infrastructure.testing_provider import scripted_chat_capabilities

        scripted = scripted_chat_capabilities()
        return ChatCapabilities(
            bool(scripted.get("tools")), bool(scripted.get("structuredOutput")),
            SOURCE_SCRIPTED, "the scripted provider",
        )
    known = _from_table(config)
    if known is not None:
        return known
    if not refresh:
        remembered = model_catalog.remembered_chat_capabilities(
            user_key, config.api_type, config.base_url, config.model
        )
        if remembered is not None and _still_holds(remembered):
            return ChatCapabilities(
                bool(remembered.get("tools")), bool(remembered.get("structuredOutput")),
                SOURCE_REMEMBERED, str(remembered.get("reason") or ""),
                remembered.get("seenAt") if isinstance(remembered.get("seenAt"), str) else None,
            )
    if config.api_type in _PROVIDER_APIS:
        # A gateway: the trial speaks OpenAI's API, so it asks none.
        provider = "Anthropic" if config.api_type == "anthropic" else "Gemini"
        return ChatCapabilities(
            True, False, SOURCE_GATEWAY,
            f"{provider}'s API takes tools, offered at this section's own base URL until it refuses a run's",
        )
    usage: dict = {}
    tools, reason, cause = providers.probe_native_tools(config, usage_out=usage)
    ledger.record_housekeeping_usage(
        user_key, usage, note="capability-probe", llm_config_id=config.config_id
    )
    if tools is None:
        return ChatCapabilities(False, False, SOURCE_UNKNOWN, reason)
    # A server's reply schema support is not tried: the fenced protocol and the
    # validator stand in for it on every endpoint the table does not know.
    found = ChatCapabilities(tools, False, SOURCE_TRIAL, reason)
    model_catalog.remember_chat_capabilities(
        user_key, config.api_type, config.base_url, config.model,
        {"tools": found.tools, "structuredOutput": found.structured_output, "reason": reason, "cause": cause},
    )
    return found


def record_native_refusal(config: ProviderConfig, user_key: str, reason: str) -> None:
    """Remember that *config*'s endpoint refused a run's native tools, which
    the run's fenced retry then got past, so its next run starts fenced: an
    endpoint the table does not know, a gateway's Anthropic or Gemini section
    among them. For an endpoint the table knows, the table still answers: a
    refusal there means a tool the run offered was malformed, which is logged
    instead."""
    import logging

    from utk_curio.backend.app.agents.infrastructure import providers
    from utk_curio.backend.app.agents.repositories import model_catalog

    if config.api_type == "testing":
        return
    if _from_table(config) is not None:
        logging.getLogger(__name__).warning(
            "%s refused the native tools a run offered (%s); the run used the fenced protocol",
            config.api_type, reason,
        )
        return
    model_catalog.remember_chat_capabilities(
        user_key, config.api_type, config.base_url, config.model,
        {"tools": False, "structuredOutput": False,
         "reason": f"the endpoint refused a run's native tools: {reason}", "cause": providers.TRIAL_REFUSED},
    )


@dataclass(frozen=True)
class PictureCapability:
    """Whether a run on a configuration is sent pictures (``view.picture``),
    where the answer came from (``SOURCE_*``), and why."""

    pictures: bool
    source: str
    reason: str = ""
    seen_at: str | None = None


def picture_capability(config: ProviderConfig, user_key: str) -> PictureCapability:
    """Whether *config*'s model is sent pictures: what the script says for
    the scripted provider (``testing_provider.scripted_chat_capabilities``);
    else what a picture trial found for this endpoint and model, kept per
    account (``model_catalog.remember_picture_capability``); else a trial,
    asked now, the first time a run would send a picture
    (``providers.probe_pictures``), on every API, as a card cannot say
    whether the gateway before a model passes a picture on. Its tokens go to
    the ledger with the configuration's id, and its answer is kept unless it
    said nothing of pictures: an endpoint that cannot be asked right now, a
    reply the trial's limit cut before a word, or a trial the run's Stop or
    clock ended, each of which sends text this time and asks again next time.
    A model that read the picture wrong, or an endpoint that refused it, is
    sent text."""
    from utk_curio.backend.app.agents.infrastructure import providers
    from utk_curio.backend.app.agents.repositories import ledger, model_catalog

    if config.api_type == "testing":
        from utk_curio.backend.app.agents.infrastructure.testing_provider import scripted_chat_capabilities

        return PictureCapability(bool(scripted_chat_capabilities().get("pictures")), SOURCE_SCRIPTED,
                                 "the scripted provider")
    remembered = model_catalog.remembered_picture_capability(user_key, config.api_type, config.base_url, config.model)
    if remembered is not None:
        seen_at = remembered.get("seenAt")
        return PictureCapability(bool(remembered.get("pictures")), SOURCE_REMEMBERED,
                                 str(remembered.get("reason") or ""), seen_at if isinstance(seen_at, str) else None)
    usage: dict = {}
    found, reason, cause = providers.probe_pictures(config, usage_out=usage)
    ledger.record_housekeeping_usage(user_key, usage, note="picture-probe", llm_config_id=config.config_id)
    if found is None:
        return PictureCapability(False, SOURCE_UNKNOWN, reason)
    model_catalog.remember_picture_capability(
        user_key, config.api_type, config.base_url, config.model,
        {"pictures": found, "reason": reason, "cause": cause},
    )
    return PictureCapability(found, SOURCE_TRIAL, reason)
