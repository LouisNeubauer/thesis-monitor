"""End-to-end smoke test: run_timeline over two made-up Costco 10-Qs with real route and
assess calls (Haiku). retrieval.py and verify.py are stubbed (Workstream A).
Run from the repo root:  .venv/bin/python -m scripts.smoke_monitor
"""
import os
import sys
import tempfile
import types

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "smoke.db")  # before imports
os.environ["MODEL_STRONG"] = "claude-haiku-5-5"

from contextlib import closing  # noqa: E402

from thesis_monitor.schemas import FilingRecord, Section, VerifiedQuote  # noqa: E402

CIK = "0000909832"
FILINGS = [FilingRecord(accession="acc1", cik=CIK, form="10-Q", filing_date="2023-05-25", primary_doc="x"),
           FilingRecord(accession="acc2", cik=CIK, form="10-Q", filing_date="2023-08-24", primary_doc="x")]
TEXT = {
    "acc1": [("10Q-COVER", "Cover page", "FORM 10-Q. Costco Wholesale Corporation. Quarterly report."),
             ("10Q-P1-I2", "Part I Item 2 MD&A",
              "Membership fee income increased 6%.\n\nOur renewal rate was 92.7% in the U.S. and Canada.\n\n"
              "Merchandise gross margin decreased four basis points.")],
    "acc2": [("10Q-COVER", "Cover page", "FORM 10-Q. Costco Wholesale Corporation. Quarterly report."),
             ("10Q-P1-I2", "Part I Item 2 MD&A",
              "Membership fee income increased 2%.\n\nOur renewal rate was 89.1% in the U.S. and Canada, "
              "down from 92.7% last quarter.\n\nMerchandise gross margin was flat.")],
}
SECS = {a: [Section(section_id=f"{a}:{c}", accession=a, form="10-Q",
                    filing_date=next(f.filing_date for f in FILINGS if f.accession == a),
                    code=c, title=t, text=x, word_count=len(x.split())) for c, t, x in rows]
        for a, rows in TEXT.items()}
ALL = {s.section_id: s for ss in SECS.values() for s in ss}


def get_section(conn, sid, as_of, as_of_accession=None):
    s = ALL[sid]
    if s.filing_date > as_of:
        raise PermissionError(sid)
    return s


def verify_assessment(conn, a):  # stand-in for verify.py: whitespace-normalized substring
    norm = lambda t: " ".join(t.split())  # noqa: E731
    return [VerifiedQuote(section_id=q.section_id, text=q.text,
                          match_type="exact" if q.section_id in ALL and q.text in ALL[q.section_id].text
                          else "normalized" if q.section_id in ALL and norm(q.text) in norm(ALL[q.section_id].text)
                          else "none", char_offset=0, paragraph_no=2) for q in a.quotes]


import thesis_monitor.retrieval as _R  # noqa: E402  real module; fake only the DB readers
vars(_R).update(
    filings_for=lambda conn, cik, as_of, start=None, as_of_accession=None: [f for f in FILINGS if f.filing_date <= as_of
                                                      and (start is None or f.filing_date >= start)],
    sections_for_filing=lambda conn, acc: SECS[acc], get_section=get_section,
    parse_quality_for=lambda conn, acc: "ok",
    search_sections=lambda conn, cik, as_of, q, forms, n: [
        {"section_id": s.section_id, "form": s.form, "filing_date": s.filing_date, "title": s.title,
         "snippet": s.text[:600]} for s in ALL.values() if s.filing_date <= as_of and "COVER" not in s.section_id][:n])
sys.modules["thesis_monitor.verify"] = types.SimpleNamespace(verify_assessment=verify_assessment)

from thesis_monitor import db, monitor  # noqa: E402

thesis_md = os.path.join(tmp, "t.md")
with open(thesis_md, "w") as f:
    f.write("Long Costco: members renew at over 90% in the U.S. and Canada, and merchandise margins stay low.")

with closing(db.connect()) as conn:
    db.init_db(conn)
    conn.execute("INSERT INTO theses (thesis_id, ticker, cik, thesis_date, text_path) VALUES "
                 "('cost', 'COST', ?, '2023-03-15', ?)", (CIK, thesis_md))
    conn.executemany(
        "INSERT INTO pillars (pillar_uid, thesis_id, pillar_id, statement, confirms_if, breaks_if, keywords,"
        " approval_state) VALUES (?, 'cost', ?, ?, ?, ?, ?, 'approved')",
        [("cost:P1", "P1", "US and Canada renewal rate stays above 90%.",
          "Reported US and Canada renewal rate at or above 90%.", "Reported US and Canada renewal rate below 90%.",
          '["renewal rate"]'),
         ("cost:P2", "P2", "Merchandise gross margin stays low; management does not raise it.",
          "Merchandise margin flat or down.", "Management discloses a plan to raise merchandise margin.",
          '["gross margin", "merchandise margin"]')])
    conn.commit()

    monitor.run_timeline(conn, "cost", "2023-12-31", "smoke")

    hist = conn.execute("SELECT accession, pillar_uid, old_status, new_status FROM status_history ORDER BY id").fetchall()
    fails = conn.execute("SELECT detail FROM failures").fetchall()
    calls = conn.execute("SELECT step, COUNT(*) n FROM llm_calls GROUP BY step").fetchall()
    print("history:", [tuple(h) for h in hist])
    print("llm calls:", {c["step"]: c["n"] for c in calls})
    assert not fails, [f["detail"] for f in fails]
    assert len(hist) == 4, "every pillar gets a history row on every filing"
    p1_after = [h["new_status"] for h in hist if h["pillar_uid"] == "cost:P1"]
    assert p1_after[-1] in ("INVALIDATED", "TO_REVIEW"), f"renewal fell to 89.1%: {p1_after}"
print("SMOKE TEST PASSED")
