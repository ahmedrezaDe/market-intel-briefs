"""Watchlist: who we track (entities), what we care about (themes) and
which kinds of statements count as news (signals)."""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib


@dataclass
class Term:
    name: str
    keywords: list[str]
    role: str = ""
    implication: str = ""
    priority: int = 0  # breaks ties when a sentence matches several themes equally
    pattern: re.Pattern = field(init=False, repr=False)

    def __post_init__(self) -> None:
        words = sorted({k.strip() for k in [*self.keywords] if k.strip()}, key=len, reverse=True)
        body = "|".join(re.escape(w) for w in words) or r"(?!x)x"
        self.pattern = re.compile(rf"(?<![\w-])(?:{body})(?![\w-])", re.IGNORECASE)

    def hits(self, text: str) -> int:
        return len(self.pattern.findall(text))


@dataclass
class Watchlist:
    company: str
    entities: list[Term]
    themes: list[Term]
    signals: list[Term]
    min_score: float = 3.0
    max_per_document: int = 8
    ignore_pages_with: list[str] = field(default_factory=list)      # e.g. notes to the financial statements
    ignore_sentences_with: list[str] = field(default_factory=list)  # e.g. non-GAAP disclaimers

    def aliases(self, entity_name: str) -> list[str]:
        for e in self.entities:
            if e.name == entity_name:
                return e.keywords
        return [entity_name]

    def role(self, entity_name: str) -> str:
        for e in self.entities:
            if e.name == entity_name:
                return e.role
        return "market"

    def implication(self, theme_name: str) -> str:
        for t in self.themes:
            if t.name == theme_name:
                return t.implication
        return ""


def _read(path: Path) -> dict:
    """Read a watchlist; `extends = "other.toml"` inherits themes/signals/settings."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    base_ref = data.pop("extends", None)
    if not base_ref:
        return data
    base = _read((path.parent / base_ref).resolve())
    merged = {**base, **{k: v for k, v in data.items() if k not in {"themes", "signals"}}}
    for key in ("themes", "signals"):
        merged[key] = data.get(key, base.get(key, []))
    return merged


def load_watchlist(path: str | Path) -> Watchlist:
    data = _read(Path(path))
    settings = data.get("settings", {})
    return Watchlist(
        company=data.get("company", {}).get("name", "our company"),
        entities=[
            Term(e["name"], [e["name"], *e.get("aliases", [])], role=e.get("role", ""))
            for e in data.get("entities", [])
        ],
        themes=[
            Term(t["name"], t["keywords"], implication=t.get("implication", ""),
                 priority=int(t.get("priority", 0)))
            for t in data.get("themes", [])
        ],
        signals=[Term(s["name"], s["keywords"]) for s in data.get("signals", [])],
        min_score=float(settings.get("min_score", 3.0)),
        max_per_document=int(settings.get("max_per_document", 8)),
        ignore_pages_with=[s.lower() for s in settings.get("ignore_pages_with", [])],
        ignore_sentences_with=[s.lower() for s in settings.get("ignore_sentences_with", [])],
    )
