"""Self-check (docs/self_check_spec.md): when state.check_reasons flags a verdict as weak,
the strong model re-reads the cited sections and confirms or revises the verdict before
the status moves. This replaces the old review card that asked the analyst to judge it."""
from thesis_monitor import assess, config, llm, prompts
from thesis_monitor.schemas import Assessment, FilingRecord, Pillar, Section, VerifiedQuote


def self_check(pillar: Pillar, current_status: str, filing: FilingRecord, a: Assessment,
               vq: list[VerifiedQuote], reasons: list[str], sections: list[Section],
               prior_block: str, run_id: str) -> Assessment:
    """One structured call on MODEL_STRONG (a reviewer at least as strong as the assessor).
    `sections` are what to show: this filing's cited (or routed) sections plus any earlier
    section the verdict quoted, so a trend verdict keeps its comparison figure. `prior_block`
    is prompts.render_prior_block output, as the assessor saw it. Returns the assessment to
    apply. The caller verifies its quotes again; state.py's rule 1 still turns an
    unsupported moving verdict into UNCERTAIN."""
    user = prompts.SELFCHECK_USER.format(
        pillar_id=pillar.pillar_id, statement=pillar.statement, confirms_if=pillar.confirms_if,
        breaks_if=pillar.breaks_if, current_status=current_status, prior_assessments_block=prior_block,
        form=filing.form, filing_date=filing.filing_date, accession=filing.accession,
        verdict=a.verdict, confidence=a.confidence, criteria_met=a.criteria_met,
        rationale=a.rationale, quotes_block=prompts.render_checked_quotes(vq),
        reasons="; ".join(reasons),
        excerpts_block=assess.build_excerpts(sections, pillar, config.EXCERPT_WORD_BUDGET),
    )
    out = llm.call_structured(
        step="self_check", model=config.MODEL_STRONG,
        system=prompts.SELFCHECK_SYSTEM.format(as_of=filing.filing_date), user=user,
        tool_name="submit_assessment", output_model=Assessment, run_id=run_id,
        max_tokens=8000)  # models think by default; thinking counts against max_tokens
    out.pillar_id = pillar.pillar_id  # the model may echo a different id; the caller's is right
    return out
