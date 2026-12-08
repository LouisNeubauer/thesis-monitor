"""Retrieval behaviour: ranking, keyword matching, section splitting (Workstream A)."""

from __future__ import annotations

from thesis_monitor import retrieval as R
from thesis_monitor import verify as V
from thesis_monitor.schemas import Assessment, Quote
from tests.conftest import CIK

TENQ = "0000320193-24-000069"
REPURCHASE_SECTION = f"{TENQ}:10Q-P2-I2"


# --- section ids ------------------------------------------------------------


def test_section_ids_use_the_spec_format(conn):
    """{accession}:{code}; route and assess split on the colon to get the
    accession, including for the same-day rule."""
    ids = [r[0] for r in conn.execute("SELECT section_id FROM sections")]
    assert all(i.count(":") == 1 for i in ids)
    # The exact id docs/spec.md section 5 gives as its example.
    assert REPURCHASE_SECTION in ids


def test_accession_prefix_matches_the_filings_table(conn):
    rows = conn.execute("SELECT section_id, accession FROM sections").fetchall()
    assert all(r["section_id"].split(":")[0] == r["accession"] for r in rows)


# --- ranking ----------------------------------------------------------------


def test_search_prefers_the_relevant_section_over_the_long_one(conn):
    """The regression this ranking exists for.

    Ranking on raw term counts put the 10,987-word "Item 8 Financial
    Statements" first for this query and left the ~280-word repurchase section
    out of the top three. Coverage plus length-normalised density fixes it.
    """
    hits = R.search_sections(conn, CIK, "2024-06-01", "share repurchase program",
                             max_results=3)
    assert hits, "expected matches"
    assert "Unregistered Sales of Equity Securities" in hits[0]["title"]


def test_search_matches_a_section_by_its_title(conn):
    hits = R.search_sections(conn, CIK, "2024-06-01", "risk factors", max_results=3)
    assert "Risk Factors" in hits[0]["title"]


def test_search_respects_form_types(conn):
    hits = R.search_sections(conn, CIK, "2024-06-01", "revenue",
                             form_types=["8-K"], max_results=10)
    assert hits and all(h["form"] == "8-K" for h in hits)


def test_search_respects_max_results(conn):
    assert len(R.search_sections(conn, CIK, "2024-06-01", "the Company",
                                 max_results=2)) <= 2


def test_search_returns_the_documented_keys(conn):
    hit = R.search_sections(conn, CIK, "2024-06-01", "repurchase", max_results=1)[0]
    assert set(hit) == {"section_id", "form", "filing_date", "title", "snippet"}


def test_snippet_is_bounded_and_shows_the_match(conn):
    hit = R.search_sections(conn, CIK, "2024-06-01", "repurchase", max_results=1)[0]
    assert len(hit["snippet"]) <= R.SNIPPET_CHARS + 6     # plus the two ellipses
    assert "repurchase" in hit["snippet"].lower()


def test_a_query_of_only_stopwords_returns_nothing(conn):
    assert R.search_sections(conn, CIK, "2024-06-01", "the and of") == []


# --- keyword_hits -----------------------------------------------------------


def test_keyword_hits_matches_whole_tokens_only(conn):
    section = R.get_section(conn, REPURCHASE_SECTION, "2024-06-01")
    assert R.keyword_hits(section, ["repurchase"]) > 0
    # "repurchases" is a different token and must not match "repurchase".
    assert R.keyword_hits(section, ["epurchas"]) == 0


def test_keyword_hits_handles_punctuation_bearing_terms():
    """Plain \\b boundaries break on "U.S." and "10%"; these must still match."""
    from thesis_monitor.schemas import Section

    section = Section(
        section_id="a:b", accession="a", form="10-Q", filing_date="2024-01-01",
        code="b", title="t",
        text="Sales in the U.S. rose 10% while non-U.S. sales fell.",
        word_count=11,
    )
    assert R.keyword_hits(section, ["U.S."]) == 2
    assert R.keyword_hits(section, ["10%"]) == 1


def test_keyword_hits_is_case_insensitive():
    from thesis_monitor.schemas import Section

    section = Section(
        section_id="a:b", accession="a", form="10-Q", filing_date="2024-01-01",
        code="b", title="t", text="Repurchase and repurchase and REPURCHASE.",
        word_count=6,
    )
    assert R.keyword_hits(section, ["repurchase"]) == 3


def test_keyword_hits_sums_across_keywords(conn):
    section = R.get_section(conn, REPURCHASE_SECTION, "2024-06-01")
    one = R.keyword_hits(section, ["repurchase"])
    two = R.keyword_hits(section, ["repurchase", "shares"])
    assert two >= one


# --- sections_for_filing and parse_quality ----------------------------------


def test_sections_for_filing_returns_document_order(conn):
    codes = [s.code for s in R.sections_for_filing(conn, TENQ)]
    assert codes[0] == "10Q-P1-I1"
    assert "10Q-P2-I2" in codes


def test_parse_quality_is_readable_through_retrieval(conn):
    """So monitor.py does not have to query the filings table directly."""
    assert R.parse_quality_for(conn, TENQ) == "ok"


# --- verify wrappers --------------------------------------------------------


def test_verify_assessment_marks_a_real_quote_verified(conn):
    section = R.get_section(conn, REPURCHASE_SECTION, "2024-06-01")
    start = section.text.find("Share repurchase activity")
    real = section.text[start : start + 80]

    a = Assessment(
        pillar_id="P1", verdict="ON_TRACK", confidence="high",
        criteria_met="confirms_if", rationale="Buybacks continued.",
        quotes=[Quote(section_id=REPURCHASE_SECTION, text=real)],
    )
    verified = V.verify_assessment(conn, a)
    assert len(verified) == 1
    assert verified[0].match_type == "exact"
    assert verified[0].char_offset == start
    assert verified[0].paragraph_no >= 1


def test_verify_assessment_rejects_an_invented_quote(conn):
    a = Assessment(
        pillar_id="P1", verdict="INVALIDATED", confidence="high",
        criteria_met="breaks_if", rationale="Made up.",
        quotes=[Quote(section_id=REPURCHASE_SECTION,
                      text="The Company halted all share repurchases.")],
    )
    assert V.verify_assessment(conn, a)[0].match_type == "none"


def test_verify_assessment_rejects_an_invented_section_id(conn):
    """A hallucinated section id must fail verification, not raise."""
    a = Assessment(
        pillar_id="P1", verdict="INVALIDATED", confidence="low",
        criteria_met="breaks_if", rationale="Made up.",
        quotes=[Quote(section_id="0000000000-00-000000:NOPE", text="anything")],
    )
    assert V.verify_assessment(conn, a)[0].match_type == "none"


def test_verify_assessment_preserves_quote_order(conn):
    section = R.get_section(conn, REPURCHASE_SECTION, "2024-06-01")
    good = section.text[:60]
    a = Assessment(
        pillar_id="P1", verdict="ON_TRACK", confidence="medium",
        criteria_met="confirms_if", rationale="Mixed.",
        quotes=[
            Quote(section_id=REPURCHASE_SECTION, text="not in the filing at all"),
            Quote(section_id=REPURCHASE_SECTION, text=good),
        ],
    )
    verified = V.verify_assessment(conn, a)
    assert [v.match_type for v in verified] == ["none", "exact"]
