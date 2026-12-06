"""SQLite schema and connection. Shared file: the DDL is copied verbatim from docs/spec.md section 6.1."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from thesis_monitor import config

DDL = """
CREATE TABLE IF NOT EXISTS theses (
  thesis_id TEXT PRIMARY KEY,           -- e.g. "vic_xyz_2023"
  ticker TEXT NOT NULL, cik TEXT NOT NULL, company_name TEXT,
  thesis_date TEXT NOT NULL,            -- ISO date
  window_end TEXT,                      -- thesis_date + 12 months for eval
  text_path TEXT NOT NULL,              -- data/private/theses/<id>.md (gitignored)
  split TEXT CHECK (split IN ('dev','test','demo')),
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS pillars (
  pillar_uid TEXT PRIMARY KEY,          -- "<thesis_id>:<pillar_id>"
  thesis_id TEXT NOT NULL REFERENCES theses(thesis_id),
  pillar_id TEXT NOT NULL,              -- "P1".."P5"
  statement TEXT NOT NULL, confirms_if TEXT NOT NULL, breaks_if TEXT NOT NULL,
  evidence_sources TEXT,                -- JSON list
  keywords TEXT,                        -- JSON list (agent-proposed)
  baseline_keywords TEXT,               -- JSON list (human-written, eval only)
  testability TEXT,
  approval_state TEXT CHECK (approval_state IN ('proposed','approved','edited','rejected')),
  original_json TEXT,                   -- decomposer output before edits
  approved_at TEXT
);
CREATE TABLE IF NOT EXISTS filings (
  accession TEXT PRIMARY KEY, cik TEXT NOT NULL, form TEXT NOT NULL,
  filing_date TEXT NOT NULL, report_date TEXT, items TEXT,
  primary_url TEXT, local_dir TEXT, is_amendment INTEGER DEFAULT 0,
  parse_quality TEXT CHECK (parse_quality IN ('ok','fallback','failed'))
);
CREATE TABLE IF NOT EXISTS sections (
  section_id TEXT PRIMARY KEY, accession TEXT REFERENCES filings(accession),
  cik TEXT, form TEXT, filing_date TEXT,
  code TEXT, title TEXT, text TEXT, word_count INTEGER
);
CREATE TABLE IF NOT EXISTS assessments (
  assessment_id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
  pillar_uid TEXT REFERENCES pillars(pillar_uid), accession TEXT, as_of TEXT,
  verdict_raw TEXT, verdict_final TEXT, confidence TEXT, criteria_met TEXT,
  rationale TEXT, missing_information TEXT,
  n_tool_calls INTEGER, tool_trace TEXT,   -- JSON list of {tool, args, n_results}
  model TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS evidence_quotes (
  quote_id TEXT PRIMARY KEY, assessment_id TEXT REFERENCES assessments(assessment_id),
  section_id TEXT, text TEXT,
  match_type TEXT CHECK (match_type IN ('exact','normalized','none')),
  char_offset INTEGER, paragraph_no INTEGER
);
CREATE TABLE IF NOT EXISTS status_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, pillar_uid TEXT,
  as_of TEXT, accession TEXT, old_status TEXT, new_status TEXT,
  assessment_id TEXT, changed INTEGER
);
CREATE TABLE IF NOT EXISTS alerts (
  alert_id TEXT PRIMARY KEY, run_id TEXT, pillar_uid TEXT, accession TEXT, as_of TEXT,
  old_status TEXT, new_status TEXT, kind TEXT CHECK (kind IN ('status_change','review')),
  needs_review INTEGER, reason TEXT, card_line TEXT,
  analyst_feedback TEXT CHECK (analyst_feedback IN ('agree','disagree') OR analyst_feedback IS NULL),
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS llm_calls (
  call_id TEXT PRIMARY KEY, run_id TEXT, step TEXT, model TEXT,
  input_tokens INTEGER, output_tokens INTEGER, latency_ms INTEGER, ok INTEGER, error TEXT
);
CREATE TABLE IF NOT EXISTS failures (
  failure_id TEXT PRIMARY KEY, run_id TEXT, category TEXT, pillar_uid TEXT,
  accession TEXT, detail TEXT, detected_by TEXT CHECK (detected_by IN ('auto','manual'))
);
"""


def connect(db_path: str | None = None) -> sqlite3.Connection:
    """Open the SQLite DB with row_factory=sqlite3.Row and foreign keys on."""
    path = Path(db_path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)  # data/ may not exist on a fresh clone
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create all tables if missing. Idempotent."""
    conn.executescript(DDL)


def new_run_id(label: str) -> str:
    """Return '<label>-<UTC timestamp>' used to tag rows from one run."""
    return f"{label}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
