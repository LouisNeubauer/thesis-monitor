"""Offline check (no API calls) for save_proposed/approve/reject and decompose_all.
Run from the repo root:  .venv/bin/python -m scripts.check_decompose
"""
import os
import sqlite3
import sys
import tempfile
import types

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "check.db")  # set before config is imported

from contextlib import closing  # noqa: E402

from thesis_monitor import db  # noqa: E402
from thesis_monitor.decompose import approve, reject, save_proposed  # noqa: E402
from thesis_monitor.schemas import Decomposition, Pillar  # noqa: E402


def pillar(i: int) -> Pillar:
    return Pillar(pillar_id=f"P{i}", statement=f"belief {i}", confirms_if="up", breaks_if="down",
                  evidence_sources=["10-Q MD&A"], keywords=["k"], testability="high")


FAKE = Decomposition(pillars=[pillar(1), pillar(2), pillar(3)], untestable_claims=["valuation"])

# --- save_proposed / approve / reject ---
with closing(db.connect()) as conn:
    db.init_db(conn)
    conn.execute("INSERT INTO theses (thesis_id, ticker, cik, thesis_date, text_path)"
                 " VALUES ('t1', 'COST', '0000909832', '2023-03-15', 'x.md')")
    save_proposed(conn, "t1", FAKE)
    state = lambda uid: conn.execute("SELECT * FROM pillars WHERE pillar_uid = ?", (uid,)).fetchone()  # noqa: E731
    assert [r["approval_state"] for r in conn.execute("SELECT * FROM pillars ORDER BY pillar_id")] == ["proposed"] * 3

    approve(conn, "t1:P1", None)
    assert state("t1:P1")["approval_state"] == "approved" and state("t1:P1")["approved_at"]

    approve(conn, "t1:P2", pillar(2).model_copy(update={"statement": "edited belief"}))
    r = state("t1:P2")
    assert r["approval_state"] == "edited" and r["statement"] == "edited belief"
    assert Pillar.model_validate_json(r["original_json"]).statement == "belief 2"  # edit log kept
    approve(conn, "t1:P2", None)  # re-approve with no new edits must keep the edit
    r = state("t1:P2")
    assert r["approval_state"] == "edited" and r["statement"] == "edited belief", dict(r)

    approve(conn, "t1:P3", pillar(3))  # passed back unchanged -> not an edit
    assert state("t1:P3")["approval_state"] == "approved"
    reject(conn, "t1:P3")
    assert state("t1:P3")["approval_state"] == "rejected" and state("t1:P3")["approved_at"] is None

    for bad in (lambda: approve(conn, "t1:P9", None), lambda: reject(conn, "nope")):
        try:
            bad()
            raise AssertionError("unknown pillar_uid should raise KeyError")
        except KeyError:
            pass
    try:
        save_proposed(conn, "t1", FAKE)
        raise AssertionError("second save_proposed should not overwrite approvals")
    except sqlite3.IntegrityError:
        conn.rollback()
print("save_proposed / approve / reject: OK")

# --- decompose() renumbers ids, with the LLM call stubbed ---
from thesis_monitor import decompose as dmod  # noqa: E402

real_call = dmod.llm.call_structured
dmod.llm.call_structured = lambda **kw: Decomposition(
    pillars=[pillar(2), pillar(2).model_copy(update={"pillar_id": "Pillar 1"}), pillar(2)])
assert [p.pillar_id for p in dmod.decompose("t", "X", "X Co", "2023-01-01", "r").pillars] == ["P1", "P2", "P3"]
dmod.llm.call_structured = real_call
print("decompose renumbering: OK")

# --- decompose_all, with resolve_cik and the LLM call stubbed ---
sys.modules["thesis_monitor.filings"] = types.SimpleNamespace(
    resolve_cik=lambda ticker: ("0000909832", "Costco Wholesale Corporation"))
import scripts.decompose_all as da  # noqa: E402

calls = []


def fake_decompose(*a):
    """Like the real one: llm._log_call writes on its own connection (lock check)."""
    from thesis_monitor import llm
    llm._log_call("check", "decompose", "fake", None, 1, None)
    calls.append(a)
    return FAKE


da.decompose = fake_decompose
jsonl = os.path.join(tmp, "theses.jsonl")
thesis_md = os.path.join(tmp, "thesis.md")
with open(thesis_md, "w") as f:
    f.write("Costco renewal rates stay near 90%.")
with open(jsonl, "w") as f:
    f.write('{"thesis_id": "cost_2023", "ticker": "COST", "thesis_date": "2023-03-15", '
            '"window_end": "2024-03-15", "text_path": "' + thesis_md + '", "split": "dev"}\n')
    f.write('{"thesis_id": "bad_split", "ticker": "COST", "thesis_date": "2023-03-15", '
            '"text_path": "' + thesis_md + '", "split": "Test"}\n')
    f.write('{"thesis_id": "missing", "ticker": "XYZ", "thesis_date": "2023-01-01", '
            '"text_path": "does/not/exist.md", "split": "test"}\n')
da.main(jsonl)
da.main(jsonl)  # rerun: cost_2023 skipped, no second LLM call
assert len(calls) == 1 and calls[0][2] == "Costco Wholesale Corporation", calls
with closing(db.connect()) as conn:
    n = conn.execute("SELECT COUNT(*) FROM pillars WHERE thesis_id = 'cost_2023'").fetchone()[0]
    orphan = conn.execute("SELECT COUNT(*) FROM theses WHERE thesis_id = 'missing'").fetchone()[0]
assert n == 3 and orphan == 0, (n, orphan)  # failed thesis left no half-written row
print("decompose_all: OK")
print("CHECK PASSED")
