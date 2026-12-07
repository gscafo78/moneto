"""Client HTTP minimalista per l'API Enable Banking (https://enablebanking.com).

Le credenziali sono PER UTENTE: ogni utente registra la propria applicazione
sul Control Panel di Enable Banking e le inserisce in Impostazioni → Enable
Banking (tabella `enablebanking_user_settings`, chiave privata cifrata a
riposo). Il client viene costruito al volo con app ID e chiave dell'utente.

Autenticazione con JWT RS256 firmata con la chiave privata dell'applicazione.
Dipendenze già presenti nel progetto: httpx (HTTP), python-jose (JWT RS256) e
cryptography (validazione PEM, già richiesta da python-jose).
"""
import asyncio
import ipaddress
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from jose import JOSEError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import decrypt_secret, is_encrypted
from app.models.bank_connection import EnableBankingUserSettings

API_BASE_URL = "https://api.enablebanking.com"
JWT_TTL_SECONDS = 3600
MAX_RETRIES = 2          # tentativi aggiuntivi su 429/5xx/errore di rete
RETRY_BASE_DELAY = 1.0   # secondi (backoff esponenziale: 1s, 2s)
MAX_RETRY_DELAY = 30.0
MAX_PAGES = 200          # le pagine possono anche essere vuote (vedi FAQ)

# Codici di errore che richiedono una nuova autorizzazione
SESSION_OVER_CODES = {"EXPIRED_SESSION", "REVOKED_SESSION", "CLOSED_SESSION"}
RATE_LIMIT_CODE = "ASPSP_RATE_LIMIT_EXCEEDED"


class EnableBankingError(Exception):
    """Errore verso l'API o sulle credenziali Enable Banking dell'utente."""

    def __init__(self, message: str, status_code: int = 502, code: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code  # codice testuale di Enable Banking (campo `error`)


def validate_private_key(pem: str) -> None:
    """Verifica che il testo sia una chiave privata PEM caricabile.

    Solleva ValueError con un messaggio leggibile se non lo è.
    """
    if not pem or not pem.strip():
        raise ValueError("Chiave privata vuota")
    try:
        key = load_pem_private_key(pem.strip().encode("utf-8"), password=None)
    except (ValueError, TypeError, InvalidKey) as exc:
        raise ValueError(f"Chiave privata non valida: {exc}") from exc
    if not isinstance(key, RSAPrivateKey):
        raise ValueError("Chiave privata non valida: serve una chiave RSA")


def get_redirect_url() -> str:
    """URL pubblico del callback Enable Banking: override via env, altrimenti
    derivato da FRONTEND_URL (il proxy/vite inoltra /api al backend)."""
    if settings.ENABLE_BANKING_REDIRECT_URL:
        return settings.ENABLE_BANKING_REDIRECT_URL
    return f"{settings.FRONTEND_URL.rstrip('/')}/api/v1/enablebanking/callback"


async def get_user_eb_settings(db: AsyncSession, user_id) -> Optional[EnableBankingUserSettings]:
    result = await db.execute(
        select(EnableBankingUserSettings).where(EnableBankingUserSettings.user_id == user_id)
    )
    return result.scalar_one_or_none()


async def get_user_client(db: AsyncSession, user) -> tuple[EnableBankingUserSettings, "EnableBankingClient"]:
    """Carica le credenziali Enable Banking dell'utente e costruisce il client.

    Solleva EnableBankingError con status_code 404 (servizio non abilitato) o
    409 (credenziali mancanti/non valide) se l'utente non le ha configurate.
    """
    user_settings = await get_user_eb_settings(db, user.id)
    if user_settings is None or not user_settings.enabled:
        raise EnableBankingError("Enable Banking non abilitato per questo utente", status_code=404)
    if not user_settings.app_id or not user_settings.private_key_encrypted:
        raise EnableBankingError(
            "Credenziali Enable Banking mancanti: inserire app ID e chiave privata nelle impostazioni",
            status_code=409,
        )
    # decrypt_secret restituisce invariato ciò che non sa decifrare (serve ai
    # segreti TOTP legacy): qui significa chiave di cifratura cambiata
    if not is_encrypted(user_settings.private_key_encrypted):
        raise EnableBankingError(
            "Impossibile leggere la chiave privata salvata: reinserirla nelle impostazioni",
            status_code=409,
        )
    private_key = decrypt_secret(user_settings.private_key_encrypted)
    try:
        client = EnableBankingClient(app_id=user_settings.app_id, private_key=private_key)
    except ValueError as exc:
        raise EnableBankingError(str(exc), status_code=409) from exc
    return user_settings, client


class EnableBankingClient:
    def __init__(self, app_id: str, private_key: str) -> None:
        if not app_id:
            raise ValueError("app_id mancante")
        self._app_id = app_id
        self._private_key = private_key
        self._cached_token: Optional[str] = None
        self._cached_token_exp: float = 0.0
        # Valorizzati solo quando l'utente è presente (vedi use_psu_headers)
        self.psu_headers: dict[str, str] = {}

    def _auth_header(self) -> dict[str, str]:
        now = time.time()
        if self._cached_token is None or now >= self._cached_token_exp - 60:
            iat = int(now)
            try:
                token = jwt.encode(
                    {
                        "iss": "enablebanking.com",
                        "aud": "api.enablebanking.com",
                        "iat": iat,
                        "exp": iat + JWT_TTL_SECONDS,
                    },
                    self._private_key,
                    algorithm="RS256",
                    headers={"kid": self._app_id, "typ": "JWT"},
                )
            except (JOSEError, ValueError, TypeError) as exc:
                raise EnableBankingError(
                    "Chiave privata non utilizzabile: serve la chiave RSA dell'applicazione",
                    status_code=409,
                ) from exc
            self._cached_token = token
            self._cached_token_exp = iat + JWT_TTL_SECONDS
        return {"Authorization": f"Bearer {self._cached_token}"}

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        url = f"{API_BASE_URL}{path}"
        last_error: Optional[EnableBankingError] = None

        for attempt in range(MAX_RETRIES + 1):
            headers = self._auth_header()
            if path.startswith("/accounts/"):
                headers.update(self.psu_headers)
            try:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    response = await client.request(method, url, headers=headers, **kwargs)
            except httpx.HTTPError as exc:
                last_error = EnableBankingError(f"Errore di rete verso Enable Banking: {exc}")
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(RETRY_BASE_DELAY * (2 ** attempt))
                    continue
                raise last_error from exc

            # 429 (rate limit) e 5xx: retry con backoff esponenziale / Retry-After
            if response.status_code == 429 or response.status_code >= 500:
                last_error = _api_error(response)
                # Il limite giornaliero della banca non si supera ritentando
                if attempt < MAX_RETRIES and last_error.code != RATE_LIMIT_CODE:
                    delay = RETRY_BASE_DELAY * (2 ** attempt)
                    retry_after = response.headers.get("Retry-After")
                    if retry_after and retry_after.replace(".", "", 1).isdigit():
                        delay = min(float(retry_after), MAX_RETRY_DELAY)
                    await asyncio.sleep(min(delay, MAX_RETRY_DELAY))
                    continue
                raise last_error from None

            if response.status_code >= 400:
                raise _api_error(response)
            if not response.content:
                return {}
            return response.json()

        # Irraggiungibile: il ciclo solleva o ritorna sempre
        raise last_error or EnableBankingError("Richiesta Enable Banking non riuscita")

    # ── Banche (ASPSP) ──────────────────────────────────────────────────────

    async def get_aspsps(self, country: str) -> list[dict[str, Any]]:
        data = await self._request("GET", "/aspsps", params={"country": country})
        return data.get("aspsps", [])

    async def find_aspsp(self, country: str, name: str) -> Optional[dict[str, Any]]:
        """Dati della banca; None se non trovata o elenco non disponibile."""
        try:
            aspsps = await self.get_aspsps(country)
        except EnableBankingError:
            return None
        return next((a for a in aspsps if a.get("name") == name), None)

    async def use_psu_headers(self, country: str, name: str, available: dict[str, str]) -> None:
        """Segnala che l'utente è presente (la banca non applica i limiti degli
        accessi in background). Vanno inviati tutti gli header richiesti dalla
        banca oppure nessuno."""
        aspsp = await self.find_aspsp(country, name)
        if aspsp is None:
            return
        have = {key.lower() for key in available}
        if all(str(h).lower() in have for h in aspsp.get("required_psu_headers") or []):
            self.psu_headers = dict(available)

    # ── Autorizzazione utente (AIS) ─────────────────────────────────────────

    async def start_authorization(
        self,
        aspsp_name: str,
        aspsp_country: str,
        state: str,
        redirect_url: str,
        valid_until: datetime,
    ) -> str:
        body = {
            "access": {
                "valid_until": valid_until.isoformat(),
                "balances": True,
                "transactions": True,
            },
            "aspsp": {"name": aspsp_name, "country": aspsp_country},
            "state": state,
            "redirect_url": redirect_url,
            "psu_type": "personal",
        }
        data = await self._request("POST", "/auth", json=body)
        url = data.get("url")
        if not url:
            raise EnableBankingError("Risposta inattesa da Enable Banking (url mancante)")
        return url

    async def authorize_session(self, code: str) -> dict[str, Any]:
        return await self._request("POST", "/sessions", json={"code": code})

    async def get_session(self, session_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/sessions/{session_id}")

    async def delete_session(self, session_id: str) -> None:
        try:
            await self._request("DELETE", f"/sessions/{session_id}")
        except EnableBankingError:
            # La chiusura del consenso è best-effort: non blocchiamo il disconnect
            pass

    # ── Dati conti ──────────────────────────────────────────────────────────

    async def get_balances(self, account_uid: str) -> list[dict[str, Any]]:
        data = await self._request("GET", f"/accounts/{account_uid}/balances")
        return data.get("balances", [])

    async def get_transactions(
        self,
        account_uid: str,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        max_pages: int = MAX_PAGES,
        strategy: Optional[str] = None,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Scarica le transazioni paginando via continuation_key.

        Restituisce (transazioni, troncato): `troncato=True` se il limite di
        pagine è stato raggiunto con storico residuo (il chiamante deve
        segnalargelo invece di tacere la perdita).
        """
        transactions: list[dict[str, Any]] = []
        continuation_key: Optional[str] = None
        truncated = False
        for page in range(max_pages):
            params: dict[str, Any] = {}
            if date_from:
                params["date_from"] = date_from
            if date_to:
                params["date_to"] = date_to
            if strategy:
                params["strategy"] = strategy
            if continuation_key:
                params["continuation_key"] = continuation_key
            data = await self._request("GET", f"/accounts/{account_uid}/transactions", params=params)
            transactions.extend(data.get("transactions", []))
            continuation_key = data.get("continuation_key")
            if not continuation_key:
                return transactions, False
            truncated = page == max_pages - 1  # ultima pagina letta e ne resta un'altra
        return transactions, truncated


def _api_error(response: httpx.Response) -> EnableBankingError:
    """Errore dal corpo della risposta: {message, code, error, detail}."""
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        body = {}
    code = body.get("error") if isinstance(body.get("error"), str) else None
    if code == RATE_LIMIT_CODE:
        message = "Limite di accessi della banca raggiunto: riprova tra 6 ore"
    elif code in SESSION_OVER_CODES:
        message = "Consenso scaduto o revocato: premi «Ricollega»"
    else:
        text = body.get("message") or code or f"ha risposto {response.status_code}"
        message = f"Enable Banking: {text}"
    return EnableBankingError(message, status_code=502, code=code)


def psu_headers_from(ip: str, request_headers) -> dict[str, str]:
    """Header Psu-* dell'utente presente. Senza un IP pubblico non si invia
    nulla (la richiesta viene trattata come accesso in background)."""
    try:
        if not ipaddress.ip_address(ip).is_global:
            return {}
    except ValueError:
        return {}
    headers = {"Psu-Ip-Address": ip}
    for psu_name, source in (
        ("Psu-User-Agent", "user-agent"),
        ("Psu-Accept", "accept"),
        ("Psu-Accept-Encoding", "accept-encoding"),
        ("Psu-Accept-Language", "accept-language"),
        ("Psu-Referer", "referer"),
    ):
        value = request_headers.get(source)
        if value:
            headers[psu_name] = value
    return headers


def parse_access_valid_until(raw: Optional[str]) -> Optional[datetime]:
    """Interpreta access.valid_until (RFC3339) della sessione EB."""
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def now_utc() -> datetime:
    return datetime.now(timezone.utc)