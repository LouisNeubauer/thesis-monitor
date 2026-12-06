# Keystone: full write-up

The long version of the README, with the design, prompts, evaluation details, deployment plan, deviations from the spec and every run and test command.

Thesis surveillance for fundamental analysts: an agent that tracks whether an investment thesis still holds after the stock is bought.

Keystone started under the working name Thesis Monitor, and the code still uses it: the repo is `thesis-monitor` and the Python package is `thesis_monitor`.

An analyst pastes a thesis. The agent splits it into 3 to 5 beliefs that a filing can check, called pillars, and the analyst approves or edits them. Then, for each new SEC filing, the agent decides which pillars the filing touches, reads the relevant sections, and rates each pillar INTACT, WEAKENING or BROKEN. Every rating cites exact quotes from the filing, and the analyst is alerted only when a status changes or a rating needs a human look.

Course project, MIT 15.071 The AI Edge, Fall 2026. Built on public data only (SEC EDGAR).

## Result in short

On 5 real theses replayed over 12 months, the agent agreed with our labels on 72% of pillar-quarters (58 of 80; a pillar-quarter is one pillar over one 3-month window), against 29% for a keyword rule. It flagged all 15 breaks in the labels, but 9 of its 24 BROKEN calls and 19 of its 27 status changes were not in the labels, so it over-alerts. The labels come from an AI jury of three Claude Sonnet judges and no person checked them, so these numbers show agreement with that jury, not accuracy. Full report: `reports/v1/results.md`. Worked example: `reports/demo/demo.md`.

## The problem

A fund analyst covering 30 or more names can't re-read every filing against the original reasons for owning each stock. Theses drift: a pillar can break in a 10-Q and go unnoticed for months. Keyword alerts don't fix this, because they fire on every mention and leave the analyst to sort the noise. The monitor runs alongside the quarterly thesis review and points at the one sentence that matters.

## What the agent does

### The tasks

1. Decompose. Turn the analyst's thesis into 3 to 5 pillars, each with a written note of what would prove it right and what would prove it wrong, both things a filing could show (Opus; the code calls these `confirms_if` and `breaks_if`). Claims that filings can't test, such as valuation, are listed separately as untestable.
2. Approve. The analyst edits, approves or rejects each pillar. Nothing is monitored before this.
3. Fetch and split. Download each new filing from EDGAR and split it into sections (code).
4. Route. Decide which pillars the filing touches and which sections to read (Haiku).
5. Assess. Rate each touched pillar INTACT, WEAKENING, BROKEN, NO_NEW_EVIDENCE or UNCERTAIN with 1 to 3 quotes, searching earlier filings when a comparison figure is missing (Opus, up to 4 tool calls).
6. Verify. Check every quote against the filing text (code).
7. Update and alert. Apply the status rules, raise an alert card on a change, and send risky ratings to a review queue (code).
8. Review. The analyst reads the card and marks it agree or disagree.

### Knowledge, data, tools and external systems

- Knowledge: the analyst's thesis, the approved pillars, and the agent's own earlier ratings for each pillar. The agent is told not to use anything it knows about the company beyond the documents it is given.
- Data: the company's SEC filings (10-K annual reports, 10-Q quarterly reports and 8-K event reports, including the earnings release attached as exhibit 99.1), split into sections and stored in SQLite with their filing dates.
- Tools the assessor can call: `search_sections` (search the company's filings up to the filing date), `get_section` (read one section) and `get_prior_assessments` (its earlier ratings for this pillar). Code fills in the company and the date, so the model can't read another company's filings or a later filing.
- External systems: SEC EDGAR for filings, the Anthropic API for Claude Opus 5.5 and Haiku 5.5, and a Streamlit app for the analyst.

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
- Each `run_timeline` call stops once it has spent $2 on the API (`--budget` raises it). The cap is checked between filings, so one filing can take a run slightly over. All state lives in one SQLite file, and every row carries a `run_id`, so interrupted runs resume where they stopped.

### Why it is built this way

| Choice | Why |
|---|---|
| Three model steps, not one agent | Each step has one job and one output we can check. Routing runs on every filing (318 in the eval). Assessing runs only where a filing touches a pillar (223 times). |
| Opus to decompose and assess, Haiku to route | A wrong rating is the main risk, so judging gets the strongest model. Routing is high volume and easy: 318 calls cost $0.21 of the $21.33 run. |
| At most 4 tool calls per assessment | Tools let the assessor search the company's filings, open a section or look up its own earlier rating. The cap bounds cost and time. In v1, 169 of 223 assessments used no tool and 4 reached the cap. |
| Code checks quotes | A string match settles whether a quote is in the filing, and no status moves without one. It does not show that the quote supports the rating. |
| The agent may answer NO_NEW_EVIDENCE or UNCERTAIN | Many filings say nothing new about a pillar (74 of 223 verdicts). A forced rating would create alerts from nothing. |

Alternatives we considered are in `docs/spec.md`, section 4.1.

### Prompts

The prompts are in `thesis_monitor/prompts.py`. The choices that matter most:

- The assessor gets the filing date and is told to ignore anything it knows about later events, and to answer UNCERTAIN if it finds itself relying on outside knowledge.
- Each verdict is defined against the pillar's own written tests: INTACT means the filing shows what would prove the pillar right, BROKEN means it shows what would prove it wrong.
- Every verdict except NO_NEW_EVIDENCE needs 1 to 3 quotes copied character for character, and confidence is high only when a quote states the fact directly.
- The decompose prompt sticks to the author's own reasoning, invents no thresholds, and moves valuation, price targets and sentiment into untestable claims.
- The router prompt says missing a relevant pillar is worse than including an extra one. As a backstop, code adds back any pillar whose keywords appear at least 3 times in a section the router left out.

## Evaluation

```bash
python -m eval.run_eval --split test --run-name v1 --budget 30
```

The eval runs the agent and a keyword-alert baseline over the 5 test theses (BLMN is the dev thesis), each over the 12 months of filings after its date. Three Sonnet judges label every pillar-quarter of the test theses, and the majority vote is the label; no person labeled any row (see Deviations from the spec). The corpus is 335 filings and 1,678 sections across the six companies, of which 318 filings belong to the five test theses. Run v1 on Opus cost $21.33. The full report, with per-thesis numbers, examples, the failure log and a diagnosis, is in `reports/v1/results.md`.

| Metric (test split, run v1) | Agent | Keyword baseline |
|---|---|---|
| Agreement with AI-jury labels (kappa) | 72%, 58 of 80 (0.58) | 29%, 23 of 80 (0.01) |
| Agreement on running status (kappa) | 75% (0.61) | 29% (0.01) |
| Recall on BROKEN (strict / lenient) | 100% / 100% | 53% / 87% |
| BROKEN calls the jury agreed with | 15 of 24 | 8 of 49 |
| Quotes found word for word in the cited filing | 100% (432 of 432) | n/a |
| False alerts per position-quarter | 0.95 | 1.25 |
| Status changes per position-quarter | 1.35 | 1.50 |

Kappa is agreement corrected for chance (0 is chance, 1 is perfect); here it compares the agent with the jury, not two people. A position-quarter is one stock over one 3-month window (5 stocks × 4 quarters = 20). Strict recall counts only BROKEN; lenient also counts WEAKENING. A quote found in the filing shows the quote is real, not that it supports the rating.

Agreement on running status carries the last status through quarters with no new evidence; a monitor that never alerts would score 49% on it. Agreement is counted per pillar-quarter, so each thesis carries 16 rows. Filing counts matter only for the naive filing tracker (one alert per filing, 317 alerts in total), where NWSA's 244 daily buyback notices out of its 259 counted filings dominate. One more NWSA notice was filed on the last day of the window; the agent processed it and the tracker's count leaves it out.

The source theses are third-party write-ups and are not in the repo (`data/private/` is gitignored), so this table can only be reproduced with them.

### Examples: what worked and what didn't

Real cases from run v1. Each quote was found word for word in the filing named; the Fortrea one is shortened here. More, with filing numbers, are in `reports/v1/results.md`.

- Success. Etsy, second quarter after the thesis: the agent called BROKEN on "Consolidated GMS was $2.9 billion, down 2.1% year-over-year" from the earnings release, and the jury agreed. GMS is the value of goods sold on the marketplace.
- Failure, over-call. Fortrea, first quarter: the agent called BROKEN on a bare table row ("Selling, general and administrative expenses ... | 78.9 | 70.7 | 237.7 | 216.5"). The jury called WEAKENING. The row shows costs rising but gives no growth rate or margin, the pattern behind four of the nine over-calls.
- Failure, miss. GoDaddy, fourth quarter: the agent called INTACT because the company raised its revenue forecast ("representing year-over-year growth of 7% at the midpoint"). The jury called WEAKENING, because the raised forecast still falls short of the growth target the pillar sets.
- A worked example from public files only: `reports/demo/demo.md` runs our own Costco thesis through every step, from the proposed pillars to the three alert cards, with notes on each card.

### What went wrong and what we would change

The full diagnosis is in `reports/v1/results.md`. In short:

- The agent over-calls BROKEN. 9 of its 24 BROKEN calls were WEAKENING or INTACT for the jury, and over-calling is behind 11 of the 19 status changes the jury did not make. Four of the nine rest on a bare table row.
- It sometimes reads direction instead of distance: a forecast that improves but still falls short of the pillar's target gets INTACT.
- It re-rates repeated evidence, such as a 10-Q restating the earnings release, which costs a second call and can move a status twice.

What we would change first: make BROKEN require the comparison that the pillar's "what would prove it wrong" note asks for (a growth rate or margin, not a bare table row); tell the assessor that falling short of the target is WEAKENING; skip sections that repeat evidence already assessed; label at least one thesis by hand to measure the jury; and try Sonnet for assessment, since Opus is 99% of the cost.

## Impact, deployment and adoption

### Value against today's process

Today an analyst gets an alert for every filing (the naive tracker) or for every keyword mention (the baseline). Over a year on the 5 test positions, a plain filing feed sent 317 alerts, or 73 without NWSA's 244 daily buyback notices. The agent raised 59 alert cards: 34 status changes and 25 requests for a human look. Counted once per pillar per quarter, as the eval counts, the agent made 27 status changes and the keyword rule made 30. 8 of the agent's 27 matched the jury's labels, against 5 of the keyword rule's 30. The agent's 24 BROKEN calls included all 15 the jury made; the keyword rule made 49 and found 8. The agent doesn't replace reading the 10-K at earnings. It points the analyst to the filing and the sentence that bear on the thesis between reviews.

The alerts aren't clean yet. 19 of the agent's 27 status changes did not match the jury: in 15 the jury saw no change that quarter, and in 4 it changed to a different status. Most are over-called BROKENs (see the diagnosis in `reports/v1/results.md`). Fixing that comes before any rollout.

On Opus the agent cost $4.27 per position per year, about $130 a year for a 30-name book, and ran unattended. Model time averaged about 11 seconds per filing over all 318 filings, or about 50 seconds for each of the 70 filings where a pillar was assessed.

### What deployment needs

- A daily EDGAR poll in place of the historical replay. Each new filing goes through the same `process_filing` path the replay uses.
- A scheduler and a shared database. SQLite works for one analyst; a team needs Postgres and logins.
- An Anthropic API key and a declared SEC User-Agent. The EDGAR client already stays under the SEC rate limit and caches downloads.
- Thesis privacy. Theses are the fund's own research, so they stay on fund infrastructure, and API use needs data-retention terms that fit the fund's compliance rules.
- Cost control and an audit trail, which exist already: a USD cap per run, the `llm_calls` table logging every model call, and every verdict and quote stored with the filing it came from.

### Adoption and change management

- The analyst keeps the decision. Nothing is monitored until the analyst approves the pillars, and every alert asks the analyst to agree or disagree.
- Start in shadow mode: one or two analysts, about ten positions, one quarter, alongside the existing quarterly thesis review. Compare what the agent flagged with what the review found.
- Measure adoption with the agree rate on alerts, alerts per position per week, and how much earlier than the review a break was flagged. Expand only when the agree rate clears a bar the team sets in advance.
- Feed every disagreement back into the prompts and the failure log. These are the human labels the eval lacks today.

### Risks

- Over-trust. An analyst may stop reading filings the agent leaves at INTACT, but the agent misses evidence the router doesn't send it, and with AI-jury labels its error rate against a human analyst is unknown.
- Alert fatigue. At the current false-alert rate, analysts may learn to ignore cards before the over-calling is fixed.
- Model drift. A model update can change verdicts, so pin model versions and rerun the eval before switching.
- Flattering history. The models may know how these stocks did, so a historical replay can make the agent look better than it would on live filings.

## Limitations

- Small evaluation set (5 test theses), labeled by an AI jury with no human check (see Deviations from the spec).
- Two failure categories had no human review: no sample of assessments was checked for the wrong criterion, and the 21 hindsight flags were sorted by an AI assistant only.
- All 20 test pillars were approved as drafted, so the decompose step was not tested on its own.
- The agent's models and the jury's model may know how these stocks did after the thesis dates. Point-in-time retrieval, the jury's name masking and the quote gate reduce this but can't rule it out.
- Sections are split with heading patterns. Unusual filings fall back to fixed-size chunks.
- Filings only: no transcripts, news or prices. Pillars about valuation or sentiment are listed as untestable.
- No yearly renewal yet. A thesis is monitored until it is replaced, and there is no step at the 12-month mark to keep, rewrite or retire each pillar with the year's history attached. Adding one needs versioned pillars and a renewal date for each thesis.
- Not investment advice. The analyst makes every decision.

## Running it

### Setup

Requires Python 3.13.

```bash
git clone https://github.com/LouisNeubauer/thesis-monitor.git && cd thesis-monitor
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # set ANTHROPIC_API_KEY and SEC_USER_AGENT
```

The SEC asks for a User-Agent with a name and contact email, for example `SEC_USER_AGENT="ThesisMonitor MIT-Sloan you@example.edu"`. The client stays under 5 requests per second and caches every download under `data/cache/`.

Models default to `claude-opus-5-5` for decompose and assess and `claude-haiku-5-5` for routing. Override them with `MODEL_STRONG` and `MODEL_FAST` in `.env`.

### Try it from a fresh clone (public files only)

```bash
# Runs our Costco demo thesis end to end: downloads a year of filings, proposes
# pillars, replays every filing and writes reports/demo/demo.md. About $4 on Opus.
python -m scripts.run_demo --budget 5

# Replay the same position again from the command line (resumes, so it costs nothing)
python -m thesis_monitor.monitor --thesis demo_cost_2023 --until 2024-03-15 --run-id demo-cost

# Add your own position, approve pillars and see alerts in the app
streamlit run app/streamlit_app.py
```

To spend cents instead of dollars, set `MODEL_STRONG=claude-haiku-5-5` in `.env` first. To spend nothing, read the committed `reports/demo/demo.md`. Rerunning `run_demo` overwrites that file.

`docs/demo/keystone.html` is a clickable interface built from our runs (the Costco demo and the five eval theses). Open it in any browser; no install. Rebuild it with `python -m scripts.build_demo_html`, which needs our private eval data.

The app has four pages: add a position, approve pillars, positions (status cards and timeline), and alerts (with agree/disagree feedback). `docs/examples/demo_thesis.md` is a Costco thesis we wrote for testing.

### How the evaluation was run (needs the private theses)

These steps need `data/private/eval/`, which is not in the repo because the theses are third-party write-ups. They are listed to show how the numbers were produced.

```bash
python scripts/ingest.py --ticker GDDY --start 2023-10-17 --end 2024-10-17   # once per thesis
python -m scripts.decompose_all        # propose pillars for every thesis in theses.jsonl
# approve the pillars, then save them with baseline keywords as pillars_frozen.jsonl
python -m scripts.label_jury && python -m scripts.label_jury --merge --jury-only   # AI-jury labels, about $4
python -m eval.run_eval --split test --run-name v1 --budget 30   # about $21; overwrites reports/v1/
```

The file formats (`theses.jsonl`, `pillars_frozen.jsonl`, `labels_final.csv`) are in `docs/spec.md`, section 7, "Dataset format". With your own theses you get your own numbers; the results table above can only be reproduced with ours.

### Tests

```bash
pytest                                  # data layer and eval maths, offline
python -m scripts.check_monitor         # agent layer, offline; also check_decompose, check_route,
                                        # check_tools, check_assess, check_state, check_app
python -m scripts.smoke_monitor         # real Haiku calls on two made-up filings (under a cent)
```

Everything above runs from a fresh clone. `check_jury` and `check_run_eval` also make no API calls, but they need our private eval data in `data/private/` and the ingested filings, so they only run on our machines. The `smoke_*` scripts make real calls and default to Haiku.

## Deviations from the spec

- Structured output. `claude-opus-5-5` rejects forced `tool_choice` and the `temperature` parameter. Decompose and route use structured outputs (`messages.parse` with a pydantic model). The assessor's tool loop runs with `tool_choice` auto, and code enforces the 4-call budget and the final submit.
- Plural keywords. Keyword matching is whole-token, so "repurchase" doesn't match "repurchases". The decompose prompt asks for both forms.
- Section ranking in `retrieval.search_sections`. The spec ranks by query-term counts with title hits counted twice. The code keeps the double title weight but sorts by coverage (how many distinct query terms appear), then density (weighted hits divided by the square root of the section's length), then filing date. On Apple's 10-K/10-Q set, raw counts ranked the 10,987-word financial statements first for "share repurchase program" and left the ~280-word repurchase section out of the top three. Coverage and density put the repurchase sections first.
- Parser fallback in `parser.split_sections`. The spec falls back to fixed-size chunks when a 10-K or 10-Q yields fewer than 3 sections. Two more cases now trigger it: every heading match is a row from the table of contents, or one section holds 90% or more of the words while over half the sections are under 25 words. Costco writes body headings as `Item 7-Management's Discussion`, with a dash, so the heading pattern (now accepting `.`, `-` and `:`) once matched only the contents table. That gave 21 stub sections plus one of 31,637 words, still reported as `ok`. A fallback is escalated for review, so an honest fallback beats a wrong split. The most concentrated genuine 10-Q in the corpus holds 76% of its words in one section, well under the threshold.
- Baseline keywords. The spec has two team members write `baseline_keywords` by hand. Claude drafted them from the proposed pillars, and Nicolas approved them as drafted, with the pillars, before both were frozen. The drafts were checked against the eval filings for vocabulary only. Terms that never appear were dropped (GoDaddy reports "normalized EBITDA" and never writes "Adjusted EBITDA" or "Rule of 40"), and no two keywords for a pillar overlap, so one mention is never counted twice. Keywords were not tuned on baseline verdicts, because that would fit the baseline to the test filings.
- Labels from an AI jury, with no human labels. The spec has two team members label all 96 pillar-quarters by hand. There wasn't time, so `scripts/label_jury.py` has three `claude-sonnet-5-5` judges (a short seller, a portfolio manager and a forensic accountant) label the 80 test rows. Each judge sees the pillar and up to about 3,000 words of excerpts from that quarter's filings only, with company, brand and people names masked, and none of the agent's verdicts. The pillars and the keywords that pick the excerpts do come from the agent's decompose step, so the jury and the agent see similar evidence. Sonnet is used because the agent runs on Opus and Haiku. The label is the 2-of-3 or 3-of-3 vote, and every row had at least two judges agreeing. No human checked these labels, so the results measure how often the agent agrees with this jury, not with a human analyst. The three judges are one model with different prompts, so their mistakes are likely to overlap. Masking hides names but not every clue (brands like theScore BET stay), and excerpts are picked by keyword, so evidence that doesn't use those words can be missed. Details in `docs/jury_spec.md`.

## Contributing

Work on a branch and open a pull request; nobody pushes to `main`. Never commit `.env`, `data/` or `*.db` files. `CLAUDE.md` has the team's working rules, and `docs/spec.md` is the build plan as written on Dec 4. Where it differs from the README or this document, those are right.
