"""Pillar status, written by code (docs/spec.md 4.1 and 6.3). The model gives a verdict;
these rules decide the status, the alert and whether the analyst must review."""
import json
import uuid

from thesis_monitor.schemas import Assessment, FilingRecord, VerifiedQuote

INITIAL = "INTACT"  # spec open decision 4: status at approval
MOVES = {"INTACT", "WEAKENING", "BROKEN"}  # verdicts that set status; the others carry it forward
ACTIONS = {"BROKEN": "Review position.",
           "WEAKENING": "Re-read thesis assumption before next filing.",
           "INTACT": "No action needed."}
REVIEW_ACTION = "Read the cited section."
# A quote this short ("5%", "decline") is found in almost any filing, so it proves nothing.
# 15 characters: the shortest quote in the v1 eval is 18 (a table row), so no result changes.
MIN_QUOTE_CHARS = 15


def current_status(conn, pillar_uid: str, run_id: str) -> str:
    row = conn.execute("SELECT new_status FROM status_history WHERE pillar_uid = ? AND run_id = ?"
                       " ORDER BY id DESC LIMIT 1", (pillar_uid, run_id)).fetchone()
    return row["new_status"] if row else INITIAL


def card_line(pillar_id: str, old: str, new: str, filing: FilingRecord,
              vq: VerifiedQuote, section_title: str, confidence: str) -> str:
    """'P2 BROKEN (was INTACT). 10-Q filed 2024-05-02, Part II Item 2, para 3:
    "<quote>". Confidence: high. Suggested action: review position.'"""
    para = f", para {vq.paragraph_no}" if vq.paragraph_no is not None else ""
    return (f"{pillar_id} {new} (was {old}). {filing.form} filed {filing.filing_date}, "
            f'{section_title}{para}: "{vq.text}". Confidence: {confidence}. '
            f"Suggested action: {ACTIONS[new]}")


def _section_title(conn, section_id: str, as_of: str) -> str:
    """Title for the card, read through retrieval (project rule); the id if unavailable."""
    from thesis_monitor import retrieval  # Workstream A; lazy so this file loads before it exists
    try:
        return retrieval.get_section(conn, section_id, as_of).title
    except (KeyError, PermissionError):
        return section_id


def apply_assessment(conn, pillar_uid: str, a: Assessment, vq: list[VerifiedQuote],
                     filing: FilingRecord, run_id: str, parse_quality: str) -> dict:
    """1) If verdict in {INTACT,WEAKENING,BROKEN} and no quote verified -> UNCERTAIN.
    2) Status rules from section 4.1 (carry forward, BROKEN->INTACT hysteresis).
    3) Write assessment, quotes, status_history. 4) Alert on change; set
    needs_review per escalation rules. Returns {'old','new','alert_id'|None}
    plus 'assessment_id' and 'needs_review'. Commits, or rolls back on error.
    Filings must be applied in date order (monitor does this).

    Rule 1 is read as "no verified quote from this filing": the verdicts are defined
    by what the new filing contains, and the card must cite the filing it names. A quote
    under MIN_QUOTE_CHARS does not count as verified, and it sends the card to review."""
    found = [q for q in vq if q.match_type in ("exact", "normalized")]
    verified = [q for q in found if q.section_id.startswith(filing.accession + ":")
                and len(q.text.strip()) >= MIN_QUOTE_CHARS]
    final = "UNCERTAIN" if a.verdict in MOVES and not verified else a.verdict

    old = current_status(conn, pillar_uid, run_id)
    new = final if final in MOVES else old
    if old == "BROKEN" and new == "INTACT" and a.confidence != "high":
        new = "WEAKENING"  # hysteresis: a recovery needs high confidence
    changed = new != old

    # Escalation rules (spec 4.1). The UNCERTAIN streak looks at this pillar's previous
    # assessment in this run, i.e. the previous filing that touched it.
    prev = conn.execute("SELECT verdict_final FROM assessments WHERE pillar_uid = ? AND run_id = ?"
                        " ORDER BY as_of DESC, created_at DESC, rowid DESC LIMIT 1",
                        (pillar_uid, run_id)).fetchone()
    reasons = []
    if a.verdict == "BROKEN":  # the model's own call, even if rule 1 downgraded it
        reasons.append("verdict BROKEN")
    if changed and a.confidence == "low":
        reasons.append("status change at low confidence")
    if final == "UNCERTAIN" and prev and prev["verdict_final"] == "UNCERTAIN":
        reasons.append("UNCERTAIN twice in a row")
    if any(q.match_type == "none" for q in vq):
        reasons.append("a quote failed verification")
    if any(len(q.text.strip()) < MIN_QUOTE_CHARS for q in found):
        reasons.append("a quote is too short to count as evidence")
    if parse_quality == "fallback" and filing.form.split("/")[0] in ("10-K", "10-Q"):
        reasons.append(f"{filing.form} fell back to chunk parsing")
    needs_review = bool(reasons)

    # Look up the card's section title before writing anything, so a failure here
    # leaves no half-written rows.
    pillar_id = pillar_uid.split(":")[-1]
    line = None
    if changed:  # a status move always has a verified quote from this filing (rule 1)
        line = card_line(pillar_id, old, new, filing, verified[0],
                         _section_title(conn, verified[0].section_id, filing.filing_date), a.confidence)
    elif needs_review:
        line = (f"{pillar_id} review ({final}, status {new}): {'; '.join(reasons)}. "
                f"{filing.form} filed {filing.filing_date}. Suggested action: {REVIEW_ACTION}")

    assessment_id = uuid.uuid4().hex
    alert_id = uuid.uuid4().hex if line else None
    with conn:  # all rows or none; commits (llm.py logs on its own connection)
        _write(conn, assessment_id, alert_id, line, run_id, pillar_uid, a, vq, filing,
               final, old, new, changed, needs_review, reasons)
    return {"old": old, "new": new, "alert_id": alert_id, "assessment_id": assessment_id,
            "needs_review": needs_review}


def _write(conn, assessment_id, alert_id, line, run_id, pillar_uid, a, vq, filing,
           final, old, new, changed, needs_review, reasons) -> None:
    conn.execute(
        "INSERT INTO assessments (assessment_id, run_id, pillar_uid, accession, as_of, verdict_raw,"
        " verdict_final, confidence, criteria_met, rationale, missing_information)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (assessment_id, run_id, pillar_uid, filing.accession, filing.filing_date, a.verdict, final,
         a.confidence, a.criteria_met, a.rationale, a.missing_information))
    for q in vq:
        conn.execute(
            "INSERT INTO evidence_quotes (quote_id, assessment_id, section_id, text, match_type,"
            " char_offset, paragraph_no) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, assessment_id, q.section_id, q.text, q.match_type,
             q.char_offset, q.paragraph_no))
    conn.execute(
        "INSERT INTO status_history (run_id, pillar_uid, as_of, accession, old_status, new_status,"
        " assessment_id, changed) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, pillar_uid, filing.filing_date, filing.accession, old, new, assessment_id, int(changed)))
    if alert_id:
        conn.execute(
            "INSERT INTO alerts (alert_id, run_id, pillar_uid, accession, as_of, old_status, new_status,"
            " kind, needs_review, reason, card_line) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (alert_id, run_id, pillar_uid, filing.accession, filing.filing_date, old, new,
             "status_change" if changed else "review", int(needs_review), json.dumps(reasons), line))


# ---------- analyst and PM notes on alert cards (Tool_Changes items 1, 2 and 3) ----------
# Kept in its own table so db.py's schema stays as the spec has it. Each row is one comment
# on one alert card, tagged by role, with an optional logged decision.
NOTE_ROLES = ("analyst", "pm")
DECISIONS = ("add", "hold", "trim", "sell")


def ensure_notes_table(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS alert_notes ("
                 " note_id TEXT PRIMARY KEY, alert_id TEXT, role TEXT, text TEXT, decision TEXT,"
                 " created_at TEXT DEFAULT CURRENT_TIMESTAMP)")


def add_note(conn, alert_id: str, role: str, text: str, decision: str | None = None) -> None:
    """Store one comment. Only the analyst logs a decision."""
    assert role in NOTE_ROLES, role
    if decision is not None:
        assert role == "analyst" and decision in DECISIONS, (role, decision)
    ensure_notes_table(conn)
    with conn:
        conn.execute("INSERT INTO alert_notes (note_id, alert_id, role, text, decision) VALUES (?, ?, ?, ?, ?)",
                     (uuid.uuid4().hex, alert_id, role, text.strip(), decision))


def notes_for(conn, alert_id: str) -> list:
    ensure_notes_table(conn)
    return conn.execute("SELECT * FROM alert_notes WHERE alert_id = ? ORDER BY created_at, rowid",
                        (alert_id,)).fetchall()


def analyst_rulings(conn, pillar_uid: str, before: str, n: int = 3) -> list[dict]:
    """The analyst's past agree/disagree rulings on cards for this pillar, newest first.
    Only cards dated before `before`, so a replay never sees a ruling from the future.
    Any run counts: a ruling is about the analyst's judgment, not one run's state."""
    ensure_notes_table(conn)
    rows = conn.execute(
        "SELECT alert_id, as_of, old_status, new_status, kind, analyst_feedback FROM alerts"
        " WHERE pillar_uid = ? AND as_of < ? AND analyst_feedback IS NOT NULL"
        " ORDER BY as_of DESC, created_at DESC LIMIT ?", (pillar_uid, before, n)).fetchall()
    out = []
    for r in rows:
        notes = conn.execute("SELECT text FROM alert_notes WHERE alert_id = ? AND role = 'analyst' AND text != ''"
                             " ORDER BY created_at, rowid", (r["alert_id"],)).fetchall()
        out.append({"as_of": r["as_of"], "call": (f"{r['old_status']} to {r['new_status']}" if r["kind"] == "status_change"
                                                  else f"review request at {r['new_status']}"),
                    "feedback": r["analyst_feedback"], "comment": " ".join(x["text"] for x in notes)})
    return out
