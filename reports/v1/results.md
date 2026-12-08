# Results: v1

Run id `eval-v1`, split `test`, written 2026-12-06 01:04 UTC. Models: claude-haiku-5-5, claude-opus-5-5.

Labels: AI jury (labels_final.csv), no human check. These numbers measure agreement with an AI jury, not with a human analyst (docs/details.md, Deviations from the spec).

## Coverage

Only theses the agent finished are scored, for the agent and the baseline alike.

| Thesis | Filings processed by the agent | Filings in window | Scored |
|---|---|---|---|
| gddy_2023 | 15 | 15 | yes |
| nwsa_2023 | 260 | 260 | yes |
| ftre_2023 | 20 | 20 | yes |
| etsy_2024 | 11 | 11 | yes |
| penn_2024 | 12 | 12 | yes |

## Agent vs keyword baseline

| Metric | Agent | Keyword baseline |
|---|---|---|
| Agreement, raw labels | 72% | 29% |
| Kappa, raw labels | 0.58 | 0.01 |
| Agreement, running status | 75% | 29% |
| Kappa, running status | 0.61 | 0.01 |
| Recall on BROKEN, strict | 100% | 53% |
| Recall on BROKEN, lenient | 100% | 87% |
| False alerts per position-quarter | 0.95 | 1.25 |
| Alerts per position-quarter | 1.35 | 1.50 |
| Abstention (UNCERTAIN share) | 2% | n/a |
| Routing recall | 100% | n/a |
| Quotes verified | 100% | n/a |

Naive filing tracker: 317 alerts, 15.85 per position-quarter.

Floor to beat: a monitor that never alerts keeps every pillar INTACT and agrees with the jury's running status 49% of the time.

Running status carries the last status through NO_NEW_EVIDENCE and UNCERTAIN quarters. It is reported next to raw agreement because the jury used NO_NEW_EVIDENCE on 2 of 80 scored rows and the agent on 0.

## Cost

$21.33 over 625 model calls and 70 filings (49.8 s per filing).

## Per thesis

| Thesis | Agent, raw | Agent, status | Baseline, raw | Baseline, status | Always INTACT |
|---|---|---|---|---|---|
| etsy_2024 | 81% | 81% | 62% | 62% | 38% |
| ftre_2023 | 69% | 69% | 38% | 38% | 31% |
| gddy_2023 | 75% | 75% | 6% | 6% | 62% |
| nwsa_2023 | 81% | 81% | 25% | 25% | 75% |
| penn_2024 | 56% | 69% | 12% | 12% | 38% |

## Examples

Real cases from this run, with the quote the agent cited (verified against the filing). Pillar ids and text are left out because the theses are private.

- **Caught: jury BROKEN, agent BROKEN.** etsy_2024 Q1, 8-K filed 2024-05-01 (0001370637-24-000028): "The year-over-year decline in consolidated Q2 24 GMS is expected to be similar to actual Q1 24 performance - with the downside being a mid-single-digit decline and the upside being the top end of a low single-digit decline."

- **Caught: jury BROKEN, agent BROKEN.** etsy_2024 Q2, 8-K filed 2024-07-31 (0001370637-24-000041): "Consolidated GMS was $2.9 billion, down 2.1% year-over-year and down 1.9% on a currency-neutral basis."

- **Over-called: jury WEAKENING, agent BROKEN.** ftre_2023 Q1, 8-K filed 2023-11-13 (0001965040-23-000039): "Selling, general and administrative expenses, exclusive of depreciation and amortization | 78.9 | 70.7 | 237.7 | 216.5"

- **Over-called: jury WEAKENING, agent BROKEN.** ftre_2023 Q3, 8-K filed 2024-05-24 (0001965040-24-000039): "Sustained focus on cost structure and margin expansion: • ~50% of TSAs1 exited at end of Q1 2024 • Executing against SG&A reduction roadmap"

- **Missed: jury WEAKENING, agent INTACT.** ftre_2023 Q1, 8-K filed 2024-01-08 (0001965040-24-000002): "Fortrea also made progress in winning new business, delivering a book-to-bill ratio that exceeded 1.2x for the fourth quarter of 2023 and achieving its intended target of more than 1.2x for its first six months as an independent organization."

- **Missed: jury WEAKENING, agent INTACT.** gddy_2023 Q4, 8-K filed 2024-08-01 (0001609711-24-000132): "For the full year ending December 31, 2024, GoDaddy raised its revenue expectations to a range of $4.525 billion to $4.565 billion, representing year-over-year growth of 7% at the midpoint."

## Confusion matrix (rows: jury label, columns: agent label)

| Jury \ Agent | INTACT | WEAKENING | BROKEN | NO_NEW_EVIDENCE | UNCERTAIN |
|---|---|---|---|---|---|
| INTACT | 32 | 5 | 2 | 0 | 0 |
| WEAKENING | 4 | 11 | 7 | 0 | 2 |
| BROKEN | 0 | 0 | 15 | 0 | 0 |
| NO_NEW_EVIDENCE | 0 | 2 | 0 | 0 | 0 |

## Failure log

| Category | Count |
|---|---|
| unverified_quote | 0 |
| missed_break | 0 |
| false_alert | 19 |
| routing_miss | 0 |
| over_abstention | 2 |
| hindsight_leakage | 21 |
| parse_failure | 0 |
| stale_evidence | 25 |
| schema_error | 0 |
| wrong_criterion | 0 |

Pillar acceptance: {'n': 20, 'approved': 20, 'edited': 0, 'rejected': 0, 'approved_rate': 1.0}.

## Diagnosis and recommendations

Written for run v1 on 2026-12-05. If the tables above were regenerated after a rerun, check these figures against them. Every number above compares the agent with the Sonnet jury. The agent runs on Opus and Haiku, so mistakes the two model families share don't show up here.

### What went wrong

1. The agent over-calls BROKEN. It caught all 15 rows the jury called BROKEN, but it also said BROKEN on 9 rows the jury called WEAKENING (7) or INTACT (2). Four of the nine cite a table row, such as a single expense line or a segment profit line, that shows this period next to the last one but states no growth rate, margin or share of revenue. The other five cite a reported decline, such as revenue down 4%, and treat any decline as meeting the breaks-if test. FTRE and PENN account for eight of the nine.

2. Over-calling causes most of the false alerts. 11 of the 19 involve BROKEN: 6 moves into BROKEN the jury didn't make, and 5 steps back down from one. The other 8 are moves between INTACT and WEAKENING, 4 each way. In 15 of the 19 the jury saw no change that quarter; in the other 4 it changed too, to a different status.

3. The agent sometimes reads direction instead of distance. In one case it said INTACT on a raised revenue forecast that still fell short of the growth target the pillar sets. Of the jury's 24 WEAKENING rows, the agent called 4 INTACT and 2 UNCERTAIN.

4. Evidence repeats. 25 verified quotes repeat a sentence the agent had already used for the same pillar in an earlier filing, for example a 10-Q restating the earnings 8-K from a few days before. The 25 repeats sit in 22 assessments, and 3 of those changed a status, so old news can cost a second Opus call and move a status twice.

5. The 21 hindsight flags look like false positives, but no person checked them. An AI assistant sorted them. Each flagged rationale mentions a later date that also appears in the filing itself: company targets and plan periods (11), loan maturities (7), and fiscal-year names or announced effective dates (3). The detector only catches rationales that name a later date, so it cannot show that the models ignored what they know about these companies.

6. Cost sits almost entirely in assessment. The run cost $21.33, about $0.30 per filing the agent assessed. The 223 assessments made 307 Opus calls (an assessment that uses tools takes several), which cost $21.12, and the 318 Haiku routing calls took $0.21, so NWSA's 245 daily buyback notices added almost nothing.

The wrong_criterion count in the failure log is 0 because that category needs a manual review of sampled assessments, and none was done. It doesn't mean no such errors exist.

PENN is the weakest thesis (56% raw agreement, 69% running status). ETSY and NWSA are the strongest at 81%.

### Recommendations

1. Make BROKEN harder to reach. Require the cited evidence to state the comparison the breaks-if test asks for (a growth rate, a margin change, a share of revenue), or give the assessor a tool that computes the year-on-year change from a table row before it can answer BROKEN. This targets all 9 over-calls and most of the false alerts.
2. Judge against the threshold. Tell the assessor that a move in the right direction that still leaves the pillar short of its stated target is WEAKENING.
3. Skip repeated evidence. Before an Opus call, drop routed sections whose text repeats a section already assessed for that pillar in the same quarter. That saves money and stops a second alert on the same news.
4. Fix the hindsight detector. Ignore a later date when the same date appears in the filing being assessed, and review what remains by hand.
5. Get some human labels. Label one thesis (16 rows) by hand to measure how often the jury is right, since every number here depends on it.
6. Try Sonnet for assessment. Opus is 99% of the cost, so the spec's stretch goal of comparing Sonnet on the assess step is now the cheapest way to cut it.
