"""Rate limiting in-memory (sliding window) per gli endpoint di autenticazione.

Adatto a un singolo host self-hosted: lo stato vive in ogni processo uvicorn,
quindi con più worker la soglia è di fatto per-worker. Sufficiente per
proteggersi da brute-force di base; per limiti distribuiti usare un reverse
proxy (nginx limit_req) o Redis.
"""
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

# key → timestamps delle chiamate dentro la finestra
_calls: dict[str, deque[float]] = defaultdict(deque)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check_rate_limit(key: str, max_calls: int, window_seconds: float) -> None:
    """Registra una chiamata per `key`; solleva 429 se la soglia è superata."""
    now = time.monotonic()
    bucket = _calls[key]
    while bucket and bucket[0] <= now - window_seconds:
        bucket.popleft()
    if len(bucket) >= max_calls:
        raise HTTPException(status_code=429, detail="Troppi tentativi. Riprova più tardi.")
    bucket.append(now)
    # pulizia delle chiavi vuote per non crescere all'infinito
    if len(_calls) > 10_000:
        for k in [k for k, v in _calls.items() if not v]:
            del _calls[k]


# Limiti predefiniti (chiamate / finestra)
LOGIN_LIMIT = (10, 15 * 60)
REGISTER_LIMIT = (5, 60 * 60)
FORGOT_PASSWORD_LIMIT = (5, 15 * 60)
RESET_PASSWORD_LIMIT = (10, 60 * 60)
MFA_VERIFY_LIMIT = (15, 5 * 60)
RESEND_LIMIT = (5, 15 * 60)