"""The only read path into filings and sections.

Spec: docs/spec.md sections 5 and 6.3. CLAUDE.md: "All filing reads go through
retrieval.py with an as_of date."

Point-in-time integrity is the whole point of this module. The theses are from
2023-2024 and the model was trained later, so it may remember how these stocks
turned out. We cannot remove that memory, but we can make sure it never sees a
document that did not exist yet: every function here takes `as_of` and every
query carries `filing_date <= :as_of`. tools.py binds `cik` and `as_of` in a
closure, so the model cannot pass its own dates.
"""

from __future__ import annotations

import json
import re
import sqlite3

from .schemas import FilingRecord, Section

DEFAULT_FORM_TYPES = ["10-K", "10-Q", "8-K"]

# How much context to return around a search hit (spec section 4.3).
SNIPPET_CHARS = 600

# Words too common to rank on. Without this, "the" in a query would outscore
# the terms that actually matter.
_STOPWORDS = frozenset(
    """a an and are as at be by for from has have in is it its of on or that the
    to was were will with""".split()
)


# --- rows to models ---------------------------------------------------------


def _to_filing(row: sqlite3.Row) -> FilingRecord:
    return FilingRecord(
        accession=row["accession"],
        cik=row["cik"],
        form=row["form"],
        filing_date=row["filing_date"],
        report_date=row["report_date"],
        items=json.loads(row["items"]) if row["items"] else [],
        primary_doc="",  # not needed by readers; the local copy is already cached
        is_amendment=bool(row["is_amendment"]),
    )


def _to_section(row: sqlite3.Row) -> Section:
    return Section(
        section_id=row["section_id"],
        accession=row["accession"],
        form=row["form"],
        filing_date=row["filing_date"],
        code=row["code"],
        title=row["title"],
        text=row["text"],
        word_count=row["word_count"],
    )


# --- the same-day rule ------------------------------------------------------


def _as_of_clause(as_of: str, as_of_accession: str | None, column: str = "") -> tuple[str, list]:
    """SQL and parameters for 'filed at or before as_of'.

    A company can file twice on one day -- Apple filed a 10-Q and an 8-K both on
    2024-05-03. When the monitor is processing the earlier of the two, the later
    one has not happened yet from its point of view, even though the dates
    match. Spec section 5 breaks the tie on accession, which EDGAR issues in
    order. Pass as_of_accession to apply that; leave it out and the whole day
    counts as visible.
    """
    prefix = f"{column}." if column else ""
    if as_of_accession is None:
        return f"{prefix}filing_date <= ?", [as_of]
    return (
        f"({prefix}filing_date < ? OR ({prefix}filing_date = ? AND {prefix}accession <= ?))",
        [as_of, as_of, as_of_accession],
    )


# --- filings ----------------------------------------------------------------


def filings_for(
    conn,
    cik: str,
    as_of: str,
    start: str | None = None,
    as_of_accession: str | None = None,
) -> list[FilingRecord]:
    """Every stored filing for a company that existed on as_of.

    Sorted by (filing_date, accession), which is the order monitor.py replays.
    """
    where, params = _as_of_clause(as_of, as_of_accession)
    sql = f"SELECT * FROM filings WHERE cik = ? AND {where}"
    args: list = [str(cik).zfill(10)] + params

    if start is not None:
        sql += " AND filing_date >= ?"
        args.append(start)

    sql += " ORDER BY filing_date, accession"
    return [_to_filing(r) for r in conn.execute(sql, args)]


def parse_quality_for(conn, accession: str) -> str:
    """The parse quality recorded for a filing: 'ok', 'fallback' or 'failed'.

    monitor.py escalates a pillar to needs_review when its evidence came from a
    fallback parse. This exists so that read goes through retrieval like every
    other filing read, rather than monitor.py querying the table directly.
    """
    row = conn.execute(
        "SELECT parse_quality FROM filings WHERE accession = ?", (accession,)
    ).fetchone()
    if row is None:
        raise KeyError(f"unknown accession: {accession}")
    return row["parse_quality"] or "failed"


# --- sections ---------------------------------------------------------------


def sections_for_filing(conn, accession: str) -> list[Section]:
    """Every section of one filing, in document order.

    No as_of is needed: the caller already decided this filing is visible, and
    a filing's own sections share its date.
    """
    rows = conn.execute(
        "SELECT * FROM sections WHERE accession = ? ORDER BY rowid", (accession,)
    )
    return [_to_section(r) for r in rows]


def get_section(
    conn,
    section_id: str,
    as_of: str,
    as_of_accession: str | None = None,
) -> Section:
    """One section by id, refusing anything filed after as_of.

    Raises KeyError if the id does not exist, PermissionError if the section
    exists but is from the future. tools.py turns both into the same message for
    the model, so a refusal cannot be read as "this document exists, later".
    """
    row = conn.execute(
        "SELECT * FROM sections WHERE section_id = ?", (section_id,)
    ).fetchone()

    if row is None:
        raise KeyError(f"unknown section_id: {section_id}")

    filing_date = row["filing_date"]
    too_late = filing_date > as_of
    if not too_late and as_of_accession is not None and filing_date == as_of:
        too_late = row["accession"] > as_of_accession

    if too_late:
        raise PermissionError(
            f"section {section_id} was filed {filing_date}, after as_of {as_of}"
        )

    return _to_section(row)


# --- keyword matching -------------------------------------------------------
#
# Whole-token, case-insensitive. Ordinary word boundaries (\b) would break on
# the terms filings are full of: "U.S." ends on a period and "10%" on a percent
# sign, neither of which \b treats as a boundary. We require a non-alphanumeric
# character (or the string edge) on each side instead.

_token_cache: dict[str, re.Pattern] = {}


def _token_pattern(term: str) -> re.Pattern:
    """Compiled whole-token matcher for one term, cached across calls."""
    if term not in _token_cache:
        _token_cache[term] = re.compile(
            r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])",
            re.IGNORECASE,
        )
    return _token_cache[term]


def count_term(term: str, text: str) -> int:
    """How many times a term appears in text as a whole token."""
    if not term.strip():
        return 0
    return len(_token_pattern(term.strip()).findall(text))


def keyword_hits(section: Section, keywords: list[str]) -> int:
    """Total whole-token keyword matches in a section's text.

    Used by route.py's recall backstop and by the eval baseline, so both count
    the same way.
    """
    return sum(count_term(k, section.text) for k in keywords)


def _query_terms(query: str) -> list[str]:
    """Split a free-text query into rankable terms.

    Trailing sentence punctuation is dropped, but a term with an internal period
    keeps it, so "U.S." survives while "revenue." becomes "revenue".
    """
    terms: list[str] = []
    for raw in query.split():
        term = raw.strip('"\'()[],;:')
        if "." not in term[:-1]:
            term = term.rstrip(".")
        if len(term) > 1 and term.lower() not in _STOPWORDS:
            terms.append(term)
    return terms


def _snippet(text: str, terms: list[str]) -> str:
    """About SNIPPET_CHARS of text centred on the first term match."""
    best = -1
    for term in terms:
        found = _token_pattern(term).search(text)
        if found and (best == -1 or found.start() < best):
            best = found.start()

    if best == -1:
        return text[:SNIPPET_CHARS].strip()

    half = SNIPPET_CHARS // 2
    start = max(0, best - half)
    end = min(len(text), start + SNIPPET_CHARS)
    snippet = text[start:end].strip()

    if start > 0:
        snippet = "..." + snippet
    if end < len(text):
        snippet = snippet + "..."
    return snippet


def search_sections(
    conn,
    cik: str,
    as_of: str,
    query: str,
    form_types: list[str] | None = None,
    max_results: int = 5,
    as_of_accession: str | None = None,
) -> list[dict]:
    """Rank sections visible on as_of by how often the query's terms appear.

    Title hits count double: a term in "Item 2. Unregistered Sales of Equity
    Securities" says more about what the section is than one mention buried in
    the body.

    Returns [{section_id, form, filing_date, title, snippet}], best first. This
    is what the assessor's search_sections tool hands the model, which is why it
    returns plain dicts rather than Section objects.
    """
    form_types = form_types or DEFAULT_FORM_TYPES
    terms = _query_terms(query)
    if not terms:
        return []

    where, params = _as_of_clause(as_of, as_of_accession)
    placeholders = ",".join("?" for _ in form_types)
    rows = conn.execute(
        f"""SELECT * FROM sections
            WHERE cik = ? AND {where} AND form IN ({placeholders})""",
        [str(cik).zfill(10)] + params + list(form_types),
    ).fetchall()

    scored: list[tuple[int, float, str, sqlite3.Row]] = []
    for row in rows:
        body_hits = sum(count_term(t, row["text"]) for t in terms)
        title_hits = sum(count_term(t, row["title"]) for t in terms)
        if body_hits + title_hits == 0:
            continue

        # Coverage: how many DISTINCT query terms the section mentions. A
        # section using all three of "share", "repurchase" and "program" is
        # about buybacks; one that says "share" thirty times is probably just
        # long.
        coverage = sum(
            1 for t in terms if count_term(t, row["text"]) or count_term(t, row["title"])
        )

        # Density, not raw count. Dividing by the square root of the length
        # stops a long section winning purely on size. Measured on the Apple
        # 10-K/10-Q set: ranking on raw counts put the 10,987-word "Item 8
        # Financial Statements" first for "share repurchase program" and left
        # the actual repurchase section (Part II Item 2, ~280 words) out of the
        # top three entirely. Density puts the repurchase sections first.
        weighted = body_hits + 2 * title_hits
        density = weighted / (row["word_count"] ** 0.5) if row["word_count"] else 0.0

        scored.append((coverage, density, row["filing_date"], row))

    # Most terms matched, then densest, then most recent: a recent disclosure is
    # more likely to be the comparison figure the assessor went looking for.
    scored.sort(key=lambda s: (s[0], s[1], s[2]), reverse=True)

    return [
        {
            "section_id": row["section_id"],
            "form": row["form"],
            "filing_date": row["filing_date"],
            "title": row["title"],
            "snippet": _snippet(row["text"], terms),
        }
        for _cov, _dens, _date, row in scored[:max_results]
    ]
