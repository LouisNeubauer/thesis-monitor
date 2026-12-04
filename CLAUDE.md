# Thesis Monitor
Spec: docs/spec.md. Follow its signatures and schemas exactly.

## Ownership
- Workstream A (Louis): config, edgar_client, filings, parser, retrieval, verify, eval/, tests/, scripts/ingest.py
- Workstream B (Nicolas): llm, prompts, decompose, route, tools, assess, state, monitor, app/, scripts/decompose_all.py
- Shared: schemas.py, db.py, requirements.txt, README.md. Do not edit these unless the user explicitly asks.
Only edit files in the current user's workstream. If a change is needed in the other
workstream, stop and describe it instead of making it.

## Rules
- Never commit .env, data/, or *.db.
- All filing reads go through retrieval.py with an as_of date.
- Adding a package means adding it to requirements.txt in the same commit.
- Python beginner on the team: keep code simple, comment intent.

## Git
- Never commit or push to main. Before starting work: git checkout main && git pull,
  then create a branch named a/<task> (Louis) or b/<task> (Nicolas).
- Never change function signatures in schemas.py, db.py, or the stubs from docs/spec.md.
  If one seems wrong, stop and explain why.
- Before committing, show the user `git status` and `git diff --stat` and wait for approval.
- Never stage .env, data/, or *.db. Stage files by name, never `git add .` or `git add -A`.
- Push only the current branch, then open a PR with `gh pr create --fill`.
