# Keystone

Keystone produces the first assessment of every new SEC filing against an investment thesis. It reads each filing, works out what it means for each pillar of the thesis, and drafts the entry with the exact sentences as proof. The analyst checks it, agrees or disagrees and adds a few words, and the entry is recorded in one consistent format.

By Nicolas Hong, Louis Neubauer, Robin Cen and Jose Plaza Carreras, for MIT 15.071 The AI Edge, Fall 2026. Public data only (SEC EDGAR). The code uses the working name `thesis_monitor`.

## The problem

Assessing what each new filing means for the thesis is manual. For every filing the analyst finds the relevant passages, sets them against earlier filings and past notes, and judges what they mean for each reason the fund owns the stock. A buy-side analyst covers 20 to 40 names, and in earnings season several of them report on the same day. The filings are long and growing: the median 10-K doubled to about 50,000 words between 1996 and 2013 (Dyer, Lang and Stice-Lawrence 2017). The qualitative changes matter most and are the hardest to catch. Changes in the wording of 10-Ks and 10-Qs, above all in the risk factors, predict future earnings, yet markets are slow to absorb them (Cohen, Malloy and Nguyen 2020). What the analyst concludes then ends up across Word notes, emails and spreadsheets.

## How it works

```text
thesis -> decompose (Opus) -> analyst approves pillars
each new filing, in date order:
  EDGAR -> split into sections -> route (Haiku) -> assess (Opus, <= 4 tool calls)
        -> verify quotes (code) -> update status, raise card (code) -> analyst reviews
```

- Decompose turns the thesis into 3 to 5 pillars, each with what would prove it right and what would prove it wrong. Claims a filing can't check, such as valuation, are set aside. Nothing is monitored until the analyst approves.
- Route picks the pillars a filing touches. Assess rates each one intact, weakening or broken, or reports no new evidence, with 1 to 3 quotes. Its tools can search earlier filings and its own earlier ratings, but never anything dated after the filing being assessed.
- A status moves only on a quote found word for word in the filing. A card goes out when a status changes or a rating needs a human look. Every model call and its cost is logged. State lives in SQLite, and the analyst works in a Streamlit app.
- Keystone learns from the analyst. Agree, disagree, comments and logged decisions are stored, and the analyst's past rulings on a pillar go into the next assessment of that pillar. This is retrieval of past decisions, not fine-tuning.
- Beyond the pillars, each 10-K and 10-Q is compared with the latest earlier one, and the risk-factor passages that were added, removed or reworded are listed. This is plain text comparison, with no model call. An optional step (`NOTABLE_ITEMS=1`) also lists other notable items in a filing that touch no pillar, such as a new CEO or a lawsuit, each with a verified quote. It is off by default and has not been run on real filings yet.

To see what the analyst sees without installing anything, open [`docs/demo/keystone.html`](docs/demo/keystone.html) in a browser (download it first, as GitHub shows the source). It replays our runs. In the demo the analyst can:

- agree or disagree with each card, add a comment and log a decision (add, hold, trim, sell), and see an agree rate
- switch to the PM view to comment and reply, with each comment tagged by role
- show or hide the entries that need no review (they stay in the record, marked as not reviewed)
- see one card per pillar per day, naming both sources when an earnings 8-K and a 10-Q or 10-K arrive together, and saying so when they point different ways
- open every filing on SEC EDGAR
- add a finding Keystone missed, which is recorded like any other entry
- ask the "Ask Keystone" bubble about a position, a pillar or what needs review, with sources and buttons that open the right card (in the demo it answers from the replayed data, without a model call)
- preview the source of a quote: a small window shows the filing text around it with the quote highlighted
- see, on each position page, what changed in the risk factors of every 10-K and 10-Q

Comments, decisions and added findings are kept in the browser only. In deployment every entry would reach the fund's research management platform through its API.

## Results

We compared Keystone with a keyword rule, which serves only as a naive floor. The rule fires whenever a filing mentions a word picked for a pillar, whether the news is good, bad or irrelevant.

To test them, we replayed a year of filings (318 in all) for 5 real investment theses. Every 3 months, for each reason behind each thesis, we asked whether it was still true, weakening or broken: 80 questions in total. Three AI judges (Claude Sonnet) read the same filings and voted, and their vote is the answer key. Each tool is scored on how often it gave the same answer as the judges.

| | Keystone | Keyword rule |
|---|---|---|
| Same answer as the judges (80 questions) | 72% (58) | 29% (23) |
| Reasons the judges saw break that the tool flagged as broken | 15 of 15 | 8 of 15 |
| "Broken" calls the judges agreed with | 15 of 24 | 8 of 49 |
| Alerts the judges didn't back, per stock per quarter | 0.95 | 1.25 |
| Quotes found word for word in the filing | 432 of 432 | n/a |

The judges are AI, not human analysts, and no person checked their votes. So this shows how often Keystone reaches the same conclusion as a careful reader, not that it is right 72% of the time. Keystone also over-alerts: 19 of its 27 status changes were changes the judges didn't make, 11 of them calls of "broken" that went too far. Full report and diagnosis: `reports/v1/results.md`.

## Impact and deployment

The analyst starts from a drafted judgment with its evidence, not a blank page, and the write-up and logging are done. Time saved has not been measured, so we treat it as an expected benefit. On Opus Keystone cost $4.27 per position per year, about $130 for a 30-name book, and averaged about 11 seconds of model time per filing. Rollout would start in shadow mode, with a few analysts for one quarter next to the existing thesis review, after the BROKEN over-calls are fixed. Production needs a daily EDGAR poll, a shared database and data-retention terms that fit the fund's compliance rules.

## Limitations

- Small test set, labelled by an AI jury with no human check.
- The models may know how these stocks did later; point-in-time retrieval and the quote check reduce this but can't rule it out.
- Filings only: no transcripts, news or prices. No yearly thesis renewal yet (the demo shows a design for it, marked as not built).
- The risk-factor comparison shows what changed, not whether it matters. About a quarter of its reworded pairs are tiny edits.
- Companies may draft filings so that AI tools miss or play down bad news (Bloomberg Law 2026). Analysts still read the filings after going through Keystone and review every flag, and Keystone learns from their feedback and from the findings they add.
- Keystone does not catch everything, and an analyst who trusts it too much could miss what its router never sent to be assessed.
- Not investment advice. The analyst makes every decision.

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

The evaluation needs our private copies of the theses, so it can't be rerun from a fresh clone. `docs/details.md` has the full write-up, from design choices to every command.

## Status and contributing

The project is complete as a course prototype. Everything above is built and tested, and every pull request runs the offline tests on GitHub. The open items are in [`docs/open-questions.md`](docs/open-questions.md): the over-calling of "broken" comes first, then a real run of the notable items and a yearly renewal step.

To work on the code, read [`CONTRIBUTING.md`](CONTRIBUTING.md). It has a map of the code, the team's rules, the checks to run and what needs our private data. Released under the MIT License (`LICENSE`).
