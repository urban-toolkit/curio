"""Two Gemini requests at once, each on a key of its own, each go out on
their own key.

A Gemini request is asked with the key of the configuration it runs on: a
user's own, or this Curio's own endpoint's. Two requests run at once when
two people ask at once, or a person asks while /monitor lists this Curio's
models. Each must reach Google on its own key: one that went out on the
other's would be billed to and rate limited on that account, and its prompt
would reach Google under that account's project.

Here the first request sets its key and waits there until the second has
been asked and answered whole; then it sends. The key each request goes out
on is read where the SDK hands the request to its transport, a fake one, so
nothing leaves the machine.
"""

from __future__ import annotations

import threading

import pytest

#: The name of the first request's thread: only it waits once its key is set.
FIRST_THREAD = "first-gemini-request"
#: Made-up keys, one for each request.
FIRST_KEY = "key-of-the-first-request"
SECOND_KEY = "key-of-the-second-request"
#: The longest any wait of the test lasts: a hook that never fires fails it.
_WAIT_S = 30.0


def _send_through_a_fake_transport(monkeypatch, sent: list, after_the_key_is_set) -> None:
    """Gemini's SDK, google-generativeai, over a fake of its GAPIC transport.

    Each request appends ``(what it asks, the key it goes out on)`` to
    *sent*. The key is the header the transport's credentials put on the
    request, as the gRPC transport puts it on the wire (``x-goog-api-key``).
    *after_the_key_is_set* runs after each ``genai.configure``, where a
    request sets its key."""
    import google.generativeai as genai
    from google.ai import generativelanguage as glm
    from google.ai.generativelanguage_v1beta.services.generative_service import GenerativeServiceClient
    from google.ai.generativelanguage_v1beta.services.model_service import ModelServiceClient
    from google.generativeai import client as sdk_client

    def reply():
        return glm.GenerateContentResponse(candidates=[glm.Candidate(
            content=glm.Content(role="model", parts=[glm.Part(text="ok")]),
            finish_reason=glm.Candidate.FinishReason.STOP)])

    class Transport:
        """What a GAPIC client sends each call through, made with the
        client's credentials (the key a request set, as the SDK made them)."""

        def __init__(self, *, credentials=None, host="", **_settings):
            self._credentials = credentials
            self._host = host
            self._wrapped_methods = {
                self.generate_content: self.generate_content,
                self.stream_generate_content: self.stream_generate_content,
                self.list_models: self.list_models,
            }

        def _key(self):
            headers: dict = {}
            self._credentials.before_request(None, "POST", f"https://{self._host}", headers)
            return headers.get("x-goog-api-key")

        def generate_content(self, request, **_call):
            sent.append((list(request.contents)[-1].parts[0].text, self._key()))
            return reply()

        def stream_generate_content(self, request, **_call):
            sent.append((list(request.contents)[-1].parts[0].text, self._key()))
            return iter([reply()])

        def list_models(self, request, **_call):
            sent.append(("list models", self._key()))
            return glm.ListModelsResponse(models=[glm.Model(
                name="models/gemini-x", supported_generation_methods=["generateContent"])])

    def transport_class(cls, label=None):
        return Transport

    monkeypatch.setattr(GenerativeServiceClient, "get_transport_class", classmethod(transport_class))
    monkeypatch.setattr(ModelServiceClient, "get_transport_class", classmethod(transport_class))
    # The SDK's one client of the process, as each test starts and back after it.
    manager = sdk_client._client_manager
    monkeypatch.setattr(manager, "clients", {})
    monkeypatch.setattr(manager, "client_config", {})
    monkeypatch.setattr(manager, "default_metadata", getattr(manager, "default_metadata", ()))
    configure = genai.configure

    def configured(**settings):
        configure(**settings)
        after_the_key_is_set()

    monkeypatch.setattr(genai, "configure", configured)


def _ask(kind: str, key: str, prompt: str):
    """One Gemini request on *key*: a whole turn, a streamed one, or a
    listing of the models."""
    from utk_curio.backend.app.agents.infrastructure import providers

    config = providers.ProviderConfig(api_key=key, api_type="gemini", base_url="", model="gemini-x")
    if kind == "listing":
        return providers.list_provider_models(config)
    messages = [{"role": "user", "content": prompt}]
    if kind == "streamed":
        return "".join(providers.stream_chat_completion(config, messages))
    return providers.run_chat_completion(config, messages)


@pytest.mark.parametrize("first", ["whole", "streamed", "listing"])
def test_two_gemini_requests_at_once_each_send_their_own_key(monkeypatch, first):
    """The first request, a whole turn, a streamed one or a listing, sets
    its key; a second request, on another key, is asked and answered whole;
    then the first sends. Each went out on its own key."""
    sent: list = []
    key_set = threading.Event()
    go_on = threading.Event()

    def after_the_key_is_set():
        if threading.current_thread().name == FIRST_THREAD:
            key_set.set()
            go_on.wait(_WAIT_S)

    _send_through_a_fake_transport(monkeypatch, sent, after_the_key_is_set)
    outcome: dict = {}

    def first_request():
        try:
            outcome["answer"] = _ask(first, FIRST_KEY, "ask A")
        except Exception as exc:  # noqa: BLE001 - the test's own thread reports it
            outcome["error"] = exc

    thread = threading.Thread(target=first_request, name=FIRST_THREAD, daemon=True)
    thread.start()
    try:
        assert key_set.wait(_WAIT_S), "the first request never set its key"
        second = _ask("whole", SECOND_KEY, "ask B")
    finally:
        go_on.set()
        thread.join(_WAIT_S)
    assert not thread.is_alive(), "the first request did not end"
    assert "error" not in outcome, f"the first request failed: {outcome.get('error')!r}"
    assert second == "ok"
    assert outcome["answer"] == (["gemini-x"] if first == "listing" else "ok")
    asked = "list models" if first == "listing" else "ask A"
    assert sent == [("ask B", SECOND_KEY), (asked, FIRST_KEY)], (
        f"each request must go out on its own key; the transport saw {sent}"
    )
