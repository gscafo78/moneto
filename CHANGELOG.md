# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]
### Fixed
- `scripts/deploy.sh` now reads `.env.prod`, backs up the database, runs the migrations and waits for the services to be healthy.

---

## [1.1.0] — 2026-12-07
### Added
- Per-user bank import through [Enable Banking](https://enablebanking.com) (PSD2 open banking): each user stores their own application credentials (private key encrypted at rest), connects a bank, syncs on demand or daily, and can reconnect or disconnect at any time.
- Choose which Moneto account receives each bank account (before its first sync); a renewed consent reuses the same accounts.
- Bank transactions are aligned with manual entries, CSV imports and recurring transactions instead of being duplicated; movements between your own connected accounts become transfers.
- Source badges («Banca»/«CSV») in transaction lists; `source` and `reconciled` fields in the transactions API.
- About page with the app version and the release notes.
- Database migrations 012–016.

### Security
- Fixed a missing ownership check: transactions, recurring transactions and CSV import accepted account or category IDs belonging to another user.
- Session revocation (`token_version`): password change, password reset and the new `/auth/logout` invalidate issued tokens.
- Rate limiting on authentication endpoints.
- MFA secrets and Enable Banking private keys encrypted at rest.
- Scheduled jobs protected by a database lock, so they run once with several workers.

### Changed
- Recurring transactions: at most 400 occurrences per recurrence in one run.
- Transfers are aggregated in SQL when computing balances; new indexes on transactions.
- `scripts/release.sh` closes the `[Unreleased]` section and keeps every version file in step; the version is baked into the backend image.

### Testing
- pytest suite and GitHub Actions CI (backend tests, frontend type-check and build).
- Project documentation in `doc/`.

---

## [1.0.1] — 2026-08-20
### Fixed
- Corretto il foglio di dettaglio/modifica transazione che si deformava e sbordava dallo schermo su mobile dopo aver inserito una nota: i campi di testo (note, data e altri input dei fogli) avevano font-size sotto i 16px, soglia che fa scattare lo zoom automatico della pagina su iOS/Chrome; portati a 16px per evitarlo.
- Aggiunto scroll interno al foglio di dettaglio transazione quando il contenuto (es. nota lunga) supera l'altezza disponibile, invece di traboccare fuori dal riquadro.

---

## [1.0.0] — 2026-06-22
### Added
- Started formal version tracking (Moneto was already in production).
