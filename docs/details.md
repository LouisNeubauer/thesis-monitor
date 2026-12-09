# Keystone: full write-up

The long version of the README, with the design, prompts, evaluation details, deployment plan, deviations from the spec and every run and test command.

Keystone reads every new SEC filing, compares it against the pillars of an investment thesis, cites the exact section and sentence, and lets the analyst make the call. It re-checks its own weak ratings first, so the analyst starts from a finished rating with its evidence.

Keystone started under the working name Thesis Monitor, and the code still uses it: the repo is `thesis-monitor` and the Python package is `thesis_monitor`.

An analyst pastes a thesis. The agent splits it into 3 to 5 beliefs that a filing can check, called pillars, and the analyst approves or edits them. Then, for each new SEC filing, the agent decides which pillars the filing touches, reads the relevant sections, and rates each pillar ON_TRACK, TO_REVIEW or INVALIDATED. Every rating cites exact quotes from the filing. Weak ratings are re-checked by the agent before they count. The analyst clicks through the critical updates (the status changes), agrees or disagrees, adds a few words and logs any decision. Every entry is kept in one format, so the fund's view of each thesis stays in one place.

Course project, MIT 15.071 The AI Edge, Fall 2026. Built on public data only (SEC EDGAR).

## Result in short

We replayed a year of real filings for 5 companies and checked each company's 4 pillars at the end of each quarter: 80 checks. We had no human expert judges, so the answer key comes from three AI judges (Claude Sonnet prompted as a short seller, a portfolio manager and a forensic accountant). Keystone gave the same answer as the judges on 58 of the 80 checks. It flagged 24 checks as invalidated and the judges flagged 15, all of them among Keystone's 24, so Keystone missed none and raised 9 extra flags. This is one AI judging another, in a single run. The numbers show agreement with those judges and say nothing about accuracy against real analysts. This run came before the self-check was added, and the self-check has not been evaluated yet. Full report: `reports/v1/results.md`. Worked example: `reports/demo/demo.md`.

## The problem

Assessing what each new filing means for the thesis is manual. For every filing the analyst finds the relevant passages, sets them against earlier filings, the model and past notes, and judges what they mean for each pillar of the thesis. A buy-side analyst covers 20 to 40 names (FieldSignal 2026), and in earnings season several of them report on the same day, when attention runs thinnest (Hirshleifer, Lim and Teoh 2009).

The filings are long and growing: the median 10-K doubled to about 50,000 words between 1996 and 2013 (Dyer, Lang and Stice-Lawrence 2017). The qualitative read matters most. Changes in the wording of 10-Ks and 10-Qs, above all in the risk factors, predict future earnings and even bankruptcies, yet markets are slow to absorb them (Cohen, Malloy and Nguyen 2020). These studies measure market prices, not individual analysts, so we do not claim that analysts miss these changes. They show that the filing-to-filing read is the hardest and most valuable part of the work.

What the analyst concludes then ends up in Word notes, emails, model comments or a research management platform, depending on the analyst and the day. Keystone drafts the assessment from the filing itself, against the analyst's own pillars, and records every entry in one format. The full pitch, with sources, is in the team's decisions file.

## What the agent does

### The tasks

1. Decompose. Turn the analyst's thesis into 3 to 5 pillars, each with a written note of what would prove it right and what would prove it wrong, both things a filing could show (Opus; the code calls these `confirms_if` and `breaks_if`). Claims that filings can't test, such as valuation, are listed separately as untestable.
2. Approve. The analyst edits, approves or rejects each pillar. Nothing is monitored before this.
3. Fetch and split. Download each new filing from EDGAR and split it into sections (code).
4. Route. Decide which pillars the filing touches and which sections to read (Haiku).
5. Assess. Rate each touched pillar ON_TRACK, TO_REVIEW, INVALIDATED, NO_NEW_EVIDENCE or UNCERTAIN with 1 to 3 quotes, searching earlier filings when a comparison figure is missing (Opus, up to 4 tool calls).
6. Verify. Check every quote against the filing text (code).
7. Self-check. When a rating is weak (see How it works), re-read the cited sections and keep or correct it before it is applied (Opus, one call).
8. Update and alert. Apply the status rules and raise an alert card when a status changes (code).
9. Review. The analyst reads the card, agrees or disagrees, adds a comment and logs any decision (add, hold, trim, sell). The PM can comment and reply, and each comment is tagged by role.
10. Learn. When the analyst has ruled on earlier cards for a pillar, the assess prompt includes those rulings and comments, so the next assessment is calibrated to how this analyst reads the pillar. This is retrieval of past decisions, not fine-tuning.

### Knowledge, data, tools and external systems

- Knowledge: the analyst's thesis, the approved pillars, the agent's own earlier ratings for each pillar, and the analyst's past rulings on its cards for that pillar. The agent is told not to use anything it knows about the company beyond the documents it is given.
- Data: the company's SEC filings (10-K annual reports, 10-Q quarterly reports and 8-K event reports, including the earnings release attached as exhibit 99.1), split into sections and stored in SQLite with their filing dates.
- Tools the assessor can call: `search_sections` (search the company's filings up to the filing date), `get_section` (read one section) and `get_prior_assessments` (its earlier ratings for this pillar). Code fills in the company and the date, so the model can't read another company's filings or a later filing.
- External systems: SEC EDGAR for filings, the Anthropic API for Claude Opus 5.5 and Haiku 5.5, and a Streamlit app for the analyst.

## How it works

```text
EDGAR -> edgar_client / filings -> parser (sections) -> SQLite
thesis -> decompose (strong LLM) -> analyst approval -> SQLite
monitor, per filing in date order (as_of = filing date):
    route (fast LLM) -> assess (strong LLM, tool loop, max 4 tool calls)
    -> verify quotes (code) -> self-check weak ratings (strong LLM, one call)
    -> state: status, alert (code)
Streamlit app and eval harness read SQLite.
```

- Models read and judge: decompose, route, assess and self-check. Code fetches, parses, verifies quotes, tracks state and decides alerts.
- Every filing read goes through `retrieval.py` with an `as_of` date. The assessor's tools get `cik` and `as_of` from code, so the model can't open a filing from after the one it is assessing. Two filings on the same day are ordered by accession number.
- A status only moves on a quote that was found word for word (or after whitespace and punctuation normalization) in the filing being assessed. An unverified quote triggers a self-check instead.
- INVALIDATED never flips straight back to ON_TRACK unless the assessor is highly confident; otherwise it steps down to TO_REVIEW.
- The agent re-checks a rating before applying it when the verdict is INVALIDATED, a status changes on low confidence, a pillar is UNCERTAIN twice in a row, a quote fails verification or is under 15 characters, or a 10-K/10-Q had to be parsed in chunks. The self-check (`selfcheck.py`) is one Opus call that sees the cited sections, the verdict, the quotes and the reasons it was flagged, and returns the rating to apply. It also sees any earlier section the verdict quoted and the prior assessments. A changed rating that is itself weak is held as UNCERTAIN, so two disagreeing weak answers move nothing. The outcome and the assessor's first answer are stored in the assessment's tool trace, and the outcome is shown on the alert card.
- Each `run_timeline` call stops once it has spent $2 on the API (`--budget` raises it). The cap is checked between filings, so one filing can take a run slightly over. All state lives in one SQLite file, and every row carries a `run_id`, so interrupted runs resume where they stopped.
- Keystone learns from the analyst. Agree, disagree, comments and logged decisions are stored, and the analyst's past rulings on a pillar go into the next assessment of that pillar. This is retrieval of past decisions, not fine-tuning.
- Beyond the pillars, each 10-K and 10-Q is compared with the latest earlier one, and the risk-factor passages that were added, removed or reworded are listed. This is plain text comparison, with no model call. An optional step (`NOTABLE_ITEMS=1`) also lists other notable items in a filing that touch no pillar, such as a new CEO or a lawsuit, each with a verified quote. It is off by default; we ran it once, on the six demo positions, to fill the demo page.

### Why it is built this way

| Choice | Why |
|---|---|
| Separate model steps, not one open-ended agent | Each step has one job and one output we can check. Routing runs on every filing (318 in the eval). Assessing runs only where a filing touches a pillar (223 times). |
| Opus to decompose, assess and self-check, Haiku to route | A wrong rating is the main risk, so judging gets the strongest model. Routing is high volume and easy: 318 calls cost $0.21 of the $21.33 run. |
| At most 4 tool calls per assessment | Tools let the assessor search the company's filings, open a section or look up its own earlier rating. The cap bounds cost and time. In v1, 169 of 223 assessments used no tool and 4 reached the cap. |
| Code checks quotes | A string match settles whether a quote is in the filing, and no status moves without one. It does not show that the quote supports the rating. |
| The agent may answer NO_NEW_EVIDENCE or UNCERTAIN | Many filings say nothing new about a pillar (74 of 223 verdicts). A forced rating would create alerts from nothing. |

Alternatives we considered are in `docs/spec.md`, section 4.1.

### Prompts

The prompts are in `thesis_monitor/prompts.py`. The choices that matter most:

- The assessor gets the filing date and is told to ignore anything it knows about later events, and to answer UNCERTAIN if it finds itself relying on outside knowledge.
- Each verdict is defined against the pillar's own written tests: ON_TRACK means the filing shows what would prove the pillar right, INVALIDATED means it shows what would prove it wrong.
- Every verdict except NO_NEW_EVIDENCE needs 1 to 3 quotes copied character for character, and confidence is high only when a quote states the fact directly.
- The decompose prompt sticks to the author's own reasoning, invents no thresholds, and moves valuation, price targets and sentiment into untestable claims.
- The router prompt says missing a relevant pillar is worse than including an extra one. As a backstop, code adds back any pillar whose keywords appear at least 3 times in a section the router left out.

## Evaluation

```bash
python -m eval.run_eval --split test --run-name v1 --budget 30
```

### What was tested

The evaluation replays the 5 test theses (BLMN was a sixth, used only while building), each over the 12 months of filings after the thesis date, one filing at a time in date order, as if live. Each thesis has 4 pillars, and each pillar is checked at the end of each of the 4 quarters: 5 × 4 × 4 = 80 checks. A check asks: given that quarter's filings, is the pillar on track, to review or invalidated? The corpus is 335 filings and 1,678 sections across the six companies, of which 318 filings belong to the five test theses. Run v1 on Opus cost $21.33. It came before the self-check was added, so in v1 the 25 weak ratings went to the analyst as review cards; the self-check has not been evaluated yet.

### Two different AIs: Keystone and the judges

Two separate AIs appear in the evaluation. Keystone, the agent described above, is the system being tested. The judges are a separate AI used only to write the answer key; they are not part of Keystone. We used them because we had no human expert judges: no public dataset labels filings against an investment thesis, and we had no time to interview analysts. The three judge personas stand in for the different ways professionals read a filing.

| | Keystone (being tested) | The judges (write the answer key) |
|---|---|---|
| AI model | Claude Opus 5.5 rates the pillars; Claude Haiku 5.5 picks the sections to read | Claude Sonnet 5.5, three copies prompted as a short seller, a portfolio manager and a forensic accountant |
| What it reads | Each filing as it arrives, and it can search earlier filings | About 3,000 words of excerpts from one quarter's filings, with company names hidden |
| Sees the other's answers? | No | No, never sees Keystone's ratings |
| Its answer for one check | Its rating at the end of the quarter | The majority vote of the three judges |

The three personas:

- Short seller: skeptical; looks hard for signs that the pillar is failing, but only calls it failing when the excerpts show it.
- Portfolio manager who owns the stock: asks whether each pillar still holds after this quarter.
- Forensic accountant: reads the reported numbers closely (definitions, one-off items, non-GAAP adjustments) and checks whether the figures really show what is claimed.

The judges said on track 39 times, to review 24 times, invalidated 15 times and no news 2 times, and at least 2 of the 3 agreed on every check. These 80 answers are the answer key: every figure below counts how often Keystone agreed with the judges. No person checked their votes. A different model and hidden company names keep the judges apart from Keystone, but not fully: both are Claude models and may make the same mistakes, and the pillars and keywords that picked the judges' excerpts came from Keystone's decompose step. How the judges work is in "Deviations from the spec" below and in `docs/jury_spec.md`.

### Results

![Bar chart: number of checks the AI judges and Keystone gave each status](img/results_by_status.svg)

The chart counts how many of the 80 checks each side gave each status. Each side left 2 checks without a status: the judges found no new evidence, and Keystone answered uncertain. It is drawn from `reports/v1/metrics.json` by `python -m scripts.make_results_chart`.

| Measure (run v1) | Keystone |
|---|---|
| Checks where Keystone gave the judges' answer | 58 of 80 |
| Kappa: agreement beyond luck (0 = chance, 1 = perfect) | 0.58 |
| Same count, keeping each pillar's last rating through quiet quarters | 60 of 80 (kappa 0.61) |
| Checks the judges called invalidated | 15 |
| ...of which Keystone also said invalidated | 15 |
| Checks Keystone called invalidated | 24 |
| ...of which the judges did not (extra flags) | 9 |
| Quotes found word for word in the filing they cite | 432 of 432 |
| Rating changes per company per quarter (5 companies × 4 quarters = 20) | 1.35 (27 in total) |
| ...of which the judges made no such change | 0.95 (19) |

How to read it:

- A match means Keystone and the judges gave the same answer for a check. That happened on 58 of the 80 checks. It is agreement between two AIs in one run. It could vary a lot between runs, and it is no evidence of accuracy against real analysts.
- Kappa removes the agreement two raters would reach by luck, given how often each answer appears. Here it compares Keystone with the judges, not two people. 0.58 is usually read as moderate agreement.
- The third row handles quarters where a rater has nothing new to say (no news or uncertain): instead of counting that as an answer, it keeps the pillar's last rating. On that count Keystone matches the judges on 60 of the 80 checks.
- Keystone flagged 24 checks as invalidated and the judges 15. All 15 are among Keystone's 24, so Keystone missed none of them and raised 9 extra flags. The judges rated those 9 as to review (7) or on track (2).
- Extra flags are Keystone's main weakness. 19 of its 27 rating changes were changes the judges did not make.
- A quote found in the filing shows the evidence is real. It does not show that the quote supports the rating.
- Keystone read all 318 filings of the five test theses and raised 59 alert cards. News Corp's daily share-buyback notices dominate the filing count: News Corp filed 260 filings in the window, 245 of them buyback notices.

The source theses are third-party write-ups and are not in the repo (`data/private/` is gitignored), so these results can only be reproduced with them. The full report, with per-thesis numbers, examples, the failure log and a diagnosis, is in `reports/v1/results.md`.

### Examples: what worked and what didn't

Three real cases from run v1. The input is a pillar and a filing. The output is Keystone's status and the sentence it quoted. A disagreement here means the AI judges gave a different status; no human analyst reviewed these cases.

- Match, Etsy. The pillar says Etsy's sales re-accelerate, and that it is proved wrong if GMS (the value of goods sold on the marketplace) declines year over year. In the earnings release filed on 31 July 2024, Keystone rated the pillar invalidated and quoted "Consolidated GMS was $2.9 billion, down 2.1% year-over-year and down 1.9% on a currency-neutral basis." The judges also said invalidated.
- Extra flag, Fortrea. The pillar says management's cost program drives the margin improvement, and that it is proved wrong if SG&A (overhead) or direct costs rise as a share of revenue. In the earnings release filed on 13 November 2023, the first after the spin-off, Keystone rated the pillar invalidated and quoted a table row: "Selling, general and administrative expenses, exclusive of depreciation and amortization | 78.9 | 70.7 | 237.7 | 216.5". The judges said to review. The row shows overhead rising from $70.7 million to $78.9 million but states no share of revenue; Keystone worked the share out itself (about 9.3% to 10.2%). Four of the 9 extra flags rest on a bare table row like this one.
- Miss, GoDaddy. The pillar says revenue growth re-accelerates toward the company's 10% target, and that it is proved wrong if growth stays well below 10%. In the earnings release filed on 1 August 2024, Keystone moved the pillar from to review back to on track and quoted "GoDaddy raised its revenue expectations to a range of $4.525 billion to $4.565 billion, representing year-over-year growth of 7% at the midpoint." The judges said to review, because 7% is higher than before but still short of 10%. Keystone judged the direction of the change and ignored the distance to the target.
- A worked example from public files only: `reports/demo/demo.md` runs our own Costco thesis through every step, from the proposed pillars to the three alert cards, with notes on each card.

### What went wrong and what we would change

The full diagnosis is in `reports/v1/results.md`. In short:

- The agent over-calls INVALIDATED. 9 of its 24 INVALIDATED calls were TO_REVIEW or ON_TRACK for the judges, and over-calling is behind 11 of the 19 status changes the judges did not make. Four of the nine rest on a bare table row.
- It sometimes reads direction instead of distance: a forecast that improves but still falls short of the pillar's target gets ON_TRACK.
- It re-rates repeated evidence, such as a 10-Q restating the earnings release, which costs a second call and can move a status twice.

What we would change first: make INVALIDATED require the comparison that the pillar's "what would prove it wrong" note asks for (a growth rate or margin, not a bare table row); tell the assessor that falling short of the target is TO_REVIEW; skip sections that repeat evidence already assessed; label at least one thesis by hand to measure the judges; rerun the eval to measure the self-check (about $24); and try Sonnet for assessment, since Opus is 99% of the cost. The self-check prompt already applies the first rule: a decline alone, or a table row with no growth rate, margin or share, is at most to review. This is untested, and it may wrongly downgrade correct "invalidated" calls on pillars whose "prove it wrong" test is itself a decline, for example a renewal rate falling below the prior quarter's.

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

The other two entry types are `comment` (who wrote it and the text) and `missed_finding` (the status the analyst chose, the quote and the comment). A full sample is in [`docs/examples/feedback_log.example.json`](examples/feedback_log.example.json). We typed its entries into the demo ourselves to show the format: the filings and quotes are real, and the opinions do not come from a real analyst. The Streamlit app stores agree, disagree and comments in its database (`alerts.analyst_feedback` and the `alert_notes` table). Missed findings and the JSON download exist only in the demo.

How the log would improve Keystone, in three steps. Only the first is built.

1. Built: recall. Before Keystone assesses a pillar, the app adds the analyst's three most recent rulings on that pillar, with their comments, to the prompt. Keystone is told to use them to calibrate how this analyst reads the pillar, and it still needs a quote from the filing for every rating. No model is retrained.
2. Not built: measurement. Each ruling is a human label on one check, which the evaluation lacks today. The agree rate (the share of cards the analyst agreed with) would replace agreement with the AI judges.
3. Not built: training. A disagreement, with the corrected status and the reason, shows where Keystone draws the line between to review and invalidated differently from the analyst. A missed finding shows a passage Keystone should have picked up. With enough of them, a firm could rewrite the prompts, add worked examples to them, or fine-tune a model on its own log.

This is where a moat (an advantage a competitor cannot easily copy) could come from, and it is a hypothesis we have not tested. A generalist model reads a filing the same way for every fund. What differs between funds is judgment: which pillars a firm holds, where it draws the line, and what it treats as noise. Today that judgment sits in analysts' heads and leaves the firm when they do. The log records it, and a Keystone tuned on that log would fit that firm's coverage and reasoning. If the tuning works, the advantage would rest on three properties of the log:

- It is private. A competitor can copy the software, but only the firm's own analysts produced its log.
- It grows with use. Every ruling adds one more example of how the firm reads a filing. The pilot's agree rate would show whether more examples make the next card more accurate for that firm.
- Switching is costly. A firm that moves to another tool starts again from a generalist model that has seen none of its rulings.

An illustration, which did not occur in run v1: Keystone flags a CEO departure as invalidating a pillar that depends on the CEO, and the analyst disagrees because the successor is stronger. That reason, recorded once, is what the next assessment of the pillar would see.

## Impact, deployment and adoption

### How it makes the analyst's job easier

- The first pass is done before the analyst opens the filing. Keystone has found the passages that bear on each pillar and drafted what they mean, so the analyst starts from a rating with its evidence.
- Less to read. Run v1 read 318 filings and sent 59 alert cards in the year, about one a month per company. 25 of the 59 asked the analyst to double-check a weak rating; the current version does that check itself.
- The write-up and the logging are done. The analyst agrees, disagrees or adds a line, and the entry is recorded under the position.
- The hardest comparison is supported. The assessor can search earlier filings and its own earlier ratings, though in run v1, 169 of 223 assessments used no tool.
- Every finding carries its proof. All 432 quotes in run v1 were found word for word in the filing they cite.
- History is traceable. A year later anyone can see which filing moved which pillar, what the analyst thought and what the fund decided.

Time saved has not been measured, so we call it an expected benefit. Keystone does not replace the analyst's own reading of the filing where the analyst wants it.

The drafts aren't clean yet. 19 of the agent's 27 status changes did not match the judges: in 15 the judges saw no change that quarter, and in 4 it changed to a different status. Most are over-called INVALIDATED ratings (see the diagnosis in `reports/v1/results.md`). Fixing that comes before any rollout.

On Opus the agent cost $4.27 per position per year, about $130 a year for a 30-name book, and ran unattended. The self-check would add about $0.55 per position per year (39 extra calls on the v1 data, about $0.07 each). Model time averaged about 11 seconds per filing over all 318 filings, or about 50 seconds for each of the 70 filings where a pillar was assessed.

### What deployment needs

- A daily EDGAR poll in place of the historical replay. Each new filing goes through the same `process_filing` path the replay uses.
- A scheduler and a shared database. SQLite works for one analyst; a team needs Postgres, logins and user permissions.
- A link to the fund's research management platform. Every entry, comment and decision would reach it automatically through its API, mapped onto its objects (company, note, tag) and its data permissions. We describe this but did not build it.
- An Anthropic API key and a declared SEC User-Agent. The EDGAR client already stays under the SEC rate limit and caches downloads.
- Thesis privacy. Theses are the fund's own research, so they stay on fund infrastructure, and API use needs data-retention terms that fit the fund's compliance rules.
- A place in the app for the cases that produce no card (see Limitations): ratings the self-check held or downgraded, and reports that could not be read.
- Cost control and an audit trail, which exist already: a USD cap per run, the `llm_calls` table logging every model call, and every verdict and quote stored with the filing it came from.

### Adoption and change management

- The analyst keeps the decision. Nothing is monitored until the analyst approves the pillars, and every alert asks the analyst to agree or disagree.
- Start in shadow mode: one or two analysts at a target firm, each tracking about ten positions, for one quarter, alongside the existing quarterly thesis review. Compare what the agent flagged with what the review found.
- Measure adoption with the agree rate on alerts, alerts per position per week, and how much earlier than the review an invalidation was flagged. Expand only when the agree rate clears a bar the team sets in advance.
- Every agree, disagree and comment is stored. The agree rate measures how often the analyst accepts Keystone's rating, disagreements show where the prompts need sharpening, and past rulings already flow into the assess prompt. These are also the human labels the eval lacks today, and they would replace the AI judges. The section "Analyst feedback loop" above describes the log and how it would be used to retrain Keystone.

### Risks

- Over-trust. An analyst may stop reading filings the agent leaves at ON_TRACK, but the agent misses evidence the router doesn't send it, and with an answer key from AI judges, its error rate against a human analyst is unknown.
- Alert fatigue. At the current false-alert rate, analysts may learn to ignore cards before the over-calling is fixed.
- Model drift. A model update can change verdicts, so pin model versions and rerun the eval before switching.
- Flattering history. The models may know how these stocks did, so a historical replay can make the agent look better than it would on live filings.

## Limitations

- Small evaluation set (5 test theses), graded against AI judges with no human check (see Deviations from the spec). It is one AI judging another, in a single run, and there is no human ground truth.
- The models are generalists. Claude Opus, Sonnet and Haiku were not fine-tuned on equity research or on any fund's past decisions. The only adaptation today is that the analyst's recent rulings are added to the assess prompt.
- Two failure categories had no human review: no sample of assessments was checked for the wrong criterion, and the 21 hindsight flags were sorted by an AI assistant only.
- All 20 test pillars were approved as drafted, so the decompose step was not tested on its own.
- The self-check has not been evaluated, and it is Opus checking Opus, so it can repeat the assessor's mistakes.
- Two cases now produce no card. When the self-check downgrades a rating or holds it as uncertain, the rating stays where it was and the reason is only in the assessment's trace. When a 10-K or 10-Q cannot be split into sections, every pillar keeps its rating without the report being read; the run prints a warning and logs the failure, but the app does not show either.
- The agent's models and the judges' model may know how these stocks did after the thesis dates. Point-in-time retrieval, the judges' name masking and the quote gate reduce this but can't rule it out.
- Sections are split with heading patterns. Unusual filings fall back to fixed-size chunks.
- Filings only: no transcripts, news or prices. Pillars about valuation or sentiment are listed as untestable. Earnings call transcripts would be the first new source.
- Companies may draft filings so that AI tools miss or play down bad news (Bloomberg Law 2026). Analysts should still read key filings themselves, and Keystone learns from their feedback and from findings they add that it missed.
- Other notable items that touch no pillar (a new lawsuit, a management change) are off by default in the monitor. We ran them once on the six demo positions with `scripts/backfill_notable.py` (Haiku, $0.28, 191 items kept). Most are worth knowing, such as a CEO succession, a CFO retirement, a material weakness in internal controls or a new buyback program. A few are routine figures, the quote check covers the quote but not the headline (one Costco headline gives a $7.1 billion dividend figure while its quote is only the table label "Cash dividend declared and other"), and an issue that stays open, such as a material weakness, is listed again in each filing that mentions it. The risk-factor comparison is plain text: it shows which sentences were added, removed or reworded, not whether a change matters. About a quarter of its reworded pairs are tiny edits, such as an added comma, and a 10-K is only compared when a full-length earlier risk-factor section is stored.
- No yearly renewal yet. A thesis is monitored until it is replaced, and there is no step at the 12-month mark to keep, rewrite or retire each pillar with the year's history attached. Adding one needs versioned pillars and a renewal date for each thesis.
- Not investment advice. The analyst makes every decision.

## Next steps

1. Run a pilot with one or two analysts at a target firm, each tracking about 10 positions, alongside their usual thesis review.
2. Measure two things in the pilot. The agree rate is the share of alert cards the analyst agrees with. The lead time is how much earlier Keystone flags a change than the analyst's own review would have.
3. Use the feedback log from the pilot to retrain Keystone: first the prompts and their worked examples, then a model fine-tuned on the firm's rulings.
4. Replace the AI judges with human analyst judges. The pilot's rulings become the answer key, starting with at least one thesis labeled by hand.

The smaller open items, such as the over-called invalidated ratings and the untested self-check, are in [`docs/open-questions.md`](open-questions.md).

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

Models default to `claude-opus-5-5` for decompose and assess and `claude-haiku-5-5` for routing. Override them with `MODEL_STRONG` and `MODEL_FAST` in `.env`. `DB_PATH` moves the database file. The app and the command line share run id `app`, so either one resumes the other.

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

`docs/demo/keystone.html` is a clickable interface built from our runs (the Costco demo and the five eval theses). GitHub shows the file's source, so download it and open it in any browser; no install. It has two tabs, Inbox and Positions, and a 7-step tutorial, and it labels the statuses On track, To review and Invalidated. The inbox lists the rating changes from those runs; the review requests from before the self-check are left out. In it the analyst can agree or disagree with each card (a disagreement asks for the corrected status), comment, switch to the PM view to reply, hide or show the filings that changed nothing, open each filing on SEC EDGAR and flag a missed finding (the quote, where it is, a status and a comment). Either ruling can carry a one-line reason. All of this is kept in the browser, and the "Feedback log" button downloads it as one JSON file (format and sample: "Analyst feedback loop" above, and `docs/examples/feedback_log.example.json`). An "Ask Keystone" bubble answers questions about the book from the replayed data, with sources and buttons that open the right card; it uses simple rules, not a model call. Each quote has a source preview, a window with the filing text around the quote and the quote highlighted, built by `thesis_monitor/preview.py` when the page is rebuilt from the database. Each position page also lists what changed in the risk factors of every 10-K and 10-Q against the latest earlier 10-K or 10-Q, compared sentence by sentence (`thesis_monitor/compare.py`, a plain text comparison with no model call), and the other notable items in each filing, filled in by `scripts/backfill_notable.py` under their own run (`notable-v1`) so the eval runs stay unchanged. The page is generated: `python -m scripts.build_demo_html` fills `docs/demo/keystone.template.html` with data from the database, so edit the template and rebuild, never the page itself. The rebuild needs our private eval data.

<img src="img/demo_inbox.png" width="720" alt="The demo page's Inbox tab: a list of pillar status changes on the left and, on the right, the selected change with its quotes from the filing">

The app has four pages: add a position, approve pillars, positions (status cards and timeline), and alerts (agree or disagree, comments tagged analyst or PM with a logged decision, stored in the `alert_notes` table, and a source preview under each quote that shows the filing text around it with the quote highlighted). The positions page also shows the risk-factor changes for a chosen 10-K or 10-Q, and other notable items. Other notable items are changes in a filing that touch no pillar, such as a new CEO, a new lawsuit or a new risk factor. They come from one extra call to the fast model per filing (`thesis_monitor/notable.py`), are kept only when their quote is found in the filing, and are off unless `NOTABLE_ITEMS=1` is set in `.env`, so existing runs and the evaluation cost the same. `docs/examples/demo_thesis.md` is a Costco thesis we wrote for testing.

### How the evaluation was run (needs the private theses)

These steps need `data/private/eval/`, which is not in the repo because the theses are third-party write-ups. They are listed to show how the numbers were produced.

```bash
python scripts/ingest.py --ticker GDDY --start 2023-10-17 --end 2024-10-17   # once per thesis
python -m scripts.decompose_all        # propose pillars for every thesis in theses.jsonl
# approve the pillars, then save them with the judges' excerpt keywords as pillars_frozen.jsonl
python -m scripts.label_jury && python -m scripts.label_jury --merge --jury-only   # AI-jury labels, about $4
python -m eval.run_eval --split test --run-name v1 --budget 30   # about $21; overwrites reports/v1/
```

The file formats (`theses.jsonl`, `pillars_frozen.jsonl`, `labels_final.csv`) are in `docs/spec.md`, section 7, "Dataset format". With your own theses you get your own numbers; the results table above can only be reproduced with ours.

### Tests

```bash
pytest                                  # data layer, eval maths, comparison, notable items, feedback, previews; offline
python -m scripts.check_monitor         # agent layer, offline; also check_decompose, check_route,
                                        # check_tools, check_assess, check_state, check_app
python -m scripts.smoke_monitor         # real Haiku calls on two made-up filings (under a cent)
```

Everything above runs from a fresh clone, and GitHub runs `pytest` and the offline checks on every pull request (`.github/workflows/tests.yml`). `check_jury` and `check_run_eval` also make no API calls, but they need our private eval data in `data/private/` and the ingested filings, so they only run on our machines. The `smoke_*` scripts make real calls and default to Haiku.

## Deviations from the spec

- Self-check instead of a review queue. The spec sends weak ratings to the analyst (`needs_review`). The agent now re-checks them itself before applying them (`selfcheck.py`, `docs/self_check_spec.md`). `needs_review` stays in the schema and is always 0. Run v1 predates this change, so its 25 review cards came from the old rule.
- Structured output. `claude-opus-5-5` rejects forced `tool_choice` and the `temperature` parameter. Decompose and route use structured outputs (`messages.parse` with a pydantic model). The assessor's tool loop runs with `tool_choice` auto, and code enforces the 4-call budget and the final submit.
- Plural keywords. Keyword matching is whole-token, so "repurchase" doesn't match "repurchases". The decompose prompt asks for both forms.
- Section ranking in `retrieval.search_sections`. The spec ranks by query-term counts with title hits counted twice. The code keeps the double title weight but sorts by coverage (how many distinct query terms appear), then density (weighted hits divided by the square root of the section's length), then filing date. On Apple's 10-K/10-Q set, raw counts ranked the 10,987-word financial statements first for "share repurchase program" and left the ~280-word repurchase section out of the top three. Coverage and density put the repurchase sections first.
- Parser fallback in `parser.split_sections`. The spec falls back to fixed-size chunks when a 10-K or 10-Q yields fewer than 3 sections. Two more cases now trigger it: every heading match is a row from the table of contents, or one section holds 90% or more of the words while over half the sections are under 25 words. Costco writes body headings as `Item 7-Management's Discussion`, with a dash, so the heading pattern (now accepting `.`, `-` and `:`) once matched only the contents table. That gave 21 stub sections plus one of 31,637 words, still reported as `ok`. A fallback triggers a self-check, so an honest fallback beats a wrong split. The most concentrated genuine 10-Q in the corpus holds 76% of its words in one section, well under the threshold.
- Status names. Run v1, the judges' labels and the first version of the prompts used three other status names. They are now ON_TRACK, TO_REVIEW and INVALIDATED everywhere. The stored run and labels were relabelled with `scripts/migrate_terms.py`, and nothing was rerun, so the v1 numbers come from prompts that used the earlier names. Because the judges' prompt text changed, rerunning `scripts/label_jury.py` would ask for all 240 votes again (about $4) and would not reuse the saved ones.
- Excerpt keywords. Each frozen pillar carries a second keyword list, stored as `baseline_keywords` (the name is from the first plan, which used them for a keyword tool that has since been removed). Today they have one use: with the pillar's own keywords, they pick the excerpts the judges read. The spec calls for writing them by hand. Claude drafted them from the proposed pillars, and the team approved them as drafted, with the pillars, before both were frozen. The drafts were checked against the eval filings for vocabulary only. Terms that never appear were dropped (GoDaddy reports "normalized EBITDA" and never writes "Adjusted EBITDA" or "Rule of 40").
- Answer key from AI judges, with no human labels. The spec describes two independent human labels on all 96 checks (6 theses × 4 pillars × 4 quarters). Instead, `scripts/label_jury.py` has three `claude-sonnet-5-5` judges (a short seller, a portfolio manager and a forensic accountant) label the 80 test rows. Each judge sees the pillar and up to about 3,000 words of excerpts from that quarter's filings only, with company, brand and people names masked, and none of the agent's verdicts. The pillars and the keywords that pick the excerpts do come from the agent's decompose step, so the judges and the agent see similar evidence. Sonnet is used because the agent runs on Opus and Haiku. The label is the 2-of-3 or 3-of-3 vote, and every row had at least two judges agreeing. No human checked these labels, so the results measure how often the agent agrees with these judges, not with a human analyst. The three judges are one model with different prompts, so their mistakes are likely to overlap. Masking hides names but not every clue (brands like theScore BET stay), and excerpts are picked by keyword, so evidence that doesn't use those words can be missed. Details in `docs/jury_spec.md`.

## Contributing

`CONTRIBUTING.md` has the map of the code, the working rules, the checks to run before a pull request and what needs our private data. Nobody pushes to `main`. `docs/spec.md` is the build plan as written on Dec 4. Where it differs from the README or this document, those are right.
