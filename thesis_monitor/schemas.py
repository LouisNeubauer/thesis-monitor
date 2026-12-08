"""Shared pydantic types. Copied verbatim from docs/spec.md 6.2; change the spec first."""
from typing import Literal
from pydantic import BaseModel, Field

Verdict = Literal["ON_TRACK", "TO_REVIEW", "INVALIDATED", "NO_NEW_EVIDENCE", "UNCERTAIN"]
Status = Literal["ON_TRACK", "TO_REVIEW", "INVALIDATED"]

class Pillar(BaseModel):
    pillar_id: str
    statement: str
    confirms_if: str
    breaks_if: str
    evidence_sources: list[str]
    keywords: list[str] = []
    testability: Literal["high", "medium", "low"] = "medium"

class Decomposition(BaseModel):
    pillars: list[Pillar] = Field(min_length=3, max_length=5)
    untestable_claims: list[str] = []

class FilingRecord(BaseModel):
    accession: str; cik: str; form: str; filing_date: str
    report_date: str | None = None; items: list[str] = []
    primary_doc: str; is_amendment: bool = False

class Section(BaseModel):
    section_id: str; accession: str; form: str; filing_date: str
    code: str; title: str; text: str; word_count: int

class Route(BaseModel):
    pillar_id: str; touched: bool
    section_ids: list[str] = Field(default=[], max_length=4); reason: str

class Quote(BaseModel):
    section_id: str; text: str

class Assessment(BaseModel):
    pillar_id: str; verdict: Verdict
    confidence: Literal["high", "medium", "low"]
    criteria_met: Literal["confirms_if", "breaks_if", "neither", "both"]
    rationale: str; quotes: list[Quote] = Field(default=[], max_length=3)
    missing_information: str | None = None

class VerifiedQuote(Quote):
    match_type: Literal["exact", "normalized", "none"]
    char_offset: int | None; paragraph_no: int | None
