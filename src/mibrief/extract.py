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

MIN_LEN, MAX_LEN = 40, 420


def extract_findings(docs: list[Document], wl: Watchlist) -> list[Finding]:
    findings: list[Finding] = []
    for doc in docs:
        for f in _extract_from_document(doc, wl):
            # the same statement often appears in a press release and the annual report
            if all(not _same_story(f, k, wl) for k in findings):
                findings.append(f)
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
        if _ignored(page.text, wl.ignore_pages_with):
            continue
        for paragraph in re.split(r"\n\s*\n", page.text):
            candidates.extend(_paragraph_findings(paragraph, doc, page.number, wl, default_entity))

    candidates.sort(key=lambda f: f.score, reverse=True)
    kept: list[Finding] = []
    for cand in candidates:
        if all(not _same_story(cand, k, wl) for k in kept):
            kept.append(cand)
        if len(kept) >= wl.max_per_document:
            break
    return kept


def _paragraph_findings(paragraph, doc, page_no, wl: Watchlist, default_entity) -> list[Finding]:
    found = []
    # "The company said..." refers to the last entity named in the same paragraph.
    current_entity = default_entity
    sentences = [s.strip() for sent in split_sentences(paragraph) for s in re.split(r"\s*[\u2022\u25aa]\s*", sent)]
    for sentence in sentences:
        if not sentence:
            continue
        named = [e.name for e in wl.entities if e.hits(sentence)]
        if named:
            current_entity = named[0]
        if not (MIN_LEN <= len(sentence) <= MAX_LEN) or not looks_like_prose(sentence):
            continue
        if _ignored(sentence, wl.ignore_sentences_with):
            continue
        finding = _score_sentence(sentence, doc, page_no, wl, current_entity)
        if finding and finding.score >= wl.min_score:
            found.append(finding)
    return found


_NAME = re.compile(r"\b[A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)+")


def _names(text: str, wl: Watchlist) -> set[str]:
    """Multi-word proper names ("Hydro Holding"), minus the tracked companies themselves."""
    tracked = {k.lower() for e in wl.entities for k in e.keywords}
    return {n.lower() for n in _NAME.findall(text) if n.lower() not in tracked}


def _same_story(a: Finding, b: Finding, wl: Watchlist) -> bool:
    """Near-duplicates: the same news told twice, e.g. in the press release and
    again in the annual report, or a deal mentioned in several places."""
    overlap = jaccard(a.quote, b.quote)
    if overlap >= 0.6:
        return True
    if a.theme == b.theme and a.entity == b.entity:
        na, nb = _names(a.quote, wl), _names(b.quote, wl)
        shared = any(x in y or y in x for x in na for y in nb)  # "Filtration Group" ~ "Filtration Group Corporation"
        return overlap >= 0.3 or shared
    return False


def _ignored(text: str, markers: list[str]) -> bool:
    low = text.lower()
    return any(m in low for m in markers)


def looks_like_prose(sentence: str) -> bool:
    """Reject PDF table rows, repeated column headers and lists of names.

    Text extracted from report tables comes out as long runs of numbers and
    labels with no sentence structure. Real statements have mostly lowercase
    words, few bare numbers and little repetition.
    """
    tokens = sentence.split()
    if len(tokens) < 6:
        return False
    numeric = sum(bool(re.fullmatch(r"[-+(]?[\d.,%]+[bmk]?\)?:?", tok.lower())) for tok in tokens)
    if numeric / len(tokens) > 0.2:
        return False
    if re.match(r"\d{1,2}\s+[A-Z]", sentence):  # footnote: "2 Baseline 2019 has been..."
        return False
    if re.match(r"[A-Z][\w ]{2,30}:\s*[-+]?\d", sentence):  # infographic label: "Share of sales: 34%"
        return False
    head = tokens[:10]
    head_numbers = sum(bool(re.search(r"\d", tok)) for tok in head)
    head_caps = sum(tok[:1].isupper() for tok in head)
    bare_ints = sum(bool(re.fullmatch(r"\d{1,3}", tok)) for tok in tokens)
    if bare_ints >= 3:  # tables of contents, page references
        return False
    if head_numbers >= 2 and head_caps >= 4:  # infographic labels: "36% Americas 40% Europe ..."
        return False
    words = [tok for tok in tokens if tok[:1].isalpha()]
    if words and sum(w[0].isupper() for w in words) / len(words) > 0.5:
        return False
    lowered = [tok.lower() for tok in tokens]
    if len(tokens) >= 12 and len(set(lowered)) / len(tokens) < 0.6:
        return False
    grams = [tuple(lowered[i:i + 4]) for i in range(len(lowered) - 3)]
    if len(grams) != len(set(grams)):  # a repeated column header such as "Sales Margin Sales Margin"
        return False
    return True


def _score_sentence(sentence, doc, page_no, wl: Watchlist, default_entity) -> Finding | None:
    theme_hits = {t.name: t.hits(sentence) for t in wl.themes}
    signal_hits = {s.name: s.hits(sentence) for s in wl.signals}
    entity_hits = {e.name: e.hits(sentence) for e in wl.entities}

    priority = {t.name: t.priority for t in wl.themes}
    # Themes with a negative priority are fallbacks (e.g. generic "Financial performance"):
    # they are used only when no specific theme matches.
    specific = {n: h for n, h in theme_hits.items() if priority[n] >= 0 and h}
    pool = specific or theme_hits
    best_theme = max(pool, key=lambda n: (pool[n], priority[n]), default=None)
    best_signal = max(signal_hits, key=signal_hits.get, default=None)
    if not best_theme or theme_hits[best_theme] == 0:
        return None  # off-topic for this watchlist

    named = [name for name, n in entity_hits.items() if n]
    entity = named[0] if named else default_entity
    has_number = bool(extract_numbers(sentence))
    other_specific = sum(1 for n in specific if n != best_theme)

    # Score the chosen theme, not every keyword: "sales" appears everywhere and
    # shouldn't push generic sentences above specific market news.
    score = (
        (2.0 * min(theme_hits[best_theme], 2) if priority[best_theme] >= 0 else 1.0)
        + 0.5 * min(other_specific, 2)
        + 1.5 * min(sum(signal_hits.values()), 2)
        + (1.0 if has_number else 0.0)
        + (1.0 if named else 0.0)
        + (1.0 if wl.role(entity) in {"competitor", "customer"} else 0.0)
        + 0.5 * max(priority[best_theme], 0)
    )
    if priority[best_theme] < 0:
        score -= 1.0  # generic fallback theme: rank below specific market news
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
