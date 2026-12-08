# Results: v1

Run id `eval-v1`, split `test`, written 2026-12-08 17:45 UTC. Models: claude-haiku-5-5, claude-opus-5-5.

This report grades Keystone, the agent being tested, against an answer key (AI judges, labels_final.csv, no human check). The judges are a separate AI used only to write that answer key; they are not part of Keystone. Every agreement figure means "how often a tool gave the judges' answer", not accuracy against people. A check is one pillar at the end of one quarter. The README explains the setup in plain words; how the judges work is in docs/details.md, Deviations from the spec.

## Coverage

Only theses that Keystone finished are scored, for every tool alike.

| Thesis | Filings Keystone processed | Filings in the 12-month window | Scored |
|---|---|---|---|
| gddy_2023 | 15 | 15 | yes |
| nwsa_2023 | 260 | 260 | yes |
| ftre_2023 | 20 | 20 | yes |
| etsy_2024 | 11 | 11 | yes |
| penn_2024 | 12 | 12 | yes |

## Keystone against the keyword rule and always INTACT

80 checks. The judges said INTACT 39 times, WEAKENING 24, BROKEN 15 and NO_NEW_EVIDENCE 2.

| Question | Keystone | Keyword rule | Always INTACT |
|---|---|---|---|
| Checks where the tool gave the judges' answer | 72% | 29% | 49% |
| Kappa: agreement beyond luck (0 = chance, 1 = perfect) | 0.58 | 0.01 | 0.00 |
| Same, keeping each pillar's last rating through quiet quarters | 75% | 29% | 49% |
| Kappa for that count | 0.61 | 0.01 | 0.00 |
| Broken pillars the tool called broken | 100% | 53% | 0% |
| Broken pillars the tool called at least weakening | 100% | 87% | 0% |
| Rating changes per company per quarter | 1.35 | 1.50 | 0.00 |
| ...of which the judges made no such change (false alarms) | 0.95 | 1.25 | 0.00 |
| Checks Keystone answered UNCERTAIN | 2% | n/a | n/a |
| Checks with news where Keystone read the filing | 100% | n/a | n/a |
| Quotes found word for word in the filing they cite | 100% | n/a | n/a |

How to read it:

- The keyword rule is a simple tool with no AI. It counts how often a pillar's chosen words appear near a negative word such as "decline" and rates the pillar from that count. Always INTACT ignores the filings and answers INTACT every time, so its agreement is free: a useful tool has to beat it.
- Kappa removes the agreement a tool would get by luck, given how often each answer appears. Always INTACT scores 0 because all of its agreement comes from INTACT being a common answer.
- Quiet quarters are quarters where a tool has nothing new to say about a pillar (NO_NEW_EVIDENCE or UNCERTAIN). The "last rating" rows keep the pillar's previous rating there instead of counting the quiet answer. The judges said NO_NEW_EVIDENCE on 2 checks and Keystone on 0.
- "At least weakening" also counts a broken pillar as caught when the tool called it WEAKENING.
- Rating changes are counted once per pillar per quarter, over every company and quarter scored. A false alarm is a change the judges did not make that quarter.
- A quote found in the filing shows the evidence is real, not that it supports the rating.
- A naive tracker that raises an alert on every filing would have sent 317 alerts (15.85 per company per quarter).

## Cost

$21.33 over 625 model calls. Keystone assessed at least one pillar in 70 filings; total model time averaged 49.8 seconds for each of those filings.

## Per thesis

Share of checks where each tool gave the judges' answer, per company. "Last rating" keeps the previous rating through quiet quarters.

| Thesis | Keystone | Keystone, last rating | Keyword rule | Keyword rule, last rating | Always INTACT |
|---|---|---|---|---|---|
| etsy_2024 | 81% | 81% | 62% | 62% | 38% |
| ftre_2023 | 69% | 69% | 38% | 38% | 31% |
| gddy_2023 | 75% | 75% | 6% | 6% | 62% |
| nwsa_2023 | 81% | 81% | 25% | 25% | 75% |
| penn_2024 | 56% | 69% | 12% | 12% | 38% |

## Examples

Real cases from this run, with the quote Keystone cited (found word for word in the filing). Pillar ids and text are left out because the theses are private.

- **Caught: judges BROKEN, Keystone BROKEN.** etsy_2024 Q1, 8-K filed 2024-05-01 (0001370637-24-000028): "The year-over-year decline in consolidated Q2 24 GMS is expected to be similar to actual Q1 24 performance - with the downside being a mid-single-digit decline and the upside being the top end of a low single-digit decline."

- **Caught: judges BROKEN, Keystone BROKEN.** etsy_2024 Q2, 8-K filed 2024-07-31 (0001370637-24-000041): "Consolidated GMS was $2.9 billion, down 2.1% year-over-year and down 1.9% on a currency-neutral basis."

- **Over-called: judges WEAKENING, Keystone BROKEN.** ftre_2023 Q1, 8-K filed 2023-11-13 (0001965040-23-000039): "Selling, general and administrative expenses, exclusive of depreciation and amortization | 78.9 | 70.7 | 237.7 | 216.5"

- **Over-called: judges WEAKENING, Keystone BROKEN.** ftre_2023 Q3, 8-K filed 2024-05-24 (0001965040-24-000039): "Sustained focus on cost structure and margin expansion: • ~50% of TSAs1 exited at end of Q1 2024 • Executing against SG&A reduction roadmap"

- **Missed: judges WEAKENING, Keystone INTACT.** ftre_2023 Q1, 8-K filed 2024-01-08 (0001965040-24-000002): "Fortrea also made progress in winning new business, delivering a book-to-bill ratio that exceeded 1.2x for the fourth quarter of 2023 and achieving its intended target of more than 1.2x for its first six months as an independent organization."

- **Missed: judges WEAKENING, Keystone INTACT.** gddy_2023 Q4, 8-K filed 2024-08-01 (0001609711-24-000132): "For the full year ending December 31, 2024, GoDaddy raised its revenue expectations to a range of $4.525 billion to $4.565 billion, representing year-over-year growth of 7% at the midpoint."

## How Keystone's answers line up with the judges'

Each row is the judges' answer and each column is Keystone's answer for the same check. The diagonal, from top left to bottom right, counts the checks where they agree; every other cell is a disagreement.

| Judges \ Keystone | INTACT | WEAKENING | BROKEN | NO_NEW_EVIDENCE | UNCERTAIN |
|---|---|---|---|---|---|
| INTACT | 32 | 5 | 2 | 0 | 0 |
| WEAKENING | 4 | 11 | 7 | 0 | 2 |
| BROKEN | 0 | 0 | 15 | 0 | 0 |
| NO_NEW_EVIDENCE | 0 | 2 | 0 | 0 | 0 |

## Failure log

Each kind of mistake is counted separately, because they need different fixes.

| Kind | What it means | Count |
|---|---|---|
| unverified_quote | a quote the code could not find in the filing it cites | 0 |
| missed_break | the judges said broken and Keystone did not even say weakening | 0 |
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

1. Keystone over-calls BROKEN. It caught all 15 checks the judges called BROKEN, but it also said BROKEN on 9 checks the judges called WEAKENING (7) or INTACT (2). Four of the nine cite a table row, such as a single expense line or a segment profit line, that shows this period next to the last one but states no growth rate, margin or share of revenue. The other five cite a reported decline, such as revenue down 4%, and treat any decline as meeting the breaks-if test. FTRE and PENN account for eight of the nine.

2. Over-calling causes most of the false alerts. 11 of the 19 involve BROKEN: 6 moves into BROKEN the judges didn't make, and 5 steps back down from one. The other 8 are moves between INTACT and WEAKENING, 4 each way. In 15 of the 19 the judges saw no change that quarter; in the other 4 it changed too, to a different status.

3. Keystone sometimes reads direction instead of distance. In one case it said INTACT on a raised revenue forecast that still fell short of the growth target the pillar sets. Of the 24 checks the judges called WEAKENING, Keystone called 4 INTACT and 2 UNCERTAIN.

4. Evidence repeats. 25 verified quotes repeat a sentence Keystone had already used for the same pillar in an earlier filing, for example a 10-Q restating the earnings 8-K from a few days before. The 25 repeats sit in 22 assessments, and 3 of those changed a status, so old news can cost a second Opus call and move a status twice.

5. The 21 hindsight flags look like false positives, but no person checked them. An AI assistant sorted them. Each flagged rationale mentions a later date that also appears in the filing itself: company targets and plan periods (11), loan maturities (7), and fiscal-year names or announced effective dates (3). The detector only catches rationales that name a later date, so it cannot show that the models ignored what they know about these companies.

6. Cost sits almost entirely in assessment. The run cost $21.33, about $0.30 per filing Keystone assessed. The 223 assessments made 307 Opus calls (an assessment that uses tools takes several), which cost $21.12, and the 318 Haiku routing calls took $0.21, so NWSA's 245 daily buyback notices added almost nothing.

The wrong_criterion count in the failure log is 0 because that category needs a manual review of sampled assessments, and none was done. It doesn't mean no such errors exist.

PENN is the weakest thesis (Keystone matched the judges on 56% of its checks, or 69% keeping each pillar's last rating through quiet quarters). ETSY and NWSA are the strongest at 81%.

### Recommendations

1. Make BROKEN harder to reach. Require the cited evidence to state the comparison the breaks-if test asks for (a growth rate, a margin change, a share of revenue), or give the assessor a tool that computes the year-on-year change from a table row before it can answer BROKEN. This targets all 9 over-calls and most of the false alerts.
2. Judge against the threshold. Tell the assessor that a move in the right direction that still leaves the pillar short of its stated target is WEAKENING.
3. Skip repeated evidence. Before an Opus call, drop routed sections whose text repeats a section already assessed for that pillar in the same quarter. That saves money and stops a second alert on the same news.
4. Fix the hindsight detector. Ignore a later date when the same date appears in the filing being assessed, and review what remains by hand.
5. Get some human labels. Label one thesis (16 checks) by hand to measure how often the judges are right, since every number here depends on it.
6. Try Sonnet for assessment. Opus is 99% of the cost, so the spec's stretch goal of comparing Sonnet on the assess step is now the cheapest way to cut it.
