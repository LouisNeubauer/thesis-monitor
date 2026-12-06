"""Smoke test for route.route: one real Haiku call on a small made-up Costco 10-Q.
Run from the repo root:  .venv/bin/python -m scripts.smoke_route
"""
import os
import tempfile

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "smoke.db")  # before imports

from thesis_monitor import db  # noqa: E402
from thesis_monitor.route import route  # noqa: E402
from thesis_monitor.schemas import FilingRecord, Pillar, Section  # noqa: E402

ACC = "0000909832-23-000099"  # made up


def sec(code: str, title: str, text: str) -> Section:
    return Section(section_id=f"{ACC}:{code}", accession=ACC, form="10-Q", filing_date="2023-05-25",
                   code=code, title=title, text=text, word_count=len(text.split()))


sections = [
    sec("10Q-COVER", "Cover page", "UNITED STATES SECURITIES AND EXCHANGE COMMISSION Washington, D.C. "
        "FORM 10-Q Quarterly report. Costco Wholesale Corporation. Commission file number 0-20355."),
    sec("10Q-P1-I2", "Part I Item 2 MD&A",
        "Net sales increased 2%. Comparable sales excluding the impact of changes in gasoline prices "
        "increased 4.6%. Membership fee income increased 6% driven by new member sign-ups. Our renewal "
        "rate was 92.7% in the U.S. and Canada. Paid members totaled 68.1 million, of which 31.2 million "
        "were executive members. Merchandise gross margin decreased four basis points. We opened 6 net "
        "new warehouses in the quarter."),
    sec("10Q-P2-I2", "Part II Item 2 Repurchases",
        "During the quarter we repurchased 341,000 shares of common stock at an average price of $490.06."),
    sec("10Q-FLS", "Forward-looking statements",
        "Certain statements contained in this document constitute forward-looking statements. These "
        "statements involve risks and uncertainties, including membership fee changes."),
]
pillars = [
    Pillar(pillar_id="P1", statement="Renewal rates stay near 90% and paid members keep growing.",
           confirms_if="Renewal rate near 90% and paid members up.", breaks_if="Renewal rate falls well below 90%.",
           evidence_sources=["10-Q MD&A"], keywords=["renewal rate", "paid members"]),
    Pillar(pillar_id="P2", statement="A membership fee increase is announced within 18 months.",
           confirms_if="Fee increase announced.", breaks_if="Management says no fee increase is planned.",
           evidence_sources=["8-K Item 8.01"], keywords=["fee increase", "membership fee"]),
    Pillar(pillar_id="P3", statement="Management keeps merchandise gross margin low.",
           confirms_if="Merchandise gross margin flat or down.", breaks_if="Plan to raise merchandise margin.",
           evidence_sources=["10-Q MD&A"], keywords=["gross margin"]),
]
filing = FilingRecord(accession=ACC, cik="0000909832", form="10-Q", filing_date="2023-05-25",
                      primary_doc="cost-20230507.htm")

routes = route(filing, sections, pillars, run_id=db.new_run_id("smoke"))
for r in routes:
    print(f"{r.pillar_id} touched={r.touched} sections={r.section_ids}\n   {r.reason}")

by = {r.pillar_id: r for r in routes}
assert [r.pillar_id for r in routes] == ["P1", "P2", "P3"]
assert by["P1"].touched and f"{ACC}:10Q-P1-I2" in by["P1"].section_ids, "MD&A has renewal rate + paid members"
assert by["P3"].touched and f"{ACC}:10Q-P1-I2" in by["P3"].section_ids, "MD&A has merchandise gross margin"
assert all(f"{ACC}:10Q-COVER" not in r.section_ids for r in routes), "cover page is boilerplate"
print("SMOKE TEST PASSED")
