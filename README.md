# Keystone

Thesis surveillance for fundamental analysts. Keystone reads every SEC filing a company publishes and tells the analyst when one of the reasons for owning the stock stops being true, quoting the sentence that shows it.

By Nicolas Hong, Louis Neubauer, Robin Cen and Jose Plaza Carreras, for MIT 15.071 The AI Edge, Fall 2026. Public data only (SEC EDGAR). The code uses the working name `thesis_monitor`.

## The problem

An analyst covering 30 or more names can't re-read every filing against the original reasons for owning each stock, so a thesis can break in a 10-Q and go unnoticed for months.

## How it works

```text
thesis -> decompose (Opus) -> analyst approves pillars
each new filing, in date order:
  EDGAR -> split into sections -> route (Haiku) -> assess (Opus, <= 4 tool calls)
        -> verify quotes (code) -> update status, raise alert card (code) -> analyst agrees or disagrees
```

- Decompose turns the thesis into 3 to 5 pillars, each with what would prove it right and what would prove it wrong. Claims a filing can't check, such as valuation, are set aside. Nothing is monitored until the analyst approves.
- Route picks the pillars a filing touches. Assess rates each one INTACT, WEAKENING or BROKEN, or reports no new evidence, with 1 to 3 quotes. Its tools can search earlier filings but never one dated after the filing being assessed.
- A status moves only on a quote found word for word in the filing, and a card goes out only when a status changes or a rating needs a human look. State lives in SQLite; the analyst works in a Streamlit app.

To see what the analyst sees without installing anything, open [`docs/demo/keystone.html`](docs/demo/keystone.html) in a browser (download it first; GitHub shows the source). It is a clickable interface built from our runs.

## Results

We compared two tools. Keystone reads each filing and decides whether each reason for owning the stock still holds. Keyword alerts, the simple approach many analysts use today, fire whenever a filing mentions a word picked for that reason, whether the news is good, bad or irrelevant.

To test them, we replayed a year of filings (318 in all) for 5 real investment theses. Every 3 months, for each reason behind each thesis, we asked whether it was still true, weakening or broken: 80 questions in total. Three AI judges (Claude Sonnet) read the same filings and voted, and their vote is the answer key. Each tool is scored on how often it gave the same answer as the judges.

| | Keystone | Keyword alerts |
|---|---|---|
| Same answer as the judges (80 questions) | 72% (58) | 29% (23) |
| Reasons the judges saw break that the tool flagged as broken | 15 of 15 | 8 of 15 |
| "Broken" calls the judges agreed with | 15 of 24 | 8 of 49 |
| Alerts the judges didn't back, per stock per quarter | 0.95 | 1.25 |
| Quotes found word for word in the filing | 432 of 432 | n/a |

The judges are AI, not human analysts, and no person checked their votes. So this shows how often Keystone reaches the same conclusion as a careful reader, not that it is right 72% of the time. Keystone also over-alerts: 19 of its 27 status changes were changes the judges didn't make, 11 of them calls of "broken" that went too far. Full report and diagnosis: `reports/v1/results.md`.

## Impact and deployment

A plain filing feed sent 317 alerts in a year on these positions (73 without one company's daily buyback notices); Keystone sent 59. It costs $4.27 per position per year on Opus, about $130 for a 30-name book. Rollout would start in shadow mode, with a few analysts for one quarter next to the existing thesis review, after the BROKEN over-calls are fixed. Production needs a daily EDGAR poll, a shared database and data-retention terms that fit the fund's compliance rules.

## Limitations

- Small test set, labelled by an AI jury with no human check.
- The models may know how these stocks did later; point-in-time retrieval and the quote check reduce this but can't rule it out.
- Filings only: no transcripts, news or prices. No yearly thesis renewal yet.
- Not investment advice. The analyst makes every decision.

## Run it

Needs Python 3.13 and an Anthropic API key.

```bash
git clone https://github.com/LouisNeubauer/thesis-monitor.git && cd thesis-monitor
python3.13 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env                    # set ANTHROPIC_API_KEY and SEC_USER_AGENT
python -m scripts.run_demo --budget 5   # Costco demo end to end, about $4 (output: reports/demo/demo.md)
streamlit run app/streamlit_app.py      # add a thesis, approve pillars, read alerts
pytest                                  # offline tests
```

The evaluation needs our private copies of the theses, so it can't be rerun from a fresh clone. `docs/details.md` has the full write-up, from design choices to every command. Released under the MIT License (`LICENSE`).
