"""Download and store a ticker's filings for a date window.

    python scripts/ingest.py --ticker AAPL --start 2023-06-15 --end 2024-06-15

Safe to re-run: cached documents are not downloaded again and rows are
replaced, not duplicated.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from thesis_monitor import db, filings  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--start", required=True, help="ISO date, e.g. 2023-06-15")
    ap.add_argument("--end", required=True, help="ISO date, e.g. 2024-06-15")
    args = ap.parse_args()

    conn = db.connect()
    db.init_db(conn)

    cik, company = filings.resolve_cik(args.ticker)
    count = filings.ingest(conn, args.ticker, args.start, args.end)

    n_sections = conn.execute(
        "SELECT COUNT(*) FROM sections WHERE cik = ?", (cik,)
    ).fetchone()[0]
    print(f"{args.ticker} ({company}, CIK {cik}): "
          f"{count} filings in window, {n_sections} sections stored")

    # Anything that did not parse cleanly is worth seeing now rather than
    # discovering mid-run: monitor.py escalates pillars whose evidence came
    # from a fallback parse.
    poor = conn.execute(
        "SELECT accession, form, filing_date, parse_quality FROM filings "
        "WHERE cik = ? AND parse_quality != 'ok' ORDER BY filing_date",
        (cik,),
    ).fetchall()
    if poor:
        print(f"\n{len(poor)} filing(s) did not parse cleanly:")
        for row in poor:
            print(f"  {row['filing_date']}  {row['form']:<6} "
                  f"{row['accession']}  {row['parse_quality']}")
    else:
        print("all filings parsed cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
