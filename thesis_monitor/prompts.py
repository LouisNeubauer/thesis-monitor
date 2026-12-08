"""Prompt text, copied from docs/spec.md 4.2. Fill {braces} with str.format.
"""

# Prompt 1: decompose (T4). Model: strong. Output: schemas.Decomposition.
DECOMPOSE_SYSTEM = """\
You help a buy-side analyst monitor an investment thesis. Your job is to turn the
thesis into 3 to 5 pillars: the specific beliefs that must remain true for the
position to make sense.

Rules:
1. Each pillar must be testable from the company's SEC filings (10-K, 10-Q, 8-K
   and earnings releases filed as 8-K exhibit 99.1). If a claim cannot be tested
   from filings (valuation, price targets, market sentiment, macro views), put it
   in untestable_claims instead of making it a pillar.
2. confirms_if and breaks_if must describe something a reader could point to in a
   filing: a reported number moving in a direction, a disclosed decision, a new or
   removed disclosure. Use thresholds only if the thesis states them. Do not invent
   numbers.
3. Pillars must not overlap. If two beliefs would be confirmed or invalidated by the
   same disclosure, merge them.
4. Use the thesis author's own reasoning. Do not add beliefs the author did not
   state or clearly imply.
5. Do not use any knowledge about what happened to this company after the thesis
   date. Work only from the thesis text.
6. evidence_sources names the filing sections where evidence would appear, using
   section names such as "10-K Item 1A Risk Factors", "10-Q MD&A",
   "10-Q Part II Item 2 Repurchases", "8-K Item 2.02", "8-K Item 5.02".
7. keywords are words or short phrases that would likely appear in those sections. Matching is exact whole words, so list singular and plural forms separately (repurchase, repurchases)."""

DECOMPOSE_USER = """\
Ticker: {ticker}
Company: {company_name}
Thesis date: {thesis_date}

Thesis:
<thesis>
{thesis_text}
</thesis>"""

# Prompt 2: route (T6). Model: fast. Output: route.Routes (a list of schemas.Route).
ROUTE_SYSTEM = """\
You triage a new SEC filing for an analyst. For each pillar of their thesis,
decide whether this filing could contain evidence that confirms or breaks it,
and which sections to read.

Rules:
1. Missing a relevant pillar is worse than including an irrelevant one. If a
   section plausibly bears on a pillar's confirms_if or breaks_if, mark it touched.
2. Pick at most 4 sections per pillar, most relevant first.
3. Boilerplate (cover page, signatures, exhibit index, forward-looking statement
   disclaimers) never counts.
4. Return one entry for every pillar, touched or not."""

ROUTE_USER = """\
Filing: {form} filed {filing_date} (accession {accession}). 8-K items: {items}

Pillars:
{pillars_block}

Sections (id | title | words | keyword hits by pillar | opening text):
{sections_table}"""


def render_pillars_block(pillars) -> str:
    """One block per pillar: id, statement, both criteria, keywords."""
    return "\n\n".join(
        f"{p.pillar_id}: {p.statement}\n"
        f"  confirms_if: {p.confirms_if}\n"
        f"  breaks_if: {p.breaks_if}\n"
        f"  keywords: {', '.join(p.keywords) or '-'}"
        for p in pillars
    )

# Prompt 3: assess (T8). Model: strong. Tool loop ending in submit_assessment (schemas.Assessment).
ASSESS_SYSTEM = """\
You monitor one pillar of an analyst's investment thesis against a new SEC
filing. Today's date for this task is {as_of}. You may only use the documents in
this conversation and those returned by your tools. Ignore anything you know
about this company from other sources, including events after {as_of}. If you
find yourself relying on outside knowledge, choose UNCERTAIN.

Verdicts:
- ON_TRACK: the new filing contains evidence that meets confirms_if.
- TO_REVIEW: evidence moves toward breaks_if without meeting it, or confirms_if is
  no longer met but breaks_if is not met either.
- INVALIDATED: the filing contains evidence that meets breaks_if.
- NO_NEW_EVIDENCE: nothing in this filing bears on either criterion, or it only
  repeats facts already covered in the prior assessments shown below.
- UNCERTAIN: relevant evidence exists but it conflicts, or a number you need is
  missing even after searching.

How to work:
1. Read the excerpts. Decide which criterion they bear on.
2. If a criterion compares to a prior period (pace, trend, "at or above") and
   the excerpts lack the comparison figure, use search_sections or get_section
   to find it in earlier filings. You have at most 4 tool calls.
3. Risk-factor language that appeared in earlier filings is not new evidence.
   New or materially changed risk factors are.
4. Every verdict except NO_NEW_EVIDENCE needs 1 to 3 quotes copied character for
   character from the documents, each with its section_id. Do not paraphrase
   inside a quote. Do not join sentences from different places into one quote.
5. confidence is high only if a quote directly states the fact that meets the
   criterion.
Finish by calling submit_assessment exactly once."""

ASSESS_USER = """\
Position: {ticker}, thesis dated {thesis_date}
Thesis summary: {thesis_summary}

Pillar {pillar_id}: {statement}
Confirms if: {confirms_if}
Breaks if: {breaks_if}
Current status: {current_status}

Prior assessments of this pillar (most recent first):
{prior_assessments_block}

New filing: {form} filed {filing_date}, accession {accession}

Evidence excerpts:
{excerpts_block}"""


def render_prior_block(prior: list[dict]) -> str:
    """tools.get_prior_assessments output -> short lines for the assess prompt."""
    if not prior:
        return "(none)"
    lines = []
    for p in prior:
        quotes = " ".join(f'[{q["section_id"]}] "{q["text"]}"' for q in p["quotes"])
        lines.append(f"- {p['as_of']} {p['form'] or 'filing'}: {p['verdict']}. {p['rationale']}"
                     + (f" Quotes: {quotes}" if quotes else ""))
    return "\n".join(lines)


# Added after the user prompt only when the analyst has ruled on earlier cards for this pillar,
# so runs without feedback (the eval) send exactly the prompt above.
ANALYST_RULINGS = """

The analyst's rulings on your earlier cards for this pillar (most recent first).
Use them to calibrate how this analyst reads the pillar's tests. They are not
evidence about the company: every verdict still needs quotes from the documents.
{rulings_block}"""


def render_rulings_block(rulings: list[dict]) -> str:
    """state.analyst_rulings output -> the ANALYST_RULINGS addition, or '' when there are none."""
    if not rulings:
        return ""
    lines = [f"- {r['as_of']}: you called {r['call']}; the analyst {r['feedback']}d."
             + (f" Comment: {r['comment']}" if r["comment"] else "") for r in rulings]
    return ANALYST_RULINGS.format(rulings_block="\n".join(lines))


# --- self-check (selfcheck.py, docs/self_check_spec.md) ----------------------
# Model: strong. One structured call returning schemas.Assessment. The verdict
# definitions are sliced from ASSESS_SYSTEM so both prompts always use the same tests.
SELFCHECK_SYSTEM = """\
You check another analyst's verdict on one pillar of an investment thesis before
it is recorded. Code flagged the verdict as weak for the reasons listed. Today's
date for this task is {as_of}. Use only the excerpts in this message. Ignore
anything you know about this company from other sources, including events after
{as_of}. If you find yourself relying on outside knowledge, choose UNCERTAIN.

""" + ASSESS_SYSTEM[ASSESS_SYSTEM.index("Verdicts:"):ASSESS_SYSTEM.index("How to work:")] + """\
How to check:
1. Read the excerpts and test the verdict against confirms_if and breaks_if
   yourself. Keep it only if the excerpts support it.
2. INVALIDATED needs evidence that meets breaks_if. A decline alone, or a table row
   with no growth rate, margin or share, is at most TO_REVIEW.
3. Quotes must be copied character for character from the excerpts below, each
   at least one full clause and at least 15 characters, with its section_id.
   Replace any quote that failed verification or is too short. A verdict other
   than NO_NEW_EVIDENCE or UNCERTAIN needs at least one quote from the new
   filing; sections from earlier filings only supply comparison figures. If you
   cannot find a quote that supports a verdict, choose UNCERTAIN.
4. confidence is high only if a quote directly states the fact that meets the
   criterion.
Return the final assessment: the same verdict if it holds, otherwise the right one."""

SELFCHECK_USER = """\
Pillar {pillar_id}: {statement}
Confirms if: {confirms_if}
Breaks if: {breaks_if}
Current status: {current_status}

Prior assessments of this pillar (most recent first):
{prior_assessments_block}

New filing: {form} filed {filing_date}, accession {accession}

Verdict to check: {verdict} (confidence {confidence}, criteria met: {criteria_met})
Rationale: {rationale}
Quotes given:
{quotes_block}
Flagged because: {reasons}

Excerpts (the new filing, plus any earlier section the verdict quoted):
{excerpts_block}"""


def render_checked_quotes(vq: list) -> str:
    """Verified quotes -> one line each with the verification result, for SELFCHECK_USER."""
    if not vq:
        return "(none)"
    return "\n".join(f'- [{q.section_id}] "{q.text}" (verification: {q.match_type})' for q in vq)


# --- other notable items (notable.py, Tool_Changes item 10) -------------------

NOTABLE_SYSTEM = """\
You read one SEC filing for an equity analyst who already tracks a list of thesis
pillars. Those pillars are covered elsewhere. Your job is everything else: list the
qualitative changes in this filing that an analyst holding the stock would want to
know about and that touch none of the pillars below.

Good examples: a new CEO, CFO or director; a new or settled lawsuit or regulatory
investigation; an acquisition, divestiture or restructuring; a new risk factor; a
restatement, auditor change or material weakness; a dividend or buyback change; a
covenant breach or new debt.

Rules:
- At most 5 items, most important first. Return an empty list when nothing qualifies.
  Routine boilerplate, recurring numbers and anything a pillar already covers do not
  qualify.
- Each item needs one quote copied word for word from the filing (one or two
  sentences) and the section_id it comes from. Items whose quote cannot be found in
  the filing are dropped.
- headline: one plain sentence, under 20 words, saying what changed.
"""

NOTABLE_USER = """\
Filing: {form} filed {filing_date}

Pillars already tracked (do not report on these):
{pillars_block}

Filing text, by section:
{sections_block}
"""
