"""Prompt text, copied from docs/spec.md 4.2. Fill {braces} with str.format.
The assess prompt is added with its own branch."""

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
3. Pillars must not overlap. If two beliefs would be confirmed or broken by the
   same disclosure, merge them.
4. Use the thesis author's own reasoning. Do not add beliefs the author did not
   state or clearly imply.
5. Do not use any knowledge about what happened to this company after the thesis
   date. Work only from the thesis text.
6. evidence_sources names the filing sections where evidence would appear, using
   section names such as "10-K Item 1A Risk Factors", "10-Q MD&A",
   "10-Q Part II Item 2 Repurchases", "8-K Item 2.02", "8-K Item 5.02".
7. keywords are words or short phrases that would likely appear in those sections.
Call submit_pillars exactly once."""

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
4. Return one entry for every pillar, touched or not.
Call submit_routes exactly once."""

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
