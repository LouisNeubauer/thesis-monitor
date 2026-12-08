"""Find and download a company's filings from EDGAR.

Spec: docs/spec.md sections 5 and 6.3.

`list_filing_dicts` and `download_documents` do the work in plain dicts;
`list_filings` and `download_filing` are the spec's public wrappers over them.
"""

from __future__ import annotations

from pathlib import Path

from . import edgar_client
from .config import CACHE_DIR

# --- endpoints (spec section 5) ---------------------------------------------

TICKER_FILE_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik10}.json"
OLDER_PAGE_URL = "https://data.sec.gov/submissions/{name}"
ARCHIVE_DIR_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}"

DEFAULT_FORMS: tuple[str, ...] = ("10-K", "10-Q", "8-K")


def _cache(*parts: str) -> Path:
    """Build a path under data/cache/edgar/."""
    return CACHE_DIR.joinpath("edgar", *parts)


def resolve_cik(ticker: str) -> tuple[str, str]:
    """Return (10-digit zero-padded CIK, company name) for a ticker.

    Raises KeyError if the ticker is not in the SEC's list.
    """
    ticker = ticker.strip().upper()
    if not ticker:
        raise KeyError("empty ticker")

    # company_tickers.json is a dict keyed by row number:
    #   {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, ...}
    data = edgar_client.get_json(
        TICKER_FILE_URL, cache_path=_cache("company_tickers.json")
    )

    for row in data.values():
        if str(row.get("ticker", "")).upper() == ticker:
            cik10 = str(row["cik_str"]).zfill(10)
            return cik10, str(row.get("title", ""))

    raise KeyError(
        f"Ticker {ticker!r} not found in the SEC ticker file. "
        "Check the spelling, or the company may file under a different symbol."
    )


def _matches_form(form: str, wanted: tuple[str, ...]) -> bool:
    """True if `form` is one of `wanted`, counting amendments.

    EDGAR writes amendments as "10-K/A", "8-K/A" and so on. The spec says to
    keep them and flag them, so "10-K" must also match "10-K/A".
    """
    base = form[:-2] if form.endswith("/A") else form
    return base in wanted


def _rows_from_block(block: dict) -> list[dict]:
    """Turn EDGAR's column-oriented filing block into one dict per filing.

    EDGAR stores filings as parallel lists ({"form": [...], "filingDate": [...]})
    rather than a list of records, so we transpose it.
    """
    accessions = block.get("accessionNumber", [])
    out: list[dict] = []

    for i in range(len(accessions)):

        def col(name: str, default: str = "") -> str:
            values = block.get(name, [])
            return str(values[i]) if i < len(values) else default

        form = col("form")
        # 8-K item codes arrive as one string, e.g. "2.02,9.01".
        raw_items = col("items")
        items = [s.strip() for s in raw_items.split(",") if s.strip()]

        out.append(
            {
                "accession": col("accessionNumber"),
                "form": form,
                "filing_date": col("filingDate"),
                "report_date": col("reportDate") or None,
                "items": items,
                "primary_doc": col("primaryDocument"),
                "is_amendment": form.endswith("/A"),
            }
        )

    return out


def list_filing_dicts(
    cik: str,
    start: str,
    end: str,
    forms: tuple[str, ...] = DEFAULT_FORMS,
) -> list[dict]:
    """All filings of the wanted forms with start <= filing_date <= end.

    Dates are ISO strings ("2023-06-15"); ISO dates sort correctly as text, so
    we compare them directly.

    EDGAR keeps only the 1,000 most recent filings (or one year, whichever is
    more) in the main submissions file and pushes the rest into extra pages
    listed under filings.files. A company that files a lot of Form 4s can
    therefore push a 2023 window out of the main file entirely, so we read any
    older page whose date range overlaps our window.

    Returns dicts with FilingRecord's field names, sorted by
    (filing_date, accession) as the monitor's replay order requires.
    """
    cik10 = str(cik).zfill(10)

    submissions = edgar_client.get_json(
        SUBMISSIONS_URL.format(cik10=cik10),
        cache_path=_cache(f"CIK{cik10}.json"),
    )

    filings_block = submissions.get("filings", {})
    rows = _rows_from_block(filings_block.get("recent", {}))

    # Read older pages, but only those overlapping [start, end].
    for page in filings_block.get("files", []):
        page_from = str(page.get("filingFrom", ""))
        page_to = str(page.get("filingTo", ""))
        name = str(page.get("name", ""))
        if not name:
            continue
        # Two ranges overlap unless one ends before the other starts.
        if page_to and page_to < start:
            continue
        if page_from and page_from > end:
            continue
        older = edgar_client.get_json(
            OLDER_PAGE_URL.format(name=name), cache_path=_cache(name)
        )
        # Older pages are the same column-oriented shape, but at the top level.
        rows.extend(_rows_from_block(older))

    kept = [
        r
        for r in rows
        if r["accession"]
        and start <= r["filing_date"] <= end
        and _matches_form(r["form"], forms)
    ]

    # Same accession can appear in two pages at the boundary; keep one of each.
    unique: dict[str, dict] = {r["accession"]: r for r in kept}

    for row in unique.values():
        row["cik"] = cik10

    return sorted(unique.values(), key=lambda r: (r["filing_date"], r["accession"]))


# --- downloading ------------------------------------------------------------
#
# Spec section 5: save under data/cache/edgar/{cik}/{acc_nodash}/, download the
# primary document and, for 8-Ks, exhibit 99.1 (the earnings press release).


def _acc_nodash(accession: str) -> str:
    """'0000320193-24-000067' -> '000032019324000067' (the URL directory name)."""
    return accession.replace("-", "")


def _strip_ixbrl(href: str) -> str:
    """Return the real document path from an index-page link.

    EDGAR points the primary document at its inline-XBRL viewer:
        /ix?doc=/Archives/edgar/data/320193/.../aapl-20240502.htm
    We want the plain file, so drop the viewer wrapper.
    """
    marker = "/ix?doc="
    return href[len(marker):] if href.startswith(marker) else href


def _index_documents(cik: str, accession: str) -> list[tuple[str, str]]:
    """Read a filing's index page and return [(type, filename), ...].

    The index page lists every document in the submission with its exhibit
    type, which is how we find exhibit 99.1 without guessing filenames.
    """
    from bs4 import BeautifulSoup  # imported here so listing works without bs4

    cik_int = str(int(cik))
    nodash = _acc_nodash(accession)
    url = (
        ARCHIVE_DIR_URL.format(cik_int=cik_int, acc_nodash=nodash)
        + f"/{accession}-index.htm"
    )
    html = edgar_client.get(
        url, cache_path=_cache(str(cik).zfill(10), nodash, "_index.htm")
    )

    soup = BeautifulSoup(html, "lxml")
    found: list[tuple[str, str]] = []

    for table in soup.find_all("table"):
        headers = [th.get_text(strip=True) for th in table.find_all("th")]
        if "Type" not in headers or "Document" not in headers:
            continue

        type_i = headers.index("Type")
        doc_i = headers.index("Document")

        for row in table.find_all("tr")[1:]:
            cells = row.find_all("td")
            if len(cells) <= max(type_i, doc_i):
                continue
            doc_type = cells[type_i].get_text(strip=True)
            link = cells[doc_i].find("a")
            if link is None or not link.get("href"):
                continue
            filename = _strip_ixbrl(link["href"]).rsplit("/", 1)[-1]
            found.append((doc_type, filename))
        break  # only the first document table matters

    return found


def _is_ex99_1(doc_type: str, filename: str) -> bool:
    """True for exhibit 99.1, the earnings release attached to most 8-Ks.

    Primary test is the Type column. The filename fallback is in the spec
    because a few filers leave Type blank or spell it unusually.
    """
    if doc_type.upper().replace(" ", "") == "EX-99.1":
        return True
    import re

    return re.search(r"ex-?99[._-]?1", filename, re.IGNORECASE) is not None


def download_documents(
    cik: str,
    accession: str,
    primary_doc: str,
    form: str,
) -> dict[str, Path]:
    """Download a filing's documents and return {'primary': path, 'ex99_1': path?}.

    Files land in data/cache/edgar/{cik10}/{acc_nodash}/. Anything already on
    disk is reused, so re-running costs no requests.

    This is the body of the spec's `download_filing(rec)`; that wrapper just
    unpacks a FilingRecord and calls this.
    """
    cik10 = str(cik).zfill(10)
    cik_int = str(int(cik))
    nodash = _acc_nodash(accession)
    base_url = ARCHIVE_DIR_URL.format(cik_int=cik_int, acc_nodash=nodash)
    out: dict[str, Path] = {}

    # 1. The primary document. primary_doc can carry a subdirectory
    #    (e.g. "xslF345X06/form4.xml"), so flatten it for the local name.
    if primary_doc:
        local_name = primary_doc.rsplit("/", 1)[-1]
        target = _cache(cik10, nodash, local_name)
        edgar_client.get(f"{base_url}/{primary_doc}", cache_path=target)
        out["primary"] = target

    # 2. For 8-Ks, the press release in exhibit 99.1. Most of the numbers an
    #    8-K reports live there, not in the short 8-K body itself.
    if form.startswith("8-K"):
        for doc_type, filename in _index_documents(cik, accession):
            if _is_ex99_1(doc_type, filename):
                target = _cache(cik10, nodash, filename)
                edgar_client.get(f"{base_url}/{filename}", cache_path=target)
                out["ex99_1"] = target
                break

    return out


# --- public API (spec section 6.3) ------------------------------------------

import json  # noqa: E402

from .schemas import FilingRecord  # noqa: E402


def list_filings(
    cik: str,
    start: str,
    end: str,
    forms: tuple[str, ...] = DEFAULT_FORMS,
) -> list[FilingRecord]:
    """Filings with start <= filing_date <= end, sorted by (filing_date, accession).

    Amendments are included and flagged. Older submissions pages are read when
    the window reaches back past the main file.
    """
    return [FilingRecord(**row) for row in list_filing_dicts(cik, start, end, forms)]


def download_filing(rec: FilingRecord) -> dict[str, Path]:
    """Download a filing's primary document and, for 8-Ks, exhibit 99.1."""
    return download_documents(rec.cik, rec.accession, rec.primary_doc, rec.form)


def mixed_submitter_days(records: list[FilingRecord]) -> list[tuple[str, str, str]]:
    """Same-day filing pairs sent by different submitters: [(date, accession, accession)].

    Spec section 5 orders same-day filings by accession number. Its first 10 digits
    name the submitter (the company or a filing agent), and each submitter numbers its
    own filings in order, so the rule is only safe when both share that prefix.
    ponytail: a warning, not a fix; storing EDGAR's acceptanceDateTime would settle the
    order if this ever fires. None of the v1 eval's 27 same-day pairs trigger it.
    """
    by_day: dict[str, list[str]] = {}
    for rec in records:
        by_day.setdefault(rec.filing_date, []).append(rec.accession)
    return [(day, a, b) for day, accs in sorted(by_day.items())
            for i, a in enumerate(sorted(accs)) for b in sorted(accs)[i + 1:]
            if a.split("-")[0] != b.split("-")[0]]


def ingest(conn, ticker: str, start: str, end: str) -> int:
    """Fetch, parse and store every filing for a ticker in a date window.

    resolve -> list -> download -> parse -> insert filings and sections.
    Returns the number of filings ingested.

    Idempotent: rows are written with INSERT OR REPLACE and cached documents are
    never re-downloaded, so running it twice costs almost nothing and changes
    nothing. That matters because eval runs call it to top up missing filings.
    """
    from . import parser  # local import keeps module import cheap

    cik, _company = resolve_cik(ticker)
    records = list_filings(cik, start, end)
    for day, a, b in mixed_submitter_days(records):
        print(f"WARNING {ticker}: {a} and {b} were both filed {day} by different submitters; "
              "their same-day order (spec section 5) may be wrong.")

    for rec in records:
        paths = download_filing(rec)
        sections: list = []
        quality = "failed"

        primary = paths.get("primary")
        if primary is not None:
            text = parser.html_to_text(primary.read_bytes())
            sections, quality = parser.split_sections(text, rec.form, rec.accession)

        # An 8-K's numbers are usually in the press release, not the 8-K body,
        # so the exhibit is split into its own sections and appended.
        exhibit = paths.get("ex99_1")
        if exhibit is not None:
            exhibit_text = parser.html_to_text(exhibit.read_bytes())
            sections.extend(
                parser.split_exhibit_sections(exhibit_text, rec.accession, rec.form)
            )

        local_dir = str(primary.parent) if primary is not None else None
        primary_url = (
            ARCHIVE_DIR_URL.format(
                cik_int=str(int(rec.cik)), acc_nodash=_acc_nodash(rec.accession)
            )
            + f"/{rec.primary_doc}"
        )

        conn.execute(
            """INSERT OR REPLACE INTO filings
               (accession, cik, form, filing_date, report_date, items,
                primary_url, local_dir, is_amendment, parse_quality)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                rec.accession, rec.cik, rec.form, rec.filing_date, rec.report_date,
                json.dumps(rec.items), primary_url, local_dir,
                int(rec.is_amendment), quality,
            ),
        )

        for section in sections:
            # split_sections cannot know the filing date, so it is stamped here.
            # retrieval filters on it for every point-in-time read.
            section.filing_date = rec.filing_date
            conn.execute(
                """INSERT OR REPLACE INTO sections
                   (section_id, accession, cik, form, filing_date,
                    code, title, text, word_count)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    section.section_id, section.accession, rec.cik, section.form,
                    section.filing_date, section.code, section.title,
                    section.text, section.word_count,
                ),
            )

    conn.commit()
    return len(records)
