"""Offline extractive engine.

Scores every sentence for relevance (themes, signals, numbers, tracked
entities) and keeps the strongest, non-duplicate ones. Because each finding
*is* a sentence from the source, this engine never paraphrases - it is the
safe default and needs no API key.
"""
from __future__ import annotations

import re
from collections import Counter

from .models import Document, Finding
from .text import extract_numbers, jaccard, split_sentences
from .watchlist import Watchlist

MIN_LEN, MAX_LEN = 40, 600


def extract_findings(docs: list[Document], wl: Watchlist) -> list[Finding]:
    findings: list[Finding] = []
    for doc in docs:
        findings.extend(_extract_from_document(doc, wl))
    return findings


def primary_entity(doc: Document, wl: Watchlist) -> str:
    """The tracked entity a document is mostly about (e.g. the issuer of a report)."""
    counts = Counter()
    for entity in wl.entities:
        counts[entity.name] = entity.hits(doc.title) * 5 + entity.hits(doc.full_text)
    if not counts or counts.most_common(1)[0][1] == 0:
        return "Market"
    top_name, top_count = counts.most_common(1)[0]
    # A round-up that names several companies equally is not "about" any one of them.
    if top_count < 0.7 * sum(counts.values()):
        return "Market"
    return top_name


def _extract_from_document(doc: Document, wl: Watchlist) -> list[Finding]:
    default_entity = primary_entity(doc, wl)
    candidates: list[Finding] = []
    for page in doc.pages:
        for paragraph in re.split(r"\n\s*\n", page.text):
            candidates.extend(_paragraph_findings(paragraph, doc, page.number, wl, default_entity))

    candidates.sort(key=lambda f: f.score, reverse=True)
    kept: list[Finding] = []
    for cand in candidates:
        if all(jaccard(cand.quote, k.quote) < 0.6 for k in kept):
            kept.append(cand)
        if len(kept) >= wl.max_per_document:
            break
    return kept


def _paragraph_findings(paragraph, doc, page_no, wl: Watchlist, default_entity) -> list[Finding]:
    found = []
    # "The company said..." refers to the last entity named in the same paragraph.
    current_entity = default_entity
    for sentence in split_sentences(paragraph):
        named = [e.name for e in wl.entities if e.hits(sentence)]
        if named:
            current_entity = named[0]
        if not (MIN_LEN <= len(sentence) <= MAX_LEN):
            continue
        finding = _score_sentence(sentence, doc, page_no, wl, current_entity)
        if finding and finding.score >= wl.min_score:
            found.append(finding)
    return found


def _score_sentence(sentence, doc, page_no, wl: Watchlist, default_entity) -> Finding | None:
    theme_hits = {t.name: t.hits(sentence) for t in wl.themes}
    signal_hits = {s.name: s.hits(sentence) for s in wl.signals}
    entity_hits = {e.name: e.hits(sentence) for e in wl.entities}

    priority = {t.name: t.priority for t in wl.themes}
    best_theme = max(theme_hits, key=lambda n: (theme_hits[n], priority[n]), default=None)
    best_signal = max(signal_hits, key=signal_hits.get, default=None)
    if not best_theme or theme_hits[best_theme] == 0:
        return None  # off-topic for this watchlist

    named = [name for name, n in entity_hits.items() if n]
    entity = named[0] if named else default_entity
    has_number = bool(extract_numbers(sentence))

    score = (
        2.0 * min(sum(theme_hits.values()), 3)
        + 1.5 * min(sum(signal_hits.values()), 2)
        + (1.0 if has_number else 0.0)
        + (1.0 if named else 0.0)
    )
    signal = best_signal if best_signal and signal_hits[best_signal] else "Development"
    return Finding(
        entity=entity,
        theme=best_theme,
        signal=signal,
        claim=sentence,
        quote=sentence,
        doc_id=doc.doc_id,
        page=page_no,
        implication=wl.implication(best_theme),
        score=round(score, 2),
    )
