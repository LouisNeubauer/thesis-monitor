"""What changed against the previous filing of the same type (Tool_Changes item 11).

For a 10-K or 10-Q, compares its Risk Factors section (Item 1A) with the one in the previous
10-K or 10-Q, paragraph by paragraph, and lists what was added, removed or reworded. Changes in
the wording of risk factors are the part of a filing most worth reading (Cohen, Malloy and
Nguyen 2020), and the easiest to miss by eye. Pure code: no model call, so it is free and exact.

Every filing read goes through retrieval.py with an as_of date: the previous filing is found
among filings dated on or before this one.
"""
from difflib import SequenceMatcher

from thesis_monitor import retrieval, verify

FORMS = {"10-K": "10-K", "10-K/A": "10-K", "10-Q": "10-Q", "10-Q/A": "10-Q"}
MIN_WORDS = 12        # shorter paragraphs are headings or boilerplate lines, not risk factors
SAME = 0.97           # at or above: unchanged apart from a date or number bump ("fiscal 2023" to "2024")
REWORDED = 0.6        # between REWORDED and SAME: the same paragraph, reworded
MAX_ITEMS = 12        # cap each list, so one rewritten section can't flood the page


def _is_risk_factors(code: str) -> bool:
    """10-K Item 1A is '10K-I1A'; a 10-Q's is under Part II, '10Q-P2-I1A'."""
    return code.endswith("-I1A")


def _paragraphs(text: str) -> list[str]:
    """Paragraphs as the parser writes them (blank-line separated), whitespace folded."""
    out = []
    for p in text.split("\n\n"):
        p = " ".join(p.split())
        if len(p.split()) >= MIN_WORDS:
            out.append(p)
    return out


def _similarity(a: str, b: str) -> float:
    m = SequenceMatcher(None, verify.normalize(a), verify.normalize(b), autojunk=False)
    # cheap upper bounds first: most pairs are clearly different
    if m.real_quick_ratio() < REWORDED or m.quick_ratio() < REWORDED:
        return 0.0
    return m.ratio()


def diff_paragraphs(before: list[str], after: list[str]) -> dict:
    """Match each new paragraph to its closest old one. Returns added, removed and reworded lists."""
    added, reworded, matched = [], [], set()
    old_norm = {verify.normalize(p): i for i, p in enumerate(before)}
    for p in after:
        exact = old_norm.get(verify.normalize(p))
        if exact is not None:  # identical paragraph: the common case, skip the slow compare
            matched.add(exact)
            continue
        best, best_i = 0.0, None
        for i, q in enumerate(before):
            if i in matched:
                continue
            s = _similarity(q, p)
            if s > best:
                best, best_i = s, i
        if best >= REWORDED:
            matched.add(best_i)
            if best < SAME:
                reworded.append({"before": before[best_i], "after": p})
        else:
            added.append(p)
    removed = [q for i, q in enumerate(before) if i not in matched]
    return {"added": added, "removed": removed, "reworded": reworded}


def compare_risk_factors(conn, cik: str, accession: str, as_of: str) -> dict | None:
    """Risk factors of this 10-K/10-Q against the previous filing of the same type.

    as_of is the filing's own date: only filings visible then (this one and earlier) are read.
    None when the filing is not a 10-K/10-Q, there is no earlier one of that type, or either
    has no Risk Factors section (a 10-Q often has none, or only says nothing changed).
    """
    visible = retrieval.filings_for(conn, cik, as_of=as_of, as_of_accession=accession)
    this = next((f for f in visible if f.accession == accession), None)
    if this is None or this.form not in FORMS:
        return None
    earlier = [f for f in visible
               if f.accession != accession and FORMS.get(f.form) == FORMS[this.form]]
    if not earlier:
        return None
    prev = max(earlier, key=lambda f: (f.filing_date, f.accession))
    now_rf = [s for s in retrieval.sections_for_filing(conn, accession) if _is_risk_factors(s.code)]
    prev_rf = [s for s in retrieval.sections_for_filing(conn, prev.accession) if _is_risk_factors(s.code)]
    if not now_rf or not prev_rf:
        return None
    d = diff_paragraphs(_paragraphs(prev_rf[0].text), _paragraphs(now_rf[0].text))
    return {"form": this.form, "filing_date": this.filing_date, "accession": accession,
            "prev_form": prev.form, "prev_date": prev.filing_date, "prev_accession": prev.accession,
            "section_title": now_rf[0].title,
            "n_added": len(d["added"]), "n_removed": len(d["removed"]), "n_reworded": len(d["reworded"]),
            "added": d["added"][:MAX_ITEMS], "removed": d["removed"][:MAX_ITEMS], "reworded": d["reworded"][:MAX_ITEMS]}
