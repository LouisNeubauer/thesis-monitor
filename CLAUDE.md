# Keystone (package: thesis_monitor)
Spec: docs/spec.md. Follow its signatures and schemas exactly.

## Code layout
- Workstream A, data layer and evaluation: config, edgar_client, filings, parser, retrieval, verify, preview, compare, eval/, tests/, scripts/ingest.py, scripts/label_jury.py, scripts/make_results_chart.py, scripts/migrate_terms.py
- Workstream B, agent and app: llm, prompts, decompose, route, tools, assess, selfcheck, state, notable, monitor, app/, scripts/decompose_all.py, scripts/run_demo.py, scripts/build_demo_html.py, scripts/backfill_notable.py, docs/demo/
- CONTRIBUTING.md has the full code map. Run pytest and the offline scripts/check_*.py before opening a PR (GitHub runs them too).
- Shared: schemas.py, db.py, requirements.txt, README.md. Do not edit these unless the user explicitly asks.
Keep each change inside one workstream where possible. If a change is needed in the other
workstream, describe it in the pull request.

## Rules
- Never commit .env, data/, or *.db.
- All filing reads go through retrieval.py with an as_of date.
- Adding a package means adding it to requirements.txt in the same commit.
- Python beginner on the team: keep code simple, comment intent.
- Escape filing or model text with html.escape() before any unsafe_allow_html.
- README.md is a one-page summary (about 610 words; it prints on one US Letter page at 10pt). Put anything longer in docs/details.md.
- docs/demo/keystone.html is generated. Edit docs/demo/keystone.template.html, then run `python -m scripts.build_demo_html`.
- Statuses are ON_TRACK, TO_REVIEW and INVALIDATED in code and "on track", "to review" and "invalidated" in text. Say "pillar", not "reason to own the stock".

## Git
- Never commit or push to main. Before starting work: git checkout main && git pull,
  then create a branch named a/<task> (workstream A) or b/<task> (workstream B).
- Never change function signatures in schemas.py, db.py, or the stubs from docs/spec.md.
  If one seems wrong, stop and explain why.
- Before committing, show the user `git status` and `git diff --stat` and wait for approval.
- Never stage .env, data/, or *.db. Stage files by name, never `git add .` or `git add -A`.
- Push only the current branch, then open a PR with `gh pr create --fill`.
