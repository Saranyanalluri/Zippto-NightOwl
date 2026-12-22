import csv
import json
from datetime import time
from pathlib import Path

import pytest

from scripts import verify_answers as review


def fixture_reference():
    rows, stores, customers, riders, assignments, rates, sheet = review.synthetic_inputs()
    raw = review.ingest_orders(rows, stores)
    return review.calculate(raw, stores, customers, riders, assignments, rates, sheet)


def test_synthetic_reference_operands_for_all_twelve_questions():
    result = fixture_reference()
    answers = result["answers"]
    expected = {
        1: {"all 16 weeks": (6, None)},
        2: {"Mumbai": (49573, None), "Hyderabad": (35006, None)},
        3: {"night": (3, 5), "day": (2, 5)},
        4: {"night": (35050, 3), "day": (55103, 2)},
        5: {"night": (2, 3), "day": (2, 2)},
        6: {"night": (-3865145798, 3)},
        7: {"Gurugram": (-1288000000, 0)},
        8: {"night customers": (1, 2)},
        9: {"night": (2532, 35050), "day": (3042, 55103)},
        10: {"duplicate rows removed": (3, None)},
        11: {"raw UTC rows": (2, None)},
        12: {"free_delivery": (2, 3), "control": (1, 2), "relative lift": (1, 3)},
    }
    assert set(answers) == set(expected)
    for question, labels in expected.items():
        actual = {row["label"]: (row["numerator"], row["denominator"]) for row in answers[question]}
        assert {label: actual[label] for label in labels} == labels
    assert answers[2][0]["label"] == "Mumbai"
    assert answers[7][0]["label"] == "Hyderabad"
    assert answers[7][-1]["exact_answer"] is None
    assert answers[12][-1]["display_answer"] == "33.33"
    assert result["store_nights"] == {"eligible": 168, "empty": 166}
    assert result["refund_timing"]["prelaunch_parent_with_post_launch_event"] == {"events": 1, "refunded_gmv_paise": 637}
    assert result["refund_timing"]["event_on_or_after_end_any_parent"] == {"events": 1, "refunded_gmv_paise": 3042}


@pytest.mark.parametrize(
    ("source", "stamp", "is_launch", "is_night"),
    [
        ("legacy_pos", "2026-09-27T18:29:59Z", False, False),
        ("legacy_pos", "2026-09-27T18:30:00Z", True, True),
        ("legacy_pos", "2026-09-27T22:29:59Z", True, True),
        ("legacy_pos", "2026-09-27T22:30:00Z", True, False),
        ("app", "2026-09-28 00:00:00", True, True),
        ("app", "2026-09-28 04:00:00", True, False),
    ],
)
def test_ist_launch_and_night_boundaries(source, stamp, is_launch, is_night):
    when, _ = review.parsed_time(stamp, source)
    assert (when >= review.LAUNCH) == is_launch
    assert (when.time() < time(4)) == is_night


def test_preserves_duplicate_types_and_rejects_material_conflicts():
    rows, stores, *_ = review.synthetic_inputs()
    original = review.ingest_orders(rows, stores)
    assert original.disposition["exact_duplicate"] == 2
    assert original.disposition["equivalent_duplicate"] == 1
    assert original.disposition["test_excluded"] == 1
    assert original.canonical["O1"].timestamp == review.LAUNCH
    assert original.canonical["O1"].city == "Mumbai"
    conflicting = {**rows[2], "gmv": "180.18"}
    with pytest.raises(ValueError, match="Material duplicate conflict for O1"):
        review.ingest_orders([*rows, conflicting], stores)


def test_refund_fanout_is_avoided_and_excess_refund_is_rejected():
    rows, stores, customers, riders, assignments, rates, sheet = review.synthetic_inputs()
    result = fixture_reference()
    assert result["refunds"]["raw_rows"] == 5
    assert result["refunds"]["distinct_ids"] == 4
    assert result["refunds"]["unchecked_raw_inner_join_rows"] == 9
    corrupt = [{**row, "gmv": "-200"} if row["order_id"] == "O1-R" else row for row in rows]
    with pytest.raises(ValueError, match="Aggregate refunds exceed"):
        review.calculate(review.ingest_orders(corrupt, stores), stores, customers, riders, assignments, rates, sheet)


def test_all_required_and_additional_mutations_are_detected():
    mutations = {row["mutation"]: row for row in review.run_mutations()}
    assert {
        "utc_as_ist", "inclusive_0400", "exclude_launch_midnight", "retain_duplicate_rows",
        "subtract_refunds_twice", "fixed_cost_times_order_count", "exclude_empty_store_nights",
        "purchasing_users_only", "refunded_order_frequency", "repeat_divided_by_assignments",
    } <= mutations.keys()
    assert len(mutations) == 19
    assert all(row["detected"] and row["mismatched_fields"] for row in mutations.values())


def test_comparator_rejects_wrong_counts_even_with_the_same_percentage():
    exact = review.answer("night", 1, 3, multiplier=100, places=2)
    wrong = review.answer("night", 2, 6, multiplier=100, places=2)
    assert exact["display_answer"] == wrong["display_answer"]
    assert exact["exact_answer"] == wrong["exact_answer"]
    result = review.compare_answers({3: [exact]}, {3: [wrong]})
    assert not result[0]["match"]
    assert result[0]["differences"] == ["numerator", "denominator"]


def test_raw_reconstruction_needs_no_production_artifacts(tmp_path):
    rows, stores, customers, riders, assignments, rates, sheet = review.synthetic_inputs()
    for filename, fields, values in (
        ("orders.csv", tuple(rows[0]), rows),
        ("stores.csv", ("store_id", "city", "night_enabled"), [dict(row, store_id=key) for key, row in stores.items()]),
        ("customers.csv", ("customer_id",), [{"customer_id": uid} for uid in sorted(customers)]),
        ("riders.csv", ("rider_id",), [{"rider_id": rider} for rider in sorted(riders)]),
        ("experiment_assignment.csv", ("customer_id", "experiment_group", "assigned_at"),
         [{"customer_id": uid, "experiment_group": arm, "assigned_at": "2026-09-28"} for uid, arm in assignments.items()]),
        ("cost_rider_by_hour.csv", ("hour", "rider_cost_per_order"),
         [{"hour": hour, "rider_cost_per_order": value} for hour, value in rates.items()]),
    ):
        with (tmp_path / filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(values)
    (tmp_path / "cost_sheet.json").write_text(json.dumps(sheet, default=str), encoding="utf-8")
    assert review.reconstruct(tmp_path) == fixture_reference()


def test_independent_full_run_reproduces_published_reports(tmp_path):
    result = review.run(review.ROOT, tmp_path)
    assert result["status"] == "passed"
    assert result["matched_questions"] == list(range(1, 13))
    assert result["summary"]["matched_answer_rows"] == result["summary"]["answer_rows"] == 25
    assert all(row["match"] for row in result["prior_reconciliations"])
    assert result["numeric_tolerance"] == "none"
    expected_files = {"INDEPENDENT_VERIFICATION.md", "verification_results.json", "mutation_test_results.csv", "answer_comparison.csv"}
    assert {path.name for path in tmp_path.iterdir()} == expected_files
    for filename in expected_files:
        assert (tmp_path / filename).read_bytes() == (review.ROOT / "reports" / filename).read_bytes()


def test_cli_nonzero_when_published_result_differs(tmp_path, monkeypatch):
    original_read = review.read_json

    def altered_read(path: Path):
        data = original_read(path)
        if path.name == "answer_table.json":
            data["questions"][0]["results"][0]["numerator"] += 1
        return data

    monkeypatch.setattr(review, "read_json", altered_read)
    assert review.main(["--output-dir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "verification_results.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert report["summary"]["matched_questions"] == 11
    assert len(report["blockers"]) == 1
    assert "P4 JSON, Q01" in report["blockers"][0]
