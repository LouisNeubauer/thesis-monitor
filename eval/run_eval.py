"""One command for the evaluation (docs/spec.md section 7, docs/run_eval_spec.md).

Runs the agent over every thesis in a split, runs the keyword baseline, scores
both against labels_final.csv and writes reports/<run-name>/.

    python -m eval.run_eval --split test --run-name v1 [--budget 30] [--baseline-only] [--limit N]

Reruns with the same --run-name resume the agent where it stopped; the budget
covers the whole run, across reruns.
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from thesis_monitor import db, monitor, retrieval
from thesis_monitor import filings as filings_module
from thesis_monitor.config import REPO_ROOT

from . import baseline, failures, metrics
from .dataset import (AGENT_LABELS, EVAL_DIR, HUMAN_LABELS, QUARTERS,
                      load_frozen_pillars, load_labels, load_theses)

STATUSES = ("INTACT", "WEAKENING", "BROKEN")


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


def per_item_rows(human: dict, agent: dict, base: dict, assessed: set) -> list[list]:
    ha, aa, ba = statuses(human), statuses(agent), statuses(base)
    return [[*k, human[k], agent.get(k, ""), base.get(k, ""), ha.get(k, ""), aa.get(k, ""),
             ba.get(k, ""), int(k in assessed)] for k in sorted(human)]


def fill_unassessed(agent: dict, keys) -> dict:
    """A pillar-quarter the agent never assessed is NO_NEW_EVIDENCE (spec section 7)."""
    return {k: agent.get(k, "NO_NEW_EVIDENCE") for k in keys}


def only(labels: dict, thesis_ids: set) -> dict:
    return {k: v for k, v in labels.items() if k[0] in thesis_ids}


def per_thesis(agent: dict, base: dict, human: dict) -> dict:
    """Agreement per thesis, so one company with many filings can't dominate the pooled numbers."""
    out = {}
    for tid in sorted({k[0] for k in human}):
        h = only(human, {tid})
        out[tid] = {"agent_raw": metrics.agreement(only(agent, {tid}), h)["agreement"],
                    "agent_status": status_agreement(only(agent, {tid}), h)["agreement"],
                    "baseline_raw": metrics.agreement(only(base, {tid}), h)["agreement"],
                    "baseline_status": status_agreement(only(base, {tid}), h)["agreement"],
                    "always_intact": status_agreement(fill_unassessed({}, h), h)["agreement"]}
    return out


EXAMPLE_KINDS = (  # (title, judges' label, agent label)
    ("Caught: judges BROKEN, Keystone BROKEN", "BROKEN", "BROKEN"),
    ("Over-called: judges WEAKENING, Keystone BROKEN", "WEAKENING", "BROKEN"),
    ("Missed: judges WEAKENING, Keystone INTACT", "WEAKENING", "INTACT"),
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


def run(split: str, run_name: str, budget: float, baseline_only: bool, limit: int | None,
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

    agent, base, assessed, progress, naive = {}, {}, set(), {}, {}
    saved_budget = monitor.BUDGET_USD
    try:
        with closing(db.connect()) as conn:
            db.init_db(conn)
            for t in theses:
                cik = _cik(conn, t)
                if not retrieval.filings_for(conn, cik, as_of=t.window_end, start=t.thesis_date):
                    print(f"{t.thesis_id}: no filings stored, ingesting")
                    filings_module.ingest(conn, t.ticker, t.thesis_date, t.window_end)
                if not baseline_only:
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
                b = baseline.run_baseline(conn, t, pillars[t.thesis_id])
                base.update({k: b[k] for k in keys if k in b})  # same rows as the agent
                naive[t.thesis_id] = baseline.naive_tracker(conn, t)

            # Score only theses the agent finished (every thesis for --baseline-only), so
            # agent and baseline are compared on the same rows and an unfinished thesis
            # is never read as a run of quiet quarters.
            scored = ids if baseline_only else {tid for tid, (d, w) in progress.items() if w and d == w}
            h, a, b = only(human, scored), only(agent, scored), only(base, scored)
            sa = {k for k in assessed if k[0] in scored}
            n = len(scored)
            naive_alerts = sum(naive[tid]["alerts"] for tid in scored)
            m = {"run_id": run_id, "split": split, "labels": "AI judges, labels_final.csv, no human check",
                 "scored_theses": sorted(scored),
                 "agent": None if baseline_only else {
                     "agreement": metrics.agreement(a, h),
                     "status_agreement": status_agreement(a, h),
                     "recall_on_broken": metrics.recall_on_broken(a, h),
                     "false_alerts": metrics.false_alerts(a, h),
                     "alert_volume": metrics.alert_volume(a, n),
                     "abstention_rate": metrics.abstention_rate(a),
                     "routing_recall": metrics.routing_recall(sa, h),
                     "quote_verification": metrics.quote_verification(conn, run_id),
                     "cost_usd": monitor.run_cost(conn, run_id),
                     "cost_and_latency": metrics.cost_and_latency(conn, run_id)},
                 "baseline": {"agreement": metrics.agreement(b, h),
                              "status_agreement": status_agreement(b, h),
                              "recall_on_broken": metrics.recall_on_broken(b, h),
                              "false_alerts": metrics.false_alerts(b, h),
                              "alert_volume": metrics.alert_volume(b, n)},
                 "naive_tracker": {"alerts": naive_alerts,
                                   "per_position_quarter": naive_alerts / (n * len(QUARTERS)) if n else None},
                 # Floor to beat: a monitor that never speaks keeps every pillar INTACT.
                 "always_intact": {"status_agreement": status_agreement(fill_unassessed({}, h), h)},
                 "pillar_acceptance": metrics.pillar_acceptance(conn, sorted(ids)),
                 "progress": {tid: {"filings_done": d, "filings_in_window": w, "scored": tid in scored}
                              for tid, (d, w) in progress.items()},
                 "label_counts": {"human": _count(h), "agent": _count(a), "baseline": _count(b)},
                 "per_thesis": per_thesis({} if baseline_only else a, b, h),
                 "examples": [] if baseline_only else examples(conn, run_id, theses, h, a),
                 "models": [r[0] for r in conn.execute(
                     "SELECT DISTINCT model FROM llm_calls WHERE run_id = ?", (run_id,))]}
            findings = [] if baseline_only else _failure_log(conn, run_id, a, h, sa)
            counts = failures.summarize([f for f in findings if f["category"] in failures.CATEGORIES])
            counts.update(Counter(f["category"] for f in findings if f["category"] not in failures.CATEGORIES))
            m["failures"] = counts
    finally:
        monitor.BUDGET_USD = saved_budget

    # A baseline-only run gets its own folder so it can never overwrite a real run's report.
    out = reports_dir / (f"{run_name}-baseline-only" if baseline_only else run_name)
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(metrics.to_json(m) + "\n")
    _csv(out / "per_item.csv", ["thesis_id", "pillar_id", "quarter", "human", "agent", "baseline",
                                "human_status", "agent_status", "baseline_status", "agent_assessed"],
         per_item_rows(h, {} if baseline_only else a, b, sa))
    systems = [("baseline", b)] if baseline_only else [("agent", a), ("baseline", b)]
    _csv(out / "confusion.csv", ["system", "human_label", *AGENT_LABELS],
         [[name, lab, *[row[x] for x in AGENT_LABELS]]
          for name, labels in systems for lab, row in metrics.confusion_matrix(labels, h).items()])
    _csv(out / "failures.csv", ["category", "pillar_uid", "accession", "detail"],
         [[f["category"], f.get("pillar_uid") or "", f.get("accession") or "", f["detail"]] for f in findings])
    # notes.md holds the hand-written diagnosis; appending it keeps it through regeneration.
    notes = out / "notes.md"
    (out / "results.md").write_text(
        results_md(run_name, m, None if baseline_only else metrics.confusion_matrix(a, h))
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


def _pct(x) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def _num(x, digits: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


# What each failure category means, in plain words, for the failure log in results.md.
FAILURE_MEANING = {
    "unverified_quote": "a quote the code could not find in the filing it cites",
    "missed_break": "the judges said broken and Keystone did not even say weakening",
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
    """The plain-language report. Keystone is graded against an answer key written by AI
    judges, and compared with the keyword rule and with always answering INTACT."""
    a, b = m["agent"], m["baseline"]
    human_counts = m["label_counts"]["human"]
    n_checks = sum(human_counts.values())
    has_broken = human_counts.get("BROKEN", 0) > 0
    # Always INTACT never moves and never says WEAKENING or BROKEN, so most of its column is fixed
    # by definition; its agreement comes from how often the judges said INTACT.
    always = {
        "agreement": human_counts.get("INTACT", 0) / n_checks if n_checks else None,
        "kappa": 0.0 if n_checks else None,
        "status": _get(m, "always_intact", "status_agreement", "agreement"),
        "status_kappa": _get(m, "always_intact", "status_agreement", "kappa"),
        "caught": 0.0 if has_broken else None,
        "per_quarter": 0.0,
    }
    rows = [  # (question, format, path into the Keystone/keyword metrics, always-INTACT value)
        ("Checks where the tool gave the judges' answer", _pct, ("agreement", "agreement"), always["agreement"]),
        ("Kappa: agreement beyond luck (0 = chance, 1 = perfect)", _num, ("agreement", "kappa"), always["kappa"]),
        ("Same, keeping each pillar's last rating through quiet quarters", _pct,
         ("status_agreement", "agreement"), always["status"]),
        ("Kappa for that count", _num, ("status_agreement", "kappa"), always["status_kappa"]),
        ("Broken pillars the tool called broken", _pct, ("recall_on_broken", "strict"), always["caught"]),
        ("Broken pillars the tool called at least weakening", _pct, ("recall_on_broken", "lenient"), always["caught"]),
        ("Rating changes per company per quarter", _num, ("alert_volume", "per_position_quarter"),
         always["per_quarter"]),
        ("...of which the judges made no such change (false alarms)", _num,
         ("false_alerts", "false_per_position_quarter"), always["per_quarter"]),
        ("Checks Keystone answered UNCERTAIN", _pct, ("abstention_rate",), None),
        ("Checks with news where Keystone read the filing", _pct, ("routing_recall", "recall"), None),
        ("Quotes found word for word in the filing they cite", _pct, ("quote_verification", "verified_rate"), None),
    ]
    if a is None:
        cost = "Keyword rule only: no model calls."
    else:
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
        f"This report grades Keystone, the agent being tested, against an answer key ({m['labels']}). The "
        "judges are a separate AI used only to write that answer key; they are not part of Keystone. Every "
        "agreement figure means "
        "\"how often a tool gave the judges' answer\", not accuracy against people. A check is one pillar at the "
        "end of one quarter. The README explains the setup in plain words; how the judges work is in "
        "docs/details.md, Deviations from the spec.",
        "",
        "## Coverage",
        "",
        "Only theses that Keystone finished are scored, for every tool alike.",
        "",
        "| Thesis | Filings Keystone processed | Filings in the 12-month window | Scored |",
        "|---|---|---|---|",
        *[f"| {tid} | {p['filings_done']} | {p['filings_in_window']} | {'yes' if p['scored'] else 'no'} |"
          for tid, p in m["progress"].items()],
        "",
        "## Keystone against the keyword rule and always INTACT",
        "",
        f"{n_checks} checks. The judges said INTACT {human_counts.get('INTACT', 0)} times, WEAKENING "
        f"{human_counts.get('WEAKENING', 0)}, BROKEN {human_counts.get('BROKEN', 0)} and NO_NEW_EVIDENCE "
        f"{human_counts.get('NO_NEW_EVIDENCE', 0)}.",
        "",
        "| Question | Keystone | Keyword rule | Always INTACT |",
        "|---|---|---|---|",
        *[f"| {q} | {fmt(_get(a, *path))} | {fmt(_get(b, *path))} | {fmt(alw)} |" for q, fmt, path, alw in rows],
        "",
        "How to read it:",
        "",
        "- The keyword rule is a simple tool with no AI. It counts how often a pillar's chosen words appear "
        "near a negative word such as \"decline\" and rates the pillar from that count. Always INTACT ignores "
        "the filings and answers INTACT every time, so its agreement is free: a useful tool has to beat it.",
        "- Kappa removes the agreement a tool would get by luck, given how often each answer appears. Always "
        "INTACT scores 0 because all of its agreement comes from INTACT being a common answer.",
        "- Quiet quarters are quarters where a tool has nothing new to say about a pillar (NO_NEW_EVIDENCE or "
        "UNCERTAIN). The \"last rating\" rows keep the pillar's previous rating there instead of counting the "
        f"quiet answer. The judges said NO_NEW_EVIDENCE on {human_counts.get('NO_NEW_EVIDENCE', 0)} checks and "
        f"Keystone on {m['label_counts']['agent'].get('NO_NEW_EVIDENCE', 0)}.",
        "- \"At least weakening\" also counts a broken pillar as caught when the tool called it WEAKENING.",
        "- Rating changes are counted once per pillar per quarter, over every company and quarter scored. A false "
        "alarm is a change the judges did not make that quarter.",
        "- A quote found in the filing shows the evidence is real, not that it supports the rating.",
        f"- A naive tracker that raises an alert on every filing would have sent {m['naive_tracker']['alerts']} "
        f"alerts ({_num(m['naive_tracker']['per_position_quarter'])} per company per quarter).",
        "",
        "## Cost",
        "",
        cost,
        "",
        "## Per thesis",
        "",
        "Share of checks where each tool gave the judges' answer, per company. \"Last rating\" keeps the previous "
        "rating through quiet quarters.",
        "",
        "| Thesis | Keystone | Keystone, last rating | Keyword rule | Keyword rule, last rating | Always INTACT |",
        "|---|---|---|---|---|---|",
        *[f"| {tid} | {_pct(p['agent_raw'])} | {_pct(p['agent_status'])} | {_pct(p['baseline_raw'])} | "
          f"{_pct(p['baseline_status'])} | {_pct(p['always_intact'])} |" for tid, p in m["per_thesis"].items()],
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
            "| Judges \\ Keystone | " + " | ".join(AGENT_LABELS) + " |",
            "|---|" + "---|" * len(AGENT_LABELS),
            *[f"| {lab} | " + " | ".join(str(confusion[lab][x]) for x in AGENT_LABELS) + " |"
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
                         "so one filing can take it slightly over")
    ap.add_argument("--baseline-only", action="store_true",
                    help="no agent; writes reports/<run-name>-baseline-only/")
    ap.add_argument("--limit", type=int, help="only the first N theses")
    a = ap.parse_args()
    out = run(a.split, a.run_name, a.budget, a.baseline_only, a.limit)
    print(f"wrote {out}/results.md")


if __name__ == "__main__":
    main()
