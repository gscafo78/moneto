# Architecture

## Services

```
Browser ──> nginx ──┬── /            frontend (React SPA served by nginx)
                    └── /api, /health  backend (FastAPI) ──> PostgreSQL 16
                                          │
                                          └──> Enable Banking API (optional), SMTP (optional)
```

- **Production** (`docker-compose.prod.yml`): `nginx`, `frontend`, `backend` (4 uvicorn workers), `db`. nginx is published on port 6080 and is meant to sit behind an external reverse proxy that terminates TLS.
- **Development** (`docker-compose.yml`): `db`, `backend` with auto-reload, Vite dev server on 5173 which proxies `/api` to the backend.

## Technology

| Layer | Stack |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (async, asyncpg), Alembic, APScheduler, python-jose, passlib/bcrypt, pyotp, httpx |
| Frontend | React 18, TypeScript, Vite, Tailwind CSS, TanStack Query, Zustand, React Router, Recharts, vite-plugin-pwa |

## Source layout

```
backend/app/
  api/v1/endpoints/   auth, mfa, accounts, categories, transactions, stats,
                      recurring, csv_import, enablebanking
  core/               configuration, JWT, secret encryption, rate limiting
  models/             SQLAlchemy models
  services/           balance, recurring, holidays, scheduler lock, email,
                      TOTP, csv_import, enablebanking, enablebanking_sync
backend/migrations/   Alembic revisions (001–016)
backend/tests/        pytest suite
frontend/src/         pages, components, api clients, stores
scripts/              release, changelog generator, backup, deploy, data migration
```

## Data model

| Table | Content |
|---|---|
| `users` | credentials, role, currency, default account, MFA secret, `token_version` |
| `accounts` | name, currency, opening balance, meal voucher value; deletion is a soft delete |
| `categories` | expense or income categories; defaults are created on first listing |
| `transactions` | `expense`, `income` or `transfer` (with `to_account_id`); `source` is `manual`, `csv` or `enable_banking` |
| `recurring_transactions` | weekly, monthly, bimonthly or quarterly templates |
| `invites` | single-use registration links |
| `app_settings` | registration switch and SMTP settings |
| `bank_connections`, `bank_linked_accounts`, `enablebanking_user_settings` | Enable Banking |
| `scheduler_jobs` | lock rows for scheduled jobs |

Account balances are not stored: they are computed as opening balance + income − expenses ± transfers, up to the current time.

## Scheduled jobs

Run by APScheduler inside the backend. A row in `scheduler_jobs` ensures only one worker runs each job.

| Time | Job |
|---|---|
| 00:05 | bank sync (only with `ENABLE_BANKING_AUTO_SYNC=true`) |
| 00:10 and at startup | generation of due recurring transactions |

Recurring dates falling on a weekend or Italian public holiday move to the next business day.

## Security

- JWT access and refresh tokens; `token_version` revokes all sessions on logout, password change and reset.
- Optional TOTP second factor.
- Rate limiting on authentication endpoints (in memory, per worker).
- MFA secrets and Enable Banking private keys are encrypted with Fernet.
- API documentation (`/api/docs`) is disabled in production.

## Tests

```bash
cd backend
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests
```

Sync tests use in-memory SQLite and a fake bank; they do not exercise PostgreSQL or the real Enable Banking API. CI (`.github/workflows`) also type-checks and builds the frontend.
