# Results: v1

Run id `eval-v1`, split `test`, written 2026-12-05 23:48 UTC. Models: claude-haiku-5-5, claude-opus-5-5.

Labels: AI jury (labels_final.csv), no human check. These numbers measure agreement with an AI jury, not with a human analyst (README, Deviations from the spec).

## Coverage

Only theses the agent finished are scored, for the agent and the baseline alike.

| Thesis | Filings processed by the agent | Filings in window | Scored |
|---|---|---|---|
| gddy_2023 | 15 | 15 | yes |
| nwsa_2023 | 260 | 260 | yes |
| ftre_2023 | 20 | 20 | yes |
| etsy_2024 | 11 | 11 | yes |
| penn_2024 | 12 | 12 | yes |

## Agent vs keyword baseline

| Metric | Agent | Keyword baseline |
|---|---|---|
| Agreement, raw labels | 72% | 29% |
| Kappa, raw labels | 0.58 | 0.01 |
| Agreement, running status | 75% | 29% |
| Kappa, running status | 0.61 | 0.01 |
| Recall on BROKEN, strict | 100% | 53% |
| Recall on BROKEN, lenient | 100% | 87% |
| False alerts per position-quarter | 0.95 | 1.25 |
| Alerts per position-quarter | 1.35 | 1.50 |
| Abstention (UNCERTAIN share) | 2% | n/a |
| Routing recall | 100% | n/a |
| Quotes verified | 100% | n/a |

Naive filing tracker: 317 alerts, 15.85 per position-quarter.

Floor to beat: a monitor that never alerts keeps every pillar INTACT and agrees with the jury's running status 49% of the time.

Running status carries the last status through NO_NEW_EVIDENCE and UNCERTAIN quarters. It is reported next to raw agreement because the jury used NO_NEW_EVIDENCE on 2 of 80 scored rows and the agent on 0.

## Cost

$21.33 over 625 model calls and 70 filings (49.8 s per filing).

## Confusion matrix (rows: jury label, columns: agent label)

| Jury \ Agent | INTACT | WEAKENING | BROKEN | NO_NEW_EVIDENCE | UNCERTAIN |
|---|---|---|---|---|---|
| INTACT | 32 | 5 | 2 | 0 | 0 |
| WEAKENING | 4 | 11 | 7 | 0 | 2 |
| BROKEN | 0 | 0 | 15 | 0 | 0 |
| NO_NEW_EVIDENCE | 0 | 2 | 0 | 0 | 0 |

## Failure log

| Category | Count |
|---|---|
| unverified_quote | 0 |
| missed_break | 0 |
| false_alert | 19 |
| routing_miss | 0 |
| over_abstention | 2 |
| hindsight_leakage | 21 |
| parse_failure | 0 |
| stale_evidence | 25 |
| schema_error | 0 |
| wrong_criterion | 0 |

Pillar acceptance: {'n': 20, 'approved': 20, 'edited': 0, 'rejected': 0, 'approved_rate': 1.0}.
