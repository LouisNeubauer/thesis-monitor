# SPEC: AI labeling jury

Replaces hand labeling (docs/spec.md section 7) because there is no time for 2 × 96 human labels before Tue Dec 8.

## What to build

One script, `scripts/label_jury.py`, run from the repo root.

1. **Rows.** Every (thesis, pillar, quarter) for the 5 `test` theses in `data/private/eval/` (BLMN is `dev` and is skipped): 5 × 4 × 4 = 80 rows. Pillars come from `pillars_frozen.jsonl`.
2. **Evidence pack per row.** From that quarter's filings only (`quarter_of`): every section except the 8-K exhibit index (Item 9.01), cut into paragraph chunks and ranked by matches on the pillar's frozen `baseline_keywords` plus its approved `keywords`, capped at about 3,000 words. 8-K Items 1.01, 1.02 and 5.02 are always included. NWSA's routine buyback 8-Ks are left out. Company names, tickers and brands in `mask_terms` are replaced with `[COMPANY]`.
3. **Three judges on `claude-sonnet-5-5`** (the agent uses Opus and Haiku). Personas: skeptical short seller, buy-side portfolio manager, forensic accountant. Each one sees only the masked pillar (statement, confirms_if, breaks_if) and the evidence pack. No agent prompts or outputs, no other quarters. Each returns a label (INTACT, WEAKENING, BROKEN, NO_NEW_EVIDENCE), the evidence accession and one short quote, through `llm.call_structured`, so every call is logged in `llm_calls`.
4. **Vote.** 3/3 or 2/3 agreement gives the jury label. A 3-way split, or a 2/3 vote where the third judge says BROKEN, goes to the human queue.
5. **Human queue.** `human_queue.csv` holds every disputed row plus 15 random rows the jury agreed on (fixed seed). Its columns match `label_template.csv`, plus the evidence pack path. Nicolas and Louis split it.
6. **Merge.** `--merge` writes `labels_final.csv`: human labels where given, jury labels otherwise. It also prints the jury-vs-human agreement on the 15 audit rows.

Update, Dec 5: steps 5 and 6 were built but not used, because no human labeling was done. `--merge --jury-only` writes `labels_final.csv` from the jury alone. The 6 disputed rows, all 2-of-3 votes where the third judge said BROKEN, take the majority label. The human queue and the 15-row audit are not used, so the jury's accuracy against humans is unknown.

Outputs go to `data/private/eval/jury/` (gitignored): `packs/`, `votes.csv`, `jury_labels.csv`, `human_queue.csv`.

Budget: stops at $15 of spend for the run (`run_cost`). Reruns skip rows whose votes are already saved.

## Out of scope

- `eval/run_eval.py` (built separately; see `docs/run_eval_spec.md`).
- Rule-based labels from reported numbers or 8-K events.
- Judges from other providers.
- Labeling the `dev` thesis.

## How we'll check it works

1. Offline check `scripts/check_jury.py` (no API calls): masking removes every `mask_terms` entry from a pack, evidence stays inside the quarter, voting and queue rules on hand-made votes, and the merge output loads with `eval.dataset.load_labels`.
2. Smoke run on Haiku for 2 rows (`--limit 2 --model claude-haiku-5-5`): valid votes saved, costs logged.
3. Full run on Sonnet: 240 votes, cost under $15, queue size reported.
4. `--merge --jury-only` writes 80 rows, all marked `jury`, that load with `eval.dataset.load_labels`.

## Must be disclosed

docs/details.md, "Deviations from the spec": every label comes from the AI jury's majority vote, with no human check. The evidence packs use keyword ranking, so evidence without those keywords can be missed.
