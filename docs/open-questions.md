# Open questions

Things we have not decided yet. Add to this list, and delete an item once it is
settled (and write down the decision).

## Scope
- How many companies does v1 cover? One, or a small watchlist?
- Does the analyst paste the thesis as free text, or fill in a pillar template?

## Data
- Which public sources are in v1? (EDGAR 10-K/10-Q/8-K is the obvious start.)
- Are earnings call transcripts available to us from a free source?
- How do we pull new filings — polling EDGAR, or its RSS/Atom feeds?

## The agent
- Does one agent do everything, or is "split thesis into pillars" a separate step
  from "re-rate a pillar against a new document"?
- What exactly does intact / weakening / broken mean? We need written criteria
  before we can label anything.
- How do we force a quote for every rating, and verify the quote is real (exact
  string match against the source)?

## Evaluation
- Where do the ~6 past theses come from?
- How do we stop hindsight leakage — hard date cut-off on every document?
- What is the baseline we compare against? (e.g. a simple keyword rule.)

## Output
- What does the analyst actually receive — a digest, an alert, a dashboard?
- How often does it run?
