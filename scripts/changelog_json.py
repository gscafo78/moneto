#!/usr/bin/env python3
"""Generate frontend/src/data/changelog.json (shown on the About page) from CHANGELOG.md.

Only released versions are included; the [Unreleased] section is skipped.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "CHANGELOG.md"
TARGET = ROOT / "frontend" / "src" / "data" / "changelog.json"

VERSION_RE = re.compile(r"^## \[(\d+\.\d+\.\d+)\]\s*[—-]\s*(\d{4}-\d{2}-\d{2})")


def parse(text: str) -> list[dict]:
    releases: list[dict] = []
    release = section = None
    for line in text.splitlines():
        if line.startswith("## "):
            match = VERSION_RE.match(line)
            release = {"version": match[1], "date": match[2], "sections": []} if match else None
            section = None
            if release:
                releases.append(release)
        elif release and line.startswith("### "):
            section = {"type": line[4:].strip(), "items": []}
            release["sections"].append(section)
        elif section and line.startswith("- ") and line[2:].strip():
            item_text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line[2:].strip())
            section["items"].append(item_text.replace("**", "").replace("`", ""))
    for item in releases:
        item["sections"] = [s for s in item["sections"] if s["items"]]
    return releases


def render() -> str:
    return json.dumps(parse(SOURCE.read_text(encoding="utf-8")), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(render(), encoding="utf-8")
    print(f"Wrote {TARGET.relative_to(ROOT)}")
