"""Scoring the agent against the labels (in run v1, the AI jury's votes; see docs/jury_spec.md).

Spec: docs/spec.md section 7. The evaluation unit is one pillar in one quarter.

Everything here is a plain function over dictionaries keyed by
(thesis_id, pillar_id, quarter), so the maths can be tested without a database
or an API key. The functions that do read the database are at the bottom and
are clearly marked.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict

from .dataset import AGENT_LABELS, HUMAN_LABELS, QUARTERS

Key = tuple[str, str, str]  # (thesis_id, pillar_id, quarter)

# Where a pillar starts before any evidence arrives (spec section 4.1).
INITIAL_STATUS = "ON_TRACK"

# Verdicts that do not set a status; they carry the previous one forward.
CARRY_FORWARD = ("NO_NEW_EVIDENCE", "UNCERTAIN")


# --- agreement --------------------------------------------------------------


def cohens_kappa(a: list[str], b: list[str], labels: tuple[str, ...]) -> float:
    """Agreement between two labellers, corrected for agreement by chance.

    Raw agreement flatters any dataset where one label dominates: if 80% of
    pillar-quarters are NO_NEW_EVIDENCE, two people who always answer
    NO_NEW_EVIDENCE agree 80% of the time while demonstrating nothing. Kappa
    subtracts that.

    Returns 0.0 when the two are no better than chance, 1.0 for perfect
    agreement, and can go negative when they are worse than chance.
    """
    if not a or len(a) != len(b):
        raise ValueError("kappa needs two equal, non-empty label lists")

    n = len(a)
    observed = sum(1 for x, y in zip(a, b) if x == y) / n

    count_a, count_b = Counter(a), Counter(b)
    expected = sum((count_a[k] / n) * (count_b[k] / n) for k in labels)

    if expected >= 1.0:
        # Both labellers used exactly one label, the same one. Chance agreement
        # is total, so kappa is undefined; report perfect or zero rather than
        # dividing by zero.
        return 1.0 if observed == 1.0 else 0.0

    return (observed - expected) / (1 - expected)


def agreement(agent: dict[Key, str], human: dict[Key, str]) -> dict:
    """Raw agreement and kappa over the pillar-quarters both sides labelled."""
    shared = sorted(set(agent) & set(human))
    if not shared:
        return {"n": 0, "agreement": None, "kappa": None}

    agent_labels = [agent[k] for k in shared]
    human_labels = [human[k] for k in shared]
    matches = sum(1 for x, y in zip(agent_labels, human_labels) if x == y)

    return {
        "n": len(shared),
        "agreement": matches / len(shared),
        "kappa": cohens_kappa(agent_labels, human_labels, AGENT_LABELS),
    }


def confusion_matrix(agent: dict[Key, str], human: dict[Key, str]) -> dict[str, dict[str, int]]:
    """Human label (4 classes) x agent label (5, adding UNCERTAIN)."""
    matrix = {h: {a: 0 for a in AGENT_LABELS} for h in HUMAN_LABELS}
    for key in set(agent) & set(human):
        matrix[human[key]][agent[key]] += 1
    return matrix


def recall_on_invalidated(agent: dict[Key, str], human: dict[Key, str]) -> dict:
    """How much of what the humans called INVALIDATED did the agent catch?

    Strict counts only agent INVALIDATED. Lenient also counts TO_REVIEW, because an
    analyst who sees a pillar marked to review will go and read the filing --
    which is the point of the product. Missing it entirely is the real failure.
    """
    invalidated = [k for k in set(agent) & set(human) if human[k] == "INVALIDATED"]
    if not invalidated:
        return {"n_invalidated": 0, "strict": None, "lenient": None}

    strict = sum(1 for k in invalidated if agent[k] == "INVALIDATED")
    lenient = sum(1 for k in invalidated if agent[k] in ("INVALIDATED", "TO_REVIEW"))
    return {
        "n_invalidated": len(invalidated),
        "strict": strict / len(invalidated),
        "lenient": lenient / len(invalidated),
    }


def abstention_rate(agent: dict[Key, str]) -> float | None:
    """Share of agent quarter labels that are UNCERTAIN.

    Abstaining is better than guessing, but an agent that abstains everywhere
    has simply stopped doing the job, so this is reported next to agreement.
    """
    if not agent:
        return None
    return sum(1 for v in agent.values() if v == "UNCERTAIN") / len(agent)


# --- status series and false alerts -----------------------------------------


def status_series(labels_by_quarter: dict[str, str]) -> dict[str, str]:
    """Turn per-quarter labels into a running status.

    NO_NEW_EVIDENCE and UNCERTAIN carry the previous status forward; everything
    else sets it. A pillar starts ON_TRACK (spec section 4.1), so a quarter with
    no evidence reports ON_TRACK rather than a blank.
    """
    status = INITIAL_STATUS
    out = {}
    for quarter in QUARTERS:
        label = labels_by_quarter.get(quarter)
        if label is not None and label not in CARRY_FORWARD:
            status = label
        out[quarter] = status
    return out


def _group_by_pillar(labels: dict[Key, str]) -> dict[tuple[str, str], dict[str, str]]:
    grouped: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for (thesis_id, pillar_id, quarter), label in labels.items():
        grouped[(thesis_id, pillar_id)][quarter] = label
    return grouped


def false_alerts(agent: dict[Key, str], human: dict[Key, str]) -> dict:
    """Agent status changes the humans did not make.

    This is the metric the product lives or dies on. An analyst covering 30
    positions will stop opening the alerts long before they stop trusting the
    ratings, so a change that the human record does not support is worse than a
    quarter of silence.

    Counted per position-quarter, so runs over different numbers of positions compare.
    """
    agent_by_pillar = _group_by_pillar(agent)
    human_by_pillar = _group_by_pillar(human)

    false_count = 0
    true_count = 0
    theses: set[str] = set()

    for pillar_key, agent_quarters in agent_by_pillar.items():
        if pillar_key not in human_by_pillar:
            continue
        theses.add(pillar_key[0])

        agent_status = status_series(agent_quarters)
        human_status = status_series(human_by_pillar[pillar_key])

        previous_agent = INITIAL_STATUS
        previous_human = INITIAL_STATUS
        for quarter in QUARTERS:
            agent_changed = agent_status[quarter] != previous_agent
            human_changed_same = (
                human_status[quarter] != previous_human
                and human_status[quarter] == agent_status[quarter]
            )
            if agent_changed:
                if human_changed_same:
                    true_count += 1
                else:
                    false_count += 1
            previous_agent = agent_status[quarter]
            previous_human = human_status[quarter]

    position_quarters = len(theses) * len(QUARTERS)
    return {
        "false_alerts": false_count,
        "true_alerts": true_count,
        "position_quarters": position_quarters,
        "false_per_position_quarter": (
            false_count / position_quarters if position_quarters else None
        ),
    }


def alert_volume(agent: dict[Key, str], n_theses: int) -> dict:
    """Status changes per position per quarter -- how much noise the analyst gets."""
    changes = 0
    for quarters in _group_by_pillar(agent).values():
        series = status_series(quarters)
        previous = INITIAL_STATUS
        for quarter in QUARTERS:
            if series[quarter] != previous:
                changes += 1
            previous = series[quarter]

    position_quarters = n_theses * len(QUARTERS)
    return {
        "alerts": changes,
        "per_position_quarter": changes / position_quarters if position_quarters else None,
    }


def routing_recall(assessed: set[Key], human: dict[Key, str]) -> dict:
    """Of the pillar-quarters where a human found evidence, how many did the
    agent even look at?

    A pillar the router never selected can never be rated, so a routing miss is
    invisible in the agreement number -- it just shows up as NO_NEW_EVIDENCE.
    This separates "looked and disagreed" from "never looked".
    """
    with_evidence = [k for k, v in human.items() if v != "NO_NEW_EVIDENCE"]
    if not with_evidence:
        return {"n": 0, "recall": None}
    hit = sum(1 for k in with_evidence if k in assessed)
    return {"n": len(with_evidence), "recall": hit / len(with_evidence)}


# --- database readers -------------------------------------------------------


def agent_quarter_labels(conn, run_id: str, thesis_id: str, thesis_date: str) -> dict[Key, str]:
    """Collapse the agent's per-filing verdicts into one label per quarter.

    Spec section 7: if every verdict in the quarter is NO_NEW_EVIDENCE (or the
    pillar was never routed) the quarter is NO_NEW_EVIDENCE; if the only
    non-NNE verdicts are UNCERTAIN it is UNCERTAIN; otherwise it is the
    pillar's status at the end of the quarter.
    """
    from .dataset import quarter_of

    rows = conn.execute(
        """SELECT a.pillar_uid, a.as_of, a.verdict_final, s.new_status
           FROM assessments a
           LEFT JOIN status_history s ON s.assessment_id = a.assessment_id
           WHERE a.run_id = ? AND a.pillar_uid LIKE ?
           ORDER BY a.as_of""",
        (run_id, f"{thesis_id}:%"),
    ).fetchall()

    per_quarter: dict[tuple[str, str], list[tuple[str, str | None]]] = defaultdict(list)
    for row in rows:
        quarter = quarter_of(thesis_date, row["as_of"])
        if quarter is None:
            continue  # filed outside the twelve-month window
        pillar_id = row["pillar_uid"].split(":", 1)[1]
        per_quarter[(pillar_id, quarter)].append(
            (row["verdict_final"], row["new_status"])
        )

    labels: dict[Key, str] = {}
    for (pillar_id, quarter), entries in per_quarter.items():
        verdicts = [v for v, _ in entries]
        non_nne = [v for v in verdicts if v != "NO_NEW_EVIDENCE"]

        if not non_nne:
            label = "NO_NEW_EVIDENCE"
        elif all(v == "UNCERTAIN" for v in non_nne):
            label = "UNCERTAIN"
        else:
            # Status at the end of the quarter; the rows are ordered by as_of.
            end_status = next(
                (s for _, s in reversed(entries) if s), None
            )
            label = end_status or non_nne[-1]

        labels[(thesis_id, pillar_id, quarter)] = label

    return labels


def assessed_keys(conn, run_id: str, thesis_id: str, thesis_date: str) -> set[Key]:
    """Pillar-quarters the agent actually assessed, for routing recall."""
    from .dataset import quarter_of

    out: set[Key] = set()
    for row in conn.execute(
        "SELECT pillar_uid, as_of FROM assessments WHERE run_id = ? AND pillar_uid LIKE ?",
        (run_id, f"{thesis_id}:%"),
    ):
        quarter = quarter_of(thesis_date, row["as_of"])
        if quarter:
            out.add((thesis_id, row["pillar_uid"].split(":", 1)[1], quarter))
    return out


def quote_verification(conn, run_id: str) -> dict:
    """How often the agent's quotes were really in the filing.

    This is the headline trust number: a rating the analyst cannot check against
    the source is worth nothing, and only 'exact' and 'normalized' count.
    """
    rows = conn.execute(
        """SELECT q.match_type FROM evidence_quotes q
           JOIN assessments a ON a.assessment_id = q.assessment_id
           WHERE a.run_id = ?""",
        (run_id,),
    ).fetchall()

    total = len(rows)
    counts = Counter(r["match_type"] for r in rows)
    verified = counts["exact"] + counts["normalized"]
    return {
        "total_quotes": total,
        "exact": counts["exact"],
        "normalized": counts["normalized"],
        "none": counts["none"],
        "verified_rate": verified / total if total else None,
    }


def pillar_acceptance(conn, thesis_ids: list[str]) -> dict:
    """Share of proposed pillars the analyst approved, edited or rejected.

    The adoption signal: a decomposer whose pillars are always rewritten is not
    saving anyone any work.
    """
    if not thesis_ids:
        return {"n": 0}
    placeholders = ",".join("?" for _ in thesis_ids)
    rows = conn.execute(
        f"SELECT approval_state FROM pillars WHERE thesis_id IN ({placeholders})",
        thesis_ids,
    ).fetchall()

    total = len(rows)
    counts = Counter(r["approval_state"] for r in rows)
    return {
        "n": total,
        "approved": counts["approved"],
        "edited": counts["edited"],
        "rejected": counts["rejected"],
        "approved_rate": counts["approved"] / total if total else None,
    }


def cost_and_latency(conn, run_id: str) -> dict:
    """Tokens, seconds and failures per step, from the llm_calls log."""
    rows = conn.execute(
        """SELECT step, model, input_tokens, output_tokens, latency_ms, ok
           FROM llm_calls WHERE run_id = ?""",
        (run_id,),
    ).fetchall()

    by_step: dict[str, dict] = defaultdict(
        lambda: {"calls": 0, "input_tokens": 0, "output_tokens": 0,
                 "latency_ms": 0, "failures": 0}
    )
    for row in rows:
        bucket = by_step[row["step"] or "unknown"]
        bucket["calls"] += 1
        bucket["input_tokens"] += row["input_tokens"] or 0
        bucket["output_tokens"] += row["output_tokens"] or 0
        bucket["latency_ms"] += row["latency_ms"] or 0
        if not row["ok"]:
            bucket["failures"] += 1

    n_filings = conn.execute(
        "SELECT COUNT(DISTINCT accession) FROM assessments WHERE run_id = ?",
        (run_id,),
    ).fetchone()[0]

    totals = {
        "calls": sum(b["calls"] for b in by_step.values()),
        "input_tokens": sum(b["input_tokens"] for b in by_step.values()),
        "output_tokens": sum(b["output_tokens"] for b in by_step.values()),
        "latency_ms": sum(b["latency_ms"] for b in by_step.values()),
        "failures": sum(b["failures"] for b in by_step.values()),
    }
    totals["filings"] = n_filings
    if n_filings:
        totals["tokens_per_filing"] = (
            totals["input_tokens"] + totals["output_tokens"]
        ) / n_filings
        totals["seconds_per_filing"] = totals["latency_ms"] / 1000 / n_filings

    return {"by_step": dict(by_step), "totals": totals}


def to_json(obj) -> str:
    """Pretty JSON for metrics.json."""
    return json.dumps(obj, indent=2, sort_keys=True, default=str)
