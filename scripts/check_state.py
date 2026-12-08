"""Offline check for state.py: status rules, escalation rules, alerts and the card line.
Run from the repo root:  .venv/bin/python -m scripts.check_state
"""
import json
import os
import sys
import tempfile
import types

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "check.db")  # before imports

from contextlib import closing  # noqa: E402

from thesis_monitor.schemas import Assessment, FilingRecord, Section, VerifiedQuote  # noqa: E402

import thesis_monitor.retrieval as _R  # noqa: E402  real module; fake only the DB readers
vars(_R).update(
    get_section=lambda conn, sid, as_of: Section(section_id=sid, accession="a", form="10-Q", filing_date="d",
                                                  code="c", title="Part I Item 2 MD&A", text="", word_count=0))

from thesis_monitor import db, state  # noqa: E402

UID, RUN = "t1:P2", "run"
day = iter(f"{2024 + m // 12}-{m % 12 + 1:02d}-01" for m in range(100))


def filing(form="10-Q"):
    d = next(day)
    return FilingRecord(accession=f"acc-{d}", cik="1", form=form, filing_date=d, primary_doc="x")


def A(verdict, confidence="high"):
    return Assessment(pillar_id="P2", verdict=verdict, confidence=confidence, criteria_met="neither",
                      rationale="r", quotes=[])


def good(f):
    return [VerifiedQuote(section_id=f"{f.accession}:MDA", text="We repurchased 341,000 shares.",
                          match_type="exact", char_offset=10, paragraph_no=3)]


GOOD = [VerifiedQuote(section_id="a:MDA", text="We repurchased 341,000 shares.", match_type="exact",
                      char_offset=10, paragraph_no=3)]
BAD = [VerifiedQuote(section_id="a:MDA", text="made up", match_type="none", char_offset=None, paragraph_no=None)]

with closing(db.connect()) as conn:
    db.init_db(conn)
    conn.executescript("""
        INSERT INTO theses (thesis_id, ticker, cik, thesis_date, text_path) VALUES ('t1','X','1','2024-01-01','x');
        INSERT INTO pillars (pillar_uid, thesis_id, pillar_id, statement, confirms_if, breaks_if)
          VALUES ('t1:P2','t1','P2','s','c','b');""")

    def apply(a, vq=None, form="10-Q", pq="ok"):
        """check_reasons (would the agent self-check this?) then apply; r['why'] holds the reasons."""
        f = filing(form)
        vq = good(f) if vq is None else vq
        why = state.check_reasons(conn, UID, a, vq, f, RUN, pq)
        return f, {**state.apply_assessment(conn, UID, a, vq, f, RUN, pq), "why": why}

    def alert(r):
        return conn.execute("SELECT * FROM alerts WHERE alert_id = ?", (r["alert_id"],)).fetchone()

    assert state.current_status(conn, UID, RUN) == "ON_TRACK"  # initial status

    # ON_TRACK verdict on ON_TRACK status: no change, no alert, no self-check
    _, r = apply(A("ON_TRACK"))
    assert (r["old"], r["new"], r["alert_id"], r["why"]) == ("ON_TRACK", "ON_TRACK", None, []), r

    # INVALIDATED with a verified quote: status change and card; INVALIDATED triggers a self-check
    f, r = apply(A("INVALIDATED"))
    al = alert(r)
    assert r["new"] == "INVALIDATED" and al["kind"] == "status_change" and al["needs_review"] == 0
    assert al["card_line"] == (f'P2 INVALIDATED (was ON_TRACK). 10-Q filed {f.filing_date}, Part I Item 2 MD&A, para 3: '
                               '"We repurchased 341,000 shares.". Confidence: high. Suggested action: Review position.'), al["card_line"]
    assert r["why"] == ["verdict INVALIDATED"] and json.loads(al["reason"]) == [], (r["why"], al["reason"])
    assert state.current_status(conn, UID, RUN) == "INVALIDATED"

    # NO_NEW_EVIDENCE carries status forward; no alert
    _, r = apply(A("NO_NEW_EVIDENCE"), vq=[])
    assert (r["new"], r["alert_id"]) == ("INVALIDATED", None), r

    # Hysteresis: INVALIDATED -> ON_TRACK at medium confidence becomes TO_REVIEW
    _, r = apply(A("ON_TRACK", "medium"))
    assert r["new"] == "TO_REVIEW" and "Re-read thesis assumption" in alert(r)["card_line"], r
    # ...and TO_REVIEW -> ON_TRACK is a normal move; low confidence triggers a self-check
    _, r = apply(A("ON_TRACK", "low"))
    assert r["new"] == "ON_TRACK" and r["why"] == ["status change at low confidence"], r

    # Rule 1: a moving verdict with no verified quote becomes UNCERTAIN, status carries,
    # and no card is written (the failed quote triggers a self-check instead)
    _, r = apply(A("INVALIDATED"), vq=BAD)
    row = conn.execute("SELECT verdict_raw, verdict_final FROM assessments WHERE assessment_id = ?",
                       (r["assessment_id"],)).fetchone()
    assert (row["verdict_raw"], row["verdict_final"], r["new"]) == ("INVALIDATED", "UNCERTAIN", "ON_TRACK")
    assert r["alert_id"] is None and r["why"] == ["verdict INVALIDATED", "a quote failed verification"], r

    # UNCERTAIN twice in a row triggers a self-check
    _, r = apply(A("UNCERTAIN"), vq=[])
    assert r["why"] == ["UNCERTAIN twice in a row"] and r["alert_id"] is None, r

    # Parse fallback on a 10-K/A triggers a self-check; on an 8-K it does not
    _, r = apply(A("NO_NEW_EVIDENCE"), vq=[], form="10-K/A", pq="fallback")
    assert r["why"] == ["10-K/A fell back to chunk parsing"] and r["alert_id"] is None, r
    _, r = apply(A("NO_NEW_EVIDENCE"), vq=[], form="8-K", pq="fallback")
    assert r["why"] == [] and r["alert_id"] is None, r
    # No review card is ever written
    assert conn.execute("SELECT COUNT(*) FROM alerts WHERE kind = 'review' OR needs_review = 1").fetchone()[0] == 0

    # History and quotes are written; nothing left uncommitted
    n_hist = conn.execute("SELECT COUNT(*) FROM status_history WHERE pillar_uid = ?", (UID,)).fetchone()[0]
    n_quotes = conn.execute("SELECT COUNT(*) FROM evidence_quotes").fetchone()[0]
    assert n_hist == 9 and n_quotes == 5 and not conn.in_transaction, (n_hist, n_quotes)

    # The one exception to hysteresis: INVALIDATED -> ON_TRACK at high confidence goes straight back
    apply(A("INVALIDATED"))
    _, r = apply(A("ON_TRACK", "high"))
    assert (r["old"], r["new"]) == ("INVALIDATED", "ON_TRACK"), r

    # Review fixes: a verified quote from an OLDER filing cannot move the status or name the card
    _, r = apply(A("INVALIDATED"), vq=GOOD)  # GOOD's section is from accession "a", not this filing
    assert r["new"] == "ON_TRACK" and r["why"] == ["verdict INVALIDATED"] and r["alert_id"] is None, r  # raw INVALIDATED checks
    # INVALIDATED with no quotes at all still triggers a self-check
    _, r = apply(A("INVALIDATED"), vq=[])
    assert "verdict INVALIDATED" in r["why"] and r["alert_id"] is None, r
    # A quote too short to prove anything ("5%") cannot move the status, and it triggers a self-check
    f = filing()
    short = [VerifiedQuote(section_id=f"{f.accession}:MDA", text="5%", match_type="exact",
                           char_offset=0, paragraph_no=1)]
    why = state.check_reasons(conn, UID, A("TO_REVIEW"), short, f, RUN, "ok")
    r = state.apply_assessment(conn, UID, A("TO_REVIEW"), short, f, RUN, "ok")
    assert r["new"] == r["old"] and r["alert_id"] is None, r
    assert "a quote is too short to count as evidence" in why, why
    # paragraph 0 is kept on the card
    f0 = filing()
    q0 = VerifiedQuote(section_id=f"{f0.accession}:MDA", text="q", match_type="exact", char_offset=0, paragraph_no=0)
    assert ", para 0:" in state.card_line("P2", "ON_TRACK", "INVALIDATED", f0, q0, "T", "high")
    # a failure before writing leaves nothing behind and no open transaction
    sys.modules["thesis_monitor.retrieval"].get_section = lambda *a: 1 / 0
    before = conn.execute("SELECT COUNT(*) FROM assessments").fetchone()[0]
    try:
        apply(A("TO_REVIEW"))
        raise AssertionError("should raise")
    except ZeroDivisionError:
        pass
    assert conn.execute("SELECT COUNT(*) FROM assessments").fetchone()[0] == before and not conn.in_transaction

    # Runs are separate: another run starts from ON_TRACK
    assert state.current_status(conn, UID, "other") == "ON_TRACK"
print("CHECK PASSED")
