"""Optional LLM engine (Anthropic API).

The model writes short claims, but it must attach a *verbatim* quote and page
for each one. Nothing it returns is trusted: every finding goes through
`verify.verify_findings`, and claims whose quote or numbers can't be found in
the source are pushed to the "needs review" section of the brief.
"""
from __future__ import annotations

import json
import os
import re

from .models import Document, Finding
from .watchlist import Watchlist

DEFAULT_MODEL = os.environ.get("MIBRIEF_MODEL", "claude-sonnet-5-5")
CHUNK_CHARS = 12_000

PROMPT = """You are a market-intelligence analyst supporting the strategy team of {company}.
Read the document excerpt below and list the most important developments for {company}.

Tracked entities: {entities}
Themes (use exactly one per finding): {themes}
Signal types (use exactly one per finding): {signals}

Rules:
- Max {max_items} findings. Only facts stated in the excerpt.
- "claim": one sentence, <= 30 words, in your own words.
- "quote": copied VERBATIM from the excerpt (one sentence) that proves the claim.
  Every number in the claim must also appear in the quote.
- "page": the page number shown in the [Page N] marker before the quote.
- "entity": a tracked entity name, or "Market" if none applies.
Return ONLY a JSON array of objects with keys: entity, theme, signal, claim, quote, page.

Document: {title}
---
{excerpt}
"""


def _chunks(doc: Document) -> list[str]:
    chunks, current = [], ""
    for page in doc.pages:
        block = f"[Page {page.number}]\n{page.text}\n"
        if current and len(current) + len(block) > CHUNK_CHARS:
            chunks.append(current)
            current = ""
        current += block
    if current:
        chunks.append(current)
    return chunks


def parse_items(raw: str) -> list[dict]:
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    if not match:
        return []
    try:
        items = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    return [i for i in items if isinstance(i, dict) and i.get("quote")]


def llm_findings(docs: list[Document], wl: Watchlist, client=None, model: str = DEFAULT_MODEL) -> list[Finding]:
    if client is None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover
            raise SystemExit("Install the optional dependency first: pip install '.[llm]'") from exc
        client = anthropic.Anthropic()

    theme_names = {t.name for t in wl.themes}
    findings: list[Finding] = []
    for doc in docs:
        for excerpt in _chunks(doc):
            prompt = PROMPT.format(
                company=wl.company,
                entities=", ".join(e.name for e in wl.entities) or "none",
                themes=", ".join(sorted(theme_names)),
                signals=", ".join(s.name for s in wl.signals),
                max_items=wl.max_per_document,
                title=doc.title,
                excerpt=excerpt,
            )
            response = client.messages.create(
                model=model,
                max_tokens=2000,
                messages=[{"role": "user", "content": prompt}],
            )
            raw = "".join(getattr(block, "text", "") for block in response.content)
            for item in parse_items(raw):
                theme = item.get("theme", "")
                findings.append(
                    Finding(
                        entity=str(item.get("entity") or "Market"),
                        theme=theme if theme in theme_names else "Other",
                        signal=str(item.get("signal") or "Development"),
                        claim=str(item.get("claim", "")).strip(),
                        quote=str(item["quote"]).strip(),
                        doc_id=doc.doc_id,
                        page=int(item.get("page") or 1),
                        implication=wl.implication(theme),
                        score=5.0,
                    )
                )
    return findings
