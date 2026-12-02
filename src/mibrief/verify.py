"""Check every finding against its original source.

A finding is VERIFIED only if
  1. its quote appears (after normalisation) on the cited page, and
  2. every number in the claim also appears in the quote, and
  3. a named entity is actually mentioned in the source document.
Quotes found on another page, or only as a near match, are PARTIAL.
Anything else is UNVERIFIED and is kept out of the headline summary.
"""
from __future__ import annotations

from difflib import SequenceMatcher

from .models import PARTIAL, UNVERIFIED, VERIFIED, Document, Finding
from .text import extract_numbers, normalize, split_sentences
from .watchlist import Watchlist

NEAR_MATCH = 0.92


def verify_findings(findings: list[Finding], docs: list[Document], wl: Watchlist) -> list[Finding]:
    by_id = {d.doc_id: d for d in docs}
    for finding in findings:
        verify_one(finding, by_id.get(finding.doc_id), wl)
    return findings


def verify_one(f: Finding, doc: Document | None, wl: Watchlist) -> Finding:
    f.checks = []
    if doc is None:
        f.status = UNVERIFIED
        f.checks.append("source document not found")
        return f

    quote = normalize(f.quote)
    quote_ok = False
    page_ok = False

    if quote and quote in normalize(doc.page_text(f.page)):
        quote_ok = page_ok = True
        f.checks.append(f"quote found on cited page {f.page}")
    else:
        other_page = next((p.number for p in doc.pages if quote and quote in normalize(p.text)), None)
        if other_page is not None:
            quote_ok = True
            f.checks.append(f"quote found on page {other_page}, not cited page {f.page} - page corrected")
            f.page = other_page
        else:
            ratio, page_no = _best_near_match(quote, doc)
            if ratio >= NEAR_MATCH:
                f.checks.append(f"near match ({ratio:.0%}) on page {page_no} - wording differs slightly")
                f.page = page_no
            else:
                f.checks.append(f"quote NOT found in source (best match {ratio:.0%})")

    missing = extract_numbers(f.claim) - extract_numbers(f.quote)
    numbers_ok = not missing
    if missing:
        f.checks.append("numbers in claim missing from quote: " + ", ".join(sorted(missing)))

    entity_ok = True
    if f.entity not in {"Market", ""}:
        aliases = [normalize(a) for a in wl.aliases(f.entity)]
        entity_ok = any(a in normalize(doc.full_text) for a in aliases)
        if not entity_ok:
            f.checks.append(f"entity '{f.entity}' not mentioned in source")

    if quote_ok and page_ok and numbers_ok and entity_ok:
        f.status = VERIFIED
    elif (quote_ok or f.checks[0].startswith("near match")) and numbers_ok and entity_ok:
        f.status = PARTIAL
    else:
        f.status = UNVERIFIED
    return f


def _best_near_match(quote: str, doc: Document) -> tuple[float, int]:
    best, best_page = 0.0, 1
    for page in doc.pages:
        for sentence in split_sentences(page.text):
            ratio = SequenceMatcher(None, quote, normalize(sentence)).ratio()
            if ratio > best:
                best, best_page = ratio, page.number
    return best, best_page
