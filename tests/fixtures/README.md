# Test fixtures

Real SEC filings, downloaded from EDGAR and committed unchanged. They are
public documents, so they are safe to keep in the repo (unlike anything under
`data/`, which is gitignored).

| File | Form | Accession | Filed |
|---|---|---|---|
| `10q_aapl_2024-05-03.htm` | 10-Q | `0000320193-24-000069` | 2024-05-03 |
| `8k_aapl_2024-05-02.htm` | 8-K (items 2.02, 9.01) | `0000320193-24-000067` | 2024-05-02 |
| `8k_aapl_2024-05-02_ex99-1.htm` | EX-99.1 to the above | `0000320193-24-000067` | 2024-05-02 |

Why these three:

- The 10-Q is the accession the spec uses in its own section-ID example
  (`0000320193-24-000069:10Q-P2-I2`).
- Its Part II Item 2 contains a share-repurchase table, so it exercises table
  flattening and can test a realistic "management keeps buying back stock"
  pillar.
- Its item headings appear twice (table of contents, then the real section),
  which is the duplicate-heading case `split_sections` has to handle.
- The 8-K is an earnings release, so the numbers are in EX-99.1 rather than in
  the 8-K body -- the case `download_filing` has to get right.

Source URLs are under
`https://www.sec.gov/Archives/edgar/data/320193/<accession-no-dashes>/`.
