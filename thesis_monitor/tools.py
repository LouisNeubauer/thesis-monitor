"""Read-only tools for the assessor (docs/spec.md 4.3, 6.3). The model only sees
query-style arguments; cik, as_of and run_id are bound here by code, so the model
cannot read another company's filings or anything filed after as_of."""
import json
import re
from typing import Any, Callable

from thesis_monitor.route import _pid

MAX_RESULTS = 5
MAX_WORDS = 3000
MAX_PRIOR = 4
FORMS = ["10-K", "10-Q", "8-K"]

SPECS = [
    {
        "name": "search_sections",
        "description": (
            "Search this company's earlier filings (filed on or before the current date) "
            "for sections matching a query. Use it to find prior-period numbers or "
            "disclosures to compare against. Returns section ids with a short snippet; "
            "call get_section to read one."),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Words to look for, e.g. 'renewal rate'."},
                "form_types": {"type": "array", "items": {"type": "string", "enum": FORMS},
                               "description": "Filing types to search. Default: all three."},
                "max_results": {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_section",
        "description": ("Read the text of one filing section by its section_id. Sections "
                        "filed after the current date are refused."),
        "input_schema": {
            "type": "object",
            "properties": {
                "section_id": {"type": "string"},
                "max_words": {"type": "integer", "minimum": 100, "maximum": MAX_WORDS},
            },
            "required": ["section_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_prior_assessments",
        "description": ("Your earlier verdicts on a pillar in this run, newest first, "
                        "with rationale and quotes. Use it to tell new evidence from "
                        "facts you already assessed."),
        "input_schema": {
            "type": "object",
            "properties": {
                "pillar_id": {"type": "string", "description": "e.g. 'P2'"},
                "n": {"type": "integer", "minimum": 1, "maximum": MAX_PRIOR},
            },
            "required": ["pillar_id"],
            "additionalProperties": False,
        },
    },
]


def _clamp(value, low: int, high: int, default: int) -> int:
    """Hold model-supplied numbers to the spec's limits, whatever the model sends."""
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _first_words(text: str, n: int) -> tuple[str, bool]:
    """Cut after the nth word but keep the original spacing (quotes are checked against it)."""
    words = list(re.finditer(r"\S+", text))
    if len(words) <= n:
        return text, False
    return text[:words[n - 1].end()], True


def make_tools(conn, cik: str, as_of: str, run_id: str, pillar_uid_prefix: str
               ) -> tuple[list[dict], dict[str, Callable]]:
    """Return Claude tool specs and handlers with cik/as_of/run_id bound.
    Handlers return JSON-ready values. A mistake the model can fix (unknown id,
    later filing) comes back as {"error": ...} instead of an exception."""
    # Workstream A module; imported here so this file loads before retrieval.py exists.
    from thesis_monitor import retrieval

    def forms_by_accession() -> dict[str, str]:
        """This company's filings up to as_of. Read through retrieval, per the project rule."""
        return {f.accession: f.form for f in retrieval.filings_for(conn, cik, as_of)}

    def search_sections(query: str, form_types: list[str] | None = None,
                        max_results: int = MAX_RESULTS) -> Any:
        wanted = form_types if isinstance(form_types, list) else []
        forms = [f for f in wanted if f in FORMS] or FORMS
        return retrieval.search_sections(conn, cik, as_of, str(query), forms,
                                         _clamp(max_results, 1, MAX_RESULTS, MAX_RESULTS))

    def get_section(section_id: str, max_words: int = MAX_WORDS) -> Any:
        # One message for unknown, later and other-company ids, so the reply never
        # reveals that a later filing exists (point-in-time leak).
        missing = {"error": f"No section {section_id} available as of {as_of}. "
                            "Use search_sections to find section ids."}
        try:
            s = retrieval.get_section(conn, str(section_id), as_of)
        except (PermissionError, KeyError):
            return missing
        if s.accession not in forms_by_accession():  # another company's filing
            return missing
        text, truncated = _first_words(s.text, _clamp(max_words, 100, MAX_WORDS, MAX_WORDS))
        return {"section_id": s.section_id, "title": s.title, "filing_date": s.filing_date,
                "text": text, "truncated": truncated}

    def get_prior_assessments(pillar_id: str, n: int = 2) -> Any:
        pillar_uid = pillar_uid_prefix + _pid(str(pillar_id))  # "p1", 1, "Pillar 1" -> P1; this thesis only
        # ponytail: strictly before as_of, so a resumed run never shows the model its own
        # verdict on the filing being assessed. This also hides same-day earlier filings;
        # the spec's (filing_date, accession) rule needs the current accession, which
        # make_tools' signature does not receive.
        rows = conn.execute(
            "SELECT assessment_id, as_of, accession, verdict_final, rationale FROM assessments"
            " WHERE run_id = ? AND pillar_uid = ? AND as_of < ?"
            " ORDER BY as_of DESC, created_at DESC LIMIT ?",
            (run_id, pillar_uid, as_of, _clamp(n, 1, MAX_PRIOR, 2)),
        ).fetchall()
        forms = forms_by_accession() if rows else {}
        return [{
            "as_of": r["as_of"], "form": forms.get(r["accession"]), "verdict": r["verdict_final"],
            "rationale": r["rationale"],
            # Only quotes the verifier found in the filing; never hand back made-up evidence.
            "quotes": [{"section_id": q["section_id"], "text": q["text"]} for q in conn.execute(
                "SELECT section_id, text FROM evidence_quotes WHERE assessment_id = ?"
                " AND match_type IN ('exact', 'normalized') ORDER BY rowid",
                (r["assessment_id"],))],
        } for r in rows]

    handlers = {"search_sections": search_sections, "get_section": get_section,
                "get_prior_assessments": get_prior_assessments}
    return json.loads(json.dumps(SPECS)), handlers  # fresh copy: callers may edit specs
