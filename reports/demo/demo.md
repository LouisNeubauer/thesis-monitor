# Demo: the Costco thesis, end to end

Sample input and output for the whole agent. The input is [our demo thesis](../../docs/examples/demo_thesis.md) on Costco, dated 2023-03-15, which we wrote for testing. The output below comes from replaying Costco's SEC filings from that date to 2024-03-15. Written by `scripts/run_demo.py` on 2026-12-06; models: claude-opus-5-5, claude-haiku-5-5.

Filings processed: 16 of 16. Assessments: 53. Cost: $4.14.

## Pillars proposed by the agent

The script approves the proposal as is; in the app the analyst edits or rejects pillars first. Only approved pillars are monitored.

| Pillar | Approval | Statement | Confirms if | Breaks if |
|---|---|---|---|---|
| P1 | approved | Membership renewal rates in the US and Canada hold around 90% and paid memberships keep growing as new warehouses open, keeping membership fee income growing. | Filings report US and Canada renewal rate around 90% and paid member count and membership fee revenue rising period over period. | Reported US and Canada renewal rate falls meaningfully below roughly 90%, or paid members or membership fee revenue decline. |
| P2 | approved | Executive membership penetration (share of paid members who are Executive members) keeps rising. | Reported Executive member count grows and its share of paid members increases versus prior periods. | Executive member share of paid members flattens or declines. |
| P3 | approved | Management announces a membership fee increase within roughly 18 months of the thesis date (by about September 2024). | An 8-K, earnings release, or 10-Q/10-K discloses an increase in the annual membership fee announced by about September 2024. | No fee increase is disclosed by about September 2024, or management states it is deferring a fee increase. |
| P4 | approved | Unit growth continues at roughly 25 to 30 net new warehouses a year, with a growing share outside the US. | Filings disclose net new warehouse openings and plans in the 25 to 30 per year range, with a rising portion in international markets. | Net new warehouse openings or plans fall below about 25 per year, or international expansion is curtailed. |
| P5 | approved | Merchandise gross margin is kept deliberately low (not raised by management) while comparable sales excluding gas grow in the mid single digits. | Core merchandise gross margin stays flat or low and comparable sales excluding gasoline grow mid single digits. | Management raises merchandise margins as a strategy, or comparable sales excluding gas fall to low single digits or negative. |

## What the analyst would have seen

Every alert card in date order. A card appears only when a status changes or the agent asks for a human look (marked review). Quotes are checked word for word against the filing.

- 2023-05-25 8-K: P5 WEAKENING (was INTACT). 8-K filed 2023-05-25, EX-99.1 part 1, para 6: "Total Company / 0.3% / 3.5% / 4.0% / 5.8%". Confidence: medium. Suggested action: Re-read thesis assumption before next filing.
- 2023-06-01 10-Q: P4 WEAKENING (was INTACT). 10-Q filed 2023-06-01, Item 2-Management's Discussion and Analysis of Financial Condition and Results of Operations, para 34: "We opened 17 new warehouses, including three relocations, in the first thirty-six weeks of 2023 and plan to open nine additional new warehouses in the remainder of fiscal 2023.". Confidence: medium. Suggested action: Re-read thesis assumption before next filing.
- 2024-03-07 8-K: P5 INTACT (was WEAKENING). 8-K filed 2024-03-07, EX-99.1 part 1, para 6: "Total Company / 5.6% / 5.8% / 4.7% / 4.8%". Confidence: medium. Suggested action: No action needed.

## Status at the end of the window

- P1: INTACT
- P2: INTACT
- P3: INTACT
- P4: WEAKENING
- P5: INTACT
