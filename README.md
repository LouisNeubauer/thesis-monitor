# Keystone

Keystone is an agent that checks an investment thesis against every new SEC filing. An analyst pastes a thesis; a strong model splits it into 3 to 5 testable claims (pillars), which the analyst approves. For each new 10-K, 10-Q or 8-K, the agent rates every pillar the filing touches as INTACT, WEAKENING or BROKEN (or NO_NEW_EVIDENCE / UNCERTAIN), backs each rating with quotes that code verifies against the filing, and raises an alert card only when a rating changes.

MIT 15.071 The AI Edge, Fall 2026 (Project 2), by Nicolas Hong, Louis Neubauer, Robin Cen and Jose Plaza Carreras. The package is `thesis_monitor`. The problem, evaluation, impact, deployment and adoption plan are in [`docs/details.md`](docs/details.md).

## Architecture

```text
EDGAR -> edgar_client / filings (throttled, cached) -> parser (sections) -> SQLite
thesis -> decompose (strong LLM) -> analyst approves pillars -> SQLite
monitor, per filing in date order (as_of = filing date):
    route (fast LLM: which pillars, which sections)
    -> assess (strong LLM, tool loop, at most 4 read-only tool calls)
    -> verify quotes (code) -> self-check weak verdicts (strong LLM, one call)
    -> state: status rules, alert on change (code)
Streamlit app and eval harness read SQLite.
```

- Models: `claude-opus-5-5` decomposes, assesses and self-checks; `claude-haiku-5-5` routes. Single calls use structured outputs validated with pydantic (`llm.call_structured`). The assessor runs a tool loop (`llm.run_tool_loop`) with `search_sections`, `get_section` and `get_prior_assessments`; code caps it at 4 calls and validates the final `submit_assessment`.
- No look-ahead: every filing read goes through `retrieval.py` with an `as_of` date, and the tools get the company and date from code, never from the model.
- Evidence gate: a status moves only on a quote of at least 15 characters that `verify.py` finds in the filing being assessed. A weak verdict (BROKEN, a failed or short quote, a low-confidence change, UNCERTAIN twice, a badly parsed 10-K/10-Q) gets one self-check call (`selfcheck.py`) before `state.py` applies it.
- State: one SQLite file (`db.py`). Every row carries a `run_id`, so runs resume where they stopped. Every model call is logged with tokens and latency in `llm_calls`, and each run stops at a USD cap (default $2).
- Code map: [`CONTRIBUTING.md`](CONTRIBUTING.md). Design choices and alternatives: [`docs/details.md`](docs/details.md) and [`docs/spec.md`](docs/spec.md).

## Setup

Needs Python 3.13 and an Anthropic API key.

```bash
git clone https://github.com/LouisNeubauer/thesis-monitor.git && cd thesis-monitor
python3.13 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env
```

In `.env`, set `ANTHROPIC_API_KEY` and `SEC_USER_AGENT` (a name and contact email; the SEC requires it on automated requests). Optional: `MODEL_STRONG` and `MODEL_FAST` to change models (`MODEL_STRONG=claude-haiku-5-5` makes runs cost cents), `NOTABLE_ITEMS=1` to also list notable items that touch no pillar, and `DB_PATH`. Filings are cached under `data/` (gitignored).

## Usage

```bash
pytest                                   # unit tests, offline, no API key
python -m scripts.check_monitor          # also check_app, check_state, check_assess, check_route,
                                         # check_tools, check_decompose: offline, as in CI

python -m scripts.run_demo --budget 5    # Costco demo end to end: ingest, decompose, replay.
                                         # About $4 on Opus; writes reports/demo/demo.md

python scripts/ingest.py --ticker COST --start 2023-03-15 --end 2024-03-15   # filings for a new position
streamlit run app/streamlit_app.py       # add the thesis, approve pillars, run, read alerts
python -m thesis_monitor.monitor --thesis <thesis_id> --until 2024-03-15     # same replay from the CLI
```

- The app has four pages: add a position, approve pillars, positions (status cards, timeline, risk-factor changes) and alerts (quotes with a source preview, agree/disagree, comments and decisions). The app and the CLI share run id `app`, so either one resumes the other.
- `docs/demo/keystone.html` is a clickable interface built from our runs; open it in a browser, no install.
- The `smoke_*` scripts make a few real Haiku calls each (under a cent).
- The evaluation needs the private theses in `data/private/` (not in the repo): `python -m eval.run_eval --split test --run-name v1 --budget 30`.

## Results (run v1)

We replayed a year of filings for 5 companies and compared the agent with an answer key from three Claude Sonnet judges on 80 pillar-quarters (company names masked, excerpts only, no human check).

| | Agent | Keyword rule | Always INTACT |
|---|---|---|---|
| Agreement with the answer key | 72% (kappa 0.58) | 29% (0.01) | 49% (0) |
| BROKEN caught, of 15 | 15 | 8 | 0 |
| BROKEN calls the judges agreed with | 15 of 24 | 8 of 49 | n/a |

All 432 quotes were found word for word in their filings. Cost: $4.27 per company per year on Opus. Run v1 predates the self-check, which has not been evaluated. Report and diagnosis: [`reports/v1/results.md`](reports/v1/results.md).

## Limitations

- The answer key is an AI jury with no human check, and both the agent and the jury are Claude models.
- The agent over-calls BROKEN (9 of 24), and 19 of its 27 status changes disagreed with the jury.
- Some outcomes produce no card: a rating the self-check holds or downgrades, and a 10-K/10-Q that could not be parsed (the run prints a warning). The app does not list them yet.
- Filings only, no news or prices. Models may know later outcomes; point-in-time reads reduce this but cannot rule it out.
- Not investment advice. Full list, risks and deployment needs: [`docs/details.md`](docs/details.md). MIT License ([`LICENSE`](LICENSE)).
