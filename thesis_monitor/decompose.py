"""Thesis -> proposed pillars (docs/spec.md 6.3). The output goes to the analyst's
approval step, never straight to monitoring."""
import json
from datetime import datetime, timezone

from thesis_monitor import config, llm, prompts
from thesis_monitor.schemas import Decomposition, Pillar


def decompose(thesis_text: str, ticker: str, company: str, thesis_date: str,
              run_id: str) -> Decomposition:
    """One strong-model call that proposes 3 to 5 pillars plus untestable claims."""
    user = prompts.DECOMPOSE_USER.format(ticker=ticker, company_name=company,
                                         thesis_date=thesis_date, thesis_text=thesis_text)
    d = llm.call_structured(
        step="decompose", model=config.MODEL_STRONG,
        system=prompts.DECOMPOSE_SYSTEM, user=user,
        tool_name="submit_pillars", output_model=Decomposition,
        run_id=run_id, max_tokens=4000,  # 5 pillars with lists can pass the 2000 default
    )
    # Number pillars in code: ids are part of pillar_uid, so a repeated or odd id
    # from the model ("P2" twice, "Pillar 1") must never reach the database.
    d.pillars = [p.model_copy(update={"pillar_id": f"P{i}"}) for i, p in enumerate(d.pillars, 1)]
    return d


def save_proposed(conn, thesis_id: str, d: Decomposition) -> None:
    """Insert pillars with approval_state='proposed' and original_json.
    Raises sqlite3.IntegrityError if the thesis already has these pillars,
    so a rerun can never overwrite an analyst's approvals."""
    for p in d.pillars:
        conn.execute(
            "INSERT INTO pillars (pillar_uid, thesis_id, pillar_id, statement, confirms_if,"
            " breaks_if, evidence_sources, keywords, testability, approval_state, original_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?)",
            (f"{thesis_id}:{p.pillar_id}", thesis_id, p.pillar_id, p.statement, p.confirms_if,
             p.breaks_if, json.dumps(p.evidence_sources), json.dumps(p.keywords),
             p.testability, p.model_dump_json()),
        )
    conn.commit()


def _row(conn, pillar_uid: str):
    """The pillar's row. KeyError if the uid is unknown."""
    row = conn.execute("SELECT * FROM pillars WHERE pillar_uid = ?", (pillar_uid,)).fetchone()
    if row is None:
        raise KeyError(pillar_uid)
    return row


def approve(conn, pillar_uid: str, edited: Pillar | None) -> None:
    """Set 'approved' or 'edited' (if edited differs) and approved_at."""
    row = _row(conn, pillar_uid)
    original = Pillar.model_validate_json(row["original_json"])
    # No new edits: keep what is stored now (it may hold an earlier edit), not the original.
    current = Pillar(pillar_id=row["pillar_id"], statement=row["statement"],
                     confirms_if=row["confirms_if"], breaks_if=row["breaks_if"],
                     evidence_sources=json.loads(row["evidence_sources"]),
                     keywords=json.loads(row["keywords"]), testability=row["testability"])
    p = edited or current
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    # The edit log is original_json (never changed) next to the current columns.
    # pillar_id stays as stored: it is part of pillar_uid.
    same = p.model_dump(exclude={"pillar_id"}) == original.model_dump(exclude={"pillar_id"})
    state = "approved" if same else "edited"
    conn.execute(
        "UPDATE pillars SET statement = ?, confirms_if = ?, breaks_if = ?, evidence_sources = ?,"
        " keywords = ?, testability = ?, approval_state = ?, approved_at = ? WHERE pillar_uid = ?",
        (p.statement, p.confirms_if, p.breaks_if, json.dumps(p.evidence_sources),
         json.dumps(p.keywords), p.testability, state, now, pillar_uid),
    )
    conn.commit()


def reject(conn, pillar_uid: str) -> None:
    _row(conn, pillar_uid)  # KeyError on an unknown uid instead of a silent no-op
    conn.execute("UPDATE pillars SET approval_state = 'rejected', approved_at = NULL"
                 " WHERE pillar_uid = ?", (pillar_uid,))
    conn.commit()
