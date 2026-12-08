"""The one-off status rename (scripts/migrate_terms.py). Offline, own in-memory database."""
from scripts import migrate_terms
import pytest

from thesis_monitor import db, state


def test_old_status_names_are_renamed_and_quotes_are_left_alone():
    conn = db.connect(":memory:")
    db.init_db(conn)
    conn.execute("INSERT INTO alerts (alert_id, old_status, new_status, kind, reason, card_line) VALUES"
                 " ('a1', 'INTACT', 'BROKEN', 'status_change', '[\"verdict BROKEN\"]',"
                 " 'P2 BROKEN (was INTACT). 10-Q filed 2024-05-02, Item 2: \"Supply stayed INTACT.\"')")
    conn.execute("INSERT INTO status_history (old_status, new_status) VALUES ('WEAKENING', 'INTACT')")
    conn.execute("INSERT INTO evidence_quotes (quote_id, text, match_type) VALUES ('q1', 'Supply stayed INTACT.', 'exact')")

    with pytest.raises(RuntimeError, match="migrate_terms"):  # old names stop a run before it starts
        state.require_current_names(conn)

    assert migrate_terms.migrate_db(conn) == 6
    state.require_current_names(conn)  # and after the rename it passes
    alert = conn.execute("SELECT * FROM alerts").fetchone()
    assert (alert["old_status"], alert["new_status"], alert["reason"]) == ("ON_TRACK", "INVALIDATED", '["verdict INVALIDATED"]')
    # the statuses at the start of the card line are renamed, the quoted filing text is not
    assert alert["card_line"] == 'P2 INVALIDATED (was ON_TRACK). 10-Q filed 2024-05-02, Item 2: "Supply stayed INTACT."'
    assert tuple(conn.execute("SELECT old_status, new_status FROM status_history").fetchone()) == ("TO_REVIEW", "ON_TRACK")
    assert conn.execute("SELECT text FROM evidence_quotes").fetchone()[0] == "Supply stayed INTACT."
    assert migrate_terms.migrate_db(conn) == 0  # a second run changes nothing
