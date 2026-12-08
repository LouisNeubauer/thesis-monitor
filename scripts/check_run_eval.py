"""Check for eval/run_eval.py with no model calls. Needs labels_final.csv, the
frozen pillars and ingested filings in data/ (a thesis with no stored filings
would be fetched from EDGAR). Writes test rows under run id eval-check, and
rewrites the automatic failure rows of run eval-v1 (same content each time).
Run from the repo root:  .venv/bin/python -m scripts.check_run_eval
"""
import csv
import json
import tempfile
from pathlib import Path

from eval import run_eval as R
from eval.dataset import EVAL_DIR, load_labels, load_theses

if not (EVAL_DIR / "labels_final.csv").exists():
    raise SystemExit("SKIPPED: check_run_eval needs the private eval data in data/private/eval/, which is not in the repo.")

# 1. Running status: NO_NEW_EVIDENCE and UNCERTAIN carry the last status forward.
human = {("t", "P1", "Q1"): "ON_TRACK", ("t", "P1", "Q2"): "TO_REVIEW",
         ("t", "P1", "Q3"): "TO_REVIEW", ("t", "P1", "Q4"): "INVALIDATED"}
agent = {("t", "P1", "Q1"): "NO_NEW_EVIDENCE", ("t", "P1", "Q2"): "TO_REVIEW",
         ("t", "P1", "Q3"): "NO_NEW_EVIDENCE", ("t", "P1", "Q4"): "UNCERTAIN"}
assert [R.statuses(agent)[("t", "P1", q)] for q in ("Q1", "Q2", "Q3", "Q4")] == \
    ["ON_TRACK", "TO_REVIEW", "TO_REVIEW", "TO_REVIEW"]
# Raw labels match in 1 of 4 quarters; running status in 3 of 4 (only Q4's INVALIDATED is missed).
s = R.status_agreement(agent, human)
assert s["n"] == 4 and s["agreement"] == 0.75, s

# 2. Never-assessed pillar-quarters count as NO_NEW_EVIDENCE; `only` keeps chosen theses.
filled = R.fill_unassessed({("t", "P1", "Q2"): "INVALIDATED"}, list(human))
assert filled == {("t", "P1", "Q1"): "NO_NEW_EVIDENCE", ("t", "P1", "Q2"): "INVALIDATED",
                  ("t", "P1", "Q3"): "NO_NEW_EVIDENCE", ("t", "P1", "Q4"): "NO_NEW_EVIDENCE"}
assert R.only({("t", "P1", "Q1"): "X", ("u", "P1", "Q1"): "Y"}, {"u"}) == {("u", "P1", "Q1"): "Y"}

# 3. Per-item rows: one per labeled pillar-quarter, with labels, statuses and the assessed flag.
rows = R.per_item_rows(human, agent, {("t", "P1", "Q2")})
assert len(rows) == 4 and rows[1] == ["t", "P1", "Q2", "TO_REVIEW", "TO_REVIEW",
                                      "TO_REVIEW", "TO_REVIEW", 1], rows[1]

with tempfile.TemporaryDirectory() as d:
    # 4. A $0 run under a new run id finishes no thesis, so nothing is scored, instead of
    #    reading the unfinished theses as quiet quarters. All five files are still written.
    out = R.run("test", "check", budget=0, limit=None, reports_dir=Path(d))
    assert sorted(p.name for p in out.iterdir()) == \
        ["confusion.csv", "failures.csv", "metrics.json", "per_item.csv", "results.md"]
    m = json.loads((out / "metrics.json").read_text())
    assert m["scored_theses"] == [] and not any(p["scored"] for p in m["progress"].values())
    assert m["agent"]["agreement"]["n"] == 0 and m["per_thesis"] == {} and m["examples"] == []
    text = (out / "results.md").read_text()
    assert "| Checks where Keystone gave the judges' answer | n/a |" in text and "## Per thesis" in text

    # 5. A $0 run under v1's name rewrites that report from the database, with no model call.
    #    Where run v1 is stored, every labeled row of the test theses is scored.
    out = R.run("test", "v1", budget=0, limit=None, reports_dir=Path(d))
    m = json.loads((out / "metrics.json").read_text())
    test_ids = {t.thesis_id for t in load_theses(split="test")}
    if set(m["scored_theses"]) == test_ids:
        n_labels = sum(1 for x in load_labels(EVAL_DIR / "labels_final.csv") if x.thesis_id in test_ids)
        with (out / "per_item.csv").open() as f:
            assert sum(1 for _ in csv.DictReader(f)) == n_labels == m["agent"]["agreement"]["n"]
    print((out / "results.md").read_text())

print("CHECK PASSED")
