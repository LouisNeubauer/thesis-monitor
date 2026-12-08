"""Other notable items per filing (thesis_monitor/notable.py). Offline: the model call is faked."""
from thesis_monitor import db, llm, notable
from thesis_monitor.schemas import FilingRecord, Pillar, Section

FILING = FilingRecord(accession="acc1", cik="0000909832", form="8-K", filing_date="2024-01-10", primary_doc="x")
SEC = Section(section_id="acc1:8K-I5.02", accession="acc1", form="8-K", filing_date="2024-01-10", code="8K-I5.02",
              title="Item 5.02", word_count=30,
              text="On January 8, 2024, the Board appointed Ron Vachris as Chief Executive Officer.\n\n"
                   "Craig Jelinek will remain a director.")
PILLAR = Pillar(pillar_id="P1", statement="Renewal rates stay above 90%.", confirms_if="c", breaks_if="b",
                evidence_sources=["10-Q MD&A"], keywords=["renewal rate"], testability="high")


def fake_model(items):
    """Stand-in for llm.call_structured that returns these items and records the prompt."""
    seen = {}

    def call(step, model, system, user, tool_name, output_model, run_id, max_tokens=2000):
        seen.update(step=step, user=user)
        return output_model(items=items)
    return call, seen


def test_only_items_quoting_the_filing_are_kept(monkeypatch):
    call, seen = fake_model([
        {"headline": "New CEO.", "section_id": "acc1:8K-I5.02",
         "quote": "the Board appointed Ron Vachris as Chief Executive Officer."},
        {"headline": "Invented lawsuit.", "section_id": "acc1:8K-I5.02", "quote": "A class action was filed."},
        {"headline": "Wrong section.", "section_id": "acc1:nope", "quote": "Craig Jelinek will remain a director."},
    ])
    monkeypatch.setattr(llm, "call_structured", call)
    items = notable.find_notable(FILING, [SEC], [PILLAR], "t")
    assert [i["headline"] for i in items] == ["New CEO."]
    assert items[0]["paragraph_no"] == 1 and items[0]["section"] == "Item 5.02"
    # the model is told which pillars to leave out, and sees the section ids it must cite
    assert "P1: Renewal rates stay above 90%." in seen["user"] and "[section_id: acc1:8K-I5.02]" in seen["user"]


def test_note_filing_stores_once_and_skips_other_forms(monkeypatch):
    conn = db.connect(":memory:")
    call, _ = fake_model([{"headline": "New CEO.", "section_id": "acc1:8K-I5.02",
                           "quote": "Craig Jelinek will remain a director."}])
    calls = []
    monkeypatch.setattr(llm, "call_structured", lambda *a, **k: calls.append(1) or call(*a, **k))
    assert len(notable.note_filing(conn, "cost", FILING, [SEC], [PILLAR], "t")) == 1
    assert notable.note_filing(conn, "cost", FILING, [SEC], [PILLAR], "t") is None  # already done this run
    form4 = FILING.model_copy(update={"accession": "acc2", "form": "4"})
    assert notable.note_filing(conn, "cost", form4, [SEC], [PILLAR], "t") is None  # not a 10-K/10-Q/8-K
    assert len(calls) == 1
    notes = notable.notes_for(conn, "cost", "t")
    assert notes[0]["accession"] == "acc1" and notes[0]["items"][0]["headline"] == "New CEO."


def test_long_filings_are_cut_to_the_budget():
    big = SEC.model_copy(update={"text": "x" * 50000})
    block = notable._sections_block([big] * 20)
    assert block.count("x") == notable.TOTAL_CHARS
