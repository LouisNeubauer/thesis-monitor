"""Smoke test for llm.call_structured: one real call to the fast model (Haiku), then
check the answer validates and a row landed in llm_calls.
Run from the repo root:  .venv/bin/python -m scripts.smoke_llm
"""
import os
import tempfile

# Use a throwaway DB so test rows never land in data/thesis_monitor.db. Must be set before imports.
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "smoke.db")

from contextlib import closing  # noqa: E402

from pydantic import BaseModel, Field  # noqa: E402

from thesis_monitor import config, db, llm  # noqa: E402


class Pillars(BaseModel):
    pillars: list[str] = Field(min_length=3, max_length=5)


run_id = db.new_run_id("smoke")
result = llm.call_structured(
    step="smoke",
    model=config.MODEL_FAST,
    system="You split an investment thesis into the specific beliefs it rests on.",
    user=("Thesis: ACME Corp is undervalued because recurring software revenue is growing "
          "past 50% of sales, margins are expanding, and management is buying back shares. "
          "Return 3 to 5 short pillars."),
    tool_name="submit_pillars",
    output_model=Pillars,
    run_id=run_id,
)
assert isinstance(result, Pillars) and 3 <= len(result.pillars) <= 5, result
print("pillars:", result.pillars)

with closing(db.connect()) as conn:
    rows = conn.execute("SELECT * FROM llm_calls WHERE run_id = ?", (run_id,)).fetchall()
ok_rows = [r for r in rows if r["ok"] == 1]
assert ok_rows and ok_rows[-1]["input_tokens"] > 0 and ok_rows[-1]["latency_ms"] > 0, [dict(r) for r in rows]
r = ok_rows[-1]
print(f"llm_calls: {len(rows)} row(s); model={r['model']} in={r['input_tokens']} "
      f"out={r['output_tokens']} latency={r['latency_ms']}ms")
print("SMOKE TEST PASSED")
