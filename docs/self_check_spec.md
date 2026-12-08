# Self-check spec: the agent re-checks its own weak verdicts

Today a verdict with weak evidence gets a "needs review" card asking the analyst to read the cited section and judge it. This change removes that human judging step. The agent re-checks the verdict itself before the status moves. Pillar approval, agree/disagree feedback and analyst/PM notes stay as they are.

## What to build

1. Two pieces.
   - `state.check_reasons(conn, pillar_uid, a, vq, filing, run_id, parse_quality) -> list[str]`: the escalation rules that `state.apply_assessment` used to apply, moved into their own function. It shares the rule-1 logic with `apply_assessment` instead of copying it. A self-check runs if any of these hold: verdict INVALIDATED; a status change at low confidence; a quote failed verification or is under 15 characters; UNCERTAIN on this pillar twice in a row; a 10-K/10-Q that fell back to chunk parsing.
   - `selfcheck.self_check(pillar, current_status, filing, a, vq, reasons, sections, prior_block, run_id) -> Assessment`: one structured call on `MODEL_STRONG` (a reviewer should be at least as strong as the model it checks). It sees the pillar, the verdict, the rationale, each quote with its verification result, the reasons it was flagged, and the cited sections' text within `EXCERPT_WORD_BUDGET` (the routed sections if none of this filing's sections are cited). It returns a full `Assessment`: the same verdict if it holds, or a revised one. The prompt reuses the verdict definitions from the assess prompt word for word.
2. `monitor.process_filing`: assess, verify, and if `check_reasons` is not empty, self-check, then verify the revised quotes and apply. The self-check sees this filing's cited sections, any earlier section the verdict quoted (a trend verdict's comparison figure, read with the same point-in-time bound) and the prior assessments the assessor saw. It may confirm or change the verdict. A changed verdict that would move the status but is itself weak by `check_reasons` (ignoring parse quality, which is about the filing) is held as UNCERTAIN, so two disagreeing weak answers move nothing. The assessor's full first answer is kept in the trace entry, `verdict_raw` keeps its verdict, and the outcome goes on the alert's `reason` when the status changes. One self-check per pillar per filing, no loop. If the self-check call fails, the pillar is recorded as an `assess_error`, as any assessment failure is today.
3. `state.apply_assessment` keeps its spec signature. It no longer writes review cards: an alert is written only when the status changes. `needs_review` is always 0 and `alerts.reason` stores the self-check outcome (for example `["self-check: confirmed INVALIDATED"]`). The DB schema in `db.py` is unchanged.
4. A 10-K/10-Q with no parsed sections no longer sends a review card. The failure is logged to `failures` as today, the run prints a warning, and the status carries forward.
5. The app (review count and `*` marker), `run_demo.py` and `build_demo_html.py` stop showing review requests. The demo page template keeps working with old data.
6. Docs: README, `docs/details.md`, `docs/spec.md` (sections 4.1 and 6.3, escalation rules) and CONTRIBUTING describe the self-check. The fixes from PR #34 are folded in, minus its line saying the analyst steps were never tested. That PR gets closed.

## Out of scope

- Rerunning the evaluation or the demo. The v1 numbers stay, labelled as coming from the version before the self-check. A rerun would cost about $24 (v1's $21.33 plus about $2.70 of self-checks: 39 flagged assessments at about $0.07 each).
- Removing pillar approval, feedback or notes.
- Changing `db.py`, `schemas.py` or the alert `kind` values.

## How we check it works

- Offline, with a faked model: `pytest` and all 7 `scripts/check_*.py` pass. `check_state` and `check_monitor` gain cases showing that a flagged verdict triggers exactly one self-check, a confirmed INVALIDATED moves the status, a downgrade to UNCERTAIN does not, and no `review` alert is ever written.
- One smoke test on real filings: `scripts/smoke_selfcheck.py` runs one flagged assessment from the local DB through the self-check with `MODEL_STRONG=claude-haiku-5-5` (cheap while building), under a $2 cap, and checks that it returns a valid `Assessment` whose quotes verify.
- `/code-review` on the branch before the PR.

## Phases

1. `selfcheck.py`, the monitor and state changes, and the offline checks. Checkpoint.
2. App and demo-script cleanup, then the smoke test. Checkpoint.
3. Docs, the PR #34 fold-in, code review, then open the PR. Checkpoint.
