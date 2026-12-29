"""Tests for the REST API endpoints.

These tests require the ``api`` extra (fastapi, uvicorn, pydantic).
They are skipped automatically if the dependencies are not installed.
"""

import pytest

try:
    from fastapi.testclient import TestClient

    from pbd_toolkit.api.app import create_app

    HAS_API_DEPS = True
except ImportError:
    HAS_API_DEPS = False

pytestmark = pytest.mark.skipif(
    not HAS_API_DEPS, reason="API dependencies not installed"
)


@pytest.fixture
def client(tmp_path):
    """Provide a FastAPI TestClient with a temporary analytics DB."""
    db_path = str(tmp_path / "test_api.db")
    app = create_app(analytics_db_path=db_path, allow_unauthenticated=True)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def seeded_client(tmp_path):
    """Provide a TestClient with pre-seeded analytics data."""
    from pbd_toolkit.analytics.store import AnalyticsStore
    from tests.test_analytics_queries import finding

    db_path = str(tmp_path / "test_api_seeded.db")
    store = AnalyticsStore(db_path=db_path)

    sid = store.create_session(scan_path="/data", config_summary={"engines": ["regex"]})
    store.complete_session(
        sid,
        total_files=5,
        files_processed=5,
        duration_sec=1.5,
        findings=[
            finding("/data/a.pdf", "REGEX_EMAIL", "MEDIUM", 0.9),
            finding("/data/b.docx", "REGEX_IBAN", "HIGH", 0.95),
        ],
        files_by_extension={".pdf": 3},
    )
    store.close()

    app = create_app(analytics_db_path=db_path, allow_unauthenticated=True)
    with TestClient(app) as c:
        yield {"client": c, "session_id": sid}


class TestHealthEndpoint:
    def test_health(self, client):
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"


class TestSystemEndpoints:
    def test_engines(self, client):
        resp = client.get("/api/v1/system/engines")
        assert resp.status_code == 200
        engines = resp.json()
        assert isinstance(engines, list)
        names = {e["name"] for e in engines}
        assert "regex" in names

    def test_profiles(self, client):
        resp = client.get("/api/v1/system/profiles")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)


class TestScanEndpoints:
    def test_list_scans_empty(self, client):
        resp = client.get("/api/v1/scans")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 0
        assert data["sessions"] == []

    def test_list_scans_with_data(self, seeded_client):
        resp = seeded_client["client"].get("/api/v1/scans")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1

    def test_get_scan_detail(self, seeded_client):
        sid = seeded_client["session_id"]
        resp = seeded_client["client"].get(f"/api/v1/scans/{sid}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["session_id"] == sid
        assert data["status"] == "completed"
        assert data["total_matches"] == 2

    def test_get_scan_not_found(self, client):
        resp = client.get("/api/v1/scans/00000000000000000000000000000000")
        assert resp.status_code == 404

    def test_get_scan_findings(self, seeded_client):
        sid = seeded_client["session_id"]
        resp = seeded_client["client"].get(f"/api/v1/scans/{sid}/findings")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2

    def test_json_findings_preserve_literal_fields(self, client, tmp_path):
        from tests.test_analytics_queries import finding

        store = client.app.state.analytics_store
        sid = store.create_session(scan_path=str(tmp_path), config_summary={})
        path = str(tmp_path / "=1+1")
        match = finding(path, "+label", engine="@engine")
        store.complete_session(sid, findings=[match])
        response = client.get(f"/api/v1/scans/{sid}/findings")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/json")
        (row,) = response.json()["findings"]
        assert row["file_path"] == path
        assert row["pii_type"] == "+label"
        assert row["engine"] == "@engine"
        assert match.text not in response.text

    def test_get_scan_findings_with_filter(self, seeded_client):
        sid = seeded_client["session_id"]
        resp = seeded_client["client"].get(
            f"/api/v1/scans/{sid}/findings?severity=HIGH"
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1

    def test_delete_scan(self, seeded_client):
        sid = seeded_client["session_id"]
        resp = seeded_client["client"].delete(f"/api/v1/scans/{sid}")
        assert resp.status_code == 204
        # Verify it's gone
        resp = seeded_client["client"].get(f"/api/v1/scans/{sid}")
        assert resp.status_code == 404

    def test_delete_scan_not_found(self, client):
        resp = client.delete("/api/v1/scans/00000000000000000000000000000000")
        assert resp.status_code == 404


class TestAnalyticsEndpoints:
    def test_dashboard(self, seeded_client):
        resp = seeded_client["client"].get("/api/v1/analytics/dashboard")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_sessions"] == 1
        assert data["total_findings"] == 2

    def test_trends(self, seeded_client):
        resp = seeded_client["client"].get("/api/v1/analytics/trends")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_types(self, seeded_client):
        resp = seeded_client["client"].get("/api/v1/analytics/types")
        assert resp.status_code == 200
        types = resp.json()
        assert len(types) == 2  # REGEX_EMAIL and REGEX_IBAN

    def test_severity(self, seeded_client):
        resp = seeded_client["client"].get("/api/v1/analytics/severity")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_engines_analytics(self, seeded_client):
        resp = seeded_client["client"].get("/api/v1/analytics/engines")
        assert resp.status_code == 200

    def test_file_types(self, seeded_client):
        resp = seeded_client["client"].get("/api/v1/analytics/file-types")
        assert resp.status_code == 200

    def test_dimensions(self, seeded_client):
        resp = seeded_client["client"].get("/api/v1/analytics/dimensions")
        assert resp.status_code == 200
        dims = resp.json()
        dim_names = {d["dimension"] for d in dims}
        assert "contact_information" in dim_names  # REGEX_EMAIL

    def test_top_files(self, seeded_client):
        resp = seeded_client["client"].get("/api/v1/analytics/top-files")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)


# ---------------------------------------------------------------------------
# Security tests
# ---------------------------------------------------------------------------


class TestPathTraversal:
    """Verify that scan paths outside allowed roots are rejected."""

    def test_path_outside_root_is_rejected(self, tmp_path):
        db_path = str(tmp_path / "pt.db")
        allowed = str(tmp_path / "safe")
        (tmp_path / "safe").mkdir()
        app = create_app(
            analytics_db_path=db_path,
            allowed_scan_roots=[allowed],
            allow_unauthenticated=True,
        )
        with TestClient(app) as c:
            resp = c.post("/api/v1/scans", json={"path": "/etc"})
            assert resp.status_code == 400
            assert (
                "outside" in resp.json()["detail"].lower()
                or "not a directory" in resp.json()["detail"].lower()
            )

    def test_dotdot_traversal_is_rejected(self, tmp_path):
        db_path = str(tmp_path / "pt2.db")
        safe = tmp_path / "safe"
        safe.mkdir()
        app = create_app(
            analytics_db_path=db_path,
            allowed_scan_roots=[str(safe)],
            allow_unauthenticated=True,
        )
        with TestClient(app) as c:
            resp = c.post("/api/v1/scans", json={"path": str(safe / ".." / "..")})
            assert resp.status_code == 400

    def test_allowed_path_is_accepted(self, tmp_path):
        """A path inside allowed roots should not get a 400."""
        db_path = str(tmp_path / "pt3.db")
        safe = tmp_path / "safe"
        safe.mkdir()
        app = create_app(
            analytics_db_path=db_path,
            allowed_scan_roots=[str(safe)],
            allow_unauthenticated=True,
        )
        with TestClient(app) as c:
            resp = c.post("/api/v1/scans", json={"path": str(safe)})
            # 202 means the scan was accepted (it may fail later, but path validation passed)
            assert resp.status_code == 202


class TestScanProfiles:
    """``profile`` in the scan request is validated against pbd_toolkit.core.profiles."""

    @pytest.fixture
    def scan_client(self, tmp_path):
        safe = tmp_path / "safe"
        safe.mkdir()
        app = create_app(
            analytics_db_path=str(tmp_path / "profiles.db"),
            allowed_scan_roots=[str(safe)],
            allow_unauthenticated=True,
        )
        with TestClient(app) as c:
            yield c, safe

    def test_unknown_profile_is_rejected(self, scan_client):
        c, safe = scan_client
        resp = c.post(
            "/api/v1/scans", json={"path": str(safe), "profile": "no-such-profile"}
        )
        assert resp.status_code == 400
        assert "profile" in resp.json()["detail"].lower()

    def test_known_profile_is_accepted(self, scan_client):
        c, safe = scan_client
        resp = c.post("/api/v1/scans", json={"path": str(safe), "profile": "quick"})
        assert resp.status_code == 202

    def test_profiles_endpoint_lists_every_core_profile_with_description(self, client):
        from pbd_toolkit.core.profiles import PROFILES

        resp = client.get("/api/v1/system/profiles")
        assert resp.status_code == 200
        listed = {p["name"]: p["description"] for p in resp.json()}
        assert set(listed) == set(PROFILES)
        assert all(listed.values()), "every profile should carry a description"


class TestAPIKeyAuth:
    """Verify Bearer token authentication middleware."""

    @pytest.fixture
    def auth_client(self, tmp_path):
        db_path = str(tmp_path / "auth.db")
        app = create_app(analytics_db_path=db_path, api_key="test-secret-key")
        with TestClient(app) as c:
            yield c

    def test_missing_key_returns_401(self, auth_client):
        resp = auth_client.get("/api/v1/scans")
        assert resp.status_code == 401

    def test_wrong_key_returns_403(self, auth_client):
        resp = auth_client.get(
            "/api/v1/scans", headers={"Authorization": "Bearer wrong-key"}
        )
        assert resp.status_code == 403

    def test_correct_key_succeeds(self, auth_client):
        resp = auth_client.get(
            "/api/v1/scans", headers={"Authorization": "Bearer test-secret-key"}
        )
        assert resp.status_code == 200

    def test_health_without_auth(self, auth_client):
        resp = auth_client.get("/api/v1/health")
        assert resp.status_code == 200


class TestCORS:
    """Verify CORS configuration uses safe defaults."""

    def test_default_origins_not_wildcard(self, tmp_path):
        db_path = str(tmp_path / "cors.db")
        app = create_app(analytics_db_path=db_path, allow_unauthenticated=True)
        # Check that CORS middleware is configured with non-wildcard origins
        from starlette.middleware.cors import CORSMiddleware as _CM

        for mw in app.user_middleware:
            if mw.cls is _CM:
                assert "*" not in mw.kwargs.get("allow_origins", [])
                break

    def test_wildcard_disables_credentials(self, tmp_path):
        db_path = str(tmp_path / "cors2.db")
        app = create_app(
            analytics_db_path=db_path, cors_origins=["*"], allow_unauthenticated=True
        )
        from starlette.middleware.cors import CORSMiddleware as _CM

        for mw in app.user_middleware:
            if mw.cls is _CM:
                assert mw.kwargs.get("allow_credentials") is False
                break


class TestGroupByValidation:
    """Verify that invalid group_by values are rejected."""

    def test_invalid_group_by_returns_422(self, seeded_client):
        resp = seeded_client["client"].get("/api/v1/analytics/trends?group_by=invalid")
        assert resp.status_code == 422

    def test_valid_group_by_accepted(self, seeded_client):
        for val in ("day", "week", "month"):
            resp = seeded_client["client"].get(
                f"/api/v1/analytics/trends?group_by={val}"
            )
            assert resp.status_code == 200


class TestSessionIdValidation:
    """Verify that malformed session IDs are rejected."""

    def test_invalid_session_id_returns_400(self, client):
        resp = client.get("/api/v1/scans/not-a-valid-hex-id")
        assert resp.status_code == 400

    def test_sql_injection_session_id_returns_400(self, client):
        resp = client.get("/api/v1/scans/1' OR '1'='1")
        assert resp.status_code == 400

    def test_invalid_session_id_on_findings(self, client):
        resp = client.get("/api/v1/scans/not-a-hex-id/findings")
        assert resp.status_code == 400

    def test_invalid_analytics_session_id(self, client):
        resp = client.get("/api/v1/analytics/types?session_id=invalid")
        assert resp.status_code == 400


class TestRateLimiting:
    """Verify rate limiting middleware."""

    def test_scan_rate_limit(self, tmp_path):
        db_path = str(tmp_path / "rl.db")
        safe = tmp_path / "scandir"
        safe.mkdir()
        app = create_app(
            analytics_db_path=db_path,
            allowed_scan_roots=[str(safe)],
            scan_rate_limit=2,
            allow_unauthenticated=True,
        )
        with TestClient(app) as c:
            # First two requests should succeed (202)
            for _ in range(2):
                resp = c.post("/api/v1/scans", json={"path": str(safe)})
                assert resp.status_code == 202
            # Third should be rate limited
            resp = c.post("/api/v1/scans", json={"path": str(safe)})
            assert resp.status_code == 429
            assert "Retry-After" in resp.headers

    def test_idle_buckets_are_evicted(self, monkeypatch):
        from pbd_toolkit.api.middleware import RateLimitMiddleware

        clock = [1000.0]
        monkeypatch.setattr(
            "pbd_toolkit.api.middleware.time.monotonic", lambda: clock[0]
        )

        mw = RateLimitMiddleware(app=None, eviction_ttl=100.0, sweep_interval=0.0)
        mw._touch("1.2.3.4")
        mw._is_rate_limited(mw._general_counts, "1.2.3.4", 60)
        assert "1.2.3.4" in mw._last_seen
        assert "1.2.3.4" in mw._general_counts

        # Advance the clock well past eviction_ttl and trigger a sweep for a
        # different client; the idle bucket for 1.2.3.4 should be dropped.
        clock[0] += 200.0
        mw._touch("5.6.7.8")
        mw._evict_idle_buckets()

        assert "1.2.3.4" not in mw._last_seen
        assert "1.2.3.4" not in mw._general_counts


class TestSecureByDefault:
    """Verify the API refuses to start unauthenticated unless opted out."""

    def test_no_key_no_optout_raises(self, tmp_path, monkeypatch):
        from pbd_toolkit.api.app import UnauthenticatedAPIError

        monkeypatch.delenv("PBD_API_KEY", raising=False)
        monkeypatch.delenv("PBD_ALLOW_UNAUTHENTICATED", raising=False)
        db_path = str(tmp_path / "secure.db")
        with pytest.raises(UnauthenticatedAPIError):
            create_app(analytics_db_path=db_path)

    def test_no_key_with_explicit_optout_succeeds(self, tmp_path, monkeypatch):
        monkeypatch.delenv("PBD_API_KEY", raising=False)
        monkeypatch.delenv("PBD_ALLOW_UNAUTHENTICATED", raising=False)
        db_path = str(tmp_path / "secure2.db")
        app = create_app(analytics_db_path=db_path, allow_unauthenticated=True)
        with TestClient(app) as c:
            resp = c.get("/api/v1/health")
            assert resp.status_code == 200

    def test_no_key_with_env_optout_succeeds(self, tmp_path, monkeypatch):
        monkeypatch.delenv("PBD_API_KEY", raising=False)
        monkeypatch.setenv("PBD_ALLOW_UNAUTHENTICATED", "1")
        db_path = str(tmp_path / "secure3.db")
        app = create_app(analytics_db_path=db_path)
        with TestClient(app) as c:
            resp = c.get("/api/v1/health")
            assert resp.status_code == 200

    def test_api_key_alone_is_sufficient(self, tmp_path, monkeypatch):
        monkeypatch.delenv("PBD_ALLOW_UNAUTHENTICATED", raising=False)
        db_path = str(tmp_path / "secure4.db")
        # Should not raise even though allow_unauthenticated is False.
        app = create_app(analytics_db_path=db_path, api_key="test-key")
        with TestClient(app) as c:
            resp = c.get("/api/v1/health")
            assert resp.status_code == 200


class TestScanWorkers:
    """Verify the scan worker-thread count is configurable."""

    def test_default_worker_count(self, tmp_path):
        db_path = str(tmp_path / "workers.db")
        app = create_app(analytics_db_path=db_path, allow_unauthenticated=True)
        scanner_service = app.state.scanner_service
        assert scanner_service._executor._max_workers == 2

    def test_custom_worker_count(self, tmp_path):
        db_path = str(tmp_path / "workers2.db")
        app = create_app(
            analytics_db_path=db_path, allow_unauthenticated=True, scan_workers=5
        )
        scanner_service = app.state.scanner_service
        assert scanner_service._executor._max_workers == 5

    def test_worker_count_from_env(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PBD_SCAN_WORKERS", "7")
        db_path = str(tmp_path / "workers3.db")
        app = create_app(analytics_db_path=db_path, allow_unauthenticated=True)
        scanner_service = app.state.scanner_service
        assert scanner_service._executor._max_workers == 7


class TestDocsRequireAuth:
    """OpenAPI schema and interactive docs are not public on an authenticated API."""

    @pytest.fixture
    def auth_client(self, tmp_path):
        app = create_app(
            analytics_db_path=str(tmp_path / "docs.db"), api_key="test-secret-key"
        )
        with TestClient(app) as c:
            yield c

    @pytest.mark.parametrize("path", ["/docs", "/openapi.json", "/redoc"])
    def test_docs_paths_need_a_key(self, auth_client, path):
        assert auth_client.get(path).status_code == 401
        resp = auth_client.get(
            path, headers={"Authorization": "Bearer test-secret-key"}
        )
        assert resp.status_code == 200


class TestErrorDetailLeakage:
    def test_outside_root_error_does_not_list_allowed_roots(self, tmp_path):
        safe = tmp_path / "safe"
        safe.mkdir()
        app = create_app(
            analytics_db_path=str(tmp_path / "leak.db"),
            allowed_scan_roots=[str(safe)],
            allow_unauthenticated=True,
        )
        with TestClient(app) as c:
            resp = c.post("/api/v1/scans", json={"path": str(tmp_path)})
        assert resp.status_code == 400
        assert str(safe) not in resp.json()["detail"]
        assert "Allowed roots" not in resp.json()["detail"]

    def test_internal_errors_are_not_echoed_to_clients(self, tmp_path):
        safe = tmp_path / "safe"
        safe.mkdir()
        app = create_app(
            analytics_db_path=str(tmp_path / "leak2.db"),
            allowed_scan_roots=[str(safe)],
            allow_unauthenticated=True,
        )

        def boom(*_args, **_kwargs):
            raise RuntimeError("secret internal state /srv/data")

        with TestClient(app) as c:
            app.state.scanner_service.start_scan = boom
            resp = c.post("/api/v1/scans", json={"path": str(safe)})
        assert resp.status_code == 500
        assert resp.json()["detail"] == "Failed to start scan"


class TestTrustedProxyRateLimit:
    def _app(self, tmp_path, name, trust):
        safe = tmp_path / "safe"
        safe.mkdir(exist_ok=True)
        return (
            create_app(
                analytics_db_path=str(tmp_path / f"{name}.db"),
                allowed_scan_roots=[str(safe)],
                scan_rate_limit=1,
                allow_unauthenticated=True,
                trust_proxy_headers=trust,
            ),
            safe,
        )

    def test_forwarded_for_is_ignored_by_default(self, tmp_path):
        app, safe = self._app(tmp_path, "rl_default", trust=False)
        with TestClient(app) as c:
            first = c.post(
                "/api/v1/scans",
                json={"path": str(safe)},
                headers={"X-Forwarded-For": "10.0.0.1"},
            )
            second = c.post(
                "/api/v1/scans",
                json={"path": str(safe)},
                headers={"X-Forwarded-For": "10.0.0.2"},
            )
        assert first.status_code == 202
        assert second.status_code == 429

    def test_forwarded_for_separates_clients_when_trusted(self, tmp_path):
        app, safe = self._app(tmp_path, "rl_trusted", trust=True)
        with TestClient(app) as c:
            first = c.post(
                "/api/v1/scans",
                json={"path": str(safe)},
                headers={"X-Forwarded-For": "10.0.0.1, 192.168.0.1"},
            )
            second = c.post(
                "/api/v1/scans",
                json={"path": str(safe)},
                headers={"X-Forwarded-For": "10.0.0.2"},
            )
            third = c.post(
                "/api/v1/scans",
                json={"path": str(safe)},
                headers={"X-Forwarded-For": "10.0.0.1"},
            )
        assert (first.status_code, second.status_code, third.status_code) == (
            202,
            202,
            429,
        )

    def test_env_var_enables_trusted_proxy(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PBD_TRUST_PROXY_HEADERS", "1")
        app, _ = self._app(tmp_path, "rl_env", trust=None)
        from pbd_toolkit.api.middleware import RateLimitMiddleware

        stack = [m for m in app.user_middleware if m.cls is RateLimitMiddleware]
        assert stack and stack[0].kwargs["trust_proxy_headers"] is True
