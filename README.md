# Keystone

Keystone reads every new SEC filing, compares it against your thesis pillars, cites the exact section and sentence, and lets the analyst make the call.

An analyst pastes a thesis, a strong model splits it into 3 to 5 pillars (claims a filing can confirm or invalidate), and the analyst approves them. For each new 10-K, 10-Q or 8-K, Keystone rates each pillar it touches as on track, to review or invalidated, with quotes that code checks word for word.

This page is for a data scientist or ML engineer at an investment firm who would run or extend Keystone. MIT 15.071, Fall 2026: Nicolas Hong, Louis Neubauer, Robin Cen, Jose Plaza Carreras. [Full write-up](docs/details.md), [code map](CONTRIBUTING.md), [MIT License](LICENSE).

## Architecture, setup and usage

```text
EDGAR -> filings -> parser (sections) -> SQLite <- approved pillars <- decompose (Opus) <- thesis
per filing, by date: route (Haiku) -> assess (Opus, max 4 tool calls) -> verify quotes (code)
                     -> self-check weak verdicts (Opus) -> status and alert (code)
No look-ahead: every read carries an as_of date. A status moves only on a verified quote.
```

```bash
git clone https://github.com/LouisNeubauer/thesis-monitor.git && cd thesis-monitor
python3.13 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env                    # then set ANTHROPIC_API_KEY and SEC_USER_AGENT
pytest                                  # offline tests, no API key
python -m scripts.run_demo --budget 5   # Costco demo end to end, about $4 on Opus
streamlit run app/streamlit_app.py      # the app: add a position, approve pillars, rule on alerts
```

No API key: read [the sample run](reports/demo/demo.md), or download [the demo page](docs/demo/keystone.html) and open it in a browser.

## Results (run v1)

<img src="docs/img/results_by_status.svg" align="right" width="290" alt="Bar chart: number of checks the AI judges and Keystone gave each status">

We replayed a year of filings for 5 companies: 4 pillars each, checked at the end of 4 quarters, so 80 checks. We had no human expert judges (no public labeled data, no time for interviews). Three AI judges stand in: Claude Sonnet as a short seller, a portfolio manager and a forensic accountant, while Keystone runs on Opus and Haiku. This is AI judging AI in a single run. The numbers are not evidence of accuracy against real analysts and could vary a lot between runs.

- Agreement: Keystone and the judges gave the same status on 58 of the 80 checks.
- Invalidated: Keystone flagged 24 checks and the judges 15, all among Keystone's 24. No misses, 9 extra flags.
- Match: goods sold on Etsy fell 2.1%, and both said invalidated. Extra flag: Keystone invalidated a Fortrea pillar from a bare table row; the judges said to review. Miss: only the judges flagged GoDaddy's 7% forecast against a 10% target.

## Feedback loop, limitations and next steps

- Feedback loop: the analyst agrees or disagrees with each card, says why, and can flag a finding Keystone missed. The demo saves it all as a JSON log, and the app feeds the last three rulings on a pillar into the next prompt. Tuning Keystone on a firm's own log could become a moat (untested).
- Limitations: the evaluation is AI judges on 80 checks, with no human ground truth. The models are generalists, not fine-tuned on equity research. Keystone rates pillars invalidated too easily. It reads filings only. Not investment advice.
- Next steps: pilot with one or two analysts at a target firm, each tracking about 10 positions. Measure how often the analyst agrees with a card (agree rate) and how much sooner Keystone flags a change than the analyst's own review (lead time). Retrain on the feedback log. Replace the AI judges with human analyst judges.
