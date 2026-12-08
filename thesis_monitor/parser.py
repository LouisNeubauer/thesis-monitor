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


# --- section splitting ------------------------------------------------------

from .schemas import Section  # noqa: E402

# A heading sits at the start of its own line. Filings write them as
# "Item 1.", "Item 1A.", "ITEM 7A." and, for 8-Ks, "Item 2.02".
# Most filers write "Item 7. Management's Discussion"; Costco and others write
# "Item 7-Management's Discussion". html_to_text has already folded en/em
# dashes to ASCII "-", so matching [.\-:] covers every form we have seen. A
# separator is still required: a bare "Item 7" starting a line is a
# cross-reference far more often than a heading.
_ITEM_RE = re.compile(
    r"^[ \t]*Item[ \t]+(\d{1,2}[A-Z]?)[ \t]*[.\-:]",
    re.IGNORECASE | re.MULTILINE,
)
_EIGHTK_ITEM_RE = re.compile(r"^[ \t]*Item[ \t]+(\d\.\d\d)", re.IGNORECASE | re.MULTILINE)
_PART_RE = re.compile(r"^[ \t]*PART[ \t]+(IV|III|II|I)\b", re.IGNORECASE | re.MULTILINE)

# How many sections a periodic filing must yield before we trust the split.
_MIN_SECTIONS = 3
_FALLBACK_CHUNK_WORDS = 1200
_EXHIBIT_CHUNK_WORDS = 1000


def _form_family(form: str) -> str:
    """'10-K/A' -> '10-K'. Amendments split exactly like the original form."""
    return form[:-2] if form.endswith("/A") else form


def _heading_line(text: str, pos: int) -> str:
    """The whole line a heading starts on, used as the section title."""
    end = text.find("\n", pos)
    return text[pos : end if end != -1 else len(text)].strip()


def _find_candidates(text: str, family: str) -> list[tuple[int, str, str]]:
    """All possible headings as (position, code, title), in document order.

    Both the table of contents and the real body produce matches here; picking
    between them is _keep_longest_span's job.
    """
    candidates: list[tuple[int, str, str]] = []

    if family == "8-K":
        for m in _EIGHTK_ITEM_RE.finditer(text):
            candidates.append((m.start(), f"8K-I{m.group(1)}", _heading_line(text, m.start())))
        return candidates

    # 10-K and 10-Q. For a 10-Q the same item number appears in both parts
    # ("Part I Item 1" is financial statements, "Part II Item 1" is legal
    # proceedings), so the code has to carry the part it sits under.
    # Spec section 5 writes part numbers in arabic ("10Q-P2-I2"), filings in
    # roman ("PART II"), so translate.
    roman_to_arabic = {"I": "1", "II": "2", "III": "3", "IV": "4"}
    parts = [
        (m.start(), roman_to_arabic.get(m.group(1).upper(), "1"))
        for m in _PART_RE.finditer(text)
    ]

    def part_at(pos: int) -> str | None:
        current = None
        for part_pos, numeral in parts:
            if part_pos <= pos:
                current = numeral
            else:
                break
        return current

    for m in _ITEM_RE.finditer(text):
        item = m.group(1).upper()
        if family == "10-Q":
            part = part_at(m.start()) or "1"
            code = f"10Q-P{part}-I{item}"
        else:
            code = f"10K-I{item}"
        candidates.append((m.start(), code, _heading_line(text, m.start())))

    return candidates


# A contents row is a table row: cells joined by " | ", ending in a page number
# ("Item 1A. | Risk Factors | 19"). A real heading has neither.
_CONTENTS_ROW_RE = re.compile(r"\|.*\d\s*$")


def _is_contents_row(title: str) -> bool:
    """True if this heading line came from the table of contents."""
    return " | " in title and bool(_CONTENTS_ROW_RE.search(title))


def _drop_contents_rows(
    candidates: list[tuple[int, str, str]]
) -> list[tuple[int, str, str]]:
    """Remove contents-table entries, as long as real headings remain.

    The longest-span rule alone is not enough. A filing may omit an item from
    its body ("Item 3. Defaults Upon Senior Securities" when there are none),
    leaving the contents row as that code's only match -- which would turn a row
    of the contents table into a quotable section, placed at the top of the
    document. Dropping these entirely is right: the item genuinely is not there.

    If every candidate looks like a contents row, the body headings were not
    matched at all. Keeping the contents rows then looks like a successful
    split but is not one: each row becomes a heading-sized section and the last
    one swallows the rest of the document, while parse_quality still says 'ok'.
    Costco's 10-K did exactly that. Returning nothing instead lets
    split_sections fall back to chunks and mark the filing honestly.
    """
    return [c for c in candidates if not _is_contents_row(c[2])]


def _keep_longest_span(
    candidates: list[tuple[int, str, str]], text_len: int
) -> list[tuple[int, str, str]]:
    """Drop table-of-contents duplicates.

    Every item heading appears at least twice: once in the contents table, once
    at the real section. The contents entries sit a line apart, so the span from
    a heading to the next heading is tiny; the real section runs for pages. For
    each code we keep the occurrence with the longest span (spec section 5).
    """
    if not candidates:
        return []

    ordered = sorted(candidates, key=lambda c: c[0])
    best: dict[str, tuple[int, int, str]] = {}  # code -> (span, pos, title)

    for i, (pos, code, title) in enumerate(ordered):
        next_pos = ordered[i + 1][0] if i + 1 < len(ordered) else text_len
        span = next_pos - pos
        if code not in best or span > best[code][0]:
            best[code] = (span, pos, title)

    kept = [(pos, code, title) for code, (_, pos, title) in best.items()]
    return sorted(kept, key=lambda c: c[0])


# A split can yield plenty of sections and still be wrong. If the heading
# regexes match only a contents table, every entry is heading-sized except the
# last, which runs to the end of the document. These thresholds sit well clear
# of healthy filings: the most concentrated real 10-Q in our corpus puts 76% of
# its words in one section with 3 short items, while Costco's badly split 10-K put
# 99% in one section with 21 stubs.
_DEGENERATE_TOP_SHARE = 0.90
_HEADING_SIZED_WORDS = 25


def _is_degenerate_split(sections: list[Section]) -> bool:
    """True if one section holds almost every word and the rest are stubs."""
    if len(sections) < 4:
        return False
    counts = [s.word_count for s in sections]
    total = sum(counts)
    if total == 0:
        return True
    stubs = sum(1 for c in counts if c < _HEADING_SIZED_WORDS)
    return max(counts) / total >= _DEGENERATE_TOP_SHARE and stubs > len(sections) / 2


def _make_section(accession: str, form: str, code: str, title: str, body: str) -> Section:
    """Build one Section. filing_date is filled in by filings.ingest()."""
    return Section(
        section_id=f"{accession}:{code}",
        accession=accession,
        form=form,
        filing_date="",
        code=code,
        title=title,
        text=body,
        word_count=len(body.split()),
    )


def split_sections(text: str, form: str, accession: str) -> tuple[list[Section], str]:
    """Split filing text into sections. Returns (sections, parse_quality).

    parse_quality is 'ok' when headings were found, 'fallback' when a periodic
    filing had to be cut into fixed-size chunks instead, and 'failed' when there
    is no usable text at all. monitor.py has the agent self-check a verdict when
    its evidence came from a fallback parse, so this flag has to be honest.
    """
    family = _form_family(form)

    if not text.strip():
        return [], "failed"

    candidates = _drop_contents_rows(_find_candidates(text, family))
    kept = _keep_longest_span(candidates, len(text))

    sections: list[Section] = []
    for i, (pos, code, title) in enumerate(kept):
        end = kept[i + 1][0] if i + 1 < len(kept) else len(text)
        body = text[pos:end].strip()
        if body:
            sections.append(_make_section(accession, form, code, title, body))

    # An 8-K body is legitimately short (often one item), so it is never forced
    # into the fallback. A 10-K or 10-Q with fewer than three sections means the
    # heading regexes missed, and chunks are better than a wrong split.
    if family in ("10-K", "10-Q") and len(sections) < _MIN_SECTIONS:
        return _fallback_chunks(text, form, accession), "fallback"

    if not sections:
        return _fallback_chunks(text, form, accession), "fallback"

    # Enough sections to pass the count check, but the split still failed.
    if family in ("10-K", "10-Q") and _is_degenerate_split(sections):
        return _fallback_chunks(text, form, accession), "fallback"

    return sections, "ok"


def _fallback_chunks(text: str, form: str, accession: str) -> list[Section]:
    """Cut a whole filing into fixed-size chunks when headings cannot be found."""
    return [
        _make_section(accession, form, f"CHUNK{i}", f"chunk_{i}", chunk)
        for i, chunk in enumerate(chunk_text(text, words=_FALLBACK_CHUNK_WORDS), start=1)
    ]


def split_exhibit_sections(text: str, accession: str, form: str = "8-K") -> list[Section]:
    """Split an EX-99.1 earnings release into ~1,000-word chunks.

    The release has no item headings, so spec section 5 treats it as one section
    cut at paragraph breaks. Its numbers are usually the point of the 8-K.
    """
    return [
        _make_section(accession, form, f"8K-EX991-{i}", f"EX-99.1 part {i}", chunk)
        for i, chunk in enumerate(chunk_text(text, words=_EXHIBIT_CHUNK_WORDS), start=1)
    ]
