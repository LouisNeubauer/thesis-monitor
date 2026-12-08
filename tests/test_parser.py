"""Tests for HTML-to-text conversion and chunking (Workstream A)."""

from thesis_monitor.parser import chunk_text, html_to_text


def test_tables_are_flattened_row_by_row():
    """Buyback and segment numbers live in tables; rows must stay readable."""
    html = b"""
    <html><body>
      <p>Share repurchase activity:</p>
      <table>
        <tr><th>Period</th><th>Shares</th><th>Price</th></tr>
        <tr><td>Q1</td><td>40,119</td><td>$186.95</td></tr>
        <tr><td>Q2</td><td>50,053</td><td>$170.42</td></tr>
      </table>
    </body></html>
    """
    text = html_to_text(html)
    assert "Period | Shares | Price" in text
    assert "Q1 | 40,119 | $186.95" in text
    # Numbers from different rows must not run together.
    assert "40,119 50,053" not in text


def test_empty_layout_cells_are_dropped():
    """Filings pad tables with blank cells; they must not become ' |  | '."""
    html = b"<table><tr><td></td><td>Revenue</td><td></td><td>1,234</td></tr></table>"
    text = html_to_text(html)
    assert text.strip() == "Revenue | 1,234"


def test_script_and_style_are_removed():
    html = b"<html><body><style>p{color:red}</style><script>x=1</script><p>Real text.</p></body></html>"
    text = html_to_text(html)
    assert "Real text." in text
    assert "color:red" not in text and "x=1" not in text


def test_block_tags_prevent_sentences_being_glued_together():
    html = b"<div><p>Revenue grew.</p><p>Margins fell.</p></div>"
    text = html_to_text(html)
    assert "Revenue grew.Margins fell." not in text


def test_typography_is_folded_to_ascii():
    html = "<p>The Company’s board — in May — acted.</p>".encode()
    text = html_to_text(html)
    assert "The Company's board - in May - acted." in text


def test_inline_xbrl_declaration_parses_without_error():
    """Modern filings open with an XML declaration but are HTML."""
    html = b'<?xml version="1.0" encoding="UTF-8"?><html><body><p>Hello.</p></body></html>'
    assert "Hello." in html_to_text(html)


# --- chunk_text -------------------------------------------------------------


def test_chunks_respect_the_word_budget():
    paragraphs = [" ".join(["word"] * 100) for _ in range(10)]
    chunks = chunk_text("\n\n".join(paragraphs), words=250)
    assert len(chunks) > 1
    # Each chunk stays near the budget (a chunk closes before overshooting).
    assert all(len(c.split()) <= 250 for c in chunks)


def test_chunks_cut_only_at_paragraph_breaks():
    paragraphs = [f"Paragraph {i}. " + " ".join(["filler"] * 50) for i in range(6)]
    source = "\n\n".join(paragraphs)
    chunks = chunk_text(source, words=120)
    # Rejoining the chunks must reproduce the paragraphs exactly.
    rejoined = "\n\n".join(chunks)
    assert rejoined == source


def test_oversized_paragraph_is_kept_whole():
    """Better one fat chunk than a quote severed in half."""
    big = " ".join(["word"] * 500)
    chunks = chunk_text(big, words=100)
    assert len(chunks) == 1
    assert len(chunks[0].split()) == 500


def test_empty_text_gives_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("\n\n   \n\n") == []


# --- against the real fixtures (no network) ---------------------------------

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def aapl_10q_text() -> str:
    return html_to_text((FIXTURES / "10q_aapl_2024-05-03.htm").read_bytes())


def test_real_10q_yields_substantial_text(aapl_10q_text):
    assert len(aapl_10q_text.split()) > 5_000


def test_real_10q_keeps_the_repurchase_table_numbers(aapl_10q_text):
    """The share-repurchase table is the evidence a buyback pillar needs."""
    assert "Purchases of Equity Securities by the Issuer" in aapl_10q_text
    # A table row, with its cell boundaries intact.
    assert "40,119" in aapl_10q_text
    assert "|" in aapl_10q_text


def test_real_10q_headings_appear_twice(aapl_10q_text):
    """Table of contents first, then the real section.

    The item number appears twice, but in two different shapes:

        Item 1A. | Risk Factors | 19   <- table of contents (a table row)
        Item 1A. Risk Factors          <- the real heading

    So a heading regex on "Item 1A." matches both, and split_sections() must
    keep the occurrence with the longest span before the next heading (spec
    section 5). The pipes and trailing page number give a second, cheaper
    signal that a match came from the contents table.
    """
    assert aapl_10q_text.count("Item 1A.") >= 2
    assert "Item 1A. | Risk Factors | 19" in aapl_10q_text   # contents
    assert "Item 1A. Risk Factors" in aapl_10q_text          # real heading


def test_real_8k_body_is_short_and_release_is_long():
    """An earnings 8-K carries its numbers in EX-99.1, not in the 8-K body."""
    body = html_to_text((FIXTURES / "8k_aapl_2024-05-02.htm").read_bytes())
    release = html_to_text((FIXTURES / "8k_aapl_2024-05-02_ex99-1.htm").read_bytes())
    assert len(body.split()) < len(release.split())


def test_real_release_chunks_cleanly():
    release = html_to_text((FIXTURES / "8k_aapl_2024-05-02_ex99-1.htm").read_bytes())
    chunks = chunk_text(release, words=1000)
    assert len(chunks) >= 1
    assert "\n\n".join(chunks) == "\n\n".join(
        p for p in release.split("\n\n") if p.strip()
    )


# --- split_sections ---------------------------------------------------------

from thesis_monitor.parser import split_exhibit_sections, split_sections  # noqa: E402

TENQ_ACC = "0000320193-24-000069"


@pytest.fixture(scope="module")
def tenq_sections(aapl_10q_text):
    return split_sections(aapl_10q_text, "10-Q", TENQ_ACC)


def test_10q_splits_into_items_with_good_quality(tenq_sections):
    sections, quality = tenq_sections
    assert quality == "ok"
    assert len(sections) >= 10


def test_section_id_matches_the_spec_example(tenq_sections):
    """docs/spec.md section 5 gives 0000320193-24-000069:10Q-P2-I2 verbatim."""
    sections, _ = tenq_sections
    assert f"{TENQ_ACC}:10Q-P2-I2" in {s.section_id for s in sections}


def test_part_numbers_are_arabic_not_roman(tenq_sections):
    sections, _ = tenq_sections
    codes = {s.code for s in sections}
    assert "10Q-P2-I2" in codes
    assert not any(c.startswith("10Q-PII") for c in codes)


def test_the_same_item_number_in_both_parts_stays_distinct(tenq_sections):
    """Part I Item 1 is financial statements; Part II Item 1 is legal
    proceedings. Collapsing them would mix unrelated evidence."""
    sections, _ = tenq_sections
    by_code = {s.code: s for s in sections}
    assert "Financial Statements" in by_code["10Q-P1-I1"].title
    assert "Legal Proceedings" in by_code["10Q-P2-I1"].title


def test_contents_rows_are_not_kept_as_sections(tenq_sections):
    """Regression.

    Apple omits "Item 3. Defaults Upon Senior Securities" from the body of this
    10-Q, so its only heading match was the contents row. That row was being
    kept as a section -- a quotable chunk of the contents table, sorted to the
    top of the document because that is where the contents sit.
    """
    sections, _ = tenq_sections
    for section in sections:
        assert " | " not in section.title, f"contents row kept: {section.title!r}"


def test_sections_come_out_in_document_order(tenq_sections):
    sections, _ = tenq_sections
    codes = [s.code for s in sections]
    assert codes == sorted(codes, key=lambda c: codes.index(c))
    assert codes[0] == "10Q-P1-I1"
    assert codes.index("10Q-P1-I4") < codes.index("10Q-P2-I1")


def test_word_counts_are_populated(tenq_sections):
    sections, _ = tenq_sections
    assert all(s.word_count > 0 for s in sections)
    assert all(s.word_count == len(s.text.split()) for s in sections)


def test_8k_splits_on_dotted_item_numbers():
    body = html_to_text((FIXTURES / "8k_aapl_2024-05-02.htm").read_bytes())
    sections, quality = split_sections(body, "8-K", "0000320193-24-000067")
    assert quality == "ok"
    codes = {s.code for s in sections}
    assert "8K-I2.02" in codes      # results of operations
    assert "8K-I9.01" in codes      # financial statements and exhibits


def test_short_8k_is_not_forced_into_fallback():
    """An 8-K with one item is normal, not a parse failure."""
    text = "Item 5.02 Departure of Directors\n\nThe CFO resigned."
    sections, quality = split_sections(text, "8-K", "acc")
    assert quality == "ok"
    assert len(sections) == 1


def test_unparseable_10q_falls_back_to_chunks():
    text = "\n\n".join(" ".join(["filler"] * 200) for _ in range(20))
    sections, quality = split_sections(text, "10-Q", "acc")
    assert quality == "fallback"
    assert len(sections) > 1
    assert all(s.title.startswith("chunk_") for s in sections)


def test_empty_text_is_a_failed_parse():
    sections, quality = split_sections("   ", "10-K", "acc")
    assert quality == "failed"
    assert sections == []


def test_amendments_split_like_the_original_form():
    text = "PART I\n\nItem 1. A\n\nx\n\nItem 2. B\n\ny\n\nItem 3. C\n\nz"
    sections, quality = split_sections(text, "10-Q/A", "acc")
    assert quality == "ok"
    assert {s.code for s in sections} == {"10Q-P1-I1", "10Q-P1-I2", "10Q-P1-I3"}


def test_exhibit_991_is_chunked():
    text = html_to_text((FIXTURES / "8k_aapl_2024-05-02_ex99-1.htm").read_bytes())
    sections = split_exhibit_sections(text, "0000320193-24-000067")
    assert len(sections) >= 1
    assert all(s.code.startswith("8K-EX991-") for s in sections)
    assert all(s.word_count > 0 for s in sections)


# --- Costco regression: headings that use a dash instead of a period -------
#
# Costco writes "Item 7-Management's Discussion", not "Item 7. Management's
# Discussion". The heading regex used to require a period, so no body heading
# matched and only the contents table did. That produced 22 heading-sized
# sections plus one holding 99% of the document, and parse_quality still said
# 'ok', so nothing downstream knew the split had failed.


def test_dash_separated_item_headings_are_found():
    """Costco's layout: "Item 7-Management's Discussion"."""
    text = "Item 1-Business\n\naaa\n\nItem 1A-Risk Factors\n\nbbb\n\nItem 7-MD&A\n\nccc"
    sections, quality = split_sections(text, "10-K", "acc")
    assert quality == "ok"
    assert {s.code for s in sections} == {"10K-I1", "10K-I1A", "10K-I7"}


def test_colon_separated_item_headings_are_found():
    text = "Item 1: Business\n\naaa\n\nItem 2: Properties\n\nbbb\n\nItem 3: Legal\n\nccc"
    sections, quality = split_sections(text, "10-K", "acc")
    assert quality == "ok"
    assert {s.code for s in sections} == {"10K-I1", "10K-I2", "10K-I3"}


def test_a_bare_item_number_is_not_treated_as_a_heading():
    """"Item 7" with no separator is a cross-reference, not a heading."""
    text = "Item 1. A\n\naaa\n\nItem 7\n\nbbb\n\nItem 2. B\n\nccc\n\nItem 3. C\n\nddd"
    sections, quality = split_sections(text, "10-K", "acc")
    assert quality == "ok"
    assert "10K-I7" not in {s.code for s in sections}


def test_a_contents_table_alone_is_not_a_successful_split():
    """If only the contents table matches, fall back instead of claiming 'ok'.

    Every match here is a flattened contents row ending in a page number. The
    old code kept them, which let the last row swallow the whole document.
    """
    body = "real body text that no heading matched. " * 400
    text = (
        "Table of Contents\n"
        "Item 1. | Business | 3\n"
        "Item 1A. | Risk Factors | 8\n"
        "Item 7. | Management's Discussion and Analysis | 20\n"
        "Item 8. | Financial Statements | 30\n\n" + body
    )
    sections, quality = split_sections(text, "10-K", "acc")
    assert quality == "fallback"
    assert all(s.title.startswith("chunk_") for s in sections)


def test_one_section_holding_almost_everything_is_a_fallback():
    """Backstop for layouts we have not seen.

    Enough sections to pass the count check, but all but one are stubs, so the
    split cannot be right.
    """
    text = "Item 1. A\n\nItem 2. B\n\nItem 3. C\n\nItem 4. D\n\n" + "word " * 5000
    sections, quality = split_sections(text, "10-K", "acc")
    assert quality == "fallback"


def test_a_healthy_split_is_not_flagged_as_degenerate():
    """A real 10-Q concentrates words without being badly split.

    The most concentrated real filing in our corpus puts 76% of its words in
    one section; the backstop must leave that alone.
    """
    text = (
        "PART I\n\nItem 1. Financial Statements\n\n" + "word " * 760
        + "\n\nItem 2. MD&A\n\n" + "word " * 140
        + "\n\nItem 3. Market Risk\n\n" + "word " * 60
        + "\n\nItem 4. Controls\n\n" + "word " * 40
    )
    sections, quality = split_sections(text, "10-Q", "acc")
    assert quality == "ok"
    assert len(sections) == 4
