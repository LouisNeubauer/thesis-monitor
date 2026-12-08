"""Build docs/demo/keystone.html, the clickable analyst interface, from the database.

Exports the six positions (the Costco demo run and the five eval-v1 theses) as JSON and
puts them, with the Costco demo thesis, into docs/demo/keystone.template.html.
Needs the eval runs and data/private/ (the thesis files), so it only runs on our machines.

Run from the repo root:  .venv/bin/python -m scripts.build_demo_html
"""
import json
import re
import sqlite3
from pathlib import Path

from eval.dataset import quarter_bounds, quarter_of, window_end_for
from thesis_monitor import compare, notable, preview, retrieval
from thesis_monitor.config import REPO_ROOT

DB = REPO_ROOT / "data" / "thesis_monitor.db"
TEMPLATE = REPO_ROOT / "docs" / "demo" / "keystone.template.html"
OUT = REPO_ROOT / "docs" / "demo" / "keystone.html"
THESIS = REPO_ROOT / "docs" / "examples" / "demo_thesis.md"
POSITIONS = [  # (thesis_id, run_id)
    ("ftre_2023", "eval-v1"), ("etsy_2024", "eval-v1"), ("penn_2024", "eval-v1"),
    ("nwsa_2023", "eval-v1"), ("demo_cost_2023", "demo-cost"), ("gddy_2023", "eval-v1"),
]
NOTES_RUN = "notable-v1"  # where scripts/backfill_notable.py stores the other notable items
CARD = re.compile(r'^P\d+ \w+ \(was \w+\)\. (?:\w[\w/-]*) filed \S+?, (.+?): "', re.S)
NAMES = {"FTRE": "Fortrea", "ETSY": "Etsy", "PENN": "PENN Entertainment", "NWSA": "News Corp", "COST": "Costco", "GDDY": "GoDaddy"}
WORDS = re.compile(r"(breaks|confirms)_if(?: (?:condition|criterion|test))?", re.I)


def plain(text: str) -> str:
    """Replace the code's field names with the wording the page uses."""
    def say(m):
        words = '"prove it ' + ("wrong" if m.group(1).lower() == "breaks" else "right") + '" condition'
        return 'The ' + words if m.group(0)[0].isupper() else words
    return WORDS.sub(say, text)


def export() -> list[dict]:
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    book = []
    for tid, run in POSITIONS:
        t = con.execute("SELECT * FROM theses WHERE thesis_id = ?", (tid,)).fetchone()
        start, end = t["thesis_date"], t["window_end"] or window_end_for(t["thesis_date"])
        head = (REPO_ROOT / t["text_path"]).read_text().splitlines()[0].lstrip("# ")
        filings = [{"accession": f.accession, "form": f.form, "filing_date": f.filing_date}
                   for f in retrieval.filings_for(con, t["cik"], as_of=end, start=start)]
        forms = {f["accession"]: f["form"] for f in filings}
        pillars = []
        for p in con.execute("SELECT * FROM pillars WHERE thesis_id = ? AND approval_state IN ('approved','edited') ORDER BY pillar_id", (tid,)):
            hist = con.execute("SELECT as_of, accession, old_status, new_status FROM status_history WHERE run_id = ? AND pillar_uid = ?"
                               " AND changed = 1 ORDER BY as_of, id", (run, p["pillar_uid"])).fetchall()
            verdicts = [r[0] for r in con.execute("SELECT verdict_final FROM assessments WHERE run_id = ? AND pillar_uid = ?", (run, p["pillar_uid"]))]
            pillars.append({"id": p["pillar_id"], "statement": p["statement"], "confirms": p["confirms_if"], "breaks": p["breaks_if"],
                            "status": hist[-1]["new_status"] if hist else "ON_TRACK",
                            "history": [{"date": h["as_of"], "from": h["old_status"], "to": h["new_status"], "form": forms.get(h["accession"], "")} for h in hist],
                            "rated": sum(v in ("ON_TRACK", "TO_REVIEW", "INVALIDATED") for v in verdicts),
                            "nne": sum(v == "NO_NEW_EVIDENCE" for v in verdicts), "checks": len(verdicts)})
        alerts = []
        for a in con.execute("SELECT a.* FROM alerts a JOIN pillars p ON p.pillar_uid = a.pillar_uid WHERE a.run_id = ? AND p.thesis_id = ?"
                             " AND a.kind = 'status_change'"  # no review requests since the self-check
                             " ORDER BY a.as_of, a.created_at", (run, tid)):
            asm = con.execute("SELECT * FROM assessments WHERE run_id = ? AND pillar_uid = ? AND accession = ? ORDER BY created_at DESC",
                              (run, a["pillar_uid"], a["accession"])).fetchone()
            q = con.execute("SELECT q.text, q.section_id, q.paragraph_no, s.title FROM evidence_quotes q LEFT JOIN sections s ON s.section_id = q.section_id"
                            " WHERE q.assessment_id = ? AND q.match_type != 'none' ORDER BY q.rowid", (asm["assessment_id"],)).fetchall()
            m = CARD.match(a["card_line"] or "")
            loc = m.group(1) if m else (f"{q[0]['title']}, para {q[0]['paragraph_no']}" if q and q[0]["title"] else "")
            act = (a["card_line"] or "").split("Suggested action: ")[-1].rstrip(".")
            alerts.append({"key": a["alert_id"][:10], "pillar": a["pillar_uid"].split(":")[1], "from": a["old_status"], "to": a["new_status"],
                           "kind": a["kind"], "review": False, "date": a["as_of"], "form": forms.get(a["accession"], ""),
                           "loc": loc, "accession": a["accession"], "quotes": [r["text"] for r in q][:3],
                           # source preview: the filing text around each quote, quote marked
                           "previews": [preview.quote_preview(con, r["section_id"], r["text"], a["as_of"]) for r in q][:3], "conf": asm["confidence"], "action": act,
                           "reading": plain(asm["rationale"] or "")})
        n_assess = {r[0]: r[1] for r in con.execute("SELECT a.accession, COUNT(*) FROM assessments a JOIN pillars p ON p.pillar_uid = a.pillar_uid"
                                                     " WHERE a.run_id = ? AND p.thesis_id = ? GROUP BY a.accession", (run, tid))}
        alert_acc = {}
        for a in con.execute("SELECT a.accession, a.alert_id FROM alerts a JOIN pillars p ON p.pillar_uid = a.pillar_uid WHERE a.run_id = ? AND p.thesis_id = ?"
                             " AND a.kind = 'status_change'", (run, tid)):
            alert_acc.setdefault(a[0], []).append(a[1][:10])
        quarters = [{"name": n, "start": s, "end": e,
                     "forms": [f["form"] for f in filings if quarter_of(start, f["filing_date"]) == n]} for n, s, e in quarter_bounds(start)]
        book.append({"id": tid, "ticker": t["ticker"], "cik": t["cik"], "company": NAMES[t["ticker"]], "start": start, "end": end, "source": "Our own demo thesis, written for testing" if run == "demo-cost" else head.split(" - ", 1)[-1],
                     "pillars": pillars, "alerts": alerts, "quarters": quarters,
                     "filings": [[f["filing_date"], f["form"], n_assess.get(f["accession"], 0), alert_acc.get(f["accession"], []), f["accession"]]
                                 for f in filings],
                     "riskDiffs": risk_diffs(con, t["cik"], filings),
                     # other notable items (item 10): from runs made with NOTABLE_ITEMS=1,
                     # else from scripts/backfill_notable.py, which stores them under NOTES_RUN
                     "notable": [{"date": n["filing_date"], "form": n["form"], "accession": n["accession"],
                                  "items": [{"headline": i["headline"], "quote": i["quote"], "section": i["section"]} for i in n["items"]]}
                                 for n in (notable.notes_for(con, tid, run) or notable.notes_for(con, tid, NOTES_RUN))]})
    return book


def _cut(text: str, n: int = 480) -> str:
    """Shorten a paragraph for the page, at a word boundary."""
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


def risk_diffs(con, cik: str, filings: list[dict]) -> list[dict]:
    """Risk-factor changes of each 10-K/10-Q against the latest earlier one (compare.py), only where something changed."""
    out = []
    for f in filings:
        r = compare.compare_risk_factors(con, cik, f["accession"], as_of=f["filing_date"])
        if not r or not (r["n_added"] or r["n_removed"] or r["n_reworded"]):
            continue
        out.append({"date": r["filing_date"], "form": r["form"], "accession": r["accession"],
                    "prevDate": r["prev_date"], "prevForm": r["prev_form"], "updatesOnly": r["updates_only"],
                    "n": [r["n_added"], r["n_removed"], r["n_reworded"]],
                    "added": [_cut(p) for p in r["added"][:4]], "removed": [_cut(p) for p in r["removed"][:4]],
                    "reworded": [_cut(x["after"]) for x in r["reworded"][:4]]})
    return out


def js(value) -> str:
    """JSON for a <script> block; '</' would end the block early."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def main() -> None:
    book = export()
    page = TEMPLATE.read_text()
    assert page.count("__BOOK__") == 1 and page.count("__THESIS__") == 1, "template placeholders missing"
    OUT.write_text(page.replace("__BOOK__", js(book)).replace("__THESIS__", js(THESIS.read_text())))
    for b in book:
        print(f"{b['ticker']}: {len(b['pillars'])} pillars, {len(b['alerts'])} cards, {len(b['filings'])} filings")
    print(f"wrote {OUT.relative_to(REPO_ROOT)} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
