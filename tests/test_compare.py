"""Risk-factor comparison against the previous filing (thesis_monitor/compare.py). Offline."""
from thesis_monitor import compare, db

KEEP = "Our business depends on attracting and keeping members, and a fall in renewal rates would hurt our results."
OLD = "We rely on a small number of suppliers for some products, and a disruption at any of them could reduce sales."
NEW = "We rely on a small number of suppliers for many products, and a disruption at any of them could sharply reduce sales."
GONE = "Changes in the value of the Canadian dollar could affect our reported results in ways we cannot fully hedge against."
ADDED = "Tariffs on imported goods could raise our costs, and we may not be able to pass all of the increase on to members."


def test_diff_finds_added_removed_and_reworded():
    d = compare.diff_paragraphs([KEEP, OLD, GONE], [KEEP, NEW, ADDED])
    assert d["added"] == [ADDED]
    assert d["removed"] == [GONE]
    assert d["reworded"] == [{"before": OLD, "after": NEW}]


def test_short_lines_are_not_paragraphs():
    assert compare._paragraphs("Item 1A. Risk Factors\n\n" + KEEP) == [KEEP]


def _add(conn, acc, form, date, code, text):
    conn.execute("INSERT INTO filings (accession, cik, form, filing_date) VALUES (?, '0000000001', ?, ?)", (acc, form, date))
    conn.execute("INSERT INTO sections (section_id, accession, cik, form, filing_date, code, title, text, word_count)"
                 " VALUES (?, ?, '0000000001', ?, ?, ?, 'Risk Factors', ?, 50)", (f"{acc}:{code}", acc, form, date, code, text))


def test_compare_uses_previous_filing_of_same_type():
    conn = db.connect(":memory:")
    db.init_db(conn)
    _add(conn, "k1", "10-K", "2023-10-01", "10K-I1A", "\n\n".join([KEEP, OLD, GONE]))
    _add(conn, "q1", "10-Q", "2024-01-01", "10Q-P2-I1A", KEEP)  # a 10-Q in between is not compared to a 10-K
    _add(conn, "k2", "10-K", "2024-10-01", "10K-I1A", "\n\n".join([KEEP, NEW, ADDED]))
    r = compare.compare_risk_factors(conn, "1", "k2", as_of="2024-10-01")
    assert r["prev_accession"] == "k1"
    assert (r["n_added"], r["n_removed"], r["n_reworded"]) == (1, 1, 1)
    # the first 10-K has nothing earlier to compare with, and an 8-K is never compared
    assert compare.compare_risk_factors(conn, "1", "k1", as_of="2023-10-01") is None
    # point in time: a filing not yet visible on as_of is not read
    assert compare.compare_risk_factors(conn, "1", "k2", as_of="2024-09-30") is None
