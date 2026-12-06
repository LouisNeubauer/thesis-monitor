# Keystone

Thesis surveillance for fundamental analysts. Keystone reads every SEC filing a company publishes and tells the analyst when one of the reasons for owning the stock stops being true, quoting the sentence that shows it.

By Nicolas Hong, Louis Neubauer, Robin Cen and Jose Plaza Carreras, for MIT 15.071 The AI Edge, Fall 2026. Public data only (SEC EDGAR). The code uses the working name `thesis_monitor`.

## The problem

An analyst covering 30 or more names can't re-read every filing against the original reasons for owning each stock, so a thesis can break in a 10-Q and go unnoticed for months. Keyword alerts fire on every mention and leave the analyst to sort the noise.

## How it works

```text
thesis -> decompose (Opus) -> analyst approves pillars
each new filing, in date order:
  EDGAR -> split into sections -> route (Haiku) -> assess (Opus, <= 4 tool calls)
        -> verify quotes (code) -> update status, raise alert card (code) -> analyst agrees or disagrees
```

- Decompose turns the thesis into 3 to 5 pillars, each with what would prove it right and what would prove it wrong. Claims a filing can't check, such as valuation, are set aside. Nothing is monitored until the analyst approves.
- Route picks the pillars a filing touches. Assess rates each one INTACT, WEAKENING or BROKEN, or reports no new evidence, with 1 to 3 quotes. Its tools search earlier filings, open a section and look up its own past ratings; code blocks any filing dated after the one being assessed.
- Code checks every quote word for word against the filing, and a status moves only on a verified quote. A card goes out only when a status changes or a rating needs a human look.
- Filings and state live in SQLite; the analyst works in a Streamlit app.

To see what the analyst sees without installing anything, open [`docs/demo/keystone.html`](docs/demo/keystone.html) in a browser (download it first; GitHub shows the source). It is a clickable interface built from our runs: an inbox of all 62 alert cards, the six positions with every filing and pillar, a quarterly and year-end review, and the track record.

## Results

We replayed 5 third-party theses over the 12 months of filings after each (318 filings) against a keyword-alert rule.

| Run v1, 80 pillar-quarters | Keystone | Keyword rule |
|---|---|---|
| Agreement with the labels | 72% (58 of 80) | 29% (23 of 80) |
| Breaks in the labels it caught | 15 of 15 | 8 of 15 |
| BROKEN calls that matched the labels | 15 of 24 | 8 of 49 |
| False alerts per position-quarter | 0.95 | 1.25 |
| Quotes found word for word in the filing | 432 of 432 | n/a |

A pillar-quarter is one pillar over one 3-month window. The labels come from an AI jury of three Claude Sonnet judges that no person checked, so these numbers measure agreement with that jury, not accuracy. Keystone over-alerts: 19 of its 27 status changes were not in the labels, 11 of them over-called BROKENs. Full report and diagnosis: `reports/v1/results.md`.

## Impact and deployment

A plain filing feed sent 317 alerts in a year on these positions (73 without one company's daily buyback notices); Keystone sent 59 cards, each tied to a pillar and a quoted sentence. It costs $4.27 per position per year on Opus, about $130 for a 30-name book. Rollout would start in shadow mode, with a few analysts for one quarter next to the existing thesis review, after the BROKEN over-calls are fixed. Production needs a daily EDGAR poll, a shared database and data-retention terms that fit the fund's compliance rules.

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

The evaluation needs our private copies of the theses, so it can't be rerun from a fresh clone. `docs/details.md` has the full write-up: design choices, prompts, examples, failure diagnosis, deployment plan, deviations from the spec and every command. Released under the MIT License (`LICENSE`).
