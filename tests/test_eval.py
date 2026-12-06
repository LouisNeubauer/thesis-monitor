"""Tests for the evaluation harness (Workstream A).

All pure functions over small inputs, so the maths can be checked without a
database, an API key or a network call.
"""

from __future__ import annotations

from datetime import date

import pytest

from eval import baseline, failures, metrics
from eval.dataset import add_months, quarter_bounds, quarter_of, window_end_for


# --- quarters ---------------------------------------------------------------


def test_quarters_are_three_month_windows_from_the_thesis_date():
    bounds = quarter_bounds("2023-06-15")
    assert [b[0] for b in bounds] == ["Q1", "Q2", "Q3", "Q4"]
    assert bounds[0][1] == "2023-06-15"
    assert bounds[3][2] == "2024-06-15"


def test_quarter_boundaries_are_half_open():
    """A filing on a boundary belongs to the later quarter, never both."""
    assert quarter_of("2023-06-15", "2023-09-14") == "Q1"
    assert quarter_of("2023-06-15", "2023-09-15") == "Q2"


def test_filings_outside_the_window_have_no_quarter():
    assert quarter_of("2023-06-15", "2023-06-14") is None
    assert quarter_of("2023-06-15", "2024-06-15") is None


def test_month_arithmetic_clamps_to_the_end_of_the_month():
    assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months(date(2023, 1, 31), 1) == date(2023, 2, 28)


def test_window_end_is_twelve_months_out():
    assert window_end_for("2023-06-15") == "2024-06-15"


# --- kappa ------------------------------------------------------------------

LABELS = ("INTACT", "WEAKENING", "BROKEN", "NO_NEW_EVIDENCE", "UNCERTAIN")


def test_kappa_is_one_for_perfect_agreement():
    a = ["INTACT", "INTACT", "INTACT", "BROKEN"]
    assert metrics.cohens_kappa(a, list(a), LABELS) == pytest.approx(1.0)


def test_kappa_is_zero_at_chance():
    a = ["INTACT", "INTACT", "BROKEN", "BROKEN"]
    b = ["INTACT", "BROKEN", "INTACT", "BROKEN"]
    assert metrics.cohens_kappa(a, b, LABELS) == pytest.approx(0.0)


def test_kappa_ignores_agreement_from_one_dominant_label():
    """Two labellers who almost always say NO_NEW_EVIDENCE agree often but
    demonstrate nothing. Raw agreement is 0.8; kappa must be far lower."""
    a = ["NO_NEW_EVIDENCE"] * 8 + ["BROKEN", "INTACT"]
    b = ["NO_NEW_EVIDENCE"] * 8 + ["INTACT", "BROKEN"]
    raw = sum(1 for x, y in zip(a, b) if x == y) / len(a)
    assert raw == pytest.approx(0.8)
    # By hand: p0 = 0.8, pe = 0.64 + 0.01 + 0.01 = 0.66,
    # kappa = (0.8 - 0.66) / (1 - 0.66) = 0.4118.
    assert metrics.cohens_kappa(a, b, LABELS) == pytest.approx(0.4118, abs=1e-4)
    assert metrics.cohens_kappa(a, b, LABELS) < raw


def test_kappa_handles_both_labellers_using_one_label():
    assert metrics.cohens_kappa(["INTACT"] * 5, ["INTACT"] * 5, LABELS) == 1.0


def test_kappa_rejects_mismatched_input():
    with pytest.raises(ValueError):
        metrics.cohens_kappa(["INTACT"], ["INTACT", "BROKEN"], LABELS)


# --- agreement and confusion ------------------------------------------------

T = "t1"


def k(pillar, quarter):
    return (T, pillar, quarter)


def test_agreement_counts_only_shared_keys():
    agent = {k("P1", "Q1"): "INTACT", k("P2", "Q1"): "BROKEN"}
    human = {k("P1", "Q1"): "INTACT"}
    result = metrics.agreement(agent, human)
    assert result["n"] == 1
    assert result["agreement"] == 1.0


def test_confusion_matrix_is_four_by_five():
    matrix = metrics.confusion_matrix({}, {})
    assert len(matrix) == 4
    assert all(len(row) == 5 for row in matrix.values())
    assert "UNCERTAIN" in matrix["BROKEN"]


def test_confusion_matrix_counts_human_rows_agent_columns():
    agent = {k("P1", "Q1"): "UNCERTAIN"}
    human = {k("P1", "Q1"): "BROKEN"}
    assert metrics.confusion_matrix(agent, human)["BROKEN"]["UNCERTAIN"] == 1


def test_recall_on_broken_strict_and_lenient():
    human = {k("P1", "Q1"): "BROKEN", k("P2", "Q1"): "BROKEN",
             k("P3", "Q1"): "BROKEN", k("P4", "Q1"): "INTACT"}
    agent = {k("P1", "Q1"): "BROKEN", k("P2", "Q1"): "WEAKENING",
             k("P3", "Q1"): "INTACT", k("P4", "Q1"): "INTACT"}
    result = metrics.recall_on_broken(agent, human)
    assert result["n_broken"] == 3
    assert result["strict"] == pytest.approx(1 / 3)
    assert result["lenient"] == pytest.approx(2 / 3)


def test_abstention_rate():
    agent = {k("P1", "Q1"): "UNCERTAIN", k("P2", "Q1"): "INTACT"}
    assert metrics.abstention_rate(agent) == 0.5


# --- status carry-forward ---------------------------------------------------


def test_no_new_evidence_carries_the_status_forward():
    series = metrics.status_series(
        {"Q1": "BROKEN", "Q2": "NO_NEW_EVIDENCE", "Q3": "NO_NEW_EVIDENCE"}
    )
    assert series == {"Q1": "BROKEN", "Q2": "BROKEN", "Q3": "BROKEN", "Q4": "BROKEN"}


def test_uncertain_also_carries_forward():
    series = metrics.status_series({"Q1": "WEAKENING", "Q2": "UNCERTAIN"})
    assert series["Q2"] == "WEAKENING"


def test_a_pillar_starts_intact():
    assert metrics.status_series({})["Q1"] == "INTACT"


# --- false alerts -----------------------------------------------------------


def test_a_change_the_human_also_made_is_not_a_false_alert():
    agent = {k("P1", "Q1"): "BROKEN"}
    human = {k("P1", "Q1"): "BROKEN"}
    result = metrics.false_alerts(agent, human)
    assert result["false_alerts"] == 0
    assert result["true_alerts"] == 1


def test_a_change_the_human_did_not_make_is_a_false_alert():
    agent = {k("P1", "Q1"): "BROKEN"}
    human = {k("P1", "Q1"): "INTACT"}
    assert metrics.false_alerts(agent, human)["false_alerts"] == 1


def test_a_change_to_a_different_status_is_still_a_false_alert():
    """The human moved too, but not to where the agent went."""
    agent = {k("P1", "Q1"): "BROKEN"}
    human = {k("P1", "Q1"): "WEAKENING"}
    assert metrics.false_alerts(agent, human)["false_alerts"] == 1


def test_false_alerts_are_reported_per_position_quarter():
    agent = {k("P1", "Q1"): "BROKEN"}
    human = {k("P1", "Q1"): "INTACT"}
    result = metrics.false_alerts(agent, human)
    assert result["position_quarters"] == 4
    assert result["false_per_position_quarter"] == pytest.approx(0.25)


def test_routing_recall_ignores_quarters_with_no_evidence():
    human = {k("P1", "Q1"): "BROKEN", k("P2", "Q1"): "NO_NEW_EVIDENCE"}
    assert metrics.routing_recall({k("P1", "Q1")}, human) == {"n": 1, "recall": 1.0}


def test_routing_recall_catches_a_pillar_never_assessed():
    human = {k("P1", "Q1"): "BROKEN"}
    assert metrics.routing_recall(set(), human)["recall"] == 0.0


# --- baseline ---------------------------------------------------------------

KEYWORDS = ["renewal rate", "membership"]


def test_baseline_says_nothing_when_no_keyword_appears():
    assert baseline.classify_filing("Revenue grew.", KEYWORDS) == "NO_NEW_EVIDENCE"


def test_baseline_says_intact_on_a_keyword_with_no_negative_nearby():
    text = "Our membership renewal rate remained strong at 92.7%."
    assert baseline.classify_filing(text, KEYWORDS) == "INTACT"


def test_baseline_says_weakening_on_one_or_two_co_occurrences():
    text = "The membership renewal rate declined to 89.1%."
    assert baseline.classify_filing(text, KEYWORDS) == "WEAKENING"


def test_baseline_says_broken_at_three_co_occurrences():
    text = ("Membership declined. The renewal rate declined. "
            "Membership revenue was lower and membership fell below plan.")
    assert baseline.classify_filing(text, KEYWORDS) == "BROKEN"


def test_negative_terms_match_as_stems():
    """'restructur' is written as a stem so it catches its inflections."""
    text = "The membership business is being restructured this year."
    assert baseline.classify_filing(text, ["membership"]) == "WEAKENING"


def test_a_distant_negative_term_does_not_count():
    """Beyond the 30-word window, a negative word is about something else."""
    text = "membership " + " ".join(["filler"] * 60) + " declined"
    assert baseline.classify_filing(text, ["membership"]) == "INTACT"


def test_baseline_keyword_matching_is_whole_token():
    assert baseline.classify_filing("memberships grew", ["membership"]) == "NO_NEW_EVIDENCE"


# --- lookahead detector -----------------------------------------------------


def test_lookahead_ignores_periods_at_or_before_as_of():
    assert failures.find_lookahead("Revenue fell in Q3 2024 vs Q3 2023.", "2024-05-03") == []


def test_lookahead_flags_a_later_quarter():
    hits = failures.find_lookahead("Weak through Q1 2025.", "2024-05-03")
    assert hits == ["quarter Q1 2025"]


def test_lookahead_flags_a_later_iso_date():
    hits = failures.find_lookahead("Suspended on 2024-08-01.", "2024-05-03")
    assert hits == ["date 2024-08-01"]


def test_lookahead_reports_a_month_and_year_once():
    """'January 2025' must not also be reported as a bare 'year 2025'."""
    assert failures.find_lookahead("Suspended in January 2025.", "2024-05-03") == [
        "month January 2025"
    ]


def test_lookahead_on_empty_rationale():
    assert failures.find_lookahead("", "2024-05-03") == []


# --- label-comparison detectors ---------------------------------------------


def test_missed_break_is_only_recorded_when_the_agent_said_nothing():
    human = {k("P1", "Q1"): "BROKEN", k("P2", "Q1"): "BROKEN"}
    agent = {k("P1", "Q1"): "INTACT", k("P2", "Q1"): "WEAKENING"}
    found = failures.detect_missed_breaks(agent, human)
    assert len(found) == 1
    assert "t1:P1" == found[0]["pillar_uid"]


def test_over_abstention_is_recorded_where_a_human_answered():
    human = {k("P1", "Q1"): "BROKEN"}
    agent = {k("P1", "Q1"): "UNCERTAIN"}
    assert len(failures.detect_over_abstention(agent, human)) == 1


def test_over_abstention_is_not_recorded_where_the_human_saw_nothing_either():
    human = {k("P1", "Q1"): "NO_NEW_EVIDENCE"}
    agent = {k("P1", "Q1"): "UNCERTAIN"}
    assert failures.detect_over_abstention(agent, human) == []


def test_summarize_lists_every_category_even_at_zero():
    counts = failures.summarize([])
    assert set(counts) == set(failures.CATEGORIES)
    assert all(v == 0 for v in counts.values())


def test_record_rejects_an_unknown_category(conn):
    with pytest.raises(ValueError):
        failures.record(conn, "run", "not_a_category", "detail")
