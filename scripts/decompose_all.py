"""Propose pillars for every thesis in theses.jsonl (docs/spec.md 7) and save them as
'proposed' for analyst approval. Skips theses that already have pillars, so a rerun
never overwrites approvals or pays for the same call twice.
Run from the repo root:  .venv/bin/python -m scripts.decompose_all [path/to/theses.jsonl]
"""
import json
import sys
from contextlib import closing
from pathlib import Path

from thesis_monitor import db
from thesis_monitor.decompose import decompose, save_proposed


def main(theses_path: str = "data/private/eval/theses.jsonl") -> None:
    # Workstream A module; imported here so this file loads before filings.py exists.
    from thesis_monitor.filings import resolve_cik

    if not Path(theses_path).exists():
        raise SystemExit(f"{theses_path} not found. The eval theses are private and not in the repo. "
                         "To try the agent on public files, run: python -m scripts.run_demo")
    run_id = db.new_run_id("decompose")
    with closing(db.connect()) as conn:
        db.init_db(conn)
        for line in Path(theses_path).read_text().splitlines():
            if not line.strip():
                continue
            t = json.loads(line)
            tid = t["thesis_id"]
            if conn.execute("SELECT 1 FROM pillars WHERE thesis_id = ?", (tid,)).fetchone():
                print(f"{tid}: already has pillars, skipped")
                continue
            # text_path is relative to theses.jsonl; store the resolved path so assess.py finds it.
            text_path = str(Path(theses_path).parent / t["text_path"])
            try:
                text = Path(text_path).read_text()  # fail on a bad path before any write
                cik, company = resolve_cik(t["ticker"])
                conn.execute(
                    # Only a duplicate thesis_id is ignored; a bad split still fails
                    # here, before the paid LLM call.
                    "INSERT INTO theses (thesis_id, ticker, cik, company_name, thesis_date,"
                    " window_end, text_path, split) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(thesis_id) DO NOTHING",
                    (tid, t["ticker"], cik, company, t["thesis_date"], t.get("window_end"),
                     text_path, t.get("split")),
                )
                # Commit now: llm.py logs the call on its own connection, and an open
                # write here would lock it out ("database is locked") after the paid call.
                # A thesis row without pillars is fine; a rerun retries it.
                conn.commit()
                d = decompose(text, t["ticker"], company, t["thesis_date"], run_id)
                save_proposed(conn, tid, d)
            except Exception as e:  # one bad thesis should not stop the other five
                conn.rollback()
                print(f"{tid}: FAILED {e!r}")
                continue
            print(f"{tid}: {len(d.pillars)} pillars proposed, "
                  f"{len(d.untestable_claims)} untestable claims")
    print(f"run_id={run_id}")


if __name__ == "__main__":
    main(*sys.argv[1:])
