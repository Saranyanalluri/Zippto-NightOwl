"""Publish the P4 SQLite database and the 12 traceable answer artifacts."""

import csv
import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

if __package__:
    from .audit_data_quality import ROOT, DATASET, verify_inputs
    from .question_validation import validate, verify
else:
    from audit_data_quality import ROOT, DATASET, verify_inputs
    from question_validation import validate, verify


QUERY_FILES = (
    "01_delivered_orders.sql", "02_city_net_gmv.sql", "03_night_order_share.sql",
    "04_average_order_value.sql", "05_on_time_delivery.sql", "06_contribution_margin.sql",
    "07_worst_city.sql", "08_night_repeat_rate.sql", "09_refund_rate.sql",
    "10_duplicate_rows.sql", "11_utc_timestamps.sql", "12_experiment_lift.sql",
)

VIEWS = """
CREATE VIEW launch_delivered_orders AS
SELECT *, CASE WHEN substr(ist_timestamp, 12, 8) < '04:00:00' THEN 1 ELSE 0 END AS is_night
FROM delivered_orders
WHERE ist_timestamp >= '2026-09-28 00:00:00'
  AND ist_timestamp < '2026-11-23 00:00:00';

CREATE VIEW launch_contribution_facts AS
SELECT city, is_night, 1 AS order_count,
       primary_contribution_before_fixed_q4 AS contribution_before_fixed_q4,
       0 AS fixed_cost_paise
FROM launch_delivered_orders
UNION ALL
SELECT city, 1, 0, 0, fixed_cost_paise
FROM store_night_financial_ledger
WHERE ist_date >= '2026-09-28' AND ist_date < '2026-11-23';
"""

SCHEMA = """
CREATE TABLE delivered_orders (
    order_id TEXT PRIMARY KEY NOT NULL, customer_id TEXT NOT NULL,
    city TEXT NOT NULL, ist_timestamp TEXT NOT NULL,
    gmv_paise INTEGER NOT NULL, refund_total_paise INTEGER NOT NULL,
    promised_minutes INTEGER, delivered_tenths_minute INTEGER,
    primary_contribution_before_fixed_q4 INTEGER NOT NULL
) STRICT;
CREATE TABLE experiment_assignments (
    customer_id TEXT PRIMARY KEY NOT NULL, experiment_group TEXT NOT NULL
) STRICT;
CREATE TABLE order_lineage (
    source_record INTEGER PRIMARY KEY, outcome TEXT NOT NULL, raw_timezone TEXT NOT NULL
) STRICT;
CREATE TABLE store_night_financial_ledger (
    store_id TEXT NOT NULL, city TEXT NOT NULL, ist_date TEXT NOT NULL, fixed_cost_paise INTEGER NOT NULL,
    PRIMARY KEY (store_id, ist_date)
) STRICT;
CREATE INDEX delivered_orders_ist ON delivered_orders(ist_timestamp);
"""

LAUNCH = "Canonical delivered placements from 2026-09-28 00:00 through 2026-11-23 00:00 IST, end exclusive."
NIGHT = "Night is 00:00 inclusive through 04:00 exclusive IST."
PARENT = "All supplied distinct refunds follow their delivered parent. Parent placement selects the cohort."
FINANCE = "The P3 primary formula applies 22% to gross GMV after discount, adds the recorded fee, and subtracts rider and packaging costs. The refund revenue adjustment is zero."
FIXED = "Fixed operating costs come from a separate ledger, including empty eligible store-nights, one charge per store and date."


@dataclass(frozen=True)
class Definition:
    unit: str
    numerator_unit: str
    denominator_unit: str | None
    scale_numerator: int
    scale_denominator: int
    decimals: int
    population: str
    assumptions: str
    sources: tuple[str, ...]


DEFINITIONS = {
    1: Definition("orders", "orders", None, 1, 1, 0, "Canonical delivered orders from 2026-08-03 through 2026-11-23 IST, end exclusive.", "P2 canonical deliveries exclude tests, cancellations, refund events and duplicate surplus.", ("delivered_orders",)),
    2: Definition("INR", "net GMV paise", None, 1, 100, 2, LAUNCH, PARENT + " Rank by descending net GMV, with tied ranks shared.", ("launch_delivered_orders",)),
    3: Definition("%", "band orders", "all launch orders", 100, 1, 2, LAUNCH, NIGHT + " Day is the complement.", ("launch_delivered_orders",)),
    4: Definition("INR/order", "gross GMV paise", "band orders", 1, 100, 2, LAUNCH, NIGHT + " AOV uses gross GMV.", ("launch_delivered_orders",)),
    5: Definition("%", "on-time orders", "band orders with both durations", 100, 1, 2, LAUNCH, NIGHT + " Actual tenths of a minute must be at or below promised minutes multiplied by 10. Missing durations are counted separately and excluded from the rate. P2 requires zero missing delivered durations.", ("launch_delivered_orders",)),
    6: Definition("INR/order", "contribution q4", "band orders", 1, 10000, 2, LAUNCH, NIGHT + " " + FINANCE + " " + FIXED, ("launch_contribution_facts", "launch_delivered_orders", "store_night_financial_ledger")),
    7: Definition("INR/night order", "contribution q4", "city night orders", 1, 10000, 2, LAUNCH + " Night only.", NIGHT + " " + FINANCE + " " + FIXED + " The lowest negative rate wins. Ties share rank.", ("launch_contribution_facts", "launch_delivered_orders", "store_night_financial_ledger")),
    8: Definition("%", "repeat night customers", "unique night customers", 100, 1, 2, LAUNCH + " Night only.", NIGHT + " A repeat customer has at least two qualifying deliveries.", ("launch_delivered_orders",)),
    9: Definition("%", "refunded GMV paise", "gross GMV paise", 100, 1, 2, LAUNCH, NIGHT + " " + PARENT + " This is a monetary ratio.", ("launch_delivered_orders",)),
    10: Definition("rows", "duplicate surplus rows", None, 1, 1, 0, "All original rows in the P2 lineage across the full extract.", "Include exact and equivalent nonidentical surplus outcomes. Test exclusion is a separate outcome.", ("order_lineage",)),
    11: Definition("rows", "raw UTC rows", None, 1, 1, 0, "All original rows in the P2 lineage across the full extract.", "Use the validated raw timestamp family before any exclusions or deduplication.", ("order_lineage",)),
    12: Definition("night orders/user", "night orders", "assigned users", 1, 1, 4, "All assigned users, with qualifying night deliveries within the since-launch IST window.", NIGHT + " Keep zero-order users. Relative lift divides the rate difference by the control rate.", ("experiment_assignments", "launch_delivered_orders")),
}

LIFT_DEFINITION = Definition(
    "%", "treatment orders × control users − control orders × treatment users",
    "control orders × treatment users", 100, 1, 2, DEFINITIONS[12].population,
    DEFINITIONS[12].assumptions, DEFINITIONS[12].sources,
)


def official_wording(root):
    source = (root / DATASET / "questions.md").read_text(encoding="utf-8")
    questions = {int(number): wording.replace("**", "") for number, wording in re.findall(r"^(\d+)\.\s+(.+)$", source, re.M)}
    verify(set(questions) == set(range(1, 13)), "Official numbered questions missing or incomplete")
    return questions


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build_database(connection, canonical, financial):
    for name, path in (("canonical", canonical), ("finance", financial)):
        connection.execute(f"ATTACH DATABASE ? AS {name}", (path.resolve().as_uri() + "?mode=ro",))
    connection.executescript(SCHEMA + VIEWS)
    connection.executescript("""
        INSERT INTO delivered_orders
        SELECT order_id, customer_id, city, ist_timestamp, gmv_paise, refund_total_paise,
               promised_minutes, delivered_tenths_minute, primary_contribution_before_fixed_q4
        FROM finance.order_financials ORDER BY order_id;
        INSERT INTO experiment_assignments
        SELECT customer_id, experiment_group FROM canonical.experiment_assignments ORDER BY customer_id;
        INSERT INTO order_lineage
        SELECT source_record, outcome, raw_timezone FROM canonical.order_lineage ORDER BY source_record;
        INSERT INTO store_night_financial_ledger
        SELECT store_id, city, ist_date, fixed_cost_paise FROM finance.store_night_financial_ledger ORDER BY store_id, ist_date;
    """)
    mismatches = connection.execute("""
        SELECT COUNT(*) FROM launch_delivered_orders AS q
        LEFT JOIN canonical.delivered_orders AS p USING (order_id)
        WHERE p.ist_timestamp IS NOT q.ist_timestamp OR p.is_post_launch IS NOT 1 OR p.is_night IS NOT q.is_night
    """).fetchone()[0]
    verify(mismatches == 0, "Analytical SQLite launch view disagrees with the canonical IST classification")


def execute_questions(connection, sql_dir):
    results, queries = {}, {}
    connection.row_factory = sqlite3.Row
    for question, filename in enumerate(QUERY_FILES, 1):
        try:
            queries[question] = (sql_dir / filename).read_text(encoding="utf-8").strip()
            results[question] = [dict(row) for row in connection.execute(queries[question])]
        except (OSError, sqlite3.Error) as exc:
            raise ValueError(f"Q{question:02d} ({filename}) could not execute: {exc}") from exc
        verify(results[question] and len({row["label"] for row in results[question]}) == len(results[question]),
               f"Q{question:02d} returned missing or duplicate result labels")
    return results, queries


def exact_value(question, row):
    definition = LIFT_DEFINITION if question == 12 and row["label"] == "relative lift" else DEFINITIONS[question]
    denominator = row["denominator"] if definition.denominator_unit else 1
    ratio = None if not denominator else Fraction(
        row["numerator"] * definition.scale_numerator, denominator * definition.scale_denominator,
    )
    verify((row["answer"] is None if ratio is None else math.isclose(row["answer"], float(ratio), rel_tol=1e-12, abs_tol=1e-12)),
           f"Q{question:02d} displayed SQL value disagrees with its exact ratio for {row['label']}")
    if ratio is None:
        return definition, ratio, "undefined"
    with localcontext() as context:
        context.prec = 50
        text = format((Decimal(ratio.numerator) / Decimal(ratio.denominator)).quantize(
            Decimal(1).scaleb(-definition.decimals), rounding=ROUND_HALF_UP
        ), f",.{definition.decimals}f")
    return definition, ratio, text


def answer_payload(root, results, queries, checks, hashes):
    wordings = official_wording(root)
    questions = []
    for number, filename in enumerate(QUERY_FILES, 1):
        definition = DEFINITIONS[number]
        rows = []
        for row in results[number]:
            metric, exact, text = exact_value(number, row)
            rows.append({
                "label": row["label"], "numerator": row["numerator"], "numerator_unit": metric.numerator_unit,
                "denominator": row["denominator"], "denominator_unit": metric.denominator_unit,
                "unit": metric.unit, "display_answer": text,
                "exact_answer": None if exact is None else {"numerator": exact.numerator, "denominator": exact.denominator},
                "details": {name: value for name, value in row.items() if name not in ("label", "numerator", "denominator", "answer")},
            })
        questions.append({
            "number": number, "question": wordings[number], "sql_filename": filename, "sql": queries[number],
            "population": definition.population, "assumptions": definition.assumptions,
            "source_tables": definition.sources, "validation_status": "passed", "validation_checks": checks[number], "results": rows,
        })
    return {"database": "processed/questions.sqlite", "question_source": f"{DATASET}/questions.md",
            "rounding": "Exact integer ratios. Display uses Decimal half-up to two places, four for orders per user and zero for counts.",
            "original_sha256": hashes["original"], "source_database_sha256": hashes["database"], "questions": questions}


def format_details(number, details):
    if number == 2:
        return f"Rank {details['city_rank']}, gross {details['gross_gmv_paise']:,} paise, refunds {details['refunded_gmv_paise']:,} paise"
    if number in (6, 7):
        note = f"Before fixed {details['before_fixed_q4']:,} q4, fixed {details['fixed_cost_paise']:,} paise"
        if number == 7:
            note = f"Rank {details['city_rank']}" + (" (worst city), " if details["is_worst_city"] else ", ") + note
        return note
    return ", ".join(f"{name.replace('_', ' ')} {value:,}" for name, value in details.items())


def write_answers(stage, payload):
    (stage / "answer_table.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    csv_fields = [
        "question_number", "question", "label", "display_answer", "unit", "numerator", "numerator_unit",
        "denominator", "denominator_unit", "exact_answer_numerator", "exact_answer_denominator",
        "details", "population", "assumptions", "source_tables", "validation_status", "sql_filename", "sql",
    ]
    with (stage / "answer_table.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=csv_fields)
        writer.writeheader()
        for entry in payload["questions"]:
            for row in entry["results"]:
                exact = row["exact_answer"] or {}
                writer.writerow({
                    **{key: entry[key] for key in ("question", "population", "assumptions", "validation_status", "sql_filename", "sql")},
                    **{key: row[key] for key in ("label", "display_answer", "unit", "numerator", "numerator_unit", "denominator", "denominator_unit")},
                    "question_number": entry["number"], "source_tables": ", ".join(entry["source_tables"]),
                    "exact_answer_numerator": exact.get("numerator"), "exact_answer_denominator": exact.get("denominator"),
                    "details": json.dumps(row["details"]),
                })
    document = [
        "# Official business questions and SQL answers", "",
        "The question wording follows the numbered [official dataset questions](../zippto_night_owl_v1.1/questions.md). "
        "Every query runs directly on [questions.sqlite](../processed/questions.sqlite). "
        "Counts are displayed as integers, orders per assigned user to four places, and other results to two places. "
        "Display uses Decimal half-up rounding. JSON and CSV retain exact numerator/denominator pairs, including any unit scale. "
        "One q4 equals ₹0.0001. See [SQL validation](SQL_VALIDATION.md) for reproduction and reconciliation.", "",
    ]
    for entry in payload["questions"]:
        document.extend([
            f"## Q{entry['number']:02d} · {entry['question']}", "",
            "| Result | Answer | Units | Numerator | Denominator | Evidence |", "| --- | ---: | --- | ---: | ---: | --- |",
        ])
        for row in entry["results"]:
            den = "—" if row["denominator"] is None else f"{row['denominator']:,} {row['denominator_unit']}"
            num = f"{row['numerator']:,} {row['numerator_unit']}"
            detail = format_details(entry["number"], row["details"]) or "—"
            document.append(f"| {row['label']} | **{row['display_answer']}** | {row['unit']} | {num} | {den} | {detail} |")
        document.extend([
            "", f"**Population.** {entry['population']}", "", f"**Assumptions.** {entry['assumptions']}", "",
            "**Sources.** " + ", ".join(f"`{name}`" for name in entry["source_tables"]) + ".", "",
            "**Validation.** Passed. " + " ".join(entry["validation_checks"]), "",
            "```sql", entry["sql"], "```", "",
        ])
    (stage / "ANSWER_TABLE.md").write_text("\n".join(document), encoding="utf-8")
    lines = [
        "# P4 SQLite validation", "",
        "From the workspace root, regenerate the standalone analytical database and all four answer and validation artifacts.", "",
        "```powershell", "python scripts/run_questions.py", "```", "",
        "Use SQLite directly with any of the 12 SELECT files. For example, run this command if the SQLite CLI is installed.", "",
        "```powershell", 'sqlite3 -readonly processed/questions.sqlite ".read sql/06_contribution_margin.sql"', "```", "",
        "The runner creates a compact standalone database from read-only projections of the canonical P2 and financial P3 databases. "
        "The launch views use the established IST placement window and night boundary. The contribution view appends fixed store-night facts independently "
        "of order activity. The post-build check runs every query from a fresh read-only connection with no attached databases. "
        "The P4 delivered and store-night tables project P3 order financials and the fixed-cost ledger. "
        "The assignments and lineage project their respective canonical P2 tables.", "",
        "| Question | Status | Check |", "| --- | --- | --- |",
    ]
    for entry in payload["questions"]:
        lines.append(f"| Q{entry['number']:02d} | Passed | {' '.join(entry['validation_checks'])} |")
    lines.extend(["", "Original SHA-256 hashes were verified against P0 before and after the build. "
                  "Both P2 and P3 SQLite source hashes were unchanged. P4 uses only existing definitions and adds no dependencies.", ""])
    (stage / "SQL_VALIDATION.md").write_text("\n".join(lines), encoding="utf-8")


def run(root=ROOT, output_root=None):
    root = Path(root).resolve()
    output_root = root if output_root is None else Path(output_root).resolve()
    source = root / DATASET
    for target in (output_root, (output_root / "processed").resolve(), (output_root / "reports").resolve()):
        verify(target != source and source not in target.parents, "Output path overlaps the original dataset")
    canonical, financial = [root / "processed" / name for name in ("night_owl.sqlite", "financial.sqlite")]
    databases = {path.name: digest(path) for path in (canonical, financial)}
    hashes = {"original": verify_inputs(root), "database": databases}
    output_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".p4-stage-", dir=output_root) as workspace:
        stage = Path(workspace)
        database = stage / "questions.sqlite"
        with closing(sqlite3.connect(database, uri=True)) as connection:
            build_database(connection, canonical, financial)
            results, queries = execute_questions(connection, root / "sql")
            checks = validate(connection, results, root)
            verify(connection.execute("PRAGMA main.integrity_check").fetchone()[0] == "ok", "P4 SQLite integrity check failed")
            connection.commit()
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            standalone, _ = execute_questions(connection, root / "sql")
            verify(standalone == results, "Standalone SQLite query results differ after detaching P2/P3")
        payload = answer_payload(root, results, queries, checks, hashes)
        write_answers(stage, payload)
        verify(verify_inputs(root) == hashes["original"] and {path.name: digest(path) for path in (canonical, financial)} == databases,
               "Original dataset or analytical source hashes changed during P4")
        for path in sorted(stage.iterdir()):
            target = output_root / ("processed" if path.suffix == ".sqlite" else "reports")
            target.mkdir(exist_ok=True)
            path.replace(target / path.name)
    return payload


if __name__ == "__main__":
    started = perf_counter()
    try:
        payload = run()
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(f"P4 stopped: {exc}") from exc
    print(f"Executed and validated {len(payload['questions'])} standalone SQLite queries in {perf_counter() - started:.2f}s.")
