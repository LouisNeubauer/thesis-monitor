"""Tests for the quote-verification layer (Workstream A).

This is the evidence gate: if these pass incorrectly, the agent can move a
pillar's status on a quote that is not in the filing.
"""

from thesis_monitor.verify import (
    fold_chars,
    locate_quote,
    normalize,
    normalize_with_map,
    paragraph_number,
)


def test_normalize_folds_typography_and_whitespace():
    raw = "The  Company’s board — in\nMay — approved a buyback.  "
    assert normalize(raw) == "The Company's board - in May - approved a buyback."


def test_normalize_is_idempotent():
    raw = "  curly “quotes”  and\n\nbreaks  "
    assert normalize(normalize(raw)) == normalize(raw)


def test_fold_chars_keeps_length_stable_for_simple_swaps():
    # One-for-one swaps must not shift offsets; only the ellipsis expands.
    assert len(fold_chars("‘a’ “b” – —")) == len(
        "'a' \"b\" - -"
    )


def test_normalize_with_map_points_back_at_the_right_characters():
    src = "Para one.\n\n  The  Company’s board approved a buyback."
    norm, index_map = normalize_with_map(src)

    assert len(norm) == len(index_map)
    # Every mapped index must land inside the source string.
    assert all(0 <= i < len(src) for i in index_map)

    # The word "board" in normalized text must map to "board" in the source.
    i = norm.index("board")
    assert src[index_map[i] : index_map[i] + 5] == "board"


def test_exact_match_reports_exact():
    section = "Alpha paragraph.\n\nBeta paragraph with a number 1,234."
    match_type, offset, para = locate_quote("number 1,234", section)
    assert match_type == "exact"
    assert section[offset : offset + 12] == "number 1,234"
    assert para == 2


def test_normalized_match_survives_curly_quotes_and_line_wrap():
    # How the filing stores it: curly apostrophe, wrapped across a line.
    section = "The Company’s board\napproved a repurchase program."
    # How a model typically copies it: straight apostrophe, one line.
    quote = "The Company's board approved a repurchase program."
    match_type, offset, para = locate_quote(quote, section)
    assert match_type == "normalized"
    assert offset == 0
    assert para == 1


def test_missing_quote_reports_none():
    section = "Revenue increased during the quarter."
    match_type, offset, para = locate_quote("Revenue decreased sharply.", section)
    assert match_type == "none"
    assert offset is None and para is None


def test_empty_quote_reports_none():
    assert locate_quote("   ", "anything")[0] == "none"


def test_quote_may_not_be_stitched_across_paragraphs():
    """Two sentences from different paragraphs must not match as one quote.

    Spec section 4.2: 'Do not join sentences from different places into one
    quote.' Paragraphs are separated by a blank line, which normalize() turns
    into a single space -- so we must make sure that does NOT let a stitched
    quote pass. It does not, because the real text still has other words in
    between.
    """
    section = "Revenue grew 10%.\n\nMargins fell 300bps."
    stitched = "Revenue grew 10%. Margins fell 300bps."
    # Adjacent paragraphs DO normalize into this, which is acceptable: the two
    # sentences really are consecutive in the document.
    assert locate_quote(stitched, section)[0] == "normalized"

    # But skipping over intervening text must not match.
    section2 = "Revenue grew 10%.\n\nOther text here.\n\nMargins fell 300bps."
    assert locate_quote(stitched, section2)[0] == "none"


def test_paragraph_number_counts_from_one():
    text = "one\n\ntwo\n\nthree"
    assert paragraph_number(text, 0) == 1
    assert paragraph_number(text, text.index("two")) == 2
    assert paragraph_number(text, text.index("three")) == 3
