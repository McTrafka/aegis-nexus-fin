from fastapi.testclient import TestClient

from aegis_nexus.main import app


client = TestClient(app, base_url="https://testserver")


def test_security_headers_are_present_on_success_and_problem_responses() -> None:
    for response in (
        client.get("/api/v1/version"),
        client.get("/api/v1/auth/me"),
    ):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["content-security-policy"].startswith("default-src 'self'")
        assert response.headers["permissions-policy"] == (
            "camera=(), microphone=(), geolocation=()"
        )
        assert response.headers["x-correlation-id"]


def test_untrusted_oversized_correlation_id_is_replaced() -> None:
    response = client.get(
        "/api/v1/version",
        headers={"X-Correlation-ID": "x" * 129},
    )
    assert response.status_code == 200
    assert response.headers["x-correlation-id"] != "x" * 129
    assert len(response.headers["x-correlation-id"]) == 36


def test_openapi_matches_release_version_and_contract_paths() -> None:
    document = app.openapi()
    assert document["info"]["version"] == "0.23.0-working"
    for path in (
        "/api/v1/models",
        "/api/v1/scenarios",
        "/api/v1/parameter-sets",
        "/api/v1/control-sets",
        "/api/v1/simulation-runs",
        "/api/v1/ml/models/{model_id}/predictions",
        "/api/v1/risks",
        "/api/v1/risk-dashboard",
    ):
        assert path in document["paths"]
