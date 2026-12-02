from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from .extract import extract_findings
from .fetch import fetch_sources
from .history import mark_new
from .ingest import load_documents
from .report import write_all
from .verify import verify_findings
from .watchlist import load_watchlist


def run(args: argparse.Namespace) -> int:
    wl = load_watchlist(args.watchlist)
    docs = load_documents(args.input)
    if not docs:
        print(f"No readable documents in {args.input}")
        return 1

    if args.engine == "llm":
        from .llm import llm_findings

        findings = llm_findings(docs, wl)
    else:
        findings = extract_findings(docs, wl)

    verify_findings(findings, docs, wl)
    new = mark_new(findings, args.previous)
    paths = write_all(args.out, findings, docs, wl, top=args.top, run_date=args.date)

    status = Counter(f.status for f in findings)
    print(f"{len(docs)} documents -> {len(findings)} findings ({new} new)")
    print("  " + ", ".join(f"{k.lower()}: {v}" for k, v in sorted(status.items())))
    for kind, path in paths.items():
        print(f"  {kind:<8} {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mibrief", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="build a brief from a folder of documents")
    p_run.add_argument("--input", "-i", required=True, help="folder with PDF/TXT/MD/HTML files")
    p_run.add_argument("--watchlist", "-w", required=True, help="watchlist .toml")
    p_run.add_argument("--out", "-o", default="out", help="output folder")
    p_run.add_argument("--engine", choices=["extractive", "llm"], default="extractive")
    p_run.add_argument("--previous", help="findings.json from an earlier run (marks NEW items)")
    p_run.add_argument("--top", type=int, default=10, help="headline items in the brief")
    p_run.add_argument("--date", help="report date (default: today)")
    p_run.set_defaults(func=run)

    p_fetch = sub.add_parser("fetch", help="download sources listed in a sources.toml")
    p_fetch.add_argument("--sources", "-s", required=True)
    p_fetch.add_argument("--dest", "-d", default="data/raw")
    p_fetch.set_defaults(func=lambda a: 0 if fetch_sources(a.sources, a.dest) else 1)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
