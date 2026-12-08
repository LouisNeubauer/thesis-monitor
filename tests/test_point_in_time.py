"""The point-in-time guarantee (spec section 5).

No retrieval function may ever return a document filed after `as_of`. If this
file fails, every evaluation number the project produces is suspect: the agent
would be judging a 2023 thesis with 2024 hindsight.

The test is exhaustive rather than illustrative -- it sweeps every section in
the fixture database against every date in it.
"""

from __future__ import annotations

import pytest

from thesis_monitor import retrieval as R
from tests.conftest import CIK, SAME_DAY_ACCESSION


def _all_dates(conn) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT filing_date FROM sections ORDER BY filing_date")]


def test_filings_for_never_returns_a_later_filing(conn):
    for as_of in _all_dates(conn):
        for filing in R.filings_for(conn, CIK, as_of):
            assert filing.filing_date <= as_of, (
                f"filings_for leaked {filing.accession} "
                f"({filing.filing_date}) at as_of {as_of}"
            )


def test_search_never_returns_a_later_section(conn):
    # Broad queries, so the sweep actually touches most of the corpus.
    queries = ["revenue", "share repurchase program", "risk factors",
               "the Company", "Item", "quarter results operations"]
    for as_of in _all_dates(conn):
        for query in queries:
            for hit in R.search_sections(conn, CIK, as_of, query, max_results=50):
                assert hit["filing_date"] <= as_of, (
                    f"search_sections leaked {hit['section_id']} "
                    f"({hit['filing_date']}) at as_of {as_of} for {query!r}"
                )


def test_get_section_refuses_every_later_section(conn):
    ids = [(r[0], r[1]) for r in conn.execute(
        "SELECT section_id, filing_date FROM sections")]

    for as_of in _all_dates(conn):
        for section_id, filing_date in ids:
            if filing_date <= as_of:
                assert R.get_section(conn, section_id, as_of).section_id == section_id
            else:
                with pytest.raises(PermissionError):
                    R.get_section(conn, section_id, as_of)


def test_get_section_raises_key_error_for_unknown_id(conn):
    """KeyError, not PermissionError: the id does not exist at any date.

    tools.py collapses both into one message for the model, so it cannot tell
    'this exists but is in the future' from 'this never existed'.
    """
    with pytest.raises(KeyError):
        R.get_section(conn, "0000000000-00-000000:NOPE", "2099-01-01")


# --- the same-day rule ------------------------------------------------------
#
# Apple filed a 10-Q and an 8-K on the same date, 2024-05-03. While the monitor
# assesses the 10-Q, the 8-K filed later that day has not happened yet.

TENQ = "0000320193-24-000069"


def test_same_day_later_accession_is_excluded_from_filings(conn):
    visible = R.filings_for(conn, CIK, "2024-05-03", as_of_accession=TENQ)
    accessions = [f.accession for f in visible]
    assert TENQ in accessions, "the filing being assessed must be visible"
    assert SAME_DAY_ACCESSION not in accessions, "later same-day filing leaked"


def test_same_day_rule_is_off_by_default(conn):
    """Without an accession the whole day counts, which is the right default
    for a human asking 'what did this company file by 2024-05-03?'."""
    accessions = [f.accession for f in R.filings_for(conn, CIK, "2024-05-03")]
    assert SAME_DAY_ACCESSION in accessions


def test_same_day_later_section_is_refused_by_get_section(conn):
    later = f"{SAME_DAY_ACCESSION}:8K-I7.01"
    # Visible without the tiebreak...
    assert R.get_section(conn, later, "2024-05-03").section_id == later
    # ...and refused with it.
    with pytest.raises(PermissionError):
        R.get_section(conn, later, "2024-05-03", as_of_accession=TENQ)


def test_same_day_later_section_is_excluded_from_search(conn):
    hits = R.search_sections(
        conn, CIK, "2024-05-03", "Regulation FD Disclosure invisible",
        max_results=50, as_of_accession=TENQ,
    )
    assert all(h["section_id"].split(":")[0] != SAME_DAY_ACCESSION for h in hits)


def test_mixed_submitter_days_flags_only_different_submitters():
    from thesis_monitor.filings import mixed_submitter_days
    from thesis_monitor.schemas import FilingRecord

    def rec(acc, day):
        return FilingRecord(accession=acc, cik="1", form="8-K", filing_date=day, primary_doc="x")

    records = [
        rec("0000320193-24-000081", "2024-05-03"),  # company files itself
        rec("0001193125-24-000002", "2024-05-03"),  # filing agent, same day: order unknown
        rec("0000320193-24-000069", "2024-05-02"),  # same submitter, same day: order is safe
        rec("0000320193-24-000070", "2024-05-02"),
    ]
    assert mixed_submitter_days(records) == [
        ("2024-05-03", "0000320193-24-000081", "0001193125-24-000002")
    ]
