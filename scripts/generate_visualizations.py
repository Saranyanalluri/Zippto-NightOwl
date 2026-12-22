"""Generate the P9 local gallery and reusable Plotly exports."""

import argparse
import csv
import json
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from plotly.offline import get_plotlyjs
from plotly.io import to_html

if __package__:
    from .business_charts import build_all
    from .run_experiment import digest, require
    from .verify_answers import ROOT, source_hashes
    from .visual_exports import render_pngs
else:
    from business_charts import build_all
    from run_experiment import digest, require
    from verify_answers import ROOT, source_hashes
    from visual_exports import render_pngs


INPUTS = (
    "financial_reconciliation.json", "answer_table.json", "verification_results.json", "experiment_results.json",
    "retention_results.json", "profitability_results.json", "scenario_results.csv", "answer_table.csv", "ANSWER_TABLE.md",
)
PLOT_CONFIG = {"responsive": True, "displaylogo": False, "scrollZoom": False, "displayModeBar": False}
EVIDENCE = {"observed": "Observed", "experiment": "Assignment-based estimate", "scenario": "Hypothetical scenario"}


def read_inputs(root):
    directory = root / "reports"
    p3, p4, p5, p6, p7, p8 = (json.loads((directory / name).read_text(encoding="utf-8")) for name in INPUTS[:6])
    with (directory / "scenario_results.csv").open(encoding="utf-8", newline="") as stream:
        scenarios = list(csv.DictReader(stream))
    return p3, p4, p5, p6, p7, p8, scenarios


def reconcile(p3, p4, p5, p6, p7, p8, scenarios):
    answers = {q["number"]: {r["label"]: r for r in q["results"]} for q in p4["questions"]}
    require(p5["matched_questions"] == list(range(1, 13)) and p5["status"] == "passed", "P5 verification is unavailable")
    baseline = p8["overall"]
    ledger = p3["post_launch"]["night"]
    require((baseline["orders"], baseline["gross_gmv_paise"], baseline["net_gmv_paise"], baseline["primary_after_fixed_q4"]) ==
            (ledger["order_count"], ledger["gmv_paise"], ledger["net_gmv_paise"], ledger["primary_contribution_after_fixed_q4"]),
            "P8 narrative baseline differs from P3")
    require(baseline["primary_after_fixed_q4"] == answers[6]["night"]["numerator"], "Night contribution differs from Q6")
    for row in p8["city"]:
        published = answers[7][row["city"]]
        require(row["primary_after_fixed_q4"] == published["numerator"] and row["orders"] == published["denominator"],
                "City contribution differs from Q7")
    for arm, result in p6["integrity"]["arms"].items():
        published = answers[12][arm]
        require((result["night_orders"], result["assigned_users"]) == (published["numerator"], published["denominator"]),
                "Experiment arms differ from Q12")
    require(p7["validation"]["q8_exact"]["numerator"] == answers[8]["night customers"]["numerator"]
            and p7["validation"]["q8_exact"]["denominator"] == answers[8]["night customers"]["denominator"], "Retention differs from Q8")
    require(len(scenarios) == p8["scenario_rows"], "Scenario CSV row count differs from P8")
    require(sum(row["primary_after_fixed_q4"] for row in p8["weekly"] if row["grain"] == "overall") ==
            baseline["primary_after_fixed_q4"], "Weekly figures do not reconcile to P8")
    require(sum(row["primary_before_fixed_q4"] for row in p8["hourly"] if row["grain"] == "overall") ==
            baseline["primary_before_fixed_q4"], "Hourly variable contribution does not reconcile to P8")


def gallery_markup(charts, pngs, script):
    groups = {}
    for item in charts:
        groups.setdefault(item.category, []).append(item)
    anchors = {category: category.lower().replace(" ", "-") for category in groups}
    nav = "".join(f'<a href="#{anchors[category]}">{escape(category)}</a>' for category in groups)
    sections = []
    for category, entries in groups.items():
        cards = []
        for item in entries:
            chart_html = to_html(item.figure, full_html=False, include_plotlyjs=False, config=PLOT_CONFIG,
                                 div_id=item.slug, default_width="100%")
            static = f' <a href="../assets/charts/{item.slug}.png">PNG</a>' if item.slug in pngs else ""
            cards.append(f'<article aria-label="{escape(item.title)}">{chart_html}'
                         f'<div class="chart-links"><span>{escape(item.source)}</span>'
                         f'<a href="../assets/charts/{item.slug}.html">Open figure</a>{static}</div></article>')
        sections.append(f'<section id="{anchors[category]}" aria-labelledby="label-{anchors[category]}">'
                        f'<h2 id="label-{anchors[category]}">{escape(category)}</h2>{"".join(cards)}</section>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="connect-src 'none'">
<title>Zippto Night Owl | Visualization gallery</title>
<style>
:root {{ color-scheme: light; font-family: "Segoe UI", Arial, sans-serif; color: #16263c; background: #f2f5f8; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; }}
header {{ background: white; border-bottom: 1px solid #dbe3eb; }}
.frame {{ max-width: 1220px; margin: auto; padding: 0 30px; }}
header .frame {{ padding-top: 39px; padding-bottom: 27px; }}
h1 {{ font-size: clamp(2rem,4.3vw,3.4rem); line-height:1.05; letter-spacing: -.042em; margin:0 0 15px; }}
p {{ color:#4b5b70; margin:0; line-height:1.56; }}
nav {{ display:flex; flex-wrap:wrap; gap: 8px 22px; margin-top: 22px; }}
a {{ color:#285681; text-underline-offset: 3px; }}
a:focus-visible {{ outline:2px solid #285681; outline-offset:4px; }}
main {{ padding-bottom: 48px !important; }}
section {{ padding-top:29px; scroll-margin-top:12px; }}
h2 {{ margin:0 0 13px; font-size:1.31rem; }}
article {{ margin:0 0 16px; background:white; border:1px solid #dbe3eb; border-radius:8px; }}
.chart-links {{ display:flex; flex-wrap:wrap; gap:12px; border-top:1px solid #e5ebf1; padding:11px 21px;
  color:#4b5b70; font-size:.82rem; }}
.chart-links span {{ margin-right:auto; }}
@media(max-width:700px) {{ .frame {{ padding-left:12px; padding-right:12px; }} }}
</style><script>{script}</script></head><body>
<header><div class="frame"><h1>Zippto Night Owl</h1>
<p>Visualization gallery · 28 September–22 November 2026 IST</p>
<nav aria-label="Visualization categories">{nav}</nav></div></header>
<main class="frame">{"".join(sections)}</main></body></html>
"""


def write_index(path, charts, pngs, note):
    lines = [
        "# P9 visualization index", "",
        "Open the [offline visualization gallery](VISUALIZATION_GALLERY.html). It contains the renderer and all figure data in one file.",
        "", note, "",
        "| Chart | Evidence | Verified source | Interactive | Static |", "| --- | --- | --- | --- | --- |",
    ]
    last_category = None
    for item in charts:
        if item.category != last_category:
            lines.append(f"| **{item.category}** | | | | |")
            last_category = item.category
        png = f"[PNG](../assets/charts/{item.slug}.png)" if item.slug in pngs else "—"
        lines.append(f"| {item.title} | {EVIDENCE[item.kind]} | {item.source} | "
                     f"[HTML](../assets/charts/{item.slug}.html) | {png} |")
    lines += ["", "All denominators and display limits are carried in figure metadata and notes. "
              "See the [visual design system](../docs/VISUAL_DESIGN_SYSTEM.md) for the P10 figure API.", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def run(root=ROOT, output_root=None, *, static=True):
    root = Path(root).resolve()
    destination = (root if output_root is None else Path(output_root)).resolve()
    dataset = root / "zippto_night_owl_v1.1"
    for path in (destination, (destination / "reports").resolve(), (destination / "assets/charts").resolve()):
        require(path != dataset and dataset not in path.parents, "Output overlaps original dataset")
    protected = [root / "reports" / name for name in INPUTS] + [root / "processed/questions.sqlite"]
    original_hashes = source_hashes(root)
    protected_hashes = {path.name: digest(path) for path in protected}
    p3, p4, p5, p6, p7, p8, scenarios = read_inputs(root)
    reconcile(p3, p4, p5, p6, p7, p8, scenarios)
    charts = build_all(p3, p4, p6, p7, p8, scenarios)
    require(len(charts) == len({item.slug for item in charts}) == 24, "Required business chart set is incomplete")
    script = get_plotlyjs()
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".p9-stage-", dir=destination) as stage_name:
        stage = Path(stage_name)
        assets = stage / "assets/charts"
        reports = stage / "reports"
        assets.mkdir(parents=True)
        reports.mkdir()
        (assets / "plotly.min.js").write_text(script, encoding="utf-8")
        for item in charts:
            individual = to_html(item.figure, full_html=True, include_plotlyjs="plotly.min.js", config=PLOT_CONFIG,
                                 div_id=item.slug)
            (assets / f"{item.slug}.html").write_text(individual, encoding="utf-8")
        pngs, note = (render_pngs([item for item in charts if item.static], assets, script) if static
                      else (set(), "HTML-only mode. Static rendering was skipped for this run."))
        (reports / "VISUALIZATION_GALLERY.html").write_text(gallery_markup(charts, pngs, script), encoding="utf-8")
        write_index(reports / "VISUALIZATION_INDEX.md", charts, pngs, note)
        require(source_hashes(root) == original_hashes and protected_hashes == {path.name: digest(path) for path in protected},
                "Original data or prior verified outputs changed during P9")
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                target = destination / path.relative_to(stage)
                target.parent.mkdir(parents=True, exist_ok=True)
                path.replace(target)
    return {"charts": len(charts), "static_png": len(pngs), "export_note": note,
            "original_hashes": original_hashes, "protected_hashes": protected_hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, help="Optional destination for reports and chart assets")
    parser.add_argument("--html-only", action="store_true", help="Skip static browser rendering")
    args = parser.parse_args()
    started = perf_counter()
    try:
        result = run(output_root=args.output_root, static=not args.html_only)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"P9 stopped: {exc}") from exc
    print(f"Generated {result['charts']} offline charts and {result['static_png']} PNGs in {perf_counter() - started:.2f}s.")
    print(result["export_note"])


if __name__ == "__main__":
    main()
