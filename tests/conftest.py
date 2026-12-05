"""Shared test fixtures.

Builds a small SQLite database from the committed filings in tests/fixtures/,
with no network access, so every test below runs offline and deterministically.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from thesis_monitor import db, parser

FIXTURES = Path(__file__).parent / "fixtures"
CIK = "0000320193"

# (file, form, accession, filing_date, is_exhibit)
FIXTURE_FILINGS = [
    ("8k_aapl_2024-05-02.htm", "8-K", "0000320193-24-000067", "2024-05-02", False),
    ("8k_aapl_2024-05-02_ex99-1.htm", "8-K", "0000320193-24-000067", "2024-05-02", True),
    ("10q_aapl_2024-05-03.htm", "10-Q", "0000320193-24-000069", "2024-05-03", False),
]

# A second filing on the SAME DAY as the 10-Q, with a higher accession number.
# Apple really did file an 8-K on 2024-05-03 as well; we synthesise its text so
# the same-day accession rule has something to exclude without another fixture.
SAME_DAY_ACCESSION = "0001140361-24-024352"
SAME_DAY_TEXT = (
    "Item 7.01 Regulation FD Disclosure\n\n"
    "This later filing must be invisible while the 10-Q is being assessed."
)


@pytest.fixture(scope="session")
def conn():
    connection = db.connect(":memory:")
    db.init_db(connection)

    seen: set[str] = set()
    for filename, form, accession, filing_date, is_exhibit in FIXTURE_FILINGS:
        text = parser.html_to_text((FIXTURES / filename).read_bytes())

        if is_exhibit:
            sections = parser.split_exhibit_sections(text, accession, form)
            quality = None            # the parent filing already recorded one
        else:
            sections, quality = parser.split_sections(text, form, accession)

        if accession not in seen:
            seen.add(accession)
            connection.execute(
                "INSERT OR REPLACE INTO filings (accession, cik, form, filing_date,"
                " report_date, items, primary_url, local_dir, is_amendment,"
                " parse_quality) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (accession, CIK, form, filing_date, None, json.dumps([]),
                 "", "", 0, quality or "ok"),
            )

        for section in sections:
            section.filing_date = filing_date
            connection.execute(
                "INSERT OR REPLACE INTO sections (section_id, accession, cik, form,"
                " filing_date, code, title, text, word_count) VALUES (?,?,?,?,?,?,?,?,?)",
                (section.section_id, accession, CIK, form, filing_date,
                 section.code, section.title, section.text, section.word_count),
            )

    # The synthetic same-day filing.
    connection.execute(
        "INSERT OR REPLACE INTO filings (accession, cik, form, filing_date,"
        " report_date, items, primary_url, local_dir, is_amendment, parse_quality)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (SAME_DAY_ACCESSION, CIK, "8-K", "2024-05-03", None,
         json.dumps(["7.01"]), "", "", 0, "ok"),
    )
    connection.execute(
        "INSERT OR REPLACE INTO sections (section_id, accession, cik, form,"
        " filing_date, code, title, text, word_count) VALUES (?,?,?,?,?,?,?,?,?)",
        (f"{SAME_DAY_ACCESSION}:8K-I7.01", SAME_DAY_ACCESSION, CIK, "8-K",
         "2024-05-03", "8K-I7.01", "Item 7.01 Regulation FD Disclosure",
         SAME_DAY_TEXT, len(SAME_DAY_TEXT.split())),
    )

    connection.commit()
    return connection
