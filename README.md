# Thesis Monitor

An agent that tracks whether an investment thesis still holds after the stock is bought.

An analyst pastes a thesis. The agent splits it into 3 to 5 testable beliefs, called pillars, and the analyst approves or edits them. Then, for each new SEC filing, the agent decides which pillars the filing touches, reads the relevant sections, and rates each pillar INTACT, WEAKENING or BROKEN. Every rating cites exact quotes from the filing, and the analyst is alerted only when a status changes or a rating needs a human look.

Course project, MIT 15.071 The AI Edge, Fall 2026. Built on public data only (SEC EDGAR).

## Why

A fund analyst covering 30 or more names can't re-read every filing against the original reasons for owning each stock. Theses drift: a pillar can break in a 10-Q and go unnoticed for months. Keyword alerts don't fix this, because they fire on every mention and leave the analyst to sort the noise. The monitor runs alongside the quarterly thesis review and points at the one sentence that matters.

## How it works

```text
EDGAR -> edgar_client / filings -> parser (sections) -> SQLite
thesis -> decompose (strong LLM) -> analyst approval -> SQLite
monitor, per filing in date order (as_of = filing date):
    route (fast LLM) -> assess (strong LLM, tool loop, max 4 tool calls)
    -> verify quotes (code) -> state: status, alert, escalation (code)
Streamlit app and eval harness read SQLite.
```

- Models read and judge: decompose, route and assess. Code fetches, parses, verifies quotes, tracks state and decides alerts.
- Every filing read goes through `retrieval.py` with an `as_of` date. The assessor's tools get `cik` and `as_of` from code, so the model can't open a filing from after the one it is assessing. Two filings on the same day are ordered by accession number.
- A status only moves on a quote that was found word for word (or after whitespace and punctuation normalization) in the filing being assessed. Unverified quotes trigger a review instead.
- BROKEN never flips straight back to INTACT unless the assessor is highly confident; otherwise it steps down to WEAKENING.
- Ratings go to a review queue when the verdict is BROKEN, a status changes on low confidence, a pillar is UNCERTAIN twice in a row, a quote fails verification, or a 10-K/10-Q had to be parsed in chunks.
- Each `run_timeline` call stops after $2 of API spend (`--budget` raises it). All state lives in one SQLite file, and every row carries a `run_id`, so interrupted runs resume where they stopped.

## Setup

Requires Python 3.13.

```bash
git clone <repo> && cd thesis-monitor
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # set ANTHROPIC_API_KEY and SEC_USER_AGENT
```

The SEC asks for a User-Agent with a name and contact email, for example `SEC_USER_AGENT="ThesisMonitor MIT-Sloan you@example.edu"`. The client stays under 5 requests per second and caches every download under `data/cache/`.

Models default to `claude-opus-5-5` for decompose and assess and `claude-haiku-5-5` for routing. Override them with `MODEL_STRONG` and `MODEL_FAST` in `.env`.

## Usage

```bash
# 1. Download and parse filings for a ticker and window
python scripts/ingest.py --ticker COST --start 2023-03-15 --end 2024-03-15

# 2. Propose pillars for every thesis in data/private/eval/theses.jsonl
python -m scripts.decompose_all

# 3. Approve pillars and run the monitor in the app
streamlit run app/streamlit_app.py

# or replay a position from the command line
python -m thesis_monitor.monitor --thesis cost_2023-03-15 --until 2024-03-15
```

The app has four pages: add a position, approve pillars, positions (status cards and timeline), and alerts (with agree/disagree feedback). `docs/examples/demo_thesis.md` is a Costco thesis we wrote for testing.

## Tests

```bash
pytest                                  # data layer: parser, retrieval, verify, point-in-time
python -m scripts.check_monitor         # agent layer, offline; also check_decompose, check_route,
                                        # check_tools, check_assess, check_state, check_app
python -m scripts.smoke_monitor         # one real end-to-end run on Haiku (costs cents)
```

The `check_*` scripts make no API calls. The `smoke_*` scripts make real calls and default to Haiku.

## Evaluation

```bash
python -m eval.run_eval --split test --run-name v1 --budget 30
```

The eval runs the agent and a keyword-alert baseline over the 5 test theses (BLMN is the dev thesis), each over the 12 months of filings after its date. Three Sonnet judges label every pillar-quarter of the test theses, and the majority vote is the label; no person labeled any row (see Deviations from the spec). The corpus is 335 filings and 1,678 sections. Run v1 on Opus cost $21.33. The full report, with per-thesis numbers, examples, the failure log and a diagnosis, is in `reports/v1/results.md`.

| Metric (test split, run v1) | Agent | Keyword baseline |
|---|---|---|
| Agreement with labels (kappa) | 72% (0.58) | 29% (0.01) |
| Agreement on running status (kappa) | 75% (0.61) | 29% (0.01) |
| Recall on BROKEN (strict / lenient) | 100% / 100% | 53% / 87% |
| Quotes verified word for word | 100% | n/a |
| False alerts per position-quarter | 0.95 | 1.25 |
| Alerts per position-quarter | 1.35 | 1.50 |

Agreement on running status carries the last status through quarters with no new evidence; a monitor that never alerts would score 49% on it. Agreement is counted per pillar-quarter, so each thesis carries 16 rows. Filing counts matter only for the naive filing tracker (one alert per filing, 317 alerts in total), where NWSA's 245 daily buyback notices out of its 260 filings dominate.

The source theses are third-party write-ups and are not in the repo (`data/private/` is gitignored). To reproduce, add your own theses in the format of `docs/examples/` and `eval/label_template.csv`.

## Deviations from the spec

- Structured output. `claude-opus-5-5` rejects forced `tool_choice` and the `temperature` parameter. Decompose and route use structured outputs (`messages.parse` with a pydantic model). The assessor's tool loop runs with `tool_choice` auto, and code enforces the 4-call budget and the final submit.
- Plural keywords. Keyword matching is whole-token, so "repurchase" doesn't match "repurchases". The decompose prompt asks for both forms.
- Section ranking in `retrieval.search_sections`. The spec ranks by query-term counts with title hits counted twice. The code keeps the double title weight but sorts by coverage (how many distinct query terms appear), then density (weighted hits divided by the square root of the section's length), then filing date. On Apple's 10-K/10-Q set, raw counts ranked the 10,987-word financial statements first for "share repurchase program" and left the ~280-word repurchase section out of the top three. Coverage and density put the repurchase sections first.
- Parser fallback in `parser.split_sections`. The spec falls back to fixed-size chunks when a 10-K or 10-Q yields fewer than 3 sections. Two more cases now trigger it: every heading match is a row from the table of contents, or one section holds 90% or more of the words while over half the sections are under 25 words. Costco writes body headings as `Item 7-Management's Discussion`, with a dash, so the heading pattern (now accepting `.`, `-` and `:`) once matched only the contents table. That gave 21 stub sections plus one of 31,637 words, still reported as `ok`. A fallback is escalated for review, so an honest fallback beats a wrong split. The most concentrated genuine 10-Q in the corpus holds 76% of its words in one section, well under the threshold.
- Baseline keywords. The spec has the two of us write `baseline_keywords` by hand. Claude drafted them from the proposed pillars, and Nicolas approved them as drafted, with the pillars, before both were frozen. The drafts were checked against the eval filings for vocabulary only. Terms that never appear were dropped (GoDaddy reports "normalized EBITDA" and never writes "Adjusted EBITDA" or "Rule of 40"), and no two keywords for a pillar overlap, so one mention is never counted twice. Keywords were not tuned on baseline verdicts, because that would fit the baseline to the test filings.
- Labels from an AI jury, with no human labels. The spec has both of us label all 96 pillar-quarters by hand. There wasn't time, so `scripts/label_jury.py` has three `claude-sonnet-5-5` judges (a short seller, a portfolio manager and a forensic accountant) label the 80 test rows. Each judge sees the pillar and about 3,000 words of excerpts from that quarter's filings only, with company, brand and people names masked, and nothing from the agent. Sonnet is used because the agent runs on Opus and Haiku. The label is the 2-of-3 or 3-of-3 vote, and every row had at least two judges agreeing. No human checked these labels, so the results measure how often the agent agrees with this jury, not with a human analyst. The three judges are one model with different prompts, so their mistakes are likely to overlap. Masking hides names but not every clue (brands like theScore BET stay), and excerpts are picked by keyword, so evidence that doesn't use those words can be missed. Details in `docs/jury_spec.md`.

## Limitations

- Small evaluation set (5 test theses), labeled by an AI jury with no human check (see Deviations from the spec).
- The agent's models and the jury's model may know how these stocks did after the thesis dates. Point-in-time retrieval, the jury's name masking and the quote gate reduce this but can't rule it out.
- Sections are split with heading patterns. Unusual filings fall back to fixed-size chunks.
- Filings only: no transcripts, news or prices. Pillars about valuation or sentiment are listed as untestable.
- Not investment advice. The analyst makes every decision.

## Contributing

Work on a branch and open a pull request; nobody pushes to `main`. Never commit `.env`, `data/` or `*.db` files. `CLAUDE.md` has the team's working rules and `docs/spec.md` the full design.
