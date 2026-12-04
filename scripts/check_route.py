"""Offline check (no API calls) for route.py: keyword counting, section table,
and cleanup + recall backstop of the model's answer.
Run from the repo root:  .venv/bin/python -m scripts.check_route
"""
from thesis_monitor import route as rmod
from thesis_monitor.schemas import FilingRecord, Pillar, Route, Section


def section(code: str, text: str) -> Section:
    return Section(section_id=f"acc:{code}", accession="acc", form="10-Q",
                   filing_date="2023-05-25", code=code, title=code, text=text,
                   word_count=len(text.split()))


def pillar(pid: str, keywords: list[str]) -> Pillar:
    return Pillar(pillar_id=pid, statement=pid, confirms_if="c", breaks_if="b",
                  evidence_sources=[], keywords=keywords)


# keyword_hits: case-insensitive, whole words/phrases only
kh = lambda text, kws: rmod.keyword_hits(section("X", text), kws)  # noqa: E731
assert kh("Renewal rate rose. renewal RATE held.", ["renewal rate"]) == 2
assert kh("membership fees and fee", ["fee"]) == 1  # not inside "fees"
assert kh("C++ and S&P 500", ["S&P 500", ""]) == 1  # regex chars escaped, blanks skipped
assert kh("Sales in the U.S. rose 10% and C++ grew", ["U.S.", "10%", "C++"]) == 3  # punctuation at the edges
assert kh("the U.S.A. market", ["U.S."]) == 0  # still whole-token

secs = [
    section("MDA", "Membership fee income rose. Renewal rate 90.5%. Renewal rate in US " * 2),
    section("RISK", "word " * 200),
    section("REPO", "We repurchased shares. Share repurchases totaled $200 million."),
    section("EX99", "Renewal rate. Renewal rate. Renewal rate. Executive members grew."),
]
P1 = pillar("P1", ["renewal rate", "membership fee"])
P2 = pillar("P2", ["executive members"])
P3 = pillar("P3", ["repurchased", "repurchases"])
pillars = [P1, P2, P3]

table = rmod.build_section_table(secs, pillars).splitlines()
assert len(table) == 4
assert table[0].startswith("acc:MDA | MDA | ") and "P1:6" in table[0], table[0]
assert " | - | " in table[1] and len(table[1].split(" | ")[-1].split()) == 120, "opening capped at 120 words"
print("keyword hits + section table: OK")

# Model answer: P1 touched with a made-up id and a duplicate, P2 says untouched, P3 missing,
# plus a route for a pillar that does not exist.
model = [
    Route(pillar_id="P1", touched=True, section_ids=["acc:EX99", "acc:FAKE", "acc:EX99"], reason="r1"),
    Route(pillar_id="P2", touched=False, section_ids=[], reason="r2"),
    Route(pillar_id="P9", touched=True, section_ids=["acc:MDA"], reason="ghost"),
]
out = rmod._clean_and_backstop(model, secs, pillars)
assert [r.pillar_id for r in out] == ["P1", "P2", "P3"], "one route per real pillar, in order"
r1, r2, r3 = out
assert r1.touched and r1.section_ids == ["acc:EX99", "acc:MDA"], r1  # model pick first, backstop adds MDA (6 hits)
assert "backstop added acc:MDA" in r1.reason
assert not r2.touched and r2.section_ids == [], r2  # 1 hit < 3: stays untouched
assert not r3.touched and r3.reason == "not returned by router", r3  # 2 hits < 3

# Backstop flips an untouched pillar, and never exceeds 4 sections
many = [section(f"S{i}", "repurchases " * (3 + i)) for i in range(6)]
r = rmod._clean_and_backstop([Route(pillar_id="P3", touched=False, reason="none")], many, [P3])[0]
assert r.touched and r.section_ids == ["acc:S5", "acc:S4", "acc:S3", "acc:S2"], r  # most hits first
# A listed section counts as touched even if the model said touched=False
r = rmod._clean_and_backstop([Route(pillar_id="P2", touched=False, section_ids=["acc:RISK"], reason="x")], secs, [P2])[0]
assert r.touched and r.section_ids == ["acc:RISK"], r

# Review fixes: odd pillar ids, duplicate entries, bare section codes, >4 ids, touched with no usable id
RO = rmod.RouteOut
out = rmod._clean_and_backstop([
    RO(pillar_id="pillar 1", touched=True, section_ids=["EX99"], reason="a"),       # bare code
    RO(pillar_id=" P1", touched=False, section_ids=["acc:REPO"], reason="b"),       # duplicate entry
    RO(pillar_id="p2", touched=True, section_ids=["nonsense"], reason="c"),         # no usable id
    RO(pillar_id="P3", touched=True, section_ids=[f"acc:S{i}" for i in range(6)], reason="d"),
], secs + many, pillars)
r1, r2, r3 = out
assert r1.section_ids[:2] == ["acc:EX99", "acc:REPO"] and "a / b" in r1.reason, r1
assert r2.touched and r2.section_ids == ["acc:EX99"], r2  # falls back to the section with a P2 hit
assert r3.section_ids == ["acc:S0", "acc:S1", "acc:S2", "acc:S3"], r3  # 6 ids trimmed to 4, no failure
rmod.Routes(routes=[RO(pillar_id="P1", touched=True, section_ids=list("abcdef"), reason="x")])  # validates
bad_title = section("T", "x")
bad_title.title = "Item 7 | MD&A\nPart 2"
assert rmod.build_section_table([bad_title], [P1]).split(" | ")[1] == "Item 7 / MD&A Part 2"
print("cleanup + backstop: OK")

# route() end to end with the LLM call stubbed: check the prompt it builds
seen = {}
def fake_call(**kw):
    seen.update(kw)
    return rmod.Routes(routes=[rmod.RouteOut(pillar_id="P1", touched=True, section_ids=["acc:MDA"], reason="r")])
real, rmod.llm.call_structured = rmod.llm.call_structured, fake_call
filing = FilingRecord(accession="acc", cik="1", form="8-K", filing_date="2023-05-25",
                      items=["2.02", "9.01"], primary_doc="x.htm")
out = rmod.route(filing, secs, pillars, run_id="r")
rmod.llm.call_structured = real
assert "8-K items: 2.02, 9.01" in seen["user"] and "P2: P2" in seen["user"] and "acc:REPO |" in seen["user"]
assert seen["output_model"] is rmod.Routes and seen["step"] == "route" and seen["max_tokens"] == 8000
assert [r.pillar_id for r in out] == ["P1", "P2", "P3"]
print("route() with stubbed LLM: OK")
print("CHECK PASSED")
