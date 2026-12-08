"""One command for the evaluation (docs/spec.md section 7, docs/run_eval_spec.md).

Runs the agent over every thesis in a split, scores it against labels_final.csv
(the AI judges' answer key) and writes reports/<run-name>/.

    python -m eval.run_eval --split test --run-name v1 [--budget 30] [--limit N]

Reruns with the same --run-name resume the agent where it stopped; the budget
covers the whole run, across reruns. With --budget 0 no model is called: the
report is rewritten from what the database already holds.
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from thesis_monitor import db, monitor, retrieval, state
from thesis_monitor import filings as filings_module
from thesis_monitor.config import REPO_ROOT

from . import failures, metrics
from .dataset import (AGENT_LABELS, EVAL_DIR, HUMAN_LABELS,
                      load_frozen_pillars, load_labels, load_theses)

STATUSES = ("ON_TRACK", "TO_REVIEW", "INVALIDATED")


# --- pure helpers (tested offline in scripts/check_run_eval.py) ----------------


def statuses(labels: dict) -> dict:
    """Running status per pillar-quarter: NO_NEW_EVIDENCE and UNCERTAIN carry
    the previous status forward (metrics.status_series)."""
    out = {}
    for (thesis_id, pillar_id), quarters in metrics._group_by_pillar(labels).items():
        for quarter, status in metrics.status_series(quarters).items():
            out[(thesis_id, pillar_id, quarter)] = status
    return out


def status_agreement(system: dict, human: dict) -> dict:
    """Agreement on running status instead of raw labels. The jury that wrote
    labels_final.csv almost never says NO_NEW_EVIDENCE, so raw agreement counts
    every quiet quarter the agent reports honestly as a miss; this does not."""
    s, h = statuses(system), statuses(human)
    shared = sorted(set(human) & set(s))
    if not shared:
        return {"n": 0, "agreement": None, "kappa": None}
    a, b = [s[k] for k in shared], [h[k] for k in shared]
    return {"n": len(shared), "agreement": sum(x == y for x, y in zip(a, b)) / len(shared),
            "kappa": metrics.cohens_kappa(a, b, STATUSES)}


def per_item_rows(human: dict, agent: dict, assessed: set) -> list[list]:
    ha, aa = statuses(human), statuses(agent)
    return [[*k, human[k], agent.get(k, ""), ha.get(k, ""), aa.get(k, ""), int(k in assessed)]
            for k in sorted(human)]


def fill_unassessed(agent: dict, keys) -> dict:
    """A pillar-quarter the agent never assessed is NO_NEW_EVIDENCE (spec section 7)."""
    return {k: agent.get(k, "NO_NEW_EVIDENCE") for k in keys}


def only(labels: dict, thesis_ids: set) -> dict:
    return {k: v for k, v in labels.items() if k[0] in thesis_ids}


def per_thesis(agent: dict, human: dict) -> dict:
    """Agreement per thesis, so one company with many filings can't dominate the pooled numbers."""
    out = {}
    for tid in sorted({k[0] for k in human}):
        h = only(human, {tid})
        out[tid] = {"n": len(h),
                    "agent_raw": metrics.agreement(only(agent, {tid}), h)["agreement"],
                    "agent_status": status_agreement(only(agent, {tid}), h)["agreement"]}
    return out


# How each label is written in the report, which people read (the code names stay in the CSV files).
WORDS = {"ON_TRACK": "on track", "TO_REVIEW": "to review", "INVALIDATED": "invalidated",
         "NO_NEW_EVIDENCE": "no new evidence", "UNCERTAIN": "uncertain"}

EXAMPLE_KINDS = (  # (title, judges' label, agent label)
    ("Match: judges invalidated, Keystone invalidated", "INVALIDATED", "INVALIDATED"),
    ("Extra flag: judges to review, Keystone invalidated", "TO_REVIEW", "INVALIDATED"),
    ("Miss: judges to review, Keystone on track", "TO_REVIEW", "ON_TRACK"),
)


def _clip(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def examples(conn, run_id: str, theses: list, human: dict, agent: dict, per_kind: int = 2) -> list[dict]:
    """A few real cases per kind, with the agent's verified quote. Only public material
    (filing and quote); pillar text and rationales stay out because results.md is committed."""
    from .dataset import quarter_of
    by_id = {t.thesis_id: t for t in theses}
    out = []
    for title, jury_label, agent_label in EXAMPLE_KINDS:
        keys = [k for k in sorted(human) if human[k] == jury_label and agent.get(k) == agent_label]
        for tid, pid, quarter in keys[:per_kind]:
            t = by_id[tid]
            forms = {f.accession: (f.form, f.filing_date) for f in retrieval.filings_for(
                conn, _cik(conn, t), as_of=t.window_end, start=t.thesis_date)}
            hit = None
            for a in conn.execute(
                    "SELECT a.accession, a.as_of, q.text FROM assessments a JOIN evidence_quotes q "
                    "ON q.assessment_id = a.assessment_id WHERE a.run_id = ? AND a.pillar_uid = ? "
                    "AND a.verdict_final = ? AND q.match_type IN ('exact','normalized') "
                    # The quote must come from the filing being assessed (as state.py requires),
                    # and the order is fixed so a regenerated report picks the same quote.
                    "AND q.section_id LIKE a.accession || ':%' "
                    "ORDER BY a.as_of DESC, q.paragraph_no, q.quote_id",
                    (run_id, f"{tid}:{pid}", agent_label)):
                if quarter_of(t.thesis_date, a["as_of"]) == quarter:
                    hit = a
                    break
            form, date = forms.get(hit["accession"], ("?", "?")) if hit else ("", "")
            # No pillar id: in a public report it would tie the quote to a private pillar.
            out.append({"kind": title, "thesis_id": tid, "quarter": quarter,
                        "filing": f"{form} filed {date} ({hit['accession']})" if hit else "",
                        "quote": _clip(" ".join(hit["text"].split())) if hit else ""})
    return out


# --- running -------------------------------------------------------------------


def _cik(conn, thesis) -> str:
    row = conn.execute("SELECT cik FROM theses WHERE thesis_id = ?", (thesis.thesis_id,)).fetchone()
    if row is None:
        raise SystemExit(f"{thesis.thesis_id} is not in the database; run scripts.decompose_all first")
    return row["cik"]


def _progress(conn, thesis, cik: str, run_id: str) -> tuple[int, int]:
    """(filings fully processed by the agent, filings in the window)."""
    wanted = monitor._uids(thesis.thesis_id, monitor._approved_pillars(conn, thesis.thesis_id))
    fs = retrieval.filings_for(conn, cik, as_of=thesis.window_end, start=thesis.thesis_date)
    done = sum(1 for f in fs if wanted and wanted <= monitor._done_pillars(conn, run_id, f.accession))
    return done, len(fs)


def _failure_log(conn, run_id: str, agent: dict, human: dict, assessed: set) -> list[dict]:
    """The automatic detectors plus the monitor's own errors (filing_error,
    assess_error, no_sections), which explain why a thesis stopped early."""
    placeholders = ",".join("?" * len(failures.CATEGORIES))
    # Replace this run's earlier automatic findings so a rerun doesn't double count.
    conn.execute(f"DELETE FROM failures WHERE run_id = ? AND detected_by = 'auto' AND category IN "
                 f"({placeholders})", (run_id, *failures.CATEGORIES))
    found = failures.detect_all(conn, run_id, agent, human, assessed)
    found += [dict(r) for r in conn.execute(
        f"SELECT category, pillar_uid, accession, detail FROM failures WHERE run_id = ? "
        f"AND category NOT IN ({placeholders})", (run_id, *failures.CATEGORIES))]
    return found


def run(split: str, run_name: str, budget: float, limit: int | None,
        reports_dir: Path = REPO_ROOT / "reports") -> Path:
    run_id = f"eval-{run_name}"
    theses = load_theses(split=split)[:limit]
    pillars: dict[str, list] = {}
    for p in load_frozen_pillars():
        pillars.setdefault(p.thesis_id, []).append(p)
    labels_path = EVAL_DIR / "labels_final.csv"
    if not labels_path.exists():
        raise SystemExit(f"{labels_path} not found; run scripts.label_jury --merge first")
    ids = {t.thesis_id for t in theses}
    human = {(x.thesis_id, x.pillar_id, x.quarter): x.label
             for x in load_labels(labels_path) if x.thesis_id in ids}
    for t in theses:  # stop before any spend if a thesis can't be scored
        if t.thesis_id not in pillars:
            raise SystemExit(f"{t.thesis_id} has no pillars in pillars_frozen.jsonl")
        if not any(k[0] == t.thesis_id for k in human):
            raise SystemExit(f"{t.thesis_id} has no rows in labels_final.csv")

    agent, assessed, progress = {}, set(), {}
    saved_budget = monitor.BUDGET_USD
    try:
        with closing(db.connect()) as conn:
            db.init_db(conn)
            state.require_current_names(conn)
            for t in theses:
                cik = _cik(conn, t)
                if not retrieval.filings_for(conn, cik, as_of=t.window_end, start=t.thesis_date):
                    print(f"{t.thesis_id}: no filings stored, ingesting")
                    filings_module.ingest(conn, t.ticker, t.thesis_date, t.window_end)
                left = budget - monitor.run_cost(conn, run_id)
                if left <= 0:
                    print(f"{t.thesis_id}: budget ${budget:.2f} used up; skipped (rerun with a higher --budget)")
                else:
                    monitor.BUDGET_USD = left  # run_timeline caps each call at this
                    print(f"== {t.thesis_id}: agent run, ${left:.2f} left")
                    monitor.run_timeline(conn, t.thesis_id, until=t.window_end, run_id=run_id)
                progress[t.thesis_id] = _progress(conn, t, cik, run_id)
                keys = [k for k in human if k[0] == t.thesis_id]
                agent.update(fill_unassessed(
                    metrics.agent_quarter_labels(conn, run_id, t.thesis_id, t.thesis_date), keys))
                assessed |= metrics.assessed_keys(conn, run_id, t.thesis_id, t.thesis_date)

            # Score only theses the agent finished, so an unfinished thesis is never
            # read as a run of quiet quarters.
            scored = {tid for tid, (d, w) in progress.items() if w and d == w}
            h, a = only(human, scored), only(agent, scored)
            sa = {k for k in assessed if k[0] in scored}
            n = len(scored)
            m = {"run_id": run_id, "split": split, "labels": "AI judges, labels_final.csv, no human check",
                 "scored_theses": sorted(scored),
                 "agent": {
                     "agreement": metrics.agreement(a, h),
                     "status_agreement": status_agreement(a, h),
                     "recall_on_invalidated": metrics.recall_on_invalidated(a, h),
                     "false_alerts": metrics.false_alerts(a, h),
                     "alert_volume": metrics.alert_volume(a, n),
                     "abstention_rate": metrics.abstention_rate(a),
                     "routing_recall": metrics.routing_recall(sa, h),
                     "quote_verification": metrics.quote_verification(conn, run_id),
                     "cost_usd": monitor.run_cost(conn, run_id),
                     "cost_and_latency": metrics.cost_and_latency(conn, run_id)},
                 "pillar_acceptance": metrics.pillar_acceptance(conn, sorted(ids)),
                 "progress": {tid: {"filings_done": d, "filings_in_window": w, "scored": tid in scored}
                              for tid, (d, w) in progress.items()},
                 "label_counts": {"human": _count(h), "agent": _count(a)},
                 "per_thesis": per_thesis(a, h),
                 "examples": examples(conn, run_id, theses, h, a),
                 "models": [r[0] for r in conn.execute(
                     "SELECT DISTINCT model FROM llm_calls WHERE run_id = ?", (run_id,))]}
            findings = _failure_log(conn, run_id, a, h, sa)
            counts = failures.summarize([f for f in findings if f["category"] in failures.CATEGORIES])
            counts.update(Counter(f["category"] for f in findings if f["category"] not in failures.CATEGORIES))
            m["failures"] = counts
    finally:
        monitor.BUDGET_USD = saved_budget

    out = reports_dir / run_name
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(metrics.to_json(m) + "\n")
    _csv(out / "per_item.csv", ["thesis_id", "pillar_id", "quarter", "human", "agent",
                                "human_status", "agent_status", "agent_assessed"],
         per_item_rows(h, a, sa))
    confusion = metrics.confusion_matrix(a, h)
    _csv(out / "confusion.csv", ["human_label", *AGENT_LABELS],
         [[lab, *[row[x] for x in AGENT_LABELS]] for lab, row in confusion.items()])
    _csv(out / "failures.csv", ["category", "pillar_uid", "accession", "detail"],
         [[f["category"], f.get("pillar_uid") or "", f.get("accession") or "", f["detail"]] for f in findings])
    # notes.md holds the hand-written diagnosis; appending it keeps it through regeneration.
    notes = out / "notes.md"
    (out / "results.md").write_text(
        results_md(run_name, m, confusion)
        + (f"\n{notes.read_text()}" if notes.exists() else ""))
    return out


def _count(labels: dict) -> dict:
    return {lab: sum(v == lab for v in labels.values()) for lab in AGENT_LABELS}


def _csv(path: Path, header: list, rows: list) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


# --- report --------------------------------------------------------------------


def _get(d, *path):
    for key in path:
        if not isinstance(d, dict) or key not in d:
            return None
        d = d[key]
    return d


def _of(share, n) -> str:
    """A share written as a count, because the test is small: 0.725 of 80 -> '58 of 80'."""
    return "n/a" if share is None or not n else f"{round(share * n)} of {n}"


def _num(x, digits: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


# What each failure category means, in plain words, for the failure log in results.md.
FAILURE_MEANING = {
    "unverified_quote": "a quote the code could not find in the filing it cites",
    "missed_invalidation": "the judges said invalidated and Keystone did not even say to review",
    "false_alert": "a rating change the judges did not make",
    "routing_miss": "a pillar with news that Keystone never read the filing for",
    "over_abstention": "Keystone answered uncertain or no news where the judges gave a rating",
    "hindsight_leakage": "a rationale that mentions a date after the filing (flagged automatically, sorted by hand)",
    "parse_failure": "a filing that could not be split into sections cleanly",
    "stale_evidence": "a quote that repeats one already used for the same pillar in an earlier filing",
    "schema_error": "a model call that never returned valid output, even after a retry",
    "wrong_criterion": "a rating judged against the wrong test (needs a manual review; none was done)",
}


def results_md(run_name: str, m: dict, confusion: dict | None) -> str:
    """The plain-language report: Keystone against an answer key written by AI judges.
    Shares are written as counts ("58 of 80") because the test is small."""
    a = m["agent"]
    judges, keystone = m["label_counts"]["human"], m["label_counts"]["agent"]
    n_checks = sum(judges.values())
    # The INVALIDATED calls in both directions: the judges' INVALIDATED checks Keystone also called
    # INVALIDATED, and Keystone's INVALIDATED calls the judges did not make.
    n_judges_invalidated = a["recall_on_invalidated"]["n_invalidated"]
    both_invalidated = round((a["recall_on_invalidated"]["strict"] or 0) * n_judges_invalidated)
    at_least_to_review = round((a["recall_on_invalidated"]["lenient"] or 0) * n_judges_invalidated)
    quotes = a["quote_verification"]
    rows = [  # (question, Keystone's figure)
        ("Checks where Keystone gave the judges' answer",
         _of(a["agreement"]["agreement"], a["agreement"]["n"])),
        ("Kappa: agreement beyond luck (0 = chance, 1 = perfect)", _num(a["agreement"]["kappa"])),
        ("Same count, keeping each pillar's last rating through quiet quarters",
         _of(a["status_agreement"]["agreement"], a["status_agreement"]["n"])),
        ("Kappa for that count", _num(a["status_agreement"]["kappa"])),
        ("Checks the judges called invalidated", str(n_judges_invalidated)),
        ("...of which Keystone also said invalidated", str(both_invalidated)),
        ("...of which Keystone said at least to review", str(at_least_to_review)),
        ("Checks Keystone called invalidated", str(keystone.get("INVALIDATED", 0))),
        ("...of which the judges did not (extra flags)", str(keystone.get("INVALIDATED", 0) - both_invalidated)),
        ("Rating changes per company per quarter", _num(a["alert_volume"]["per_position_quarter"])),
        ("...of which the judges made no such change", _num(a["false_alerts"]["false_per_position_quarter"])),
        ("Checks Keystone answered uncertain", _of(a["abstention_rate"], n_checks)),
        ("Checks with news where Keystone read the filing",
         _of(a["routing_recall"]["recall"], a["routing_recall"]["n"])),
        ("Quotes found word for word in the filing they cite",
         _of(quotes["verified_rate"], quotes["total_quotes"])),
    ]
    totals = a["cost_and_latency"]["totals"]
    cost = (f"${a['cost_usd']:.2f} over {totals.get('calls', 0)} model calls. Keystone assessed at least one "
            f"pillar in {totals.get('filings', 0)} filings; total model time averaged "
            f"{_num(totals.get('seconds_per_filing'), 1)} seconds for each of those filings.")
    acc = m["pillar_acceptance"]
    lines = [
        f"# Results: {run_name}",
        "",
        f"Run id `{m['run_id']}`, split `{m['split']}`, written {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
        f"Models: {', '.join(m['models']) or 'none'}.",
        "",
        f"This report compares Keystone, the agent being tested, with an answer key ({m['labels']}). The "
        "judges are a separate AI used only to write that answer key; they are not part of Keystone. This is "
        "one AI graded by another. Every agreement figure counts how often Keystone gave the judges' answer. "
        "None of them measures accuracy against human analysts, and all of them come from a single run, so "
        "they could change a lot if the run were repeated. A check is one pillar at the end of one quarter. "
        "The README explains the setup in plain words; how the judges work is in docs/details.md, Deviations "
        "from the spec.",
        "",
        "## Coverage",
        "",
        "Only theses that Keystone finished are scored.",
        "",
        "| Thesis | Filings Keystone processed | Filings in the 12-month window | Scored |",
        "|---|---|---|---|",
        *[f"| {tid} | {p['filings_done']} | {p['filings_in_window']} | {'yes' if p['scored'] else 'no'} |"
          for tid, p in m["progress"].items()],
        "",
        "## Keystone against the AI judges",
        "",
        f"{n_checks} checks. The judges said on track {judges.get('ON_TRACK', 0)} times, to review "
        f"{judges.get('TO_REVIEW', 0)}, invalidated {judges.get('INVALIDATED', 0)} and no new evidence "
        f"{judges.get('NO_NEW_EVIDENCE', 0)}. Keystone said on track {keystone.get('ON_TRACK', 0)} times, to review "
        f"{keystone.get('TO_REVIEW', 0)}, invalidated {keystone.get('INVALIDATED', 0)}, no new evidence "
        f"{keystone.get('NO_NEW_EVIDENCE', 0)} and uncertain {keystone.get('UNCERTAIN', 0)}.",
        "",
        "| Question | Keystone |",
        "|---|---|",
        *[f"| {q} | {value} |" for q, value in rows],
        "",
        "How to read it:",
        "",
        "- A match means Keystone and the judges gave the same answer for a check: on track, to review, "
        "invalidated or no new evidence.",
        "- Kappa removes the agreement two raters would reach by luck, given how often each answer appears.",
        "- Quiet quarters are quarters where a rater has nothing new to say about a pillar (no new evidence or "
        "uncertain). The \"last rating\" rows keep the pillar's previous rating there instead of counting the "
        "quiet answer.",
        "- The invalidated rows read in both directions: how many of the judges' invalidated checks Keystone also "
        "called invalidated, and how many of Keystone's invalidated calls the judges did not make.",
        "- Rating changes are counted once per pillar per quarter, over every company and quarter scored. The "
        "row under it counts the changes the judges did not make that quarter.",
        "- A quote found in the filing shows the evidence is real. It does not show that the quote supports "
        "the rating.",
        "",
        "## Cost",
        "",
        cost,
        "",
        "## Per thesis",
        "",
        "Checks where Keystone gave the judges' answer, per company. \"Last rating\" keeps the previous "
        "rating through quiet quarters.",
        "",
        "| Thesis | Keystone | Keystone, last rating |",
        "|---|---|---|",
        *[f"| {tid} | {_of(p['agent_raw'], p['n'])} | {_of(p['agent_status'], p['n'])} |"
          for tid, p in m["per_thesis"].items()],
        "",
    ]
    if m["examples"]:
        lines += ["## Examples", "",
                  "Real cases from this run, with the quote Keystone cited (found word for word in the filing). "
                  "Pillar ids and text are left out because the theses are private.", ""]
        for e in m["examples"]:
            lines += [f"- **{e['kind']}.** {e['thesis_id']} {e['quarter']}, "
                      f"{e['filing'] or 'no verified quote found'}"
                      + (f": \"{e['quote']}\"" if e["quote"] else ""), ""]
    if confusion is not None:
        lines += [
            "## How Keystone's answers line up with the judges'",
            "",
            "Each row is the judges' answer and each column is Keystone's answer for the same check. The diagonal, "
            "from top left to bottom right, counts the checks where they agree; every other cell is a disagreement.",
            "",
            "| Judges \\ Keystone | " + " | ".join(WORDS[x] for x in AGENT_LABELS) + " |",
            "|---|" + "---|" * len(AGENT_LABELS),
            *[f"| {WORDS[lab]} | " + " | ".join(str(confusion[lab][x]) for x in AGENT_LABELS) + " |"
              for lab in HUMAN_LABELS],
            "",
        ]
    lines += [
        "## Failure log",
        "",
        "Each kind of mistake is counted separately, because they need different fixes.",
        "",
        "| Kind | What it means | Count |",
        "|---|---|---|",
        *[f"| {c} | {FAILURE_MEANING.get(c, '')} | {k} |" for c, k in m["failures"].items()],
        "",
        (f"Pillars: {acc.get('approved', 0)} of {acc.get('n', 0)} were approved as drafted, "
         f"{acc.get('edited', 0)} edited and {acc.get('rejected', 0)} rejected."
         if isinstance(acc, dict) and "n" in acc else f"Pillar acceptance: {acc}."),
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the evaluation and write reports/<run-name>/.")
    ap.add_argument("--split", default="test")
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--budget", type=float, default=30.0,
                    help="USD cap for the agent over the whole run; checked between filings, "
                         "so one filing can take it slightly over. 0 only rewrites the report")
    ap.add_argument("--limit", type=int, help="only the first N theses")
    a = ap.parse_args()
    out = run(a.split, a.run_name, a.budget, a.limit)
    print(f"wrote {out}/results.md")


if __name__ == "__main__":
    main()
