# SPEC: eval/run_eval.py

The one command from docs/spec.md section 7. It ties together the pieces that already exist (`monitor.run_timeline`, `eval/baseline.py`, `eval/metrics.py`, `eval/failures.py`) and writes the report.

```bash
python -m eval.run_eval --split test --run-name v1 [--budget 30] [--baseline-only] [--limit N]
```

## What it does

1. Loads the split's theses, the frozen pillars and `labels_final.csv` (AI-jury labels, see Deviations from the spec in docs/details.md).
2. Ingests a thesis's filings if none are stored for its window.
3. Unless `--baseline-only`, runs `monitor.run_timeline` per thesis to `window_end` under run id `eval-<run-name>`. Reruns resume where they stopped. One USD cap covers the whole run (default $30). A thesis that does not finish is reported as incomplete, never silently scored as finished.
4. Agent quarter labels come from `metrics.agent_quarter_labels`. A pillar-quarter the agent never assessed is NO_NEW_EVIDENCE (spec section 7).
5. Runs the keyword baseline and the naive filing tracker.
6. Metrics for agent and baseline: raw agreement and kappa; **status agreement**, where NO_NEW_EVIDENCE and UNCERTAIN carry the previous status forward (added because the jury almost never says NO_NEW_EVIDENCE); confusion matrix; recall on BROKEN; false alerts; alert volume. Agent only: abstention, routing recall, quote verification, cost and latency. Also pillar acceptance.
7. Failure log via `failures.detect_all`. Its earlier automatic findings for the same run are replaced, so a rerun doesn't double count.
8. Writes `reports/<run-name>/`: `results.md`, `metrics.json`, `confusion.csv`, `per_item.csv`, `failures.csv`. The first three are committed for run v1. `per_item.csv` and `failures.csv` stay local, because they tie rows and quotes to the private pillars.

Model choice follows `.env` (`MODEL_STRONG`, `MODEL_FAST`). A smoke run on Haiku sets `MODEL_STRONG=claude-haiku-5-5` in the environment.

## Out of scope

`--mask` (masked-ablation rerun), manual failure tagging (`wrong_criterion`), changes to `metrics.py`, `baseline.py` or `failures.py`.

## How we'll check it works

1. `scripts/check_run_eval.py`, offline: status agreement and per-item rows on hand-made labels.
2. Smoke run: `MODEL_STRONG=claude-haiku-5-5 python -m eval.run_eval --run-name smoke-haiku --limit 1 --budget 1` writes all five report files.
3. Full run: `--run-name v1 --budget 30` on Opus. All 5 test theses finish under $30, or results.md says which did not.
