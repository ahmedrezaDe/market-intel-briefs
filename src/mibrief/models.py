from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field

from .text import normalize


@dataclass
class Page:
    number: int
    text: str


@dataclass
class Document:
    doc_id: str
    title: str
    path: str
    pages: list[Page]

    @property
    def full_text(self) -> str:
        return "\n".join(p.text for p in self.pages)

    def page_text(self, number: int) -> str:
        for page in self.pages:
            if page.number == number:
                return page.text
        return ""


# Verification outcomes, strongest first.
VERIFIED = "VERIFIED"
PARTIAL = "PARTIAL"
UNVERIFIED = "UNVERIFIED"


@dataclass
class Finding:
    entity: str
    theme: str
    signal: str
    claim: str
    quote: str
    doc_id: str
    page: int
    implication: str = ""
    score: float = 0.0
    status: str = "UNCHECKED"
    checks: list[str] = field(default_factory=list)
    is_new: bool = True

    @property
    def key(self) -> str:
        raw = f"{self.doc_id}|{normalize(self.quote)}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]

    def to_dict(self) -> dict:
        data = asdict(self)
        data["key"] = self.key
        return data
