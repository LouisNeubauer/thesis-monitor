# Demo: the Costco thesis, end to end

Sample input and output for the whole agent. The input is [our demo thesis](../../docs/examples/demo_thesis.md) on Costco, dated 2023-03-15, which we wrote for testing. The output below comes from replaying Costco's SEC filings from that date to 2024-03-15. Written by `scripts/run_demo.py` on 2026-12-06; models: claude-haiku-5-5.

Filings processed: 16 of 16. Assessments: 55. Cost: $0.14.

## Pillars proposed by the agent

The script approves the proposal as is; in the app the analyst edits or rejects pillars first. Only approved pillars are monitored.

| Pillar | Approval | Statement | Confirms if | Breaks if |
|---|---|---|---|---|
| P1 | approved | Membership renewal rates in the US and Canada stay around 90%, and paid membership keeps growing. | Reported US and Canada renewal rates stay near 90% and total paid members rise period over period in the earnings release or filings. | Reported US and Canada renewal rates fall meaningfully below the roughly 90% level, or total paid members decline year over year. |
| P2 | approved | Executive members' share of paid members keeps rising, because executive members pay a higher fee and spend more. | Reported executive member count or executive share of paid members increases in successive periods. | Reported executive member share of paid members stops rising or declines across successive periods. |
| P3 | approved | Management announces a membership fee increase within 18 months of March 15, 2023, since the last increase was in 2017 and increases have historically come about every five and a half years. | An announcement of a membership fee increase is disclosed by September 15, 2024. | No membership fee increase is announced by September 15, 2024. |
| P4 | approved | The company keeps opening roughly 25 to 30 net new warehouses a year, with a growing share outside the US. | Reported net new warehouse openings are roughly 25 to 30 per year, and the count of international warehouses rises as a share of the total. | Reported net new warehouse openings fall materially below the 25 to 30 per year range, or the company discloses a pause or reduction in its warehouse opening plans. |
| P5 | approved | Merchandise gross margin stays deliberately low and comparable sales excluding gasoline keep growing in the mid single digits. | Reported merchandise gross margin does not rise as a management objective, and comparable sales excluding gasoline grow in the mid single digit range. | Management discloses a plan to raise merchandise gross margin, or comparable sales excluding gasoline fall to low or negative growth. |

## What the analyst would have seen

Every alert card in date order. A card appears only when a status changes or the agent asks for a human look (marked review). Quotes are checked word for word against the filing.

- 2023-05-25 8-K (review): P4 review (UNCERTAIN, status INTACT): UNCERTAIN twice in a row. 8-K filed 2023-05-25. Suggested action: Read the cited section.
- 2023-06-01 10-Q: P4 WEAKENING (was INTACT). 10-Q filed 2023-06-01, Item 2-Management's Discussion and Analysis of Financial Condition and Results of Operations, para 7: "Net sales increased 2% to $52,604, driven by sales at 23 net new warehouses opened since the end of the third quarter of 2022;". Confidence: medium. Suggested action: Re-read thesis assumption before next filing.
- 2023-12-14 8-K: P5 WEAKENING (was INTACT). 8-K filed 2023-12-14, EX-99.1 part 1, para 6: "Total Company / 3.8% / 3.9%". Confidence: medium. Suggested action: Re-read thesis assumption before next filing.
- 2023-12-20 10-Q (review): P2 review (UNCERTAIN, status INTACT): a quote failed verification. 10-Q filed 2023-12-20. Suggested action: Read the cited section.
- 2023-12-20 10-Q: P5 INTACT (was WEAKENING). 10-Q filed 2023-12-20, Item 2-Management's Discussion and Analysis of Financial Condition and Results of Operations, para 11: "Comparable sales increased 4% in the first quarter of 2024 and were positively impacted by increases in shopping frequency, partially offset by a slight decrease in average ticket.". Confidence: medium. Suggested action: No action needed.

## Status at the end of the window

- P1: INTACT
- P2: INTACT
- P3: INTACT
- P4: WEAKENING
- P5: INTACT
