# Thesis Monitor: build specification

> Status, Dec 8: this is the build plan as written on Dec 4, kept as a record. The project is now called Keystone; the code keeps the name `thesis_monitor`. Where this file differs from the README or `docs/details.md`, those are right, and `docs/details.md` lists every change under "Deviations from the spec". The main ones:
>
> - Weak verdicts are re-checked by the agent (`selfcheck.py`, `docs/self_check_spec.md`) instead of going to an analyst review queue. Mentions of escalation and `needs_review` below describe the original plan.
> - `claude-opus-5-5` rejects forced `tool_choice`, so single calls use structured outputs and the assessor's tool loop runs with `tool_choice` auto. Mentions of forced tool calls below describe the original plan.
> - Labels came from an AI jury instead of the team, so the hand labeling and human kappa described in sections 7, 10, 11 and 12 are not part of the project.
> - The masked ablation, the filing-reader page, the XBRL tool and the manual review of 20 assessments were not built.
>
> The `[__]` blanks are filled in `reports/v1/results.md`.

15.071 The AI Edge, Project 2. Team: Nicolas Hong, Louis Neubauer, Robin Cen and Jose Plaza Carreras. Deadline: Tue Dec 8, 2026. Target: finish everything Fri Dec 4. Spec date: Fri Dec 4.

Conventions in this document: `[__]` marks a number we have not measured yet. `[ASSUMPTION]` marks a choice we made without evidence. Open decisions are listed at the end.

---

## 1. Problem and user workflow

### Who uses it

A buy-side analyst or PM at a long-only or long/short equity fund who covers 30 or more positions. Each position was bought on a written thesis with three to five core beliefs. The analyst owns the call: the product informs it, it does not trade.

### Current process

1. At purchase, the analyst writes a thesis memo (a VIC write-up is a public example of the format).
2. At each earnings date, the analyst reads the press release, skims the 10-Q or 10-K, listens to the call and updates the model.
3. Between earnings, the analyst gets ticker news alerts and filing alerts (EDGAR RSS, terminal alerts) for every 8-K, amendment and Form 4.
4. Thesis review happens when the price moves sharply, when a PM asks, or in a periodic portfolio review.

### Where it fails

- Re-checking is triggered by price and news volume, not by the thesis. A pillar like "management keeps buying back stock" can erode in a 10-Q liquidity paragraph without any headline.
- With 30+ positions, each producing four periodic filings and several 8-Ks a year, the analyst reads what is urgent and skims the rest. Slow erosion in the fine print is what gets skipped.
- Existing alert tools fire on events about the company ("new 8-K filed"). None of them know which events matter to this analyst's reasons for owning the stock, so they produce volume without prioritization.
- The thesis memo is rarely re-read, so there is no record of when a belief stopped holding.

### Workflow the product supports

1. Add position. The analyst enters ticker, thesis date and pastes the thesis text.
2. Approve pillars. The agent proposes 3 to 5 testable pillars with "confirms if" and "breaks if" criteria. The analyst edits, approves or rejects each one. Nothing is monitored until a pillar is approved. This is the first human control point.
3. Monitor. For each new filing (10-K, 10-Q, 8-K including exhibit 99.1), the agent decides which pillars it touches, gathers evidence, rates each touched pillar and cites exact quotes. Code verifies every quote and updates the pillar's status.
4. Alert. An alert fires only when a pillar's status changes. A weak verdict (low confidence, repeated uncertainty, failed verification) is re-checked by the agent first (`selfcheck.py`).
5. Review. The analyst opens the status card, reads the cited quote, and marks the alert "agree" or "disagree". This is the second control point and the source of adoption data.

In the prototype, "new filing" is simulated by replaying a position's historical filings in date order up to a chosen date. The same code path would run on a daily EDGAR poll in production.

---

## 2. Task decomposition

| # | Task | Done by | Input | Output |
|---|------|---------|-------|--------|
| T1 | Resolve ticker to CIK | Code | ticker | CIK, company name |
| T2 | List filings in window | Code | CIK, start, end | filing records (form, date, 8-K items, URLs) |
| T3 | Download, cache, split into sections | Code | filing record | sections with IDs, text, parse quality |
| T4 | Decompose thesis into pillars | LLM (strong) | thesis text, ticker, date | 3 to 5 proposed pillars, untestable claims |
| T5 | Approve pillars | Analyst | proposed pillars | approved pillars, edit log |
| T6 | Route filing to pillars | Code prefilter + LLM (fast) | approved pillars, section headers and keyword hits | touched pillars, sections per pillar |
| T7 | Assemble evidence | Code | routed sections, pillar keywords | evidence excerpts within a token budget |
| T8 | Assess pillar | LLM (strong), tool loop | pillar, history, excerpts, tools | verdict, confidence, rationale, quotes |
| T9 | Verify quotes | Code | quotes, cached section text | verified flag, location (section, paragraph) |
| T10 | Self-check weak verdicts (strong LLM), then update state and alert | Code + LLM | verified assessment, current status | status history row, alert row |
| T11 | Render status card and alert history | Code (Streamlit) | DB state | UI |
| T12 | Evaluate | Code + human labels | runs, labels | metrics report, failure log |

---

## 3. System architecture

```mermaid
flowchart LR
    AN[Analyst] -->|thesis text| DEC["Decomposer (LLM strong)"]
    DEC --> APP["Pillar approval (Streamlit)"]
    APP --> DB[(SQLite state)]
    EDGAR[SEC EDGAR] --> EC[edgar_client + filings]
    EC --> PAR[parser: sections]
    PAR --> DB
    DB --> MON[monitor: replay loop]
    MON --> RT["Router (LLM fast)"]
    RT --> AS["Assessor (LLM strong)"]
    AS <-->|tool calls| TL["tools: search_sections, get_section, get_prior_assessments"]
    TL -->|point-in-time reads| DB
    AS --> VER[verify: quote check]
    VER --> SC[self-check weak verdicts]
    SC --> ST[state: status, alerts]
    ST --> DB
    DB --> UI[Streamlit: cards, alerts]
    DB --> EV[eval harness]
    LAB[human labels] --> EV
    BL[keyword baseline] --> EV
    EV --> REP[reports/run/results.md]
```

edgar_client + filings. A thin HTTP client that sets the declared User-Agent, throttles requests and caches every response on disk. `filings.py` lists a company's 10-K, 10-Q and 8-K filings in a date window and downloads the primary document plus exhibit 99.1.

parser. Converts filing HTML to text and splits it into sections (10-K items, 10-Q part/item, 8-K items, exhibit 99.1 chunks). Every section gets a stable ID and a parse-quality flag.

SQLite state. One file, `data/thesis_monitor.db`, holds theses, pillars, filings, sections, assessments, quotes, status history, alerts, LLM call logs and failures. Every row produced by a run carries a `run_id`, so app runs, eval runs and ablations sit side by side.

Decomposer. One strong-model call that turns a thesis into proposed pillars. Output goes to the approval screen, never straight to monitoring.

monitor. The orchestrator. For one position it walks filings in date order, sets `as_of` to each filing's date and runs route, assess, verify and state update.

Router. A cheap model decides which approved pillars a filing touches and which sections to read. Code first computes keyword hits per pillar and section so the router sees a short summary, not the whole filing.

Assessor. The agentic step. A strong model gets the pillar, its status history and the routed excerpts, and may call read-only tools to fetch prior-period sections before it submits a verdict. Tool budget: 4 calls.

verify. Checks each quote against cached section text, word for word after whitespace and quote-mark normalization. An assessment whose quotes all fail is downgraded to UNCERTAIN.

state. Applies the verdict to the pillar's status, writes the history row, fires an alert on change. Weak verdicts are re-checked by the agent before this runs (`selfcheck.py`; `needs_review` is always 0).

Streamlit UI. Thesis input, pillar approval, one status card per position, alert history with agree/disagree buttons.

Eval harness. Runs the agent and a keyword baseline over labeled theses and writes a results report plus a failure log.

---

## 4. Agent design choices

### 4.1 Decision table

| Decision | Our choice | Alternatives considered | Why |
|---|---|---|---|
| LLM vs code split | LLM only reads and judges: T4 decompose, T6 route, T8 assess, and the self-check in T10. Code fetches, parses, verifies quotes, tracks state, decides alerts and when to self-check. | LLM decides alerts; LLM extracts sections | Deterministic steps are testable and cheap. Alerting in code makes false-alert behavior auditable. Brief asks for "thoughtful choices about agent behavior". |
| Model per step | Decompose and assess: `claude-opus-5-5`. Route: `claude-haiku-5-5`. Set in `.env`. No temperature setting: Opus 5.5 rejects it and Haiku 5.5 only accepts the default. | Sonnet 5.5 for assess; one model everywhere | Judgment errors are the main risk; decomposition runs once per thesis and assessment a few hundred times per eval, so volume is small. Routing is high volume and easy. Cost per eval run: `[__]` from `llm_calls`. |
| Structured output | Every single-shot LLM call uses the API's structured outputs (`messages.parse` with the pydantic model as `output_format`); pydantic validates; one retry with the validation error. The assessor's tool loop ends with a `submit_assessment` tool call. | Forced tool call (`tool_choice` any/tool); free-text JSON + regex | `claude-opus-5-5` rejects forced `tool_choice` with a 400, so structured outputs are the only schema-guaranteed option that works on both Opus and Haiku. `call_structured` keeps its `tool_name` parameter for signature stability, unused. |
| Agent loop | Assessor runs a tool loop with `tool_choice: any` and a terminal `submit_assessment` tool. After 4 non-terminal calls, code forces `submit_assessment`. | Single-shot assessment; LangGraph/CrewAI | Single-shot cannot compare against prior quarters, which most "breaks if" criteria need. A framework adds setup time we do not have. |
| Tools | `search_sections`, `get_section`, `get_prior_assessments`, `submit_assessment`. Stretch: `get_xbrl_fact`. All reads are bound to the run's `as_of` and CIK in code; the model cannot pass a date. | Web search; full-text EDGAR search | Point-in-time integrity is enforced by construction. Web search would leak post-date information. |
| Retrieval | Section-level keyword ranking over cached sections in SQLite. | Vector DB, embeddings | Filings per company per year are few; keyword ranking over sections is enough and buildable in a day. The brief examples rule out a vector DB. |
| When it searches | When a criterion compares to a prior period, or the current filing mentions a pillar topic without the number needed, the prompt tells it to fetch the prior filing's matching section. | Always fetch prior quarter | Fetching only when needed keeps cost down and makes tool use a visible decision we can evaluate. |
| When it abstains | NO_NEW_EVIDENCE when routed sections contain nothing that bears on either criterion, or only repeat facts already assessed. UNCERTAIN when evidence exists but conflicts, a needed number is missing after search, or every quote fails verification. | Force a status every time | Forced answers are the main source of false alerts. Abstaining keeps the prior status. |
| When it self-checks | One extra strong-model call re-checks the verdict before it is applied (`selfcheck.py`, replacing `needs_review = 1`) if: verdict BROKEN; any status change at low confidence; UNCERTAIN on the same pillar in two consecutive touching filings; a quote failed verification; a 10-K or 10-Q fell back to chunk parsing. | Analyst review queue (the original design) | No rating waits for a person to judge it, and a self-check costs about $0.07. Rule set lives in `state.check_reasons`. |
| Status update rules | Initial status INTACT at approval `[ASSUMPTION]`. INTACT/WEAKENING/BROKEN verdicts set status; NO_NEW_EVIDENCE and UNCERTAIN carry status forward. A jump from BROKEN to INTACT requires high confidence, otherwise status becomes WEAKENING. | Model sets status directly | The hysteresis rule limits flip-flop alerts. |
| State | Append-only `status_history` per pillar per filing; `assessments` keep raw and final verdict. Last two assessments are fed back to the assessor. | Keep only current status | History is needed for the card ("was INTACT"), for "repeat evidence" detection and for evaluation. |
| Location in citations | Section title + paragraph number (e.g. "10-Q Part II Item 2, para 3"). | Page numbers as in the example card | EDGAR HTML has no reliable page numbers. Paragraph numbers are computed from the verified quote offset, so they are exact. |
| Storage | SQLite via `sqlite3` + pydantic models. | JSON files; Postgres | One file, SQL joins for eval, no server. |

### 4.2 Prompts

All prompt text lives in `thesis_monitor/prompts.py`. Variables in `{braces}` are filled by `str.format`.

#### Prompt 1: decompose (T4)

Purpose: propose testable pillars. Model: strong. Inputs: ticker, company name, thesis date, thesis text. Output: structured outputs (`messages.parse`), no tool.

Output schema:

```json
{
  "pillars": [
    {
      "pillar_id": "P1",
      "statement": "string, one sentence",
      "confirms_if": "string, observable in SEC filings",
      "breaks_if": "string, observable in SEC filings",
      "evidence_sources": ["10-K MD&A", "10-Q liquidity section", "8-K Item 2.02", "..."],
      "keywords": ["3 to 8 terms likely to appear in filings"],
      "testability": "high | medium | low"
    }
  ],
  "untestable_claims": ["thesis claims that SEC filings cannot test, e.g. valuation upside"]
}
```

```text
SYSTEM
You help a buy-side analyst monitor an investment thesis. Your job is to turn the
thesis into 3 to 5 pillars: the specific beliefs that must remain true for the
position to make sense.

Rules:
1. Each pillar must be testable from the company's SEC filings (10-K, 10-Q, 8-K
   and earnings releases filed as 8-K exhibit 99.1). If a claim cannot be tested
   from filings (valuation, price targets, market sentiment, macro views), put it
   in untestable_claims instead of making it a pillar.
2. confirms_if and breaks_if must describe something a reader could point to in a
   filing: a reported number moving in a direction, a disclosed decision, a new or
   removed disclosure. Use thresholds only if the thesis states them. Do not invent
   numbers.
3. Pillars must not overlap. If two beliefs would be confirmed or broken by the
   same disclosure, merge them.
4. Use the thesis author's own reasoning. Do not add beliefs the author did not
   state or clearly imply.
5. Do not use any knowledge about what happened to this company after the thesis
   date. Work only from the thesis text.
6. evidence_sources names the filing sections where evidence would appear, using
   section names such as "10-K Item 1A Risk Factors", "10-Q MD&A",
   "10-Q Part II Item 2 Repurchases", "8-K Item 2.02", "8-K Item 5.02".
7. keywords are words or short phrases that would likely appear in those sections. Matching is exact whole words, so list singular and plural forms separately (repurchase, repurchases).

USER
Ticker: {ticker}
Company: {company_name}
Thesis date: {thesis_date}

Thesis:
<thesis>
{thesis_text}
</thesis>
```

#### Prompt 2: route (T6)

Purpose: decide which pillars a filing touches and which sections to read. Model: fast. Inputs: approved pillars, filing metadata, a section table built by code (ID, title, word count, first 120 words, keyword hits per pillar). Output: structured outputs (`messages.parse`), no tool.

Output schema:

```json
{
  "routes": [
    {
      "pillar_id": "P1",
      "touched": true,
      "section_ids": ["up to 4 section ids"],
      "reason": "string, max 25 words"
    }
  ]
}
```

```text
SYSTEM
You triage a new SEC filing for an analyst. For each pillar of their thesis,
decide whether this filing could contain evidence that confirms or breaks it,
and which sections to read.

Rules:
1. Missing a relevant pillar is worse than including an irrelevant one. If a
   section plausibly bears on a pillar's confirms_if or breaks_if, mark it touched.
2. Pick at most 4 sections per pillar, most relevant first.
3. Boilerplate (cover page, signatures, exhibit index, forward-looking statement
   disclaimers) never counts.
4. Return one entry for every pillar, touched or not.

USER
Filing: {form} filed {filing_date} (accession {accession}). 8-K items: {items}

Pillars:
{pillars_block}

Sections (id | title | words | keyword hits by pillar | opening text):
{sections_table}
```

#### Prompt 3: assess (T8)

Purpose: rate one pillar against one filing, with tools. Model: strong. Inputs: thesis summary (first 300 words), pillar, current status, last two assessments, filing metadata, `as_of`, evidence excerpts tagged with section IDs. Tools: `search_sections`, `get_section`, `get_prior_assessments`, terminal `submit_assessment`.

Output schema (`submit_assessment` input):

```json
{
  "pillar_id": "P2",
  "verdict": "INTACT | WEAKENING | BROKEN | NO_NEW_EVIDENCE | UNCERTAIN",
  "confidence": "high | medium | low",
  "criteria_met": "confirms_if | breaks_if | neither | both",
  "rationale": "string, max 80 words",
  "quotes": [
    {"section_id": "string", "text": "string copied exactly, max 60 words"}
  ],
  "missing_information": "string or null"
}
```

```text
SYSTEM
You monitor one pillar of an analyst's investment thesis against a new SEC
filing. Today's date for this task is {as_of}. You may only use the documents in
this conversation and those returned by your tools. Ignore anything you know
about this company from other sources, including events after {as_of}. If you
find yourself relying on outside knowledge, choose UNCERTAIN.

Verdicts:
- INTACT: the new filing contains evidence that meets confirms_if.
- WEAKENING: evidence moves toward breaks_if without meeting it, or confirms_if is
  no longer met but breaks_if is not met either.
- BROKEN: the filing contains evidence that meets breaks_if.
- NO_NEW_EVIDENCE: nothing in this filing bears on either criterion, or it only
  repeats facts already covered in the prior assessments shown below.
- UNCERTAIN: relevant evidence exists but it conflicts, or a number you need is
  missing even after searching.

How to work:
1. Read the excerpts. Decide which criterion they bear on.
2. If a criterion compares to a prior period (pace, trend, "at or above") and
   the excerpts lack the comparison figure, use search_sections or get_section
   to find it in earlier filings. You have at most 4 tool calls.
3. Risk-factor language that appeared in earlier filings is not new evidence.
   New or materially changed risk factors are.
4. Every verdict except NO_NEW_EVIDENCE needs 1 to 3 quotes copied character for
   character from the documents, each with its section_id. Do not paraphrase
   inside a quote. Do not join sentences from different places into one quote.
5. confidence is high only if a quote directly states the fact that meets the
   criterion.
Finish by calling submit_assessment exactly once.

USER
Position: {ticker}, thesis dated {thesis_date}
Thesis summary: {thesis_summary}

Pillar {pillar_id}: {statement}
Confirms if: {confirms_if}
Breaks if: {breaks_if}
Current status: {current_status}

Prior assessments of this pillar (most recent first):
{prior_assessments_block}

New filing: {form} filed {filing_date}, accession {accession}

Evidence excerpts:
{excerpts_block}
```

### 4.3 Tools available to the assessor

| Tool | Arguments (model-visible) | Bound by code | Returns |
|---|---|---|---|
| `search_sections` | `query: str`, `form_types: list[str] = ["10-K","10-Q","8-K"]`, `max_results: int <= 5` | `cik`, `as_of` | list of `{section_id, form, filing_date, title, snippet}` (snippet: 600 chars around best match) |
| `get_section` | `section_id: str`, `max_words: int <= 3000` | `as_of` (refuses later filings) | `{section_id, title, filing_date, text}` |
| `get_prior_assessments` | `pillar_id: str`, `n: int <= 4` | `run_id`, `as_of` | list of `{as_of, form, verdict, rationale, quotes}` |
| `submit_assessment` | schema above | | ends the loop |
| `get_xbrl_fact` (stretch) | `concept: str` (e.g. `PaymentsForRepurchaseOfCommonStock`) | `cik`, `as_of` (filters on `filed`) | list of `{period_end, value, unit, form, filed}` |

---

## 5. Data layer

### Endpoints

| Purpose | URL |
|---|---|
| Ticker to CIK | `https://www.sec.gov/files/company_tickers.json` |
| Filing list | `https://data.sec.gov/submissions/CIK##########.json` (10-digit, zero-padded) plus older pages listed in `filings.files`, e.g. `CIK##########-submissions-001.json` |
| Filing index (exhibit lookup) | `https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/{accession}-index.htm` |
| Document | `https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/{filename}` |
| XBRL facts (stretch) | `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` |

The submissions JSON holds at least one year or the 1,000 most recent filings, whichever is more, so a large company with many Form 4s may push our 2023 to 2025 window into the older pages. `list_filings` must read those pages when the window starts before the oldest `recent` entry.

### Access rules

The SEC caps automated access at 10 requests per second per user and asks for a User-Agent that names the requester and a contact email. Our client:

- reads `SEC_USER_AGENT` from `.env` (e.g. `ThesisMonitor MIT-Sloan yourname@mit.edu`) and refuses to run without it;
- throttles to 5 requests per second, half the cap;
- retries 429 and 503 responses with exponential backoff (1 s, 2 s, 4 s), then raises;
- never re-downloads a cached file.

### Fetch and cache

1. `resolve_cik(ticker)` from the cached ticker file.
2. `list_filings(cik, start, end, forms)` from submissions JSON. Keeps `form`, `filingDate`, `reportDate`, `accessionNumber`, `primaryDocument`, `items` (8-K item codes). Amendments (`10-K/A`, `10-Q/A`, `8-K/A`) are kept and flagged.
3. `download_filing(record)` saves to `data/cache/edgar/{cik}/{acc_nodash}/`. For 8-Ks it parses the `-index.htm` table and downloads any document whose Type is `EX-99.1`. Fallback: filename matches `ex-?99`.
4. Raw files are never edited. Parsed sections go to SQLite.

### Section splitting

- HTML to text with BeautifulSoup (`lxml`). Tables are flattened row by row with ` | ` between cells, because buyback and segment numbers live in tables. Whitespace and Unicode quotes are normalized; the normalized text is what quotes are checked against.
- Heading regex per form:
  - 10-K: `Item 1.`, `1A.`, `7.`, `7A.`, `8.` (others kept as "other").
  - 10-Q: Part I Items 1, 2, 3, 4; Part II Items 1, 1A, 2, 5.
  - 8-K: `Item \d\.\d\d`. Exhibit 99.1 is one section, cut into ~1,000-word chunks at paragraph breaks.
- Table of contents problem: each heading appears twice. For each item, keep the occurrence with the longest span before the next heading.
- Fallback: if a 10-K or 10-Q yields fewer than 3 sections, cut the whole document into 1,200-word chunks titled `chunk_n` and set `parse_quality = "fallback"`.
- Section ID: `{accession}:{code}`, e.g. `0000320193-24-000069:10Q-P2-I2`.

### Point-in-time rules

- Every read of filings or sections goes through `retrieval.py`, and every function there requires `as_of`. SQL always includes `filing_date <= :as_of`.
- The monitor processes filings sorted by `(filing_date, accession)` and sets `as_of` to the current filing's date. Same-day filings with a later accession are excluded by an extra `accession <= :accession` filter when dates are equal.
- Tools receive `cik` and `as_of` from a closure. The model cannot change them.
- XBRL facts (stretch) are filtered on their `filed` date, so later restatements do not leak backward.
- `tests/test_point_in_time.py` asserts that no retrieval function returns a section filed after `as_of`.

### Limiting hindsight leakage from the model's training data

The theses are from 2023 to 2024 and the model was trained later, so it may know how these stocks played out. We cannot remove that knowledge. We limit and measure its effect:

1. The assess prompt sets the date, forbids outside knowledge and maps "relying on outside knowledge" to UNCERTAIN.
2. Evidence gate: a status-moving verdict must carry at least one verified quote from a point-in-time document. Leakage can bias judgment but cannot invent evidence.
3. Lookahead detector: code scans each rationale for dates, years or quarters later than `as_of` and logs a `hindsight_leakage` failure.
4. Masked ablation (stretch, one flag): `--mask` replaces company name, ticker and listed product names with placeholders in thesis, pillars and excerpts. A large metric drop between unmasked and masked runs suggests the unmasked run leaned on memory. Result: `[__]`.
5. Human labels have the same problem: we know what happened to these stocks. The labeling protocol (section 7) requires quarter-by-quarter labeling from filings only and a `knew_outcome` flag per position.

---

## 6. Module specifications

Package: `thesis_monitor/`. Shared types in `schemas.py` are the contract between workstreams; write them first.

### 6.1 SQLite schema (`db.py`)

```sql
CREATE TABLE IF NOT EXISTS theses (
  thesis_id TEXT PRIMARY KEY,           -- e.g. "vic_xyz_2023"
  ticker TEXT NOT NULL, cik TEXT NOT NULL, company_name TEXT,
  thesis_date TEXT NOT NULL,            -- ISO date
  window_end TEXT,                      -- thesis_date + 12 months for eval
  text_path TEXT NOT NULL,              -- data/private/theses/<id>.md (gitignored)
  split TEXT CHECK (split IN ('dev','test','demo')),
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS pillars (
  pillar_uid TEXT PRIMARY KEY,          -- "<thesis_id>:<pillar_id>"
  thesis_id TEXT NOT NULL REFERENCES theses(thesis_id),
  pillar_id TEXT NOT NULL,              -- "P1".."P5"
  statement TEXT NOT NULL, confirms_if TEXT NOT NULL, breaks_if TEXT NOT NULL,
  evidence_sources TEXT,                -- JSON list
  keywords TEXT,                        -- JSON list (agent-proposed)
  baseline_keywords TEXT,               -- JSON list (human-written, eval only)
  testability TEXT,
  approval_state TEXT CHECK (approval_state IN ('proposed','approved','edited','rejected')),
  original_json TEXT,                   -- decomposer output before edits
  approved_at TEXT
);
CREATE TABLE IF NOT EXISTS filings (
  accession TEXT PRIMARY KEY, cik TEXT NOT NULL, form TEXT NOT NULL,
  filing_date TEXT NOT NULL, report_date TEXT, items TEXT,
  primary_url TEXT, local_dir TEXT, is_amendment INTEGER DEFAULT 0,
  parse_quality TEXT CHECK (parse_quality IN ('ok','fallback','failed'))
);
CREATE TABLE IF NOT EXISTS sections (
  section_id TEXT PRIMARY KEY, accession TEXT REFERENCES filings(accession),
  cik TEXT, form TEXT, filing_date TEXT,
  code TEXT, title TEXT, text TEXT, word_count INTEGER
);
CREATE TABLE IF NOT EXISTS assessments (
  assessment_id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
  pillar_uid TEXT REFERENCES pillars(pillar_uid), accession TEXT, as_of TEXT,
  verdict_raw TEXT, verdict_final TEXT, confidence TEXT, criteria_met TEXT,
  rationale TEXT, missing_information TEXT,
  n_tool_calls INTEGER, tool_trace TEXT,   -- JSON list of {tool, args, n_results}
  model TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS evidence_quotes (
  quote_id TEXT PRIMARY KEY, assessment_id TEXT REFERENCES assessments(assessment_id),
  section_id TEXT, text TEXT,
  match_type TEXT CHECK (match_type IN ('exact','normalized','none')),
  char_offset INTEGER, paragraph_no INTEGER
);
CREATE TABLE IF NOT EXISTS status_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, pillar_uid TEXT,
  as_of TEXT, accession TEXT, old_status TEXT, new_status TEXT,
  assessment_id TEXT, changed INTEGER
);
CREATE TABLE IF NOT EXISTS alerts (
  alert_id TEXT PRIMARY KEY, run_id TEXT, pillar_uid TEXT, accession TEXT, as_of TEXT,
  old_status TEXT, new_status TEXT, kind TEXT CHECK (kind IN ('status_change','review')),
  needs_review INTEGER, reason TEXT, card_line TEXT,
  analyst_feedback TEXT CHECK (analyst_feedback IN ('agree','disagree') OR analyst_feedback IS NULL),
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS llm_calls (
  call_id TEXT PRIMARY KEY, run_id TEXT, step TEXT, model TEXT,
  input_tokens INTEGER, output_tokens INTEGER, latency_ms INTEGER, ok INTEGER, error TEXT
);
CREATE TABLE IF NOT EXISTS failures (
  failure_id TEXT PRIMARY KEY, run_id TEXT, category TEXT, pillar_uid TEXT,
  accession TEXT, detail TEXT, detected_by TEXT CHECK (detected_by IN ('auto','manual'))
);
```

### 6.2 Shared types (`schemas.py`)

```python
from typing import Literal
from pydantic import BaseModel, Field

Verdict = Literal["INTACT", "WEAKENING", "BROKEN", "NO_NEW_EVIDENCE", "UNCERTAIN"]
Status = Literal["INTACT", "WEAKENING", "BROKEN"]

class Pillar(BaseModel):
    pillar_id: str
    statement: str
    confirms_if: str
    breaks_if: str
    evidence_sources: list[str]
    keywords: list[str] = []
    testability: Literal["high", "medium", "low"] = "medium"

class Decomposition(BaseModel):
    pillars: list[Pillar] = Field(min_length=3, max_length=5)
    untestable_claims: list[str] = []

class FilingRecord(BaseModel):
    accession: str; cik: str; form: str; filing_date: str
    report_date: str | None = None; items: list[str] = []
    primary_doc: str; is_amendment: bool = False

class Section(BaseModel):
    section_id: str; accession: str; form: str; filing_date: str
    code: str; title: str; text: str; word_count: int

class Route(BaseModel):
    pillar_id: str; touched: bool
    section_ids: list[str] = Field(default=[], max_length=4); reason: str

class Quote(BaseModel):
    section_id: str; text: str

class Assessment(BaseModel):
    pillar_id: str; verdict: Verdict
    confidence: Literal["high", "medium", "low"]
    criteria_met: Literal["confirms_if", "breaks_if", "neither", "both"]
    rationale: str; quotes: list[Quote] = Field(default=[], max_length=3)
    missing_information: str | None = None

class VerifiedQuote(Quote):
    match_type: Literal["exact", "normalized", "none"]
    char_offset: int | None; paragraph_no: int | None
```

### 6.3 Modules

Each entry: purpose, public functions, caller. Owner workstream in brackets.

`config.py` [A]. Loads `.env`; exposes `SEC_USER_AGENT`, `ANTHROPIC_API_KEY`, `MODEL_STRONG`, `MODEL_FAST`, `DB_PATH`, `CACHE_DIR`, `SEC_MAX_RPS=5`, `ASSESS_MAX_TOOL_CALLS=4`, `EXCERPT_WORD_BUDGET=6000`. Called by everything.

`db.py` [A]. Schema and connection.

```python
def connect(db_path: str | None = None) -> sqlite3.Connection:
    """Open the SQLite DB with row_factory=sqlite3.Row and foreign keys on."""
def init_db(conn: sqlite3.Connection) -> None:
    """Create all tables if missing. Idempotent."""
def new_run_id(label: str) -> str:
    """Return '<label>-<UTC timestamp>' used to tag rows from one run."""
```

`edgar_client.py` [A]. HTTP with User-Agent, throttle, retry, disk cache. Called by `filings.py`.

```python
def get(url: str, cache_path: Path | None = None) -> bytes:
    """GET url with declared User-Agent, <= SEC_MAX_RPS, retry on 429/503.
    If cache_path exists, return its bytes without a request; else write it."""
def get_json(url: str, cache_path: Path | None = None) -> dict: ...
```

`filings.py` [A]. Called by `scripts/ingest.py`, `monitor.py`, Streamlit "add position".

```python
def resolve_cik(ticker: str) -> tuple[str, str]:
    """Return (10-digit CIK, company name). Raises KeyError if unknown."""
def list_filings(cik: str, start: str, end: str,
                 forms: tuple[str, ...] = ("10-K", "10-Q", "8-K")) -> list[FilingRecord]:
    """Filings with start <= filing_date <= end, including /A amendments,
    reading older submissions pages when needed. Sorted by (filing_date, accession)."""
def download_filing(rec: FilingRecord) -> dict[str, Path]:
    """Download primary doc and, for 8-Ks, EX-99.1. Returns {'primary': p, 'ex99_1': p?}."""
def ingest(conn, ticker: str, start: str, end: str) -> int:
    """resolve -> list -> download -> parser.split -> insert filings and sections.
    Returns number of filings ingested. Idempotent."""
```

`parser.py` [A]. Called by `filings.ingest`.

```python
def html_to_text(html: bytes) -> str:
    """Visible text, tables flattened with ' | ', whitespace and quotes normalized."""
def split_sections(text: str, form: str, accession: str) -> tuple[list[Section], str]:
    """Split by form-specific item headings, skipping TOC duplicates.
    Returns (sections, parse_quality) with parse_quality in {'ok','fallback','failed'}."""
def chunk_text(text: str, words: int = 1000) -> list[str]:
    """Split at paragraph breaks into ~words-sized chunks."""
```

`retrieval.py` [A]. The only read path into filings and sections. Called by `tools.py`, `route.py`, `assess.py`, eval baseline.

```python
def filings_for(conn, cik: str, as_of: str, start: str | None = None) -> list[FilingRecord]: ...
def sections_for_filing(conn, accession: str) -> list[Section]: ...
def get_section(conn, section_id: str, as_of: str) -> Section:
    """Raise PermissionError if the section's filing_date > as_of."""
def search_sections(conn, cik: str, as_of: str, query: str,
                    form_types: list[str], max_results: int = 5) -> list[dict]:
    """Rank sections filed on or before as_of by query-term counts (title hits x2).
    Return [{section_id, form, filing_date, title, snippet}]."""
def keyword_hits(section: Section, keywords: list[str]) -> int: ...
```

`verify.py` [A]. Called by `monitor.py` and eval.

```python
def normalize(s: str) -> str:
    """Collapse whitespace, straighten quotes and dashes, strip."""
def verify_quote(quote: Quote, section_text: str) -> VerifiedQuote:
    """'exact' if quote.text is a substring of section_text; 'normalized' if it
    matches after normalize(); else 'none'. Sets char_offset and paragraph_no."""
def verify_assessment(conn, a: Assessment) -> list[VerifiedQuote]: ...
```

`llm.py` [B]. Claude API wrapper. Called by `decompose.py`, `route.py`, `assess.py`.

```python
def call_structured(step: str, model: str, system: str, user: str,
                    tool_name: str, output_model: type[BaseModel],
                    run_id: str, max_tokens: int = 2000) -> BaseModel:
    """Single call with tool_choice forced to tool_name, whose input_schema is
    output_model.model_json_schema(). Validates; retries once with the error.
    Logs tokens and latency to llm_calls."""
def run_tool_loop(step: str, model: str, system: str, user: str,
                  tools: list[dict], handlers: dict[str, Callable[..., Any]],
                  terminal_tool: str, output_model: type[BaseModel],
                  max_tool_calls: int, run_id: str) -> tuple[BaseModel, list[dict]]:
    """Loop with tool_choice='any'. Executes handler for each non-terminal tool
    call and returns results as tool_result blocks. After max_tool_calls, forces
    terminal_tool. Returns (validated output, tool trace)."""
```

`prompts.py` [B]. The three prompts in 4.2 as constants plus `render_pillars_block`, `render_sections_table`, `render_excerpts_block`, `render_prior_block`.

`decompose.py` [B]. Called by Streamlit and `scripts/decompose_all.py`.

```python
def decompose(thesis_text: str, ticker: str, company: str, thesis_date: str,
              run_id: str) -> Decomposition: ...
def save_proposed(conn, thesis_id: str, d: Decomposition) -> None:
    """Insert pillars with approval_state='proposed' and original_json."""
def approve(conn, pillar_uid: str, edited: Pillar | None) -> None:
    """Set 'approved' or 'edited' (if edited differs) and approved_at."""
def reject(conn, pillar_uid: str) -> None: ...
```

`route.py` [B]. Called by `monitor.py`.

```python
def build_section_table(sections: list[Section], pillars: list[Pillar]) -> str: ...
def route(filing: FilingRecord, sections: list[Section], pillars: list[Pillar],
          run_id: str) -> list[Route]:
    """Cheap model call. Code then adds any pillar with >= 3 keyword hits in a
    section the model left out (recall backstop)."""
```

`tools.py` [B]. Called by `assess.py`.

```python
def make_tools(conn, cik: str, as_of: str, run_id: str, pillar_uid_prefix: str
               ) -> tuple[list[dict], dict[str, Callable]]:
    """Return Claude tool specs and handlers with cik/as_of/run_id bound."""
```

`assess.py` [B]. Called by `monitor.py`.

```python
def build_excerpts(sections: list[Section], pillar: Pillar, budget_words: int) -> str:
    """Paragraphs containing pillar keywords plus one neighbor each side, tagged
    [section_id], truncated to budget. Whole section if it fits."""
def assess(conn, thesis_row, pillar: Pillar, current_status: str,
           filing: FilingRecord, routed: list[Section], run_id: str
           ) -> tuple[Assessment, list[dict]]: ...
```

`state.py` [B]. Called by `monitor.py`.

```python
def current_status(conn, pillar_uid: str, run_id: str) -> str: ...
def apply_assessment(conn, pillar_uid: str, a: Assessment, vq: list[VerifiedQuote],
                     filing: FilingRecord, run_id: str, parse_quality: str) -> dict:
    """1) If verdict in {INTACT,WEAKENING,BROKEN} and no quote verified -> UNCERTAIN.
    2) Status rules from section 4.1 (carry forward, BROKEN->INTACT hysteresis).
    3) Write assessment, quotes, status_history. 4) Alert on change only (weak verdicts
    were self-checked before this call). Returns {'old','new','alert_id'|None}."""
def card_line(pillar_id: str, old: str, new: str, filing: FilingRecord,
              vq: VerifiedQuote, section_title: str, confidence: str) -> str:
    """'P2 BROKEN (was INTACT). 10-Q filed 2024-05-02, Part II Item 2, para 3:
    "<quote>". Confidence: high. Suggested action: review position.'"""
```

`monitor.py` [B]. Orchestrator. Called by Streamlit "run to date" and `eval/run_eval.py`.

```python
def process_filing(conn, thesis_id: str, accession: str, run_id: str) -> list[dict]:
    """Route, then for each touched pillar: assess, verify, apply. Returns state changes."""
def run_timeline(conn, thesis_id: str, until: str, run_id: str) -> None:
    """Process all filings from thesis_date to until in order. Skips filings
    already processed for this run_id."""
```

Card suggested actions (code): BROKEN → "Review position." WEAKENING → "Re-read thesis assumption before next filing." Review-only alert → "Read the cited section."

---

## 7. Evaluation harness

### Dataset format (`data/private/eval/`, gitignored)

- `theses.jsonl`: `{thesis_id, ticker, thesis_date, window_end, text_path, split, mask_terms}`. Split: 1 thesis `dev` (prompt iteration only), 5 `test` `[ASSUMPTION: 6 theses available]`.
- `pillars_frozen.jsonl`: approved pillars per thesis plus `baseline_keywords` written by a human. Frozen in block 1 today; labels and all runs use these, so later prompt changes cannot invalidate labels.
- `labels_<labeler>.csv`: `thesis_id, pillar_id, quarter, label, evidence_accession, evidence_note, minutes_spent`. `quarter` is Q1 to Q4, consecutive 3-month windows starting at the thesis date. `label` is one of INTACT, WEAKENING, BROKEN, NO_NEW_EVIDENCE: the pillar's state judged from that quarter's filings, or NO_NEW_EVIDENCE if nothing in the quarter bears on it.
- `labelers.csv`: `labeler, thesis_id, knew_outcome (Y/N)`.
- `labels_final.csv` and `disagreements.csv`: `thesis_id, pillar_id, quarter, label_a, label_b, final, reason`.

Size: 6 theses × ~4 pillars × 4 quarters ≈ 96 labels per person. Time per person: `[__]` hours `[ASSUMPTION: 3 to 5]`.

### Labeling protocol

1. Labelers work independently and never look at agent output for test theses before submitting labels.
2. Label quarter by quarter in order, reading only that quarter's filings (the Streamlit "filing reader" page or the cached files). Record the accession and a one-line note for every non-NNE label.
3. Record `knew_outcome` per position before starting.
4. Compute Cohen's kappa between labelers before resolution. This is the human agreement ceiling.
5. Resolve every disagreement together in one session; log both labels, the final label and a one-line reason in `disagreements.csv`.

### Comparing agent to labels

The agent runs per filing; labels are per quarter. Agent quarter label: if every verdict for that pillar in the quarter is NO_NEW_EVIDENCE (or the pillar was never routed), NO_NEW_EVIDENCE; if the only non-NNE verdicts are UNCERTAIN, UNCERTAIN; otherwise the pillar's status at quarter end.

### Metrics (`eval/metrics.py`)

| Metric | Definition |
|---|---|
| Agreement | share of pillar-quarters where agent label = final human label; also Cohen's kappa |
| Confusion matrix | 4 human classes × 5 agent classes (adds UNCERTAIN) |
| Recall on BROKEN | strict: agent BROKEN / human BROKEN; lenient: agent BROKEN or WEAKENING / human BROKEN |
| Quote verification | verified quotes / all quotes, split into exact and normalized |
| False alerts per position per quarter | agent status changes in quarters where the human status (NNE carries forward) did not change to the same value, divided by positions × quarters |
| Alert volume | alerts per position per quarter, agent vs baseline |
| Routing recall | human pillar-quarters with new evidence where the agent assessed that pillar at least once |
| Abstention rate | UNCERTAIN share of agent quarter labels |
| Pillar acceptance | share of proposed pillars approved unchanged, edited, rejected |
| Cost and latency | tokens and seconds per filing from `llm_calls` |

Results: all `[__]` until the block 4 test run.

### Baseline (`eval/baseline.py`)

A keyword-alert rule representing today's ticker and filing alerts. Per pillar, using human-written `baseline_keywords` and a fixed negative-term list (`decline, decrease, suspend, terminate, impair, restructur, below, lower, delay, loss, cut, pause`):

- no pillar keyword in the filing → NO_NEW_EVIDENCE;
- keyword present, no negative term within 30 words → INTACT;
- 1 to 2 keyword-negative co-occurrences → WEAKENING;
- 3 or more → BROKEN.

Same status rules and metrics as the agent. A second line reports the naive filing tracker: one alert per 8-K, 10-Q and 10-K.

### Failure-mode log (`eval/failures.py`, table `failures`)

| Category | Detection | Recorded |
|---|---|---|
| unverified_quote | `verify.py` match_type = none | auto, per quote |
| missed_break | human BROKEN, agent not BROKEN/WEAKENING | auto, per pillar-quarter |
| false_alert | agent status change not matched by human change | auto |
| routing_miss | human new evidence, pillar never routed in quarter | auto |
| over_abstention | agent UNCERTAIN or NNE where human labeled a status with evidence | auto |
| hindsight_leakage | rationale mentions a date after as_of; masked ablation flips verdict | auto + manual review |
| parse_failure | parse_quality fallback or failed | auto |
| stale_evidence | a verified quote also appears in an earlier filing already assessed for the pillar (e.g. 10-Q repeating the 8-K release) | auto |
| schema_error | invalid tool output after retry | auto from `llm_calls` |
| wrong_criterion | rationale applies the wrong criterion or misreads a number | manual, on a sample of 20 assessments |

### One command

```bash
python -m eval.run_eval --split test --run-name v1 [--mask] [--baseline-only] [--limit N]
```

Ingests filings if missing, runs `monitor.run_timeline` for each thesis to `window_end`, runs the baseline, computes metrics and writes `reports/<run>/results.md`, `metrics.json`, `confusion.csv`, `per_item.csv`, `failures.csv`.

---

## 8. Interface (Streamlit)

One app, `app/streamlit_app.py`, with sidebar pages.

```text
[1. Add position]
+----------------------------------------------------------+
| Ticker [____]   Thesis date [2023-06-15]                 |
| Thesis text                                              |
| [                                                      ] |
| [                                                      ] |
| (Decompose into pillars)                                 |
| Untestable claims: valuation upside; sentiment            |
+----------------------------------------------------------+

[2. Approve pillars]
+----------------------------------------------------------+
| P1  Statement [_______________________]  testability: high|
|     Confirms if [_________________________]               |
|     Breaks if   [_________________________]               |
|     Keywords    [buyback, repurchase, ...]                |
|     (Approve) (Reject)                                    |
| P2  ...                                                  |
| (Start monitoring)  approved 3/4                          |
+----------------------------------------------------------+

[3. Positions]  as-of [2024-06-30]  (Run monitor to date)
+-------+--------+-----------+-----------+-----------------+
| Ticker| Worst  | Changes   | Review    | Last filing     |
| XYZ   | BROKEN | 2         | 1         | 10-Q 2024-05-02 |
| ABC   | INTACT | 0         | 0         | 8-K 2024-06-11  |
+-------+--------+-----------+-----------+-----------------+
Status card: XYZ
  P1 INTACT      Revenue mix shifting to recurring     [history v]
  P2 BROKEN (was INTACT). 10-Q filed 2024-05-02, Part II Item 2,
     para 3: "..."  Confidence: high. Suggested action: review position.
  P3 WEAKENING   ...
  P4 NO NEW EVIDENCE since 2024-02-20
  [timeline: Q1 I I I I | Q2 I W I I | Q3 I B W I ...]

[4. Alerts]
+------------+--------+------+--------------------+----------------+
| Date       | Ticker | Pill.| Change             | Feedback       |
| 2024-05-02 | XYZ    | P2   | INTACT -> BROKEN * | (agree)(disag.)|
| 2024-03-01 | XYZ    | P3   | review: uncertain  | (agree)(disag.)|
+------------+--------+------+--------------------+----------------+
* needs review. Click row: rationale, all quotes, tool trace.

[5. Filing reader]  (for labeling)  ticker, quarter -> list of filings
and sections, full text, keyword highlight. Never shows agent output.
```

---

## 9. Repo structure

```text
thesis-monitor/
├── README.md
├── docs/
│   ├── spec.md
│   └── examples/demo_thesis.md        (written by us, committed)
├── requirements.txt
├── .env.example
├── .gitignore
├── thesis_monitor/
│   ├── __init__.py
│   ├── config.py        db.py         schemas.py
│   ├── edgar_client.py  filings.py    parser.py
│   ├── retrieval.py     verify.py
│   ├── llm.py           prompts.py
│   ├── decompose.py     route.py      tools.py      assess.py
│   ├── state.py         monitor.py
├── app/
│   └── streamlit_app.py
├── eval/
│   ├── __init__.py
│   ├── dataset.py       baseline.py   metrics.py
│   ├── failures.py      run_eval.py
│   └── label_template.csv
├── scripts/
│   ├── ingest.py        decompose_all.py
├── tests/
│   ├── test_parser.py   test_verify.py
│   ├── test_point_in_time.py          test_state.py
│   └── fixtures/        (one small public 10-Q and 8-K)
├── data/                              (never committed)
│   ├── cache/                         (gitignored)
│   └── private/                       (gitignored: theses, pillars, labels)
└── reports/                           (results.md committed; raw csv optional)
```

`.env.example`:

```bash
ANTHROPIC_API_KEY=
SEC_USER_AGENT="ThesisMonitor MIT-Sloan your_email@mit.edu"
MODEL_STRONG=claude-opus-5-5
MODEL_FAST=claude-haiku-5-5
DB_PATH=data/thesis_monitor.db
```

`requirements.txt` (pin with `pip freeze` on Friday):

```text
anthropic
requests
beautifulsoup4
lxml
pydantic>=2
python-dotenv
pandas
streamlit
pytest
```

`.gitignore`:

```text
.env
.env.*
!.env.example
data/private/
data/cache/
data/*.db
__pycache__/
*.pyc
.venv/
.streamlit/secrets.toml
reports/*/per_item.csv
```

---

## 10. README draft

````markdown
# Thesis Monitor

An agent that tracks whether an investment thesis still holds. An analyst pastes a
thesis; the agent splits it into 3 to 5 testable pillars, which the analyst
approves. On each new SEC filing, the agent decides which pillars the filing
touches, gathers evidence, rates each pillar INTACT / WEAKENING / BROKEN /
NO NEW EVIDENCE / UNCERTAIN with exact quotes, and alerts only on status changes.

Course project, MIT 15.071 The AI Edge, Fall 2026.

## Architecture

    EDGAR -> edgar_client/filings -> parser (sections) -> SQLite
    thesis -> decompose (LLM) -> analyst approval -> SQLite
    monitor, per filing in date order (as_of = filing date):
        route (fast LLM) -> assess (strong LLM, tool loop, max 4 calls)
        -> verify quotes (code) -> self-check weak verdicts (strong LLM)
        -> state: status, alert (code)
    Streamlit UI and eval harness read SQLite.

- LLMs read and judge (decompose, route, assess). Code fetches, parses,
  verifies quotes, tracks state and decides alerts.
- All filing reads go through `retrieval.py` with an `as_of` date; tools get
  `as_of` from code, so the model cannot read later filings.
- Structured output via forced tool calls validated with pydantic.
- State: one SQLite file; every row is tagged with a `run_id`.

## Setup

    git clone <repo> && cd thesis-monitor
    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env   # add ANTHROPIC_API_KEY and SEC_USER_AGENT (name + email)
    python -c "from thesis_monitor.db import connect, init_db; init_db(connect())"

The SEC requires a User-Agent with a contact email; the client throttles to
5 requests/second and caches every file under `data/cache/`.

## Usage

    # ingest filings for a ticker and window
    python scripts/ingest.py --ticker XYZ --start 2023-06-15 --end 2024-06-15
    # run the app (add position, approve pillars, run monitor to a date)
    streamlit run app/streamlit_app.py
    # or replay from the command line
    python -m thesis_monitor.monitor --thesis demo --until 2024-06-15

`docs/examples/demo_thesis.md` is a thesis we wrote for setup testing.

## Evaluation

    python -m eval.run_eval --split test --run-name v1

Runs the agent and a keyword-alert baseline over 6 theses (1 dev, 5 test),
each over the 12 months of filings after its date, against labels made
independently by two people and reconciled (kappa between labelers: [__]).
Writes `reports/<run>/results.md`.

| Metric (test split) | Agent | Keyword baseline |
|---|---|---|
| Agreement with labels | [__] | [__] |
| Recall on BROKEN (strict / lenient) | [__] / [__] | [__] / [__] |
| Quotes verified word for word | [__] | n/a |
| False alerts per position-quarter | [__] | [__] |
| Alerts per position-quarter | [__] | [__] |

The source theses are third-party write-ups and are not in the repo
(`data/private/`, gitignored). To reproduce, add your own theses in the
format of `eval/label_template.csv` and `docs/examples/`.

## Limitations

- Small evaluation set (5 test theses), labeled by two team members working independently.
- The model and the labelers may know how these stocks performed after the
  thesis dates. We mitigate with point-in-time retrieval, a quote gate, a
  lookahead check and a masked ablation, but cannot rule it out.
- Section splitting uses heading regexes; unusual filings fall back to chunks.
- Filings only: no transcripts, news or prices, so pillars about valuation or
  sentiment are listed as untestable.
- Not investment advice; the analyst makes every decision.
````

---

## 11. Build plan

### Workstreams

Workstream A, data layer + evaluation: `config`, `db`, `edgar_client`, `filings`, `parser`, `retrieval`, `verify`, `eval/*`, tests, filing reader page.

Workstream B, agent + app: `llm`, `prompts`, `decompose`, `route`, `tools`, `assess`, `state`, `monitor`, Streamlit pages 1 to 4.

Interface between them: `schemas.py`, the DDL in `db.py`, and the `retrieval.py` and `verify.py` signatures in section 6. Both write these together in the first hour on Friday and do not change them without telling the other. Until A's ingest works, B develops against `tests/fixtures/` loaded by a stub `retrieval_stub.py` with the same signatures.

Labeling is shared and independent by design: both builders label all theses.

### Today (Fri Dec 4): finish everything

Everything is built, evaluated and submitted today. Blocks run in order; A and B work in parallel within a block.

| Block | Workstream A | Workstream B | Joint |
|---|---|---|---|
| 1 | `edgar_client`, `filings.list_filings` + `download_filing`; ingest raw files for all 6 tickers | `llm.call_structured`, decompose prompt, `decompose_all.py` on 6 theses | First: repo, `.env`, `schemas.py`, `db.py`. Then: review and approve pillars, write `baseline_keywords`, freeze `pillars_frozen.jsonl`, assign dev/test split |
| 2 | `parser`, `retrieval`, `verify` + tests; point-in-time test | `route`, `tools`, `run_tool_loop`, `assess`, `state`, `monitor` CLI | End-to-end slice on the dev thesis (ingest → route → assess → verify → status timeline in CLI). Start test labeling |
| 3 | `baseline`, `metrics`, `failures`, `run_eval`; filing reader page | Streamlit pages 1 to 4; escalation rules; prompt iteration on dev thesis only | Finish labeling (each alone), kappa, resolution session, `labels_final.csv` |
| 4 | Freeze prompts, full test run v1, metrics review, manual tagging of 20 assessments | Fix bugs found in v1 (code only, not prompts), app polish for demo, masked ablation if time | Fill README results; code freeze |
| 5 | Rerun eval if bugs fixed (report v1 and v2 both) | Final README, repo check (no keys, no theses) | Submit |

### Must-have MVP

- Ingest and section-split 10-K, 10-Q, 8-K with EX-99.1 for 6 tickers.
- Decompose, approval with edit log.
- Route + assess with tool loop, quote verification, status rules, alerts, escalation.
- Streamlit pages 1 to 4.
- Labels from both builders with kappa and disagreement log.
- `run_eval` with all required metrics, keyword baseline, failure log.
- README with filled results.

### Stretch

- Masked ablation (`--mask`).
- `get_xbrl_fact` tool for buybacks and segment numbers.
- Analyst feedback buttons feeding an "agreement with analyst" metric.
- Sonnet vs Opus comparison on the assess step for cost.

### Cut first if behind

1. Masked ablation and XBRL tool.
2. Streamlit page 5 (label from cached files directly).
3. Reduce test set from 5 to 3 theses (keep both labelers on all).
4. Streamlit pages: keep 3 and 4 only; run decompose and approval in a script.
5. Never cut: quote verification, point-in-time filter, baseline, failure log.

---

## 12. Brief compliance checklist

| Brief requirement | Where it is demonstrated | Coverage |
|---|---|---|
| Agentic AI application for a meaningful business problem | Section 1; `monitor.py` loop; `assess.py` tool use | Fully |
| Identify knowledge, data, tools, external systems | Sections 4.3, 5; `edgar_client.py`, `tools.py`, README architecture | Fully |
| Design workflow | Section 1 workflow, section 3 diagram | Fully |
| Functional prototype demonstrating capabilities | Streamlit app, `monitor` CLI on demo thesis | Fully |
| Translate problem into well-defined tasks | Section 2 task table | Fully |
| Architecture and workflow design | Section 3, README | Fully |
| Thoughtful choices: models, prompts, knowledge sources, tools, agent behavior | Section 4 table, prompts in `prompts.py` | Fully |
| Rigorous evaluation with sample inputs and outputs | `eval/run_eval.py`, `reports/<run>/per_item.csv`, labeled dataset | Fully |
| Successful outcomes and failure modes | `results.md` examples section, `failures.csv` with 10 categories | Fully |
| Practical impact of workflow augmentation | Baseline comparison (alert volume, false alerts, recall on BROKEN), cost and latency per filing, pillar acceptance rate; argued in slides | Partly (measured on historical replay only, no live users) |
| Pathways to implementation, adoption, change management | Human control points (approval, feedback), escalation queue, alert-volume metric, README limitations; full argument in slides | Partly (the repo supplies the evidence, the slides make the case) |
| Understanding of value vs existing process | Keyword baseline representing today's alert tools | Fully |
| Requirements for deployment and adoption | README setup, SEC access rules, cost per filing from `llm_calls` | Partly (no production daily poller; documented as next step) |
| Limitations and risks | README limitations, hindsight-leakage section, failure log | Fully |
| Honest analysis of imperfect system with diagnosis and recommendations | `results.md` must include a "diagnosis and recommendations" section driven by failure categories | Fully |
| Repo: application code | Section 9 tree | Fully |
| Repo: one-page README for ML engineer (architecture, setup, usage) | Section 10 | Fully |

No requirement is marked "not covered". The three "partly" items are covered where a repo can cover them; the remainder sits in the slides, which are out of scope here.

---

## Decisions made

These were open during the build. Each is now settled; the outcome follows the original question.

1. Assess model: kept Opus 5.5. Run v1 cost $21.33 for 5 theses; Sonnet is a recommendation in reports/v1/results.md.
2. Evaluation unit: pillar × quarter.
3. Quarters: 3-month windows from the thesis date.
4. Initial status: INTACT at approval.
5. BROKEN → INTACT hysteresis: on. BROKEN steps down to WEAKENING unless the assessor is highly confident.
6. Router backstop: 3 keyword hits (BACKSTOP_HITS in route.py).
7. Citations: section and paragraph.
8. XBRL numbers: not used as evidence; quotes come from filing text only.
