"""What a chat endpoint can do beyond text, and where the answer comes from.

``chat_capabilities`` answers from the table (Anthropic's and Gemini's own
APIs, OpenAI's own endpoint), from the script (the scripted provider, fenced
unless a test says otherwise), or from a
charged trial that asks any other OpenAI-compatible server once per model and
remembers the answer per account. An Anthropic or Gemini section at a base URL
of its own, a gateway's, is offered native tools, untried, until a run's are
refused there. Nothing refuses a run for want of a
capability: ``providerRequirements`` is a preference.
"""

from __future__ import annotations

import types

import pytest

from utk_curio.backend.app.agents.infrastructure import chat_capabilities as cc
from utk_curio.backend.app.agents.repositories import ledger
from utk_curio.backend.app.agents.repositories import model_catalog
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig

USER = "7"

_REAL_PROBE = providers.probe_native_tools


@pytest.fixture(autouse=True)
def _the_trial_runs(monkeypatch, _endpoint_not_asked_about_tools):
    """These tests are about the trial, so it asks the (faked) endpoint."""
    monkeypatch.setattr(providers, "probe_native_tools", _REAL_PROBE)


def _cfg(**kw):
    base = dict(api_key="sk-local-key-0123456789", api_type="openai_compatible",
                base_url="http://localhost:11434/v1", model="llama3", config_id="llm-00000000000a")
    base.update(kw)
    return ProviderConfig(**base)


class _Trial:
    """A fake OpenAI client whose one completion answers the trial, whole or
    as a stream, as the request asks: a call of ping, or "pong" and no call."""

    def __init__(self, monkeypatch, *, calls_tool=True, error=None):
        self.requests = []

        def _create(**kwargs):
            self.requests.append(kwargs)
            if error is not None:
                raise error
            usage = types.SimpleNamespace(prompt_tokens=20, completion_tokens=3)
            if kwargs.get("stream"):
                call = types.SimpleNamespace(index=0, id="c1",
                                             function=types.SimpleNamespace(name="ping", arguments="{}"))
                delta = types.SimpleNamespace(content=None if calls_tool else "pong",
                                              tool_calls=[call] if calls_tool else None)
                ended = types.SimpleNamespace(content=None, tool_calls=None)
                return iter([
                    types.SimpleNamespace(usage=None, choices=[types.SimpleNamespace(delta=delta, finish_reason=None)]),
                    types.SimpleNamespace(usage=None, choices=[types.SimpleNamespace(
                        delta=ended, finish_reason="tool_calls" if calls_tool else "stop")]),
                    types.SimpleNamespace(usage=usage, choices=[]),
                ])
            message = types.SimpleNamespace(
                content=None if calls_tool else "pong",
                tool_calls=[types.SimpleNamespace(id="c1")] if calls_tool else None,
            )
            return types.SimpleNamespace(
                choices=[types.SimpleNamespace(message=message)],
                usage=usage,
            )

        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=_create))

        monkeypatch.setattr("openai.OpenAI", FakeOpenAI)


class _Refused(Exception):
    status_code = 400


#: Anthropic and Gemini configurations whose requests go to the provider's own
#: host (``providers._provider_base_url``), as ``(api_type, on_deployment,
#: base_url)``: a user's, whatever URL it holds, and a section of
#: ``--llm-endpoint-file`` that names no base URL or the provider's own.
_ON_THE_PROVIDERS_HOST = {
    "a-users-anthropic": ("anthropic", False, ""),
    "a-users-anthropic-holding-a-url": ("anthropic", False, "https://gw.invalid/anthropic"),
    "an-anthropic-section-naming-none": ("anthropic", True, ""),
    "an-anthropic-section-naming-anthropics-own": ("anthropic", True, "https://api.anthropic.com"),
    "a-users-gemini": ("gemini", False, ""),
    "a-users-gemini-holding-a-url": ("gemini", False, "https://gw.invalid/gemini"),
    "a-gemini-section-naming-none": ("gemini", True, ""),
    "a-gemini-section-naming-geminis-own": ("gemini", True, "https://generativelanguage.googleapis.com"),
}


class TestTheTable:
    @pytest.mark.parametrize("config", [
        _cfg(api_type="anthropic", base_url=""),
        _cfg(api_type="gemini", base_url=""),
        _cfg(base_url="https://api.openai.com/v1"),
    ])
    def test_known_apis_take_tools_and_a_reply_schema_without_a_trial(self, tmp_curio, monkeypatch, config):
        trial = _Trial(monkeypatch)
        found = cc.chat_capabilities(config, USER)
        assert (found.tools, found.structured_output, found.source) == (True, True, "table")
        assert found.protocol == "native"
        assert trial.requests == []

    @pytest.mark.parametrize("api_type, on_deployment, base_url", list(_ON_THE_PROVIDERS_HOST.values()),
                             ids=list(_ON_THE_PROVIDERS_HOST))
    def test_anthropic_and_gemini_on_their_providers_host_read_the_table_whatever_is_recorded(
            self, tmp_curio, monkeypatch, api_type, on_deployment, base_url):
        """A user's Anthropic or Gemini configuration, whatever URL it holds,
        and a section that names no base URL or the provider's own, reach the
        provider's own API, which the table knows: a refusal there is logged,
        never recorded, and a record kept under the same endpoint changes
        nothing."""
        trial = _Trial(monkeypatch)
        config = _cfg(api_type=api_type, base_url=base_url, on_deployment=on_deployment)
        cc.record_native_refusal(config, USER, "no tools")
        assert model_catalog.remembered_chat_capabilities(USER, api_type, base_url, config.model) is None
        model_catalog.remember_chat_capabilities(
            USER, api_type, base_url, config.model,
            {"tools": False, "reason": "kept for this test", "cause": providers.TRIAL_REFUSED},
        )
        found = cc.chat_capabilities(config, USER)
        assert (found.tools, found.structured_output, found.source) == (True, True, "table")
        assert trial.requests == []


class TestAGateway:
    """An Anthropic or Gemini section of ``--llm-endpoint-file`` at a base URL
    of its own, a gateway's, is an endpoint the table does not know."""

    @pytest.mark.parametrize("api_type", ["anthropic", "gemini"])
    def test_a_section_at_a_base_url_of_its_own_does_not_read_the_table(self, tmp_curio, monkeypatch, api_type):
        """No trial asks it, since the trial speaks OpenAI's API: it is
        offered native tools and, as every endpoint the table does not know,
        no reply schema. Nothing is sent, charged or recorded."""
        trial = _Trial(monkeypatch)
        config = _cfg(api_type=api_type, base_url=f"https://gw.invalid/{api_type}", on_deployment=True)
        found = cc.chat_capabilities(config, USER)
        assert (found.tools, found.structured_output, found.source) == (True, False, "gateway")
        assert found.protocol == "native"
        assert trial.requests == []
        entries = ledger._read_entries(USER, ledger._today())
        assert [e for e in entries if e.get("note") == "capability-probe"] == []
        assert model_catalog.remembered_chat_capabilities(USER, api_type, config.base_url, config.model) is None

    @pytest.mark.parametrize("api_type", ["anthropic", "gemini"])
    def test_a_refusal_there_is_recorded_and_answers_from_then_on(self, tmp_curio, monkeypatch, api_type):
        """A run's tools refused there are recorded per account, as for any
        endpoint the table does not know, and answer from then on: the fenced
        protocol, with no reply schema."""
        trial = _Trial(monkeypatch)
        config = _cfg(api_type=api_type, base_url=f"https://gw.invalid/{api_type}", on_deployment=True)
        cc.record_native_refusal(config, USER, "tools are not supported")
        remembered = model_catalog.remembered_chat_capabilities(USER, api_type, config.base_url, config.model)
        assert (remembered["tools"], remembered["cause"]) == (False, providers.TRIAL_REFUSED)
        found = cc.chat_capabilities(config, USER)
        assert (found.protocol, found.structured_output, found.source) == ("fenced", False, "remembered")
        assert "tools are not supported" in found.reason
        assert trial.requests == []


class TestTheScript:
    def test_the_scripted_provider_is_fenced_unless_scripted(self, tmp_curio):
        testing_provider.reset()
        assert cc.chat_capabilities(_cfg(api_type="testing"), USER).protocol == "fenced"
        testing_provider.script_chat_capabilities(tools=True)
        assert cc.chat_capabilities(_cfg(api_type="testing"), USER).protocol == "native"
        testing_provider.reset()
        assert cc.chat_capabilities(_cfg(api_type="testing"), USER).protocol == "fenced"


class TestTheTrial:
    def test_a_tool_call_means_native_tools_and_is_remembered(self, tmp_curio, monkeypatch):
        trial = _Trial(monkeypatch, calls_tool=True)
        found = cc.chat_capabilities(_cfg(), USER)
        assert (found.tools, found.structured_output, found.source) == (True, False, "trial")
        (request,) = trial.requests
        assert request["model"] == "llama3" and request["tools"][0]["function"]["name"] == "ping"
        remembered = model_catalog.remembered_chat_capabilities(
            USER, "openai_compatible", "http://localhost:11434/v1", "llama3"
        )
        assert remembered["tools"] is True
        # The trial is charged: its tokens are on the ledger, with the configuration.
        entries = ledger._read_entries(USER, ledger._today())
        (probe,) = [e for e in entries if e.get("note") == "capability-probe"]
        assert probe["usage"]["inputTokens"] == 20 and probe["llmConfigId"] == "llm-00000000000a"

    def test_the_answer_is_reused_until_a_refresh(self, tmp_curio, monkeypatch):
        trial = _Trial(monkeypatch, calls_tool=True)
        cc.chat_capabilities(_cfg(), USER)
        again = cc.chat_capabilities(_cfg(), USER)
        assert again.source == "remembered" and again.tools is True
        assert len(trial.requests) == 1
        cc.chat_capabilities(_cfg(), USER, refresh=True)
        assert len(trial.requests) == 2

    def test_another_model_on_the_same_server_is_asked_on_its_own(self, tmp_curio, monkeypatch):
        trial = _Trial(monkeypatch, calls_tool=True)
        cc.chat_capabilities(_cfg(), USER)
        cc.chat_capabilities(_cfg(model="mistral"), USER)
        assert [r["model"] for r in trial.requests] == ["llama3", "mistral"]

    @pytest.mark.parametrize("outcome", ["refused", "ignored"])
    def test_a_refusal_or_an_ignored_tool_means_the_fenced_protocol(self, tmp_curio, monkeypatch, outcome):
        if outcome == "refused":
            _Trial(monkeypatch, error=_Refused("tools are not supported by this model"))
        else:
            _Trial(monkeypatch, calls_tool=False)
        found = cc.chat_capabilities(_cfg(), USER)
        assert (found.protocol, found.source) == ("fenced", "trial")
        assert model_catalog.remembered_chat_capabilities(
            USER, "openai_compatible", "http://localhost:11434/v1", "llama3"
        )["tools"] is False

    def test_an_endpoint_that_cannot_answer_is_asked_again_next_time(self, tmp_curio, monkeypatch):
        trial = _Trial(monkeypatch, error=ConnectionError("offline"))
        found = cc.chat_capabilities(_cfg(), USER)
        assert (found.protocol, found.source) == ("fenced", "unknown")
        assert "offline" in found.reason
        assert model_catalog.remembered_chat_capabilities(
            USER, "openai_compatible", "http://localhost:11434/v1", "llama3"
        ) is None
        cc.chat_capabilities(_cfg(), USER)
        assert len(trial.requests) == 2

    def test_the_key_never_reaches_the_reason(self, tmp_curio, monkeypatch):
        _Trial(monkeypatch, error=ConnectionError("refused for sk-local-key-0123456789"))
        found = cc.chat_capabilities(_cfg(), USER)
        assert "sk-local-key-0123456789" not in found.reason

    def test_a_corrupt_sidecar_is_an_empty_one(self, tmp_curio):
        path = model_catalog._sidecar_path(USER, model_catalog._CHAT_CAPABILITIES_FILENAME)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")
        assert model_catalog.remembered_chat_capabilities(
            USER, "openai_compatible", "http://localhost:11434/v1", "llama3"
        ) is None


@pytest.fixture()
def alice_project(client, user_and_token):
    _, token = user_and_token
    body = {"name": "p", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": []}
    response = client.post("/api/projects", json=body,
                           headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    assert response.status_code == 201
    return response.get_json()["id"]


class TestItIsAPreference:
    def test_a_built_in_declaring_structured_output_runs_on_a_provider_without_it(
        self, client, user_and_token, tmp_curio, alice_project
    ):
        """Every built-in declares ``structured-output``; the scripted provider
        has none, and a run still answers."""
        from utk_curio.backend.app.agents.domain import builtin

        testing_provider.reset()
        manifest = builtin.get_builtin_manifest(builtin.builtin_coord("agent.curio.researcher"))
        assert "structured-output" in manifest.provider_capabilities
        assert cc.chat_capabilities(_cfg(api_type="testing"), USER).structured_output is False

        _, token = user_and_token
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        created = client.post("/api/agents/llm/configs", headers=headers, json={
            "label": "Scripted", "apiType": "testing", "model": "scripted"})
        client.put("/api/agents/llm/default", headers=headers,
                   json={"configId": created.get_json()["config"]["id"]})
        coord = builtin.builtin_coord("agent.curio.researcher")
        client.post(f"/api/agents/projects/{alice_project}/install", json={"coord": coord}, headers=headers)
        att = client.post(f"/api/agents/projects/{alice_project}/attachments",
                          json={"coord": coord, "target": {"kind": "canvas"}},
                          headers=headers).get_json()["attachmentId"]
        testing_provider.push_reply("Here is my answer.")
        run = client.post(f"/api/agents/projects/{alice_project}/attachments/{att}/run",
                          json={"message": "hi"}, headers=headers)
        assert run.status_code == 200, run.get_json()
        assert run.get_json()["reply"] == "Here is my answer."


class TestCachedInputReachesTheRun:
    def test_a_run_reports_the_providers_cache_counts(self, client, user_and_token, tmp_curio, alice_project):
        from utk_curio.backend.app.agents.domain import builtin

        testing_provider.reset()
        _, token = user_and_token
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        created = client.post("/api/agents/llm/configs", headers=headers, json={
            "label": "Scripted", "apiType": "testing", "model": "scripted"})
        client.put("/api/agents/llm/default", headers=headers,
                   json={"configId": created.get_json()["config"]["id"]})
        coord = builtin.builtin_coord("agent.curio.researcher")
        client.post(f"/api/agents/projects/{alice_project}/install", json={"coord": coord}, headers=headers)
        att = client.post(f"/api/agents/projects/{alice_project}/attachments",
                          json={"coord": coord, "target": {"kind": "canvas"}},
                          headers=headers).get_json()["attachmentId"]
        testing_provider.push_reply("Cached.", usage={"in": 1000, "out": 20, "cacheRead": 900, "cacheWrite": 0})
        run = client.post(f"/api/agents/projects/{alice_project}/attachments/{att}/run",
                          json={"message": "hi"}, headers=headers).get_json()
        assert run["usage"] == {"inputTokens": 1000, "outputTokens": 20,
                                "cacheReadTokens": 900, "cacheWriteTokens": 0}
