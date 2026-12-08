"""AI labeling jury (docs/jury_spec.md): three Sonnet judges label every
(thesis, pillar, quarter) of the test split from a masked evidence pack. Rows the
jury disputes, plus a random audit sample, go to a human queue.

Run from the repo root:
    .venv/bin/python -m scripts.label_jury [--limit N] [--model M] [--budget USD]
    .venv/bin/python -m scripts.label_jury --merge     # after humans fill human_queue.csv
"""
import argparse
import csv
import hashlib
import random
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from eval.dataset import load_frozen_pillars, load_labels, load_theses, quarter_bounds, quarter_of
from thesis_monitor import db, llm, retrieval
from thesis_monitor.monitor import run_cost

EVAL_DIR = Path("data/private/eval")
MODEL = "claude-sonnet-5-5"  # the agent uses Opus and Haiku; the jury must not grade itself
PACK_WORDS = 3000            # evidence cap per row
CHUNK_WORDS = 200            # long paragraphs are cut into chunks of this size
EVENT_WORDS = 400            # event items are cut to this length
EVENT_CODES = ("8K-I1.01", "8K-I1.02", "8K-I5.02")  # always shown: short, and keywords miss them
SKIP_CODES = ("8K-I9.01",)   # exhibit index, never evidence
AUDIT_N = 15
SEED = 7
WORKERS = 4
LABELERS = ("nicolas",)  # one human labels the whole queue

VOTE_COLS = ["thesis_id", "pillar_id", "quarter", "judge", "label", "evidence_accession",
             "quote", "rationale", "model", "prompt_hash"]
TEMPLATE_COLS = ["thesis_id", "pillar_id", "quarter", "label", "evidence_accession",
                 "evidence_note", "minutes_spent"]

PERSONAS = {
    "short_seller": "You are a skeptical short seller. You look hard for signs that the claim is failing, "
                    "but you only call it failing when the excerpts show it.",
    "portfolio_manager": "You are a buy-side portfolio manager who owns this stock. You ask whether the "
                         "pillar still holds after this quarter.",
    "forensic_accountant": "You are a forensic accountant. You read the reported numbers closely: definitions, "
                           "one-off items, non-GAAP adjustments, and whether the figures really show what is claimed.",
}

RULES = """You label one belief (a "pillar") from an investment thesis, using only the SEC filing excerpts provided for one quarter.

Labels:
- ON_TRACK: the excerpts contain evidence that meets the confirms-if test, or clearly show the pillar holding.
- TO_REVIEW: the evidence moves toward the breaks-if test without meeting it, or the confirms-if test is no longer met but the breaks-if test is not met either.
- INVALIDATED: the excerpts contain evidence that meets the breaks-if test.
- NO_NEW_EVIDENCE: nothing in the excerpts bears on either test.

Company, brand and people names are replaced with placeholders such as [COMPANY]. Do not try to identify the company, and do not use anything you know about it or about events after these filings. Judge only from the excerpts.

Return the id of the filing with the main evidence (like F2; empty for NO_NEW_EVIDENCE), one short quote copied exactly from the excerpts (empty for NO_NEW_EVIDENCE), and one or two sentences of rationale."""


class Vote(BaseModel):
    label: Literal["ON_TRACK", "TO_REVIEW", "INVALIDATED", "NO_NEW_EVIDENCE"]
    evidence_filing: str = Field(description="Filing id like F2, or empty for NO_NEW_EVIDENCE")
    quote: str = Field(description="One short verbatim quote from the excerpts, or empty")
    rationale: str = Field(description="One or two sentences")


# --- masking -----------------------------------------------------------------


def _term_pattern(term: str) -> re.Pattern:
    # Whole-token, case-insensitive; a straight apostrophe also matches a curly one.
    body = re.escape(term).replace("'", "['’]")
    return re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", re.IGNORECASE)


def masker(mask_terms: list[str], ticker: str):
    """Return mask(text). Terms up to and including the ticker are the company
    itself and become [COMPANY]; later terms (brands, people) become [NAME-k], with
    a term sharing the placeholder of a longer term that contains it ("REA" and
    "REA Group"). Longest terms are replaced first."""
    upto = next((i for i, t in enumerate(mask_terms) if t.upper() == ticker.upper()), 0)
    company = mask_terms[:upto + 1]
    placeholder: dict[str, str] = {t: "[COMPANY]" for t in company}
    k = 0
    for t in sorted(mask_terms[upto + 1:], key=len, reverse=True):
        owner = next((o for o in placeholder if o not in company and t.lower() in o.lower()), None)
        if owner:
            placeholder[t] = placeholder[owner]
        else:
            k += 1
            placeholder[t] = f"[NAME-{k}]"
    patterns = [(_term_pattern(t), placeholder[t]) for t in sorted(mask_terms, key=len, reverse=True)]

    def mask(text: str) -> str:
        for pat, repl in patterns:
            text = pat.sub(repl, text)
        return text
    return mask


# --- evidence packs ----------------------------------------------------------


def _is_buyback_notice(items: list[str], sections) -> bool:
    """An 8-K whose only item is 8.01 and whose 8.01 text is a routine share-repurchase
    update (NWSA files ~60 a quarter, each with the same repurchase-form exhibits)."""
    item = next((s for s in sections if s.code == "8K-I8.01"), None)
    return (set(items) <= {"8.01", "9.01"} and item is not None
            and re.search(r"stock\s+repurchase\s+program", " ".join(item.text.split()[:60]),
                          re.IGNORECASE) is not None)


def _chunks(text: str):
    for para in re.split(r"\n\s*\n", text):
        words = para.split()
        for i in range(0, len(words), CHUNK_WORDS):
            yield " ".join(words[i:i + CHUNK_WORDS])


def build_pack(conn, thesis: dict, pillar: dict, quarter: str, mask) -> tuple[str, dict]:
    """Masked evidence for one row and its {F-id: FilingRecord} map. Uses only filings
    dated inside the quarter, so later evidence can never leak in. Text is masked
    before it is cut, so a name split across a chunk boundary can't slip through."""
    keywords = [mask(k) for k in dict.fromkeys(pillar["baseline_keywords"] + pillar["keywords"])]
    filings = [f for f in retrieval.filings_for(conn, thesis["cik"], as_of="9999-12-31",
                                                start=thesis["thesis_date"])
               if quarter_of(thesis["thesis_date"], f.filing_date) == quarter]
    events, candidates, fmap = [], [], {}  # entries: (score, filing order, chunk order, header, text)
    for fi, f in enumerate(filings):
        sections = retrieval.sections_for_filing(conn, f.accession)
        if f.form.startswith("8-K") and _is_buyback_notice(f.items, sections):
            continue
        fid = f"F{len(fmap) + 1}"
        fmap[fid] = f
        for s in sections:
            if s.code in SKIP_CODES:
                continue
            header = f"{fid} ({f.form}), {mask(s.title.strip())[:80]}"
            text = mask(s.text)
            if s.code in EVENT_CODES:
                events.append((0, fi, 0, header, " ".join(text.split()[:EVENT_WORDS])))
                continue
            for ci, chunk in enumerate(_chunks(text)):
                score = sum(retrieval.count_term(k, chunk) for k in keywords)
                if score:
                    candidates.append((score, fi, ci, header, chunk))

    def size(c):
        return len(c[4].split()) + len(c[3].split()) + 2  # excerpt plus its "--- header ---" line
    picked, words = list(events), sum(size(c) for c in events)  # events never fall to the cap
    for c in sorted(candidates, key=lambda c: (-c[0], c[1], c[2])):
        if words + size(c) <= PACK_WORDS:
            picked.append(c)
            words += size(c)
    picked.sort(key=lambda c: (c[1], c[2]))
    body = ("\n\n".join(f"--- {c[3]} ---\n{c[4]}" for c in picked) if picked
            else "(No passage in this quarter's filings mentions the pillar's terms.)")
    return mask(f"Filings this quarter: {', '.join(fmap) or 'none'}\n\n{body}"), fmap


def pillar_prompt(pillar: dict, mask) -> str:
    return mask(f"Pillar: {pillar['statement']}\nConfirms if: {pillar['confirms_if']}\n"
                f"Breaks if: {pillar['breaks_if']}")


def human_pack(judge_text: str, fmap: dict) -> str:
    """The judges' text plus the F-id key, so human labelers can fill evidence_accession."""
    key = "\n".join(f"{fid} = {f.accession} ({f.form}, filed {f.filing_date}) "
                    f"https://www.sec.gov/Archives/edgar/data/{int(f.cik)}/{f.accession.replace('-', '')}/"
                    for fid, f in fmap.items())
    return f"{judge_text}\n\n=== Filing key (humans only; the judges never see this) ===\n{key}\n"


def accession_for(evidence_filing: str, fmap: dict) -> str:
    m = re.search(r"F\d+", evidence_filing.upper())
    return fmap[m.group()].accession if m and m.group() in fmap else ""


# --- voting and queue --------------------------------------------------------


def tally(labels: list[str]) -> tuple[str | None, str]:
    """(jury label or None, status). 3/3 and 2/3 decide, except a 2/3 vote whose
    third judge says INVALIDATED, which a human should see."""
    top, n = Counter(labels).most_common(1)[0]
    if n == 3:
        return top, "unanimous"
    if n == 2:
        odd = next(lab for lab in labels if lab != top)
        return (None, "minority_invalidated") if odd == "INVALIDATED" else (top, "majority")
    return None, "split"


def make_queue(jury_rows: list[dict], seed: int = SEED, audit_n: int = AUDIT_N) -> list[dict]:
    """Disputed rows plus a fixed-seed random sample of decided rows, split between
    the two labelers by thesis to balance counts. The queue shows no jury votes."""
    disputed = [r for r in jury_rows if r["jury_label"] == ""]
    decided = [r for r in jury_rows if r["jury_label"] != ""]
    audit = random.Random(seed).sample(decided, min(audit_n, len(decided)))
    for r in disputed:
        r["queue"] = "disputed"
    for r in audit:
        r["queue"] = "audit"
    queue = sorted(disputed + audit, key=lambda r: (r["thesis_id"], r["pillar_id"], r["quarter"]))
    by_thesis = Counter(r["thesis_id"] for r in queue)
    load = dict.fromkeys(LABELERS, 0)
    owner = {}
    for tid, n in sorted(by_thesis.items(), key=lambda kv: -kv[1]):
        owner[tid] = min(LABELERS, key=lambda name: load[name])
        load[owner[tid]] += n
    return [{**{c: r[c] for c in ("thesis_id", "pillar_id", "quarter")}, "label": "",
             "evidence_accession": "", "evidence_note": "", "minutes_spent": "",
             "labeler": owner[r["thesis_id"]], "pack": r["pack"]} for r in queue]


def merge(out_dir: Path, final_path: Path, expected: set) -> tuple[int, int, int]:
    """Write labels_final.csv: human labels for queued rows, jury labels otherwise.
    Refuses unless the jury covered exactly the expected rows and every queued row
    has a human label. Returns (rows written, audit rows where human == jury, audit rows)."""
    jury = {(r["thesis_id"], r["pillar_id"], r["quarter"]): r for r in _read(out_dir / "jury_labels.csv")}
    if set(jury) != expected:
        raise ValueError(f"jury_labels.csv has {len(jury)} rows, expected {len(expected)}: "
                         "finish the jury run first")
    humans = {(h.thesis_id, h.pillar_id, h.quarter): h for h in load_labels(out_dir / "human_queue.csv")}
    missing = [k for k, r in jury.items() if r["queue"] and k not in humans]
    if missing:
        raise ValueError(f"{len(missing)} queued rows have no human label, e.g. {missing[0]}")
    rows, agree, audit = [], 0, 0
    for k, r in jury.items():
        h = humans.get(k)
        if h is not None and r["queue"] == "audit":
            audit += 1
            agree += h.label == r["jury_label"]
        if h is not None:
            rows.append([*k, h.label, h.evidence_accession, h.evidence_note, h.minutes_spent, "human"])
        else:
            rows.append([*k, r["jury_label"], r["evidence_accession"], r["evidence_note"], "", "jury"])
    _write(final_path, TEMPLATE_COLS + ["source"], rows)
    load_labels(final_path)  # fail here, not in the eval, if anything is malformed
    return len(rows), agree, audit


def merge_jury_only(out_dir: Path, final_path: Path, expected: set, model: str = MODEL) -> tuple[int, int]:
    """Write labels_final.csv from the jury alone, with no human labels. A disputed
    row takes its 2-of-3 majority; a 3-way split has no majority and raises.
    Returns (rows written, disputed rows resolved by majority)."""
    jury = {(r["thesis_id"], r["pillar_id"], r["quarter"]): r for r in _read(out_dir / "jury_labels.csv")}
    if set(jury) != expected:
        raise ValueError(f"jury_labels.csv has {len(jury)} rows, expected {len(expected)}: "
                         "finish the jury run first")
    votes: dict[tuple, list[dict]] = {}
    for v in _read(out_dir / "votes.csv"):
        if v["model"] == model:
            votes.setdefault((v["thesis_id"], v["pillar_id"], v["quarter"]), []).append(v)
    rows, resolved = [], 0
    for k, r in jury.items():
        label, evidence, note = r["jury_label"], r["evidence_accession"], r["evidence_note"]
        if not label:
            top, n = Counter(r["votes"].split("/")).most_common(1)[0]
            if n < 2:
                raise ValueError(f"{k}: 3-way split ({r['votes']}) has no majority")
            first = next(v for v in votes[k] if v["label"] == top)
            label, evidence, note = top, first["evidence_accession"], f"jury majority: {first['quote'][:200]}"
            resolved += 1
        rows.append([*k, label, evidence, note, "", "jury"])
    _write(final_path, TEMPLATE_COLS + ["source"], rows)
    load_labels(final_path)  # fail here, not in the eval, if anything is malformed
    return len(rows), resolved


# --- files ---------------------------------------------------------------------


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def _write(path: Path, header: list[str], rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def load_rows(conn, eval_dir: Path) -> list[tuple[dict, dict, str]]:
    """(thesis, pillar, quarter) for every test-split row, read with the eval's own
    loaders so the jury labels exactly the rows the eval scores. Theses carry their cik."""
    pillars: dict[str, list[dict]] = {}
    for p in load_frozen_pillars(eval_dir):
        pillars.setdefault(p.thesis_id, []).append(asdict(p))
    rows = []
    for t in map(asdict, load_theses(split="test", eval_dir=eval_dir)):
        t["cik"] = conn.execute("SELECT cik FROM theses WHERE thesis_id = ?", (t["thesis_id"],)).fetchone()[0]
        for p in pillars[t["thesis_id"]]:
            for q, *_ in quarter_bounds(t["thesis_date"]):
                rows.append((t, p, q))
    return rows


# --- run -------------------------------------------------------------------------


def run(model: str, budget: float, limit: int | None, eval_dir: Path = EVAL_DIR) -> None:
    out = eval_dir / "jury"
    votes_path = out / "votes.csv"
    if votes_path.exists() and next(csv.reader(votes_path.open()), []) != VOTE_COLS:
        raise SystemExit(f"{votes_path} has an older column layout; move it aside and rerun")
    run_id = db.new_run_id("jury")
    with closing(db.connect()) as conn:
        rows = load_rows(conn, eval_dir)[:limit]
        tasks, fmaps, packs, hashes = [], {}, {}, {}
        for t, p, q in rows:
            key = (t["thesis_id"], p["pillar_id"], q)
            mask = masker(t["mask_terms"], t["ticker"])
            pack, fmaps[key] = build_pack(conn, t, p, q, mask)
            packs[key] = out / "packs" / f"{'_'.join(key)}.md"
            packs[key].parent.mkdir(parents=True, exist_ok=True)
            packs[key].write_text(human_pack(pack, fmaps[key]))
            user = f"{pillar_prompt(p, mask)}\n\nExcerpts:\n{pack}"
            hashes[key] = hashlib.sha256(user.encode()).hexdigest()[:16]
            tasks.append((key, user))

        # Reuse a saved vote only if it came from this model on this exact prompt.
        done = {(v["thesis_id"], v["pillar_id"], v["quarter"], v["judge"]): v for v in _read(votes_path)
                if v["model"] == model and v["prompt_hash"] == hashes.get((v["thesis_id"], v["pillar_id"], v["quarter"]))}
        todo = [(key, judge, user) for key, user in tasks for judge in PERSONAS if (*key, judge) not in done]

        def ask(task):
            key, judge, user = task
            return key, judge, llm.call_structured(
                step=f"jury-{judge}", model=model, system=f"{PERSONAS[judge]}\n\n{RULES}", user=user,
                tool_name="submit_vote", output_model=Vote, run_id=run_id, max_tokens=4000)

        print(f"{len(rows)} rows, {len(todo)} votes to collect, run_id={run_id}")
        new_file = not votes_path.exists()
        with votes_path.open("a", newline="") as f, ThreadPoolExecutor(WORKERS) as pool:
            w = csv.DictWriter(f, VOTE_COLS)
            if new_file:
                w.writeheader()
            for i in range(0, len(todo), WORKERS):  # check the budget between batches
                spent = run_cost(conn, run_id)
                if spent >= budget:
                    print(f"budget ${budget:.2f} reached (${spent:.2f}); rerun to continue")
                    break
                for fut in [pool.submit(ask, task) for task in todo[i:i + WORKERS]]:
                    try:
                        key, judge, v = fut.result()
                    except Exception as e:  # one failed vote should not stop the run; a rerun retries it
                        print(f"vote failed: {e!r}")
                        continue
                    row = {"thesis_id": key[0], "pillar_id": key[1], "quarter": key[2], "judge": judge,
                           "label": v.label, "evidence_accession": accession_for(v.evidence_filing, fmaps[key]),
                           "quote": v.quote, "rationale": v.rationale, "model": model,
                           "prompt_hash": hashes[key]}
                    w.writerow(row)
                    f.flush()
                    done[(*key, judge)] = row
        print(f"spent ${run_cost(conn, run_id):.2f} this run")

    jury_rows = []
    for t, p, q in rows:
        key = (t["thesis_id"], p["pillar_id"], q)
        vs = [done.get((*key, j)) for j in PERSONAS]
        if any(v is None for v in vs):
            continue
        label, status = tally([v["label"] for v in vs])
        first = next((v for v in vs if v["label"] == label), vs[0])
        jury_rows.append({"thesis_id": key[0], "pillar_id": key[1], "quarter": key[2],
                          "jury_label": label or "", "status": status,
                          "votes": "/".join(v["label"] for v in vs), "pack": str(packs[key]),
                          "evidence_accession": first["evidence_accession"] if label else "",
                          "evidence_note": f"jury: {first['quote'][:200]}" if label else "", "queue": ""})
    if len(jury_rows) < len(rows):
        print(f"{len(rows) - len(jury_rows)} rows still missing votes; rerun to finish before queueing")
        return
    queue_path = out / "human_queue.csv"
    if any((r.get("label") or "").strip() for r in _read(queue_path)):
        print(f"{queue_path} already holds human labels; left it and jury_labels.csv unchanged")
        return
    queue = make_queue(jury_rows)
    _write(out / "jury_labels.csv", list(jury_rows[0]), [list(r.values()) for r in jury_rows])
    _write(queue_path, list(queue[0]) if queue else TEMPLATE_COLS, [list(r.values()) for r in queue])
    print(Counter(r["status"] for r in jury_rows))
    print(f"human queue: {len(queue)} rows "
          f"({sum(r['queue'] == 'disputed' for r in jury_rows)} disputed, "
          f"{sum(r['queue'] == 'audit' for r in jury_rows)} audit); "
          + ", ".join(f"{n}: {sum(r['labeler'] == n for r in queue)}" for n in LABELERS))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--budget", type=float, default=15.0, help="USD cap for this run")
    ap.add_argument("--limit", type=int, help="only the first N rows (smoke test)")
    ap.add_argument("--merge", action="store_true", help="write labels_final.csv from the filled queue")
    ap.add_argument("--jury-only", action="store_true",
                    help="with --merge: no human labels; disputed rows take the jury majority")
    a = ap.parse_args()
    if a.merge:
        with closing(db.connect()) as conn:
            expected = {(t["thesis_id"], p["pillar_id"], q) for t, p, q in load_rows(conn, EVAL_DIR)}
        if a.jury_only:
            n, resolved = merge_jury_only(EVAL_DIR / "jury", EVAL_DIR / "labels_final.csv", expected, a.model)
            print(f"labels_final.csv: {n} rows, all from the jury; {resolved} disputed rows took the majority")
        else:
            n, agree, audit = merge(EVAL_DIR / "jury", EVAL_DIR / "labels_final.csv", expected)
            print(f"labels_final.csv: {n} rows; jury matched humans on {agree}/{audit} audit rows")
    else:
        run(a.model, a.budget, a.limit)


if __name__ == "__main__":
    main()
