"""Detect and record failure modes.

Spec: docs/spec.md section 7, table `failures`.

The brief asks for an honest analysis of an imperfect system. A single
agreement number cannot give that, because the same score can come from an
agent that misses breaks or one that invents alerts, and those need opposite
fixes. Each category below separates one kind of wrongness so results.md can
say which one we actually have.

Eight categories are detected automatically here. `hindsight_leakage` is
detected automatically and then reviewed by hand; `wrong_criterion` is purely
manual, on a sample of 20 assessments.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict

from .dataset import QUARTERS
from .metrics import INITIAL_STATUS, Key, status_series, _group_by_pillar

CATEGORIES = (
    "unverified_quote", "missed_invalidation", "false_alert", "routing_miss",
    "over_abstention", "hindsight_leakage", "parse_failure", "stale_evidence",
    "schema_error", "wrong_criterion",
)


def record(conn, run_id: str, category: str, detail: str,
           pillar_uid: str | None = None, accession: str | None = None,
           detected_by: str = "auto") -> str:
    """Write one row to the failures table and return its id."""
    if category not in CATEGORIES:
        raise ValueError(f"unknown failure category: {category}")
    failure_id = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO failures
           (failure_id, run_id, category, pillar_uid, accession, detail, detected_by)
           VALUES (?,?,?,?,?,?,?)""",
        (failure_id, run_id, category, pillar_uid, accession, detail, detected_by),
    )
    return failure_id


# --- detectors that read the database ---------------------------------------


def detect_unverified_quotes(conn, run_id: str) -> list[dict]:
    """A quote the code could not find in the filing it cites.

    The evidence gate already downgrades such an assessment, but each one is
    still logged: a rising rate here means the model is paraphrasing inside
    quotation marks, which no amount of prompt wording has fully stopped.
    """
    rows = conn.execute(
        """SELECT q.section_id, q.text, a.pillar_uid, a.accession
           FROM evidence_quotes q
           JOIN assessments a ON a.assessment_id = q.assessment_id
           WHERE a.run_id = ? AND q.match_type = 'none'""",
        (run_id,),
    ).fetchall()
    return [
        {
            "category": "unverified_quote",
            "pillar_uid": r["pillar_uid"],
            "accession": r["accession"],
            "detail": f"quote not found in {r['section_id']}: {r['text'][:120]!r}",
        }
        for r in rows
    ]


def detect_parse_failures(conn, run_id: str) -> list[dict]:
    """Filings that fell back to chunking, or produced no text at all.

    A fallback parse means the assessor read 1,200-word blocks instead of named
    sections, so its citations cannot say "Part II Item 2" and the router had
    nothing meaningful to choose between.
    """
    # Only filings this run actually touched, not every bad parse in the database.
    rows = conn.execute(
        "SELECT accession, form, filing_date, parse_quality FROM filings "
        "WHERE parse_quality IN ('fallback', 'failed') AND accession IN ("
        "  SELECT accession FROM assessments WHERE run_id = ?"
        "  UNION SELECT accession FROM failures WHERE run_id = ? AND accession IS NOT NULL)",
        (run_id, run_id),
    ).fetchall()
    return [
        {
            "category": "parse_failure",
            "pillar_uid": None,
            "accession": r["accession"],
            "detail": f"{r['form']} filed {r['filing_date']} parsed as {r['parse_quality']}",
        }
        for r in rows
    ]


def detect_schema_errors(conn, run_id: str) -> list[dict]:
    """LLM calls that never produced valid output, even after the retry."""
    rows = conn.execute(
        "SELECT call_id, step, model, error FROM llm_calls WHERE run_id = ? AND ok = 0",
        (run_id,),
    ).fetchall()
    return [
        {
            "category": "schema_error",
            "pillar_uid": None,
            "accession": None,
            "detail": f"{r['step']} on {r['model']} failed: {(r['error'] or '')[:160]}",
        }
        for r in rows
    ]


def detect_stale_evidence(conn, run_id: str) -> list[dict]:
    """A quote that also appears in an earlier filing already assessed.

    The classic case is a 10-Q repeating, word for word, the press release
    attached to an 8-K two days earlier. Rating the pillar again on the same
    sentence produces a second alert for one piece of news, which is exactly
    the noise this product exists to remove.
    """
    rows = conn.execute(
        """SELECT a.pillar_uid, a.accession, a.as_of, q.text
           FROM evidence_quotes q
           JOIN assessments a ON a.assessment_id = q.assessment_id
           WHERE a.run_id = ? AND q.match_type IN ('exact','normalized')
           ORDER BY a.as_of""",
        (run_id,),
    ).fetchall()

    seen: dict[str, list[tuple[str, str]]] = defaultdict(list)
    out = []
    for row in rows:
        normalized = " ".join(row["text"].split()).lower()
        # Look up by pillar and quote text: only a repeat of the same sentence is stale.
        for earlier_accession, earlier_as_of in seen[f"{row['pillar_uid']}|{normalized}"]:
            if earlier_accession == row["accession"]:
                continue
            out.append({
                "category": "stale_evidence",
                "pillar_uid": row["pillar_uid"],
                "accession": row["accession"],
                "detail": (
                    f"quote already used for this pillar on {earlier_as_of} "
                    f"({earlier_accession}): {row['text'][:100]!r}"
                ),
            })
            break
        # Index by text so a repeat is found on the next filing.
        seen.setdefault(f"{row['pillar_uid']}|{normalized}", []).append(
            (row["accession"], row["as_of"])
        )
    return out


# --- the lookahead detector -------------------------------------------------

_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_QUARTER_YEAR_RE = re.compile(r"\bQ([1-4])\s*(?:of\s*)?((?:19|20)\d{2})\b", re.IGNORECASE)

_MONTHS = ("january february march april may june july august september "
           "october november december").split()
_MONTH_YEAR_RE = re.compile(
    r"\b(" + "|".join(_MONTHS) + r")\s+((?:19|20)\d{2})\b", re.IGNORECASE
)


def find_lookahead(rationale: str, as_of: str) -> list[str]:
    """Dates, years or quarters in a rationale that postdate as_of.

    Spec section 5: we cannot remove what the model remembers about these
    companies, but we can notice when it talks about something that had not
    happened yet.

    This over-reports by design. A filing legitimately discusses future
    periods -- guidance, maturity dates, a buyback authorisation running to
    2026 -- and quoting that is not leakage. Every hit is a prompt to read the
    rationale, not a verdict, which is why the spec marks this category
    "auto + manual review".
    """
    if not rationale:
        return []

    as_of_year = int(as_of[:4])
    found: list[str] = []
    # Character spans already explained by a more specific match, so that
    # "January 2025" is one finding and not also a bare "year 2025".
    covered: list[tuple[int, int]] = []

    for match in _ISO_DATE_RE.finditer(rationale):
        covered.append(match.span())
        if match.group(0) > as_of:
            found.append(f"date {match.group(0)}")

    for match in _QUARTER_YEAR_RE.finditer(rationale):
        covered.append(match.span())
        if int(match.group(2)) > as_of_year:
            found.append(f"quarter {match.group(0)}")

    for match in _MONTH_YEAR_RE.finditer(rationale):
        covered.append(match.span())
        if int(match.group(2)) > as_of_year:
            found.append(f"month {match.group(0)}")

    for match in _YEAR_RE.finditer(rationale):
        start, end = match.span()
        if any(c_start <= start and end <= c_end for c_start, c_end in covered):
            continue
        if int(match.group(0)) > as_of_year:
            found.append(f"year {match.group(0)}")

    # De-duplicate while keeping order, so one repeated year is one finding.
    seen: set[str] = set()
    return [f for f in found if not (f in seen or seen.add(f))]


def detect_hindsight_leakage(conn, run_id: str) -> list[dict]:
    """Rationales that mention a period later than the filing being assessed."""
    rows = conn.execute(
        "SELECT pillar_uid, accession, as_of, rationale FROM assessments WHERE run_id = ?",
        (run_id,),
    ).fetchall()

    out = []
    for row in rows:
        hits = find_lookahead(row["rationale"] or "", row["as_of"])
        if hits:
            out.append({
                "category": "hindsight_leakage",
                "pillar_uid": row["pillar_uid"],
                "accession": row["accession"],
                "detail": f"as_of {row['as_of']}, rationale mentions {', '.join(hits)}",
                "detected_by": "auto",
            })
    return out


# --- detectors that compare against the labels ------------------------------


def detect_missed_breaks(agent: dict[Key, str], human: dict[Key, str]) -> list[dict]:
    """The humans said INVALIDATED and the agent did not even say TO_REVIEW.

    The most expensive failure: the analyst keeps a position whose reason for
    existing has gone.
    """
    return [
        {
            "category": "missed_invalidation",
            "pillar_uid": f"{key[0]}:{key[1]}",
            "accession": None,
            "detail": f"{key[2]}: human INVALIDATED, agent {agent[key]}",
        }
        for key in sorted(set(agent) & set(human))
        if human[key] == "INVALIDATED" and agent[key] not in ("INVALIDATED", "TO_REVIEW")
    ]


def detect_routing_misses(assessed: set[Key], human: dict[Key, str]) -> list[dict]:
    """A pillar the humans found evidence for that the agent never assessed."""
    return [
        {
            "category": "routing_miss",
            "pillar_uid": f"{key[0]}:{key[1]}",
            "accession": None,
            "detail": f"{key[2]}: human labelled {label}, pillar never assessed",
        }
        for key, label in sorted(human.items())
        if label != "NO_NEW_EVIDENCE" and key not in assessed
    ]


def detect_over_abstention(agent: dict[Key, str], human: dict[Key, str]) -> list[dict]:
    """The agent declined to answer where a human read the same filings and did.

    Abstaining is the right behaviour when evidence genuinely conflicts. Doing
    it where a person found a clear answer is the agent being useless safely.
    """
    return [
        {
            "category": "over_abstention",
            "pillar_uid": f"{key[0]}:{key[1]}",
            "accession": None,
            "detail": f"{key[2]}: human {human[key]}, agent {agent[key]}",
        }
        for key in sorted(set(agent) & set(human))
        if agent[key] in ("UNCERTAIN", "NO_NEW_EVIDENCE")
        and human[key] not in ("NO_NEW_EVIDENCE",)
    ]


def detect_false_alerts(agent: dict[Key, str], human: dict[Key, str]) -> list[dict]:
    """Agent status changes the human record does not support."""
    human_by_pillar = _group_by_pillar(human)
    out = []

    for pillar_key, agent_quarters in _group_by_pillar(agent).items():
        if pillar_key not in human_by_pillar:
            continue
        agent_status = status_series(agent_quarters)
        human_status = status_series(human_by_pillar[pillar_key])

        previous_agent = previous_human = INITIAL_STATUS
        for quarter in QUARTERS:
            changed = agent_status[quarter] != previous_agent
            human_agrees = (
                human_status[quarter] != previous_human
                and human_status[quarter] == agent_status[quarter]
            )
            if changed and not human_agrees:
                out.append({
                    "category": "false_alert",
                    "pillar_uid": f"{pillar_key[0]}:{pillar_key[1]}",
                    "accession": None,
                    "detail": (
                        f"{quarter}: agent {previous_agent} -> {agent_status[quarter]}, "
                        f"human stayed {human_status[quarter]}"
                    ),
                })
            previous_agent = agent_status[quarter]
            previous_human = human_status[quarter]
    return out


# --- orchestration ----------------------------------------------------------


def detect_all(conn, run_id: str, agent: dict[Key, str], human: dict[Key, str],
               assessed: set[Key]) -> list[dict]:
    """Run every automatic detector and write the findings to the failures table."""
    findings: list[dict] = []
    findings += detect_unverified_quotes(conn, run_id)
    findings += detect_parse_failures(conn, run_id)
    findings += detect_schema_errors(conn, run_id)
    findings += detect_stale_evidence(conn, run_id)
    findings += detect_hindsight_leakage(conn, run_id)
    findings += detect_missed_breaks(agent, human)
    findings += detect_routing_misses(assessed, human)
    findings += detect_over_abstention(agent, human)
    findings += detect_false_alerts(agent, human)

    for finding in findings:
        record(
            conn, run_id, finding["category"], finding["detail"],
            pillar_uid=finding.get("pillar_uid"),
            accession=finding.get("accession"),
            detected_by=finding.get("detected_by", "auto"),
        )
    conn.commit()
    return findings


def summarize(findings: list[dict]) -> dict[str, int]:
    """Count per category, including the categories with no findings."""
    counts = {c: 0 for c in CATEGORIES}
    for finding in findings:
        counts[finding["category"]] += 1
    return counts
