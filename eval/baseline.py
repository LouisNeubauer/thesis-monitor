"""The keyword-alert baseline: a naive floor for the agent.

Spec: docs/spec.md section 7. This is a simple stand-in for ticker and filing
alerts, not a model of how analysts work today. The agent has to beat it, or
the project has not shown anything: a
large language model that matches a regular expression is an expensive regular
expression.

Two baselines are reported.

1. The keyword rule below, which at least knows which pillar it is talking
   about, because it uses the human-written baseline_keywords.
2. The naive filing tracker: one alert per 10-K, 10-Q and 8-K, knowing nothing
   about the thesis. This is the honest description of a plain EDGAR feed.
"""

from __future__ import annotations

import bisect
import re
from collections import defaultdict

from thesis_monitor import retrieval

from .dataset import QUARTERS, quarter_of
from .metrics import CARRY_FORWARD, INITIAL_STATUS, Key

# Fixed negative-term list from spec section 7. These are stems, not whole
# words: "restructur" is written that way on purpose so it catches
# "restructuring" and "restructured", and "lower" catches "lowered".
NEGATIVE_TERMS = (
    "decline", "decrease", "suspend", "terminate", "impair", "restructur",
    "below", "lower", "delay", "loss", "cut", "pause",
)

# How close a negative term has to be to a keyword to count as being about it.
CO_OCCURRENCE_WINDOW_WORDS = 30

# Co-occurrence counts that map to each verdict.
WEAKENING_AT = 1
BROKEN_AT = 3

_WORD_RE = re.compile(r"\S+")

_negative_patterns = [
    # Stem at the start of a token, any ending: "decline", "declined",
    # "declining" all match, but "recline" does not.
    re.compile(r"(?<![A-Za-z0-9])" + re.escape(stem), re.IGNORECASE)
    for stem in NEGATIVE_TERMS
]


def _word_starts(text: str) -> list[int]:
    """Character offset of every word, so char positions map to word distance."""
    return [m.start() for m in _WORD_RE.finditer(text)]


def _word_index(word_starts: list[int], char_offset: int) -> int:
    """Which word number a character offset falls in."""
    return bisect.bisect_right(word_starts, char_offset) - 1


def count_co_occurrences(text: str, keywords: list[str]) -> tuple[int, int]:
    """Return (keyword matches, keyword-near-negative co-occurrences).

    A co-occurrence is one keyword hit with at least one negative term within
    CO_OCCURRENCE_WINDOW_WORDS words either side. Counting per keyword hit, not
    per pair, keeps one unlucky sentence full of negative words from scoring
    three times and jumping straight to BROKEN.
    """
    if not text or not keywords:
        return 0, 0

    word_starts = _word_starts(text)
    if not word_starts:
        return 0, 0

    negative_words = sorted(
        _word_index(word_starts, m.start())
        for pattern in _negative_patterns
        for m in pattern.finditer(text)
    )

    keyword_words = [
        _word_index(word_starts, m.start())
        for keyword in keywords
        if keyword.strip()
        for m in retrieval._token_pattern(keyword.strip()).finditer(text)
    ]

    co_occurrences = 0
    for position in keyword_words:
        low = bisect.bisect_left(negative_words, position - CO_OCCURRENCE_WINDOW_WORDS)
        high = bisect.bisect_right(negative_words, position + CO_OCCURRENCE_WINDOW_WORDS)
        if high > low:
            co_occurrences += 1

    return len(keyword_words), co_occurrences


def classify_filing(text: str, baseline_keywords: list[str]) -> str:
    """The baseline's verdict for one pillar against one filing's text."""
    hits, co_occurrences = count_co_occurrences(text, baseline_keywords)

    if hits == 0:
        return "NO_NEW_EVIDENCE"
    if co_occurrences == 0:
        return "INTACT"
    if co_occurrences >= BROKEN_AT:
        return "BROKEN"
    return "WEAKENING"


def _collapse_to_quarter(verdicts: list[str]) -> str:
    """One quarter's verdicts into one label, the same way the agent's are.

    All NO_NEW_EVIDENCE means the quarter saw nothing. Otherwise the status at
    the end of the quarter, with NO_NEW_EVIDENCE carrying forward.
    """
    non_nne = [v for v in verdicts if v not in CARRY_FORWARD]
    if not non_nne:
        return "NO_NEW_EVIDENCE"
    return non_nne[-1]


def filing_text(conn, accession: str) -> str:
    """Every section of a filing joined together.

    The baseline reads the whole filing because that is what a keyword alert
    does -- it has no idea which section matters.
    """
    return "\n\n".join(s.text for s in retrieval.sections_for_filing(conn, accession))


def run_baseline(conn, thesis, pillars) -> dict[Key, str]:
    """Baseline label per (thesis, pillar, quarter).

    Reads filings through retrieval with as_of set to the end of the evaluation
    window, so the baseline sees exactly the documents the agent could see --
    otherwise the comparison would be unfair in the baseline's favour.
    """
    cik, _ = _resolve(conn, thesis)
    filings = retrieval.filings_for(
        conn, cik, as_of=thesis.window_end, start=thesis.thesis_date
    )

    texts = {f.accession: filing_text(conn, f.accession) for f in filings}
    per_quarter: dict[tuple[str, str], list[str]] = defaultdict(list)

    for filing in filings:
        quarter = quarter_of(thesis.thesis_date, filing.filing_date)
        if quarter is None:
            continue
        for pillar in pillars:
            verdict = classify_filing(texts[filing.accession], pillar.baseline_keywords)
            per_quarter[(pillar.pillar_id, quarter)].append(verdict)

    labels: dict[Key, str] = {}
    for pillar in pillars:
        for quarter in QUARTERS:
            verdicts = per_quarter.get((pillar.pillar_id, quarter), [])
            labels[(thesis.thesis_id, pillar.pillar_id, quarter)] = (
                _collapse_to_quarter(verdicts) if verdicts else "NO_NEW_EVIDENCE"
            )
    return labels


def _resolve(conn, thesis) -> tuple[str, str]:
    """CIK for a thesis, from the database if it is there, else from EDGAR."""
    row = conn.execute(
        "SELECT cik, company_name FROM theses WHERE thesis_id = ?", (thesis.thesis_id,)
    ).fetchone()
    if row and row["cik"]:
        return row["cik"], row["company_name"] or ""

    from thesis_monitor import filings as filings_module

    return filings_module.resolve_cik(thesis.ticker)


def naive_tracker(conn, thesis) -> dict:
    """The second baseline line: one alert per periodic filing and 8-K.

    Knows nothing about the thesis, which is the point -- it shows how much
    volume an untargeted feed produces for one position.
    """
    cik, _ = _resolve(conn, thesis)
    filings = retrieval.filings_for(
        conn, cik, as_of=thesis.window_end, start=thesis.thesis_date
    )
    in_window = [
        f for f in filings if quarter_of(thesis.thesis_date, f.filing_date) is not None
    ]
    return {
        "alerts": len(in_window),
        "per_position_quarter": len(in_window) / len(QUARTERS),
    }
