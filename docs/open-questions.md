# Decisions

These were the open questions at the start of the project. Each one is now settled; the answer and where it lives are below.

## Scope
- Coverage: 6 companies for the evaluation (1 dev thesis, 5 test theses) plus a Costco demo thesis.
- Input: the analyst pastes the thesis as free text. The agent proposes 3 to 5 pillars, and the analyst approves, edits or rejects each one.

## Data
- Sources: SEC EDGAR 10-K, 10-Q and 8-K filings, including exhibit 99.1.
- Earnings call transcripts: not used. The prototype reads filings only, so pillars that need transcripts are marked untestable (docs/details.md, Limitations).
- New filings: the prototype replays a position's historical filings in date order. Production would poll EDGAR daily (docs/details.md, Impact, deployment and adoption).

## The agent
- Steps: three model steps, not one agent. Decompose (strong model, once per thesis), route (fast model, once per filing) and assess (strong model with a tool loop, once per pillar a filing touches). A weak rating gets one self-check call on the strong model before it counts. Code verifies quotes and applies status rules.
- Labels: each pillar has written confirms-if and breaks-if tests, and the verdicts are defined in docs/spec.md section 4.2.
- Quotes: a status only moves on a quote of at least 15 characters that verify.py finds in the filing, word for word or after whitespace and punctuation normalization. A failed or too-short quote triggers a self-check (selfcheck.py).

## Evaluation
- Theses: six third-party write-ups, kept out of the repo in data/private/.
- Hindsight: every filing read goes through retrieval.py with an as_of date, the labeling jury sees masked company names, and failures.py flags rationales that mention later dates.
- Comparison: Keystone is compared with the AI judges only. The two simple comparison tools from the first version were removed on Dec 8.

## Output
- What the analyst gets: a Streamlit app with status cards and an alert list with agree and disagree buttons, plus a command-line timeline. An alert fires only when a status changes; the agent re-checks weak ratings itself instead of asking for review.
- How often it runs: once per filing. The prototype replays history; production would run on a daily poll.

## Tool changes after the first version (Dec 7 to 8)

The team agreed a list of changes on Dec 7. Where each one ended up:

| # | Change | Outcome |
|---|---|---|
| 1 | Analyst comment and a decision log (add, hold, trim, sell) on each card | Built in the app (`alert_notes` table). The demo had the decision log until Dec 8 and now keeps comments only |
| 2 | Learn from feedback: store agree, disagree and comments, show an agree rate, feed past rulings into the assess prompt | Built (`state.analyst_rulings`, `prompts.ANALYST_RULINGS`). Since Dec 8 the demo takes a reason with either ruling and downloads all feedback as a JSON log. The agree rate is no longer shown above the inbox; the assistant still reports it |
| 3 | PM comments and replies, tagged by role | Built, demo and app |
| 4 | Toggle to hide entries that need no review; hidden ones stay in the record | Built, demo |
| 5 | Every card shows its source; each quote links to SEC EDGAR | Built, demo |
| 6 | Clearer layout, the selected interface style, plain wording | Built |
| 7 | Results page in the demo | Removed from the demo on Dec 8. The results are in the README and `reports/v1/results.md` |
| 8 | Tutorial button in the header in place of "How it works" | Built, demo. Cut from 29 steps to 7 on Dec 8 |
| 9 | "Send to research platform" button | Dropped. Entries would reach the platform through its API in deployment |
| 10 | Other notable items per filing that touch no pillar | Built, off by default (`NOTABLE_ITEMS=1`). Run once on the six demo positions (Haiku, $0.28, 191 items), shown in the demo |
| 11 | Comparison with the previous filing (risk factors) | Built (`compare.py`), checked on the real filings, shown in the demo and app |
| 12 | Rewrite README and details to the new framing | Done, then revised on Dec 8: results are reported only as agreement with the AI judges |
| 13 | Limitation: filings drafted to mislead AI tools | Added to README and details |
| 14 | Raw `**` markdown in the demo | Fixed |
| 15 | One card per pillar per day, naming both sources | Built, demo |
| 16 | Over-calling of "invalidated" | Open. The proposed fix is in `docs/details.md` |
| 17 | "Add a finding Keystone missed" | Built, demo. Renamed "Flag missed finding" on Dec 8, with a field for the quote and where it is |

Also added: a source preview for every quote (`preview.py`) and an "Ask Keystone" assistant in the demo, which answers from the replayed data without a model call.

Changed on Dec 8: the agent re-checks weak ratings itself (`selfcheck.py`, `docs/self_check_spec.md`) instead of sending them to the analyst as review cards, a quote must be at least 15 characters to count, and the demo page was rebuilt without review cards. Run v1 came before this change. Also on Dec 8, the demo moved to two tabs (Inbox and Positions), and its results page, quarterly review and year-end review views were removed.

## Open items

- Over-calling of INVALIDATED (item 16): require the comparison the pillar's breaks-if test asks for, and treat falling short of a target as TO_REVIEW. Then rerun the evaluation.
- How to evaluate Keystone without human labels (item 7): label at least one thesis by hand to measure the AI jury.
- Evaluate the self-check: rerun the evaluation as v2 (`python -m eval.run_eval --split test --run-name v2 --budget 30`, about $24).
- Notable items: mostly useful on the demo positions, but an open issue such as a material weakness is listed again in every filing that mentions it, and a few items are routine figures. Group repeats across filings and drop bare table rows.
- Hide near-identical reworded pairs (above about 0.97 word similarity) in the risk-factor comparison, then rebuild the demo.
- Yearly thesis renewal: versioned pillars and a renewal date per thesis. Not built, and no longer sketched in the demo.
