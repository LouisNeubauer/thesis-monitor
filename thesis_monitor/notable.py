"""Other notable items per filing (Tool_Changes item 10).

Keystone assesses a filing only against the approved pillars. This adds a short list of the
other qualitative changes in the filing that touch no pillar, such as a new CEO, a new lawsuit
or a new risk factor, so the analyst does not miss them.

One fast-model call per filing and position, off by default (config.NOTABLE_ITEMS). Like the
assessor's quotes, every item must quote the filing word for word: items whose quote is not
found in the filing are dropped, so nothing reaches the analyst unsupported.
"""
import json

from pydantic import BaseModel, Field

from thesis_monitor import config, llm, prompts, verify

FORMS = ("10-K", "10-Q", "8-K")  # and their amendments; other forms (Form 4, 13G) are skipped
SECTION_CHARS = 8000             # text read per section, so one long section can't crowd out the rest
TOTAL_CHARS = 60000              # text read per filing (about 15k tokens on the fast model)


class NotableItem(BaseModel):
    headline: str
    section_id: str
    quote: str


class NotableItems(BaseModel):
    items: list[NotableItem] = Field(default=[], max_length=5)


def ensure_table(conn) -> None:
    """One row per filing and position: the verified items as JSON (an empty list counts as done)."""
    conn.execute("CREATE TABLE IF NOT EXISTS filing_notes ("
                 " run_id TEXT, thesis_id TEXT, accession TEXT, form TEXT, filing_date TEXT, items TEXT,"
                 " created_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (run_id, thesis_id, accession))")


def _sections_block(sections) -> str:
    parts, total = [], 0
    for s in sections:
        text = s.text[:SECTION_CHARS]
        if total + len(text) > TOTAL_CHARS:
            text = text[:max(0, TOTAL_CHARS - total)]
        if not text:
            break
        parts.append(f"[section_id: {s.section_id}] {s.title}\n{text}")
        total += len(text)
    return "\n\n".join(parts)


def find_notable(filing, sections, pillars, run_id: str) -> list[dict]:
    """Ask the fast model for notable items, then keep only those whose quote is in the filing."""
    user = prompts.NOTABLE_USER.format(
        form=filing.form, filing_date=filing.filing_date,
        pillars_block="\n".join(f"{p.pillar_id}: {p.statement}" for p in pillars),
        sections_block=_sections_block(sections))
    out = llm.call_structured("notable", config.MODEL_FAST, prompts.NOTABLE_SYSTEM, user,
                              "submit_notable_items", NotableItems, run_id,
                              max_tokens=8000)  # thinking counts against max_tokens; 1500 cut answers off
    by_id = {s.section_id: s for s in sections}
    kept = []
    for it in out.items:
        section = by_id.get(it.section_id)
        if section is None:
            continue
        match_type, _, para = verify.locate_quote(it.quote, section.text)
        if match_type == "none":  # not in the filing: drop it, as with the assessor's quotes
            continue
        kept.append({"headline": it.headline.strip(), "section_id": it.section_id, "section": section.title,
                     "quote": it.quote.strip(), "paragraph_no": para})
    return kept


def note_filing(conn, thesis_id: str, filing, sections, pillars, run_id: str) -> list[dict] | None:
    """find_notable for one filing of one position, stored in filing_notes. None when skipped
    (other form type, or already done in this run)."""
    if not filing.form.startswith(FORMS):
        return None
    ensure_table(conn)
    done = conn.execute("SELECT 1 FROM filing_notes WHERE run_id = ? AND thesis_id = ? AND accession = ?",
                        (run_id, thesis_id, filing.accession)).fetchone()
    if done:
        return None
    conn.commit()  # llm.py logs on its own connection; never call it with a write open
    items = find_notable(filing, sections, pillars, run_id)
    with conn:
        conn.execute("INSERT INTO filing_notes (run_id, thesis_id, accession, form, filing_date, items)"
                     " VALUES (?, ?, ?, ?, ?, ?)",
                     (run_id, thesis_id, filing.accession, filing.form, filing.filing_date, json.dumps(items)))
    return items


def notes_for(conn, thesis_id: str, run_id: str) -> list[dict]:
    """Stored items for one position, newest filing first, one dict per filing that had any."""
    ensure_table(conn)
    rows = conn.execute("SELECT accession, form, filing_date, items FROM filing_notes WHERE run_id = ?"
                        " AND thesis_id = ? ORDER BY filing_date DESC, accession DESC", (run_id, thesis_id))
    out = []
    for r in rows:
        items = json.loads(r["items"])
        if items:
            out.append({"accession": r["accession"], "form": r["form"], "filing_date": r["filing_date"], "items": items})
    return out
