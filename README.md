# market-intel-briefs

**Turn a folder of company reports into a one-page market intelligence brief, where every headline is checked against the original source.**

Strategy teams read a lot: quarterly reports, annual reports, investor presentations, trade press. The useful part is usually a handful of sentences per document: a cut outlook, a new plant, an acquisition, a shift in a key end market. I built this tool to find those sentences, organise them by theme and company, and attach a short "possible implication" for a specific company. It then **verifies every finding against the source before it can reach the summary.**

I focused on verification because AI summaries are fast but can be wrong in ways that are hard to spot: a number changes, a quote gets paraphrased, a page reference drifts. In this tool, a finding only counts as a headline if its evidence can be found word for word on the cited page.

```
reports (PDF / HTML / TXT)  ──►  extract findings  ──►  verify against source  ──►  brief.md
                                 (offline or LLM)       quote · page · numbers      findings.xlsx
                                                         · entity                    findings.json ──► next run marks NEW items
```

## What it does

| Step | Details |
|---|---|
| **Ingest** | PDFs (page by page), HTML pages and text files. Handles common PDF artefacts such as hyphenated line breaks, curly quotes and odd spacing. |
| **Extract** | **Offline engine (default):** scores each sentence by theme keywords, signal type (outlook, results, deal, launch, investment), numbers and named companies, then removes near-duplicates. **LLM engine (optional):** an Anthropic model writes short claims, and each one must include a verbatim quote and page. |
| **Tag** | Company (competitor / customer / own) and theme, for example *Electrification*, *Agriculture demand*, *Data centers* or *M&A*. It also adds a "possible implication" line from the watchlist. If a sentence like "The company said…" doesn't name anyone, it is linked to the last company named in the same paragraph. |
| **Verify** | ✔ The quote is on the cited page. ✔ Every number in the claim also appears in the quote. ✔ The named company is actually mentioned in the source. Findings are marked `VERIFIED`, `PARTIAL` (the quote was found on a different page or as a near match) or `UNVERIFIED`. Only verified findings become headlines. Everything else goes to **"Needs review"**. |
| **Track** | Each finding gets a stable key. Pass the previous run's `findings.json` with `--previous` and new developments are marked `NEW`, which is useful for weekly monitoring. |
| **Report** | `brief.md`: the top developments, a theme overview, a review list and sources. `findings.xlsx`: a filterable tracker colour-coded by verification status, plus a theme × company matrix and a sources sheet. |

## Quick start

```bash
git clone https://github.com/ahmedrezaDe/market-intel-briefs.git
cd market-intel-briefs
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# Demo on the bundled (fictional) sample documents
mibrief run -i examples/docs -w examples/demo_watchlist.toml -o examples/output

# Run the tests
pytest
```

The output is written to [`examples/output/`](examples/output). See [`brief.md`](examples/output/brief.md) for the generated brief.

> **About the sample data:** the three documents in `examples/docs` describe **invented companies with invented figures**. I wrote them so the demo and the tests run without downloading anything. To use the tool on real data, see below.

### On real public reports

```bash
# download public reports listed in a sources file
mibrief fetch -s sources/dps_public.toml -d data/raw

# build the brief with the real watchlist (hydraulics / off-highway market)
mibrief run -i data/raw -w watchlists/dps.toml -o out/2026-12

# a month later: only new developments are marked NEW
mibrief run -i data/raw -w watchlists/dps.toml -o out/2027-01 --previous out/2026-12/findings.json
```

### With an LLM (optional)

```bash
pip install -e ".[llm]"
export ANTHROPIC_API_KEY=...        # MIBRIEF_MODEL can override the model name
mibrief run -i data/raw -w watchlists/dps.toml -o out/llm --engine llm
```

The model's output is never trusted on its own. The tests include a case with a fake model that returns one correct claim, one claim with a changed number (11% → 15%) and one invented quote. Only the first is marked `VERIFIED`.

## Example output

**Real run:** [Danfoss 2025 annual report + press release and Parker Hannifin's Q1 FY2027 release](examples/real_danfoss/brief.md). I checked every headline against the PDFs.

**Demo documents:**

> 1. **Northwind Hydraulics · M&A / portfolio** (Deal) `NEW`
>    Northwind signed an agreement to acquire a 60% stake in a Finnish inverter specialist, strengthening its electrification software and power electronics capabilities.
>    *Possible implication:* Changes competitive landscape and portfolio breadth; assess overlap with our product lines and customers.
>    Source: Northwind Hydraulics - Q3 2026 Interim Report, p. 2
>
> 2. **Northwind Hydraulics · Agriculture demand** (Results) `NEW`
>    Organic sales in the agriculture segment decreased by 11% as farmers continued to postpone tractor and combine purchases.
>    …

## Configuring a watchlist

A watchlist is a small TOML file. You can monitor a different industry without changing any code:

```toml
[company]
name = "Danfoss Power Solutions"

[[entities]]
name = "Bosch Rexroth"
aliases = ["Rexroth"]
role = "competitor"

[[themes]]
name = "Electrification"
keywords = ["electrification", "electric", "battery", "inverter", "eDrive"]
implication = "Shifts content per machine from hydraulic toward electric drivetrain components."

[[signals]]
name = "Outlook / guidance"
keywords = ["outlook", "guidance", "expects", "forecast"]
```

`extends = "other.toml"` reuses the themes and signals from another watchlist. The demo watchlist uses this.

## Project structure

```
src/mibrief/
  ingest.py     PDF / HTML / text → pages
  text.py       normalisation, sentence splitting, number extraction
  watchlist.py  entities, themes, signals (TOML)
  extract.py    offline extractive engine
  llm.py        optional Anthropic engine (claims + verbatim quotes)
  verify.py     source verification
  history.py    NEW vs. already-seen findings
  report.py     Markdown, Excel and JSON output
  cli.py        `mibrief run` / `mibrief fetch`
tests/          27 tests: text handling, real-PDF noise, extraction, verification, fake-LLM, end-to-end
```

## Design decisions

- **Verification over fluency.** A brief that is right but plain is more useful than one that reads well but contains a wrong number. That is why the offline engine quotes sentences instead of paraphrasing them.
- **Implications are labelled as hypotheses.** They start a discussion, so the brief never presents them as conclusions.
- **Plain files as output.** Markdown can go into an email or wiki, Excel can be filtered and shared, and JSON keeps the history for the next run.

## Limitations and next steps

- Keyword scoring misses findings that are phrased indirectly. The LLM engine helps here, at the cost of an API call.
- Tables inside PDFs are read as text. A prose filter drops table rows, repeated column headers, tables of contents and footnotes, so figures that appear only in tables are not covered.
- Next: table extraction, a short "what changed since last month" section at the top, and a scheduled run that drops the brief into a shared folder.

## How I built it

I designed the pipeline and the verification rules myself, and I wrote the code with the help of AI coding assistants. I reviewed every module and covered the behaviour that matters with tests. That is the same way I'd use AI tools at work: for speed, with my own checks against the original sources.

## License

MIT
