"""Risk-factor comparison against the previous filing (thesis_monitor/compare.py). Offline.

Several cases come from what Nicolas found on the real data (GoDaddy and Etsy 10-Qs, 2024).
"""
import time

from thesis_monitor import compare, db

A = "Our business depends on attracting and keeping members, and a fall in renewal rates would hurt our results."
B = "We rely on a small number of suppliers for some products, and a disruption at any of them could reduce sales."
B2 = "We rely on a small number of suppliers for many products, and a disruption at any of them could sharply reduce sales."
C = "Changes in the value of the Canadian dollar could affect our reported results in ways we cannot fully hedge."
D = "We have set targets for the diversity of our workforce, and failing to meet them could harm our reputation."
E = "Most of our employees work remotely, which can make it harder to keep our culture and protect our systems."
NEW = "Tariffs on imported goods could raise our costs, and we may not be able to pass the increase on to members."


def diff(before, after):
    return compare.diff_sentences(compare.sentences(before), compare.sentences(after))


def test_added_removed_and_reworded():
    d = diff(" ".join([A, B, C]), " ".join([A, B2, NEW]))
    assert d["reworded"] == [{"before": B, "after": B2}]
    assert d["removed"] == [C] and d["added"] == [NEW]


def test_chunk_boundaries_do_not_matter():
    # GoDaddy: the parser cuts text into page-sized chunks that start mid-sentence. One inserted
    # sentence moves every later cut, but only that sentence is a change.
    def cut(text, n):  # split between two words, as the parser's chunks do
        i = text.index(" ", n)
        return text[:i] + "\n\n" + text[i + 1:]
    old = A + " " + cut(B, 40) + " " + C + "\n\n" + D
    new = A + " " + NEW + " " + cut(B, 70) + " " + C + " " + cut(D, 20)
    assert diff(old, new) == {"added": [NEW], "removed": [], "reworded": []}


def test_unrelated_text_is_not_called_reworded():
    # Etsy: a paragraph on diversity targets was paired with one on remote work. Different
    # passages are removed plus added, and text that is still there is never reported.
    d = diff(" ".join([A, D, E]), " ".join([A, NEW, D]))
    assert d["reworded"] == []
    assert d["added"] == [NEW] and d["removed"] == [E]


def test_moved_text_is_not_a_change():
    assert diff(" ".join([A, B, C, D]), " ".join([D, A, B, C])) == {"added": [], "removed": [], "reworded": []}


def test_long_sections_are_fast():
    # The old pairwise version took about 270 ms per paragraph pair on real 10-Qs.
    old = [f"Risk number {i} could affect our results in ways that we describe in this sentence." for i in range(3000)]
    new = old[:1500] + [NEW] + old[1500:2999]
    start = time.monotonic()
    d = compare.diff_sentences(old, new)
    assert time.monotonic() - start < 2
    assert d["added"] == [NEW] and len(d["removed"]) == 1


def _add(conn, acc, form, date, text, code=None):
    code = code or ("10K-I1A" if form == "10-K" else "10Q-P2-I1A")
    conn.execute("INSERT INTO filings (accession, cik, form, filing_date) VALUES (?, '0000000001', ?, ?)", (acc, form, date))
    if text is not None:
        conn.execute("INSERT INTO sections (section_id, accession, cik, form, filing_date, code, title, text, word_count)"
                     " VALUES (?, ?, '0000000001', ?, ?, ?, 'Risk Factors', ?, 50)",
                     (f"{acc}:{code}", acc, form, date, code, text))


def _conn():
    conn = db.connect(":memory:")
    db.init_db(conn)
    return conn


def test_compares_with_the_latest_10k_or_10q():
    # GoDaddy: the May 10-Q must be compared with the 10-K filed in between, not the older 10-Q.
    conn = _conn()
    _add(conn, "q1", "10-Q", "2023-11-01", " ".join([A, B, C]))
    _add(conn, "k1", "10-K", "2024-02-15", " ".join([A, B, C, D]))
    _add(conn, "e1", "8-K", "2024-03-01", None)  # 8-Ks are never compared
    _add(conn, "q2", "10-Q", "2024-05-02", " ".join([A, B2, C, D, NEW]))
    r = compare.compare_risk_factors(conn, "1", "q2", as_of="2024-05-02")
    assert r["prev_accession"] == "k1" and not r["updates_only"]
    assert (r["n_added"], r["n_removed"], r["n_reworded"]) == (1, 0, 1)
    assert compare.compare_risk_factors(conn, "1", "q1", as_of="2023-11-01") is None  # nothing earlier
    assert compare.compare_risk_factors(conn, "1", "e1", as_of="2024-03-01") is None  # not a 10-K/10-Q
    # point in time: a filing not yet visible on as_of is not read
    assert compare.compare_risk_factors(conn, "1", "q2", as_of="2024-05-01") is None


def test_short_10q_lists_only_updates():
    # A 10-Q that only lists updates to the 10-K leaves most risks out on purpose: no "removed".
    conn = _conn()
    _add(conn, "k1", "10-K", "2024-02-15", " ".join([A, B, C, D, E] * 3))
    _add(conn, "q1", "10-Q", "2024-05-02", NEW)
    r = compare.compare_risk_factors(conn, "1", "q1", as_of="2024-05-02")
    assert r["updates_only"] and r["removed"] == [] and r["added"] == [NEW]


def test_skips_a_previous_filing_without_risk_factors():
    conn = _conn()
    _add(conn, "k1", "10-K", "2024-02-15", " ".join([A, B]))
    _add(conn, "q1", "10-Q", "2024-05-02", None)  # parsed without an Item 1A
    _add(conn, "q2", "10-Q", "2024-08-01", " ".join([A, B, NEW]))
    assert compare.compare_risk_factors(conn, "1", "q2", as_of="2024-08-01")["prev_accession"] == "k1"
