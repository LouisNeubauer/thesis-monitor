"""Smoke test for selfcheck.self_check: one real model call on a real INVALIDATED verdict from
the v1 eval. Reads the local DB read-only (needs data/thesis_monitor.db from ingest and the
eval run); the call itself is logged to a temporary DB. Uses Haiku unless SMOKE_MODEL is set.
Run from the repo root:  .venv/bin/python -m scripts.smoke_selfcheck
"""
import os
import sqlite3
import tempfile

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "smoke.db")  # llm.py logs here, not to the real DB
os.environ["MODEL_STRONG"] = os.getenv("SMOKE_MODEL", "claude-haiku-5-5")

import json  # noqa: E402
from contextlib import closing  # noqa: E402

from thesis_monitor import config, db, monitor, selfcheck, verify  # noqa: E402
from thesis_monitor.schemas import Assessment, FilingRecord, Pillar, Quote, Section  # noqa: E402

REAL_DB = config.REPO_ROOT / "data" / "thesis_monitor.db"
RUN = "smoke-selfcheck"
BUDGET_USD = 2.0

real = sqlite3.connect(f"file:{REAL_DB}?mode=ro", uri=True)
real.row_factory = sqlite3.Row
row = real.execute("SELECT * FROM assessments WHERE run_id = 'eval-v1' AND verdict_raw = 'INVALIDATED'"
                   " ORDER BY as_of, rowid LIMIT 1").fetchone()
assert row, "no INVALIDATED verdict from run eval-v1 in the local DB"
p = real.execute("SELECT * FROM pillars WHERE pillar_uid = ?", (row["pillar_uid"],)).fetchone()
pillar = Pillar(pillar_id=p["pillar_id"], statement=p["statement"], confirms_if=p["confirms_if"],
                breaks_if=p["breaks_if"], evidence_sources=json.loads(p["evidence_sources"] or "[]"),
                keywords=json.loads(p["keywords"] or "[]"))
f = real.execute("SELECT * FROM filings WHERE accession = ?", (row["accession"],)).fetchone()
filing = FilingRecord(accession=f["accession"], cik=f["cik"], form=f["form"], filing_date=f["filing_date"],
                      primary_doc="x")
quotes = [Quote(section_id=q["section_id"], text=q["text"]) for q in real.execute(
    "SELECT section_id, text FROM evidence_quotes WHERE assessment_id = ? ORDER BY rowid", (row["assessment_id"],))]
a = Assessment(pillar_id=pillar.pillar_id, verdict="INVALIDATED", confidence=row["confidence"],
               criteria_met=row["criteria_met"], rationale=row["rationale"], quotes=quotes)
sections = [Section(**{k: s[k] for k in Section.model_fields}) for s in real.execute(
    "SELECT * FROM sections WHERE accession = ? ORDER BY rowid", (filing.accession,))]
cited = [s for s in sections if s.section_id in {q.section_id for q in quotes}] or sections
old = real.execute("SELECT old_status FROM status_history WHERE assessment_id = ?",
                   (row["assessment_id"],)).fetchone()["old_status"]

vq = verify.verify_assessment(real, a)
print(f"{row['pillar_uid']} on {filing.form} {filing.filing_date}: v1 said INVALIDATED (status was {old})")
out = selfcheck.self_check(pillar, old, filing, a, vq, ["verdict INVALIDATED"], cited, "(none)", RUN)

# The output is a valid Assessment for this pillar, and every quote it gives is in the filing.
assert isinstance(out, Assessment) and out.pillar_id == pillar.pillar_id, out
checked = verify.verify_assessment(real, out)
assert all(q.match_type in ("exact", "normalized") for q in checked), [(q.text, q.match_type) for q in checked]
if out.verdict in ("ON_TRACK", "TO_REVIEW", "INVALIDATED"):
    assert any(q.section_id.startswith(filing.accession + ":") for q in checked), "moving verdict cites no quote from this filing"

with closing(db.connect()) as conn:
    cost = monitor.run_cost(conn, RUN)
assert cost < BUDGET_USD, cost
print(f"self-check ({config.MODEL_STRONG}): {out.verdict}, confidence {out.confidence}")
print(f"rationale: {out.rationale}")
for q in checked:
    print(f'  [{q.section_id}] "{q.text}" ({q.match_type})')
print(f"cost ${cost:.4f}")
print("SMOKE PASSED")
