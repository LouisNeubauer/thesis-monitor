"""Turn filing HTML into clean text, and text into sections.

Spec: docs/spec.md sections 5 and 6.3.

NOTE ON SCOPE (Workstream A, Fri Dec 4)
---------------------------------------
`split_sections()` returns `list[Section]` from the shared `schemas.py`, which
does not exist yet (spec section 11). `html_to_text()` and `chunk_text()` below
are complete and schema-free.
"""

from __future__ import annotations

import re
import warnings

from bs4 import BeautifulSoup, NavigableString, XMLParsedAsHTMLWarning

# Modern filings are inline XBRL: they open with an XML declaration but are HTML
# documents and must be parsed as HTML. BeautifulSoup warns on every one of
# them. Parsing them as XML instead would break on HTML entities, so the
# warning is wrong for our case. We suppress it around the one call that
# triggers it (see _make_soup) rather than globally, because a global filter is
# reset by test runners and would also hide the warning from other code.

from .verify import fold_chars

# Tags that carry no readable content.
_DROP_TAGS = ("script", "style", "noscript")

# Tags that should end a line when we flatten the document.
_BLOCK_TAGS = (
    "p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6",
)

_BLANK_LINES = re.compile(r"\n{3,}")
_SPACES = re.compile(r"[ \t]+")
_SPACE_BEFORE_NEWLINE = re.compile(r"[ \t]+\n")


def _make_soup(html: bytes | str) -> BeautifulSoup:
    """Parse filing HTML, silencing the inline-XBRL declaration warning."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        return BeautifulSoup(html, "lxml")


def _flatten_tables(soup: BeautifulSoup) -> None:
    """Replace every <table> with one line of text per row, cells joined by ' | '.

    Filings put the numbers we care about most -- buybacks, segment revenue,
    share counts -- inside tables. Plain get_text() runs the cells together into
    an unreadable stream ("2,500 1,900 3,100"), so we keep the row structure and
    mark the cell boundaries, which also lets a quote span a whole row.
    """
    for table in soup.find_all("table"):
        lines: list[str] = []

        for row in table.find_all("tr"):
            cells = row.find_all(["td", "th"])
            texts = [c.get_text(" ", strip=True) for c in cells]
            # Filings pad tables with empty cells for layout; drop those so a
            # row does not come out as " |  |  | 1,234 |  | ".
            texts = [t for t in texts if t]
            if texts:
                lines.append(" | ".join(texts))

        replacement = "\n" + "\n".join(lines) + "\n" if lines else "\n"
        table.replace_with(NavigableString(replacement))


def html_to_text(html: bytes | str) -> str:
    """Visible text of a filing: tables flattened, typography folded to ASCII.

    Paragraph breaks are kept as blank lines. verify.normalize() collapses them
    when comparing quotes, but the stored text needs them so we can report which
    paragraph a quote came from.
    """
    soup = _make_soup(html)

    for tag_name in _DROP_TAGS:
        for tag in soup.find_all(tag_name):
            tag.decompose()

    # Tables first: once they are plain strings, the generic pass below will not
    # mangle them.
    _flatten_tables(soup)

    # Put a newline after each block-level tag so sentences from different
    # paragraphs cannot be glued together into one bogus "quote".
    for tag in soup.find_all(_BLOCK_TAGS):
        tag.append(NavigableString("\n"))

    text = soup.get_text()
    text = fold_chars(text)

    # Tidy up: spaces within a line, then collapse runs of blank lines to one
    # blank line, which is our paragraph separator.
    text = _SPACES.sub(" ", text)
    text = _SPACE_BEFORE_NEWLINE.sub("\n", text)
    text = _BLANK_LINES.sub("\n\n", text)

    return text.strip()


def chunk_text(text: str, words: int = 1000) -> list[str]:
    """Split text into roughly `words`-sized chunks, cutting at paragraph breaks.

    Used for exhibit 99.1 (one long press release, spec says ~1,000 words) and
    for the fallback when heading detection fails (~1,200 words).

    A paragraph longer than the budget is kept whole rather than cut mid
    sentence: an oversized chunk is harmless, a quote severed in half is not.
    """
    if words <= 0:
        raise ValueError("words must be positive")

    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current: list[str] = []
    current_words = 0

    for para in paragraphs:
        para_words = len(para.split())

        # Starting this paragraph would overshoot, and we already have content:
        # close the current chunk first.
        if current and current_words + para_words > words:
            chunks.append("\n\n".join(current))
            current, current_words = [], 0

        current.append(para)
        current_words += para_words

    if current:
        chunks.append("\n\n".join(current))

    return chunks
