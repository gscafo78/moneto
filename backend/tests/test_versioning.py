"""La versione deve coincidere ovunque e il changelog in-app essere aggiornato."""
import json
import runpy
from pathlib import Path

import pytest

from app.core.config import APP_VERSION

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not (ROOT / "VERSION").exists(), reason="repository non completo")


def test_versions_are_in_sync():
    version = (ROOT / "VERSION").read_text().strip()
    assert (ROOT / "backend" / "VERSION").read_text().strip() == version
    assert json.loads((ROOT / "frontend" / "package.json").read_text())["version"] == version
    assert APP_VERSION == version


def test_in_app_changelog_is_generated_from_changelog_md():
    script = runpy.run_path(str(ROOT / "scripts" / "changelog_json.py"))
    assert script["TARGET"].read_text(encoding="utf-8") == script["render"]()
