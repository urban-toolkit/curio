"""/monitor's status row and the AI row under it: what they keep
(``monitor/status.py``), what they show, when they check, and the checks of
Curio's own services and of each of Curio's own models
(``monitor/checks.py``).

No test reaches an outside site. A round runs fake checks, or the real ones
with their requests faked: an SDK's client, the SDK itself over its HTTP
library's mock transport, or ``egress.fetch``'s ``request_fn`` and
``resolver``. The real plan refuses under --testing, and the socket guard is
armed as for every test. Test addresses end in ``.invalid`` or ``.test``.
"""

from __future__ import annotations

import functools
import json
import logging
import shutil
import socket
import stat
import threading
import types
from datetime import datetime, timedelta, timezone

import flask
import pytest
import requests

from utk_curio.backend import config
from utk_curio.backend.app.agents import service as agents_service
from utk_curio.backend.app.agents.infrastructure import egress, providers
from utk_curio.backend.app.agents.repositories import model_catalog
from utk_curio.backend.app.common import service_checks
from utk_curio.backend.app.discovery import service as discovery_service
from utk_curio.backend.app.monitor import checks, history, llm_performance, status
from utk_curio.backend.app.monitor import usage as monitor_usage
from utk_curio.backend.app.packages import service as packages_service
from utk_curio.backend.app.packages.application import model_packages
from utk_curio.backend.app.packages.domain.model_fetch import source_url
from utk_curio.backend.tests._support import llm_deployment

AT = datetime(2026, 12, 4, 17, 5, tzinfo=timezone.utc)
AT_STAMP = "2026-12-04T17:05:00Z"
HOUR_LATER = "2026-12-04T18:05:00Z"

ONLINE = service_checks.online()

#: What a resolver answers for any host: a public address.
PUBLIC = ["93.184.216.34"]


def _resolve(_host):
    return PUBLIC


def _store_file():
    return history._folder() / f"{status.NAME}.json"


def _row(*items: checks.Item):
    """A roster of *items*, for :func:`checks.roster`."""
    return lambda: list(items)


class TestTheStore:
    def test_an_outcome_is_kept_with_its_times(self):
        assert status.put_outcome("overpass", ONLINE, at=AT) is True
        assert status.read()["items"]["overpass"] == {
            "state": "online", "reason": None, "httpStatus": None, "failed": None, "of": None,
            "lastOnline": AT_STAMP, "lastChecked": AT_STAMP, "since": AT_STAMP,
        }

    def test_offline_keeps_when_it_was_last_online_and_first_checked(self):
        status.put_outcome("overpass", ONLINE, at=AT)
        status.put_outcome("overpass", service_checks.offline(service_checks.HTTP_STATUS, http_status=503),
                           at=AT + timedelta(hours=1))
        assert status.read()["items"]["overpass"] == {
            "state": "offline", "reason": "http_status", "httpStatus": 503, "failed": None, "of": None,
            "lastOnline": AT_STAMP, "lastChecked": HOUR_LATER, "since": AT_STAMP,
        }

    def test_never_online_keeps_no_last_online_time(self):
        status.put_outcome("overpass", service_checks.offline(service_checks.NO_ANSWER), at=AT)
        assert status.read()["items"]["overpass"]["lastOnline"] is None

    def test_the_last_online_time_is_kept_across_a_restart(self):
        status.put_outcome("nominatim", ONLINE, at=AT)
        status.finish_round(at=AT)
        # A restart keeps nothing of this module's memory: the file is what is kept.
        status.reset()
        on_disk = json.loads(_store_file().read_text(encoding="utf-8"))
        assert on_disk["format"] == status.FORMAT
        assert on_disk["items"]["nominatim"]["lastOnline"] == AT_STAMP
        assert on_disk["lastRound"] == AT_STAMP
        status.put_outcome("nominatim", service_checks.offline(service_checks.TIMED_OUT),
                           at=AT + timedelta(hours=1))
        kept = status.read()["items"]["nominatim"]
        assert (kept["state"], kept["reason"], kept["lastOnline"]) == ("offline", "timed_out", AT_STAMP)

    def test_a_hand_edited_file_shows_only_codes_numbers_and_times(self):
        folder = history._private_folder()
        (folder / f"{status.NAME}.json").write_text(json.dumps({
            "format": status.FORMAT,
            "items": {"overpass": {
                "state": "zqx is down", "reason": "https://zqx.example/?token=zqx-secret",
                "httpStatus": "503 from zqx", "failed": True, "of": 1000,
                "lastOnline": "yesterday at zqx", "lastChecked": AT_STAMP, "since": AT_STAMP,
                "note": "zqx",
            }},
            "lastRound": "zqx",
        }), encoding="utf-8")
        held = status.read()
        assert held == {"items": {"overpass": {
            "state": None, "reason": None, "httpStatus": None, "failed": None, "of": None,
            "lastOnline": None, "lastChecked": AT_STAMP, "since": AT_STAMP,
        }}, "lastRound": None}
        assert "zqx" not in json.dumps(held)

    def test_a_file_of_another_format_starts_over(self):
        folder = history._private_folder()
        (folder / f"{status.NAME}.json").write_text(json.dumps({
            "format": status.FORMAT + 1, "items": {"overpass": {"state": "online"}}, "lastRound": AT_STAMP,
        }), encoding="utf-8")
        assert status.read() == {"items": {}, "lastRound": None}
        status.put_outcome("nominatim", ONLINE, at=AT)
        assert list(status.read()["items"]) == ["nominatim"]
        # Replaced, as a history of another format is: nothing is set aside.
        assert not list(folder.glob(f"{status.NAME}.json.unreadable-*"))

    @pytest.mark.parametrize("unread", [
        b"{not json",
        b"[1, 2]",
        json.dumps({"format": status.FORMAT, "items": ["overpass"], "lastRound": AT_STAMP}).encode(),
    ], ids=["not-json", "not-an-object", "items-not-an-object"])
    def test_a_file_that_does_not_parse_is_set_aside_named_in_the_errors_and_a_new_one_begun(self, unread):
        from utk_curio.backend.app.monitor import errors

        folder = history._private_folder()
        (folder / f"{status.NAME}.json").write_bytes(unread)
        # A read finds nothing and moves nothing.
        assert status.read() == {"items": {}, "lastRound": None}
        assert _store_file().read_bytes() == unread
        assert not list(folder.glob(f"{status.NAME}.json.unreadable-*"))

        assert status.put_outcome("nominatim", ONLINE, at=AT) is True
        [aside] = folder.glob(f"{status.NAME}.json.unreadable-*")
        assert aside.read_bytes() == unread
        assert json.loads(_store_file().read_text(encoding="utf-8"))["items"]["nominatim"]["state"] == "online"
        entries = errors.snapshot()["errors"]
        assert [(entry["source"], entry["summary"]) for entry in entries] == [
            ("backend", "The monitor's status file could not be read"),
        ]
        assert aside.name in entries[0]["detail"]

    def test_the_folder_is_its_owners_alone(self):
        status.put_outcome("nominatim", ONLINE, at=AT)
        assert stat.S_IMODE(history._folder().stat().st_mode) == 0o700

    def test_the_testing_route_sets_the_row_with_what_an_entry_holds(self, client):
        response = client.post("/api/testing/monitor-status", json={
            "items": {"overpass": {
                "state": "offline", "reason": "timed_out", "lastOnline": "2026-12-03T09:12:00Z",
                "lastChecked": AT_STAMP, "since": "2026-12-01T00:00:00Z", "note": "zqx",
            }},
            "lastRound": AT_STAMP,
        })
        assert (response.status_code, response.get_json()) == (200, {"written": True})
        assert status.read() == {"items": {"overpass": {
            "state": "offline", "reason": "timed_out", "httpStatus": None, "failed": None, "of": None,
            "lastOnline": "2026-12-03T09:12:00Z", "lastChecked": AT_STAMP, "since": "2026-12-01T00:00:00Z",
        }}, "lastRound": AT_STAMP}
        assert client.post("/api/testing/monitor-status", json={"items": {}}).status_code == 200
        assert status.read() == {"items": {}, "lastRound": None}


class TestThePayload:
    ROW = (
        checks.Item(checks.LANGUAGE_MODELS, checks.CURIO, set_up=False),
        checks.Item(checks.WEB_SEARCH, checks.CURIO),
        checks.Item(checks.OVERPASS, checks.CURIO, sources=("OpenStreetMap",)),
        checks.Item("data.example.org", checks.DISCOVERY, name="Example Portal", sources=("Example Portal",)),
    )

    def _status(self, client):
        return client.get("/api/monitor").get_json()["status"]

    def test_each_item_in_order_with_its_state(self, client, monkeypatch):
        monkeypatch.setattr(checks, "roster", _row(*self.ROW))
        status.put_outcome(checks.OVERPASS, service_checks.offline(service_checks.TIMED_OUT), at=AT)
        # Kept from before its endpoint file was taken away: not shown.
        status.put_outcome(checks.LANGUAGE_MODELS, ONLINE, at=AT)
        status.finish_round(at=AT)
        shown = self._status(client)
        assert shown["lastRound"] == AT_STAMP
        none = {"reason": None, "httpStatus": None, "failed": None, "of": None,
                "lastOnline": None, "lastChecked": None, "since": None}
        assert shown["items"] == [
            {"id": "llm", "group": "curio", "name": None, "sources": [], "state": "not_set_up", **none},
            {"id": "web_search", "group": "curio", "name": None, "sources": [], "state": "waiting", **none},
            {"id": "overpass", "group": "curio", "name": None, "sources": ["OpenStreetMap"], "state": "offline",
             **none, "reason": "timed_out", "lastChecked": AT_STAMP, "since": AT_STAMP},
            {"id": "data.example.org", "group": "discovery", "name": "Example Portal",
             "sources": ["Example Portal"], "state": "waiting", **none},
        ]

    def test_an_item_the_store_holds_that_is_not_in_the_row_is_not_shown(self, client, monkeypatch):
        monkeypatch.setattr(checks, "roster", _row(*self.ROW))
        status.put_outcome("gone.example.org", ONLINE, at=AT)
        assert "gone.example.org" not in [item["id"] for item in self._status(client)["items"]]

    def test_the_items_are_listed_once_a_minute(self, monkeypatch):
        listed = []

        def counting():
            listed.append(1)
            return list(self.ROW)

        monkeypatch.setattr(checks, "roster", counting)
        status.payload()
        status.payload()
        assert len(listed) == 1
        monkeypatch.setattr(status, "ITEMS_TTL_SECONDS", 0)
        status.payload()
        assert len(listed) == 2

    def test_a_row_that_cannot_be_listed_shows_no_item_and_logs_its_kind_alone(self, client, monkeypatch, caplog):
        def failing():
            raise RuntimeError("https://zqx.example/discovery?token=zqx-secret")

        monkeypatch.setattr(checks, "roster", failing)
        caplog.set_level(logging.WARNING)
        response = client.get("/api/monitor")
        assert response.status_code == 200
        assert response.get_json()["status"]["items"] == []
        assert "RuntimeError" in caplog.text
        assert "zqx" not in caplog.text

    def test_the_shipped_row_is_curios_five_services_then_seven_discovery_items(self, client, monkeypatch):
        llm_deployment.offer(monkeypatch)
        monkeypatch.delenv("CURIO_SEARCH_URL", raising=False)
        items = self._status(client)["items"]
        assert [item["id"] for item in items[:5]] == list(checks.CORE)
        assert {item["group"] for item in items[:5]} == {"curio"}
        assert len(items) == 12
        assert all(item["group"] == "discovery" and item["name"] for item in items[5:])
        assert [item["state"] for item in items] == ["not_set_up"] + ["waiting"] * 11

    def test_language_models_are_set_up_by_an_endpoint_file(self, client, monkeypatch):
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(models=("m",)))
        assert self._status(client)["items"][0] == {
            "id": "llm", "group": "curio", "name": None, "sources": [], "state": "waiting",
            "reason": None, "httpStatus": None, "failed": None, "of": None,
            "lastOnline": None, "lastChecked": None, "since": None,
        }

    def test_web_search_is_not_set_up_when_it_can_ask_no_url(self, client, monkeypatch):
        monkeypatch.setenv("CURIO_SEARCH_URL", "https://search.example.test/v1?key=K")
        assert self._status(client)["items"][1]["state"] == "not_set_up"

    def test_each_model_in_the_files_order_with_its_state_and_its_7_days_of_use(self, client, monkeypatch):
        """The AI row: each model of the endpoint file, the first Curio's
        default, its check's outcome as an item's, and its requests, failed
        requests, input and output tokens over the last 7 days, as LLM
        performance counts them by its name."""
        llm_deployment.offer(
            monkeypatch,
            llm_deployment.endpoint("First", base_url="https://one.invalid/v1",
                                    models=("deepseek-chat", "qwen3-coder")),
            llm_deployment.endpoint("Second", base_url="https://two.invalid/v1", models=("deepseek-chat",)),
        )
        status.put_outcome("llm:deepseek-chat", ONLINE, at=AT)
        status.put_outcome("llm:qwen3-coder", service_checks.offline(service_checks.HTTP_STATUS, http_status=502),
                           at=AT)
        status.finish_round(at=AT)
        llm_performance.record("deepseek-chat", ms=1200, input_tokens=900, output_tokens=12)
        llm_performance.record("deepseek-chat", ms=800, input_tokens=100, output_tokens=8, failed=True)
        # Written, as each process's writer does every minute: the counts are the file's.
        assert llm_performance.HISTORY.flush() is True
        quiet = {"reason": None, "httpStatus": None, "lastOnline": None, "lastChecked": None, "since": None}
        used = {"requests": 2, "failed": 1, "inputTokens": 1000, "outputTokens": 20}
        unused = {"requests": 0, "failed": 0, "inputTokens": 0, "outputTokens": 0}
        assert self._status(client)["models"] == [
            {"id": "llm:deepseek-chat", "name": "deepseek-chat", "default": True, "state": "online", **quiet,
             "lastOnline": AT_STAMP, "lastChecked": AT_STAMP, "since": AT_STAMP, **used},
            {"id": "llm:qwen3-coder", "name": "qwen3-coder", "default": False, "state": "offline", **quiet,
             "reason": "http_status", "httpStatus": 502, "lastChecked": AT_STAMP, "since": AT_STAMP, **unused},
            # A second line of one name shows that name's use, which LLM
            # performance keeps by name alone; its own check is its own.
            {"id": "llm:deepseek-chat#2", "name": "deepseek-chat", "default": False, "state": "waiting", **quiet,
             **used},
        ]

    def test_the_models_are_listed_once_a_minute(self, monkeypatch):
        listed = []
        real = checks.models

        def counting():
            listed.append(1)
            return real()

        monkeypatch.setattr(checks, "models", counting)
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(models=("deepseek-chat",)))
        assert [model["name"] for model in status.payload()["models"]] == ["deepseek-chat"]
        status.payload()
        assert len(listed) == 1
        monkeypatch.setattr(status, "ITEMS_TTL_SECONDS", 0)
        status.payload()
        assert len(listed) == 2

    def test_models_that_cannot_be_listed_show_no_line_and_log_their_kind_alone(self, client, monkeypatch, caplog):
        def failing():
            raise RuntimeError("https://zqx.invalid/v1 with key zqx-secret")

        monkeypatch.setattr(checks, "models", failing)
        caplog.set_level(logging.WARNING)
        response = client.get("/api/monitor")
        assert response.status_code == 200
        assert response.get_json()["status"]["models"] == []
        assert response.get_json()["status"]["items"], "the status row went with the AI row"
        assert "RuntimeError" in caplog.text
        assert "zqx" not in caplog.text

    def test_with_no_model_llm_performance_is_not_read(self, client, monkeypatch):
        llm_deployment.offer(monkeypatch)

        def unread():
            raise AssertionError("the AI row read LLM performance with no model to show")

        monkeypatch.setattr(llm_performance, "snapshot", unread)
        assert self._status(client)["models"] == []

    def test_counts_that_cannot_be_read_show_as_none_and_log_their_kind_alone(self, client, monkeypatch, caplog):
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(models=("deepseek-chat",)))

        def failing():
            raise RuntimeError("zqx-secret in the history")

        monkeypatch.setattr(llm_performance, "snapshot", failing)
        caplog.set_level(logging.WARNING)
        [model] = self._status(client)["models"]
        assert (model["name"], model["requests"], model["failed"], model["inputTokens"], model["outputTokens"]) == (
            "deepseek-chat", 0, 0, 0, 0)
        assert "RuntimeError" in caplog.text
        assert "zqx" not in caplog.text

    def test_the_testing_route_sets_a_models_state_by_its_id(self, client, monkeypatch):
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(models=("deepseek-chat", "qwen3-coder")))
        response = client.post("/api/testing/monitor-status", json={
            "items": {"llm:qwen3-coder": {
                "state": "offline", "reason": "http_status", "httpStatus": 502, "lastOnline": "2026-12-04T16:05:00Z",
                "lastChecked": AT_STAMP, "since": "2026-12-01T00:00:00Z",
            }},
            "lastRound": AT_STAMP,
        })
        assert (response.status_code, response.get_json()) == (200, {"written": True})
        shown = {model["id"]: model for model in self._status(client)["models"]}
        assert shown["llm:deepseek-chat"]["state"] == "waiting"
        assert (shown["llm:qwen3-coder"]["state"], shown["llm:qwen3-coder"]["reason"],
                shown["llm:qwen3-coder"]["httpStatus"], shown["llm:qwen3-coder"]["lastOnline"]) == (
            "offline", "http_status", 502, "2026-12-04T16:05:00Z")

    def test_the_testing_routes_endpoints_show_at_their_next_request(self, client, monkeypatch):
        """``/api/testing/llm-deployment`` drops the lists the rows keep for
        a minute, so a test's models show at once, and so does its DELETE."""
        llm_deployment.offer(monkeypatch)
        assert self._status(client)["models"] == []
        try:
            response = client.post("/api/testing/llm-deployment", json={"scripted": True, "model": "ai-row-model"})
            assert response.status_code == 200
            assert [(model["id"], model["name"], model["default"]) for model in self._status(client)["models"]] == [
                ("llm:ai-row-model", "ai-row-model", True)]
            assert self._status(client)["items"][0]["state"] == "waiting"
        finally:
            restored = client.delete("/api/testing/llm-deployment")
        assert restored.status_code == 200
        assert self._status(client)["models"] == []
        assert self._status(client)["items"][0]["state"] == "not_set_up"


class _FakeOpenAI:
    """OpenAI's client as a test stands in for it: each endpoint's models, or
    the failure its listing raises, by its base URL; every client's arguments
    kept."""

    def __init__(self, answers: dict):
        self.answers = answers
        self.made: list[dict] = []

    def __call__(self, **kwargs):
        self.made.append(kwargs)
        answer = self.answers[kwargs.get("base_url")]

        def listing():
            if isinstance(answer, BaseException):
                raise answer
            return types.SimpleNamespace(data=[types.SimpleNamespace(id=model) for model in answer])

        return types.SimpleNamespace(models=types.SimpleNamespace(list=listing))


def _fake_openai(monkeypatch, answers: dict) -> _FakeOpenAI:
    fake = _FakeOpenAI(answers)
    monkeypatch.setattr("openai.OpenAI", fake)
    return fake


def _sdk_http():
    """The HTTP library OpenAI's SDK is built on, read off its client class
    as ``test_providers.TestTheRealSDKs`` reads it: ``httpx2`` since openai
    3, Curio's floor. The SDK is a required dependency, imported as it is."""
    import importlib

    import openai

    return importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split(".")[0])


def _sdk_failure(name: str, url: str = "https://llm.example.test/v1/models"):
    """The failure OpenAI's SDK raises, by *name*, for a request of *url*: its
    own exception classes, with the request and the answer of the HTTP
    library it is built on (:func:`_sdk_http`), so the check is shown to read
    that library's failures, whichever it is."""
    import openai

    http = _sdk_http()
    request = http.Request("GET", url)
    return {
        "connection": lambda: openai.APIConnectionError(message=f"Connection error: {url}", request=request),
        "timeout": lambda: openai.APITimeoutError(request=request),
        "503": lambda: openai.InternalServerError(
            f"Error code: 503 from {url}", response=http.Response(503, request=request), body=None),
        "401": lambda: openai.AuthenticationError(
            f"Error code: 401 from {url}", response=http.Response(401, request=request), body=None),
        "unreadable": lambda: openai.APIResponseValidationError(
            response=http.Response(200, request=request), body=None),
        "other": lambda: ValueError("the answer was not a list"),
    }[name]()


def _endpoints(monkeypatch, *base_urls: str):
    llm_deployment.offer(monkeypatch, *(
        llm_deployment.endpoint(f"Gateway {number}", base_url=url, models=("m",))
        for number, url in enumerate(base_urls)
    ))
    return agents_service.deployment_endpoint_configs()


def _language_models(configs, seconds: float = 3):
    return checks.check_language_models(configs, listing=agents_service.model_listing_outcome, seconds=seconds)


class TestTheLanguageModelsCheck:
    URL = "https://llm.example.test/v1"

    def test_an_endpoint_that_lists_its_models_is_online_asked_once_with_no_retry(self, monkeypatch):
        fake = _fake_openai(monkeypatch, {self.URL: ["m", "n"]})
        assert _language_models(_endpoints(monkeypatch, self.URL), seconds=3) == ONLINE
        [made] = fake.made
        assert (made["max_retries"], made["timeout"]) == (0, 3)

    def test_a_list_of_no_models_is_a_query_issue_of_no_results(self, monkeypatch):
        _fake_openai(monkeypatch, {self.URL: []})
        assert _language_models(_endpoints(monkeypatch, self.URL)) == service_checks.query_issue(
            service_checks.NO_RESULTS)

    @pytest.mark.parametrize("failure, outcome", [
        ("connection", service_checks.offline(service_checks.NO_ANSWER)),
        ("timeout", service_checks.offline(service_checks.TIMED_OUT)),
        ("503", service_checks.offline(service_checks.HTTP_STATUS, http_status=503)),
        ("401", service_checks.offline(service_checks.HTTP_STATUS, http_status=401)),
        ("unreadable", service_checks.query_issue(service_checks.UNREADABLE)),
        ("other", service_checks.query_issue(service_checks.UNREADABLE)),
    ])
    def test_a_failure_is_read_by_its_kind(self, monkeypatch, failure, outcome):
        _fake_openai(monkeypatch, {self.URL: _sdk_failure(failure)})
        assert _language_models(_endpoints(monkeypatch, self.URL)) == outcome

    def test_an_endpoint_with_no_key_reads_offline_and_is_not_asked(self, monkeypatch):
        fake = _fake_openai(monkeypatch, {})
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(base_url=self.URL, api_key="", models=("m",)))
        assert _language_models(agents_service.deployment_endpoint_configs()) == service_checks.offline(
            service_checks.NO_ANSWER)
        assert fake.made == []

    def test_a_failing_endpoint_reads_offline_whatever_it_listed_before(self, monkeypatch, state_root):
        model_catalog.remember_models("1", "openai_compatible", self.URL, ["m", "n"])
        assert model_catalog.remembered_models("1", "openai_compatible", self.URL)[0] == ["m", "n"]
        _fake_openai(monkeypatch, {self.URL: _sdk_failure("connection")})
        assert _language_models(_endpoints(monkeypatch, self.URL)) == service_checks.offline(
            service_checks.NO_ANSWER)

    def test_with_several_endpoints_offline_says_how_many_did_not_answer(self, monkeypatch):
        urls = ("https://one.example.test/v1", "https://two.example.test/v1", "https://three.example.test/v1")
        _fake_openai(monkeypatch, {urls[0]: ["m"], urls[1]: _sdk_failure("connection"), urls[2]: ["m"]})
        assert _language_models(_endpoints(monkeypatch, *urls)) == service_checks.offline(
            service_checks.ENDPOINTS, failed=1, of=3)

    def test_with_several_endpoints_that_answer_the_worst_answer_wins(self, monkeypatch):
        urls = ("https://one.example.test/v1", "https://two.example.test/v1")
        _fake_openai(monkeypatch, {urls[0]: ["m"], urls[1]: []})
        assert _language_models(_endpoints(monkeypatch, *urls)) == service_checks.query_issue(
            service_checks.NO_RESULTS)
        _fake_openai(monkeypatch, {urls[0]: ["m"], urls[1]: ["n"]})
        assert _language_models(_endpoints(monkeypatch, *urls)) == ONLINE

    def test_a_listing_that_never_returns_reads_timed_out(self, monkeypatch):
        monkeypatch.setattr(checks, "LISTING_GRACE_SECONDS", 0)
        released = threading.Event()
        asked: list[threading.Thread] = []

        def stuck(_config, *, seconds):
            asked.append(threading.current_thread())
            released.wait(30)
            return ONLINE

        try:
            outcome = checks.check_language_models([object()], listing=stuck, seconds=0.2)
        finally:
            released.set()
        assert outcome == service_checks.offline(service_checks.TIMED_OUT)
        for thread in asked:
            thread.join(10)

    def test_an_endpoint_still_listing_since_an_earlier_round_reads_timed_out_and_gets_no_second_thread(
            self, monkeypatch):
        """A listing still running past its wait is let go then, not
        stopped. While it runs, each round reads its endpoint timed out and
        starts no thread for it, so a connection that hangs holds one thread,
        not one more each hour; once it ends, the endpoint is asked again."""
        monkeypatch.setattr(checks, "LISTING_GRACE_SECONDS", 0)
        before = set(threading.enumerate())
        released = threading.Event()
        asked: list[threading.Thread] = []

        def stuck(_config, *, seconds):
            asked.append(threading.current_thread())
            released.wait(30)
            return ONLINE

        def listing_threads():
            # Alive from its start to its end, whether or not it ran yet.
            return [thread for thread in threading.enumerate()
                    if thread.name == "monitor-llm-check" and thread not in before]

        endpoint = object()
        timed_out = service_checks.offline(service_checks.TIMED_OUT)
        try:
            assert checks.check_language_models([endpoint], listing=stuck, seconds=0.2) == timed_out
            assert checks.check_language_models([endpoint], listing=stuck, seconds=0.2) == timed_out
            # Two rounds, one thread: the first round's, still asking.
            [thread] = listing_threads()
        finally:
            released.set()
        thread.join(10)
        assert not thread.is_alive()
        assert checks.check_language_models([endpoint], listing=stuck, seconds=5) == ONLINE
        # Asked twice in all: by the first round's thread, then by this round's.
        assert len(asked) == 2 and asked[0] is thread and asked[1] is not thread

    def test_each_endpoint_has_its_own_listing_thread(self, monkeypatch):
        """With several endpoints, one whose listing still runs reads timed
        out, offline among them, and the others are asked each round."""
        monkeypatch.setattr(checks, "LISTING_GRACE_SECONDS", 0)
        before = set(threading.enumerate())
        released = threading.Event()
        stuck_endpoint, answering = object(), object()
        asked: list[object] = []

        def listing(config, *, seconds):
            asked.append(config)
            if config is stuck_endpoint:
                released.wait(30)
            return ONLINE

        offline_one = service_checks.offline(service_checks.ENDPOINTS, failed=1, of=2)
        try:
            for _round in range(2):
                assert checks.check_language_models(
                    [stuck_endpoint, answering], listing=listing, seconds=2) == offline_one
        finally:
            released.set()
        for thread in threading.enumerate():
            if thread.name == "monitor-llm-check" and thread not in before:
                thread.join(10)
        assert asked.count(stuck_endpoint) == 1
        assert asked.count(answering) == 2

    def test_a_listing_that_raises_reads_offline_and_logs_its_kind_alone(self, caplog):
        def raising(_config, *, seconds):
            raise RuntimeError("https://zqx.example/v1 with key zqx-secret")

        caplog.set_level(logging.WARNING)
        outcome = checks.check_language_models([object()], listing=raising, seconds=1)
        assert outcome == service_checks.offline(service_checks.NO_ANSWER)
        assert "RuntimeError" in caplog.text
        assert "zqx" not in caplog.text

    def test_a_failure_naming_the_endpoint_reaches_neither_the_payload_nor_the_log(
            self, client, monkeypatch, caplog):
        """The endpoint's name, address and key hold "zqx"; its model, which
        the AI row shows by its name, has a name of its own, which nothing
        else of the payload shows."""
        url = "https://llm.zqx.example/v1"
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(
            "Zqx gateway", base_url=url, api_key="zqx-secret-key", models=("plain-model",)))
        _fake_openai(monkeypatch, {url: _sdk_failure("connection", f"{url}/models?key=zqx-secret-key")})
        caplog.set_level(logging.INFO)

        def language_models_alone(items):
            # The real plan's check, as a deployment runs it; no other is run.
            with monkeypatch.context() as patched:
                patched.setattr(config, "_is_testing", lambda: False)
                planned = checks.plan(items)
            return [(item, check) for item, check in planned if item.id == checks.LANGUAGE_MODELS]

        assert status.run_round(checks_of=language_models_alone) is True
        raw = client.get("/api/monitor").get_data(as_text=True)
        [shown] = [item for item in json.loads(raw)["status"]["items"] if item["id"] == checks.LANGUAGE_MODELS]
        assert (shown["state"], shown["reason"]) == ("offline", "no_answer")
        assert [model["name"] for model in json.loads(raw)["status"]["models"]] == ["plain-model"]
        # The status row's items and the rest of the page name no model, as before the AI row.
        without_the_ai_row = json.loads(raw)
        without_the_ai_row["status"].pop("models")
        assert "plain-model" not in json.dumps(without_the_ai_row)
        assert "zqx" not in raw.lower()
        assert "zqx" not in caplog.text.lower()
        assert "zqx" not in _store_file().read_text(encoding="utf-8").lower()


class _FakeChat:
    """OpenAI's client as a model's check meets it: each model's answer to
    its one short reply, by the model's name, the chunks of its stream or the
    failure its request raises; every client's arguments and every request
    kept."""

    def __init__(self, answers: dict):
        self.answers = answers
        self.made: list[dict] = []
        self.asked: list[dict] = []

    def __call__(self, **kwargs):
        self.made.append(kwargs)

        def create(**asked):
            self.asked.append(asked)
            answer = self.answers[asked["model"]]
            if isinstance(answer, BaseException):
                raise answer
            return iter(answer)

        return types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create)))


def _fake_chat(monkeypatch, answers: dict) -> _FakeChat:
    fake = _FakeChat(answers)
    monkeypatch.setattr("openai.OpenAI", fake)
    return fake


def _chunks(text: str, finish: str | None = "stop") -> list:
    """A stream's chunks as OpenAI's SDK hands them over: the reply's text,
    then its finish reason; none when *finish* is None, as a stream that
    ended before the model finished."""

    def chunk(content, reason):
        delta = types.SimpleNamespace(content=content, tool_calls=None)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(delta=delta, finish_reason=reason)], usage=None)

    return [chunk(text, None), *([chunk(None, finish)] if finish else [])]


def _real_sdk(monkeypatch, respond) -> list:
    """OpenAI's SDK itself, each client it makes sending every request to
    ``respond(request)`` over the mock transport of the HTTP library it is
    built on (:func:`_sdk_http`); the requests, in the order they came."""
    import openai

    http = _sdk_http()
    sent: list = []

    def handler(request):
        sent.append(request)
        return respond(request)

    real = openai.OpenAI
    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: real(
        **kwargs, http_client=http.Client(transport=http.MockTransport(handler))))
    return sent


def _streamed(*events: dict):
    """A 2xx answer streaming *events*, each a ``data:`` line, then its end."""
    body = "".join(f"data: {json.dumps(event)}\n\n" for event in events) + "data: [DONE]\n\n"
    return _sdk_http().Response(200, headers={"content-type": "text/event-stream"}, content=body.encode("utf-8"))


def _reply_stream(text: str = "OK"):
    """A server's stream of a short reply: its text, its finish reason, its usage."""
    head = {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m"}
    return _streamed(
        {**head, "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}]},
        {**head, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        {**head, "choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 2, "total_tokens": 11}},
    )


def _models_alone(monkeypatch):
    """The real plan's model checks, as a deployment runs them; no other
    check is run."""

    def plan(items):
        with monkeypatch.context() as patched:
            patched.setattr(config, "_is_testing", lambda: False)
            planned = checks.plan(items)
        return [(each, check) for each, check in planned if isinstance(each, checks.Model)]

    return plan


def _model(name: str = "deepseek-chat") -> checks.Model:
    """A model of the AI row whose configuration is a token the check hands on."""
    return checks.Model(f"{checks.MODEL_ID_PREFIX}{name}", name, config=object())


class TestTheModelChecks:
    """The AI row's models (``checks.models``) and each one's check
    (``checks.check_model``): one short reply through
    ``model_reply_outcome``, on a thread of its own. The requests each
    provider's SDK sends for it are ``test_providers.TestTheRealSDKs``'s."""

    URL = "https://gateway.invalid/v1"

    def test_each_model_of_the_endpoint_file_in_its_order_the_first_curios_default(self, monkeypatch):
        llm_deployment.offer(
            monkeypatch,
            llm_deployment.endpoint("First", base_url="https://one.invalid/v1",
                                    models=("deepseek-chat", "qwen3-coder")),
            llm_deployment.endpoint("Second", base_url="https://two.invalid/v1", api_key="second-key",
                                    models=("gemma-3-27b",)),
        )
        listed = checks.models()
        assert [(model.id, model.name, model.default) for model in listed] == [
            ("llm:deepseek-chat", "deepseek-chat", True),
            ("llm:qwen3-coder", "qwen3-coder", False),
            ("llm:gemma-3-27b", "gemma-3-27b", False),
        ]
        # Each is asked on its own endpoint with that endpoint's key, which
        # a model never shows.
        assert [(model.config.base_url, model.config.api_key, model.config.model) for model in listed] == [
            ("https://one.invalid/v1", "test-key", "deepseek-chat"),
            ("https://one.invalid/v1", "test-key", "qwen3-coder"),
            ("https://two.invalid/v1", "second-key", "gemma-3-27b"),
        ]
        assert "invalid" not in repr(listed) and "key" not in repr(listed)

    def test_with_no_endpoint_file_there_is_no_model(self, monkeypatch):
        llm_deployment.offer(monkeypatch)
        assert checks.models() == []

    def test_a_name_listed_already_gets_an_id_of_its_own(self, monkeypatch):
        llm_deployment.offer(monkeypatch, *(
            llm_deployment.endpoint(f"Gateway {number}", base_url=f"https://gateway-{number}.invalid/v1",
                                    models=("deepseek-chat",))
            for number in range(3)
        ))
        assert [(model.id, model.name, model.default) for model in checks.models()] == [
            ("llm:deepseek-chat", "deepseek-chat", True),
            ("llm:deepseek-chat#2", "deepseek-chat", False),
            ("llm:deepseek-chat#3", "deepseek-chat", False),
        ]

    def test_a_model_named_as_an_address_or_a_key_shows_as_other(self, monkeypatch):
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(
            base_url=self.URL, models=("https://models.invalid/v1/m", "sk-proj-abcdef123456", "plain-model")))
        assert [(model.id, model.name) for model in checks.models()] == [
            ("llm:other", "other"), ("llm:other#2", "other"), ("llm:plain-model", "plain-model")]

    def test_a_model_is_asked_once_on_a_thread_of_its_own_within_its_limit(self):
        asked: list = []
        model = _model()

        def reply(config, *, seconds):
            asked.append((config, seconds, threading.current_thread().name))
            return ONLINE

        assert checks.check_model(model, reply=reply, seconds=3) == ONLINE
        assert asked == [(model.config, 3, "monitor-model-check")]

    def test_a_reply_that_never_comes_reads_timed_out(self, monkeypatch):
        monkeypatch.setattr(checks, "LISTING_GRACE_SECONDS", 0)
        released = threading.Event()
        asked: list[threading.Thread] = []

        def stuck(_config, *, seconds):
            asked.append(threading.current_thread())
            released.wait(30)
            return ONLINE

        try:
            outcome = checks.check_model(_model(), reply=stuck, seconds=0.2)
        finally:
            released.set()
        assert outcome == service_checks.offline(service_checks.TIMED_OUT)
        for thread in asked:
            thread.join(10)

    def test_a_model_still_asked_since_an_earlier_round_reads_timed_out_and_gets_no_second_thread(
            self, monkeypatch):
        """A check still running past its wait is let go, not stopped. While
        it runs, each round reads its model timed out and starts no thread
        for it, so a reply that hangs holds one thread, not one more each
        hour; once it ends, the model is asked again."""
        monkeypatch.setattr(checks, "LISTING_GRACE_SECONDS", 0)
        before = set(threading.enumerate())
        released = threading.Event()
        asked: list[threading.Thread] = []

        def stuck(_config, *, seconds):
            asked.append(threading.current_thread())
            released.wait(30)
            return ONLINE

        def check_threads():
            return [thread for thread in threading.enumerate()
                    if thread.name == "monitor-model-check" and thread not in before]

        model = _model()
        timed_out = service_checks.offline(service_checks.TIMED_OUT)
        try:
            assert checks.check_model(model, reply=stuck, seconds=0.2) == timed_out
            assert checks.check_model(model, reply=stuck, seconds=0.2) == timed_out
            # Two rounds, one thread: the first round's, still asking.
            [thread] = check_threads()
        finally:
            released.set()
        thread.join(10)
        assert not thread.is_alive()
        assert checks.check_model(model, reply=stuck, seconds=5) == ONLINE
        # Asked twice in all: by the first round's thread, then by this round's.
        assert len(asked) == 2 and asked[0] is thread and asked[1] is not thread

    def test_each_model_has_its_own_check_thread(self, monkeypatch):
        """A model whose reply still runs reads timed out, and the others are
        asked each round."""
        monkeypatch.setattr(checks, "LISTING_GRACE_SECONDS", 0)
        before = set(threading.enumerate())
        released = threading.Event()
        stuck_model, answering = _model("deepseek-chat"), _model("qwen3-coder")
        asked: list[object] = []

        def reply(config, *, seconds):
            asked.append(config)
            if config is stuck_model.config:
                released.wait(30)
            return ONLINE

        timed_out = service_checks.offline(service_checks.TIMED_OUT)
        try:
            for _round in range(2):
                assert checks.check_model(stuck_model, reply=reply, seconds=0.2) == timed_out
                assert checks.check_model(answering, reply=reply, seconds=2) == ONLINE
        finally:
            released.set()
        for thread in threading.enumerate():
            if thread.name == "monitor-model-check" and thread not in before:
                thread.join(10)
        assert asked.count(stuck_model.config) == 1
        assert asked.count(answering.config) == 2

    def test_an_endpoint_still_listing_holds_no_models_check_back(self, monkeypatch):
        """The endpoints' listings and the models' checks keep their threads
        apart: the models of an endpoint whose listing still runs are asked."""
        monkeypatch.setattr(checks, "LISTING_GRACE_SECONDS", 0)
        before = set(threading.enumerate())
        released = threading.Event()

        def stuck(_config, *, seconds):
            released.wait(30)
            return ONLINE

        def answering(_config, *, seconds):
            return ONLINE

        try:
            listed = checks.check_language_models([object()], listing=stuck, seconds=0.2)
            replied = checks.check_model(_model(), reply=answering, seconds=2)
        finally:
            released.set()
        for thread in threading.enumerate():
            if thread.name == "monitor-llm-check" and thread not in before:
                thread.join(10)
        assert (listed, replied) == (service_checks.offline(service_checks.TIMED_OUT), ONLINE)

    def test_a_check_that_raises_leaves_its_model_as_it_was_and_logs_its_kind_alone(self, monkeypatch, caplog):
        """What a model's reply raises is raised again once its thread is
        joined, so a round leaves the model as it was, as it leaves an item
        whose check raises, and logs the kind alone."""
        failure = RuntimeError("https://zqx.invalid/v1 with key zqx-secret")

        def raising(_config, *, seconds):
            raise failure

        model = _model()
        with pytest.raises(RuntimeError) as raised:
            checks.check_model(model, reply=raising, seconds=1)
        assert raised.value is failure

        monkeypatch.setattr(checks, "roster", _row())
        status.put_outcome(model.id, ONLINE, at=AT)

        def plan(_items):
            return [(model, functools.partial(checks.check_model, model, reply=raising, seconds=1))]

        caplog.set_level(logging.WARNING)
        assert status.run_round(checks_of=plan) is True
        kept = status.read()["items"][model.id]
        assert (kept["state"], kept["lastChecked"]) == ("online", AT_STAMP)
        assert f"The status check of {model.id} failed with RuntimeError" in caplog.text
        assert "zqx" not in caplog.text

    def test_a_reply_that_raises_after_its_wait_gave_up_is_logged_by_its_kind_alone(self, monkeypatch, caplog):
        """A reply that raises once its wait has given up, as a connection
        that hung and then fails does, raises after the round has read its
        model timed out: its thread logs it as the round logs a check that
        raises, the model's id and the kind, and nothing else. One that
        raises within its wait is raised again for the round to log, and its
        thread logs nothing."""
        caplog.set_level(logging.WARNING)
        failure = RuntimeError("https://zqx.invalid/v1 with key zqx-secret")

        def raising(_config, *, seconds):
            raise failure

        with pytest.raises(RuntimeError) as raised:
            checks.check_model(_model("qwen3-coder"), reply=raising, seconds=1)
        assert raised.value is failure
        assert [record for record in caplog.records if record.name == checks.log.name] == []

        monkeypatch.setattr(checks, "LISTING_GRACE_SECONDS", 0)
        released = threading.Event()

        def late(_config, *, seconds):
            released.wait(30)
            raise RuntimeError("https://zqx.invalid/v1 with key zqx-secret")

        model = _model()
        try:
            outcome = checks.check_model(model, reply=late, seconds=0.2)
            thread = checks._listings[model.id]
            assert thread.is_alive()
        finally:
            released.set()
        assert outcome == service_checks.offline(service_checks.TIMED_OUT)
        thread.join(10)
        assert not thread.is_alive()
        logged = [record for record in caplog.records if record.name == checks.log.name]
        assert [(record.levelno, record.getMessage(), record.exc_info) for record in logged] == [
            (logging.WARNING, f"The status check of {model.id} failed with RuntimeError", None)]
        assert "zqx" not in caplog.text

    @pytest.mark.parametrize("old, new, kind", [
        ("## reply-check", "## reply-checks", "AgentTextError"),
        ("Reply with OK.", "Reply with {{no.such.field}}.", "PromptTemplateError"),
    ], ids=["a-section-renamed", "a-marker-no-field-defines"])
    def test_a_page_of_the_checks_words_that_cannot_be_read_sends_nothing_and_leaves_each_model_as_it_was(
            self, tmp_path, monkeypatch, caplog, old, new, kind):
        """The check's words are read before anything is asked, so a broken
        ``model-checks.md`` sends nothing: each model's check raises, and the
        round leaves the model as it was and logs the kind alone, never the
        page or where it is. Read as under ``--dev``, from a copy of the base
        entry."""
        from utk_curio.backend.app.agents.domain import agent_text

        base = tmp_path / agent_text.base_dir().name
        shutil.copytree(agent_text.base_dir(), base)
        page = base / providers.CHECKS_PAGE
        text = page.read_text(encoding="utf-8")
        assert text.count(old) == 1, old
        page.write_text(text.replace(old, new), encoding="utf-8")
        monkeypatch.setattr(agent_text, "base_dir", lambda: base)
        monkeypatch.setenv("CURIO_DEV", "1")

        fake = _fake_chat(monkeypatch, {})
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(
            base_url=self.URL, models=("deepseek-chat", "qwen3-coder")))
        listed = checks.models()
        assert [model.id for model in listed] == ["llm:deepseek-chat", "llm:qwen3-coder"]
        for model in listed:
            status.put_outcome(model.id, ONLINE, at=AT)

        caplog.set_level(logging.WARNING)
        assert status.run_round(checks_of=_models_alone(monkeypatch)) is True
        assert fake.made == fake.asked == []
        held = status.read()["items"]
        for model in listed:
            assert (held[model.id]["state"], held[model.id]["lastChecked"]) == ("online", AT_STAMP)
            assert f"The status check of {model.id} failed with {kind}" in caplog.text
        assert "model-checks" not in caplog.text
        assert str(tmp_path) not in caplog.text

    def test_a_whole_reply_reads_online_and_so_does_one_the_cap_cut(self, monkeypatch):
        """Asked as a turn asks, streamed, once and with no retry: "Reply
        with OK.", at most 32 output tokens, no tools. A reply the cap cut
        (finish reason ``length``) came whole."""
        fake = _fake_chat(monkeypatch, {"deepseek-chat": _chunks("OK"),
                                        "qwen3-coder": _chunks("O", finish="length")})
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(
            base_url=self.URL, models=("deepseek-chat", "qwen3-coder")))
        outcomes = [checks.check_model(model, reply=agents_service.model_reply_outcome, seconds=3)
                    for model in checks.models()]
        assert outcomes == [ONLINE, ONLINE]
        assert [(made["base_url"], made["max_retries"]) for made in fake.made] == [(self.URL, 0), (self.URL, 0)]
        assert [asked["model"] for asked in fake.asked] == ["deepseek-chat", "qwen3-coder"]
        for asked in fake.asked:
            assert [(message["role"], message["content"]) for message in asked["messages"]] == [
                ("user", "Reply with OK.")]
            assert (asked["max_tokens"], asked["stream"]) == (providers.REPLY_CHECK_MAX_TOKENS, True) == (32, True)
            assert "tools" not in asked

    def test_a_stream_that_ends_before_the_model_finished_is_a_query_issue(self, monkeypatch):
        _fake_chat(monkeypatch, {"deepseek-chat": _chunks("O", finish=None)})
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(base_url=self.URL, models=("deepseek-chat",)))
        [model] = checks.models()
        assert checks.check_model(model, reply=agents_service.model_reply_outcome, seconds=3) == (
            service_checks.query_issue(service_checks.UNREADABLE))

    @pytest.mark.parametrize("failure, outcome", [
        ("connection", service_checks.offline(service_checks.NO_ANSWER)),
        ("timeout", service_checks.offline(service_checks.TIMED_OUT)),
        ("503", service_checks.offline(service_checks.HTTP_STATUS, http_status=503)),
        ("401", service_checks.offline(service_checks.HTTP_STATUS, http_status=401)),
        ("unreadable", service_checks.query_issue(service_checks.UNREADABLE)),
        ("other", service_checks.query_issue(service_checks.UNREADABLE)),
    ])
    def test_a_failure_is_read_by_its_kind_and_nothing_is_sent_again(self, monkeypatch, failure, outcome):
        fake = _fake_chat(monkeypatch, {"deepseek-chat": _sdk_failure(failure, f"{self.URL}/chat/completions")})
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(base_url=self.URL, models=("deepseek-chat",)))
        [model] = checks.models()
        assert checks.check_model(model, reply=agents_service.model_reply_outcome, seconds=3) == outcome
        # Asked once, a 503 a turn sends again among them.
        assert len(fake.asked) == 1

    def test_a_model_with_no_key_reads_offline_and_is_not_asked(self, monkeypatch):
        fake = _fake_chat(monkeypatch, {})
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(
            base_url=self.URL, api_key="", models=("deepseek-chat",)))
        [model] = checks.models()
        assert checks.check_model(model, reply=agents_service.model_reply_outcome, seconds=3) == (
            service_checks.offline(service_checks.NO_ANSWER))
        assert (fake.made, fake.asked) == ([], [])

    def test_an_error_a_gateway_sends_in_its_stream_reads_offline_and_its_text_reaches_nothing(
            self, client, monkeypatch, caplog):
        """A gateway (LiteLLM) opens a 2xx stream, then sends an error event
        in it when a model's server is down, naming that server, and OpenAI's
        SDK raises it with no status. The model reads Offline: with the HTTP
        status the error names (its digits or a number), else no answer. The
        error's text, as the endpoint's name and key, reaches neither the
        payload, the log nor status.json. Asked through the SDK itself."""
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(
            "Zqx gateway", base_url=self.URL, api_key="zqx-secret-key",
            models=("deepseek-chat", "qwen3-coder", "gemma-3-27b")))
        errors = iter([
            {"message": "litellm.APIConnectionError: Cannot connect to host deepseek.zqx.invalid:443",
             "type": None, "param": None, "code": "500"},
            {"message": "litellm.ServiceUnavailableError: zqx-node-7 did not answer", "code": 503},
            {"message": "litellm.APIError: zqx-node-8 is down", "type": None, "param": None, "code": None},
        ])
        sent = _real_sdk(monkeypatch, lambda request: _streamed({"error": next(errors)}))
        caplog.set_level(logging.INFO)

        assert status.run_round(checks_of=_models_alone(monkeypatch)) is True
        assert len(sent) == 3
        raw = client.get("/api/monitor").get_data(as_text=True)
        assert [(model["name"], model["state"], model["reason"], model["httpStatus"])
                for model in json.loads(raw)["status"]["models"]] == [
            ("deepseek-chat", "offline", "http_status", 500),
            ("qwen3-coder", "offline", "http_status", 503),
            ("gemma-3-27b", "offline", "no_answer", None),
        ]
        stored = _store_file().read_text(encoding="utf-8")
        for text in (raw, caplog.text, stored):
            assert "zqx" not in text.lower()
        for text in (raw, stored):
            assert "gateway.invalid" not in text

    def test_a_round_counts_in_neither_llm_performance_nor_usage(self, monkeypatch):
        """The checks' replies count in no figure: not LLM performance's,
        which the AI row's counts are, nor the Usage tab's. A turn on the
        same model counts, as every request on Curio's own endpoint does."""
        llm_deployment.offer(monkeypatch, llm_deployment.endpoint(base_url=self.URL, models=("deepseek-chat",)))
        sent = _real_sdk(monkeypatch, lambda request: _reply_stream("OK"))
        counted: list = []
        monkeypatch.setattr(llm_performance, "record", lambda *args, **kwargs: counted.append(("llm", args)))
        monkeypatch.setattr(monitor_usage, "record", lambda *args, **kwargs: counted.append(("usage", args)))

        assert status.run_round(checks_of=_models_alone(monkeypatch)) is True
        assert len(sent) == 1
        assert status.read()["items"]["llm:deepseek-chat"]["state"] == "online"
        assert counted == []

        [model] = checks.models()
        turn = providers.run_chat_turn(model.config, [{"role": "user", "content": "Where are the parks?"}])
        assert (turn.text, len(sent)) == ("OK", 2)
        assert counted == [("llm", ("deepseek-chat",))]


class _Requests:
    """``egress.fetch``'s *request_fn*: answers every request with *answer*, a
    ``(status, headers, body)`` or a failure to raise, and keeps each
    request's method, URL and headers."""

    def __init__(self, answer):
        self.answer = answer
        self.asked: list[tuple[str, str, dict]] = []

    def __call__(self, method, url, headers=None):
        self.asked.append((method, url, dict(headers or {})))
        if isinstance(self.answer, BaseException):
            raise self.answer
        answer_status, answer_headers, body = self.answer
        return answer_status, dict(answer_headers), body, answer_headers.get("Location")


class TestTheWebSearchCheck:
    SEARXNG = "http://searxng:8080/search?q={q}&format=json"

    def _check(self, answer):
        asked = _Requests(answer)
        return agents_service.web_search_outcome(seconds=5, request_fn=asked, resolver=_resolve), asked

    def test_searxngs_rows_read_online_asked_as_web_search_asks(self, monkeypatch):
        monkeypatch.setenv("CURIO_SEARCH_URL", self.SEARXNG)
        body = json.dumps({"results": [{"title": "OpenStreetMap", "url": "https://www.openstreetmap.org/"}]})
        outcome, asked = self._check((200, {"Content-Type": "application/json"}, body.encode()))
        assert outcome == ONLINE
        [(method, url, headers)] = asked.asked
        assert (method, url) == ("GET", "http://searxng:8080/search?q=OpenStreetMap&format=json")
        assert headers["User-Agent"] == service_checks.USER_AGENT

    def test_duckduckgos_related_topics_read_online(self, monkeypatch):
        monkeypatch.delenv("CURIO_SEARCH_URL", raising=False)
        body = json.dumps({"RelatedTopics": [{"FirstURL": "https://duckduckgo.com/OpenStreetMap",
                                              "Text": "OpenStreetMap - a free map of the world"}]})
        outcome, asked = self._check((200, {}, body.encode()))
        assert outcome == ONLINE
        assert asked.asked[0][1].startswith("https://api.duckduckgo.com/?q=OpenStreetMap&")

    @pytest.mark.parametrize("body", [{"results": []}, {"RelatedTopics": []}, {"results": ["not a row"]}])
    def test_an_answer_with_no_rows_is_a_query_issue_of_no_results(self, monkeypatch, body):
        monkeypatch.setenv("CURIO_SEARCH_URL", self.SEARXNG)
        outcome, _asked = self._check((200, {}, json.dumps(body).encode()))
        assert outcome == service_checks.query_issue(service_checks.NO_RESULTS)

    @pytest.mark.parametrize("body", [b"<html><body>Too many requests</body></html>", b"", b'{"answer": 1}'])
    def test_an_answer_web_search_cannot_read_is_a_query_issue(self, monkeypatch, body):
        monkeypatch.setenv("CURIO_SEARCH_URL", self.SEARXNG)
        outcome, _asked = self._check((200, {}, body))
        assert outcome == service_checks.query_issue(service_checks.UNREADABLE)

    def test_json_nested_past_what_the_parser_reads_is_a_query_issue(self, monkeypatch):
        monkeypatch.setenv("CURIO_SEARCH_URL", self.SEARXNG)
        depth = 100_000
        body = b"[" * depth + b"]" * depth
        # Read whole, under the bound egress cuts an answer at.
        assert len(body) < egress.MAX_BODY_BYTES
        # Not vacuous: the parser refuses it with a RecursionError, which is
        # no ValueError.
        with pytest.raises(RecursionError):
            json.loads(body)
        outcome, _asked = self._check((200, {}, body))
        assert outcome == service_checks.query_issue(service_checks.UNREADABLE)

    @pytest.mark.parametrize("code", [403, 429, 503])
    def test_another_status_is_offline_with_it(self, monkeypatch, code):
        monkeypatch.setenv("CURIO_SEARCH_URL", self.SEARXNG)
        outcome, _asked = self._check((code, {}, b'{"results": []}'))
        assert outcome == service_checks.offline(service_checks.HTTP_STATUS, http_status=code)

    @pytest.mark.parametrize("failure, reason", [
        (requests.exceptions.ConnectionError("connection refused"), service_checks.NO_ANSWER),
        (requests.exceptions.ReadTimeout("read timed out"), service_checks.TIMED_OUT),
        (egress.EgressDeadlinePassed("the request was still running at its deadline"), service_checks.TIMED_OUT),
    ])
    def test_no_answer_in_time_is_offline(self, monkeypatch, failure, reason):
        monkeypatch.setenv("CURIO_SEARCH_URL", self.SEARXNG)
        outcome, _asked = self._check(failure)
        assert outcome == service_checks.offline(reason)

    def test_a_connection_its_machine_refuses_is_no_answer_and_no_time_ran_out(self, monkeypatch):
        """Asked over the network's own transport, of a port of this machine
        that nothing listens at."""
        with socket.socket() as held:
            held.bind(("127.0.0.1", 0))
            monkeypatch.setenv("CURIO_SEARCH_URL", f"http://127.0.0.1:{held.getsockname()[1]}/search?q={{q}}")
            outcome = agents_service.web_search_outcome(seconds=5, request_fn=None, resolver=None)
        assert outcome == service_checks.offline(service_checks.NO_ANSWER)


class TestTheHuggingFaceCheck:
    URL = "https://huggingface.co/org/model/resolve/0123456789abcdef/config.json"

    def _check(self, answer):
        asked = _Requests(answer)
        return checks.check_hugging_face(self.URL, seconds=5, request_fn=asked, resolver=_resolve), asked

    def test_a_head_with_curios_user_agent_and_no_token(self, monkeypatch):
        monkeypatch.setenv("HF_TOKEN", "hf_zqx_secret")
        outcome, asked = self._check((200, {}, b""))
        assert outcome == ONLINE
        [(method, url, headers)] = asked.asked
        assert (method, url) == ("HEAD", self.URL)
        assert headers["User-Agent"] == service_checks.USER_AGENT
        assert not {name.lower() for name in headers} & {"authorization", "cookie"}
        assert "zqx" not in json.dumps(headers)

    def test_a_redirect_reads_online_and_is_not_followed(self):
        outcome, asked = self._check((302, {"Location": "https://cdn-lfs.hf.co/repos/config.json"}, b""))
        assert outcome == ONLINE
        assert len(asked.asked) == 1

    @pytest.mark.parametrize("code", [401, 403])
    def test_a_gate_reads_online(self, code):
        outcome, _asked = self._check((code, {}, b""))
        assert outcome == ONLINE

    @pytest.mark.parametrize("code", [404, 429, 500, 503])
    def test_another_status_is_offline_with_it(self, code):
        outcome, _asked = self._check((code, {}, b""))
        assert outcome == service_checks.offline(service_checks.HTTP_STATUS, http_status=code)

    @pytest.mark.parametrize("failure, reason", [
        (requests.exceptions.ConnectionError("connection refused"), service_checks.NO_ANSWER),
        (requests.exceptions.ReadTimeout("read timed out"), service_checks.TIMED_OUT),
    ])
    def test_no_answer_in_time_is_offline(self, failure, reason):
        outcome, _asked = self._check(failure)
        assert outcome == service_checks.offline(reason)


class TestTheWeightsProbe:
    def _shipped_fetch(self):
        from utk_curio import shipped

        folder = next(
            folder for folder in sorted(shipped.path("packages").iterdir())
            if (manifest := model_packages._model_manifest(folder)) is not None and manifest.model.fetch is not None
        )
        return folder, model_packages._model_manifest(folder).model.fetch

    def test_it_is_a_file_a_shipped_model_package_fetches(self):
        _folder, fetch = self._shipped_fetch()
        probe = model_packages.fetched_weights_probe_url()
        assert probe in {source_url(fetch, item.path) for item in fetch.files}
        assert probe.startswith("https://huggingface.co/")

    def test_a_package_of_another_catalog_root_never_sets_it(self, tmp_path, monkeypatch):
        folder, _fetch = self._shipped_fetch()
        document = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        document["model"]["fetch"]["huggingface"] = "zqx/decoy"
        decoy = tmp_path / "catalog" / folder.name
        decoy.mkdir(parents=True)
        (decoy / "manifest.json").write_text(json.dumps(document), encoding="utf-8")
        # Not vacuous: the decoy is a model package that fetches weights.
        assert model_packages._model_manifest(decoy).model.fetch.huggingface == "zqx/decoy"
        monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(tmp_path / "catalog"))
        assert "zqx" not in model_packages.fetched_weights_probe_url()

    def test_with_no_shipped_package_that_fetches_weights_the_row_leaves_hugging_face_out(self, monkeypatch):
        assert checks.HUGGING_FACE in [item.id for item in checks.roster()]
        monkeypatch.setattr(packages_service, "fetched_weights_probe_url", lambda: None)
        assert checks.HUGGING_FACE not in [item.id for item in checks.roster()]


class _Timers:
    """``threading.Timer`` as a test stands in for it: each timer made is
    kept, and none runs until the test runs its function."""

    def __init__(self):
        self.made: list[types.SimpleNamespace] = []

    def __call__(self, seconds, function):
        timer = types.SimpleNamespace(seconds=seconds, function=function, daemon=False, started=False,
                                      cancelled=False)
        timer.start = lambda: setattr(timer, "started", True)
        timer.cancel = lambda: setattr(timer, "cancelled", True)
        self.made.append(timer)
        return timer


@pytest.fixture()
def timers(monkeypatch):
    made = _Timers()
    monkeypatch.setattr(status, "_timer_factory", made)
    return made


@pytest.fixture()
def not_testing(monkeypatch):
    """The process as a start that is not --testing runs it."""
    monkeypatch.setattr(config, "_is_testing", lambda: False)


SMALL_ROW = (checks.Item(checks.OVERPASS, checks.CURIO), checks.Item(checks.NOMINATIM, checks.CURIO))


def _plan_of(outcomes: dict):
    """A fake plan: each item of *outcomes* checked as reading its outcome, or
    raising it."""

    def check_of(outcome):
        def check():
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome
        return check

    return lambda items: [(item, check_of(outcomes[item.id])) for item in items if item.id in outcomes]


class TestTheSchedule:
    def test_nothing_starts_under_testing(self, timers):
        assert status.start() is False
        assert status.mark_visit() is False
        assert timers.made == []

    def test_the_real_plan_refuses_under_testing_and_a_round_writes_nothing(self):
        with pytest.raises(checks.ChecksRefused):
            checks.plan(checks.roster())
        assert status.run_round() is False
        assert not _store_file().exists()

    @pytest.mark.parametrize("no_auth", [False, True], ids=["a-deploy-start", "a-local-start"])
    def test_a_start_sends_nothing_until_the_first_visit_then_checks_every_hour(
            self, timers, not_testing, monkeypatch, no_auth):
        """A ``--deploy`` start (``CURIO_NO_AUTH`` off) as a local one: start()
        arms the rounds and sends nothing, so a stack that never asks
        ``/api/monitor``, as CI's test-exec-user stack, checks nothing. The
        first round runs at the first visit, which a deploy makes once its
        stack is up, in the context of the app start() was handed, then
        every hour."""
        monkeypatch.setattr(config, "CURIO_NO_AUTH", no_auth)
        monkeypatch.setattr(checks, "roster", _row(*SMALL_ROW))
        round_app = flask.Flask("status-round")
        apps = []

        def plan(items):
            apps.append(flask.current_app.name if flask.has_app_context() else None)
            return _plan_of({checks.OVERPASS: ONLINE,
                             checks.NOMINATIM: service_checks.offline(service_checks.NO_ANSWER)})(items)

        monkeypatch.setattr(status, "_checks_of", plan)
        assert status.start(round_app) is True
        # Nothing is put off to run, and nothing ran.
        assert timers.made == []
        assert apps == []
        assert not _store_file().exists()

        assert status.mark_visit() is True
        [first] = timers.made
        assert (first.seconds, first.daemon, first.started) == (0, True, True)
        first.function()
        held = status.read()
        assert held["items"][checks.OVERPASS]["state"] == "online"
        assert held["items"][checks.NOMINATIM]["state"] == "offline"
        assert held["lastRound"] is not None
        # The round ran in the context of the app start() was handed.
        assert apps == ["status-round"]
        assert [timer.seconds for timer in timers.made] == [0, status.CHECK_EVERY_SECONDS]
        assert timers.made[-1].started is True
        # A second visit begins nothing more.
        assert status.mark_visit() is False
        assert len(timers.made) == 2

    def test_a_second_start_arms_nothing_more(self, timers, not_testing):
        assert status.start() is True
        assert status.start() is False
        assert timers.made == []
        assert status.mark_visit() is True
        assert len(timers.made) == 1

    def test_the_monitor_page_is_the_visit(self, client, monkeypatch):
        visits = []
        monkeypatch.setattr(status, "mark_visit", lambda: visits.append(1) or False)
        assert client.get("/api/monitor").status_code == 200
        assert visits == [1]

    def test_a_process_start_did_not_arm_never_begins(self, timers, not_testing):
        assert status.mark_visit() is False
        assert timers.made == []

    def test_a_round_that_fails_puts_off_the_next_all_the_same(self, timers, not_testing, monkeypatch, caplog):
        def failing():
            raise RuntimeError("https://zqx.example/?token=zqx-secret")

        monkeypatch.setattr(checks, "roster", failing)
        caplog.set_level(logging.WARNING)
        status.start()
        status.mark_visit()
        timers.made[0].function()
        assert [timer.seconds for timer in timers.made] == [0, status.CHECK_EVERY_SECONDS]
        assert "RuntimeError" in caplog.text
        assert "zqx" not in caplog.text

    def test_a_round_keeps_each_outcome_as_its_check_ends_then_its_end(self, monkeypatch):
        monkeypatch.setattr(checks, "roster", _row(*SMALL_ROW))
        plan = _plan_of({checks.OVERPASS: ONLINE,
                         checks.NOMINATIM: service_checks.query_issue(service_checks.UNREADABLE)})
        assert status.run_round(checks_of=plan) is True
        held = status.read()
        assert {item_id: entry["state"] for item_id, entry in held["items"].items()} == {
            checks.OVERPASS: "online", checks.NOMINATIM: "query_issue"}
        assert held["items"][checks.NOMINATIM]["reason"] == "unreadable"
        assert held["lastRound"] is not None

    def test_a_check_that_raises_leaves_its_item_as_it_was(self, monkeypatch, caplog):
        monkeypatch.setattr(checks, "roster", _row(*SMALL_ROW))
        status.put_outcome(checks.NOMINATIM, ONLINE, at=AT)
        plan = _plan_of({checks.OVERPASS: ONLINE,
                         checks.NOMINATIM: RuntimeError("https://zqx.example/?token=zqx-secret")})
        caplog.set_level(logging.WARNING)
        assert status.run_round(checks_of=plan) is True
        assert status.read()["items"][checks.NOMINATIM]["lastChecked"] == AT_STAMP
        assert status.read()["items"][checks.OVERPASS]["state"] == "online"
        assert "RuntimeError" in caplog.text
        assert "zqx" not in caplog.text

    def test_the_real_plan_checks_each_item_set_up_and_runs_none_as_it_plans(self, monkeypatch):
        llm_deployment.offer(monkeypatch)
        monkeypatch.delenv("CURIO_SEARCH_URL", raising=False)
        ran: list[str] = []
        for name in ("check_overpass", "check_place_search", "check_status_item"):
            monkeypatch.setattr(discovery_service, name, lambda *args, _name=name, **kwargs: ran.append(_name))
        monkeypatch.setattr(agents_service, "web_search_outcome", lambda **kwargs: ran.append("web_search_outcome"))
        monkeypatch.setattr(checks, "check_hugging_face", lambda *args, **kwargs: ran.append("check_hugging_face"))
        monkeypatch.setattr(checks, "check_language_models",
                            lambda *args, **kwargs: ran.append("check_language_models"))
        items = checks.roster()
        # The plan alone as a start that is not --testing makes it: the
        # checks it plans ask fakes.
        with monkeypatch.context() as patched:
            patched.setattr(config, "_is_testing", lambda: False)
            planned = checks.plan(items)
        assert ran == []
        # Language models have no endpoint file: not set up, so not planned.
        assert [item.id for item, _check in planned] == [item.id for item in items if item.set_up]
        assert checks.LANGUAGE_MODELS not in [item.id for item, _check in planned]
        for _item, check in planned:
            check()
        discovery_items = sum(1 for item in items if item.group == checks.DISCOVERY)
        assert sorted(ran) == sorted(
            ["web_search_outcome", "check_overpass", "check_place_search", "check_hugging_face"]
            + ["check_status_item"] * discovery_items
        )

    def test_the_real_plan_checks_each_model_after_the_items_and_runs_none_as_it_plans(self, monkeypatch):
        """Each model of the endpoint file, in its order, after the row's
        items, whose checks stay as they are: the language models item keeps
        its listing. Each model is asked on its own endpoint, within the
        checks' limit."""
        llm_deployment.offer(
            monkeypatch,
            llm_deployment.endpoint("First", base_url="https://one.invalid/v1",
                                    models=("deepseek-chat", "qwen3-coder")),
            llm_deployment.endpoint("Second", base_url="https://two.invalid/v1", models=("gemma-3-27b",)),
        )
        asked: list = []

        def reply(config, *, seconds):
            asked.append((config.base_url, config.model, seconds))
            return ONLINE

        listed: list = []

        def listing(configs, **kwargs):
            listed.append([config.base_url for config in configs])
            return ONLINE

        monkeypatch.setattr(agents_service, "model_reply_outcome", reply)
        monkeypatch.setattr(checks, "check_language_models", listing)
        with monkeypatch.context() as patched:
            patched.setattr(config, "_is_testing", lambda: False)
            planned = checks.plan([checks.Item(checks.LANGUAGE_MODELS, checks.CURIO)])
        assert (asked, listed) == ([], [])
        assert [each.id for each, _check in planned] == [
            checks.LANGUAGE_MODELS, "llm:deepseek-chat", "llm:qwen3-coder", "llm:gemma-3-27b"]
        outcomes = [check() for _each, check in planned]
        assert outcomes == [ONLINE] * 4
        assert listed == [["https://one.invalid/v1", "https://two.invalid/v1"]]
        assert asked == [
            ("https://one.invalid/v1", "deepseek-chat", service_checks.CHECK_SECONDS),
            ("https://one.invalid/v1", "qwen3-coder", service_checks.CHECK_SECONDS),
            ("https://two.invalid/v1", "gemma-3-27b", service_checks.CHECK_SECONDS),
        ]
