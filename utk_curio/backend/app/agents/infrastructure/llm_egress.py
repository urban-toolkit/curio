"""Where the requests of a user's own LLM configuration may go on a hosted stack.

On a start with ``--deploy`` (``config.CURIO_NO_AUTH`` false, read at each
call), every request an SDK sends for a configuration a user chose
(``ProviderConfig.on_deployment`` false) goes out through the egress policy's
:class:`~utk_curio.backend.app.common.egress_policy.PinnedTransport`: its host
is resolved once, every address it resolves to must be public, and the
connection goes to an address that lookup returned. Every hop of a redirect
is checked the same way. The endpoints of ``--llm-endpoint-file``
(``on_deployment``) and every start without ``--deploy`` are not checked,
which is where a model server on the machine itself or its own network goes.

``providers._sdk``, the one place a client of a provider's SDK is made, asks
:func:`guarded` and gives a guarded client an HTTP client that sends through
:func:`transport_for`: for OpenAI and Anthropic, their SDK's own
``DefaultHttpxClient``, which ``_sdk`` makes around that transport, and for
Gemini, the httpx2 client of :func:`http_client`. A refused request is never
sent, and whoever asked reads :func:`refusal` alone,
whatever the host was: :class:`LlmAddressRefused` carries no other text, and
the host and the check's reason go to the server's log.
"""

from __future__ import annotations

import logging

from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.common.egress_policy import PinnedTransport

log = logging.getLogger(__name__)

#: Seams for tests: the resolver (a host to its addresses) and the dialer (a
#: host to the transport its requests go through) of every guarded transport.
#: None means the egress policy's own: ``socket.getaddrinfo`` and httpx2's
#: transport.
_resolver = None
_dialer = None


def refusal() -> str:
    """What a refused request answers its caller with: the same words for a
    host that resolves to an address that is not public and for one that
    does not resolve, naming no host, address or port. The base entry's
    ``messages.md`` holds them, since a model can read them back."""
    return agent_text.message("turn.address-refused")


class LlmAddressRefused(Exception):
    """A request of a user's own LLM configuration the address check
    refused, before any connection. Its text is always :func:`refusal`,
    a copy's and an unpickled one's too: each is made anew, with the notes
    and attributes the first one held."""

    def __init__(self) -> None:
        super().__init__(refusal())

    def __reduce__(self):
        return type(self), (), self.__dict__ or None


def _settings():
    from utk_curio.backend import config

    return config


def guarded(config) -> bool:
    """Whether the requests on *config* go through the address check: on a
    hosted stack (``--deploy``), for a configuration that is not one of this
    Curio's own endpoints."""
    return not config.on_deployment and not _settings().CURIO_NO_AUTH


def transport_for(config) -> PinnedTransport:
    """The transport every request on the guarded *config* goes through. A
    refusal logs the host, the check's reason and the configuration's id
    (none for a listing API Settings asks of what a person typed)."""

    def refuse(host: str, reason: str) -> LlmAddressRefused:
        log.warning("a request of LLM configuration %s was not sent to %r: %s", config.config_id, host, reason)
        return LlmAddressRefused()

    return PinnedTransport(resolver=_resolver, dialer=_dialer, refused=refuse)


def http_client(config):
    """An httpx2 client of its own for one SDK client on the guarded
    *config*: :func:`transport_for`, no proxy or setting from the
    environment, redirects followed, each through the check, and no wait of
    its own, as the SDK names each request's."""
    import httpx2

    return httpx2.Client(transport=transport_for(config), trust_env=False, follow_redirects=True, timeout=None)


def refused(exc: BaseException | None) -> bool:
    """Whether *exc*, or a failure it was raised from or while handling, is
    a refusal of the check: the SDKs raise their own error from what the
    transport raised."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, LlmAddressRefused):
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False
