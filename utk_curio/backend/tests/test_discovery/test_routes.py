"""The Discovery Catalog's HTTP surface.

None of these routes makes an outbound request - the roster is served from
disk. That is deliberate and worth asserting: it means the catalog renders,
and a source can be inspected, on a deployment with no egress at all.
"""

from __future__ import annotations

import pytest

from utk_curio.backend.tests.test_discovery.conftest import (
    TINY_PNG,
    a_manifest,
    write_source,
)


@pytest.fixture()
def auth(user_and_token):
    _user, token = user_and_token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def seeded(discovery_dir):
    write_source(discovery_dir, "source.a.portal@1", a_manifest(
        id="source.a.portal", name="Alpha Portal", icon="icon.png",
        provider={"type": "socrata", "baseUrl": "https://alpha.example"},
        auth={"mode": "optional-token", "secretId": "socrata.app-token",
              "headerName": "X-App-Token", "helpUrl": "https://help.example"}),
        icon=TINY_PNG)
    write_source(discovery_dir, "source.b.plain@1", a_manifest(
        id="source.b.plain", name="Beta Plain"))
    return discovery_dir


class TestAuthIsRequired:
    @pytest.mark.parametrize(
        "path",
        [
            "/api/discovery/catalog",
            "/api/discovery/sources/source.a.portal@1",
            "/api/discovery/sources/source.a.portal@1/icon",
        ],
    )
    def test_without_a_token(self, client, seeded, path):
        assert client.get(path).status_code == 401


class TestCatalogRoute:
    def test_it_lists_sources_and_facets(self, client, auth, seeded):
        res = client.get("/api/discovery/catalog", headers=auth)
        assert res.status_code == 200
        body = res.get_json()
        assert [s["sourceId"] for s in body["sources"]] == ["source.a.portal", "source.b.plain"]
        assert body["facets"]["provider"] == {"ckan": 1, "socrata": 1}

    def test_query_parameters_filter(self, client, auth, seeded):
        res = client.get("/api/discovery/catalog?provider=ckan", headers=auth)
        assert [s["sourceId"] for s in res.get_json()["sources"]] == ["source.b.plain"]
        res = client.get("/api/discovery/catalog?q=alpha", headers=auth)
        assert [s["sourceId"] for s in res.get_json()["sources"]] == ["source.a.portal"]

    def test_an_icon_url_is_served_only_when_there_is_a_file(self, client, auth, seeded):
        rows = {s["sourceId"]: s for s in client.get("/api/discovery/catalog", headers=auth).get_json()["sources"]}
        assert rows["source.a.portal"]["iconUrl"].endswith("/sources/source.a.portal@1/icon")
        assert rows["source.b.plain"]["iconUrl"] is None

    def test_no_response_field_carries_a_credential(self, client, auth, seeded):
        auth_block = client.get("/api/discovery/catalog", headers=auth).get_json()["sources"][0]["auth"]
        assert auth_block == {
            "mode": "optional-token",
            "required": False,
            "usesToken": True,
            "secretId": "socrata.app-token",   # the SLOT name, not a value
            "present": False,
            "helpUrl": "https://help.example",
        }


class TestSourceRoute:
    def test_it_returns_one_source(self, client, auth, seeded):
        res = client.get("/api/discovery/sources/source.a.portal@1", headers=auth)
        assert res.status_code == 200
        assert res.get_json()["name"] == "Alpha Portal"

    def test_an_unknown_source_is_404(self, client, auth, seeded):
        assert client.get("/api/discovery/sources/source.no.such@1", headers=auth).status_code == 404

    @pytest.mark.parametrize("bad", ["..%2f..%2fetc", "source.a.portal", "nonsense"])
    def test_a_malformed_name_is_404_not_500(self, client, auth, seeded, bad):
        assert client.get(f"/api/discovery/sources/{bad}", headers=auth).status_code == 404


class TestIconRoute:
    def test_it_serves_the_png(self, client, auth, seeded):
        res = client.get("/api/discovery/sources/source.a.portal@1/icon", headers=auth)
        assert res.status_code == 200
        assert res.data.startswith(b"\x89PNG\r\n\x1a\n")

    def test_the_content_type_is_fixed_by_the_route_and_not_sniffable(self, client, auth, seeded):
        """Whatever the bytes are, the browser is told exactly one thing and
        told not to second-guess it."""
        res = client.get("/api/discovery/sources/source.a.portal@1/icon", headers=auth)
        assert res.mimetype == "image/png"
        assert res.headers["X-Content-Type-Options"] == "nosniff"
        assert res.headers["Content-Disposition"] == "inline"

    def test_it_carries_a_stable_etag(self, client, auth, seeded):
        first = client.get("/api/discovery/sources/source.a.portal@1/icon", headers=auth)
        second = client.get("/api/discovery/sources/source.a.portal@1/icon", headers=auth)
        assert first.headers["ETag"] and first.headers["ETag"] == second.headers["ETag"]

    def test_the_etag_changes_when_the_file_does(self, client, auth, seeded):
        before = client.get("/api/discovery/sources/source.a.portal@1/icon", headers=auth).headers["ETag"]
        (seeded / "source.a.portal@1" / "icon.png").write_bytes(TINY_PNG + b"\x00" * 16)
        after = client.get("/api/discovery/sources/source.a.portal@1/icon", headers=auth).headers["ETag"]
        assert before != after

    def test_a_source_with_no_icon_is_404(self, client, auth, seeded):
        """So the client renders the shared source glyph instead."""
        assert client.get("/api/discovery/sources/source.b.plain@1/icon", headers=auth).status_code == 404

    def test_a_named_but_missing_file_is_404_too(self, client, auth, discovery_dir):
        """A deleted icon costs a logo, not a page."""
        write_source(discovery_dir, "source.c.gone@1", a_manifest(id="source.c.gone", icon="icon.png"))
        assert client.get("/api/discovery/sources/source.c.gone@1/icon", headers=auth).status_code == 404

    def test_an_oversized_icon_is_refused(self, client, auth, discovery_dir):
        from utk_curio.backend.app.discovery.routes import MAX_ICON_BYTES

        write_source(discovery_dir, "source.d.big@1", a_manifest(id="source.d.big", icon="icon.png"),
                     icon=TINY_PNG + b"\x00" * MAX_ICON_BYTES)
        assert client.get("/api/discovery/sources/source.d.big@1/icon", headers=auth).status_code == 404

    def test_a_traversing_icon_value_never_reaches_the_filesystem(self, client, auth, discovery_dir, tmp_path):
        """The manifest validator refuses the path, so the source does not load
        at all - the icon route is the second line, not the first."""
        secret = tmp_path / "secret.png"
        secret.write_bytes(b"\x89PNG\r\n\x1a\nsecret")
        write_source(discovery_dir, "source.e.evil@1", a_manifest(
            id="source.e.evil", icon="../../secret.png"))
        assert client.get("/api/discovery/sources/source.e.evil@1", headers=auth).status_code == 404
        assert client.get("/api/discovery/sources/source.e.evil@1/icon", headers=auth).status_code == 404
        # And the source is invisible in the roster rather than half-broken.
        listed = client.get("/api/discovery/catalog", headers=auth).get_json()["sources"]
        assert "source.e.evil" not in [s["sourceId"] for s in listed]


class TestTheRosterNeedsNoNetwork:
    def test_listing_and_reading_make_no_outbound_request(self, client, auth, seeded):
        """Asserted rather than assumed. The socket guard would already fail
        the test if a request were made, so this documents the property and
        pins it against a future refactor that resolves something eagerly."""
        assert client.get("/api/discovery/catalog", headers=auth).status_code == 200
        assert client.get("/api/discovery/sources/source.a.portal@1", headers=auth).status_code == 200
        assert client.get("/api/discovery/sources/source.a.portal@1/icon", headers=auth).status_code == 200


class TestARefusedRequestIsA502WithTheHostAndThePolicysReason:
    """A live route whose request the address check refuses for an address
    its host resolves to answers 502 in words that give the host and the
    policy's reason. The server's log has the address."""

    def test_a_describe_whose_host_the_check_refuses_gives_the_host_and_the_reason(
        self, client, auth, discovery_dir, monkeypatch, caplog,
    ):
        """A portal's describe asks its host, which the stand-in lookup
        resolves to a private address: the real check refuses it."""
        import logging

        from utk_curio.backend.app.common import egress_policy
        from utk_curio.backend.app.discovery.infrastructure import transport

        host, address = "described-portal.example", "10.213.17.43"

        def _resolve(name):
            if name == host:
                return [address]
            raise OSError(f"no stand-in answer for {name}")

        write_source(discovery_dir, "source.test.described@1", a_manifest(
            id="source.test.described", name="Described Portal",
            provider={"type": "ckan", "baseUrl": f"https://{host}", "options": {}}))
        monkeypatch.delenv(transport.ENV_FIXTURES, raising=False)
        monkeypatch.setattr(egress_policy, "_default_resolver", _resolve)
        caplog.set_level(logging.WARNING, logger="utk_curio.backend.app.common.egress_policy")
        res = client.get("/api/discovery/sources/source.test.described@1/resources/pkg:res", headers=auth)
        assert res.status_code == 502, res.get_data(as_text=True)
        error = res.get_json()["error"]
        assert address not in error, error
        assert error.startswith("refused by the egress policy: "), error
        assert host in error and "non-public address" in error, error
        messages = [record.getMessage() for record in caplog.records]
        assert any(host in message and address in message for message in messages), messages
