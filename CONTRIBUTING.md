# Contributing to Keystone

Keystone is complete as a course prototype (MIT 15.071, Fall 2026). Everything the README describes as working is built and tested offline, and every pull request runs those tests on GitHub. The deployment pieces in `docs/details.md` (a daily EDGAR check, a shared database, a link to a research platform) are not built. The notable items have been run once, on the six demo positions, and the self-check has not been evaluated. This file says how the code is organised, how to check a change, and how to get it merged. The README says what Keystone does; `docs/details.md` has the full write-up.

## Setup

```bash
git clone https://github.com/LouisNeubauer/thesis-monitor.git && cd thesis-monitor
python3.13 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env    # only needed for real runs: ANTHROPIC_API_KEY and SEC_USER_AGENT
```

The tests and checks below need no API key and no `.env`.

## Where things are

| Path | What it does | Workstream |
|---|---|---|
| `thesis_monitor/config.py` | All settings, read once from `.env` | A |
| `thesis_monitor/edgar_client.py`, `filings.py` | Download filings from SEC EDGAR (throttled, cached) | A |
| `thesis_monitor/parser.py` | Filing HTML to clean text and sections | A |
| `thesis_monitor/retrieval.py` | The only read path into stored filings; every read takes an `as_of` date | A |
| `thesis_monitor/verify.py` | Check that a quote is in the filing, word for word | A |
| `thesis_monitor/preview.py` | The filing text around a quote, for the source preview | A |
| `thesis_monitor/compare.py` | Risk-factor changes against the latest earlier 10-K or 10-Q (no model call) | A |
| `thesis_monitor/llm.py` | Claude API wrapper; logs every call and its cost | B |
| `thesis_monitor/prompts.py` | All prompt text | B |
| `thesis_monitor/decompose.py`, `route.py`, `assess.py`, `tools.py` | The three model steps and the assessor's tools | B |
| `thesis_monitor/selfcheck.py` | Re-checks a weak verdict before it is applied (`docs/self_check_spec.md`) | B |
| `thesis_monitor/state.py` | Status rules, self-check triggers, alerts, comments and past rulings | B |
| `thesis_monitor/notable.py` | Other notable items per filing (opt-in, `NOTABLE_ITEMS=1`) | B |
| `thesis_monitor/monitor.py` | Replays a position's filings in date order | B |
| `app/streamlit_app.py` | The analyst's app | B |
| `eval/`, `scripts/ingest.py`, `scripts/label_jury.py`, `scripts/make_results_chart.py` | Evaluation, data loading and the README chart | A |
| `scripts/run_demo.py`, `scripts/decompose_all.py` | End-to-end demo and batch decompose | B |
| `scripts/build_demo_html.py`, `docs/demo/` | The clickable demo page and its template. The page is generated: edit the template, then rebuild | B |
| `scripts/backfill_notable.py` | Fills in the notable items for the demo positions without rerunning the monitor | B |
| `scripts/check_*.py`, `scripts/smoke_*.py`, `tests/` | Offline checks, live smoke tests, unit tests | both |
| `thesis_monitor/schemas.py`, `db.py`, `requirements.txt` | Shared types, database schema, packages | shared |

Workstream A is the data layer and evaluation; B is the agent and the app. Keep a change inside one workstream where you can. If it needs a change in the other, say so in the pull request. Shared files change only when the team agrees, and the types in `schemas.py` and the tables in `db.py` follow `docs/spec.md` (change the spec first). A new module that needs its own table creates it itself, as `state.ensure_notes_table` and `notable.ensure_table` do.

## Rules

- Never commit to `main`. Branch from an up-to-date `main` as `a/<task>` or `b/<task>` and open a pull request.
- Never commit `.env`, anything under `data/`, or `*.db` files. Stage files by name, not with `git add .`.
- Every filing read goes through `retrieval.py` with an `as_of` date, so nothing can see a filing from after the one being assessed.
- A status only moves on a quote of at least 15 characters that `verify.py` finds in the filing, and a weak rating is re-checked by `selfcheck.py` before it moves a status. Keep both for anything new that rates or shows text from a filing.
- A new package goes into `requirements.txt` in the same commit.
- Text from a filing or a model shown with `unsafe_allow_html=True` must go through `html.escape()` first.
- Keep code simple and comment the intent; some of the team are new to Python.

`CLAUDE.md` holds the same rules for Claude Code.

## Checking a change

GitHub runs these on every pull request (`.github/workflows/tests.yml`). Run them before you push:

```bash
pytest                                  # unit tests, offline
python -m scripts.check_monitor         # agent layer with faked model calls, offline
python -m scripts.check_app             # the Streamlit app, headless, offline
# also: check_decompose, check_route, check_tools, check_assess, check_state
```

`check_jury` and `check_run_eval` need the private eval data and skip without it. The `smoke_*` scripts make real API calls (Haiku by default, under a cent each); `smoke_selfcheck` also needs the filings database.

## Data you won't have

The three statuses were renamed to ON_TRACK, TO_REVIEW and INVALIDATED on Dec 8. If your `data/thesis_monitor.db` or `data/private/eval/` files are older than that, run `python -m scripts.migrate_terms` once after pulling: it renames the stored values and keeps a backup of every file it changes. Until you do, the app and the evaluation will stop on the old names.

The five eval theses are third-party write-ups, kept out of the repo in `data/private/`, and the filings database lives in `data/thesis_monitor.db`. Without them you can still:

- run the Costco demo end to end from public filings: `python -m scripts.run_demo --budget 5` (about $4 on Opus)
- add your own positions in the app
- run every test and check above

Rebuilding the demo page (`python -m scripts.build_demo_html`) and rerunning the evaluation need the private data. If you change the demo template, rebuild the page on a machine that has the database, or ask a team member to.

## Open work

Where the project stands is in `docs/open-questions.md` (decisions so far, and the open items). The main ones:

- Keystone over-calls INVALIDATED (9 of its 24 INVALIDATED calls in run v1). The fix we would try first is in `docs/details.md`, "What went wrong and what we would change".
- The self-check came after run v1 and has not been evaluated. Rerunning the evaluation (`python -m eval.run_eval --split test --run-name v2 --budget 30`, about $24) would measure it.
- The answer key comes from an AI jury. Labeling at least one thesis by hand would show how far to trust it.
- Other notable items (`NOTABLE_ITEMS=1`) have been run once, on the six demo positions (`scripts/backfill_notable.py`). They repeat an open issue in every filing that mentions it; grouping repeats is the next step.
- About a quarter of the reworded pairs in the risk-factor comparison are tiny edits (a comma, "European Union" to "E.U."). Hiding pairs above about 0.97 word similarity would remove them; it needs a demo rebuild.
- No yearly thesis renewal.
