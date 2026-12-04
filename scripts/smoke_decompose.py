"""Smoke test for decompose.decompose: one real call on the demo thesis, using Haiku
instead of the strong model to keep it cheap while building.
Run from the repo root:  .venv/bin/python -m scripts.smoke_decompose
"""
import os
import tempfile

# Set before imports: config reads these once. Throwaway DB; Haiku while building.
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "smoke.db")
os.environ["MODEL_STRONG"] = "claude-haiku-5-5"

from pathlib import Path  # noqa: E402

from thesis_monitor import db  # noqa: E402
from thesis_monitor.decompose import decompose  # noqa: E402
from thesis_monitor.schemas import Decomposition  # noqa: E402

text = Path("data/examples/demo_thesis.md").read_text()
d = decompose(text, ticker="COST", company="Costco Wholesale Corporation",
              thesis_date="2023-03-15", run_id=db.new_run_id("smoke"))

for p in d.pillars:
    print(f"{p.pillar_id} [{p.testability}] {p.statement}\n"
          f"   confirms_if: {p.confirms_if}\n   breaks_if:   {p.breaks_if}\n"
          f"   sources: {p.evidence_sources}\n   keywords: {p.keywords}")
print("untestable:", d.untestable_claims)

assert isinstance(d, Decomposition) and 3 <= len(d.pillars) <= 5
ids = [p.pillar_id for p in d.pillars]
assert len(set(ids)) == len(ids), f"duplicate pillar ids: {ids}"
assert all(p.confirms_if and p.breaks_if and p.evidence_sources for p in d.pillars)
# The thesis has a valuation/upside claim; rule 1 says it must land here, not as a pillar.
assert d.untestable_claims, "valuation claim should be untestable"
print("SMOKE TEST PASSED")
