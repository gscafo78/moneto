"""Test di token, cifratura segreti e rate limiting (nessun DB)."""
import pytest
from fastapi import HTTPException

from app.core.crypto import decrypt_secret, encrypt_secret, is_encrypted
from app.core.ratelimit import check_rate_limit
from app.core.security import (
    create_access_token,
    create_mfa_session_token,
    create_refresh_token,
    verify_access_token,
)


class TestTokens:
    def test_access_token_carries_token_version(self):
        token = create_access_token("user-1", token_version=3)
        user_id, tv = verify_access_token(token)
        assert user_id == "user-1"
        assert tv == 3

    def test_access_token_defaults_token_version_1(self):
        token = create_access_token("user-1")
        _, tv = verify_access_token(token)
        assert tv == 1

    def test_refresh_token_carries_token_version(self):
        from app.core.security import decode_token
        payload = decode_token(create_refresh_token("user-1", token_version=7))
        assert payload["type"] == "refresh"
        assert payload["tv"] == 7

    def test_mfa_token_is_not_an_access_token(self):
        token = create_mfa_session_token("user-1")
        with pytest.raises(HTTPException) as exc:
            verify_access_token(token)
        assert exc.value.status_code == 401

    def test_invalid_token_rejected(self):
        with pytest.raises(HTTPException):
            verify_access_token("not-a-jwt")


class TestCrypto:
    def test_roundtrip(self):
        secret = "JBSWY3DPEHPK3PXP"
        encrypted = encrypt_secret(secret)
        assert encrypted != secret
        assert is_encrypted(encrypted)
        assert decrypt_secret(encrypted) == secret

    def test_legacy_plaintext_passes_through(self):
        legacy = "LEGACYPLAINTEXTSECRET"
        assert is_encrypted(legacy) is False
        assert decrypt_secret(legacy) == legacy


class TestRateLimit:
    def test_allows_up_to_limit_then_blocks(self):
        key = "test-limit-1"
        check_rate_limit(key, 2, 60)
        check_rate_limit(key, 2, 60)
        with pytest.raises(HTTPException) as exc:
            check_rate_limit(key, 2, 60)
        assert exc.value.status_code == 429

    def test_separate_keys_are_independent(self):
        check_rate_limit("test-limit-a", 1, 60)
        # chiave diversa: non bloccata dalla precedente
        check_rate_limit("test-limit-b", 1, 60)
        with pytest.raises(HTTPException):
            check_rate_limit("test-limit-a", 1, 60)