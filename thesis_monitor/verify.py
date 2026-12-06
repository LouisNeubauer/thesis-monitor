"""Check that a quote really appears in the filing it claims to come from.

This is the evidence gate described in docs/spec.md section 5: a verdict that
moves a pillar's status must carry at least one quote that code has matched
against the cached filing text. The model can be wrong about what a filing
means, but it cannot invent a sentence that is not there.

`locate_quote()` does the matching; `verify_quote()` and `verify_assessment()`
are the spec's public wrappers over it.
"""

from __future__ import annotations

import re

# --- character folding -------------------------------------------------------
#
# Filing HTML is full of typographic characters that look identical to their
# ASCII twins but are different bytes. A model copying a quote by eye will often
# produce the ASCII version, so we fold both sides before comparing.

_CHAR_FOLD = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",   # single quotes
    "“": '"', "”": '"', "„": '"', "‟": '"',   # double quotes
    "–": "-", "—": "-", "‒": "-", "―": "-",   # en/em dashes
    "−": "-",                                                 # minus sign
    "…": "...",                                               # ellipsis
    " ": " ", " ": " ", " ": " ", " ": " ",    # fixed spaces
    "​": "", "‌": "", "‍": "", "﻿": "",        # zero-width
}

_WHITESPACE_RUN = re.compile(r"\s+")


def fold_chars(s: str) -> str:
    """Replace typographic characters with ASCII equivalents, 1 char at a time.

    Kept separate from normalize() because the parser folds characters when it
    stores a section but must keep the paragraph breaks that normalize() drops.
    """
    return "".join(_CHAR_FOLD.get(ch, ch) for ch in s)


def normalize(s: str) -> str:
    """Collapse whitespace, straighten quotes and dashes, strip.

    Every run of whitespace -- including newlines -- becomes a single space, so
    a quote split across lines in the filing still matches.
    """
    return _WHITESPACE_RUN.sub(" ", fold_chars(s)).strip()


def normalize_with_map(s: str) -> tuple[str, list[int]]:
    """normalize(s), plus a map from each output index back to its input index.

    We need this because a match found in normalized text has to be reported as
    an offset into the *stored* text, which is what the UI highlights and what
    paragraph_no is counted from. Without the map the offset would be wrong by
    however much whitespace was collapsed before it.
    """
    out: list[str] = []
    index_map: list[int] = []
    pending_space = False

    for i, ch in enumerate(s):
        folded = _CHAR_FOLD.get(ch, ch)

        if folded == "":            # zero-width: contributes nothing
            continue

        if folded.isspace() or (len(folded) == 1 and folded == " "):
            # Remember that a gap happened; emit at most one space, and only
            # once we know a non-space character follows (that drops trailing
            # whitespace for free).
            pending_space = True
            continue

        if pending_space and out:   # leading whitespace is dropped, not emitted
            out.append(" ")
            index_map.append(i)
        pending_space = False

        for folded_ch in folded:    # "..." expands one char into three
            out.append(folded_ch)
            index_map.append(i)

    return "".join(out), index_map


def paragraph_number(text: str, char_offset: int) -> int:
    """Which paragraph of `text` contains `char_offset`, counting from 1.

    Paragraphs are separated by a blank line, which is how parser.html_to_text
    writes them. Used for citations like "Part II Item 2, para 3".
    """
    if char_offset <= 0:
        return 1
    return text.count("\n\n", 0, char_offset) + 1


def locate_quote(quote_text: str, section_text: str) -> tuple[str, int | None, int | None]:
    """Find a quote in a section. Returns (match_type, char_offset, paragraph_no).

    match_type is one of:
      'exact'      -- the quote appears in the section character for character
      'normalized' -- it appears once whitespace and typography are folded
      'none'       -- it is not there; the assessment must not move the status

    Offsets are always into `section_text` as stored, never into the normalized
    copy, so the UI can highlight the right characters.
    """
    if not quote_text.strip():
        return "none", None, None

    # 1. Exact substring. Cheapest and the strongest evidence.
    offset = section_text.find(quote_text)
    if offset != -1:
        return "exact", offset, paragraph_number(section_text, offset)

    # 2. Normalized. Handles curly quotes, line wrapping and non-breaking spaces.
    norm_section, index_map = normalize_with_map(section_text)
    norm_quote = normalize(quote_text)
    if not norm_quote:
        return "none", None, None

    norm_offset = norm_section.find(norm_quote)
    if norm_offset != -1:
        original_offset = index_map[norm_offset]
        return "normalized", original_offset, paragraph_number(section_text, original_offset)

    return "none", None, None


# --- public API (spec section 6.3) ------------------------------------------

from .schemas import Assessment, Quote, VerifiedQuote  # noqa: E402


def verify_quote(quote: Quote, section_text: str) -> VerifiedQuote:
    """Check one quote against the text of the section it cites."""
    match_type, char_offset, paragraph_no = locate_quote(quote.text, section_text)
    return VerifiedQuote(
        section_id=quote.section_id,
        text=quote.text,
        match_type=match_type,
        char_offset=char_offset,
        paragraph_no=paragraph_no,
    )


def verify_assessment(conn, a: Assessment) -> list[VerifiedQuote]:
    """Verify every quote in an assessment, in the order the model gave them.

    A quote whose section_id does not exist comes back as match_type 'none'
    rather than raising: a model that invents a section id has failed
    verification exactly as surely as one that invents a sentence, and
    state.py's rule is the same either way (only 'exact' and 'normalized'
    count as verified).

    No as_of is needed here. The assessor could only ever have been shown
    sections that retrieval already bounded by as_of, and state.py separately
    requires a status-moving quote to come from the filing being assessed.
    """
    verified: list[VerifiedQuote] = []

    for quote in a.quotes:
        row = conn.execute(
            "SELECT text FROM sections WHERE section_id = ?", (quote.section_id,)
        ).fetchone()

        if row is None:
            verified.append(
                VerifiedQuote(
                    section_id=quote.section_id,
                    text=quote.text,
                    match_type="none",
                    char_offset=None,
                    paragraph_no=None,
                )
            )
            continue

        verified.append(verify_quote(quote, row["text"]))

    return verified
