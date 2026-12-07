# Configuration

Development reads `.env` (from `.env.example`); production reads `.env.prod` (from `.env.prod.example`). Never commit either file.

| Variable | Default | Purpose |
|---|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | | database; compose builds `DATABASE_URL` from them |
| `SECRET_KEY` | insecure dev value | signs tokens. Set it: `openssl rand -hex 32` |
| `TOTP_ENCRYPTION_KEY` | derived from `SECRET_KEY` | encrypts MFA secrets and bank private keys. Set a fixed value in production: if the effective key changes, stored secrets become unreadable |
| `APP_ENV` | `development` | set to `production` by the production compose file |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | 30 | ×48 with "remember me" |
| `REFRESH_TOKEN_EXPIRE_DAYS` | 7 | |
| `REMEMBER_ME_EXPIRE_DAYS` | 30 | |
| `CORS_ORIGINS` | localhost | JSON list |
| `FRONTEND_URL` | `http://localhost:5173` | public URL, used in emails, invites and the bank callback |
| `ALLOW_REGISTRATION` | `false` | when false only the first user, or an invite, can register (also switchable by an administrator in the app) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TLS` | empty host | without a host, emails are only logged |
| `VITE_API_URL` | | development only |

## Enable Banking

Application ID and private key are entered by each user in the app, not here.

| Variable | Default | Purpose |
|---|---|---|
| `ENABLE_BANKING_REDIRECT_URL` | `FRONTEND_URL` + `/api/v1/enablebanking/callback` | must be whitelisted in each user's Enable Banking application |
| `ENABLE_BANKING_COUNTRY` | `IT` | bank list |
| `ENABLE_BANKING_CONSENT_DAYS` | 90 | shortened automatically if the bank allows less |
| `ENABLE_BANKING_SYNC_DAYS` | 90 | suggested start of the first import (the bank may return more) |
| `ENABLE_BANKING_AUTO_SYNC` | `false` | daily sync |

`APP_VERSION` is normally not set: the version comes from `backend/VERSION` (see [Versioning](VERSIONING.md)). Setting it overrides the file, so remove it from existing environment files.
