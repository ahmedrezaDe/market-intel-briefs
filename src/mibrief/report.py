"""Write the brief as Markdown, an Excel tracker and JSON (for the next run)."""
from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import PARTIAL, UNVERIFIED, VERIFIED, Document, Finding
from .watchlist import Watchlist

STATUS_ICON = {VERIFIED: "verified", PARTIAL: "check wording", UNVERIFIED: "not verified"}
STATUS_FILL = {VERIFIED: "C6EFCE", PARTIAL: "FFEB9C", UNVERIFIED: "FFC7CE"}
HEADER_FILL = "1F3864"


def rank(findings: list[Finding]) -> list[Finding]:
    order = {VERIFIED: 0, PARTIAL: 1, UNVERIFIED: 2}
    return sorted(findings, key=lambda f: (order.get(f.status, 3), not f.is_new, -f.score))


def diversify(ranked: list[Finding], top: int, n_docs: int) -> list[Finding]:
    """Put a balanced set first, so one long report can't fill every headline slot."""
    cap = max(2, -(-top // max(n_docs, 1)))
    first, rest, per_doc = [], [], {}
    for f in ranked:
        if len(first) < top and per_doc.get(f.doc_id, 0) < cap:
            first.append(f)
            per_doc[f.doc_id] = per_doc.get(f.doc_id, 0) + 1
        else:
            rest.append(f)
    return first + rest


def write_markdown(path: Path, findings, docs, wl: Watchlist, run_date: str, top: int) -> None:
    titles = {d.doc_id: d.title for d in docs}
    counts = Counter(f.status for f in findings)
    verified = diversify([f for f in rank(findings) if f.status == VERIFIED], top, len(docs))
    review = [f for f in rank(findings) if f.status != VERIFIED]
    new_count = sum(f.is_new for f in findings)

    lines = [
        f"# Market Intelligence Brief - {run_date}",
        "",
        f"Prepared for: **{wl.company}** strategy team  ",
        f"Sources: {len(docs)} documents · {len(findings)} findings "
        f"({new_count} new) · {counts[VERIFIED]} verified, {counts[PARTIAL]} partial, "
        f"{counts[UNVERIFIED]} not verified",
        "",
        "> Every headline below is backed by a quote that was found on the cited page of the "
        "original source. Implications are hypotheses for discussion, not conclusions.",
        "",
        "## Top developments",
        "",
    ]
    for i, f in enumerate(verified[:top], 1):
        new = " `NEW`" if f.is_new else ""
        lines += [
            f"{i}. **{f.entity} · {f.theme}** ({f.signal}){new}  ",
            f"   {f.claim}  ",
        ]
        if f.claim != f.quote:
            lines.append(f'   > "{f.quote}"  ')
        if f.implication:
            lines.append(f"   *Possible implication:* {f.implication}  ")
        lines += [f"   Source: {titles.get(f.doc_id, f.doc_id)}, p. {f.page}", ""]

    lines += ["## Developments by theme", "", "| Theme | Findings | Entities |", "|---|---:|---|"]
    by_theme: dict[str, list[Finding]] = {}
    for f in verified:
        by_theme.setdefault(f.theme, []).append(f)
    for theme, items in sorted(by_theme.items(), key=lambda kv: -len(kv[1])):
        ents = ", ".join(sorted({f.entity for f in items}))
        lines.append(f"| {theme} | {len(items)} | {ents} |")

    lines += ["", "## Needs review before use", ""]
    if not review:
        lines.append("Nothing - every finding was verified against its source.")
    for f in review:
        lines.append(f"- **{f.entity} · {f.theme}** - {f.claim}  ")
        lines.append(f"  Status: {STATUS_ICON.get(f.status, f.status)} ({'; '.join(f.checks)})")

    lines += ["", "## Sources", ""]
    for d in docs:
        pages = f"{len(d.pages)} page" + ("s" if len(d.pages) != 1 else "")
        lines.append(f"- {d.title} (`{Path(d.path).name}`, {pages})")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_excel(path: Path, findings, docs: list[Document], wl: Watchlist) -> None:
    titles = {d.doc_id: d.title for d in docs}
    wb = Workbook()
    ws = wb.active
    ws.title = "Findings"
    headers = ["Status", "New", "Entity", "Role", "Theme", "Signal", "Claim", "Evidence (verbatim)",
               "Source", "Page", "Possible implication", "Checks", "Score", "Key"]
    ws.append(headers)
    for f in rank(findings):
        ws.append([f.status, "yes" if f.is_new else "", f.entity, wl.role(f.entity), f.theme, f.signal,
                   f.claim, f.quote, titles.get(f.doc_id, f.doc_id), f.page, f.implication,
                   "; ".join(f.checks), f.score, f.key])

    widths = [13, 6, 22, 11, 22, 18, 60, 60, 34, 6, 50, 45, 7, 14]
    _style_table(ws, widths)
    for row in ws.iter_rows(min_row=2):
        status = row[0].value
        row[0].fill = PatternFill("solid", fgColor=STATUS_FILL.get(status, "FFFFFF"))

    summary = wb.create_sheet("Theme x Entity")
    themes = sorted({f.theme for f in findings})
    entities = sorted({f.entity for f in findings})
    summary.append(["Theme \\ Entity", *entities, "Total"])
    for theme in themes:
        row = [sum(1 for f in findings if f.theme == theme and f.entity == e) for e in entities]
        summary.append([theme, *row, sum(row)])
    _style_table(summary, [26] + [16] * (len(entities) + 1))

    sources = wb.create_sheet("Sources")
    sources.append(["Document", "File", "Pages", "Findings", "Verified"])
    for d in docs:
        mine = [f for f in findings if f.doc_id == d.doc_id]
        sources.append([d.title, Path(d.path).name, len(d.pages), len(mine),
                        sum(f.status == VERIFIED for f in mine)])
    _style_table(sources, [50, 40, 8, 10, 10])
    wb.save(path)


def _style_table(ws, widths) -> None:
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=HEADER_FILL)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def write_json(path: Path, findings, docs, run_date: str) -> None:
    payload = {
        "run_date": run_date,
        "documents": [{"doc_id": d.doc_id, "title": d.title, "file": Path(d.path).name} for d in docs],
        "findings": [f.to_dict() for f in rank(findings)],
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def write_all(out_dir, findings, docs, wl, top: int = 10, run_date: str | None = None) -> dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    run_date = run_date or date.today().isoformat()
    paths = {"markdown": out / "brief.md", "excel": out / "findings.xlsx", "json": out / "findings.json"}
    write_markdown(paths["markdown"], findings, docs, wl, run_date, top)
    write_excel(paths["excel"], findings, docs, wl)
    write_json(paths["json"], findings, docs, run_date)
    return paths
