# Demo: the Costco thesis, end to end

Sample input and output for the whole agent. The input is [our demo thesis](../../docs/examples/demo_thesis.md) on Costco, dated 2023-03-15, which we wrote for testing. The output below comes from replaying Costco's SEC filings from that date to 2024-03-15. Written by `scripts/run_demo.py` on 2026-12-06; models: claude-opus-5-5, claude-haiku-5-5.

Filings processed: 16 of 16. Assessments: 53. Cost: $4.14.

## Pillars proposed by the agent

The script approves the proposal as is; in the app the analyst edits or rejects pillars first. Only approved pillars are monitored.

| Pillar | Approval | Statement | What would prove it right | What would prove it wrong |
|---|---|---|---|---|
| P1 | approved | Membership renewal rates in the US and Canada hold around 90% and paid memberships keep growing as new warehouses open, keeping membership fee income growing. | Filings report US and Canada renewal rate around 90% and paid member count and membership fee revenue rising period over period. | Reported US and Canada renewal rate falls meaningfully below roughly 90%, or paid members or membership fee revenue decline. |
| P2 | approved | Executive membership penetration (share of paid members who are Executive members) keeps rising. | Reported Executive member count grows and its share of paid members increases versus prior periods. | Executive member share of paid members flattens or declines. |
| P3 | approved | Management announces a membership fee increase within roughly 18 months of the thesis date (by about September 2024). | An 8-K, earnings release, or 10-Q/10-K discloses an increase in the annual membership fee announced by about September 2024. | No fee increase is disclosed by about September 2024, or management states it is deferring a fee increase. |
| P4 | approved | Unit growth continues at roughly 25 to 30 net new warehouses a year, with a growing share outside the US. | Filings disclose net new warehouse openings and plans in the 25 to 30 per year range, with a rising portion in international markets. | Net new warehouse openings or plans fall below about 25 per year, or international expansion is curtailed. |
| P5 | approved | Merchandise gross margin is kept deliberately low (not raised by management) while comparable sales excluding gas grow in the mid single digits. | Core merchandise gross margin stays flat or low and comparable sales excluding gasoline grow mid single digits. | Management raises merchandise margins as a strategy, or comparable sales excluding gas fall to low single digits or negative. |

## What the analyst would have seen

Every alert card in date order. A card appears only when a status changes or the agent asks for a human look (marked review). Quotes are checked word for word against the filing and shown as stored; a quote with `|` in it is a table row.

- 2023-05-25 8-K: P5 TO_REVIEW (was ON_TRACK). 8-K filed 2023-05-25, EX-99.1 part 1, para 6: "Total Company | 0.3% | 3.5% | 4.0% | 5.8%". Confidence: medium. Suggested action: Re-read thesis assumption before next filing.
- 2023-06-01 10-Q: P4 TO_REVIEW (was ON_TRACK). 10-Q filed 2023-06-01, Item 2-Management's Discussion and Analysis of Financial Condition and Results of Operations, para 34: "We opened 17 new warehouses, including three relocations, in the first thirty-six weeks of 2023 and plan to open nine additional new warehouses in the remainder of fiscal 2023.". Confidence: medium. Suggested action: Re-read thesis assumption before next filing.
- 2024-03-07 8-K: P5 ON_TRACK (was TO_REVIEW). 8-K filed 2024-03-07, EX-99.1 part 1, para 6: "Total Company | 5.6% | 5.8% | 4.7% | 4.8%". Confidence: medium. Suggested action: No action needed.

## Status at the end of the window

- P1: ON_TRACK
- P2: ON_TRACK
- P3: ON_TRACK (starting status; no filing in the window bore on it)
- P4: TO_REVIEW
- P5: ON_TRACK

## Reading the cards

These notes summarise the agent's stored reasoning behind each card. We confirmed that every quote is in its filing. We did not re-check the calls against Costco's filings by hand.

- The two P5 quotes are rows from the comparable-sales table in Costco's earnings release. The four columns are the quarter, the quarter adjusted for gasoline prices and foreign exchange, the year to date, and the year to date adjusted. In May 2023 the adjusted figures were 3.5% for the quarter and 5.8% for the year to date. P5 expects mid single digits, so the agent called TO_REVIEW on the quarter while the year to date still held. In March 2024 the adjusted figures were 5.8% and 4.8%, and the pillar went back to ON_TRACK.
- P4: the 17 openings in 36 weeks included 3 relocations, so 14 were net new, and 9 more were planned. That is about 23 net for the year, under the 25 to 30 the thesis expects. By March 2024 the planned pace was back in range (about 28 net), but P4 stays TO_REVIEW because only 2 of the 13 net additions that fiscal year were outside the US, and the pillar also expects that share to grow. No card shows this second reason, because the status did not change.
- P3 shows ON_TRACK because that is where every pillar starts. None of the 16 filings said anything about a fee increase.
- The run made no INVALIDATED call, so the over-calling described in `reports/v1/results.md` did not occur on this thesis.
