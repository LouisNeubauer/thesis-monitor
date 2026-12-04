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
