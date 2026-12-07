# REST API

Base path: `/api/v1`. In development the interactive reference is at `/api/docs`; it is the authoritative source for request and response schemas.

Send `Authorization: Bearer <access_token>` on every endpoint except those marked *public*. `GET /health` (public, no prefix) returns `status`, `version` and `environment`.

## Authentication (`/auth`)

| Method and path | Notes |
|---|---|
| `GET /registration-open` | public |
| `POST /register` | public; accepts `invite_token` |
| `POST /login` | public; returns tokens, or `requires_mfa` with a `session_token` |
| `POST /mfa/verify` | public; second login step |
| `POST /mfa/setup`, `/mfa/enable`, `/mfa/disable` | manage TOTP |
| `POST /refresh` | public; body `refresh_token` |
| `GET /me`, `PATCH /me` | profile, currency, default account |
| `POST /verify-email`, `/forgot-password`, `/reset-password` | public |
| `POST /resend-verification`, `/change-password`, `/logout` | |

### Administration (`/auth/admin`, administrators only)

`registration` (GET, PATCH), `invites` (GET, POST, DELETE `/{id}`), `users` (GET, PATCH `/{id}`, DELETE `/{id}`), `smtp` (GET, PATCH, POST `/test`).

## Data

| Method and path | Notes |
|---|---|
| `GET, POST /accounts/`; `PATCH, DELETE /accounts/{id}` | |
| `POST /accounts/{id}/reconcile` | body `real_balance`; creates an adjustment transaction |
| `GET, POST /categories/`; `PATCH, DELETE /categories/{id}` | default categories cannot be deleted |
| `GET /transactions/` | `start` + `end`, or `year` + `month`; optional `account_id` |
| `POST /transactions/`; `PATCH, DELETE /transactions/{id}` | a transfer needs `to_account_id` |
| `GET, POST /recurring/`; `PATCH, DELETE /recurring/{id}` | |
| `GET /stats/summary` | `start`, `end`, optional `account_id` |
| `GET /stats/trend` | `months` (1–24, default 6) |
| `POST /import/mediobanca/preview` | multipart: `account_id`, `file` |
| `POST /import/mediobanca/confirm` | rows to import |

## Enable Banking (`/enablebanking`)

| Method and path | Notes |
|---|---|
| `GET, PUT /settings` | the private key is write-only |
| `GET /aspsps` | banks for `country` |
| `POST /connect` | returns the bank authorization URL |
| `GET /callback` | public; protected by a single-use `state` |
| `GET /connections` | |
| `POST /connections/{id}/sync` | returns imported, aligned and skipped counts and errors |
| `PATCH /connections/{id}/accounts/{link_id}` | body `account_id`; only before the first sync |
| `DELETE /connections/{id}` | keeps accounts and transactions |
