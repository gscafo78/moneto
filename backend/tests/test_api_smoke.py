"""Smoke test API via TestClient (nessun DB: nessun endpoint testato tocca il DB)."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client():
    # Senza context manager TestClient non esegue il lifespan (niente scheduler/DB)
    return TestClient(app)


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


class TestEnableBankingWiring:
    """L'integrazione Enable Banking è per utente: le rotte esistono tutte e
    i dati richiedono auth (il callback pubblico è testato in
    test_enablebanking_per_user.py)."""

    def test_routes_registered(self, client):
        paths = {getattr(r, "path", "") for r in app.routes}
        for expected in (
            "/api/v1/enablebanking/settings",
            "/api/v1/enablebanking/aspsps",
            "/api/v1/enablebanking/connect",
            "/api/v1/enablebanking/callback",
            "/api/v1/enablebanking/connections",
            "/api/v1/enablebanking/connections/{connection_id}/sync",
        ):
            assert expected in paths, expected


class TestAuthRateLimitWiring:
    def test_login_endpoint_exists_and_validates_body(self, client):
        # corpo vuoto → 422 di validazione (il DB non viene toccato)
        response = client.post("/api/v1/auth/login", json={})
        assert response.status_code == 422

    def test_logout_requires_auth(self, client):
        response = client.post("/api/v1/auth/logout")
        assert response.status_code == 401