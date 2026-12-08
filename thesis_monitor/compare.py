"""What changed in the risk factors since the previous 10-K or 10-Q (Tool_Changes item 11).

For a 10-K or 10-Q, compares its Risk Factors section (Item 1A) with the one in the latest
earlier 10-K or 10-Q of the company, and lists the passages that were added, removed or
reworded. Changes in the wording of risk factors are worth reading and easy to miss by eye.
Pure code: no model call, so it is free and exact.

How it works, and why:
- The parser stores a section as page-sized chunks that can start mid-sentence, so one new
  sentence would shift every chunk after it. We therefore join the whole section and compare
  it sentence by sentence, which is stable however the text was cut.
- difflib lines up the two sentence lists in order (like a text diff), so each old sentence is
  matched to at most one new one, and identical text is never reported.
- Inside a changed stretch, an old sentence counts as "reworded" only if a new sentence is
  clearly the same sentence (word similarity of REWORDED or more), each used once. The rest
  is reported as removed or added.
- A sentence that only moved (removed in one place, added in another) is not a change.

Every filing read goes through retrieval.py with an as_of date: the previous filing is found
among filings visible on this filing's own date.
"""
import re
from difflib import SequenceMatcher

from thesis_monitor import retrieval, verify

FORMS = ("10-K", "10-K/A", "10-Q", "10-Q/A")
MIN_WORDS = 8         # shorter changed passages are headings or page furniture, not news
REWORDED = 0.75       # word similarity at or above this: the same passage, reworded
UPDATES_ONLY = 0.35   # a 10-Q whose risk factors are under 35% of the previous filing's length
                      # only lists updates to the 10-K, so its "removed" list would be meaningless
MAX_ITEMS = 12        # cap each list, so one rewritten section can't flood the page
LOOK_BACK = 3         # earlier filings tried when the latest one has no Risk Factors section
WINDOW = 30           # new sentences searched for each old one inside a changed block (keeps it fast)

# A sentence ends at . ! or ? followed by space and a capital, digit, quote or bracket.
# Abbreviations like "U.S. Securities" split too, but the same way in both filings, so the
# comparison is unaffected.
_SENTENCE_END = re.compile(r'(?<=[.!?])\s+(?=["“(\[]?[A-Z0-9])')


def _is_risk_factors(code: str) -> bool:
    """10-K Item 1A is '10K-I1A'; a 10-Q's is under Part II, '10Q-P2-I1A'."""
    return code.endswith("-I1A")


def sentences(text: str) -> list[str]:
    """The section as a list of sentences, whitespace folded. Chunk breaks are ignored."""
    flat = " ".join(text.split())
    return [s for s in _SENTENCE_END.split(flat) if s]


def _word_similarity(a: str, b: str) -> float:
    """Share of words two passages have in common, in order (0 to 1)."""
    wa, wb = verify.normalize(a).split(), verify.normalize(b).split()
    m = SequenceMatcher(None, wa, wb, autojunk=False)
    if m.real_quick_ratio() < REWORDED or m.quick_ratio() < REWORDED:
        return 0.0  # cheap upper bounds say they can't be similar enough
    return m.ratio()


def _passage(sents: list[str]) -> str | None:
    """Join a run of sentences, or None if what is left is too short to matter."""
    text = " ".join(sents)
    return text if len(text.split()) >= MIN_WORDS else None


def _pair_block(old: list[str], new: list[str]):
    """Inside one changed block, pair old and new sentences one to one, in order.

    An old sentence is paired with the first later new sentence that is clearly the same
    sentence reworded (word similarity of REWORDED or more). Yields ("reworded", old, new),
    ("removed", old) or ("added", new) for runs of sentences, in document order.
    """
    j = 0
    run_old, run_new = [], []  # unpaired sentences waiting to be reported together
    for o in old:
        hit = next((k for k in range(j, min(len(new), j + WINDOW)) if _word_similarity(o, new[k]) >= REWORDED), None)
        if hit is None:
            run_old.append(o)
            continue
        run_new += new[j:hit]
        yield from _flush(run_old, run_new)
        run_old, run_new = [], []
        yield ("reworded", o, new[hit])
        j = hit + 1
    yield from _flush(run_old, run_new + new[j:])


def _flush(run_old, run_new):
    if run_old:
        yield ("removed", run_old)
    if run_new:
        yield ("added", run_new)


def diff_sentences(before: list[str], after: list[str]) -> dict:
    """Compare two sentence lists. Returns added, removed and reworded passages."""
    old_keys = [verify.normalize(s) for s in before]
    new_keys = [verify.normalize(s) for s in after]
    ops = SequenceMatcher(None, old_keys, new_keys, autojunk=False).get_opcodes()

    # Sentences that were only moved appear on both sides: drop them from the changes.
    gone = {old_keys[i] for tag, i1, i2, _, _ in ops if tag in ("delete", "replace") for i in range(i1, i2)}
    new = {new_keys[j] for tag, _, _, j1, j2 in ops if tag in ("insert", "replace") for j in range(j1, j2)}
    moved = gone & new

    added, removed, reworded = [], [], []
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            continue
        old_s = [before[i] for i in range(i1, i2) if old_keys[i] not in moved]
        new_s = [after[j] for j in range(j1, j2) if new_keys[j] not in moved]
        for kind, *texts in _pair_block(old_s, new_s):
            if kind == "reworded":
                reworded.append({"before": texts[0], "after": texts[1]})
            elif (p := _passage(texts[0])):
                (removed if kind == "removed" else added).append(p)
    return {"added": added, "removed": removed, "reworded": reworded}


def _risk_factors(conn, accession: str):
    return next((s for s in retrieval.sections_for_filing(conn, accession) if _is_risk_factors(s.code)), None)


def compare_risk_factors(conn, cik: str, accession: str, as_of: str) -> dict | None:
    """Risk factors of this 10-K/10-Q against the latest earlier 10-K or 10-Q that has them.

    as_of is the filing's own date: only filings visible then (this one and earlier) are read.
    None when the filing is not a 10-K/10-Q, has no Risk Factors section, or no earlier
    10-K/10-Q with one is stored.
    """
    visible = retrieval.filings_for(conn, cik, as_of=as_of, as_of_accession=accession)
    this = next((f for f in visible if f.accession == accession), None)
    if this is None or this.form not in FORMS:
        return None
    now_rf = _risk_factors(conn, accession)
    if now_rf is None:
        return None
    earlier = [f for f in visible if f.accession != accession and f.form in FORMS]
    prev, prev_rf = None, None
    for f in reversed(earlier[-LOOK_BACK:]):  # newest first
        prev_rf = _risk_factors(conn, f.accession)
        if prev_rf is not None:
            prev = f
            break
    if prev is None:
        return None

    d = diff_sentences(sentences(prev_rf.text), sentences(now_rf.text))
    # A short 10-Q section lists only what changed since the 10-K, so it leaves most of the
    # earlier text out on purpose: report what it adds or rewords, not what it "removed".
    updates_only = (this.form.startswith("10-Q")
                    and len(now_rf.text.split()) < UPDATES_ONLY * len(prev_rf.text.split()))
    if updates_only:
        d["removed"] = []
    return {"form": this.form, "filing_date": this.filing_date, "accession": accession,
            "prev_form": prev.form, "prev_date": prev.filing_date, "prev_accession": prev.accession,
            "section_title": now_rf.title, "updates_only": updates_only,
            "n_added": len(d["added"]), "n_removed": len(d["removed"]), "n_reworded": len(d["reworded"]),
            "added": d["added"][:MAX_ITEMS], "removed": d["removed"][:MAX_ITEMS], "reworded": d["reworded"][:MAX_ITEMS]}
