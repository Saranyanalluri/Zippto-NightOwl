import csv
import json
import sqlite3
from contextlib import closing
from fractions import Fraction

import pytest

from scripts import run_questions as runner


@pytest.fixture
def database():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.row_factory = sqlite3.Row
        connection.executescript(runner.SCHEMA + runner.VIEWS)
        connection.executemany("INSERT INTO delivered_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            ("o1", "T1", "A", "2026-09-28 00:00:00", 10001, 3000, 10, 100, 100000),
            ("o2", "T1", "A", "2026-09-28 03:59:59", 20000, 5000, 10, 101, 200000),
            ("o3", "C1", "B", "2026-09-29 02:00:00", 12000, 0, 10, 70, 300000),
            ("o4", "C2", "B", "2026-09-28 04:00:00", 18000, 9000, 10, None, 400000),
            ("o5", "T2", "A", "2026-09-28 12:00:00", 20001, 0, 10, 80, 500000),
            ("o6", "C2", "B", "2026-09-27 23:59:59", 99999, 90000, 10, 60, 900000),
            ("o7", "T2", "A", "2026-11-23 00:00:00", 90000, 0, 10, 60, 900000),
            ("o8", "T3", "A", "2026-08-02 23:59:59", 90000, 0, 10, 60, 900000),
        ])
        connection.executemany("INSERT INTO experiment_assignments VALUES (?, ?)", [
            ("T1", "free_delivery"), ("T2", "free_delivery"), ("T3", "free_delivery"),
            ("C1", "control"), ("C2", "control"),
        ])
        connection.executemany("INSERT INTO store_night_financial_ledger VALUES (?, ?, ?, ?)", [
            ("a", "A", "2026-09-28", 230000), ("a", "A", "2026-09-29", 230000),
            ("b", "B", "2026-09-29", 230000), ("c", "C", "2026-09-28", 230000),
            ("a", "A", "2026-09-27", 230000), ("a", "A", "2026-11-23", 230000),
        ])
        connection.executemany("INSERT INTO order_lineage VALUES (?, ?, ?)", [
            (2, "exact_duplicate", "UTC"), (3, "equivalent_duplicate", "IST"), (4, "equivalent_duplicate", "UTC"),
            (5, "test_excluded", "UTC"), (6, "delivered", "IST"), (7, "refund", "UTC"),
        ])
        yield connection


def query(connection, number):
    sql = (runner.ROOT / "sql" / runner.QUERY_FILES[number - 1]).read_text(encoding="utf-8")
    connection.row_factory = sqlite3.Row
    return {row["label"]: dict(row) for row in connection.execute(sql)}


def pair(row):
    return row["numerator"], row["denominator"]


def test_q01_counts_full_placement_window(database):
    assert pair(query(database, 1)["all 16 weeks"]) == (6, None)


def test_q02_refunds_subtracted_once_for_launch_parents(database):
    rows = query(database, 2)
    assert list(rows) == ["A", "B"]
    assert [(r["numerator"], r["gross_gmv_paise"], r["refunded_gmv_paise"], r["city_rank"]) for r in rows.values()] == [
        (42002, 50002, 8000, 1), (21000, 30000, 9000, 2),
    ]


def test_q03_cutoff_and_night_boundaries(database):
    rows = query(database, 3)
    assert pair(rows["night"]) == (3, 5)
    assert pair(rows["day"]) == (2, 5)
    assert rows["night"]["answer"] == 60 and rows["day"]["answer"] == 40
    assert [r[0] for r in database.execute(
        "SELECT order_id FROM launch_delivered_orders WHERE is_night = 1 ORDER BY order_id"
    )] == ["o1", "o2", "o3"]


def test_q04_uses_gross_gmv_and_retains_exact_ratios(database):
    rows = query(database, 4)
    assert pair(rows["night"]) == (42001, 3)
    assert pair(rows["day"]) == (38001, 2)
    assert runner.exact_value(4, rows["night"])[1] == Fraction(42001, 300)
    assert runner.exact_value(4, rows["day"])[2] == "190.01"


def test_q05_inclusive_duration_boundary_and_missing_records(database):
    rows = query(database, 5)
    assert pair(rows["night"]) == (2, 3)
    assert pair(rows["day"]) == (1, 1)
    assert rows["day"]["delivered_orders"] == 2
    assert rows["day"]["missing_duration_orders"] == 1
    assert runner.exact_value(5, rows["night"])[2] == "66.67"


def test_q06_fixed_cost_once_per_store_night_including_empty_rows(database):
    rows = query(database, 6)
    assert pair(rows["night"]) == (-91400000, 3)
    assert rows["night"]["fixed_cost_paise"] == 920000
    assert pair(rows["day"]) == (900000, 2)
    assert rows["day"]["fixed_cost_paise"] == 0


def test_q07_same_city_economics_as_q06_and_empty_city_undefined(database):
    rows = query(database, 7)
    assert list(rows) == ["A", "B", "C"]
    assert rows["A"]["is_worst_city"] == 1
    assert pair(rows["A"]) == (-45700000, 2)
    assert pair(rows["B"]) == (-22700000, 1)
    assert pair(rows["C"]) == (-23000000, 0)
    assert rows["C"]["answer"] is None
    assert sum(r["numerator"] for r in rows.values()) == query(database, 6)["night"]["numerator"]


def test_q08_only_unique_night_customers_are_in_denominator(database):
    row = query(database, 8)["night customers"]
    assert pair(row) == (1, 2)
    assert row["answer"] == 50


def test_q09_refund_rate_is_monetary(database):
    rows = query(database, 9)
    assert pair(rows["night"]) == (8000, 42001)
    assert pair(rows["day"]) == (9000, 38001)
    assert runner.exact_value(9, rows["night"])[1] == Fraction(800000, 42001)


def test_q10_both_duplicate_dispositions_exclude_test_exclusion(database):
    row = query(database, 10)["duplicate rows removed"]
    assert pair(row) == (3, None)
    assert (row["exact_surplus_rows"], row["equivalent_surplus_rows"]) == (1, 2)


def test_q11_raw_utc_counts_duplicates_test_and_refund_rows(database):
    row = query(database, 11)["raw UTC rows"]
    assert pair(row) == (4, None)
    assert row["raw_population_rows"] == 6


def test_q12_zero_order_users_unequal_arms_and_relative_control_lift(database):
    rows = query(database, 12)
    assert pair(rows["free_delivery"]) == (2, 3)
    assert pair(rows["control"]) == (1, 2)
    assert pair(rows["relative lift"]) == (1, 3)
    assert runner.exact_value(12, rows["relative lift"])[2] == "33.33"
    database.execute("DELETE FROM delivered_orders WHERE order_id = 'o3'")
    rows = query(database, 12)
    assert pair(rows["control"]) == (0, 2)
    assert rows["relative lift"]["answer"] is None
    assert runner.exact_value(12, rows["relative lift"])[1] is None


def test_standalone_database_reports_and_regeneration(tmp_path):
    payload = runner.run(output_root=tmp_path)
    files = {
        "processed/questions.sqlite", "reports/ANSWER_TABLE.md", "reports/SQL_VALIDATION.md",
        "reports/answer_table.json", "reports/answer_table.csv",
    }
    assert {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()} == files
    for rel in files:
        assert runner.digest(tmp_path / rel) == runner.digest(runner.ROOT / rel)
    with closing(sqlite3.connect((tmp_path / "processed/questions.sqlite").as_uri() + "?mode=ro", uri=True)) as connection:
        assert len(connection.execute("PRAGMA database_list").fetchall()) == 1
        for entry in payload["questions"]:
            observed = query(connection, entry["number"])
            assert entry["question"] == runner.official_wording(runner.ROOT)[entry["number"]]
            assert entry["sql"] in (tmp_path / "reports/ANSWER_TABLE.md").read_text(encoding="utf-8")
            assert all((r["numerator"], r["denominator"]) == pair(observed[r["label"]]) for r in entry["results"])
    exact = json.loads((tmp_path / "reports/answer_table.json").read_text(encoding="utf-8"))
    with (tmp_path / "reports/answer_table.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == sum(len(question["results"]) for question in exact["questions"])
    assert {entry["validation_status"] for entry in rows} == {"passed"}
