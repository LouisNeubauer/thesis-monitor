"""Analyst notes and past rulings (Tool_Changes items 1, 2 and 3). Offline, own in-memory database."""
from thesis_monitor import db, prompts, state


def _db():
    conn = db.connect(":memory:")
    db.init_db(conn)
    for aid, as_of, fb in [("a1", "2024-01-10", "disagree"), ("a2", "2024-04-10", "agree"),
                           ("a3", "2024-07-10", "agree"), ("a4", "2024-02-01", None)]:
        conn.execute("INSERT INTO alerts (alert_id, run_id, pillar_uid, accession, as_of, old_status, new_status,"
                     " kind, needs_review, analyst_feedback) VALUES (?, 'r', 'x:P1', 'acc', ?, 'ON_TRACK', 'INVALIDATED',"
                     " 'status_change', 1, ?)", (aid, as_of, fb))
    return conn


def test_notes_keep_role_and_decision():
    conn = _db()
    state.add_note(conn, "a1", "analyst", " Too early to call it invalidated. ", "hold")
    state.add_note(conn, "a1", "pm", "Agreed, revisit after the 10-Q.")
    notes = state.notes_for(conn, "a1")
    assert [(n["role"], n["decision"], n["text"]) for n in notes] == [
        ("analyst", "hold", "Too early to call it invalidated."), ("pm", None, "Agreed, revisit after the 10-Q.")]


def test_only_the_analyst_logs_decisions():
    conn = _db()
    try:
        state.add_note(conn, "a1", "pm", "", "sell")
    except AssertionError:
        return
    raise AssertionError("a PM decision should be refused")


def test_rulings_are_point_in_time_and_carry_comments():
    conn = _db()
    state.add_note(conn, "a1", "analyst", "Margin dip is seasonal.")
    rulings = state.analyst_rulings(conn, "x:P1", before="2024-05-01")
    assert [r["as_of"] for r in rulings] == ["2024-04-10", "2024-01-10"]  # no future ruling, no unrated card
    assert rulings[1]["comment"] == "Margin dip is seasonal."
    block = prompts.render_rulings_block(rulings)
    assert "the analyst disagreed. Comment: Margin dip is seasonal." in block


def test_no_rulings_leaves_the_prompt_unchanged():
    assert prompts.render_rulings_block([]) == ""
