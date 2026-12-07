#!/usr/bin/env bash
# Prepare a release: bump the version everywhere and close the [Unreleased]
# section of CHANGELOG.md. It does not commit or tag (see the printed steps).
#
# Usage: ./scripts/release.sh <patch|minor|major>
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

BUMP="${1:-}"
if [[ "$BUMP" != "patch" && "$BUMP" != "minor" && "$BUMP" != "major" ]]; then
  echo "Usage: $0 <patch|minor|major>" >&2
  exit 1
fi

CURRENT="$(tr -d '[:space:]' < VERSION)"
IFS='.' read -r MAJOR MINOR PATCH <<< "$CURRENT"
case "$BUMP" in
  major) MAJOR=$((MAJOR + 1)); MINOR=0; PATCH=0 ;;
  minor) MINOR=$((MINOR + 1)); PATCH=0 ;;
  patch) PATCH=$((PATCH + 1)) ;;
esac
NEW="$MAJOR.$MINOR.$PATCH"

# The release notes are whatever is listed under [Unreleased]
NOTES="$(awk '/^## \[Unreleased\]/{on=1;next} /^## \[/{on=0} on && /^- ./' CHANGELOG.md)"
if [[ -z "$NOTES" ]]; then
  echo "Nothing to release: add entries under '## [Unreleased]' in CHANGELOG.md first." >&2
  exit 1
fi

# VERSION is the source of truth; backend/VERSION is the copy baked into the image
echo "$NEW" > VERSION
echo "$NEW" > backend/VERSION

python3 - "$NEW" <<'PY'
import datetime, pathlib, re, sys
new = sys.argv[1]

def sub(path, pattern, repl, count):
    p = pathlib.Path(path)
    text, n = re.subn(pattern, repl, p.read_text(encoding="utf-8"), count=count)
    if n:
        p.write_text(text, encoding="utf-8")

sub("frontend/package.json", r'("version": ")[^"]*', rf"\g<1>{new}", 1)
# package-lock.json repeats the project version twice (top level and packages[""])
sub("frontend/package-lock.json", r'("name": "moneto",\s+"version": ")[^"]*', rf"\g<1>{new}", 2)
today = datetime.date.today().isoformat()
sub("CHANGELOG.md", r"(?m)^## \[Unreleased\]$", f"## [Unreleased]\n\n---\n\n## [{new}] — {today}", 1)
PY

python3 scripts/changelog_json.py

cat <<MSG

Version: $CURRENT -> $NEW

Next steps:
  1. Review the new section in CHANGELOG.md (re-run scripts/changelog_json.py if you edit it)
  2. git add VERSION backend/VERSION frontend/package.json frontend/package-lock.json CHANGELOG.md frontend/src/data/changelog.json
  3. git commit -m "chore: release v$NEW" && git tag v$NEW
  4. Deploy (see doc/DEPLOYMENT.md)
MSG
