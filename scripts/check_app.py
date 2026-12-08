"""Headless check of app/streamlit_app.py with Streamlit's AppTest: add a position,
approve/edit/reject pillars, run the monitor, give alert feedback and a comment. No API calls:
decompose, route, assess and the Workstream A modules are faked.
Run from the repo root:  .venv/bin/python -m scripts.check_app
"""
import json
import os
import sys
import tempfile
import types
from datetime import date

TMP = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(TMP, "check.db")  # before imports
os.environ["THESES_DIR"] = os.path.join(TMP, "theses")  # never write into the real data/

from contextlib import closing  # noqa: E402

from streamlit.testing.v1 import AppTest  # noqa: E402

from thesis_monitor.schemas import (Assessment, Decomposition, FilingRecord, Pillar, Route,  # noqa: E402
                                    Section, VerifiedQuote)

FILINGS = [FilingRecord(accession="acc1", cik="0000909832", form="10-Q", filing_date="2023-08-24", primary_doc="x")]
SEC = Section(section_id="acc1:MDA", accession="acc1", form="10-Q", filing_date="2023-08-24", code="MDA",
              title="Part I Item 2 MD&A", text="Our renewal rate was 89.1%.", word_count=5)
sys.modules["thesis_monitor.filings"] = types.SimpleNamespace(
    resolve_cik=lambda t: ("0000909832", "Costco Wholesale Corporation"))
import thesis_monitor.retrieval as _R  # noqa: E402  real module; fake only the DB readers
vars(_R).update(
    filings_for=lambda conn, cik, as_of, start=None, as_of_accession=None: [f for f in FILINGS if f.filing_date <= as_of],
    sections_for_filing=lambda conn, acc: [SEC], get_section=lambda conn, sid, as_of, as_of_accession=None: SEC,
    parse_quality_for=lambda conn, acc: "ok")
import thesis_monitor.verify as _V  # noqa: E402  real module (the source preview uses it); fake only the check
_V.verify_assessment = lambda conn, a: [
    VerifiedQuote(section_id=q.section_id, text=q.text, match_type="exact", char_offset=0, paragraph_no=2)
    for q in a.quotes]

from thesis_monitor import assess, db, decompose, route, selfcheck  # noqa: E402


def pillar(i):
    return Pillar(pillar_id=f"P{i}", statement=f"belief {i}", confirms_if="c", breaks_if="b",
                  evidence_sources=["10-Q MD&A"], keywords=["renewal rate"], testability="high")


decompose.decompose = lambda *a: Decomposition(pillars=[pillar(1), pillar(2), pillar(3)],
                                               untestable_claims=["20% upside"])
route.route = lambda f, secs, ps, rid: [Route(pillar_id=p.pillar_id, touched=True, section_ids=["acc1:MDA"],
                                              reason="r") for p in ps]
assess.assess = lambda conn, th, p, cur, f, routed, rid: (
    Assessment(pillar_id=p.pillar_id, verdict="INVALIDATED", confidence="high", criteria_met="breaks_if",
               rationale="Renewal fell to 89.1%.", quotes=[{"section_id": "acc1:MDA", "text": "renewal rate was 89.1%"}]),
    [{"tool": "search_sections", "args": {"query": "renewal"}, "n_results": 1}])
selfcheck.self_check = lambda p, cur, f, a, vq, reasons, secs, prior, rid: a  # INVALIDATED is re-checked; confirm it offline

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "streamlit_app.py")
at = AppTest.from_file(APP, default_timeout=30).run()
assert not at.exception, at.exception


def page(name):
    at.sidebar.radio[0].set_value(name).run()
    assert not at.exception, at.exception


# 1. Add position
page("1. Add position")
at.text_input[0].input("cost")
at.date_input[0].set_value(date(2023, 3, 15))
at.text_area[0].input("Long Costco: renewal rates stay above 90%.").run()
at.button[0].click().run()
assert not at.exception, at.exception
assert "Proposed 3 pillars for cost_2023-03-15" in at.success[0].value
assert any("20% upside" in m.value for m in at.markdown), [m.value for m in at.markdown]
TID = "cost_2023-03-15"
with closing(db.connect()) as c:
    th = c.execute("SELECT * FROM theses WHERE thesis_id = ?", (TID,)).fetchone()
    assert th["cik"] == "0000909832" and open(th["text_path"]).read().startswith("Long Costco")
    assert th["text_path"].startswith(os.path.join(TMP, "theses"))

# 2. Approve: P1 as is, P2 edited, P3 rejected
page("2. Approve pillars")
at.button(key="ok_cost_2023-03-15:P1").click().run()
at.text_input(key="s_cost_2023-03-15:P2").input("belief 2, edited")
at.button(key="ok_cost_2023-03-15:P2").click().run()
at.button(key="no_cost_2023-03-15:P3").click().run()
assert not at.exception, at.exception
with closing(db.connect()) as c:
    st_ = {r["pillar_id"]: (r["approval_state"], r["statement"]) for r in c.execute("SELECT * FROM pillars")}
assert st_ == {"P1": ("approved", "belief 1"), "P2": ("edited", "belief 2, edited"), "P3": ("rejected", "belief 3")}, st_
assert any("Approved 2/3" in m.value for m in at.markdown)

# 3. Positions: run the monitor, then the table and the status card
page("3. Positions")
at.date_input[0].set_value(date(2024, 6, 30))
at.button[0].click().run()
assert not at.exception, at.exception
assert "2 assessed, 2 status changes" in at.code[0].value, at.code[0].value
df = at.dataframe[0].value
assert df.iloc[0]["Worst"] == "INVALIDATED" and df.iloc[0]["Changes"] == 2 and df.iloc[0]["Last filing"] == "10-Q 2023-08-24", df
cards = " ".join(m.value for m in at.markdown)
assert 'P1 INVALIDATED (was ON_TRACK). 10-Q filed 2023-08-24, Part I Item 2 MD&A, para 2' in cards, cards
assert "P3" not in cards  # rejected pillar is not monitored
assert any("timeline: I" in c.value for c in at.caption)
# risk factors: one 10-Q and no Risk Factors section, so there is nothing to compare
assert any(h.value == "What changed in the risk factors" for h in at.subheader)
assert any("Nothing to compare" in i.value for i in at.info), [i.value for i in at.info]

# 4. Alerts: feedback is stored
page("4. Alerts")
labels = [e.label for e in at.expander]  # no review marker: the agent self-checks instead
assert len(labels) == 2 and labels[0].endswith("ON_TRACK -> INVALIDATED") and "*" not in labels[0], labels
assert any(c.value == "Agent self-check: verdict INVALIDATED; self-check: confirmed INVALIDATED" for c in at.caption), \
    [c.value for c in at.caption]
at.button[0].click().run()  # "Agree" on the newest alert
assert not at.exception, at.exception
with closing(db.connect()) as c:
    fb = [r["analyst_feedback"] for r in c.execute("SELECT analyst_feedback FROM alerts ORDER BY rowid")]
    trace = c.execute("SELECT tool_trace FROM assessments LIMIT 1").fetchone()["tool_trace"]
assert sorted(fb, key=lambda x: x or "") == [None, "agree"], fb
assert json.loads(trace)[0]["tool"] == "search_sections"

# 5. Alerts: a comment with a logged decision is stored with its role
newest = at.expander[0]
newest.text_area[0].input("Too early to call it invalidated.")
newest.radio[1].set_value("hold")
newest.button[-1].click().run()  # "Save to the record"
assert not at.exception, at.exception
with closing(db.connect()) as c:
    notes = [tuple(r) for r in c.execute("SELECT role, decision, text FROM alert_notes")]
assert notes == [("analyst", "hold", "Too early to call it invalidated.")], notes
assert any("decision: hold" in m.value for m in at.markdown)

# 6. Alerts: the source preview shows the filing text with the quote marked
at.expander[0].toggle[0].set_value(True).run()
assert not at.exception, at.exception
assert any('Our <mark style="background:#FFE58F;padding:1px 0">renewal rate was 89.1%</mark>.' in m.value
           for m in at.markdown), [m.value for m in at.markdown]
# 7. Positions: other notable items (stored by notable.py when NOTABLE_ITEMS=1) are listed
from thesis_monitor import notable  # noqa: E402
with closing(db.connect()) as c:
    notable.ensure_table(c)
    c.execute("INSERT INTO filing_notes (run_id, thesis_id, accession, form, filing_date, items) VALUES"
              " ('app', ?, 'acc1', '10-Q', '2023-08-24', ?)",
              (TID, json.dumps([{"headline": "New CFO named.", "section_id": "acc1:MDA", "section": "MD&A",
                                 "quote": "Our renewal rate was 89.1%.", "paragraph_no": 1}])))
    c.commit()
page("3. Positions")
assert any(h.value == "Other notable items" for h in at.subheader)
assert any("New CFO named." in m.value for m in at.markdown), [m.value for m in at.markdown]
print("CHECK PASSED")
