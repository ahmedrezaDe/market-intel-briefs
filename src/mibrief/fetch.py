"""Download the public sources listed in a sources.toml file."""
from __future__ import annotations

import re
import sys
import urllib.request
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

USER_AGENT = "market-intel-briefs/0.1 (research; contact via GitHub)"


def fetch_sources(sources_file: str | Path, dest: str | Path) -> list[Path]:
    data = tomllib.loads(Path(sources_file).read_text(encoding="utf-8"))
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    saved = []
    for src in data.get("sources", []):
        url = src["url"]
        suffix = ".pdf" if url.lower().split("?")[0].endswith(".pdf") else ".html"
        name = re.sub(r"[^a-z0-9]+", "-", src["name"].lower()).strip("-") + suffix
        target = dest / name
        if target.exists():
            print(f"skip (already downloaded): {target.name}")
            saved.append(target)
            continue
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                target.write_bytes(response.read())
        except Exception as exc:  # network errors shouldn't stop the batch
            print(f"FAILED {src['name']}: {exc}")
            continue
        print(f"saved {target.name}")
        saved.append(target)
    return saved
