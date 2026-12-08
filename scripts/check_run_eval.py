"""Check for eval/run_eval.py with no model calls. Needs labels_final.csv, the
frozen pillars and ingested filings in data/ (a thesis with no stored filings
would be fetched from EDGAR). Writes test rows under run id eval-check.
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
human = {("t", "P1", "Q1"): "INTACT", ("t", "P1", "Q2"): "WEAKENING",
         ("t", "P1", "Q3"): "WEAKENING", ("t", "P1", "Q4"): "BROKEN"}
agent = {("t", "P1", "Q1"): "NO_NEW_EVIDENCE", ("t", "P1", "Q2"): "WEAKENING",
         ("t", "P1", "Q3"): "NO_NEW_EVIDENCE", ("t", "P1", "Q4"): "UNCERTAIN"}
assert [R.statuses(agent)[("t", "P1", q)] for q in ("Q1", "Q2", "Q3", "Q4")] == \
    ["INTACT", "WEAKENING", "WEAKENING", "WEAKENING"]
# Raw labels match in 1 of 4 quarters; running status in 3 of 4 (only Q4's BROKEN is missed).
s = R.status_agreement(agent, human)
assert s["n"] == 4 and s["agreement"] == 0.75, s

# 2. Never-assessed pillar-quarters count as NO_NEW_EVIDENCE; `only` keeps chosen theses.
filled = R.fill_unassessed({("t", "P1", "Q2"): "BROKEN"}, list(human))
assert filled == {("t", "P1", "Q1"): "NO_NEW_EVIDENCE", ("t", "P1", "Q2"): "BROKEN",
                  ("t", "P1", "Q3"): "NO_NEW_EVIDENCE", ("t", "P1", "Q4"): "NO_NEW_EVIDENCE"}
assert R.only({("t", "P1", "Q1"): "X", ("u", "P1", "Q1"): "Y"}, {"u"}) == {("u", "P1", "Q1"): "Y"}

# 3. Per-item rows: one per labeled pillar-quarter, with labels, statuses and the assessed flag.
rows = R.per_item_rows(human, agent, human, {("t", "P1", "Q2")})
assert len(rows) == 4 and rows[1] == ["t", "P1", "Q2", "WEAKENING", "WEAKENING", "WEAKENING",
                                      "WEAKENING", "WEAKENING", "WEAKENING", 1], rows[1]

test_ids = {t.thesis_id for t in load_theses(split="test")}
n_labels = sum(1 for x in load_labels(EVAL_DIR / "labels_final.csv") if x.thesis_id in test_ids)

with tempfile.TemporaryDirectory() as d:
    # 4. Baseline only: its own folder, all five files, every labeled row scored, no agent column.
    out = R.run("test", "check", budget=0, baseline_only=True, limit=None, reports_dir=Path(d))
    assert out.name == "check-baseline-only"
    assert sorted(p.name for p in out.iterdir()) == \
        ["confusion.csv", "failures.csv", "metrics.json", "per_item.csv", "results.md"]
    m = json.loads((out / "metrics.json").read_text())
    assert m["agent"] is None and m["baseline"]["agreement"]["n"] == n_labels, m["baseline"]["agreement"]
    with (out / "per_item.csv").open() as f:
        assert sum(1 for _ in csv.DictReader(f)) == n_labels
    text = (out / "results.md").read_text()
    assert "| Checks where the tool gave the judges' answer | n/a |" in text and "## Per thesis" in text
    assert set(m["per_thesis"]) == test_ids and m["examples"] == []

    # 5. A $0 agent run finishes no thesis, so nothing is scored, for agent and baseline alike,
    #    instead of reading the unfinished theses as quiet quarters.
    out = R.run("test", "check", budget=0, baseline_only=False, limit=None, reports_dir=Path(d))
    m = json.loads((out / "metrics.json").read_text())
    assert m["scored_theses"] == [] and not any(p["scored"] for p in m["progress"].values())
    assert m["agent"]["agreement"]["n"] == 0 and m["baseline"]["agreement"]["n"] == 0
    print((out / "results.md").read_text())

print("CHECK PASSED")
