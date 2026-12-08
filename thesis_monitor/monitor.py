"""Orchestrator (docs/spec.md 6.3): replay a position's filings in date order.
For each filing: route, then for each touched pillar assess, verify, self-check a weak
verdict (docs/self_check_spec.md) and apply.

CLI:  python -m thesis_monitor.monitor --thesis <thesis_id> --until 2024-06-15 [--run-id app]
"""
import argparse
import json
import uuid
from contextlib import closing

from thesis_monitor import assess, config, db, notable, prompts, route, selfcheck, state, tools
from thesis_monitor.schemas import FilingRecord, Pillar

FAR_FUTURE = "9999-12-31"
BUDGET_USD = 2.0  # per run_timeline call (one "agent run"); the CLI's --budget sets it
PRICE_PER_MTOK = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0),
                  "claude-haiku-5-5": (0.10, 0.50)}  # (input, output) USD, from the claude-api docs


def run_cost(conn, run_id: str) -> float:
    """USD spent so far by this run, from llm_calls. Unknown models priced as Opus."""
    total = 0.0
    for r in conn.execute("SELECT model, SUM(input_tokens) i, SUM(output_tokens) o FROM llm_calls"
                          " WHERE run_id = ? GROUP BY model", (run_id,)):
        pin, pout = PRICE_PER_MTOK.get(r["model"], PRICE_PER_MTOK["claude-opus-5-5"])
        total += ((r["i"] or 0) * pin + (r["o"] or 0) * pout) / 1e6
    return total


def _thesis(conn, thesis_id: str):
    row = conn.execute("SELECT * FROM theses WHERE thesis_id = ?", (thesis_id,)).fetchone()
    if row is None:
        raise KeyError(f"unknown thesis {thesis_id}")
    return row


def _approved_pillars(conn, thesis_id: str) -> list[Pillar]:
    rows = conn.execute("SELECT * FROM pillars WHERE thesis_id = ? AND approval_state IN"
                        " ('approved', 'edited') ORDER BY pillar_id", (thesis_id,)).fetchall()
    return [Pillar(pillar_id=r["pillar_id"], statement=r["statement"], confirms_if=r["confirms_if"],
                   breaks_if=r["breaks_if"], evidence_sources=json.loads(r["evidence_sources"] or "[]"),
                   keywords=json.loads(r["keywords"] or "[]"), testability=r["testability"] or "medium")
            for r in rows]


def _done_pillars(conn, run_id: str, accession: str) -> set[str]:
    """pillar_uids (any thesis) that already have a history row for this filing in this run."""
    return {r["pillar_uid"] for r in conn.execute(
        "SELECT pillar_uid FROM status_history WHERE run_id = ? AND accession = ?", (run_id, accession))}


def _uids(thesis_id: str, pillars: list[Pillar]) -> set[str]:
    return {f"{thesis_id}:{p.pillar_id}" for p in pillars}


def _record_failure(conn, run_id: str, category: str, pillar_uid: str, accession: str, detail: str) -> None:
    with conn:
        conn.execute("INSERT INTO failures (failure_id, run_id, category, pillar_uid, accession, detail,"
                     " detected_by) VALUES (?, ?, ?, ?, ?, ?, 'auto')",
                     (uuid.uuid4().hex, run_id, category, pillar_uid, accession, detail[:2000]))


def _no_sections(conn, thesis_id: str, todo: list[Pillar], filing: FilingRecord, run_id: str,
                 parse_quality: str) -> None:
    """Nothing to read: no router call. Statuses carry forward and the failure is logged
    in `failures` (no review card: there is no evidence for anyone to judge)."""
    _record_failure(conn, run_id, "no_sections", None, filing.accession, f"parse_quality={parse_quality}")
    if filing.form.split("/")[0] in ("10-K", "10-Q"):  # a major filing went unread: say so in the run output
        print(f"WARNING {filing.form} {filing.accession} filed {filing.filing_date} has no readable sections; "
              "statuses carried forward without reading it.")
    with conn:
        for p in todo:
            uid = f"{thesis_id}:{p.pillar_id}"
            cur = state.current_status(conn, uid, run_id)
            conn.execute("INSERT INTO status_history (run_id, pillar_uid, as_of, accession, old_status,"
                         " new_status, assessment_id, changed) VALUES (?, ?, ?, ?, ?, ?, NULL, 0)",
                         (run_id, uid, filing.filing_date, filing.accession, cur, cur))


def _self_check(conn, thesis, p: Pillar, current: str, filing: FilingRecord, a, vq, reasons: list[str],
                by_id: dict, routed: list, run_id: str):
    """Re-check a weak verdict once (docs/self_check_spec.md). Returns (first assessment,
    assessment to apply, its verified quotes, one-line outcome, tool-trace entry)."""
    from thesis_monitor import retrieval, verify  # Workstream A
    uid = f"{thesis['thesis_id']}:{p.pillar_id}"
    # Show this filing's cited sections plus any earlier section the verdict quoted (a trend
    # verdict's comparison figure), read through retrieval with the same point-in-time bound.
    visible = {f.accession for f in retrieval.filings_for(conn, thesis["cik"], filing.filing_date,
                                                          as_of_accession=filing.accession)}
    shown = []
    for sid in dict.fromkeys(q.section_id for q in vq):
        if sid in by_id:
            shown.append(by_id[sid])
            continue
        try:
            s = retrieval.get_section(conn, sid, filing.filing_date, as_of_accession=filing.accession)
        except (KeyError, PermissionError):
            continue
        if s.accession in visible:  # never another company's filing
            shown.append(s)
    if not any(s.section_id in by_id for s in shown):  # no section of this filing cited
        shown = routed + shown
    _, handlers = tools.make_tools(conn, thesis["cik"], filing.filing_date, run_id, f"{thesis['thesis_id']}:")
    prior = prompts.render_prior_block(handlers["get_prior_assessments"](pillar_id=p.pillar_id, n=2))

    first = a
    a = selfcheck.self_check(p, current, filing, first, vq, reasons, shown, prior, run_id)
    vq = verify.verify_assessment(conn, a)
    outcome = f"self-check: confirmed {first.verdict}"
    if a.verdict != first.verdict:
        outcome = f"self-check: {first.verdict} -> {a.verdict}"
        # A revised verdict gets no second check, so a status-moving one must not be weak
        # itself. Parse quality is about the filing, not the verdict, so it is left out.
        still = state.check_reasons(conn, uid, a, vq, filing, run_id, "ok")
        if a.verdict in state.MOVES and still:
            # ponytail: two disagreeing answers, the second still weak, move nothing; the next
            # filing is assessed fresh. A second round would cost another strong-model call.
            outcome += f", still weak ({'; '.join(still)}); held as UNCERTAIN"
            a = a.model_copy(update={"verdict": "UNCERTAIN"})
    entry = {"tool": "self_check", "args": {"reasons": reasons}, "outcome": outcome,
             "first": first.model_dump(), "n_results": 1}  # the assessor's own answer, kept
    return first, a, vq, outcome, entry


def process_filing(conn, thesis_id: str, accession: str, run_id: str) -> list[dict]:
    """Route, then for each touched pillar: assess, verify, apply. Returns state changes.
    Every approved pillar gets a status_history row for this filing (untouched ones carry
    their status forward), so a crashed run resumes with only the missing pillars."""
    from thesis_monitor import retrieval, verify  # Workstream A; lazy so this file loads first

    thesis = _thesis(conn, thesis_id)
    pillars = _approved_pillars(conn, thesis_id)
    done = _done_pillars(conn, run_id, accession)
    todo = [p for p in pillars if f"{thesis_id}:{p.pillar_id}" not in done]
    if not todo:
        return []
    # Metadata lookup for this one accession; the date bound is irrelevant here.
    filing: FilingRecord = next(f for f in retrieval.filings_for(conn, thesis["cik"], FAR_FUTURE)
                                if f.accession == accession)
    sections = retrieval.sections_for_filing(conn, accession)
    parse_quality = retrieval.parse_quality_for(conn, accession)

    if not sections or parse_quality == "failed":
        _no_sections(conn, thesis_id, todo, filing, run_id, parse_quality)
        return []
    if config.NOTABLE_ITEMS:  # opt-in: other notable items that touch no pillar (notable.py)
        try:
            notable.note_filing(conn, thesis_id, filing, sections, pillars, run_id)
        except Exception as e:  # an extra; it must never stop the pillar monitoring
            conn.rollback()
            _record_failure(conn, run_id, "notable_error", None, accession, f"{thesis_id}: {e!r}")
    routes = {r.pillar_id: r for r in route.route(filing, sections, todo, run_id)}
    by_id = {s.section_id: s for s in sections}
    changes = []
    for p in todo:
        uid = f"{thesis_id}:{p.pillar_id}"
        current = state.current_status(conn, uid, run_id)
        r = routes[p.pillar_id]
        routed = [by_id[sid] for sid in r.section_ids if sid in by_id]
        if r.touched and not routed:  # touched but no usable section: read the whole filing
            routed = sections  # build_excerpts ranks by keyword hits and holds the budget
        if not (r.touched and routed):  # untouched: carry the status forward, no LLM call
            with conn:
                conn.execute("INSERT INTO status_history (run_id, pillar_uid, as_of, accession, old_status,"
                             " new_status, assessment_id, changed) VALUES (?, ?, ?, ?, ?, ?, NULL, 0)",
                             (run_id, uid, filing.filing_date, accession, current, current))
            continue
        conn.commit()  # llm.py logs on its own connection; never call it with a write open
        try:
            a, trace = assess.assess(conn, thesis, p, current, filing, routed, run_id)
            n_tools = len(trace)  # tool calls only; the self-check entry below is not one
            vq = verify.verify_assessment(conn, a)
            reasons = state.check_reasons(conn, uid, a, vq, filing, run_id, parse_quality)
            first = checked = None
            if reasons:  # weak verdict: the agent re-checks it once instead of asking a person
                first, a, vq, checked, entry = _self_check(conn, thesis, p, current, filing, a, vq, reasons,
                                                           by_id, routed, run_id)
                trace.append(entry)
            result = state.apply_assessment(conn, uid, a, vq, filing, run_id, parse_quality)
        except Exception as e:  # one pillar's failure must not stop the others
            conn.rollback()
            _record_failure(conn, run_id, "assess_error", uid, accession, repr(e))
            changes.append({"pillar_id": p.pillar_id, "error": repr(e)})
            continue
        with conn:  # trace and self-check outcome are not in apply_assessment's signature; store here
            # verdict_raw keeps the assessor's own verdict ("model said"), even after a self-check
            conn.execute("UPDATE assessments SET n_tool_calls = ?, tool_trace = ?, model = ?, verdict_raw = ?"
                         " WHERE assessment_id = ?",
                         (n_tools, json.dumps(trace), config.MODEL_STRONG, (first or a).verdict,
                          result["assessment_id"]))
            if checked and result["alert_id"]:
                conn.execute("UPDATE alerts SET reason = ? WHERE alert_id = ?",
                             (json.dumps(reasons + [checked]), result["alert_id"]))
        changes.append({"pillar_id": p.pillar_id, "verdict": a.verdict, "self_check": checked, **result})
    return changes


def run_timeline(conn, thesis_id: str, until: str, run_id: str) -> None:
    """Process all filings from thesis_date to until in order. Skips filings
    already processed for this run_id. Stops at the first filing with a failure:
    status must be applied in date order, so later filings wait until a rerun
    fills the gap. Also stops once this call has spent BUDGET_USD (llm_calls tokens)."""
    from thesis_monitor import retrieval  # Workstream A

    state.require_current_names(conn)
    thesis = _thesis(conn, thesis_id)
    wanted = _uids(thesis_id, _approved_pillars(conn, thesis_id))
    if not wanted:
        print(f"{thesis_id}: no approved pillars; approve some first")
        return
    spent_before = run_cost(conn, run_id)  # run_ids accumulate (e.g. "app"); cap this call only
    filings = sorted(retrieval.filings_for(conn, thesis["cik"], until, start=thesis["thesis_date"]),
                     key=lambda f: (f.filing_date, f.accession))  # spec 5: point-in-time order
    for f in filings:
        if wanted <= _done_pillars(conn, run_id, f.accession):  # every approved pillar done
            continue
        spent = run_cost(conn, run_id) - spent_before
        if spent >= BUDGET_USD:
            print(f"Stopped: this run spent ${spent:.2f} of its ${BUDGET_USD:.2f} budget. "
                  "Run again to continue (or raise --budget).")
            return
        try:
            changes = process_filing(conn, thesis_id, f.accession, run_id)
        except Exception as e:  # e.g. the router call failed; not marked done, so a rerun retries
            conn.rollback()
            _record_failure(conn, run_id, "filing_error", None, f.accession, repr(e))
            print(f"{f.filing_date} {f.form} {f.accession}: FAILED {e!r}. Stopped; rerun to resume.")
            return
        failed = [c for c in changes if "error" in c]
        ok = [c for c in changes if "error" not in c]
        moved = [c for c in ok if c["old"] != c["new"]]
        print(f"{f.filing_date} {f.form} {f.accession}: {len(ok)} assessed, {len(moved)} status changes")
        for c in failed:
            print(f"  {c['pillar_id']}: FAILED {c['error']}")
        for c in ok:
            if c["self_check"]:
                print(f"    {c['pillar_id']} {c['self_check']}")
            if c["alert_id"]:
                line = conn.execute("SELECT card_line FROM alerts WHERE alert_id = ?",
                                    (c["alert_id"],)).fetchone()["card_line"]
                print(f"    {line}")
        if failed:
            print("Stopped so status stays in date order; rerun to resume.")
            return


def main() -> None:
    global BUDGET_USD  # --budget sets the cap that run_timeline reads
    ap = argparse.ArgumentParser(description="Replay a position's filings up to a date.")
    ap.add_argument("--thesis", required=True)
    ap.add_argument("--until", required=True, help="ISO date, e.g. 2024-06-15")
    ap.add_argument("--run-id", default="app", help="reuse to resume; eval runs pass their own")
    ap.add_argument("--budget", type=float, default=BUDGET_USD, help="USD cap for this call, checked between filings")
    args = ap.parse_args()
    with closing(db.connect()) as conn:
        db.init_db(conn)
        BUDGET_USD = args.budget
        run_timeline(conn, args.thesis, args.until, args.run_id)


if __name__ == "__main__":
    main()
