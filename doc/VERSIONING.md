# Versioning

Moneto follows [Semantic Versioning](https://semver.org/): **patch** for fixes, **minor** for backward-compatible features, **major** for breaking changes or irreversible data migrations.

## Where the version lives

| File | Role |
|---|---|
| `VERSION` | source of truth |
| `backend/VERSION` | copy included in the backend image; reported by `/health` |
| `frontend/package.json`, `package-lock.json` | version shown in the app |
| `CHANGELOG.md` | release notes ([Keep a Changelog](https://keepachangelog.com/)) |
| `frontend/src/data/changelog.json` | generated from `CHANGELOG.md` for the About page |

Do not edit these by hand, except `CHANGELOG.md`. A test fails if they diverge.

## Making a release

1. While working, add entries under `## [Unreleased]` in `CHANGELOG.md`.
2. Run `./scripts/release.sh patch|minor|major`. It refuses to run if there is nothing to release.
3. Review the changes. If you edit the changelog again, run `python3 scripts/changelog_json.py`.
4. Commit and tag, as printed by the script (`vX.Y.Z`).
5. [Deploy](DEPLOYMENT.md).
