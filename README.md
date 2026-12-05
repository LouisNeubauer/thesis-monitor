# Thesis Monitor

An agent that keeps re-checking an investment thesis after the stock is bought.

## The problem

When a fund buys a stock, the analyst writes down why: the **thesis**. It usually
rests on 3–5 specific beliefs ("pillars"). After the purchase, the analyst moves on
to the next idea. News and filings keep coming, but nobody checks them against the
original reasons, so a thesis can quietly break for months before anyone notices.

Investors call this **thesis drift**.

## What the agent does

1. Takes a written thesis and splits it into its pillars.
2. Watches new public information for each covered company.
3. Re-rates every pillar as **intact / weakening / broken**.
4. Backs each rating with quotes from the source document, so the analyst can check
   the reasoning instead of trusting a score.

Everything is built on **publicly available data only** — no paid terminals, no
non-public information.

## Who it is for

A fund analyst covering 30+ stocks who cannot manually re-read every filing for
every name. The monitor runs alongside (not instead of) the quarterly thesis review.

## Demo moment

A pillar turns red right after a 10-Q is filed, with the sentence from the filing
that caused it.

## How we plan to evaluate it

Take ~6 past theses whose outcome is already known, hide the outcome from the agent,
and compare its pillar ratings against labels the team assigns by hand.

Known risks with this evaluation:
- Hand-labeling takes real time.
- The model may already know what happened (hindsight leakage), so the test has to
  control for that — e.g. by restricting the agent to documents available as of a
  given date.

## Candidate data sources (to be decided)

Public, free sources we expect to start from:
- SEC EDGAR filings — 10-K, 10-Q, 8-K
- SEC Form 4 — insider transactions
- Company press releases / investor relations pages

Still to check: earnings call transcripts (availability of a free source), news.

## Deviations from the spec

### Section ranking in `retrieval.search_sections`

`docs/spec.md` section 6.3 asks for sections to be ranked "by query-term counts
(title hits x2)". The code ranks by `(coverage, density, filing_date)` instead:

- **coverage** - how many *distinct* query terms the section mentions, so a
  section using all of "share", "repurchase" and "program" outranks one that
  repeats a single term;
- **density** - weighted hits (`body + 2 x title`) divided by the square root of
  the section's word count, so a long section cannot win on length alone;
- **filing_date** - most recent first, as a tie-break.

Why: raw counts favour whichever section is longest. Measured on the Apple
10-K/10-Q set, ranking by raw counts put the 10,987-word "Item 8 Financial
Statements" first for the query "share repurchase program", and left the ~280-word
section that actually answers it (Part II Item 2) out of the top three entirely.
Coverage and density put the repurchase sections first.

Title hits still count double, as the spec intends. Only the ordering changed.

### Fallback trigger in `parser.split_sections`

`docs/spec.md` section 5 falls back to fixed-size chunks when a 10-K or 10-Q
yields "fewer than 3 sections". Two more conditions now trigger it:

- **contents table only** - if every heading match is a flattened contents row
  (`Item 1. | Business | 3`), no body heading was found, so the split is
  discarded rather than kept;
- **degenerate split** - if one section holds 90% or more of the words and over
  half the sections are under 25 words.

Why: Costco writes its body headings as `Item 7-Management's Discussion`, with a
dash instead of a period. The heading regex (now widened to accept `.`, `-` and
`:`) missed them, so only the contents table matched. That yielded 22 sections -
enough to pass the "fewer than 3" check - of which 21 held 6 to 19 words and one
held 31,637, and `parse_quality` still reported `ok`. The router saw a 16-word
MD&A. Since `monitor.py` escalates a pillar whose evidence came from a fallback
parse, a wrong split reported as `ok` is worse than an honest fallback.

The thresholds clear real filings comfortably: the most concentrated genuine
10-Q in our corpus holds 76% of its words in one section with 3 short items.

## Status

Repo just created. Nothing is built yet. Next steps are not fixed — see
[docs/open-questions.md](docs/open-questions.md).

## Working on this together

This is a shared repo. Suggested workflow:
- Branch per piece of work, open a pull request, no direct pushes to `main`.
- Keep raw downloaded filings out of git (see `.gitignore`).
