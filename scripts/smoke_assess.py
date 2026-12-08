"""Smoke test for assess.assess: one real tool loop on a made-up Costco 10-Q whose pillar
needs the prior quarter's figure, which is only reachable through the tools.
retrieval.py is stubbed (Workstream A). Uses Haiku unless SMOKE_MODEL is set.
Run from the repo root:  .venv/bin/python -m scripts.smoke_assess
"""
import os
import sys
import tempfile
import types

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "smoke.db")  # before imports
os.environ["MODEL_STRONG"] = os.getenv("SMOKE_MODEL", "claude-haiku-5-5")

from contextlib import closing  # noqa: E402

from thesis_monitor.schemas import FilingRecord, Pillar, Section  # noqa: E402

CIK = "0000909832"
NOW = Section(section_id="acc2:10Q-P1-I2", accession="acc2", form="10-Q", filing_date="2023-05-25",
              code="10Q-P1-I2", title="Part I Item 2 MD&A",
              text=("Membership fee income was $1,044 million, a 6% increase.\n\n"
                    "Our renewal rate was 92.7% in the U.S. and Canada and 90.4% worldwide.\n\n"
                    "Paid members totaled 68.1 million at the end of the quarter."),
              word_count=34)
PRIOR = Section(section_id="acc1:10Q-P1-I2", accession="acc1", form="10-Q", filing_date="2023-03-09",
                code="10Q-P1-I2", title="Part I Item 2 MD&A",
                text=("Membership fee income was $1,027 million.\n\n"
                      "Our renewal rate was 92.6% in the U.S. and Canada and 90.4% worldwide."),
                word_count=24)
ALL = {s.section_id: s for s in (NOW, PRIOR)}
FILINGS = [FilingRecord(accession="acc1", cik=CIK, form="10-Q", filing_date="2023-03-09", primary_doc="x"),
           FilingRecord(accession="acc2", cik=CIK, form="10-Q", filing_date="2023-05-25", primary_doc="x")]


def get_section(conn, section_id, as_of):
    s = ALL[section_id]
    if s.filing_date > as_of:
        raise PermissionError(section_id)
    return s


import thesis_monitor.retrieval as _R  # noqa: E402  real module; fake only the DB readers
vars(_R).update(
    filings_for=lambda conn, cik, as_of: [f for f in FILINGS if f.filing_date <= as_of],
    get_section=get_section,
    search_sections=lambda conn, cik, as_of, query, forms, n: [
        {"section_id": s.section_id, "form": s.form, "filing_date": s.filing_date, "title": s.title,
         "snippet": s.text[:600]} for s in ALL.values() if s.filing_date <= as_of][:n])

from thesis_monitor import config, db  # noqa: E402
from thesis_monitor.assess import assess  # noqa: E402

thesis_md = os.path.join(tmp, "thesis.md")
with open(thesis_md, "w") as f:
    f.write("Long Costco. Members renew at about 90% and the rate keeps edging up each quarter.")
pillar = Pillar(pillar_id="P1", statement="US and Canada renewal rate stays near 90% and does not fall quarter over quarter.",
                confirms_if="Renewal rate at or above the prior quarter's level.",
                breaks_if="Renewal rate falls below the prior quarter's level.",
                evidence_sources=["10-Q MD&A"], keywords=["renewal rate"])
row = {"thesis_id": "t1", "ticker": "COST", "cik": CIK, "thesis_date": "2023-01-01", "text_path": thesis_md}

with closing(db.connect()) as conn:
    db.init_db(conn)
    run_id = db.new_run_id("smoke")
    a, trace = assess(conn, row, pillar, "ON_TRACK", FILINGS[1], [NOW], run_id)
    n_calls = conn.execute("SELECT COUNT(*) FROM llm_calls WHERE run_id = ? AND ok = 1", (run_id,)).fetchone()[0]

print(f"model={config.MODEL_STRONG} api_calls={n_calls}")
print(f"{a.pillar_id} {a.verdict} ({a.confidence}, {a.criteria_met}): {a.rationale}")
for q in a.quotes:
    print(f'   [{q.section_id}] "{q.text}"')
print("tool trace:", trace)

assert a.pillar_id == "P1" and len(trace) <= config.ASSESS_MAX_TOOL_CALLS
assert a.verdict in ("ON_TRACK", "TO_REVIEW", "INVALIDATED", "NO_NEW_EVIDENCE", "UNCERTAIN")
norm = lambda t: " ".join(t.split())  # noqa: E731
for q in a.quotes:  # every quote must be copied from a document it could see
    assert q.section_id in ALL and norm(q.text) in norm(ALL[q.section_id].text), q
print("SMOKE TEST PASSED")
