"""Compare a run with the previous one so the brief shows what is NEW."""
from __future__ import annotations

import json
from pathlib import Path

from .models import Finding


def mark_new(findings: list[Finding], previous_json: str | Path | None) -> int:
    """Flag findings not seen in the previous run. Returns the number of new ones."""
    seen: set[str] = set()
    if previous_json and Path(previous_json).exists():
        data = json.loads(Path(previous_json).read_text(encoding="utf-8"))
        seen = {item["key"] for item in data.get("findings", [])}
    for f in findings:
        f.is_new = f.key not in seen
    return sum(f.is_new for f in findings)
