# Keystone

Keystone reads every new SEC filing, compares it against your thesis pillars, cites the exact section and sentence, and lets the analyst make the call.

An analyst pastes an investment thesis. A strong model splits it into 3 to 5 pillars, which are claims a filing can confirm or invalidate, and the analyst approves them. For each new 10-K, 10-Q or 8-K, Keystone rates every pillar the filing touches as on track, to review or invalidated. In the code these are ON_TRACK, TO_REVIEW and INVALIDATED, and Keystone can also answer NO_NEW_EVIDENCE or UNCERTAIN. Each rating comes with quotes that code checks word for word against the filing, with the section and paragraph they come from. An alert card is raised only when a rating changes, and the analyst agrees or disagrees with it and says why.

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
- Evidence gate: a status moves only on a quote of at least 15 characters that `verify.py` finds in the filing being assessed. A weak verdict (INVALIDATED, a failed or short quote, a low-confidence change, UNCERTAIN twice, a badly parsed 10-K/10-Q) gets one self-check call (`selfcheck.py`) before `state.py` applies it.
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
- `docs/demo/keystone.html` is a clickable interface built from our runs; open it in a browser, no install. It has two tabs (Inbox and Positions), a 7-step tutorial and the feedback log described below.
- The `smoke_*` scripts make a few real Haiku calls each (under a cent).
- The statuses are ON_TRACK, TO_REVIEW and INVALIDATED in the code and "on track", "to review" and "invalidated" on screen. If your database or private label files were made before the statuses were renamed, run `python -m scripts.migrate_terms` once. It makes a backup first.
- The evaluation needs the private theses in `data/private/` (not in the repo): `python -m eval.run_eval --split test --run-name v1 --budget 30`.

## Results (run v1)

### What we tested

We replayed one year of real filings for 5 companies (GoDaddy, News Corp, Fortrea, Etsy and PENN Entertainment), one filing at a time in date order, as if live. Each company had 4 pillars, and each pillar was checked at the end of each of the 4 quarters: 5 × 4 × 4 = 80 checks. Each check asks one question: given that quarter's filings, is the pillar on track, to review or invalidated?

### Who graded it: three AI judges, no human experts

We had no human expert judges. No public dataset labels filings against an investment thesis, and we had no time to interview analysts. As a stand-in for the different ways professionals read a filing, we used three AI judges. The judges are not part of Keystone. They only write the answer key that Keystone is compared with.

| | Keystone (being tested) | The judges (write the answer key) |
|---|---|---|
| AI model | Claude Opus 5.5 rates the pillars; Claude Haiku 5.5 picks the sections to read | Claude Sonnet 5.5, three copies, each prompted as a different persona |
| What it reads | Each filing as it arrives, and it can search earlier filings | About 3,000 words of excerpts from one quarter's filings, with company names hidden |
| Sees the other's answers? | No | No, never sees Keystone's ratings |
| Its answer for one check | Its rating at the end of the quarter | The majority vote of the three judges |

The three personas:

- Short seller: skeptical; looks hard for signs that the pillar is failing, but only calls it failing when the excerpts show it.
- Portfolio manager who owns the stock: asks whether each pillar still holds after this quarter.
- Forensic accountant: reads the reported numbers closely (definitions, one-off items, non-GAAP adjustments) and checks whether the figures really show what is claimed.

This is one AI judging another. The numbers below count how often Keystone and the judges gave the same answer. They are not evidence of accuracy against real analysts, for four reasons:

- No person checked the judges' votes.
- The judges run on a different model from Keystone, but all of them are Claude models and may make the same mistakes.
- The pillars and keywords that picked the judges' excerpts came from Keystone's first step.
- Everything comes from a single run over 80 checks. We did not repeat it, and the numbers could vary a lot between runs.

### What came out

![Bar chart: number of checks the AI judges and Keystone gave each status](docs/img/results_by_status.svg)

The chart counts how many of the 80 checks each side gave each status. The judges said on track 39 times, to review 24 times and invalidated 15 times. Keystone said on track 36 times, to review 18 times and invalidated 24 times. Each side left 2 checks without a status: the judges found no new evidence, and Keystone answered uncertain.

- A check counts as a match when Keystone and the judges gave it the same answer. That happened on 58 of the 80 checks. This is the agreement rate. On the other 22 checks the two differed.
- Keystone flagged 24 checks as invalidated and the judges flagged 15. All 15 of the judges' are among Keystone's 24. So Keystone missed none of the checks the judges called invalidated, and it raised 9 extra flags, which the judges rated to review (7) or on track (2).
- All 432 quotes Keystone gave were found word for word in the filings. That shows the quoted text is real. It does not show that the rating is right.
- Keystone read 318 filings and raised 59 alert cards in the year, about one a month per company. 25 of the 59 asked the analyst to double-check a weak rating, which Keystone now does itself.
- The run cost $4.27 per company per year on Opus, about $130 a year for 30 companies.

This run predates the self-check, which has not been evaluated yet. It also predates the current status names: the stored results were relabelled (`scripts/migrate_terms.py`) and the run was not repeated. The chart is drawn from `reports/v1/metrics.json` by `python -m scripts.make_results_chart`. Full report and diagnosis: [`reports/v1/results.md`](reports/v1/results.md).

### Examples: one match and two disagreements

Three real cases from run v1. The input is a pillar and a filing. The output is Keystone's status and the sentence it quoted. A disagreement here means the AI judges gave a different status; no human analyst reviewed these cases.

1. Match, Etsy. The pillar says Etsy's sales re-accelerate, and that it is proved wrong if GMS (the value of goods sold on the marketplace) declines year over year. In the earnings release filed on 31 July 2024, Keystone rated the pillar invalidated and quoted "Consolidated GMS was $2.9 billion, down 2.1% year-over-year and down 1.9% on a currency-neutral basis." The judges also said invalidated.
2. Extra flag, Fortrea. The pillar says management's cost program drives the margin improvement, and that it is proved wrong if SG&A (overhead) or direct costs rise as a share of revenue. In the earnings release filed on 13 November 2023, the first after the spin-off, Keystone rated the pillar invalidated and quoted a table row: "Selling, general and administrative expenses, exclusive of depreciation and amortization | 78.9 | 70.7 | 237.7 | 216.5". The judges said to review. The row shows overhead rising from $70.7 million to $78.9 million but states no share of revenue; Keystone worked the share out itself (about 9.3% to 10.2%). Four of the 9 extra flags rest on a bare table row like this one.
3. Miss, GoDaddy. The pillar says revenue growth re-accelerates toward the company's 10% target, and that it is proved wrong if growth stays well below 10%. In the earnings release filed on 1 August 2024, Keystone moved the pillar from to review back to on track and quoted "GoDaddy raised its revenue expectations to a range of $4.525 billion to $4.565 billion, representing year-over-year growth of 7% at the midpoint." The judges said to review, because 7% is higher than before but still short of 10%. Keystone judged the direction of the change and ignored the distance to the target.

A worked example from public files only is in [`reports/demo/demo.md`](reports/demo/demo.md): our own Costco thesis, from the proposed pillars to the alert cards.

## Analyst feedback loop

Keystone drafts and the analyst decides. Every decision the analyst records is kept, because it is the data Keystone needs to get better at one firm's coverage.

In the demo page the analyst can record three things:

- A ruling on each card: agree or disagree, with a one-line reason. A disagreement also says what the status should be.
- Comments, from the analyst or the portfolio manager (PM).
- A missed finding, which is something in a filing that Keystone did not flag, such as a footnote that invalidates a pillar. The analyst picks the position and the pillar, pastes the quote and where it is, chooses a status and adds a comment.

The demo saves all of this in the browser, and the "Feedback log" button downloads it as one JSON file. Each entry is one event. A ruling looks like this (shortened here to one of its three quotes):

```json
{
  "type": "ruling",
  "at": "2026-12-08T22:43:12.173Z",
  "role": "analyst",
  "position": "FTRE",
  "pillar": "P2",
  "filings": [{"form": "8-K", "date": "2023-11-13", "accession": "0001965040-23-000039"}],
  "previous_status": "ON_TRACK",
  "keystone_status": "INVALIDATED",
  "ruling": "disagree",
  "analyst_status": "TO_REVIEW",
  "reason": "First report after the spin-off, with one-time standalone costs. One quarter does not show the cost program failing.",
  "quotes": ["Selling, general and administrative expenses, exclusive of depreciation and amortization | 78.9 | 70.7 | 237.7 | 216.5"]
}
```

The other two entry types are `comment` (who wrote it and the text) and `missed_finding` (the status the analyst chose, the quote and the comment). A full sample is in [`docs/examples/feedback_log.example.json`](docs/examples/feedback_log.example.json). We typed its entries into the demo ourselves to show the format: the filings and quotes are real, and the opinions do not come from a real analyst. The Streamlit app stores agree, disagree and comments in its database (`alerts.analyst_feedback` and the `alert_notes` table). Missed findings and the JSON download exist only in the demo.

How the log would improve Keystone, in three steps. Only the first is built.

1. Built: recall. Before Keystone assesses a pillar, the app adds the analyst's three most recent rulings on that pillar, with their comments, to the prompt. Keystone is told to use them to calibrate how this analyst reads the pillar, and it still needs a quote from the filing for every rating. No model is retrained.
2. Not built: measurement. Each ruling is a human label on one check, which the evaluation lacks today. The agree rate (the share of cards the analyst agreed with) would replace agreement with the AI judges.
3. Not built: training. A disagreement, with the corrected status and the reason, shows where Keystone draws the line between to review and invalidated differently from the analyst. A missed finding shows a passage Keystone should have picked up. With enough of them, a firm could rewrite the prompts, add worked examples to them, or fine-tune a model on its own log.

This is where a moat could come from, and it is a hypothesis we have not tested. A generalist model reads a filing the same way for every fund. The log records how one firm reads it: which pillars it holds, where it draws the line, and what it treats as noise. A Keystone tuned on that log would fit that firm's coverage and reasoning, and the log grows every time an analyst rules on a card. An illustration, which did not occur in run v1: Keystone flags a CEO departure as invalidating a pillar that depends on the CEO, and the analyst disagrees because the successor is stronger. That reason, recorded once, is what the next assessment of the pillar would see.

## Limitations

- The evaluation is one AI judging another. The answer key comes from three AI judges and no person checked it. Matching on 58 of 80 checks means Keystone agreed with those judges 58 times, in one run.
- There is no human ground truth. We do not know how often Keystone, or the judges, would agree with an analyst. 80 checks on 5 companies is also a small test.
- The models are generalists. Claude Opus, Sonnet and Haiku were not fine-tuned on equity research or on any fund's past decisions. Today the only adaptation is that the analyst's recent rulings are added to the prompt.
- Keystone rates pillars invalidated too easily and changes ratings too often. 9 of its 24 invalidated calls were ones the judges did not make. Counting each pillar once per quarter, it changed a rating 27 times, and the judges disagreed with 19 of those changes.
- Some outcomes produce no card: a rating the self-check holds or downgrades, and a 10-K/10-Q that could not be parsed (the run prints a warning). The app does not list them yet.
- Filings only, no news or prices. Models may know later outcomes; point-in-time reads reduce this but cannot rule it out.
- Not investment advice. Full list, risks and deployment needs: [`docs/details.md`](docs/details.md). MIT License ([`LICENSE`](LICENSE)).

## Next steps

1. Run a pilot with one or two analysts at a target firm, each tracking about 10 positions, alongside their usual thesis review.
2. Measure two things in the pilot. The agree rate is the share of alert cards the analyst agrees with. The lead time is how much earlier Keystone flags a change than the analyst's own review would have.
3. Use the feedback log from the pilot to retrain Keystone: first the prompts and their worked examples, then a model fine-tuned on the firm's rulings.
4. Replace the AI judges with human analyst judges. The pilot's rulings become the answer key, starting with at least one thesis labeled by hand.

The smaller open items, such as the over-called invalidated ratings and the untested self-check, are in [`docs/open-questions.md`](docs/open-questions.md).
