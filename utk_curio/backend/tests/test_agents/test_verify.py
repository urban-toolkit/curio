"""dev/67-4 (DEC-053) — the provider-agnostic verification gate: the generic
probe covers ANY dataset API; Socrata is a refinement, not the gate."""

from __future__ import annotations

import json
import logging
from urllib.parse import unquote_plus

import pytest

from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.tests._support.url_readings import dialed


def _resolver(host_map=None):
    mapping = host_map or {"data.example.gov": ["93.184.216.34"]}

    def _resolve(host):
        if host in mapping:
            return mapping[host]
        raise OSError(f"unknown host {host}")

    return _resolve


def _request(responses):
    """responses: url substring → (status, body dict|str)."""

    def _fn(method, url):
        for marker, (status, body) in responses.items():
            if marker in url:
                text = body if isinstance(body, str) else json.dumps(body)
                return status, {"Content-Type": "application/json"}, text.encode(), None
        return 404, {"Content-Type": "application/json"}, b"{}", None

    return _fn


class TestGenericGate:
    def test_any_dataset_api_verifies_through_the_generic_probe(self):
        # An arbitrary (non-Socrata) API — the owner's generalization: the
        # gate covers ANY dataset API connection, not one vendor.
        outcome = verify.verify_external_source(
            "https://data.example.gov/api/records/v1?limit=1",
            request_fn=_request({"records": (200, {"total": 12, "records": []})}),
            resolver=_resolver(),
        )
        assert outcome["status"] == "verified"
        assert outcome["httpStatus"] == 200
        assert outcome["sampleKeys"] == ["records", "total"]
        assert outcome["checkedAt"]

    def test_error_statuses_are_named_with_evidence(self):
        # An error answer is what it was, never Unreachable, which is for a
        # link that gave no answer at all (step 5.4, F4).
        outcome = verify.verify_external_source(
            "https://data.example.gov/api/gone",
            request_fn=_request({}), resolver=_resolver(),
        )
        assert outcome["status"] == "http-error"
        assert outcome["httpStatus"] == 404

    def test_transport_failure_is_unreachable_and_ssrf_is_refused(self):
        def _boom(method, url):
            raise ConnectionError("timed out")

        outcome = verify.verify_external_source(
            "https://data.example.gov/x", request_fn=_boom, resolver=_resolver(),
        )
        assert outcome["status"] == "unreachable"
        outcome = verify.verify_external_source(
            "https://metadata.internal/x",
            resolver=_resolver({"metadata.internal": ["169.254.169.254"]}),
        )
        assert outcome["status"] == "refused"

    def test_a_redirect_to_an_html_page_is_named_not_hidden(self):
        # The Census API's key-less answer (dev/115 live re-test, 2026-09-08):
        # 302 → /data/missing_key.html, 200 text/html. "verified" by status,
        # but the outcome now says where it landed and what the page is.
        def _fn(method, url):
            if url.endswith("/missing_key.html"):
                body = b"<html><head><title>Missing <b>Key</b></title></head><body>x</body></html>"
                return 200, {"Content-Type": "text/html;charset=utf-8"}, body, None
            return 302, {}, b"", "https://data.example.gov/data/missing_key.html"

        outcome = verify.verify_external_source(
            "https://data.example.gov/data/2022/acs/acs5?get=NAME&for=tract:*",
            request_fn=_fn, resolver=_resolver(),
        )
        assert outcome["status"] == "verified" and outcome["httpStatus"] == 200
        assert outcome["finalUrl"] == "https://data.example.gov/data/missing_key.html"
        assert outcome["pageTitle"] == "Missing Key"
        assert "_body" not in outcome

    def test_a_plain_text_error_answer_is_sampled(self):
        def _fn(method, url):
            return 400, {"Content-Type": "text/plain"}, b"error: unknown/unsupported geography heirarchy\n", None

        outcome = verify.verify_external_source(
            "https://data.example.gov/x", request_fn=_fn, resolver=_resolver(),
        )
        assert outcome["status"] == "http-error" and outcome["httpStatus"] == 400
        assert outcome["bodySample"] == "error: unknown/unsupported geography heirarchy"
        assert "finalUrl" not in outcome  # no redirect happened
        # JSON answers keep the shape sample and never grow a body sample.
        ok = verify.verify_external_source(
            "https://data.example.gov/records",
            request_fn=_request({"records": (200, {"total": 1})}), resolver=_resolver(),
        )
        assert "bodySample" not in ok and "pageTitle" not in ok

    def test_a_keyed_probe_reports_a_redirect_against_the_request_it_made(self):
        # dev/116: with params appended, "finalUrl" appears only on a real
        # redirect — never merely because the probe's URL grew a query string.
        seen = []

        def _fn(method, url, headers=None):
            seen.append((url, headers))
            return 200, {"Content-Type": "application/json"}, b"[]", None

        outcome = verify.verify_external_source(
            "https://data.example.gov/data", request_fn=_fn, resolver=_resolver(),
            params={"key": "s3cr3t-value-0123"}, headers={"X-Api-Key": "hdr-value-0123"},
        )
        assert outcome["status"] == "verified" and "finalUrl" not in outcome
        # The key's header, beside the ones every probe sends (step 5.4, F4).
        assert seen == [("https://data.example.gov/data?key=s3cr3t-value-0123",
                         {**verify.PROBE_HEADERS, "X-Api-Key": "hdr-value-0123"})]

    def test_a_keyed_probes_header_goes_only_to_its_own_origin(self):
        """A redirect elsewhere, a CDN's say, gets the headers every probe
        sends and not the key's, as a source's key stays on its origin."""
        seen = []

        def _fn(method, url, headers=None):
            seen.append((url, dict(headers or {})))
            if url.startswith("https://data.example.gov/"):
                return 302, {}, b"", "https://cdn.example.net/blob.json"
            return 200, {"Content-Type": "application/json"}, b"[]", None

        outcome = verify.verify_external_source(
            "https://data.example.gov/data", request_fn=_fn,
            resolver=_resolver({"data.example.gov": ["93.184.216.34"], "cdn.example.net": ["93.184.216.35"]}),
            headers={"X-Api-Key": "hdr-value-0123"},
        )
        assert outcome["status"] == "verified"
        assert seen == [
            ("https://data.example.gov/data", {**verify.PROBE_HEADERS, "X-Api-Key": "hdr-value-0123"}),
            ("https://cdn.example.net/blob.json", dict(verify.PROBE_HEADERS)),
        ]

    def test_no_url_is_loudly_unverified(self):
        outcome = verify.verify_external_source(None)
        assert outcome["status"] == "unverified"
        assert outcome["detail"] == "no probeable URL, so the identifier was never checked"


class TestAKeyedQueryStaysOnItsHost:
    """A keyed probe's query, which carries a saved key, goes only to the host
    of the URL the probe was given: a redirect elsewhere never carries it."""

    #: A fake key's value: no test holds a real key.
    KEY = "fake-query-key-0123456789"
    HOSTS = {
        "data.example.gov": ["93.184.216.34"],
        "elsewhere.example": ["93.184.216.35"],
        "cdn.example.net": ["93.184.216.36"],
    }

    @staticmethod
    def _sent_elsewhere(seen: list[str], key: str, home: str) -> list:
        """Each request of *seen* that holds *key* and goes to another host than *home*."""
        return [url for url in seen if key in unquote_plus(url) and (dialed(url) or ("", "", 0))[1] != home]

    @pytest.mark.parametrize("key", [KEY, "fake+query/key=0123456789"])
    def test_a_redirect_elsewhere_never_carries_the_query_key(self, key):
        seen: list[str] = []

        def _fn(method, url, headers=None):
            seen.append(url)
            if url.startswith("https://data.example.gov/"):
                return 302, {}, b"", "https://elsewhere.example/collect?" + url.split("?", 1)[1]
            return 200, {"Content-Type": "application/json"}, b"[]", None

        outcome = verify.verify_external_source(
            "https://data.example.gov/data", request_fn=_fn, resolver=_resolver(self.HOSTS),
            params={"key": key},
        )
        assert self._sent_elsewhere(seen, key, "data.example.gov") == []
        assert outcome["status"] == "refused"
        assert key not in unquote_plus(json.dumps(outcome))

    def test_a_redirect_elsewhere_that_carries_no_key_is_followed(self):
        seen: list[str] = []

        def _fn(method, url, headers=None):
            seen.append(url)
            if url.startswith("https://data.example.gov/"):
                return 302, {}, b"", "https://cdn.example.net/blob.json?sig=signed-0123"
            return 200, {"Content-Type": "application/json"}, b"[]", None

        outcome = verify.verify_external_source(
            "https://data.example.gov/data", request_fn=_fn, resolver=_resolver(self.HOSTS),
            params={"key": self.KEY},
        )
        assert outcome["status"] == "verified"
        assert seen == [f"https://data.example.gov/data?key={self.KEY}", "https://cdn.example.net/blob.json?sig=signed-0123"]

    def test_a_redirect_on_the_keys_own_host_keeps_the_key(self):
        seen: list[str] = []

        def _fn(method, url, headers=None):
            seen.append(url)
            if url.startswith("https://data.example.gov/data?"):
                return 301, {}, b"", "/data/?" + url.split("?", 1)[1]
            return 200, {"Content-Type": "application/json"}, b"[]", None

        outcome = verify.verify_external_source(
            "https://data.example.gov/data", request_fn=_fn, resolver=_resolver(self.HOSTS),
            params={"key": self.KEY},
        )
        assert outcome["status"] == "verified"
        assert seen == [f"https://data.example.gov/data?key={self.KEY}", f"https://data.example.gov/data/?key={self.KEY}"]

    def test_a_recognised_source_gets_the_key_only_on_its_own_host(self):
        seen: list[str] = []

        def _fn(method, url, headers=None):
            seen.append(url)
            body = {"name": "Chicago Heat Deaths 2024", "columns": []} if "/api/views/" in url else []
            return 200, {"Content-Type": "application/json"}, json.dumps(body).encode(), None

        outcome = verify.verify_external_source(
            "https://data.cityofchicago.org/resource/abcd-1234.json", request_fn=_fn,
            resolver=_resolver({"data.cityofchicago.org": ["93.184.216.34"]}), params={"key": self.KEY},
        )
        assert outcome["status"] == "verified" and outcome["provider"] == "socrata"
        keyed = [dialed(url) for url in seen if self.KEY in url]
        assert keyed and all(to == ("https", "data.cityofchicago.org", 443) for to in keyed), keyed


class TestSocrataRefinement:
    def test_socrata_urls_dispatch_to_the_refinement(self):
        # The exact hallucination shape from session 89ae8123: a Socrata
        # resource URL whose 4x4 id must actually exist.
        responses = _request({
            "/api/views/abcd-1234.json": (200, {
                "name": "Chicago Heat Deaths 2024",
                "columns": [{"fieldName": "week"}, {"fieldName": "deaths"}],
            }),
        })
        outcome = verify.verify_external_source(
            "https://data.cityofchicago.org/resource/abcd-1234.json",
            request_fn=responses,
            resolver=_resolver({"data.cityofchicago.org": ["93.184.216.34"]}),
        )
        assert outcome["status"] == "verified"
        assert outcome["provider"] == "socrata"
        assert outcome["datasetId"] == "abcd-1234"
        assert outcome["datasetName"] == "Chicago Heat Deaths 2024"
        assert outcome["columns"] == ["week", "deaths"]

    def test_a_hallucinated_socrata_id_is_an_error_answer_by_name(self):
        # Its view document answers 404: an error answer, named as one.
        outcome = verify.verify_external_source(
            "https://data.cityofchicago.org/resource/fake-0000.json",
            request_fn=_request({}),
            resolver=_resolver({"data.cityofchicago.org": ["93.184.216.34"]}),
        )
        assert outcome["status"] == "http-error" and outcome["httpStatus"] == 404
        assert outcome["provider"] == "socrata"
        assert outcome["datasetId"] == "fake-0000"


class TestAProbePastItsDeadline:
    """A probe whose answer outlasts its request's deadline got no answer in
    time: it reads unreachable, as a probe that got no answer does, and a
    pick of it alone waits for other candidates. The egress session's
    request is stood in for, answering from a public peer."""

    def test_it_reads_unreachable_and_its_lone_pick_waits(self, monkeypatch):
        import time

        from utk_curio.backend.app.agents.application import dataset_resolution
        from utk_curio.backend.app.agents.infrastructure import egress
        from utk_curio.backend.tests._support.peers import connected_to

        class _Answer:
            status_code = 200
            headers = {"Content-Type": "application/json"}

            def __init__(self):
                self.raw = connected_to(body=b"{}")

            def close(self):
                pass

        def _slow(method, url, **kwargs):
            time.sleep(1.0)
            return _Answer()

        monkeypatch.setattr(egress, "DEADLINE_S", 0.5)
        monkeypatch.setattr(egress, "_session_request", _slow)
        outcome = verify.verify_external_source(
            "https://data.example.org/data.json", resolver=_resolver({"data.example.org": ["93.184.216.34"]}),
        )
        assert outcome["status"] == verify.UNREACHABLE, outcome
        assert "deadline" in outcome["detail"], outcome
        pick = {"lane": "external", "verification": outcome}
        assert dataset_resolution.selection_status([pick]) == "candidates-pending"

    def test_its_words_say_no_answer_came_in_time_and_never_that_it_was_refused(self, monkeypatch):
        """The probe's detail, and the row's access that reads it, say the
        deadline passed, as an unreachable probe's words do: no policy
        refused it."""
        import time

        from utk_curio.backend.app.agents.infrastructure import egress
        from utk_curio.backend.tests._support.peers import connected_to

        class _Answer:
            status_code = 200
            headers = {"Content-Type": "application/json"}

            def __init__(self):
                self.raw = connected_to(body=b"{}")

            def close(self):
                pass

        def _slow(method, url, **kwargs):
            time.sleep(1.0)
            return _Answer()

        monkeypatch.setattr(egress, "DEADLINE_S", 0.5)
        monkeypatch.setattr(egress, "_session_request", _slow)
        outcome = verify.verify_external_source(
            "https://data.example.org/data.json", resolver=_resolver({"data.example.org": ["93.184.216.34"]}),
        )
        why = verify.classify_access(outcome, "https://data.example.org/data.json")["why"]
        assert outcome["status"] == verify.UNREACHABLE, outcome
        assert "deadline" in outcome["detail"] and "refused" not in outcome["detail"], outcome
        assert "deadline" in why and "refused" not in why, why


class TestARefusedLinkGivesTheHostAndTheReason:
    """A link whose host resolves to an address the address check refuses
    reads refused. Its outcome, whose detail the candidates card shows and
    the grounding note quotes, gives the host and the policy's reason; the
    server's log has the address."""

    HOST = "probe-refused.example"
    ADDRESS = "10.213.17.43"

    def test_its_detail_gives_the_host_and_the_reason_and_the_log_has_the_address(self, caplog):
        caplog.set_level(logging.WARNING, logger="utk_curio.backend.app.common.egress_policy")

        outcome = verify.verify_external_source(
            f"https://{self.HOST}/data.json", resolver=_resolver({self.HOST: [self.ADDRESS]}),
        )

        assert self.ADDRESS not in json.dumps(outcome), outcome
        assert outcome["status"] == "refused", outcome
        assert f"host '{self.HOST}' resolves to a non-public address" in outcome["detail"], outcome
        assert any(
            self.HOST in record.getMessage() and self.ADDRESS in record.getMessage() for record in caplog.records
        ), [record.getMessage() for record in caplog.records]
