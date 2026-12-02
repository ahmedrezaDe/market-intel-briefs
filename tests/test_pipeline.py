import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from mibrief.cli import main
from mibrief.extract import extract_findings
from mibrief.history import mark_new
from mibrief.ingest import load_documents
from mibrief.llm import llm_findings, parse_items
from mibrief.models import PARTIAL, UNVERIFIED, VERIFIED, Document, Finding, Page
from mibrief.text import extract_numbers, normalize, split_sentences
from mibrief.verify import verify_findings, verify_one
from mibrief.watchlist import load_watchlist

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "examples" / "docs"
WATCHLIST = ROOT / "examples" / "demo_watchlist.toml"


@pytest.fixture(scope="module")
def wl():
    return load_watchlist(WATCHLIST)


@pytest.fixture(scope="module")
def docs():
    return load_documents(DOCS)


# ---------- text helpers ----------

def test_normalize_handles_pdf_artifacts():
    raw = "Sales rose by 6%  in “construc-\ntion” markets."
    assert normalize(raw) == 'sales rose by 6% in "construction" markets'


def test_split_sentences_keeps_abbreviations_together():
    text = "Demand in the U.S. grew. Sales were approx. EUR 2 billion. Outlook unchanged."
    assert split_sentences(text) == [
        "Demand in the U.S. grew.",
        "Sales were approx. EUR 2 billion.",
        "Outlook unchanged.",
    ]


def test_extract_numbers_canonical_forms():
    assert extract_numbers("EUR 1,200.0 million, up 4% to 2.40 bn") == {"1200", "4", "2.4"}


# ---------- watchlist ----------

def test_demo_watchlist_inherits_themes(wl):
    assert wl.company == "Danfoss Power Solutions"
    assert {e.name for e in wl.entities} >= {"Northwind Hydraulics", "Kestrel Machinery"}
    assert "Electrification" in {t.name for t in wl.themes}


# ---------- extraction ----------

def test_ingest_reads_page_breaks(docs):
    northwind = next(d for d in docs if d.doc_id.startswith("northwind"))
    assert len(northwind.pages) == 3


def test_extractive_findings_are_relevant_and_verified(docs, wl):
    findings = verify_findings(extract_findings(docs, wl), docs, wl)
    assert findings, "expected findings from the demo documents"
    assert all(f.status == VERIFIED for f in findings)
    themes = {f.theme for f in findings}
    assert {"Agriculture demand", "Electrification", "Data centers"} <= themes
    # disclaimer lines are not findings
    assert not any("FICTIONAL" in f.quote for f in findings)


def test_entity_resolution(docs, wl):
    findings = extract_findings(docs, wl)
    by_quote = {f.quote[:30]: f.entity for f in findings}
    assert by_quote["Coolline Systems announced an "] == "Coolline Systems"
    # a round-up paragraph that names nobody is tagged as Market, not a random company
    assert by_quote["Several suppliers reported tha"] == "Market"


def test_deal_news_classified_as_mna(docs, wl):
    findings = extract_findings(docs, wl)
    deal = next(f for f in findings if "60% stake" in f.quote)
    assert deal.theme == "M&A / portfolio"


# ---------- verification ----------

def _doc():
    return Document("d", "Doc", "d.txt", [
        Page(1, "Sales declined by 4% to EUR 612 million."),
        Page(2, "The company will open a plant in Mexico."),
    ])


def test_verify_exact_quote(wl):
    f = Finding("Market", "x", "y", "Sales fell 4%.", "Sales declined by 4% to EUR 612 million.", "d", 1)
    assert verify_one(f, _doc(), wl).status == VERIFIED


def test_verify_wrong_page_is_corrected_but_partial(wl):
    f = Finding("Market", "x", "y", "New plant in Mexico.", "The company will open a plant in Mexico.", "d", 1)
    verify_one(f, _doc(), wl)
    assert f.status == PARTIAL and f.page == 2


def test_verify_catches_number_not_in_quote(wl):
    f = Finding("Market", "x", "y", "Sales fell 7%.", "Sales declined by 4% to EUR 612 million.", "d", 1)
    verify_one(f, _doc(), wl)
    assert f.status == UNVERIFIED
    assert any("7" in c for c in f.checks)


def test_verify_catches_invented_quote(wl):
    f = Finding("Market", "x", "y", "Prices up.", "Prices will rise sharply next year.", "d", 1)
    assert verify_one(f, _doc(), wl).status == UNVERIFIED


def test_verify_catches_entity_not_in_source(wl):
    f = Finding("Kestrel Machinery", "x", "y", "Sales fell 4%.", "Sales declined by 4% to EUR 612 million.", "d", 1)
    assert verify_one(f, _doc(), wl).status == UNVERIFIED


# ---------- LLM engine with a fake client ----------

class FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.messages = self

    def create(self, **kwargs):
        return SimpleNamespace(content=[SimpleNamespace(text=self.payload)])


def test_llm_output_is_verified_not_trusted(docs, wl):
    payload = json.dumps([
        {"entity": "Northwind Hydraulics", "theme": "Agriculture demand", "signal": "Results",
         "claim": "Northwind's agriculture sales fell 11%.",
         "quote": "Organic sales in the agriculture segment decreased by 11% as farmers continued to postpone tractor and combine purchases.",
         "page": 1},
        {"entity": "Northwind Hydraulics", "theme": "Agriculture demand", "signal": "Results",
         "claim": "Northwind's agriculture sales fell 15%.",
         "quote": "Organic sales in the agriculture segment decreased by 11% as farmers continued to postpone tractor and combine purchases.",
         "page": 1},
        {"entity": "Northwind Hydraulics", "theme": "Electrification", "signal": "Launch",
         "claim": "Northwind will stop making hydraulic pumps.",
         "quote": "Northwind will exit hydraulics entirely by 2030.", "page": 2},
    ])
    northwind = [d for d in docs if d.doc_id.startswith("northwind")]
    findings = verify_findings(llm_findings(northwind, wl, client=FakeClient(payload)), northwind, wl)
    # one chunk per document -> three findings
    assert [f.status for f in findings] == [VERIFIED, UNVERIFIED, UNVERIFIED]


def test_parse_items_tolerates_prose_around_json():
    assert parse_items('Here you go:\n[{"quote": "a"}]\nThanks') == [{"quote": "a"}]
    assert parse_items("no json here") == []


# ---------- history + end to end ----------

def test_mark_new_against_previous_run(tmp_path, docs, wl):
    findings = extract_findings(docs, wl)
    prev = tmp_path / "prev.json"
    prev.write_text(json.dumps({"findings": [{"key": findings[0].key}]}))
    assert mark_new(findings, prev) == len(findings) - 1
    assert findings[0].is_new is False


def test_cli_end_to_end(tmp_path):
    code = main(["run", "-i", str(DOCS), "-w", str(WATCHLIST), "-o", str(tmp_path), "--date", "2026-12-01"])
    assert code == 0
    brief = (tmp_path / "brief.md").read_text()
    assert brief.startswith("# Market Intelligence Brief - 2026-12-01")
    assert "## Top developments" in brief
    wb = load_workbook(tmp_path / "findings.xlsx")
    assert wb.sheetnames == ["Findings", "Theme x Entity", "Sources"]
    assert wb["Findings"].max_row > 5
    data = json.loads((tmp_path / "findings.json").read_text())
    assert all("key" in f for f in data["findings"])


# ---------- real-PDF noise (patterns seen in actual annual reports) ----------

@pytest.mark.parametrize("junk", [
    "EURm 2024 2025 Sale and acquisition of shares and other securities 1 3 Purchase of shares -2 Increase 1",
    "Sales Operational EBITA margin Sales Operational EBITA margin Sales Operational EBITA margin Danfoss",
    "Danfoss Saginomiya Sp. z.o.o. - 50% (joint venture) Elektronika S.A. - 50% (joint venture) Romania Danfoss S.r.l.",
    "36% Americas 40% Europe 24% Asia Pacific EUR 9.4b Global sales 39,353 Employees worldwide",
    "Contents 107 General basis for preparation of the sustainability statement 108 Consolidated ESG statement 109",
    "2 Baseline 2019 has been recalculated to include the acquisition of a company with eight factories.",
    "Share of sales: 34% Energy-efficient heating and cooling solutions for industrial applications.",
])
def test_table_and_layout_text_is_rejected(junk):
    from mibrief.extract import looks_like_prose
    assert not looks_like_prose(junk)


def test_real_sentences_are_kept():
    from mibrief.extract import looks_like_prose
    assert looks_like_prose("Global data center sales reached approximately 7% of our total sales, almost doubling year-on-year.")
    assert looks_like_prose("Sales increased 18% to a record $6.0 billion; organic sales increased 11.5%; acquisitions added 7%")


def test_same_deal_told_twice_is_one_story(wl):
    from mibrief.extract import _same_story
    a = Finding("Market", "M&A / portfolio", "Deal", "x", "We completed the acquisition of Filtration Group Corporation.", "d", 1)
    b = Finding("Market", "M&A / portfolio", "Deal", "x", "Margin includes expenses related to the Filtration Group acquisition.", "d", 2)
    assert _same_story(a, b, wl)


def test_generic_theme_is_only_a_fallback(tmp_path, wl):
    doc = Document("d", "Doc", "d.txt", [Page(1, "Coolline sales to data center customers doubled, and sales growth was strong across all regions.")])
    findings = extract_findings([doc], wl)
    assert findings and findings[0].theme == "Data centers"
