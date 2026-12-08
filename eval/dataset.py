"""Load the evaluation dataset and map dates onto quarters.

Spec: docs/spec.md section 7. The files live in data/private/eval/ and are
gitignored, because the source theses are third-party write-ups.

    theses.jsonl        one position per line
    pillars_frozen.jsonl  approved pillars, frozen before labelling starts
    labels_<name>.csv   one labeller's judgements
    labelers.csv        who labelled what, and whether they knew the outcome
    labels_final.csv    the reconciled labels
    disagreements.csv   what the two labellers disagreed on, and why
"""

from __future__ import annotations

import calendar
import csv
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from thesis_monitor.config import REPO_ROOT

EVAL_DIR = REPO_ROOT / "data" / "private" / "eval"

# The four labels a human may assign. The agent may also answer UNCERTAIN,
# which is why the confusion matrix is 4 human classes x 5 agent classes.
HUMAN_LABELS = ("ON_TRACK", "TO_REVIEW", "INVALIDATED", "NO_NEW_EVIDENCE")
AGENT_LABELS = HUMAN_LABELS + ("UNCERTAIN",)

QUARTERS = ("Q1", "Q2", "Q3", "Q4")


# --- records ----------------------------------------------------------------


@dataclass
class ThesisRow:
    thesis_id: str
    ticker: str
    thesis_date: str
    window_end: str
    text_path: str
    split: str                       # 'dev', 'test' or 'demo'
    mask_terms: list[str] = field(default_factory=list)


@dataclass
class FrozenPillar:
    thesis_id: str
    pillar_id: str
    statement: str
    confirms_if: str
    breaks_if: str
    keywords: list[str] = field(default_factory=list)
    baseline_keywords: list[str] = field(default_factory=list)


@dataclass
class Label:
    thesis_id: str
    pillar_id: str
    quarter: str
    label: str
    evidence_accession: str = ""
    evidence_note: str = ""
    minutes_spent: str = ""
    labeler: str = ""


# --- dates ------------------------------------------------------------------


def add_months(d: date, months: int) -> date:
    """Add whole months, clamping the day to the end of the target month.

    31 January plus one month is 28 (or 29) February, not an error. Thesis
    dates land on arbitrary days, so this comes up.
    """
    total = d.month - 1 + months
    year = d.year + total // 12
    month = total % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def quarter_bounds(thesis_date: str) -> list[tuple[str, str, str]]:
    """The four evaluation quarters as (name, start, end_exclusive).

    Quarters are consecutive three-month windows measured from the thesis date
    (spec section 7), NOT the company's fiscal quarters. Fiscal quarters would
    line up better with 10-Q dates but differ by company, which would make the
    six positions incomparable.
    """
    start = date.fromisoformat(thesis_date)
    bounds = []
    for i, name in enumerate(QUARTERS):
        q_start = add_months(start, 3 * i)
        q_end = add_months(start, 3 * (i + 1))
        bounds.append((name, q_start.isoformat(), q_end.isoformat()))
    return bounds


def quarter_of(thesis_date: str, filing_date: str) -> str | None:
    """Which evaluation quarter a filing falls in, or None if outside the year.

    The window is half-open: a filing exactly on a boundary belongs to the
    later quarter, so no filing is ever counted twice.
    """
    for name, start, end in quarter_bounds(thesis_date):
        if start <= filing_date < end:
            return name
    return None


def window_end_for(thesis_date: str) -> str:
    """Twelve months after the thesis date: the end of the evaluation window."""
    return add_months(date.fromisoformat(thesis_date), 12).isoformat()


# --- loaders ----------------------------------------------------------------


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. The evaluation dataset lives in "
            f"{EVAL_DIR} and is gitignored; see docs/spec.md section 7."
        )
    rows = []
    for n, line in enumerate(path.read_text().splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path} line {n} is not valid JSON: {exc}") from exc
    return rows


def load_theses(split: str | None = None, eval_dir: Path | None = None) -> list[ThesisRow]:
    """Load theses.jsonl, optionally filtered to one split.

    window_end is filled in from the thesis date when the file leaves it out,
    so the twelve-month rule holds even if someone forgets the column.
    """
    path = (eval_dir or EVAL_DIR) / "theses.jsonl"
    out = []
    for row in _read_jsonl(path):
        thesis = ThesisRow(
            thesis_id=row["thesis_id"],
            ticker=row["ticker"],
            thesis_date=row["thesis_date"],
            window_end=row.get("window_end") or window_end_for(row["thesis_date"]),
            text_path=row.get("text_path", ""),
            split=row.get("split", "test"),
            mask_terms=row.get("mask_terms", []),
        )
        if split is None or thesis.split == split:
            out.append(thesis)
    return out


def load_frozen_pillars(eval_dir: Path | None = None) -> list[FrozenPillar]:
    """Load pillars_frozen.jsonl.

    These are frozen before labelling starts, so that a later prompt change
    cannot invalidate labels that were made against the old pillars.
    """
    path = (eval_dir or EVAL_DIR) / "pillars_frozen.jsonl"
    return [
        FrozenPillar(
            thesis_id=row["thesis_id"],
            pillar_id=row["pillar_id"],
            statement=row.get("statement", ""),
            confirms_if=row.get("confirms_if", ""),
            breaks_if=row.get("breaks_if", ""),
            keywords=row.get("keywords", []),
            baseline_keywords=row.get("baseline_keywords", []),
        )
        for row in _read_jsonl(path)
    ]


def load_labels(path: Path, labeler: str = "") -> list[Label]:
    """Load one labels CSV.

    Unknown labels are rejected rather than silently counted: a typo like
    'INTAKT' would otherwise show up as disagreement between the labellers.
    """
    if not path.exists():
        raise FileNotFoundError(f"{path} not found")

    out = []
    with path.open(newline="") as fh:
        for n, row in enumerate(csv.DictReader(fh), start=2):
            label = (row.get("label") or "").strip().upper()
            if label not in HUMAN_LABELS:
                raise ValueError(
                    f"{path} line {n}: label {label!r} is not one of {HUMAN_LABELS}"
                )
            out.append(
                Label(
                    thesis_id=(row.get("thesis_id") or "").strip(),
                    pillar_id=(row.get("pillar_id") or "").strip(),
                    quarter=(row.get("quarter") or "").strip().upper(),
                    label=label,
                    evidence_accession=(row.get("evidence_accession") or "").strip(),
                    evidence_note=(row.get("evidence_note") or "").strip(),
                    minutes_spent=(row.get("minutes_spent") or "").strip(),
                    labeler=labeler or (row.get("labeler") or "").strip(),
                )
            )
    return out


def labels_by_key(labels: list[Label]) -> dict[tuple[str, str, str], str]:
    """Index labels by (thesis_id, pillar_id, quarter), the evaluation unit."""
    return {(l.thesis_id, l.pillar_id, l.quarter): l.label for l in labels}
