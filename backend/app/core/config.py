import os
from pathlib import Path
from pydantic_settings import BaseSettings
from typing import List

# Priorità: variabile d'ambiente APP_VERSION (impostata via docker-compose) →
# file backend/VERSION (incluso nell'immagine; copia di VERSION in root, allineata
# da scripts/release.sh) → fallback
_VERSION_FILE = Path(__file__).parents[2] / "VERSION"
APP_VERSION: str = (
    os.environ.get("APP_VERSION")
    or (_VERSION_FILE.read_text().strip() if _VERSION_FILE.exists() else None)
    or "0.0.0"
)


class Settings(BaseSettings):
    APP_ENV: str = "development"   # "production" in prod
    # Se False (default), la registrazione è aperta solo al primo utente.
    # Impostare ALLOW_REGISTRATION=true nel .env per ri-abilitarla.
    ALLOW_REGISTRATION: bool = False
    SECRET_KEY: str = "dev-secret-change-in-prod"
    ALGORITHM: str = "HS256"

    # Access token: breve durata, rinnovato dal refresh
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # Refresh token senza "Ricordami"
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Refresh token con "Ricordami" (configurabile via env REMEMBER_ME_EXPIRE_DAYS)
    REMEMBER_ME_EXPIRE_DAYS: int = 30

    DATABASE_URL: str = "postgresql+asyncpg://budget:budget_secret@db:5432/budgetdb"
    CORS_ORIGINS: List[str] = ["http://localhost:5173", "http://localhost:3000"]

    # URL del frontend, usato per costruire i link nelle email (verifica, reset, ecc.)
    FRONTEND_URL: str = "http://localhost:5173"

    # SMTP per invio email (se SMTP_HOST è vuoto, le email vengono solo loggate)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "Moneto <no-reply@moneto.app>"
    SMTP_TLS: bool = True

    # Chiave Fernet (base64, 32 byte) per cifrare a riposo i segreti degli
    # utenti (segreti TOTP MFA e chiavi private Enable Banking).
    # Vuota → derivata da SECRET_KEY (cambiando SECRET_KEY i segreti esistenti
    # smettono di essere leggibili: impostare una chiave fissa in prod)
    TOTP_ENCRYPTION_KEY: str = ""

    # ── Enable Banking (import conto bancario, per utente) ──────────────────
    # L'abilitazione e le credenziali (app ID + chiave privata) sono per utente:
    # si inseriscono in Impostazioni → Enable Banking e vengono cifrate a riposo
    # nel DB. Restano solo i parametri generali del servizio.
    # URL di callback autorizzato nella registrazione dell'app su enablebanking.com.
    # Vuoto → derivato da FRONTEND_URL + /api/v1/enablebanking/callback
    ENABLE_BANKING_REDIRECT_URL: str = ""
    # Paese predefinito per la ricerca delle banche (ISO 3166-1 alpha-2)
    ENABLE_BANKING_COUNTRY: str = "IT"
    # Durata del consenso AIS richiesto alla banca (giorni; max 180 per PSD2)
    ENABLE_BANKING_CONSENT_DAYS: int = 90
    # Profondità iniziale dello storico importato alla prima sincronizzazione (giorni)
    ENABLE_BANKING_SYNC_DAYS: int = 90
    # Se True, il backend sincronizza automaticamente tutte le connessioni attive
    # una volta al giorno (job scheduler poco prima della generazione ricorrenze)
    ENABLE_BANKING_AUTO_SYNC: bool = False

    class Config:
        env_file = ".env"


settings = Settings()
