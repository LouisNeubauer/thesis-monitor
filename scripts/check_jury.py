"""Offline check for scripts/label_jury.py (no API calls). Needs the eval theses,
frozen pillars and ingested filings in data/.
Run from the repo root:  .venv/bin/python -m scripts.check_jury
"""
import csv
import tempfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

from eval.dataset import load_labels, quarter_bounds
from scripts import label_jury as J
from thesis_monitor import db, retrieval

if not (J.EVAL_DIR / "pillars_frozen.jsonl").exists():
    raise SystemExit("SKIPPED: check_jury needs the private eval data in data/private/eval/, which is not in the repo.")

with closing(db.connect()) as conn:
    rows = J.load_rows(conn, J.EVAL_DIR)
    assert len(rows) == 80 and all(t["split"] == "test" for t, _, _ in rows), len(rows)

    # 1. Masking: no company, brand or person term survives in any pack or pillar text.
    # 2. Point in time: every filing in a pack is dated inside its quarter.
    # 3. Event items (8-K 1.01, 1.02, 5.02) are always in the pack.
    # 4. The judges' text never carries the human-only filing key.
    empty, words, events = 0, [], 0
    for t, p, q in rows:
        mask = J.masker(t["mask_terms"], t["ticker"])
        pack, fmap = J.build_pack(conn, t, p, q, mask)
        text = pack + J.pillar_prompt(p, mask)
        for term in t["mask_terms"]:
            assert not J._term_pattern(term).search(text), (t["thesis_id"], p["pillar_id"], q, term)
        start, end = next((s, e) for name, s, e in quarter_bounds(t["thesis_date"]) if name == q)
        for fid, f in fmap.items():
            assert start <= f.filing_date < end, (f.accession, f.filing_date, q)
            if any(s.code in J.EVENT_CODES for s in retrieval.sections_for_filing(conn, f.accession)):
                assert f"--- {fid} (" in pack, (t["thesis_id"], p["pillar_id"], q, fid)
                events += 1
        if t["ticker"] == "NWSA":
            assert len(fmap) < 15, f"buyback 8-Ks not filtered: {len(fmap)} filings"
        assert "Filing key" not in pack and "Filing key" in J.human_pack(pack, fmap)
        empty += "(No passage" in pack
        words.append(len(pack.split()))
    assert max(words) <= J.PACK_WORDS + 50, max(words)
    print(f"packs: 80 built, masked, in-quarter; {events} event filings kept; {empty} with no keyword "
          f"passage; median {sorted(words)[40]} words, max {max(words)}")

# 5. Masking details: company terms share [COMPANY], brands get one placeholder per family,
#    and masking before chunking means a name can't be split across two chunks.
m = J.masker(["News Corporation", "News Corp", "NWSA", "REA Group", "REA", "Dow Jones"], "NWSA")
assert m("News Corp owns REA Group; REA’s rival is not Dow Jones.") == \
    "[COMPANY] owns [NAME-1]; [NAME-1]’s rival is not [NAME-2]."
assert m("AREA and READ stay") == "AREA and READ stay"  # whole tokens only
straddle = "w " * (J.CHUNK_WORDS - 1) + "Dow Jones reported"
assert not any("Dow" in c or "Jones" in c for c in J._chunks(m(straddle)))

# 6. Evidence ids: loose judge answers still map to the right filing.
fmap = {"F2": SimpleNamespace(accession="acc-2")}
assert [J.accession_for(x, fmap) for x in ("F2", "f2", "F2 (8-K)", "F9", "")] == ["acc-2"] * 3 + ["", ""]

# 7. Voting rules.
assert J.tally(["ON_TRACK"] * 3) == ("ON_TRACK", "unanimous")
assert J.tally(["ON_TRACK", "ON_TRACK", "TO_REVIEW"]) == ("ON_TRACK", "majority")
assert J.tally(["ON_TRACK", "ON_TRACK", "INVALIDATED"]) == (None, "minority_invalidated")
assert J.tally(["INVALIDATED", "INVALIDATED", "ON_TRACK"]) == ("INVALIDATED", "majority")
assert J.tally(["ON_TRACK", "TO_REVIEW", "INVALIDATED"]) == (None, "split")

# 8. Queue: disputed rows plus a fixed audit sample, no jury labels shown, both labelers used.
fake = [{"thesis_id": f"t{i % 5}", "pillar_id": f"P{i % 4 + 1}", "quarter": f"Q{i % 4 + 1}",
         "jury_label": "" if i < 6 else "ON_TRACK", "evidence_accession": "", "evidence_note": "",
         "pack": f"p{i}.md", "queue": ""} for i in range(80)]
q1 = J.make_queue([dict(r) for r in fake])
q2 = J.make_queue([dict(r) for r in fake])
assert len(q1) == 6 + J.AUDIT_N and q1 == q2
assert not any("jury_label" in r or "votes" in r for r in q1)
assert {r["labeler"] for r in q1} == set(J.LABELERS)

# 9. Merge: human labels override, jury fills the rest, output loads; it refuses a
#    queue with a blank row and a jury file that doesn't cover every expected row.
with tempfile.TemporaryDirectory() as d:
    out = Path(d)
    jury = [{"thesis_id": "t1", "pillar_id": "P1", "quarter": q, "jury_label": lab, "status": "",
             "votes": "", "pack": "", "evidence_accession": "", "evidence_note": "", "queue": qu}
            for q, lab, qu in [("Q1", "ON_TRACK", "audit"), ("Q2", "", "disputed"),
                               ("Q3", "TO_REVIEW", ""), ("Q4", "ON_TRACK", "audit")]]
    expected = {("t1", "P1", q) for q in ("Q1", "Q2", "Q3", "Q4")}
    J._write(out / "jury_labels.csv", list(jury[0]), [list(r.values()) for r in jury])
    human = [["t1", "P1", "Q1", "ON_TRACK", "", "", "2"], ["t1", "P1", "Q2", "INVALIDATED", "", "", "3"],
             ["t1", "P1", "Q4", "TO_REVIEW", "", "", "2"]]
    J._write(out / "human_queue.csv", J.TEMPLATE_COLS, human)
    n, agree, audit = J.merge(out, out / "labels_final.csv", expected)
    assert (n, agree, audit) == (4, 1, 2), (n, agree, audit)
    final = {r.quarter: r.label for r in load_labels(out / "labels_final.csv")}
    assert final == {"Q1": "ON_TRACK", "Q2": "INVALIDATED", "Q3": "TO_REVIEW", "Q4": "TO_REVIEW"}
    with (out / "labels_final.csv").open() as f:
        assert [r["source"] for r in csv.DictReader(f)] == ["human", "human", "jury", "human"]
    for bad_expected, bad_human in [(expected | {("t1", "P2", "Q1")}, human), (expected, human[:2])]:
        J._write(out / "human_queue.csv", J.TEMPLATE_COLS, bad_human)
        try:
            J.merge(out, out / "labels_final.csv", bad_expected)
            raise AssertionError("merge accepted incomplete input")
        except ValueError:
            pass

# 10. Jury-only merge: a disputed 2-of-3 row takes the majority and its evidence, every
#     row is marked "jury", and a 3-way split is refused.
with tempfile.TemporaryDirectory() as d:
    out = Path(d)
    jury = [{"thesis_id": "t1", "pillar_id": "P1", "quarter": q, "jury_label": lab, "status": "",
             "votes": votes, "pack": "", "evidence_accession": "", "evidence_note": "", "queue": ""}
            for q, lab, votes in [("Q1", "ON_TRACK", "ON_TRACK/ON_TRACK/ON_TRACK"),
                                  ("Q2", "", "TO_REVIEW/INVALIDATED/TO_REVIEW")]]
    expected = {("t1", "P1", "Q1"), ("t1", "P1", "Q2")}
    J._write(out / "jury_labels.csv", list(jury[0]), [list(r.values()) for r in jury])
    votes = [["t1", "P1", "Q2", j, lab, acc, "q", "r", J.MODEL, "h"]
             for j, lab, acc in [("short_seller", "TO_REVIEW", "acc-w"), ("portfolio_manager", "INVALIDATED", "acc-b"),
                                 ("forensic_accountant", "TO_REVIEW", "acc-w2")]]
    J._write(out / "votes.csv", J.VOTE_COLS, votes)
    n, resolved = J.merge_jury_only(out, out / "labels_final.csv", expected)
    assert (n, resolved) == (2, 1), (n, resolved)
    with (out / "labels_final.csv").open() as f:
        final = {r["quarter"]: (r["label"], r["evidence_accession"], r["source"]) for r in csv.DictReader(f)}
    assert final == {"Q1": ("ON_TRACK", "", "jury"), "Q2": ("TO_REVIEW", "acc-w", "jury")}, final
    jury[1]["votes"] = "ON_TRACK/TO_REVIEW/INVALIDATED"
    J._write(out / "jury_labels.csv", list(jury[0]), [list(r.values()) for r in jury])
    try:
        J.merge_jury_only(out, out / "labels_final.csv", expected)
        raise AssertionError("jury-only merge accepted a 3-way split")
    except ValueError:
        pass

print("CHECK PASSED")
