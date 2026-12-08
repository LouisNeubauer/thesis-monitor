"""Fill in the other notable items (notable.py, Tool_Changes item 10) for the six demo positions,
without rerunning the monitor.

The demo runs were made with NOTABLE_ITEMS off, so the "Other notable disclosures" section of
docs/demo/keystone.html is empty. This reads every 10-K, 10-Q and 8-K in each position's window
once with the fast model and stores the verified items under their own run id (NOTES_RUN), so
the eval-v1 and demo-cost runs, and their cost figures, stay exactly as they are.
scripts/build_demo_html.py then picks the items up.

Run from the repo root (needs the database and ANTHROPIC_API_KEY in .env):
    .venv/bin/python -m scripts.backfill_notable --dry-run   # count the calls, no model calls
    .venv/bin/python -m scripts.backfill_notable             # about $0.002 per filing on the fast model
    .venv/bin/python -m scripts.build_demo_html
Reruns skip the filings already done.
"""
import argparse
from contextlib import closing

from eval.dataset import window_end_for
from scripts.build_demo_html import NOTES_RUN, POSITIONS
from thesis_monitor import db, monitor, notable, retrieval


def main(dry_run: bool, budget: float) -> None:
    with closing(db.connect()) as conn:
        notable.ensure_table(conn)
        for thesis_id, _run in POSITIONS:
            t = monitor._thesis(conn, thesis_id)
            start, end = t["thesis_date"], t["window_end"] or window_end_for(t["thesis_date"])
            pillars = monitor._approved_pillars(conn, thesis_id)
            filings = [f for f in retrieval.filings_for(conn, t["cik"], as_of=end, start=start)
                       if f.form.startswith(notable.FORMS)]
            found = 0
            for f in filings:
                if dry_run:
                    continue
                if monitor.run_cost(conn, NOTES_RUN) >= budget:  # stop once the budget is reached
                    raise SystemExit(f"Budget of ${budget:.2f} reached. Rerun to continue where it stopped.")
                sections = retrieval.sections_for_filing(conn, f.accession)
                if not sections or retrieval.parse_quality_for(conn, f.accession) == "failed":
                    continue  # nothing to read, as in monitor.py
                try:
                    items = notable.note_filing(conn, thesis_id, f, sections, pillars, NOTES_RUN)
                except Exception as e:  # an API error or invalid output: skip this filing, keep going
                    print(f"{thesis_id} {f.accession}: skipped ({e})")
                    continue
                found += len(items or [])
            print(f"{thesis_id}: {len(filings)} filings in the window" + ("" if dry_run else f", {found} new items kept"))
        if not dry_run:
            print(f"Spent ${monitor.run_cost(conn, NOTES_RUN):.2f} in total on run {NOTES_RUN}.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="count the filings, make no model calls")
    ap.add_argument("--budget", type=float, default=3.0, help="stop once this many USD are spent (default 3)")
    a = ap.parse_args()
    main(a.dry_run, a.budget)
