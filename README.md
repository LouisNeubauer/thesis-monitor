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

- Decompose turns the thesis into 3 to 5 pillars, each with what would prove it right and what would prove it wrong. Nothing is monitored until the analyst approves them.
- For each filing, route picks the pillars it touches, and assess rates each one intact, weakening or broken with 1 to 3 quotes. It never sees anything dated after the filing.
- A status moves only on a quote found word for word in the filing. Every model call and its cost is logged, and the analyst works in a Streamlit app.

To see what the analyst sees without installing anything, download [`docs/demo/keystone.html`](docs/demo/keystone.html) and open it in a browser. It replays our runs: agree or disagree with each card, preview the filing text behind every quote, and see what changed in each company's risk factors.

## Results

We fed Keystone a year of real filings for 5 companies (318 filings), one at a time, as if live. Every 3 months a panel of three AI judges (Claude Sonnet) decided whether each pillar held, was weakening or had broken: 80 decisions, used as the answer key. The baseline is a keyword rule that raises an alert whenever a filing mentions a word picked for a pillar, whether the news is good or bad.

| | Keystone | Keyword rule |
|---|---|---|
| Same answer as the judges | 72% | 29% |
| Broken pillars caught, like a smoke detector catching real fires | 15 of 15 | 8 of 15 |
| "Broken" warnings the judges agreed with, like a car alarm going off for real break-ins | 15 of 24 (6 in 10) | 8 of 49 (1 in 6) |
| Quotes found word for word in the filing | 432 of 432 | n/a |

- **Fewer interruptions.** A feed of every new filing sent 317 alerts in a year for these companies (73 without one company's routine daily notices). Keystone sent 59, about one a month per company, each naming the pillar and the reason.
- **Low cost.** $4.27 per company per year on Opus, about $130 for an analyst covering 30 companies.

Rollout would start in shadow mode: a few analysts for one quarter, next to their usual thesis review. Full report: `reports/v1/results.md`.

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
