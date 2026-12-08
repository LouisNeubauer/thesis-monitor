"""Offline check for monitor.py: filing order, carry-forward history, trace storage,
skip/resume, failure isolation. route, assess, retrieval and verify are faked.
Run from the repo root:  .venv/bin/python -m scripts.check_monitor
"""
import json
import os
import sys
import tempfile
import types

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "check.db")  # before imports

from contextlib import closing  # noqa: E402

from thesis_monitor.schemas import Assessment, FilingRecord, Route, Section, VerifiedQuote  # noqa: E402

QUOTE = "Revenue grew 5% in the quarter."
FILINGS = [FilingRecord(accession=a, cik="1", form=fm, filing_date=d, primary_doc="x") for a, fm, d in [
    ("acc-c", "10-Q", "2023-08-01"), ("acc-a", "8-K", "2023-05-25"), ("acc-b", "10-Q", "2023-05-25"),
    ("acc-early", "10-K", "2022-12-01"), ("acc-late", "10-Q", "2024-02-01")]]
SECS = {f.accession: [Section(section_id=f"{f.accession}:MDA", accession=f.accession, form=f.form,
                              filing_date=f.filing_date, code="MDA", title="MD&A", text=QUOTE, word_count=6)]
        for f in FILINGS}
import thesis_monitor.retrieval as _R  # noqa: E402  real module; fake only the DB readers
vars(_R).update(
    filings_for=lambda conn, cik, as_of, start=None, as_of_accession=None: [f for f in FILINGS if f.filing_date <= as_of
                                                      and (start is None or f.filing_date >= start)],
    sections_for_filing=lambda conn, acc: SECS[acc],
    parse_quality_for=lambda conn, acc: "fallback" if acc == "acc-b" else "ok",
    get_section=lambda conn, sid, as_of, as_of_accession=None: SECS[sid.split(":")[0]][0])
sys.modules["thesis_monitor.verify"] = types.SimpleNamespace(verify_assessment=lambda conn, a: [
    VerifiedQuote(section_id=q.section_id, text=q.text, match_type="exact", char_offset=0, paragraph_no=1)
    for q in a.quotes])

from thesis_monitor import assess, db, monitor, route  # noqa: E402

log = []


def fake_route(filing, sections, pillars, run_id):
    log.append(("route", filing.accession, [p.pillar_id for p in pillars]))
    # P1 touched on every filing, P2 never
    return [Route(pillar_id=p.pillar_id, touched=p.pillar_id == "P1",
                  section_ids=[sections[0].section_id] if p.pillar_id == "P1" else [], reason="r")
            for p in pillars]


VERDICTS = {"acc-a": "ON_TRACK", "acc-b": "INVALIDATED", "acc-c": "NO_NEW_EVIDENCE"}


def fake_assess(conn, thesis, p, current, filing, routed, run_id):
    log.append(("assess", filing.accession, p.pillar_id, current))
    assert not conn.in_transaction, "assess must never run with an open write"
    if filing.accession == FAIL_ON:
        raise ValueError("boom")
    v = VERDICTS[filing.accession]
    quotes = [] if v == "NO_NEW_EVIDENCE" else [{"section_id": routed[0].section_id, "text": QUOTE}]
    if EXTRA_QUOTE and quotes:  # also quote an earlier filing, as a trend verdict does
        quotes.append({"section_id": EXTRA_QUOTE, "text": QUOTE})
    return Assessment(pillar_id=p.pillar_id, verdict=v, confidence="high", criteria_met="neither",
                      rationale="r", quotes=quotes), [{"tool": "search_sections", "args": {}, "n_results": 2}]


route.route, assess.assess = fake_route, fake_assess
FAIL_ON = "acc-b"
EXTRA_QUOTE = None

from thesis_monitor import selfcheck  # noqa: E402
CHECK_TO = None  # None: the fake self-check confirms the verdict; else the fields it changes
SEEN = []  # (accession, section ids shown, prior block) per self-check


def fake_self_check(p, current, filing, a, vq, reasons, sections, prior_block, run_id):
    log.append(("self_check", filing.accession, p.pillar_id, tuple(reasons)))
    SEEN.append((filing.accession, [s.section_id for s in sections], prior_block))
    return a if CHECK_TO is None else a.model_copy(update=CHECK_TO)


selfcheck.self_check = fake_self_check

with closing(db.connect()) as conn:
    db.init_db(conn)
    conn.executescript("""
        INSERT INTO theses (thesis_id, ticker, cik, thesis_date, text_path) VALUES ('t1','COST','1','2023-01-01','x');
        INSERT INTO pillars (pillar_uid, thesis_id, pillar_id, statement, confirms_if, breaks_if, approval_state)
          VALUES ('t1:P1','t1','P1','s','c','b','approved'), ('t1:P2','t1','P2','s','c','b','edited'),
                 ('t1:P3','t1','P3','s','c','b','rejected');
        INSERT INTO filings (accession, cik, form, filing_date, parse_quality)
          VALUES ('acc-b','1','10-Q','2023-05-25','fallback');""")

    # Run 1: acc-b's P1 fails; P2 of acc-b still finishes, then the run stops before acc-c
    monitor.run_timeline(conn, "t1", "2023-12-31", "run")
    assert [e[1] for e in log if e[0] == "route"] == ["acc-a", "acc-b"], log  # date, then accession
    assert all(e[2] == ["P1", "P2"] for e in log if e[0] == "route"), "rejected pillar never routed"
    fail = conn.execute("SELECT category, pillar_uid, accession FROM failures").fetchall()
    assert [tuple(f) for f in fail] == [("assess_error", "t1:P1", "acc-b")], [tuple(f) for f in fail]
    hist = conn.execute("SELECT accession, pillar_uid, new_status, assessment_id FROM status_history"
                        " ORDER BY id").fetchall()
    # P2 untouched: carried forward; P1 on acc-b missing (failed); acc-c not started
    assert [(h["accession"], h["pillar_uid"]) for h in hist] == [
        ("acc-a", "t1:P1"), ("acc-a", "t1:P2"), ("acc-b", "t1:P2")], [tuple(h) for h in hist]
    assert all(h["assessment_id"] is None for h in hist if h["pillar_uid"] == "t1:P2")
    tr = conn.execute("SELECT n_tool_calls, tool_trace, model FROM assessments LIMIT 1").fetchone()
    assert tr["n_tool_calls"] == 1 and json.loads(tr["tool_trace"])[0]["tool"] == "search_sections" and tr["model"]

    # Run 2 (resume): acc-b's P1 first, then acc-c sees acc-b's INVALIDATED as current status
    log.clear()
    FAIL_ON = None
    monitor.run_timeline(conn, "t1", "2023-12-31", "run")
    # acc-b's INVALIDATED on a fallback-parsed 10-Q gets exactly one self-check before it is applied
    assert log == [("route", "acc-b", ["P1"]), ("assess", "acc-b", "P1", "ON_TRACK"),
                   ("self_check", "acc-b", "P1", ("verdict INVALIDATED", "10-Q fell back to chunk parsing")),
                   ("route", "acc-c", ["P1", "P2"]), ("assess", "acc-c", "P1", "INVALIDATED")], log
    st = conn.execute("SELECT new_status FROM status_history WHERE accession='acc-b' AND pillar_uid='t1:P1'").fetchone()
    assert st["new_status"] == "INVALIDATED"  # confirmed by the self-check, so the status moves
    al = conn.execute("SELECT kind, needs_review, reason FROM alerts WHERE accession='acc-b'").fetchone()
    assert json.loads(al["reason"]) == ["verdict INVALIDATED", "10-Q fell back to chunk parsing",
                                        "self-check: confirmed INVALIDATED"], al["reason"]
    assert (al["kind"], al["needs_review"]) == ("status_change", 0)
    tr = conn.execute("SELECT n_tool_calls, tool_trace FROM assessments WHERE accession='acc-b'").fetchone()
    assert tr["n_tool_calls"] == 1 and json.loads(tr["tool_trace"])[-1]["tool"] == "self_check", tuple(tr)

    # Run 3: nothing left to do
    log.clear()
    monitor.run_timeline(conn, "t1", "2023-12-31", "run")
    assert log == [], log

    # A different run_id starts over; a router failure is recorded and the run goes on
    log.clear()
    real_route, route.route = route.route, lambda *a: (_ for _ in ()).throw(RuntimeError("api down"))
    monitor.run_timeline(conn, "t1", "2023-12-31", "eval1")
    route.route = real_route
    n = conn.execute("SELECT COUNT(*) FROM failures WHERE run_id='eval1' AND category='filing_error'").fetchone()[0]
    assert n == 1 and not conn.in_transaction, n  # stopped at the first failing filing

    # Review fixes. A second thesis on the same CIK and run_id is not skipped, and a pillar
    # approved later is assessed on filings already processed.
    conn.executescript("""
        INSERT INTO theses (thesis_id, ticker, cik, thesis_date, text_path) VALUES ('t2','COST','1','2023-01-01','x');
        INSERT INTO pillars (pillar_uid, thesis_id, pillar_id, statement, confirms_if, breaks_if, approval_state)
          VALUES ('t2:P1','t2','P1','s','c','b','approved'), ('t2:P2','t2','P2','s','c','b','approved'),
                 ('t2:P3','t2','P3','s','c','b','approved');""")
    log.clear()
    monitor.run_timeline(conn, "t2", "2023-12-31", "run")
    assert [e[1] for e in log if e[0] == "route"] == ["acc-a", "acc-b", "acc-c"], log
    conn.execute("UPDATE pillars SET approval_state = 'approved' WHERE pillar_uid = 't1:P3'")
    conn.commit()
    log.clear()
    monitor.run_timeline(conn, "t1", "2023-12-31", "run")
    assert [e[2] for e in log if e[0] == "route"] == [["P3"]] * 3, log

    # Touched with no usable section: the assessor gets the whole filing
    got = []
    route.route = lambda f, secs, ps, rid: [Route(pillar_id=p.pillar_id, touched=True, section_ids=["bogus"],
                                                  reason="r") for p in ps]
    assess.assess = lambda conn, th, p, cur, f, routed, rid: got.append(routed) or (_ for _ in ()).throw(ValueError("x"))
    monitor.run_timeline(conn, "t1", "2023-12-31", "fallback")
    assert got and got[0] == SECS["acc-a"], got

    # Budget is per call: spending from earlier calls does not block, $2 within one call stops it
    import uuid  # noqa: E402
    def pricey_route(f, secs, ps, rid):
        with conn:  # one Opus-sized call: $0.40 + $1.60
            conn.execute("INSERT INTO llm_calls (call_id, run_id, step, model, input_tokens, output_tokens, ok)"
                         " VALUES (?, ?, 'route', 'claude-opus-5-5', 100000, 80000, 1)", (uuid.uuid4().hex, rid))
        return fake_route(f, secs, ps, rid)
    assess.assess = fake_assess
    route.route = pricey_route
    log.clear()
    monitor.run_timeline(conn, "t1", "2023-12-31", "pricey")
    assert [e[1] for e in log if e[0] == "route"] == ["acc-a"], log  # stopped after $2
    assert abs(monitor.run_cost(conn, "pricey") - 2.0) < 1e-9
    log.clear()
    monitor.run_timeline(conn, "t1", "2023-12-31", "pricey")  # a new call gets a new $2
    assert [e[1] for e in log if e[0] == "route"] == ["acc-b"], log

    # A filing with no sections: no router call, carry forward, failure logged, no card
    route.route = fake_route
    SECS["acc-c"] = []
    log.clear()
    monitor.run_timeline(conn, "t1", "2023-12-31", "nosec")
    assert [e[1] for e in log if e[0] == "route"] == ["acc-a", "acc-b"], log
    assert conn.execute("SELECT COUNT(*) FROM alerts WHERE run_id='nosec' AND accession='acc-c'").fetchone()[0] == 0
    n_hist = conn.execute("SELECT COUNT(*) FROM status_history WHERE run_id='nosec' AND accession='acc-c'").fetchone()[0]
    assert n_hist == 3, n_hist  # every approved pillar carried forward
    assert conn.execute("SELECT COUNT(*) FROM failures WHERE run_id='nosec' AND category='no_sections'").fetchone()[0] == 1

    # A self-check that downgrades INVALIDATED to UNCERTAIN: one check, the status does not move, no card
    CHECK_TO = {"verdict": "UNCERTAIN"}
    log.clear()
    monitor.run_timeline(conn, "t1", "2023-12-31", "down")
    assert [e[1] for e in log if e[0] == "self_check"] == ["acc-b"], log
    st = conn.execute("SELECT new_status FROM status_history WHERE run_id='down' AND accession='acc-b'"
                      " AND pillar_uid='t1:P1'").fetchone()
    assert st["new_status"] == "ON_TRACK", st["new_status"]
    assert conn.execute("SELECT COUNT(*) FROM alerts WHERE run_id='down'").fetchone()[0] == 0

    # A self-check that softens INVALIDATED to TO_REVIEW moves the status, and the assessor's own
    # verdict is kept. The verdict also quotes an earlier filing, so that section is shown too,
    # and the self-check sees the prior assessments the assessor saw.
    CHECK_TO, EXTRA_QUOTE = {"verdict": "TO_REVIEW"}, "acc-early:MDA"
    VERDICTS["acc-c"] = "INVALIDATED"
    SECS["acc-c"] = [Section(section_id="acc-c:MDA", accession="acc-c", form="10-Q", filing_date="2023-08-01",
                             code="MDA", title="MD&A", text=QUOTE, word_count=6)]
    SEEN.clear()
    monitor.run_timeline(conn, "t1", "2023-12-31", "soft")
    row = conn.execute("SELECT verdict_raw, verdict_final, tool_trace FROM assessments WHERE run_id='soft'"
                       " AND accession='acc-b' AND pillar_uid='t1:P1'").fetchone()
    assert (row["verdict_raw"], row["verdict_final"]) == ("INVALIDATED", "TO_REVIEW"), tuple(row)
    entry = json.loads(row["tool_trace"])[-1]
    assert entry["first"]["verdict"] == "INVALIDATED" and entry["outcome"] == "self-check: INVALIDATED -> TO_REVIEW", entry
    al = conn.execute("SELECT new_status, reason FROM alerts WHERE run_id='soft' AND accession='acc-b'").fetchone()
    assert al["new_status"] == "TO_REVIEW" and json.loads(al["reason"])[-1] == "self-check: INVALIDATED -> TO_REVIEW"
    shown = {acc: (ids, prior) for acc, ids, prior in SEEN}
    assert shown["acc-b"][0] == ["acc-b:MDA", "acc-early:MDA"], shown
    assert "- 2023-05-25 10-Q: TO_REVIEW." in shown["acc-c"][1], shown["acc-c"][1]

    # A revision that is itself weak (a status change at low confidence) is held as UNCERTAIN
    CHECK_TO, EXTRA_QUOTE = {"verdict": "TO_REVIEW", "confidence": "low"}, None
    monitor.run_timeline(conn, "t1", "2023-12-31", "held")
    row = conn.execute("SELECT verdict_raw, verdict_final, tool_trace FROM assessments WHERE run_id='held'"
                       " AND accession='acc-b' AND pillar_uid='t1:P1'").fetchone()
    assert (row["verdict_raw"], row["verdict_final"]) == ("INVALIDATED", "UNCERTAIN"), tuple(row)
    assert json.loads(row["tool_trace"])[-1]["outcome"].endswith("held as UNCERTAIN")
    assert conn.execute("SELECT COUNT(*) FROM alerts WHERE run_id='held'").fetchone()[0] == 0

    # No run ever writes a review card
    assert conn.execute("SELECT COUNT(*) FROM alerts WHERE kind='review' OR needs_review=1").fetchone()[0] == 0
print("CHECK PASSED")
