"""The words of a failed reply of one of this Curio's own models.

A person reads them in the chat, and on the card of a delegate whose model
failed: they name no host, and keep the rest of what the endpoint said. The
words of an endpoint a person configured stay as it said them.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.infrastructure import provider_config
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents import test_source_grounding_routes as grounding_routes
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import project  # noqa: F401 - a dataflow of one loader

#: What an endpoint says as it fails, and what a person reads of it.
SAID = ("Error code: 502 - Cannot connect to host llm.example.org:443 ssl:True [Connect call failed ('192.0.2.7', 443)]"
        ", see https://llm.example.org/status. Received Model Group=llama4")
READ = ("Error code: 502 - Cannot connect to host «redacted:host»:443 ssl:True [Connect call failed "
        "('«redacted:host»', 443)], see https://«redacted:host»/status. Received Model Group=llama4")


def _fails(_calls):
    raise RuntimeError(SAID)


@pytest.fixture()
def chat(client, user_and_token, tmp_curio, project):  # noqa: F811 - the fixture imported above
    """The Node Builder on the dataflow's loader, asked with the default
    model, one of this Curio's own."""
    _, token = user_and_token
    grounding_routes._install(client, token, project, grounding_routes.NB)
    att = grounding_routes._attach(client, token, project, grounding_routes.NB,
                                   target={"kind": "node", "targetId": "n1"})
    base = f"/api/agents/projects/{project}/attachments/{att}"

    def ask():
        return client.post(f"{base}/run", json={"message": "fill this node"}, headers=_auth(token))

    ask.turns = lambda: client.get(f"{base}/session", headers=_auth(token)).get_json()["turns"]
    return ask


def test_a_failed_reply_of_curios_own_model_names_no_host_in_the_chat(chat, monkeypatch):
    grounding_routes._script(monkeypatch, [_fails])

    answered = chat()

    assert (answered.status_code, answered.get_json()["error"]) == (502, f"agent run failed: {READ}")
    assert chat.turns()[-1]["text"] == f"(error) {READ}"


def test_a_failed_delegate_of_curios_own_model_names_no_host_on_its_card(chat, monkeypatch):
    calls = grounding_routes._script(monkeypatch, [
        grounding_routes._delegate_tail("node.content.generate", {"nodeId": "n1", "intent": "load the rows"}),
        _fails, "The builder's model did not answer.",
    ])

    answered = chat()

    assert answered.status_code == 200, answered.get_data(as_text=True)
    [card] = [part for part in answered.get_json()["content"] if part["type"] == "delegation"]
    assert card["status"] == "failed" and "Cannot connect to host «redacted:host»:443" in card["summary"], card
    assert READ in calls[2][-1]["content"]
    everything = json.dumps([answered.get_json(), chat.turns(), calls[2]], ensure_ascii=False, default=str)
    assert "llm.example.org" not in everything and "192.0.2.7" not in everything


def test_a_failed_reply_of_a_persons_own_endpoint_keeps_its_words():
    own = ProviderConfig(api_key="a-persons-key", api_type="openai_compatible",
                         base_url="https://llm.example.org/v1", model="m")
    assert provider_config.redact_error(RuntimeError(SAID), own) == SAID
