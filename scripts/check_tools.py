"""Offline check (no API calls) for tools.make_tools, with retrieval.py stubbed
(Workstream A) and a throwaway DB holding a few assessments.
Run from the repo root:  .venv/bin/python -m scripts.check_tools
"""
import json
import os
import sys
import tempfile
import types

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "check.db")  # before imports

from contextlib import closing  # noqa: E402

from thesis_monitor import db  # noqa: E402
from thesis_monitor.schemas import FilingRecord, Section  # noqa: E402

# --- stub retrieval: records calls, enforces as_of like the spec says it will ---
calls = []
SECS = {
    "a1:MDA": Section(section_id="a1:MDA", accession="a1", form="10-Q", filing_date="2023-05-25",
                      code="MDA", title="MD&A", text="Renewal  rate was 92.7%.\n\n" + "word " * 5000,
                      word_count=5005),
    "b1:MDA": Section(section_id="b1:MDA", accession="b1", form="10-Q", filing_date="2023-05-01",
                      code="MDA", title="Other company", text="secret", word_count=1),
    "a9:MDA": Section(section_id="a9:MDA", accession="a9", form="10-Q", filing_date="2024-05-25",
                      code="MDA", title="MD&A", text="future", word_count=1),
}


def stub_get_section(conn, section_id, as_of):
    s = SECS[section_id]  # KeyError if unknown, like a missing row
    if s.filing_date > as_of:
        raise PermissionError(section_id)
    return s


FILINGS = [FilingRecord(accession="a0", cik="1", form="8-K", filing_date="2023-03-02", primary_doc="x"),
           FilingRecord(accession="a1", cik="1", form="10-Q", filing_date="2023-05-25", primary_doc="x"),
           FilingRecord(accession="a9", cik="1", form="10-Q", filing_date="2024-05-25", primary_doc="x")]
import thesis_monitor.retrieval as _R  # noqa: E402  real module; fake only the DB readers
vars(_R).update(
    filings_for=lambda conn, cik, as_of: [f for f in FILINGS if f.cik == cik and f.filing_date <= as_of],
    search_sections=lambda *a: calls.append(a) or [{"section_id": "a1:MDA"}],
    get_section=stub_get_section)

from thesis_monitor.tools import make_tools  # noqa: E402

AS_OF = "2023-06-01"
with closing(db.connect()) as conn:
    db.init_db(conn)
    conn.executescript("""
        INSERT INTO theses (thesis_id, ticker, cik, thesis_date, text_path) VALUES ('t1','COST','1','2023-01-01','x');
        INSERT INTO theses (thesis_id, ticker, cik, thesis_date, text_path) VALUES ('t2','AAPL','2','2023-01-01','x');
        INSERT INTO pillars (pillar_uid, thesis_id, pillar_id, statement, confirms_if, breaks_if)
          VALUES ('t1:P1','t1','P1','s','c','b'), ('t2:P1','t2','P1','s','c','b');
        INSERT INTO filings (accession, cik, form, filing_date) VALUES ('a0','1','8-K','2023-03-02'),
          ('a1','1','10-Q','2023-05-25'), ('a9','1','10-Q','2024-05-25');
        INSERT INTO assessments (assessment_id, run_id, pillar_uid, accession, as_of, verdict_final, rationale) VALUES
          ('x0','run','t1:P1','a0','2023-03-02','ON_TRACK','older'),
          ('x1','run','t1:P1','a1','2023-05-25','TO_REVIEW','newer'),
          ('x9','run','t1:P1','a9','2024-05-25','INVALIDATED','from the future'),
          ('xs','run','t1:P1','a1','2023-06-01','INVALIDATED','same day as as_of'),
          ('y1','other_run','t1:P1','a1','2023-05-25','INVALIDATED','other run'),
          ('z1','run','t2:P1','a1','2023-05-25','INVALIDATED','other thesis');
        INSERT INTO evidence_quotes (quote_id, assessment_id, section_id, text, match_type) VALUES ('q1','x1','a1:MDA','92.7%','normalized');
        INSERT INTO evidence_quotes (quote_id, assessment_id, section_id, text, match_type) VALUES
          ('q2','x1','a1:MDA','made up','none'), ('q3','x1','a1:MDA','renewal','exact');
    """)

    specs, handlers = make_tools(conn, cik="1", as_of=AS_OF, run_id="run", pillar_uid_prefix="t1:")
    names = [s["name"] for s in specs]
    assert names == ["search_sections", "get_section", "get_prior_assessments"] == list(handlers), names
    assert all(set(s) == {"name", "description", "input_schema"} for s in specs)
    assert all(s["input_schema"]["additionalProperties"] is False for s in specs)
    json.dumps(specs)  # must be JSON for the API

    # search_sections: cik/as_of bound by code, limits enforced
    handlers["search_sections"](query="renewal rate", max_results=50, form_types=["10-Q", "S-1"])
    handlers["search_sections"](query="x", max_results="abc")
    handlers["search_sections"](query="x", form_types=["S-1"])
    assert calls[0][1:] == ("1", AS_OF, "renewal rate", ["10-Q"], 5), calls[0]
    assert calls[1][5] == 5 and calls[2][4] == ["10-K", "10-Q", "8-K"], calls

    # get_section: truncation keeps original spacing; later/unknown sections come back as errors
    r = handlers["get_section"](section_id="a1:MDA", max_words=200)
    assert r["truncated"] and r["text"].startswith("Renewal  rate was 92.7%.\n\n") and len(r["text"].split()) == 200
    assert handlers["get_section"](section_id="a1:MDA", max_words=99999)["text"].split().__len__() == 3000
    # unknown, later and other-company ids all get the same message (no point-in-time leak)
    errs = {handlers["get_section"](section_id=i)["error"].replace(i, "ID") for i in ("a9:MDA", "nope", "b1:MDA")}
    assert len(errs) == 1 and "search_sections" in errs.pop(), errs

    # get_prior_assessments: this run, this thesis, not after as_of, newest first, with quotes
    prior = handlers["get_prior_assessments"](pillar_id=" p1 ", n=10)
    assert [p["rationale"] for p in prior] == ["newer", "older"], prior
    assert prior[0] == {"as_of": "2023-05-25", "form": "10-Q", "verdict": "TO_REVIEW", "rationale": "newer",
                        "quotes": [{"section_id": "a1:MDA", "text": "92.7%"},
                                   {"section_id": "a1:MDA", "text": "renewal"}]}, prior[0]
    assert len(handlers["get_prior_assessments"](pillar_id="P1", n=1)) == 1
    assert handlers["get_prior_assessments"](pillar_id="P7") == []
    assert handlers["get_prior_assessments"](pillar_id=1)[0]["rationale"] == "newer"  # non-string id
    json.dumps(prior)
print("CHECK PASSED")
