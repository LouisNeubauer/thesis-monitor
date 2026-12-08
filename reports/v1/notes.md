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
