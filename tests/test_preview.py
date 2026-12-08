"""Source preview (thesis_monitor/preview.py): the text around a quote, quote marked. Offline."""
from thesis_monitor import db, preview

TEXT = ("Net sales rose 9%.\n\nComparable sales, excluding gas and currency,  grew 3.5% for the quarter.\n\n"
        "We opened 8 new warehouses.")


def test_exact_quote_is_marked_with_context():
    w = preview.source_window(TEXT, "We opened 8 new warehouses.")
    assert w["match"] == "We opened 8 new warehouses."
    assert w["before"].startswith("Net sales rose 9%.") and w["after"] == ""


def test_normalized_quote_marks_the_stored_text():
    # double space and a curly apostrophe-free match: the verifier folds whitespace
    w = preview.source_window(TEXT, "excluding gas and currency, grew 3.5%")
    assert w["match"] == "excluding gas and currency,  grew 3.5%"


def test_missing_quote_has_no_preview():
    assert preview.source_window(TEXT, "Membership fees fell.") is None


def test_long_text_is_cut_at_word_boundaries():
    text = "word " * 400 + "THE QUOTE HERE. " + "tail " * 400
    w = preview.source_window(text, "THE QUOTE HERE.", chars=50)
    assert w["before"].startswith("…word") and w["after"].endswith("…")
    assert len(w["before"]) <= 52 and len(w["after"]) <= 52


def test_quote_preview_respects_point_in_time():
    conn = db.connect(":memory:")
    db.init_db(conn)
    conn.execute("INSERT INTO filings (accession, cik, form, filing_date) VALUES ('acc', '1', '10-Q', '2024-05-02')")
    conn.execute("INSERT INTO sections (section_id, accession, cik, form, filing_date, code, title, text, word_count)"
                 " VALUES ('s1', 'acc', '1', '10-Q', '2024-05-02', 'MDA', 'MD&A', ?, 20)", (TEXT,))
    pv = preview.quote_preview(conn, "s1", "We opened 8 new warehouses.", as_of="2024-05-02")
    assert pv["title"] == "MD&A" and pv["match"] == "We opened 8 new warehouses."
    assert preview.quote_preview(conn, "s1", "We opened 8 new warehouses.", as_of="2024-05-01") is None  # filed later
