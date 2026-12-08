# Keystone

Keystone is an AI agent that reads SEC filings for an investment analyst. The analyst writes down why they own a stock, and Keystone splits that into 3 to 5 claims a filing can test, called pillars. Each time the company files a report, Keystone rates every pillar the report touches as on track, weakening or broken, quotes the sentences behind the rating, and sends an alert card when a rating changes. It re-checks its own weak ratings before they count. The analyst approves the pillars at the start and makes the investment decisions.

By Nicolas Hong, Louis Neubauer, Robin Cen and Jose Plaza Carreras, for MIT 15.071 The AI Edge, Fall 2026 (Project 2). The code's working name is `thesis_monitor`. The full write-up is [`docs/details.md`](docs/details.md).

To try it without installing anything, download [`docs/demo/keystone.html`](docs/demo/keystone.html) and open it in a browser. The page was built before the self-check was added, so it still shows a few "review request" cards.

## The problem and today's process

An analyst covers 20 to 40 companies. Each one files several long reports a year with the US regulator, the SEC (the median annual report reached about 50,000 words by 2013; Dyer, Lang and Stice-Lawrence 2017), and changes in their wording carry news that markets are slow to absorb (Cohen, Malloy and Nguyen 2020). Today the analyst reads each filing, finds the passages that matter, compares them with earlier filings and writes the conclusion into Word notes, emails or a research platform. Doing that for every pillar of every stock takes time analysts rarely have.

Example: one Costco pillar is that sales in existing stores keep growing about 5% a year. In the quarter reported in May 2023 they grew 3.5% (excluding gas prices and currency effects), so Keystone rated the pillar weakening and quoted that line. In the quarter reported in March 2024, growth was back at 5.8%, and Keystone rated it on track again.

## How Keystone works

```text
thesis -> decompose (Opus) -> analyst approves 3 to 5 pillars
each new filing, in date order:
  EDGAR -> split into sections (code) -> route (Haiku) -> assess (Opus)
        -> check quotes (code) -> self-check weak ratings (Opus)
        -> update rating, send alert card (code)
```

- Decompose turns the thesis into pillars, each with a note of what would prove it right and what would prove it wrong.
- Route picks the pillars a filing touches. Assess rates each of them with 1 to 3 quotes and can make up to 4 lookups in earlier filings to find a comparison figure.
- Every step sees only documents filed up to the filing being read. Code enforces this, so the model cannot look ahead.
- A rating changes only if code finds its quote in the filing word for word, and the quote is at least 15 characters long.
- A rating is weak when it says broken, when a quote fails that check, when it changes at low confidence, when the pillar was uncertain twice in a row, or when the report could not be split into sections cleanly. One more Opus call then re-reads the cited sections and keeps or corrects the rating. A correction that is still weak is held as uncertain, and the rating stays where it was.

### What it uses

- Knowledge: the analyst's thesis, the approved pillars, the agent's own earlier ratings, and the analyst's past agree/disagree rulings on its cards. The prompts tell the models to ignore anything they know about the company beyond the documents given.
- Data: the company's 10-K annual reports, 10-Q quarterly reports and 8-K event reports (with the attached earnings release), split into sections and stored in SQLite with their filing dates.
- Tools the assessor can call: `search_sections` and `get_section` to search and read earlier filings, and `get_prior_assessments` for its own earlier ratings. Code fills in the company and the date.
- External systems: SEC EDGAR, the Anthropic API (Claude Opus 5.5 and Haiku 5.5), and a Streamlit app for the analyst.

### Design choices

- Several model steps, each with one job and one output we can check, instead of one open-ended agent.
- Opus judges, because a wrong rating is the main risk. Haiku routes, because routing runs on every filing and is easy: 318 routing calls cost $0.21 of the $21.33 evaluation.
- Code, not the model, checks quotes and moves ratings, so both can be tested.
- The agent may answer "no new evidence" or "uncertain". Many filings say nothing new about a pillar (74 of 223 assessments), and a forced rating would create alerts from nothing.

Code layout: `thesis_monitor/` has one module per step, `app/` is the Streamlit app and `eval/` is the evaluation. [`CONTRIBUTING.md`](CONTRIBUTING.md) maps every file.

## Evaluation

We replayed one year of real filings for 5 companies in date order, as if live.

The answer key covers 5 companies with 4 pillars each, checked at the end of 4 quarters: 80 checks. For each check, three AI judges (Claude Sonnet) read that quarter's filings with company names hidden and voted. The majority vote is the answer: 39 on track, 24 weakening, 15 broken and 2 with no news. At least 2 of 3 judges agreed on every check.

Keystone is compared with two simple alternatives. The keyword rule searches instead of reading: each pillar gets a few words chosen in advance (for the Costco pillar, that could be "comparable sales"), and the rule counts how often one appears within 30 words of a negative word such as "decline" or "loss". Never means on track, once or twice means weakening, three or more times means broken. The other alternative always answers "on track".

| Question | Keystone | Keyword rule | Always "on track" |
|---|---|---|---|
| How many of the 80 checks matched the judges? | 58 (72%) | 23 (29%) | 39 (49%) |
| Agreement beyond chance (kappa: 0 is chance, 1 is perfect) | 0.58 | 0.01 | 0 |
| The judges said "broken" 15 times. How many did the tool catch? | All 15 | 8 | None |
| How often did the tool say "broken", and how often did the judges agree? | 24 times, 15 agreed | 49 times, 8 agreed | Never |
| Did every quote pass the word-for-word check? | Yes, all 432 | No quotes | No quotes |

The keyword rule scores below always answering "on track", so the real bar is 49%. Keystone clears it with 72% and catches every broken pillar, but it calls "broken" too often.

These numbers come from run v1, before the self-check was added. The self-check has not been evaluated yet. Full report: [`reports/v1/results.md`](reports/v1/results.md).

### Examples

Real cases from run v1. Each quote was found word for word in the filing.

- Success. Etsy, second quarter: Keystone called the pillar broken on "Consolidated GMS was $2.9 billion, down 2.1% year-over-year" from the earnings release, and the judges agreed.
- Failure, over-call. Fortrea, first quarter: Keystone called broken on a bare table row of selling and administrative costs ("78.9 | 70.7 | 237.7 | 216.5"). The judges said weakening: the row shows costs rising but gives no growth rate or margin.
- Failure, miss. GoDaddy, fourth quarter: Keystone said on track because the company raised its revenue forecast ("year-over-year growth of 7% at the midpoint"). The judges said weakening, because 7% still falls short of the growth target the pillar sets.
- Public end-to-end example: [`reports/demo/demo.md`](reports/demo/demo.md) runs our Costco thesis through every step, from the proposed pillars to the alert cards.

## What went wrong and what we would change

- Keystone over-calls "broken". The judges rated 9 of its 24 "broken" calls as weakening (7) or on track (2), and 4 of those 9 rest on a bare table row. Over-calling is behind 11 of the 19 rating changes the judges did not make.
- It sometimes reads direction instead of distance: a forecast that improves but still misses the pillar's target gets "on track".
- It re-rates repeated evidence, such as a 10-Q restating an earlier earnings release, which costs a second call and can move a rating twice.

What we would change first:

- Require the comparison the pillar asks for (a growth rate or margin, not a bare table row) before calling broken, and tell the assessor that falling short of a target is weakening.
- Skip sections that repeat evidence already assessed.
- Label at least one thesis by hand to measure the AI judges, and rerun the evaluation to measure the self-check (about $24).
- Try Sonnet for assessment, since Opus is 99% of the cost.

## Value, deployment and adoption

### Value compared with today

- The first pass is done before the analyst opens the filing: the passages that matter are found, rated and quoted.
- Less to read: 59 alert cards in the year, about one a month per company, against 317 for an alert on every filing (73 without News Corp's daily share-buyback notices). In v1, 25 of the 59 cards asked the analyst to double-check a weak rating; the current version does that check itself.
- Every rating carries its proof, and history is traceable: which filing moved which pillar, and what the analyst decided.
- It runs unattended for $4.27 per company per year on Opus, about $130 for 30 companies. The self-check would add about $0.55 per company.
- Time saved has not been measured, and the ratings are not clean yet: 19 of 27 rating changes disagreed with the judges. Fixing the over-calling comes before any rollout.

### What deployment needs

- A daily EDGAR check in place of the historical replay, run by a scheduler, and a shared database (Postgres, logins and permissions) instead of one SQLite file.
- A link to the fund's research platform so cards, comments and decisions land where analysts already work. We describe this but did not build it.
- An Anthropic API key with data-retention terms that fit the fund's compliance rules, since theses are the fund's own research, and an SEC User-Agent. Cost caps and a log of every model call already exist.

### Adoption and change management

- The analyst stays in charge of the thesis and the trades: nothing is monitored until they approve the pillars, and they can agree or disagree with every card.
- Start in shadow mode: one or two analysts, about ten positions, one quarter, alongside the existing quarterly thesis review. Compare what Keystone flagged with what the review found.
- Measure adoption with the agree rate, alerts per position per week, and how much earlier than the review a break was flagged. Expand only when the agree rate clears a bar set in advance.
- Every agree, disagree and comment is stored and fed back into the next assessment of that pillar. These rulings also become the human labels the evaluation lacks today.

## Limitations and risks

- The answer key is an AI panel that read excerpts, and no person checked its votes. So 72% means "agrees with the panel", not "right 72% of the time". Keystone and the judges are both Claude models and may share blind spots, and 80 checks on 5 companies is a small test.
- A quote found in the filing proves the evidence exists, not that the rating is right. The self-check targets this, but it is untested, and it is Opus checking Opus.
- A filing that route skips for a pillar is never assessed for it, so an analyst who stops reading filings Keystone leaves on track can miss news (over-trust).
- At the current false-alert rate, analysts may learn to ignore cards (alert fatigue).
- The models may know how these stocks did later. Showing only earlier documents and checking quotes reduce this but cannot rule it out.
- A model update can change ratings, so pin model versions and rerun the evaluation before switching.
- Keystone reads filings only, with no news or prices, and there is no yearly review of the thesis yet. Companies may also word filings so AI tools miss bad news (Bloomberg Law 2026), so analysts should still read key filings themselves.
- Not investment advice.

## Run it

Needs Python 3.13 and an Anthropic API key.

```bash
git clone https://github.com/LouisNeubauer/thesis-monitor.git && cd thesis-monitor
python3.13 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env                    # set ANTHROPIC_API_KEY and SEC_USER_AGENT
python -m scripts.run_demo --budget 5   # Costco demo end to end, about $4 (output: reports/demo/demo.md)
streamlit run app/streamlit_app.py      # add a thesis, approve pillars, read alerts
pytest                                  # offline tests, no API key needed
```

The five test theses are third-party write-ups kept out of the repo, so the evaluation cannot be rerun from a fresh clone. Filings are public (SEC EDGAR). MIT License ([`LICENSE`](LICENSE)).
