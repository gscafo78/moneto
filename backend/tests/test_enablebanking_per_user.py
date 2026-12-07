"""Test Enable Banking per utente: validazione PEM, redirect URL, endpoints."""
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.core.config import settings as app_settings
from app.main import app
from app.services.enablebanking import get_redirect_url, validate_private_key


@pytest.fixture(scope="module")
def rsa_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()


class TestValidatePrivateKey:
    def test_valid_pem_passes(self, rsa_pem):
        validate_private_key(rsa_pem)  # non deve sollevare

    def test_garbage_rejected(self):
        with pytest.raises(ValueError):
            validate_private_key("not-a-key")

    def test_empty_rejected(self):
        with pytest.raises(ValueError):
            validate_private_key("")
        with pytest.raises(ValueError):
            validate_private_key("   ")

    def test_public_key_rejected(self, rsa_pem):
        key = serialization.load_pem_private_key(rsa_pem.encode(), password=None)
        public_pem = key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()
        with pytest.raises(ValueError):
            validate_private_key(public_pem)


class TestRedirectUrl:
    def test_derived_from_frontend_url(self, monkeypatch):
        monkeypatch.setattr(app_settings, "ENABLE_BANKING_REDIRECT_URL", "")
        monkeypatch.setattr(app_settings, "FRONTEND_URL", "https://budget.example.com")
        assert get_redirect_url() == "https://budget.example.com/api/v1/enablebanking/callback"

    def test_env_override_wins(self, monkeypatch):
        monkeypatch.setattr(app_settings, "ENABLE_BANKING_REDIRECT_URL", "https://api.example.com/cb")
        monkeypatch.setattr(app_settings, "FRONTEND_URL", "https://budget.example.com")
        assert get_redirect_url() == "https://api.example.com/cb"


class TestEnableBankingEndpointsAuth:
    """Tutti gli endpoint dati richiedono autenticazione; il callback della
    banca è l'unico pubblico (protetto dallo `state` monouso)."""

    @pytest.fixture()
    def client(self):
        return TestClient(app)

    def test_settings_require_auth(self, client):
        assert client.get("/api/v1/enablebanking/settings").status_code == 401
        assert client.put("/api/v1/enablebanking/settings", json={"enabled": True}).status_code == 401

    def test_connections_require_auth(self, client):
        assert client.get("/api/v1/enablebanking/connections").status_code == 401
        assert client.post("/api/v1/enablebanking/connections/x/sync").status_code == 401
        assert client.delete("/api/v1/enablebanking/connections/x").status_code == 401

    def test_connect_requires_auth(self, client):
        assert client.post("/api/v1/enablebanking/connect", json={"aspsp_name": "X"}).status_code == 401

    def test_callback_without_state_redirects_to_error(self, client):
        response = client.get("/api/v1/enablebanking/callback", follow_redirects=False)
        assert response.status_code == 307
        assert "banking=error" in response.headers["location"]

    def test_old_status_endpoint_removed(self, client):
        assert client.get("/api/v1/enablebanking/status").status_code == 404