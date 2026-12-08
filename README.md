# Keystone

Keystone reads every new SEC filing for the stocks an analyst follows, checks it against the reasons for owning each one, and rates each reason with the exact sentences as proof. It re-checks its own weak ratings before it changes one, so no rating waits for a person to judge it. The analyst approves the reasons at the start and decides what to do with the position.

By Nicolas Hong, Louis Neubauer, Robin Cen and Jose Plaza Carreras, for MIT 15.071 The AI Edge, Fall 2026. Filings are public (SEC EDGAR); the five test theses are third-party write-ups kept out of the repo. The code's working name is `thesis_monitor`.

## The problem, in plain words

An analyst recommends a stock for a few stated reasons, for example "Costco's sales in its existing stores keep growing about 5% a year". That argument is the investment thesis, and each reason is a pillar. Companies file reports with the US regulator (the SEC) several times a year, and those reports show whether each pillar is still on track, weakening or broken. But an analyst covers 20 to 40 companies, the reports are long (the median annual report reached about 50,000 words by 2013; Dyer, Lang and Stice-Lawrence 2017), and changes in their wording carry news that markets are slow to absorb (Cohen, Malloy and Nguyen 2020). Checking every pillar against every report by hand takes time analysts rarely have.

## What Keystone does

Example: in our Costco test, sales in existing stores grew 3.5% (excluding gas prices and currency effects) in the quarter reported in May 2023. Keystone rated that pillar weakening and quoted the line from the report. In the quarter reported in March 2024, growth was back at 5.8%, and it rated the pillar on track again.

```text
thesis -> decompose (Opus) -> analyst approves pillars
each new filing, in date order:
  EDGAR -> split into sections -> route (Haiku) -> assess (Opus)
        -> check quotes (code) -> self-check weak ratings (Opus) -> update status, send alert card (code)
```

- Opus and Haiku are Claude models (Opus the strongest, Haiku the fastest). Nothing is monitored until the analyst approves the 3 to 5 pillars.
- For each filing, route picks the pillars it touches and assess rates each one with 1 to 3 quotes, after up to 4 searches of earlier filings. It sees only documents dated up to that filing. A rating changes only if code finds its quote in the filing.
- A rating counts as weak when it says broken, when a quote fails the check or is under 15 characters, when it changes at low confidence, when the pillar is uncertain twice in a row, or when an annual or quarterly report had to be cut into fixed-size chunks. The self-check, one more Opus call, re-reads the cited sections and keeps or corrects the rating before it is applied. A correction that is itself weak is held as uncertain, so the rating doesn't move.

To try it without installing anything, download [`docs/demo/keystone.html`](docs/demo/keystone.html) and open it in a browser.

## Results

We fed Keystone a year of real filings for 5 companies, filing by filing in date order, as if live, and compared it with a simple keyword rule and with always answering "on track".

**How each tool rates a pillar.** Keystone uses Claude to read the relevant sections of each filing and quotes the sentence behind its rating. The keyword rule doesn't read; it searches. Each pillar gets a few words chosen in advance (for Costco's pillar above, that could be "comparable sales"). The rule counts how often one of them appears within 30 words of a negative word such as "decline", "lower" or "loss": never means on track, once or twice weakening, three times or more broken, and no keyword at all means no news. So "comparable sales rose 6%, despite lower gas prices" counts as bad news.

**The answer key.** The 5 companies have 4 pillars each, checked at the end of each of 4 quarters: 80 checks. For each check, three AI judges (Claude Sonnet) read excerpts from that quarter's filings, with company names hidden, and voted. The majority vote is the answer key (at least 2 of 3 agreed on every check): 39 on track, 24 weakening, 15 broken and 2 with no news.

| Question | Keystone | Keyword rule | Always "on track" |
|---|---|---|---|
| Of the 80 checks, how many matched the judges' answer? | 58 (72%) | 23 (29%) | 39 (49%) |
| How far above chance is that agreement? (kappa: 0 is chance, 1 is perfect) | 0.58 | 0.01 | 0 |
| The judges said "broken" in 15 checks (7 pillars, some broken several quarters running). How many did the tool also call broken? | All 15 | 8 (and "weakening" in 5 more) | None |
| How often did the tool say "broken", and how often did the judges agree? | 24 times, 15 agreed (about 6 in 10) | 49 times, 8 agreed (about 1 in 6) | Never |
| Did every quote it gave pass the word-for-word check? | Yes, all 432 (none failed) | It gives no quotes | It gives no quotes |

The keyword rule does worse than always answering "on track", so the bar Keystone has to clear is 49%, not 29%. Keystone caught all 15 checks the judges called broken, and 15 of its 24 "broken" calls matched theirs. Its weakness is harshness: the judges rated the other 9 weakening (7) or on track (2).

This test ran before the self-check existed. Keystone sent 59 alert cards in the year, about one a month per company (34 when a rating changed, 25 asking the analyst to double-check a rating). The current version re-checks those 25 cases itself and sends a card only when a rating changes; it has not been rerun on this test. Counted only at quarter ends, as in Limitations below, those 34 changes become 27: a rating that moves twice within a quarter counts once there, or not at all if it moves back. A feed with one alert per filing would have sent 317 (73 without News Corp's daily share-buyback notices). Reading the filings cost $4.27 per company per year on Opus, about $130 for 30 companies. The self-check would add about $0.55 per company (39 extra calls on this test, about $0.07 each). Full report: `reports/v1/results.md`.

## Limitations

- The judges are AI, read excerpts rather than whole filings, and no person checked their votes. So 72% means "agrees with an AI panel", not "right 72% of the time". Keystone and the judges are both Claude models and may share blind spots. The test is small: 80 checks on 5 companies.
- Keystone changes its ratings too often. Counted at quarter ends rather than per alert card, 19 of its 27 rating changes disagreed with the judges (keyword rule: 25 of 30); 11 of those 19 involved "broken". A real quote shows the evidence exists, not that the rating is right, and filings that route skips are never assessed. The self-check targets this over-calling but hasn't been evaluated, and it is Opus checking Opus, so it can repeat the assessor's mistakes.
- The models may know how these stocks did later; showing only earlier documents and checking quotes reduce this but can't rule it out.
- Filings only, with no news or prices, and no yearly review of the thesis yet. Time saved has not been measured.
- Companies may word filings so AI tools miss bad news (Bloomberg Law 2026), so analysts should still read key filings themselves.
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

The evaluation needs the private theses, so it can't be rerun from a fresh clone. Full write-up: [`docs/details.md`](docs/details.md). Contributing: [`CONTRIBUTING.md`](CONTRIBUTING.md). MIT License (`LICENSE`).
