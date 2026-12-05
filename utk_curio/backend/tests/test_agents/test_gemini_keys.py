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
    """Gemini's SDK, google-genai, over a mock of the HTTP transport it
    sends through (``_support/gemini_transport.py``).

    Each request appends ``(what it asks, the key it goes out on)`` to
    *sent*. The key is the header the request leaves the SDK with
    (``x-goog-api-key``). *after_the_key_is_set* runs each time a client is
    made, where a request sets its key."""
    from utk_curio.backend.tests._support import gemini_transport as gemini

    def answer(request):
        if request.method == "GET":
            sent.append(("list models", gemini.key(request)))
            return gemini.listing(("models/gemini-x", ["generateContent"]))
        sent.append((gemini.body(request)["contents"][-1]["parts"][0]["text"], gemini.key(request)))
        ok = gemini.reply({"text": "ok"})
        return gemini.stream_of(ok) if gemini.streamed(request) else gemini.answered(ok)

    gemini.send_to(monkeypatch, answer, after_made=after_the_key_is_set)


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
