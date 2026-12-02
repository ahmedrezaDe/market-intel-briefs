"""Load PDFs, text/markdown and HTML files into `Document` objects."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

from .models import Document, Page
from .text import clean

SUPPORTED = {".pdf", ".txt", ".md", ".html", ".htm"}


def load_documents(folder: str | Path) -> list[Document]:
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"Input folder not found: {folder}")
    docs = []
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() in SUPPORTED and path.is_file():
            doc = load_document(path)
            if any(p.text.strip() for p in doc.pages):
                docs.append(doc)
    return docs


def load_document(path: str | Path) -> Document:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        pages, title = _read_pdf(path)
    elif suffix in {".html", ".htm"}:
        pages, title = _read_html(path)
    else:
        pages, title = _read_text(path)
    fallback = re.sub(r"[-_]+", " ", path.stem).strip().capitalize()
    return Document(doc_id=_slug(path.stem), title=title or fallback, path=str(path), pages=pages)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _read_pdf(path: Path) -> tuple[list[Page], str]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = [Page(i + 1, clean(page.extract_text() or "")) for i, page in enumerate(reader.pages)]
    title = ""
    if reader.metadata and reader.metadata.title:
        title = str(reader.metadata.title).strip()
    return pages, title


def _read_text(path: Path) -> tuple[list[Page], str]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    # A form feed (\f) marks a page break, as in `pdftotext` output.
    chunks = raw.split("\f")
    pages = [Page(i + 1, clean(chunk)) for i, chunk in enumerate(chunks)]
    return pages, _first_line(raw)


def _first_line(raw: str) -> str:
    for line in raw.splitlines():
        line = line.strip().lstrip("#").strip()
        if line and not line.isupper():
            return line[:120]
    return ""


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "nav", "footer"}:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in {"p", "br", "div", "li", "h1", "h2", "h3", "tr"}:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "nav", "footer"} and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def _read_html(path: Path) -> tuple[list[Page], str]:
    parser = _TextExtractor()
    parser.feed(path.read_text(encoding="utf-8", errors="replace"))
    text = re.sub(r"\n{3,}", "\n\n", "".join(parser.parts))
    return [Page(1, clean(text))], parser.title.strip()
