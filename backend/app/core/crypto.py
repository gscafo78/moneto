"""Cifratura at-rest dei segreti (segreti TOTP MFA e chiavi private Enable
Banking degli utenti).

La chiave Fernet è derivata da TOTP_ENCRYPTION_KEY se impostata, altrimenti da
SECRET_KEY. I segreti legacy in chiaro (pre-cifratura) vengono letti così come
sono e migrati a cifratura alla prima verifica riuscita (lazy migration).
"""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


def _fernet() -> Fernet:
    raw = settings.TOTP_ENCRYPTION_KEY or settings.SECRET_KEY
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(stored: str) -> str:
    """Decifra un segreto; se non è un token Fernet valido lo restituisce
    invariato (segreto legacy in chiaro)."""
    try:
        return _fernet().decrypt(stored.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return stored


def is_encrypted(stored: str) -> bool:
    try:
        _fernet().decrypt(stored.encode("ascii"))
        return True
    except (InvalidToken, ValueError):
        return False