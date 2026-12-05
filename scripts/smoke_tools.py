"""Smoke test: the API accepts the tool specs from tools.make_tools, and Haiku calls one
of them with arguments the handler can run. retrieval.py is stubbed (Workstream A).
Run from the repo root:  .venv/bin/python -m scripts.smoke_tools
"""
import json
import os
import sys
import tempfile
import types

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "smoke.db")  # before imports

import anthropic

import thesis_monitor.retrieval as _R  # noqa: E402  real module; fake only the DB readers
vars(_R).update(
    filings_for=lambda *a: [],
    search_sections=lambda *a: [{"section_id": "a1:10Q-P1-I2", "form": "10-Q", "filing_date": "2023-05-25",
                                 "title": "MD&A", "snippet": "Our renewal rate was 92.7% in the U.S. and Canada."}],
    get_section=lambda *a: (_ for _ in ()).throw(KeyError(a[1])))

from thesis_monitor import config, db  # noqa: E402
from thesis_monitor.tools import make_tools  # noqa: E402

conn = db.connect()
db.init_db(conn)  # real empty tables, so whichever tool Haiku picks can run
specs, handlers = make_tools(conn, cik="0000909832", as_of="2023-06-01",
                             run_id="smoke", pillar_uid_prefix="t1:")
resp = anthropic.Anthropic().messages.create(
    model=config.MODEL_FAST, max_tokens=500, tools=specs, tool_choice={"type": "any"},
    messages=[{"role": "user", "content": (
        "Pillar P1: Costco's US and Canada membership renewal rate stays near 90%. "
        "Find the renewal rate in the company's earlier filings.")}],
)
uses = [b for b in resp.content if b.type == "tool_use"]
assert uses, resp.content
for u in uses:
    assert u.name in handlers, u.name
    result = handlers[u.name](**u.input)
    print(f"{u.name}({json.dumps(u.input)}) -> {json.dumps(result)[:200]}")
print(f"tokens in={resp.usage.input_tokens} out={resp.usage.output_tokens}")
print("SMOKE TEST PASSED")
