# Results: v1

Run id `eval-v1`, split `test`, written 2026-12-08 22:53 UTC. Models: claude-haiku-5-5, claude-opus-5-5.

This report compares Keystone, the agent being tested, with an answer key (AI judges, labels_final.csv, no human check). The judges are a separate AI used only to write that answer key; they are not part of Keystone. This is one AI graded by another. Every agreement figure counts how often Keystone gave the judges' answer. None of them measures accuracy against human analysts, and all of them come from a single run, so they could change a lot if the run were repeated. A check is one pillar at the end of one quarter. The README explains the setup in plain words; how the judges work is in docs/details.md, Deviations from the spec.

## Coverage

Only theses that Keystone finished are scored.

| Thesis | Filings Keystone processed | Filings in the 12-month window | Scored |
|---|---|---|---|
| gddy_2023 | 15 | 15 | yes |
| nwsa_2023 | 260 | 260 | yes |
| ftre_2023 | 20 | 20 | yes |
| etsy_2024 | 11 | 11 | yes |
| penn_2024 | 12 | 12 | yes |

## Keystone against the AI judges

80 checks. The judges said on track 39 times, to review 24, invalidated 15 and no new evidence 2. Keystone said on track 36 times, to review 18, invalidated 24, no new evidence 0 and uncertain 2.

| Question | Keystone |
|---|---|
| Checks where Keystone gave the judges' answer | 58 of 80 |
| Kappa: agreement beyond luck (0 = chance, 1 = perfect) | 0.58 |
| Same count, keeping each pillar's last rating through quiet quarters | 60 of 80 |
| Kappa for that count | 0.61 |
| Checks the judges called invalidated | 15 |
| ...of which Keystone also said invalidated | 15 |
| ...of which Keystone said at least to review | 15 |
| Checks Keystone called invalidated | 24 |
| ...of which the judges did not (extra flags) | 9 |
| Rating changes per company per quarter | 1.35 |
| ...of which the judges made no such change | 0.95 |
| Checks Keystone answered uncertain | 2 of 80 |
| Checks with news where Keystone read the filing | 78 of 78 |
| Quotes found word for word in the filing they cite | 432 of 432 |

How to read it:

- A match means Keystone and the judges gave the same answer for a check: on track, to review, invalidated or no new evidence.
- Kappa removes the agreement two raters would reach by luck, given how often each answer appears.
- Quiet quarters are quarters where a rater has nothing new to say about a pillar (no new evidence or uncertain). The "last rating" rows keep the pillar's previous rating there instead of counting the quiet answer.
- The invalidated rows read in both directions: how many of the judges' invalidated checks Keystone also called invalidated, and how many of Keystone's invalidated calls the judges did not make.
- Rating changes are counted once per pillar per quarter, over every company and quarter scored. The row under it counts the changes the judges did not make that quarter.
- A quote found in the filing shows the evidence is real. It does not show that the quote supports the rating.

## Cost

$21.33 over 625 model calls. Keystone assessed at least one pillar in 70 filings; total model time averaged 49.8 seconds for each of those filings.

## Per thesis

Checks where Keystone gave the judges' answer, per company. "Last rating" keeps the previous rating through quiet quarters.

| Thesis | Keystone | Keystone, last rating |
|---|---|---|
| etsy_2024 | 13 of 16 | 13 of 16 |
| ftre_2023 | 11 of 16 | 11 of 16 |
| gddy_2023 | 12 of 16 | 12 of 16 |
| nwsa_2023 | 13 of 16 | 13 of 16 |
| penn_2024 | 9 of 16 | 11 of 16 |

## Examples

Real cases from this run, with the quote Keystone cited (found word for word in the filing). Pillar ids and text are left out because the theses are private.

- **Match: judges invalidated, Keystone invalidated.** etsy_2024 Q1, 8-K filed 2024-05-01 (0001370637-24-000028): "The year-over-year decline in consolidated Q2 24 GMS is expected to be similar to actual Q1 24 performance - with the downside being a mid-single-digit decline and the upside being the top end of a low single-digit decline."

- **Match: judges invalidated, Keystone invalidated.** etsy_2024 Q2, 8-K filed 2024-07-31 (0001370637-24-000041): "Consolidated GMS was $2.9 billion, down 2.1% year-over-year and down 1.9% on a currency-neutral basis."

- **Extra flag: judges to review, Keystone invalidated.** ftre_2023 Q1, 8-K filed 2023-11-13 (0001965040-23-000039): "Selling, general and administrative expenses, exclusive of depreciation and amortization | 78.9 | 70.7 | 237.7 | 216.5"

- **Extra flag: judges to review, Keystone invalidated.** ftre_2023 Q3, 8-K filed 2024-05-24 (0001965040-24-000039): "Sustained focus on cost structure and margin expansion: • ~50% of TSAs1 exited at end of Q1 2024 • Executing against SG&A reduction roadmap"

- **Miss: judges to review, Keystone on track.** ftre_2023 Q1, 8-K filed 2024-01-08 (0001965040-24-000002): "Fortrea also made progress in winning new business, delivering a book-to-bill ratio that exceeded 1.2x for the fourth quarter of 2023 and achieving its intended target of more than 1.2x for its first six months as an independent organization."

- **Miss: judges to review, Keystone on track.** gddy_2023 Q4, 8-K filed 2024-08-01 (0001609711-24-000132): "For the full year ending December 31, 2024, GoDaddy raised its revenue expectations to a range of $4.525 billion to $4.565 billion, representing year-over-year growth of 7% at the midpoint."

## How Keystone's answers line up with the judges'

Each row is the judges' answer and each column is Keystone's answer for the same check. The diagonal, from top left to bottom right, counts the checks where they agree; every other cell is a disagreement.

| Judges \ Keystone | on track | to review | invalidated | no new evidence | uncertain |
|---|---|---|---|---|---|
| on track | 32 | 5 | 2 | 0 | 0 |
| to review | 4 | 11 | 7 | 0 | 2 |
| invalidated | 0 | 0 | 15 | 0 | 0 |
| no new evidence | 0 | 2 | 0 | 0 | 0 |

## Failure log

Each kind of mistake is counted separately, because they need different fixes.

| Kind | What it means | Count |
|---|---|---|
| unverified_quote | a quote the code could not find in the filing it cites | 0 |
| missed_invalidation | the judges said invalidated and Keystone did not even say to review | 0 |
| false_alert | a rating change the judges did not make | 19 |
| routing_miss | a pillar with news that Keystone never read the filing for | 0 |
| over_abstention | Keystone answered uncertain or no news where the judges gave a rating | 2 |
| hindsight_leakage | a rationale that mentions a date after the filing (flagged automatically, sorted by hand) | 21 |
| parse_failure | a filing that could not be split into sections cleanly | 0 |
| stale_evidence | a quote that repeats one already used for the same pillar in an earlier filing | 25 |
| schema_error | a model call that never returned valid output, even after a retry | 0 |
| wrong_criterion | a rating judged against the wrong test (needs a manual review; none was done) | 0 |

Pillars: 20 of 20 were approved as drafted, 0 edited and 0 rejected.

## Diagnosis and recommendations

Written for run v1 on 2026-12-05. If the tables above were regenerated after a rerun, check these figures against them. Every number above compares Keystone with the AI judges. Keystone runs on Opus and Haiku and the judges on Sonnet, but all three are Claude models, so mistakes they share don't show up here. This run came before the self-check was added: in v1, weak ratings went to the analyst as review cards. The self-check has not been evaluated yet.

### What went wrong

1. Keystone over-calls invalidated. It caught all 15 checks the judges called invalidated, but it also said invalidated on 9 checks the judges called to review (7) or on track (2). Four of the nine cite a table row, such as a single expense line or a segment profit line, that shows this period next to the last one but states no growth rate, margin or share of revenue. The other five cite a reported decline, such as revenue down 4%, and treat any decline as meeting the breaks-if test. FTRE and PENN account for eight of the nine.

2. Over-calling causes most of the false alerts. 11 of the 19 involve invalidated: 6 moves into invalidated the judges didn't make, and 5 steps back down from one. The other 8 are moves between on track and to review, 4 each way. In 15 of the 19 the judges saw no change that quarter; in the other 4 it changed too, to a different status.

3. Keystone sometimes reads direction instead of distance. In one case it said on track on a raised revenue forecast that still fell short of the growth target the pillar sets. Of the 24 checks the judges called to review, Keystone called 4 on track and 2 uncertain.

4. Evidence repeats. 25 verified quotes repeat a sentence Keystone had already used for the same pillar in an earlier filing, for example a 10-Q restating the earnings 8-K from a few days before. The 25 repeats sit in 22 assessments, and 3 of those changed a status, so old news can cost a second Opus call and move a status twice.

5. The 21 hindsight flags look like false positives, but no person checked them. An AI assistant sorted them. Each flagged rationale mentions a later date that also appears in the filing itself: company targets and plan periods (11), loan maturities (7), and fiscal-year names or announced effective dates (3). The detector only catches rationales that name a later date, so it cannot show that the models ignored what they know about these companies.

6. Cost sits almost entirely in assessment. The run cost $21.33, about $0.30 per filing Keystone assessed. The 223 assessments made 307 Opus calls (an assessment that uses tools takes several), which cost $21.12, and the 318 Haiku routing calls took $0.21, so NWSA's 245 daily buyback notices added almost nothing.

The wrong_criterion count in the failure log is 0 because that category needs a manual review of sampled assessments, and none was done. It doesn't mean no such errors exist.

PENN is the weakest thesis (Keystone matched the judges on 56% of its checks, or 69% keeping each pillar's last rating through quiet quarters). ETSY and NWSA are the strongest at 81%.

### Recommendations

1. Make invalidated harder to reach. Require the cited evidence to state the comparison the breaks-if test asks for (a growth rate, a margin change, a share of revenue), or give the assessor a tool that computes the year-on-year change from a table row before it can answer invalidated. This targets all 9 over-calls and most of the false alerts.
2. Judge against the threshold. Tell the assessor that a move in the right direction that still leaves the pillar short of its stated target is to review.
3. Skip repeated evidence. Before an Opus call, drop routed sections whose text repeats a section already assessed for that pillar in the same quarter. That saves money and stops a second alert on the same news.
4. Fix the hindsight detector. Ignore a later date when the same date appears in the filing being assessed, and review what remains by hand.
5. Get some human labels. Label one thesis (16 checks) by hand to measure how often the judges are right, since every number here depends on it.
6. Try Sonnet for assessment. Opus is 99% of the cost, so the spec's stretch goal of comparing Sonnet on the assess step is now the cheapest way to cut it.
