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
