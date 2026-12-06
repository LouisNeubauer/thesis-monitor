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
- Steps: three model steps, not one agent. Decompose (strong model, once per thesis), route (fast model, once per filing) and assess (strong model with a tool loop, once per pillar a filing touches). Code verifies quotes and applies status rules.
- Labels: each pillar has written confirms-if and breaks-if tests, and the verdicts are defined in docs/spec.md section 4.2.
- Quotes: a status only moves on a quote that verify.py finds in the filing, word for word or after whitespace and punctuation normalization. A failed quote sends the rating to review.

## Evaluation
- Theses: six third-party write-ups, kept out of the repo in data/private/.
- Hindsight: every filing read goes through retrieval.py with an as_of date, the labeling jury sees masked company names, and failures.py flags rationales that mention later dates.
- Baseline: a keyword rule per pillar plus a naive tracker that alerts on every filing (eval/baseline.py).

## Output
- What the analyst gets: a Streamlit app with status cards and an alert list with agree and disagree buttons, plus a command-line timeline. An alert fires only when a status changes or the agent asks for review.
- How often it runs: once per filing. The prototype replays history; production would run on a daily poll.
