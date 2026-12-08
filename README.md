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

### What we tested

We replayed one year of real filings for 5 companies (GoDaddy, News Corp, Fortrea, Etsy and PENN Entertainment), one filing at a time in date order, as if live. Each company had 4 pillars, and each pillar was checked at the end of each of the 4 quarters: 5 × 4 × 4 = 80 checks. Each check asks one question: given that quarter's filings, is the pillar on track (INTACT in the code), weakening or broken?

### Two different AIs: Keystone and the judges

Two separate AIs appear in this test. Keystone is the system being tested. The judges are a separate AI used only to write the answer key, since there is no official right answer to grade against; they are not part of Keystone.

| | Keystone (being tested) | The judges (write the answer key) |
|---|---|---|
| AI model | Claude Opus 5.5 rates the pillars; Claude Haiku 5.5 picks the sections to read | Claude Sonnet 5.5, three copies prompted as a short seller, a portfolio manager and a forensic accountant |
| What it reads | Each filing as it arrives, and it can search earlier filings | About 3,000 words of excerpts from one quarter's filings, with company names hidden |
| Sees the other's answers? | No | No, never sees Keystone's ratings |
| Its answer for one check | Its rating at the end of the quarter | The majority vote of the three judges |

The three judges are the same AI model, each instructed to reason like a different investment professional, so the answer key reflects three ways a fund reads a filing:

- Short seller: skeptical; looks hard for signs that the pillar is failing, but only calls it failing when the excerpts show it.
- Portfolio manager who owns the stock: asks whether the original reason to own it still holds after this quarter.
- Forensic accountant: reads the reported numbers closely (definitions, one-off items, non-GAAP adjustments) and checks whether the figures really show what is claimed.

The judges said on track 39 times, weakening 24 times, broken 15 times, and no news 2 times. These 80 answers are the answer key; every score below means "how often a tool agreed with the judges". No person checked their votes. A different model and hidden company names keep the judges apart from Keystone, but not fully: both are Claude models and may make the same mistakes, and the pillars and keywords that picked the judges' excerpts came from Keystone's first step.

### What Keystone is compared with

- The keyword rule is a simple tool with no AI, like a news alert. For each pillar we pick a few words in advance (for a pillar about store sales, "comparable sales"). The rule counts how often one of those words appears within 30 words of a negative word such as "decline" or "loss": never means on track, once or twice means weakening, three or more times means broken. It does not understand meaning, so "comparable sales rose 6%, despite lower gas prices" counts as bad news.
- "Always on track" is a tool that ignores the filings and answers on track every time. Because the judges said on track in 39 of the 80 checks, this lazy tool is right 49% of the time for doing no work. A useful tool has to beat 49%.

| | Keystone | Keyword rule | Always "on track" |
|---|---|---|---|
| Checks where the tool gave the judges' answer (out of 80) | 58 (72%) | 23 (29%) | 39 (49%) |
| Broken pillars caught (out of the 15 the judges called broken) | 15 | 8 | 0 |
| Times the tool said "broken" | 24 | 49 | 0 |
| ...of which the judges also said broken | 15 | 8 | 0 |
| Kappa: agreement beyond luck (0 = chance, 1 = perfect) | 0.58 | 0.01 | 0 |

### How to read the table

- Keystone matched the judges 72% of the time, well above the free 49%. The keyword rule (29%) does worse than doing nothing, because it raises many false alarms.
- Kappa removes the agreement a tool would get by luck, given how often each answer appears. Keystone's 0.58 is moderate agreement and the keyword rule's 0.01 is chance level. Always "on track" scores 0 because its 49% comes only from on track being the most common answer.
- Keystone caught all 15 broken pillars, but its main weakness is false alarms: of its 24 "broken" calls, the judges rated 9 as weakening (7) or on track (2).
- All 432 quotes Keystone gave were found word for word in the filings. This proves the evidence it quotes is real, not that its rating is right.
- It sent 59 alert cards in the year, about one a month per company, against 317 if every filing raised an alert. 25 of the 59 asked the analyst to double-check a weak rating, which Keystone now does itself.
- It cost $4.27 per company per year on Opus, about $130 a year for 30 companies.

This run predates the self-check, which has not been evaluated yet. Full report and diagnosis: [`reports/v1/results.md`](reports/v1/results.md).

## Limitations

- The answer key comes from AI judges, not people, so 72% means "agrees with the AI judges", not "right 72% of the time". 80 checks on 5 companies is a small test.
- Keystone changes ratings too often. Counting each pillar once per quarter, it changed a rating 27 times, and the judges disagreed with 19 of those changes.
- Some outcomes produce no card: a rating the self-check holds or downgrades, and a 10-K/10-Q that could not be parsed (the run prints a warning). The app does not list them yet.
- Filings only, no news or prices. Models may know later outcomes; point-in-time reads reduce this but cannot rule it out.
- Not investment advice. Full list, risks and deployment needs: [`docs/details.md`](docs/details.md). MIT License ([`LICENSE`](LICENSE)).
