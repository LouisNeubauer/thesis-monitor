"""Offline check (no API calls) for llm.run_tool_loop, assess.build_excerpts and the
prompt assess.assess builds. The API client and retrieval.py are faked.
Run from the repo root:  .venv/bin/python -m scripts.check_assess
"""
import os
import sys
import tempfile
import types
from types import SimpleNamespace as NS

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "check.db")  # before imports

from contextlib import closing  # noqa: E402

import anthropic  # noqa: E402

import thesis_monitor.retrieval as _R  # noqa: E402  real module; fake only the DB readers
vars(_R).update(
    filings_for=lambda *a: [], search_sections=lambda *a: [{"section_id": "s1"}],
    get_section=lambda *a: (_ for _ in ()).throw(KeyError(a[1])))

from thesis_monitor import assess as amod, db, llm  # noqa: E402
from thesis_monitor.schemas import Assessment, FilingRecord, Pillar, Section  # noqa: E402

with closing(db.connect()) as c:
    db.init_db(c)

VALID = {"pillar_id": "P1", "verdict": "ON_TRACK", "confidence": "high", "criteria_met": "confirms_if",
         "rationale": "Renewal rate held.", "quotes": [{"section_id": "s1", "text": "92.7%"}]}


def tool_use(name, inp, i):
    return NS(type="tool_use", id=f"tu{i}", name=name, input=inp)


class FakeClient:
    """Replays scripted replies and records what was sent."""
    def __init__(self, script):
        self.script, self.sent = list(script), []
        self.messages = self

    def create(self, **kw):
        self.sent.append(kw)
        return NS(content=self.script.pop(0), usage=NS(input_tokens=10, output_tokens=5), stop_reason="x")


def run(script, max_tool_calls=4):
    fake = FakeClient(script)
    real, anthropic.Anthropic = anthropic.Anthropic, lambda: fake
    try:
        calls = []
        handlers = {"search_sections": lambda **kw: calls.append(kw) or [{"section_id": "s1"}, {"section_id": "s2"}],
                    "get_section": lambda section_id: {"error": "nope"}}
        out = llm.run_tool_loop("assess", "m", "sys", "user", [{"name": "search_sections"}], handlers,
                                "submit_assessment", Assessment, max_tool_calls, "run1")
        return out, fake, calls
    finally:
        anthropic.Anthropic = real


# 1) tool call -> text only (nudge) -> invalid submit (error back) -> valid submit
(a, trace), fake, calls = run([
    [tool_use("search_sections", {"query": "renewal rate"}, 1)],
    [NS(type="text", text="I think it is on track.")],
    [tool_use("submit_assessment", {**VALID, "verdict": "MAYBE"}, 2)],
    [tool_use("submit_assessment", VALID, 3)],
])
assert isinstance(a, Assessment) and a.verdict == "ON_TRACK"
assert trace == [{"tool": "search_sections", "args": {"query": "renewal rate"}, "n_results": 2}], trace
assert calls == [{"query": "renewal rate"}]
sent = fake.sent[-1]
assert [t["name"] for t in sent["tools"]] == ["search_sections", "submit_assessment"]
assert "tool_choice" not in sent, "Opus 5.5 rejects forced tool_choice"
msgs = sent["messages"]
assert msgs[4]["content"] == "Call submit_assessment now with your final answer.", msgs[4]
err = msgs[6]["content"][0]
assert err["is_error"] and "Invalid submit_assessment" in err["content"] and err["tool_use_id"] == "tu2"
with closing(db.connect()) as c:
    assert c.execute("SELECT COUNT(*) FROM llm_calls WHERE run_id='run1' AND ok=1").fetchone()[0] == 4
print("run_tool_loop happy path: OK")

# 2) budget: 1 call allowed, model asks for 3 in one turn; error results don't count as results
(a, trace), fake, calls = run([
    [tool_use("get_section", {"section_id": "x"}, 1), tool_use("search_sections", {"query": "a"}, 2),
     tool_use("nonexistent", {}, 3)],
    [tool_use("submit_assessment", VALID, 4)],
], max_tool_calls=1)
results = fake.sent[1]["messages"][2]["content"]
assert trace == [{"tool": "get_section", "args": {"section_id": "x"}, "n_results": 0}], trace
assert results[0]["is_error"] and "Tool budget used up" in results[1]["content"] and results[1]["is_error"]
assert calls == [] and "Tool budget" in results[2]["content"]
print("run_tool_loop budget: OK")

# 3) bad argument names come back as an error, not a crash; 4) never submitting raises
(a, trace), fake, _ = run([[tool_use("get_section", {"wrong": 1}, 1)], [tool_use("submit_assessment", VALID, 2)]])
assert "bad arguments" in fake.sent[1]["messages"][2]["content"][0]["content"]
try:
    run([[NS(type="text", text="no")]] * 10, max_tool_calls=2)
    raise AssertionError("should raise")
except ValueError as e:
    assert "no valid submit_assessment" in str(e)

# Review fixes: empty reply gets a placeholder; after the budget only submit is offered;
# a TypeError inside a handler is a real bug and must propagate.
(a, trace), fake, _ = run([[], [tool_use("search_sections", {"query": "q"}, 1)],
                           [tool_use("submit_assessment", VALID, 2)]], max_tool_calls=1)
m = fake.sent[-1]["messages"]
assert m[1]["content"] == [{"type": "text", "text": "(no reply)"}], m[1]
assert [t["name"] for t in fake.sent[1]["tools"]] == ["search_sections", "submit_assessment"]
assert [t["name"] for t in fake.sent[2]["tools"]] == ["submit_assessment"], "budget used: submit only"
assert fake.sent[0]["max_tokens"] == 8000
fake = FakeClient([[tool_use("search_sections", {"query": "q"}, 1)]])
real, anthropic.Anthropic = anthropic.Anthropic, lambda: fake
try:
    llm.run_tool_loop("assess", "m", "s", "u", [], {"search_sections": lambda query: None < 1},
                      "submit_assessment", Assessment, 4, "run1")
    raise AssertionError("handler bug should propagate")
except TypeError as e:
    assert "not supported" in str(e)
finally:
    anthropic.Anthropic = real
print("run_tool_loop errors: OK")

# --- build_excerpts ---
P = Pillar(pillar_id="P1", statement="s", confirms_if="c", breaks_if="b", evidence_sources=[],
           keywords=["renewal rate"])


def sec(sid, text):
    return Section(section_id=sid, accession="a", form="10-Q", filing_date="2023-05-25", code=sid,
                   title=f"T{sid}", text=text, word_count=len(text.split()))


small = sec("s1", "Para one.\n\nOur renewal rate was 92.7%.")
assert amod.build_excerpts([small], P, 100) == "[s1] Ts1\nPara one.\n\nOur renewal rate was 92.7%."
paras = [f"filler {i} " + "x " * 20 for i in range(10)]
paras[2], paras[7] = "The renewal rate was 92.7%.", "Renewal rate in Canada was 91%."
big = sec("s2", "\n\n".join(paras))
out = amod.build_excerpts([big], P, 120)  # section is ~180 words, so it must be cut
body = out.split("\n", 1)[1].split("\n\n")
assert body == [paras[1], paras[2], paras[3], "[...]", paras[6], paras[7], paras[8]], body  # neighbors + gap
assert len(amod.build_excerpts([big], P, 50).split()) <= 52  # budget holds (+ tag/title)
none = sec("s3", "word " * 500)  # no keyword at all: opening words instead
assert len(amod.build_excerpts([none], P, 40).split("\n", 1)[1].split()) == 40
assert amod.build_excerpts([small, big], P, 10).startswith("[s1]") and "[s2]" not in amod.build_excerpts([small, big], P, 5)
assert amod.build_excerpts([], P, 100) == "(no excerpts)"
# Review fixes: a too-big keyword paragraph is windowed around the keyword, not skipped
huge = sec("s4", "intro " * 100 + "\n\n" + "pad " * 3000 + "The renewal rate was 92.7%. " + "pad " * 3000 + "\n\n" + "outro " * 100)
out = amod.build_excerpts([huge], P, 500)
assert "renewal rate was 92.7%" in out and len(out.split()) <= 505, len(out.split())
one = sec("s5", "pad " * 7500 + "Renewal rate was 91%. " + "pad " * 1500)  # one giant paragraph
assert "Renewal rate was 91%" in amod.build_excerpts([one], P, 6000)
# a long section with no hits goes after the one with hits, even if routed first
risk, mda = sec("risk", "risk " * 7000), sec("mda", "The renewal rate was 92.7%.")
out = amod.build_excerpts([risk, mda], P, 6000)
assert out.startswith("[mda]") and "[risk]" in out, out[:80]
print("build_excerpts: OK")

# --- assess(): prompt contents, tool binding, pillar_id override ---
thesis_md = os.path.join(tmp, "t.md")
with open(thesis_md, "w") as f:
    f.write("word " * 1000)
seen = {}


def fake_loop(**kw):
    seen.update(kw)
    return Assessment(**{**VALID, "pillar_id": "P9"}), [{"tool": "x"}]


real_loop, amod.llm.run_tool_loop = amod.llm.run_tool_loop, fake_loop
filing = FilingRecord(accession="acc1", cik="1", form="10-Q", filing_date="2023-05-25", primary_doc="x")
with closing(db.connect()) as c:
    row = {"thesis_id": "t1", "ticker": "COST", "cik": "1", "thesis_date": "2023-01-01", "text_path": thesis_md}
    a, trace = amod.assess(c, row, P, "ON_TRACK", filing, [small], "run2")
amod.llm.run_tool_loop = real_loop
assert a.pillar_id == "P1" and trace == [{"tool": "x"}]
assert "Today's date for this task is 2023-05-25" in seen["system"]
u = seen["user"]
assert "Thesis summary: " + "word " * 299 + "word\n" in u and "word " * 301 not in u
assert "Current status: ON_TRACK" in u and "(none)" in u and "[s1] Ts1" in u and "10-Q filed 2023-05-25, accession acc1" in u
assert seen["terminal_tool"] == "submit_assessment" and seen["max_tool_calls"] == 4 and seen["output_model"] is Assessment
assert [t["name"] for t in seen["tools"]] == ["search_sections", "get_section", "get_prior_assessments"]
# Same-day later accession is hidden from the tools (spec 5)
from thesis_monitor import tools as tmod  # noqa: E402
hs = {"search_sections": lambda query, form_types=None, max_results=5: [
          {"section_id": "acc0:X", "filing_date": "2023-05-20"}, {"section_id": "acc0:Y", "filing_date": "2023-05-25"},
          {"section_id": "acc2:Z", "filing_date": "2023-05-25"}],
      "get_section": lambda section_id, max_words=3000: {"section_id": section_id, "title": "t",
                                                           "filing_date": "2023-05-25", "text": "x"}}
amod._hide_later_same_day(hs, filing)  # filing is acc1, 2023-05-25
assert [r["section_id"] for r in hs["search_sections"](query="q")] == ["acc0:X", "acc0:Y"]
assert "error" in hs["get_section"](section_id="acc2:Z") and "error" not in hs["get_section"](section_id="acc1:Z")
import inspect  # noqa: E402
assert list(inspect.signature(hs["get_section"]).parameters) == ["section_id", "max_words"]
print("assess(): OK")
print("CHECK PASSED")
