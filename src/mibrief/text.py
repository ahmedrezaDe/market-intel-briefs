"""Text helpers: normalisation, sentence splitting and number extraction.

Everything that compares a claim with its source goes through `normalize`,
so that PDF artefacts (hyphenated line breaks, curly quotes, odd spacing)
don't cause false "not found" results.
"""
from __future__ import annotations

import re
import unicodedata

_QUOTES = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"',
    "–": "-", "—": "-", "−": "-", " ": " ",
}
_SOFT_HYPHEN = "­"

_ABBREVIATIONS = {
    "e.g.", "i.e.", "approx.", "inc.", "ltd.", "co.", "corp.", "no.", "vs.",
    "mr.", "ms.", "dr.", "u.s.", "u.k.", "jan.", "feb.", "mar.", "apr.",
    "jun.", "jul.", "aug.", "sep.", "sept.", "oct.", "nov.", "dec.", "etc.",
}


def clean(text: str) -> str:
    """Make extracted text readable while keeping its wording intact."""
    text = unicodedata.normalize("NFKC", text)
    for src, dst in _QUOTES.items():
        text = text.replace(src, dst)
    text = text.replace(_SOFT_HYPHEN, "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # re-join words split across lines
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def normalize(text: str) -> str:
    """Canonical form used for matching quotes against sources."""
    text = clean(text).lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .;:")


def split_sentences(text: str) -> list[str]:
    text = clean(text)
    # Paragraph breaks are hard boundaries; single newlines are just wrapping.
    sentences: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        block = re.sub(r"\s*\n\s*", " ", block).strip()
        if not block:
            continue
        sentences.extend(_split_block(block))
    return sentences


def _split_block(block: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"(])", block)
    merged: list[str] = []
    for part in parts:
        if merged and merged[-1].split()[-1].lower() in _ABBREVIATIONS:
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    return [s.strip() for s in merged if s.strip()]


_NUMBER = re.compile(r"(?<![\w.])[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])[-+]?\d+(?:\.\d+)?")


def extract_numbers(text: str) -> set[str]:
    """Return the numbers in `text` in a canonical form ("1,200.0" -> "1200")."""
    found = set()
    for match in _NUMBER.findall(clean(text)):
        value = match.lstrip("+").replace(",", "")
        try:
            number = float(value)
        except ValueError:
            continue
        found.add(f"{abs(number):g}")
    return found


def jaccard(a: str, b: str) -> float:
    ta, tb = set(normalize(a).split()), set(normalize(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)
