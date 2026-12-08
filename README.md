# Keystone

Keystone reads every new SEC filing for the stocks an analyst owns, checks it against the reasons for owning each one, and drafts an assessment with the exact sentences as proof. The analyst reviews it and makes every decision.

By Nicolas Hong, Louis Neubauer, Robin Cen and Jose Plaza Carreras, for MIT 15.071 The AI Edge, Fall 2026. Public data only (SEC EDGAR). The code uses the working name `thesis_monitor`.

## The problem, in plain words

An analyst buys a stock for a few stated reasons, for example "Costco's sales in its existing stores keep growing about 5% a year". That argument is the investment thesis, and each reason is a pillar. Companies file reports with the US regulator (the SEC) several times a year, and those reports show whether each reason still holds. But an analyst covers 20 to 40 companies, the reports are long (the median annual report doubled to about 50,000 words between 1996 and 2013; Dyer, Lang and Stice-Lawrence 2017), and the changes that matter most are shifts in wording that markets are slow to absorb (Cohen, Malloy and Nguyen 2020). So a reason can stop being true for months before anyone notices.

## What Keystone does

Example: in our Costco test, sales in existing stores grew 3.5% in the quarter reported in May 2023. Keystone flagged that pillar as weakening and quoted the line from the report. In March 2024 growth was back at 5.8%, and it marked the pillar as on track again.

```text
thesis -> decompose (Opus) -> analyst approves pillars
each new filing, in date order:
  EDGAR -> split into sections -> route (Haiku) -> assess (Opus, <= 4 tool calls)
        -> verify quotes (code) -> update status, raise card (code) -> analyst reviews
```

- Decompose turns the thesis into 3 to 5 pillars, and nothing is monitored until the analyst approves them. For each filing, route picks the pillars it touches and assess rates each one with 1 to 3 quotes, never seeing anything dated later.
- A status moves only on a quote found word for word in the filing. The analyst works in a Streamlit app.

To try it without installing anything, download [`docs/demo/keystone.html`](docs/demo/keystone.html) and open it in a browser.

## Results

We fed Keystone a year of real filings for 5 companies (318 filings), one at a time, as if live, and compared it with a simple keyword rule.

**How each tool decides a pillar is in trouble.** Keystone reads each filing like an analyst would and quotes the sentence behind its call. The keyword rule doesn't read; it searches. Each pillar gets a few words chosen in advance, such as "comparable sales". The rule counts how often one appears within 30 words of a negative word such as "decline", "lower" or "loss": never means on track, once or twice weakening, three times or more broken. So "comparable sales rose 6%, despite lower gas prices" counts as bad news.

**The answer key.** Every 3 months, three AI judges (Claude Sonnet) read the same filings and decided whether each pillar was on track, weakening or broken: 80 decisions in all.

| Question | Keystone | Keyword rule |
|---|---|---|
| Out of 80 decisions, how often did the tool give the judges' answer? | 58 (72%) | 23 (29%) |
| The judges found 15 cases where a pillar had broken. How many did the tool catch? | All 15 | 8 |
| When the tool said "broken", how often did the judges agree? | 15 of 24 (about 6 in 10) | 8 of 49 (about 1 in 6) |
| Were the quotes it gave as proof really in the filing? | Yes, all 432 | It quotes nothing |

So Keystone missed none of the real problems, and most of its warnings were justified; the keyword rule missed about half and raised 41 false alarms. Keystone also sent 59 alerts in the year, about one a month per company, against 317 from a feed of every new filing (73 without one company's routine daily notices). It cost $4.27 per company per year on Opus, about $130 for 30 companies. Full report: `reports/v1/results.md`.

## Limitations

- The judges are AI, and no person checked their votes, so 72% means "agrees with a careful AI reader", not "right 72% of the time". The test set is small.
- Keystone raises the alarm too early at times: 19 of its 27 status changes were ones the judges didn't make, 11 of them "broken" calls that went too far. It can also miss what its router never sent to be assessed, so the analyst reviews every warning and doesn't rely on Keystone alone.
- The models may know how these stocks did later. Point-in-time retrieval and the quote check reduce this but can't rule it out.
- Filings only, with no news or prices, and no yearly thesis renewal yet. Time saved has not been measured.
- Companies may write filings so that AI tools miss or play down bad news (Bloomberg Law 2026), so analysts still read the filings themselves.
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

The evaluation needs our private copies of the theses, so it can't be rerun from a fresh clone. The full write-up (design, learning from the analyst, risk-factor comparison, deployment, open work) is in [`docs/details.md`](docs/details.md); to work on the code, see [`CONTRIBUTING.md`](CONTRIBUTING.md). Released under the MIT License (`LICENSE`).
