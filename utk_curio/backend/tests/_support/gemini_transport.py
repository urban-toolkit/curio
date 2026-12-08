"""Gemini's own SDK (google-genai) over a mock HTTP transport, for the
provider tests.

Every client the code under test makes from then on sends each request to an
answer the test writes, never to Google: the SDK builds each request and
reads each reply itself, and nothing leaves the machine. The transport is a
mock of the HTTP library google-genai sends through (``httpx2``, which it
requires). The replies are written as Gemini's API writes them: JSON, and a
stream as server-sent events. A client the code under test gives an HTTP
client of its own, on the test's thread, fails the test.
"""

from __future__ import annotations

import json

import pytest


def http():
    """The HTTP library google-genai sends through, whose mock transport
    the clients get."""
    import httpx2

    return httpx2


def send_to(monkeypatch, answer, *, after_made=None) -> list:
    """Make every google-genai client made from now on send each request to
    ``answer(request)``, which returns the response, and return the list of
    the requests, in the order they came. *after_made*, when given, runs
    each time a client has been made, in the thread that made it. The
    clients are the SDK's own class, from the module that defines it, even
    where a test has put something else in the package's ``Client``.

    The ``http_options`` the code under test passes carry no HTTP client of
    its own (``httpx_client`` and the like), so the SDK's own sends: a
    client made with one on the test's thread fails the test before the mock
    transport's client goes in, through ``pytest.fail``, which no ``except
    Exception`` of that code takes for one of its failures."""
    from google import genai
    from google.genai import client as sdk_client
    from google.genai import types

    library = http()
    requests: list = []

    def handler(request):
        requests.append(request)
        return answer(request)

    real = sdk_client.Client

    def client(**settings):
        options = settings.get("http_options") or types.HttpOptions()
        if isinstance(options, dict):
            options = types.HttpOptions(**options)
        given = sorted(
            name for name in options.model_fields_set if "client" in name and getattr(options, name) is not None
        )
        if given:
            pytest.fail(f"google-genai's client was given an HTTP client of the caller's own: {given}")
        settings["http_options"] = options.model_copy(
            update={"httpx_client": library.Client(transport=library.MockTransport(handler))}
        )
        made = real(**settings)
        if after_made is not None:
            after_made()
        return made

    monkeypatch.setattr(genai, "Client", client)
    return requests


def key(request):
    """The key *request* goes out on: its ``x-goog-api-key`` header."""
    return request.headers.get("x-goog-api-key")


def body(request) -> dict:
    """What *request* sends, as JSON; empty for a request with no body."""
    return json.loads(request.content) if request.content else {}


def streamed(request) -> bool:
    """Whether *request* asks for its reply as a stream."""
    return request.url.path.endswith(":streamGenerateContent")


def reply(*parts, finish="STOP", usage=None, blocked=None) -> dict:
    """A reply of Gemini's API: one candidate with *parts* (each as the API
    writes it, such as ``{"text": ...}`` or ``{"functionCall": ...}``; with
    none, its content holds no ``parts``, as a reply the cap cut while the
    model still thought) and *finish*, its finish reason (None for none).
    *usage*, when given, is its ``usageMetadata``. *blocked*, a block reason,
    makes it the reply to a prompt Gemini blocked: no candidate, its prompt
    feedback naming why."""
    if blocked is not None:
        answer: dict = {"promptFeedback": {"blockReason": blocked}}
    else:
        content: dict = {"role": "model"}
        if parts:
            content["parts"] = list(parts)
        candidate: dict = {"content": content}
        if finish is not None:
            candidate["finishReason"] = finish
        answer = {"candidates": [candidate]}
    if usage is not None:
        answer["usageMetadata"] = usage
    return answer


def answered(answer: dict):
    """The response that carries *answer* whole."""
    return http().Response(200, json=answer)


def stream_of(*answers: dict, then: BaseException | None = None):
    """The response that streams *answers*, one event each. *then*, when
    given, is the error reading it raises after the last of them, as a
    connection that drops in the middle of a reply."""
    events = ["data: " + json.dumps(answer) + "\r\n\r\n" for answer in answers]
    headers = {"content-type": "text/event-stream"}
    if then is None:
        return http().Response(200, headers=headers, content="".join(events).encode("utf-8"))

    def read():
        for event in events:
            yield event.encode("utf-8")
        raise then

    return http().Response(200, headers=headers, content=read())


def refused(code: int, status: str, message: str):
    """The response of a request Gemini's server turned down: its HTTP
    *code*, and its error as the API writes it."""
    return http().Response(code, json={"error": {"code": code, "message": message, "status": status}})


def listing(*models: tuple, next_page: str | None = None):
    """The response to a listing of the models: each of *models* a
    ``(name, the generation methods it supports)`` pair, and the token of the
    next page when there is one."""
    page: dict = {"models": [
        {"name": name, "supportedGenerationMethods": list(methods)} for name, methods in models
    ]}
    if next_page:
        page["nextPageToken"] = next_page
    return http().Response(200, json=page)
