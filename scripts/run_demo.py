"""Public sample input and output: run the whole agent on our own Costco demo thesis
(docs/examples/demo_thesis.md) and write reports/demo/demo.md.

Ingests one year of COST filings, proposes pillars, approves them unchanged (as an
analyst accepting the proposal would), replays every filing, and records the pillars,
every alert card and the final statuses. Reruns resume and reuse the pillars.

Run from the repo root:  .venv/bin/python -m scripts.run_demo [--budget 5]
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone

from eval.dataset import window_end_for
from thesis_monitor import db, monitor, retrieval
from thesis_monitor.config import REPO_ROOT
from thesis_monitor.decompose import approve, decompose, save_proposed
from thesis_monitor.filings import ingest, resolve_cik

THESIS_ID = "demo_cost_2023"
TICKER = "COST"
THESIS_DATE = "2023-03-15"
THESIS_PATH = REPO_ROOT / "docs" / "examples" / "demo_thesis.md"
RUN_ID = "demo-cost"
OUT = REPO_ROOT / "reports" / "demo" / "demo.md"


def main(budget: float, report_only: bool = False) -> None:
    window_end = window_end_for(THESIS_DATE)
    with closing(db.connect()) as conn:
        db.init_db(conn)
        if report_only:  # rebuild demo.md from the database: no network, no model calls
            row = conn.execute("SELECT cik FROM theses WHERE thesis_id = ?", (THESIS_ID,)).fetchone()
            if row is None:
                raise SystemExit("No demo run in the database yet. Run without --report-only first.")
            cik = row["cik"]
        else:
            cik = _run(conn, budget, window_end)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(report(conn, cik, window_end))
    print(f"wrote {OUT}")


def _run(conn, budget: float, window_end: str) -> str:
    """Ingest, propose and approve pillars, replay the filings. Returns the company's cik."""
    text = THESIS_PATH.read_text()
    cik, company = resolve_cik(TICKER)
    # Always ingest: it is idempotent and cached, and fills any gap a stopped run left.
    ingest(conn, TICKER, THESIS_DATE, window_end)
    with conn:  # committed before the model call; llm.py logs on its own connection
        conn.execute("INSERT INTO theses (thesis_id, ticker, cik, company_name, thesis_date, window_end,"
                     " text_path, split) VALUES (?, ?, ?, ?, ?, ?, ?, 'demo') ON CONFLICT(thesis_id) DO NOTHING",
                     (THESIS_ID, TICKER, cik, company, THESIS_DATE, window_end, str(THESIS_PATH)))
    if not conn.execute("SELECT 1 FROM pillars WHERE thesis_id = ?", (THESIS_ID,)).fetchone():
        if budget - monitor.run_cost(conn, RUN_ID) <= 0:  # the cap covers decompose too
            raise SystemExit(f"budget ${budget:.2f} used up before decompose")
        d = decompose(text, TICKER, company, THESIS_DATE, RUN_ID)
        save_proposed(conn, THESIS_ID, d)
        print(f"proposed {len(d.pillars)} pillars; untestable: {d.untestable_claims}")
    for (uid,) in conn.execute("SELECT pillar_uid FROM pillars WHERE thesis_id = ? AND approval_state = 'proposed'",
                               (THESIS_ID,)).fetchall():
        approve(conn, uid, None)

    monitor.BUDGET_USD = budget - monitor.run_cost(conn, RUN_ID)  # whole demo, across reruns
    if monitor.BUDGET_USD > 0:
        monitor.run_timeline(conn, THESIS_ID, until=window_end, run_id=RUN_ID)
    else:
        print(f"budget ${budget:.2f} used up; rerun with a higher --budget")
    return cik


def report(conn, cik: str, window_end: str) -> str:
    # Only monitored pillars, as monitor.py does; a rejected pillar was never assessed.
    pillars = conn.execute("SELECT * FROM pillars WHERE thesis_id = ? AND approval_state IN ('approved','edited')"
                           " ORDER BY pillar_id", (THESIS_ID,)).fetchall()
    filings = retrieval.filings_for(conn, cik, as_of=window_end, start=THESIS_DATE)
    forms = {f.accession: f.form for f in filings}
    wanted = {p["pillar_uid"] for p in pillars}
    done = sum(1 for f in filings if wanted and wanted <= monitor._done_pillars(conn, RUN_ID, f.accession))
    alerts = conn.execute("SELECT * FROM alerts WHERE run_id = ? AND kind = 'status_change'"  # old review rows hidden
                          " ORDER BY as_of, created_at", (RUN_ID,)).fetchall()
    final = {}
    for r in conn.execute("SELECT pillar_uid, new_status FROM status_history WHERE run_id = ? ORDER BY as_of, id",
                          (RUN_ID,)):
        final[r["pillar_uid"]] = r["new_status"]
    # Pillars that some filing actually rated; the others only show the starting status.
    rated = {r[0] for r in conn.execute("SELECT DISTINCT pillar_uid FROM assessments WHERE run_id = ?"
                                        " AND verdict_final IN ('ON_TRACK','TO_REVIEW','INVALIDATED')", (RUN_ID,))}
    models = [r[0] for r in conn.execute("SELECT DISTINCT model FROM llm_calls WHERE run_id = ?", (RUN_ID,))]
    n_assess = conn.execute("SELECT COUNT(*) FROM assessments WHERE run_id = ?", (RUN_ID,)).fetchone()[0]

    lines = [
        "# Demo: the Costco thesis, end to end",
        "",
        f"Sample input and output for the whole agent. The input is [our demo thesis](../../docs/examples/demo_thesis.md) "
        f"on Costco, dated {THESIS_DATE}, which we wrote for testing. The output below comes from replaying "
        f"Costco's SEC filings from that date to {window_end}. Written by `scripts/run_demo.py` on "
        f"{datetime.now(timezone.utc):%Y-%m-%d}; models: {', '.join(models)}.",
        "",
        f"Filings processed: {done} of {len(filings)}. Assessments: {n_assess}. "
        f"Cost: ${monitor.run_cost(conn, RUN_ID):.2f}.",
        "",
        "## Pillars proposed by the agent",
        "",
        "The script approves the proposal as is; in the app the analyst edits or rejects pillars first. "
        "Only approved pillars are monitored.",
        "",
        "| Pillar | Approval | Statement | What would prove it right | What would prove it wrong |",
        "|---|---|---|---|---|",
        *[f"| {p['pillar_id']} | {p['approval_state']} | {_cell(p['statement'])} | {_cell(p['confirms_if'])} | "
          f"{_cell(p['breaks_if'])} |" for p in pillars],
        *(["", "No approved pillars, so nothing was monitored."] if not pillars else []),
        "",
        "## What the analyst would have seen",
        "",
        "Every alert card in date order. A card appears only when a status changes; the agent re-checks a "
        "weak verdict itself before it moves a status. Quotes are checked word for word against the filing "
        "and shown as stored; a quote with `|` in it is a table row.",
        "",
        *[f"- {a['as_of']} {forms.get(a['accession'], '')}: {_line(a['card_line'])}" for a in alerts],
        *(["- No alerts: no pillar changed status."] if not alerts else []),
        "",
        "## Status at the end of the window",
        "",
        *[f"- {p['pillar_id']}: {final.get(p['pillar_uid'], 'ON_TRACK')}"
          + ("" if p["pillar_uid"] in rated else " (starting status; no filing in the window bore on it)")
          for p in pillars],
        "",
    ]
    # notes.md holds hand-written reading notes; appending it keeps them through regeneration.
    notes = OUT.parent / "notes.md"
    return "\n".join(lines) + (f"\n{notes.read_text()}" if notes.exists() else "")


def _line(text: str) -> str:
    """One line, text unchanged: quotes must stay word for word."""
    return " ".join((text or "").split())


def _cell(text: str) -> str:
    """For a markdown table cell, where a `|` would break the row."""
    return _line(text).replace("|", "/")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--budget", type=float, default=2.0, help="USD cap for the whole demo, decompose included")
    ap.add_argument("--report-only", action="store_true",
                    help="rebuild reports/demo/demo.md from the database: no network, no model calls")
    a = ap.parse_args()
    main(a.budget, a.report_only)
