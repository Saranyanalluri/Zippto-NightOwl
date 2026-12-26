"""P9 Plotly figure builders. Inputs are validated P3 through P8 tables."""

import plotly.graph_objects as go
from plotly.subplots import make_subplots

if __package__:
    from . import visual_design as style
else:
    import visual_design as style


def chart(slug, category, kind, title, note, source, figure, *, static=False, **layout):
    return style.Chart(slug, category, kind, title, note, source,
                       style.finish(figure, title=title, kind=kind, note=note, **layout), static)


def table(headers, columns, *, widths=None, colors=None, row_height=41):
    fills = [["#f3f6fa" if i % 2 == 0 else "#ffffff" for i in range(len(columns[0]))] for _ in columns]
    return go.Figure(go.Table(
        columnwidth=widths, header={"values": headers, "align": ["left"] + ["center"] * (len(headers) - 1),
                                   "fill_color": "#e3ebf4", "font": {"size": 14, "color": style.INK}, "height": 44,
                                   "line_color": "#ffffff"},
        cells={"values": columns, "align": ["left"] + ["center"] * (len(headers) - 1), "fill_color": fills,
               "font": {"size": 14, "color": colors or style.INK}, "height": row_height, "line_color": "#ffffff"},
    ))


def executive(p3, answers, p8):
    questions = {q["number"]: {r["label"]: r for r in q["results"]} for q in answers["questions"]}
    bands = p3["post_launch"]
    labels = ["Delivered orders", "Gross GMV", "Net GMV", "Gross AOV", "On-time orders", "Contribution after fixed costs", "Contribution per order"]
    columns = [labels]
    colors = [[style.INK] * len(labels)]
    for band in ("night", "day"):
        data = bands[band]
        contribution = data["primary_contribution_after_fixed_q4"]
        columns.append([
            style.indian_digits(data["order_count"]), style.inr(data["gmv_paise"] / 100, compact=True),
            style.inr(data["net_gmv_paise"] / 100, compact=True), "₹" + questions[4][band]["display_answer"],
            questions[5][band]["display_answer"] + "%", style.inr(style.rupees(contribution), compact=True),
            style.inr(style.rupees(contribution) / data["order_count"]),
        ])
        colors.append([style.INK] * 5 + [style.signed_color(contribution)] * 2)
    yield chart("night-day-kpis", "Executive overview", "observed", "Night and day economics since launch",
                "Delivered orders only. GMV is before discount. AOV uses gross GMV. On-time is within promise. Contribution follows the P3 primary refund and fixed-cost treatment.",
                "P3 financial reconciliation + P4 Q4–Q6", table(["Metric", "Night · 00:00–04:00", "Day · other hours"], columns,
                                                                  widths=[2, 1, 1], colors=colors),
                height=570, left=35)
    bridge = p8["waterfall"]["primary"]
    keys = ("margin_on_gross_gmv_q4", "discount_impact_q4", "delivery_fee_q4", "rider_q4", "packaging_q4")
    values = [style.rupees(bridge[key]) for key in keys] + [
        style.rupees(p8["overall"]["primary_before_fixed_q4"]), style.rupees(bridge["fixed_q4"]),
        style.rupees(bridge["contribution_after_fixed_q4"]),
    ]
    bridge_title = "Night overhead exceeds variable contribution" if values[-1] < 0 < values[5] else "Night contribution waterfall"
    yield chart("night-waterfall", "Executive overview", "observed", bridge_title,
                "Primary P3 interpretation. The 22% gross merchandise margin is reduced by the revenue impact of discounts. Refunds affect net GMV with zero separate primary contribution adjustment.",
                "P8 primary waterfall, reconciled to P3 and P4 Q6",
                style.waterfall(["Gross goods<br>margin", "Discount<br>impact", "Delivery<br>fees", "Rider<br>cost",
                                 "Packaging", "Before<br>fixed", "Night<br>overhead", "After<br>fixed"], values, {5, 7}),
                static=True, height=560, left=92)
    ranked = sorted(p8["city"], key=lambda row: (-row["primary_after_fixed_q4"], row["city"]))
    fig = style.amount_bars([row["city"] for row in ranked], [style.rupees(row["primary_after_fixed_q4"]) for row in ranked], horizontal=True)
    fig.update_xaxes(title_text="Contribution after fixed costs (INR)")
    city_title = "Every city lost money on night operations" if all(r["primary_after_fixed_q4"] < 0 for r in ranked) else "Night contribution by city"
    yield chart("city-contribution", "Executive overview", "observed", city_title,
                "Ranked by total night contribution. Each city keeps its eligible store-night overhead. Per-order ranking is a separate metric in Q7.",
                "P8 city economics", fig, static=True, left=125)
    losses = sorted((row for row in p8["city"] if row["primary_after_fixed_q4"] < 0),
                    key=lambda row: (row["primary_after_fixed_q4"], row["city"]))
    denominator = -sum(row["primary_after_fixed_q4"] for row in losses)
    shares = [-100 * row["primary_after_fixed_q4"] / denominator for row in losses]
    fig = go.Figure(go.Bar(x=shares, y=[row["city"] for row in losses], orientation="h", marker_color=style.BLUE,
                           text=[f"{x:.1f}%" for x in shares], textposition="outside", cliponaxis=False,
                           customdata=[style.inr(style.rupees(-row["primary_after_fixed_q4"])) for row in losses],
                           hovertemplate="%{y}: %{x:.2f}% · %{customdata} loss<extra></extra>"))
    fig.update_xaxes(title_text="Share of gross city night losses (%)", range=style.numeric_bar_range(shares), ticksuffix="%")
    fig.update_yaxes(autorange="reversed", showgrid=False)
    loss_title = (" and ".join(row["city"] for row in losses[:2]) + " concentrate the losses") if len(losses) >= 2 else "City night loss concentration"
    yield chart("city-loss-concentration", "Executive overview", "observed", loss_title,
                f"Denominator is {style.inr(style.rupees(denominator))} of gross losses across loss-making cities.",
                "P8 city economics", fig, left=125)


def operational(p8):
    weeks = sorted((row for row in p8["weekly"] if row["grain"] == "overall"), key=lambda row: row["week_start_ist"])
    days = [row["week_start_ist"] for row in weeks]
    week_labels = [style.date_label(d) for d in days]
    counts = [row["orders"] for row in weeks]
    fig = go.Figure(go.Bar(x=week_labels, y=counts, marker_color=style.BLUE, text=[f"{n:,}" for n in counts],
                           textposition="outside", hovertemplate="Week of %{x}: %{y:,} orders<extra></extra>"))
    fig.update_xaxes(title_text="Week starting Monday, IST", type="category", showgrid=False)
    fig.update_yaxes(title_text="Delivered night orders", range=style.numeric_bar_range(counts), separatethousands=True)
    orders_title = "Night orders eased after the first week" if counts[0] == max(counts) and counts[-1] < counts[0] else "Delivered night orders by week"
    yield chart("weekly-night-orders", "Operations", "observed", orders_title,
                "Each bar represents a complete Monday–Sunday week. Orders are delivered night placements across the network.",
                "P8 weekly profitability", fig)
    fig = style.amount_bars(week_labels, [style.rupees(row["primary_after_fixed_q4"]) for row in weeks])
    fig.update_xaxes(title_text="Week starting Monday, IST")
    fig.update_yaxes(title_text="Night contribution after fixed (INR)")
    weekly_title = "Night operations lost money in all eight weeks" if len(weeks) == 8 and all(row["primary_after_fixed_q4"] < 0 for row in weeks) else "Weekly night contribution after fixed costs"
    yield chart("weekly-night-contribution", "Operations", "observed", weekly_title,
                "Primary contribution sums each week’s eligible operating nights. The variation shown is historical and does not forecast future results.",
                "P8 weekly profitability", fig, left=96)
    hourly = sorted((row for row in p8["hourly"] if row["grain"] == "overall"), key=lambda row: row["ist_hour"])
    ticks = [f"{row['ist_hour']:02d}:00" for row in hourly]
    volumes = [row["orders"] for row in hourly]
    contribution = [style.rupees(row["primary_before_fixed_q4"]) for row in hourly]
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.15)
    fig.add_bar(x=ticks, y=volumes, marker_color=style.BLUE, text=[f"{n:,}" for n in volumes], textposition="outside",
                hovertemplate="%{x} IST: %{y:,} orders<extra></extra>", showlegend=False, row=1, col=1)
    fig.add_bar(x=ticks, y=contribution, marker_color=[style.signed_color(v) for v in contribution],
                text=[style.inr(v, compact=True) for v in contribution], textposition="outside", showlegend=False,
                customdata=[style.inr(v) for v in contribution], hovertemplate="%{x} IST: %{customdata} before fixed<extra></extra>",
                row=2, col=1)
    fig.update_yaxes(title_text="Night orders", range=style.numeric_bar_range(volumes), row=1, col=1)
    fig.update_yaxes(title_text="Contribution before fixed (INR)", **style.currency_ticks(contribution, start_at_zero=True), row=2, col=1)
    fig.update_xaxes(title_text="IST placement hour", showgrid=False, row=2, col=1)
    yield chart("hourly-night-economics", "Operations", "observed", "Midnight carries the largest night volume",
                "Separate aligned panels show delivered orders and variable contribution. Fixed overhead is recorded at the store-night grain and remains unallocated by hour.",
                "P8 hourly economics", fig, height=680, left=115)
    stores = sorted((row for row in p8["store"] if row["day_group"] == "all"), key=lambda row: row["total_contribution_rank"])
    ids = [row["store_id"] for row in stores]
    fig = style.amount_bars(ids, [style.rupees(row["primary_after_fixed_q4"]) for row in stores], horizontal=True)
    fig.update_xaxes(title_text="Contribution after fixed costs (INR)")
    positive = sum(row["primary_after_fixed_q4"] > 0 for row in stores)
    yield chart("store-profitability", "Operations", "observed", f"{positive} of {len(stores)} stores finished the period profitable",
                "Ranked by total contribution over each store’s eligible nights. All store-night charges remain attached to their originating stores.",
                "P8 store economics, all days", fig, height=770, left=100)
    lookup = {(row["key"], row["week_start_ist"]): style.rupees(row["primary_after_fixed_q4"])
              for row in p8["weekly"] if row["grain"] == "store"}
    cells = [[lookup[(store, week)] for week in days] for store in ids]
    limit = max(abs(v) for row in cells for v in row)
    fig = go.Figure(go.Heatmap(x=week_labels, y=ids, z=cells, zmin=-limit, zmax=limit,
                               xgap=2, ygap=2, colorscale=style.DIVERGING,
                               customdata=[[style.inr(v) for v in row] for row in cells],
                               colorbar={"title": "INR", "tickvals": [-limit, 0, limit],
                                         "ticktext": [style.inr(-limit, compact=True), "₹0", style.inr(limit, compact=True)]},
                               hovertemplate="%{y}, week of %{x}<br>%{customdata} after fixed<extra></extra>"))
    fig.update_xaxes(title_text="Week starting Monday, IST", type="category", showgrid=False)
    fig.update_yaxes(autorange="reversed", showgrid=False)
    yield chart("store-week-heatmap", "Operations", "observed", "Store profitability across eight weeks",
                "Each tile is primary contribution after fixed costs for one store-week. The color scale is symmetric around zero. Hover for exact amounts.",
                "P8 store-week profitability", fig, height=740, left=100, right=120)
    overall = p8["overall"]
    counts = [overall[key] for key in ("profitable_store_nights", "break_even_store_nights", "loss_store_nights")]
    fig = go.Figure(go.Bar(x=["Profitable", "Break-even", "Loss-making"], y=counts,
                           marker_color=[style.GAIN, style.ZERO, style.LOSS], text=[f"{n:,}" for n in counts], textposition="outside",
                           customdata=[f"{n / overall['store_nights']:.1%}" for n in counts],
                           hovertemplate="%{x}: %{y:,} nights (%{customdata})<extra></extra>"))
    fig.update_yaxes(title_text="Eligible store-nights", range=style.numeric_bar_range(counts))
    fig.update_xaxes(showgrid=False)
    yield chart("store-night-outcomes", "Operations", "observed", "Most eligible store-nights were loss-making",
                f"Denominator is all {overall['store_nights']:,} eligible store-nights. Classify by the sign of primary contribution after fixed costs.",
                "P8 store-night ledger", fig)


def experimental(p6):
    p = p6["primary"]
    means = [p["treatment_mean"], p["control_mean"]]
    details = [[p6["integrity"]["arms"][arm]["night_orders"], p6["integrity"]["arms"][arm]["assigned_users"]]
               for arm in ("free_delivery", "control")]
    fig = go.Figure(go.Bar(x=["Free delivery", "Control"], y=means, marker_color=[style.BLUE, style.LIGHT_BLUE],
                           text=[f"{value:.4f}" for value in means], textposition="outside", customdata=details,
                           hovertemplate="%{x}: %{y:.6f} orders/user<br>%{customdata[0]:,} orders / %{customdata[1]:,} users<extra></extra>"))
    fig.update_yaxes(title_text="Delivered night orders / assigned user", range=style.numeric_bar_range(means))
    fig.update_xaxes(showgrid=False)
    yield chart("assigned-night-order-rates", "Experiment", "experiment", "Free delivery raised night orders per assigned user",
                "Arm rates use all 42,000 assignments, including users with zero orders. Recorded fees describe observed delivery records.",
                "P6 primary experiment, reconciled to Q12", fig)
    bootstrap = p["bootstrap"]["absolute_ci_95"]
    intervals = [(p["ci_lower"], p["ci_upper"]), tuple(bootstrap)]
    point = p["effect"]
    fig = go.Figure(go.Scatter(x=[point, point], y=["Welch 95% CI", "User bootstrap 95% CI"], mode="markers+text",
                               marker={"size": 11, "color": [style.BLUE, style.ZERO]},
                               text=[f"{point:+.5f}", ""], textposition="bottom center", cliponaxis=False,
                               error_x={"type": "data", "symmetric": False, "array": [hi-point for _, hi in intervals],
                                        "arrayminus": [point-lo for lo, _ in intervals], "color": style.BLUE, "width": 5},
                               customdata=intervals,
                               hovertemplate="%{y}<br>Difference: %{x:.5f}<br>95% CI [%{customdata[0]:.5f}, %{customdata[1]:.5f}]<extra></extra>"))
    fig.update_xaxes(title_text="Treatment minus control (night orders / assigned user)",
                     range=[-.011, max(hi for _, hi in intervals) * 1.20], zeroline=True)
    fig.update_yaxes(autorange="reversed", showgrid=False)
    yield chart("primary-treatment-effect", "Experiment", "experiment", "Night-order lift persists across both interval methods",
                f"Welch p = {p['p_value']:.2g}. Both intervals center the graphic on the same observed effect. Bootstrap uses {p['bootstrap']['replicates']:,} assigned-user resamples. Exposure data are unavailable.",
                "P6 primary estimate and bootstrap", fig, static=True, height=460, left=205)
    groups = [
        ("Night behaviour (percentage points)", 100, [("night_conversion", "Any night order"), ("night_repeat_probability", "At least two night orders")]),
        ("Volume (orders / assigned user)", 1, [("day_orders", "Day orders"), ("total_orders", "Total orders")]),
        ("Economics (INR / assigned user)", 1, [("delivery_fees", "Delivery fees"), ("primary_net_revenue", "Net revenue"),
                                                ("variable_costs", "Variable costs"), ("primary_contribution", "Contribution before fixed")]),
    ]
    fig = make_subplots(rows=3, cols=1, vertical_spacing=.17, subplot_titles=[group[0] for group in groups])
    for row, (unit, multiplier, endpoints) in enumerate(groups, 1):
        results = [p6["secondary"][key] for key, _ in endpoints]
        values = [r["effect"] * multiplier for r in results]
        fig.add_scatter(x=values, y=[label for _, label in endpoints], mode="markers",
                        marker={"size": 10, "color": style.BLUE,
                                "symbol": ["circle" if r["holm_p_value"] < .05 else "circle-open" for r in results],
                                "line": {"width": 2}},
                        error_x={"type": "data", "symmetric": False, "array": [(r["ci_upper"] - r["effect"]) * multiplier for r in results],
                                 "arrayminus": [(r["effect"] - r["ci_lower"]) * multiplier for r in results], "color": style.BLUE},
                        customdata=[[r["ci_lower"] * multiplier, r["ci_upper"] * multiplier, r["holm_p_value"]] for r in results],
                        hovertemplate="%{y}: %{x:.3f}<br>Pointwise 95% CI [%{customdata[0]:.3f}, %{customdata[1]:.3f}]"
                                      "<br>Holm p = %{customdata[2]:.3g}<extra></extra>", showlegend=False, row=row, col=1)
        low = min(0, *(r["ci_lower"] * multiplier for r in results))
        high = max(0, *(r["ci_upper"] * multiplier for r in results))
        margin = (high - low) * .12
        fig.update_xaxes(title_text=unit.split(" (")[-1].rstrip(")"), range=[low-margin, high+margin], zeroline=True, row=row, col=1)
        fig.update_yaxes(autorange="reversed", showgrid=False, row=row, col=1)
    yield chart("secondary-treatment-effects", "Experiment", "experiment", "Repeat and total orders rose while margin remained inconclusive",
                "Pointwise 95% CIs. Filled markers pass the 5% Holm threshold across P6 secondary outcomes. Contribution uses pre-fixed-cost economics and has Holm p = 0.110.",
                "P6 selected secondary endpoints", fig, height=765, left=215)
    economics = {row["metric"]: row["scaled_effect"] for row in p6["economics"] if row["kind"] == "incremental"}
    values = [economics["primary_net_revenue"] - economics["delivery_fees"], economics["delivery_fees"],
              economics["primary_net_revenue"], -economics["variable_costs"], economics["primary_contribution"]]
    yield chart("incremental-economics", "Experiment", "experiment", "Fee losses and fulfillment costs offset incremental merchandise revenue",
                "Treatment-minus-control per-user effects scaled to treatment assignments. The primary contribution estimate is inconclusive after Holm adjustment (p = 0.110). Shared fixed costs stay outside both arms.",
                "P6 incremental economics", style.waterfall(["Goods<br>revenue", "Delivery<br>fees", "Net<br>revenue",
                                                            "Variable<br>costs", "Contribution<br>before fixed"], values, {2, 4}),
                height=550, left=100)


def customers(p7, *, include_km=True):
    behaviour = p7["behaviour"]
    frequencies = behaviour["night_orders_per_customer"]
    counts = [row["customers"] for row in frequencies]
    fig = go.Figure(go.Bar(x=[row["night_orders"] for row in frequencies], y=counts, marker_color=style.BLUE,
                           text=[f"{n:,}" if n >= 100 else "" for n in counts], textposition="outside",
                           hovertemplate="%{x} orders: %{y:,} buyers<extra></extra>"))
    fig.update_xaxes(title_text="Delivered night orders per observed night buyer", dtick=1, showgrid=False)
    if not include_km:
        fig.update_xaxes(type="category")
    fig.update_yaxes(title_text="Night buyers", range=style.numeric_bar_range(counts))
    yield chart("night-order-frequency", "Customer behaviour", "observed", "Most night buyers placed two or more orders",
                f"Population is the {behaviour['unique_night_customers']:,} customers with at least one night order. Frequencies include the full observed study window.",
                "P7 customer frequency and exact Q8", fig)
    retention = p7["retention"]
    cohort_rows = [row for row in retention["cohorts"] if row["arm"] == "all" and row["metric"] == "calendar_week_retention"]
    starts = sorted({row["cohort_week_start_ist"] for row in cohort_rows})
    weeks = sorted({row["week_offset"] for row in cohort_rows})
    indexed = {(row["cohort_week_start_ist"], row["week_offset"]): row for row in cohort_rows}
    cohorts = [style.date_label(day) for day in starts]
    x = [f"W{week}" for week in weeks]
    matrix = [[indexed[(day, week)]["rate"] for week in weeks] for day in starts]
    detail = [[[indexed[(day, week)]["retained_customers"], indexed[(day, week)]["eligible_customers"]]
               for week in weeks] for day in starts]
    fig = go.Figure()
    fig.add_heatmap(x=x, y=cohorts, z=[[0 if v is None else None for v in row] for row in matrix],
                    colorscale=[[0, style.MISSING], [1, style.MISSING]], showscale=False, xgap=3, ygap=3,
                    hoverongaps=False, hovertemplate="%{y}, %{x}: follow-up outside observation window<extra></extra>")
    fig.add_heatmap(x=x, y=cohorts, z=matrix, zmin=0, zmax=1, colorscale=style.COHORT_SCALE, xgap=3, ygap=3,
                    colorbar={"tickformat": ".0%", "title": "Retained"}, customdata=detail,
                    hoverongaps=False, hovertemplate="%{y}, %{x}: %{z:.1%} retained<br>%{customdata[0]:,} / %{customdata[1]:,} buyers<extra></extra>")
    fig.add_scatter(x=[label for _ in cohorts for label in x], y=[label for label in cohorts for _ in x],
                    text=["—" if v is None else f"{v:.1%}" for row in matrix for v in row],
                    mode="text", textfont={"size": 13, "color": style.INK}, hoverinfo="skip", showlegend=False)
    fig.update_xaxes(title_text="Calendar weeks after first night-order week", type="category", showgrid=False)
    fig.update_yaxes(title_text="First night-order cohort · week start IST", autorange="reversed", showgrid=False)
    yield chart("cohort-retention-heatmap", "Customer behaviour", "observed", "Night retention by first-order cohort",
                "Cells divide active night buyers by the original cohort size. Grey dashes mark unavailable follow-up. Observed 0% cells remain numeric. Buyer cohorts are descriptive.",
                "P7 calendar cohort retention", fig, static=True, height=640, left=131, right=125)
    horizon = sorted(retention["fixed_horizons"].items(), key=lambda item: int(item[0]))
    fig = go.Figure(go.Bar(x=[f"{key} days" for key, _ in horizon], y=[row["rate"] for _, row in horizon],
                           marker_color=style.BLUE, text=[f"{row['rate']:.2%}" for _, row in horizon], textposition="outside",
                           customdata=[[row["retained_customers"], row["eligible_customers"]] for _, row in horizon],
                           hovertemplate="%{x}: %{y:.2%}<br>%{customdata[0]:,} repeats / %{customdata[1]:,} mature buyers<extra></extra>"))
    fig.update_xaxes(title_text="Elapsed time after first night order", showgrid=False)
    fig.update_yaxes(title_text="Observed repeat among mature buyers", range=[0, 1], tickformat=".0%")
    yield chart("fixed-horizon-repeat", "Customer behaviour", "observed", "About four in five mature buyers repeated by day 28",
                "Each horizon includes only buyers with complete follow-up before study end. Denominators differ across horizons. Rates are descriptive.",
                "P7 complete-window repeat", fig)
    if not include_km:
        return
    km = retention["kaplan_meier"]
    steps = [row for row in sorted(km["curve"], key=lambda row: row["elapsed_seconds"]) if row["elapsed_seconds"] <= 28 * 86400]
    # Keep the reported step levels. A final display endpoint carries the last
    # step forward to day 28 only when the canonical horizon is supported.
    if steps and steps[-1]["elapsed_seconds"] < 28 * 86400 and km["horizons"].get("28"):
        steps.append({**steps[-1], "elapsed_seconds": 28 * 86400, "at_risk":
                      steps[-1]["at_risk"] - steps[-1]["second_orders"] - steps[-1]["censored"]})
    days = [row["elapsed_seconds"] / 86400 for row in steps]
    fig = go.Figure()
    fig.add_scatter(x=days, y=[row["ci_lower"] for row in steps], line={"width": 0, "shape": "hv"},
                    hoverinfo="skip", showlegend=False)
    fig.add_scatter(x=days, y=[row["ci_upper"] for row in steps], line={"width": 0, "shape": "hv"}, fill="tonexty",
                    fillcolor="rgba(40,86,129,0.17)", name="Pointwise 95% CI", hoverinfo="skip")
    fig.add_scatter(x=days, y=[row["cumulative_repeat"] for row in steps],
                    line={"color": style.BLUE, "width": 3, "shape": "hv"}, mode="lines", name="Cumulative repeat",
                    customdata=[row["at_risk"] for row in steps],
                    hovertemplate="Day %{x:.2f}<br>%{y:.2%} cumulative repeat<br>%{customdata:,} at risk at step<extra></extra>")
    if km["median_elapsed_seconds"] is not None and km["median_elapsed_seconds"] <= 28 * 86400:
        fig.add_vline(x=km["median_elapsed_seconds"] / 86400, line_color=style.ZERO, line_dash="dot")
    fig.update_xaxes(title_text="Days since first observed night order", range=[0, 28], dtick=7)
    fig.update_yaxes(title_text="Estimated cumulative repeat", tickformat=".0%", range=[0, 1])
    yield chart("time-to-second-order", "Customer behaviour", "observed", "Censoring-aware time to a second night order",
                f"Kaplan–Meier through day 28 using {km['right_censored']:,} right-censored buyers over the full study. Shading is a pointwise Greenwood 95% CI. Calendar effects can change risk by cohort.",
                "P7 Kaplan–Meier curve", fig, left=100)


def select(rows, *, scenario, **extra):
    matches = [row for row in rows if row["scenario"] == scenario and all(row.get(key) == value for key, value in extra.items())]
    if len(matches) != 1:
        raise ValueError(f"Expected one validated scenario row: {scenario}, {extra}")
    return matches[0]


def decisions(p8, scenarios):
    break_even = [row for row in p8["break_even"] if row["refund_treatment"] == "primary" and row["grain"] in ("overall", "city")]
    cities = sorted((row for row in break_even if row["grain"] == "city"), key=lambda row: float(row["volume_growth_pct"]))
    growth = [float(row["volume_growth_pct"]) for row in cities]
    fig = go.Figure(go.Bar(x=growth, y=[row["key"] for row in cities], orientation="h", marker_color=style.BLUE,
                           text=[f"+{v:.1f}%" for v in growth], textposition="outside", cliponaxis=False,
                           customdata=[row["additional_orders"] for row in cities],
                           hovertemplate="%{y}: +%{x:.2f}%<br>%{customdata:,} additional orders<extra></extra>"))
    fig.update_xaxes(title_text="Additional order volume required (%)", ticksuffix="%", range=style.numeric_bar_range(growth))
    fig.update_yaxes(autorange="reversed", showgrid=False)
    yield chart("city-break-even-growth", "Decision intelligence", "scenario", "Break-even volume gap differs sharply by city",
                "Standalone volume requirements use primary contribution at observed unit economics. Fixed overhead and order mix are held constant. Aggregate thresholds are rounded up to whole orders.",
                "P8 primary city break-even", fig, static=True, left=135)
    ordered = [next(row for row in break_even if row["grain"] == "overall"), *cities]
    markets = ["Network" if row["grain"] == "overall" else row["key"] for row in ordered]
    values = [[float(row[key]) for row in ordered] for key in ("observed_orders_per_store_night", "required_orders_per_store_night")]
    fig = go.Figure()
    for label, values_for_bar, tint in zip(("Observed demand", "Break-even threshold"), values, (style.BLUE, style.LIGHT_BLUE)):
        fig.add_bar(x=markets, y=values_for_bar, name=label, marker_color=tint, text=[f"{v:.1f}" for v in values_for_bar],
                    textposition="outside", hovertemplate="%{x}: %{y:.2f} orders/store-night<extra>%{fullData.name}</extra>")
    fig.update_layout(barmode="group")
    fig.update_yaxes(title_text="Orders / eligible store-night", range=style.numeric_bar_range([*values[0], *values[1]]))
    fig.update_xaxes(type="category", showgrid=False)
    yield chart("break-even-demand", "Decision intelligence", "scenario", "Observed demand versus break-even demand",
                "Blue bars are observed. Lighter bars are the modeled continuous order thresholds at observed primary unit contribution and fixed cost. No forecast is implied.",
                "P8 primary break-even and observed demand", fig, height=555, left=90)
    selected = (
        ("current", "Observed baseline"), ("B_volume_0.3", "+30% volume"), ("C_aov_0.2", "+20% AOV"),
        ("D_fixed_0.4", "−40% fixed cost"), ("E_rider_0.15", "−15% rider cost"), ("fee_20_anchor", "+₹20 fee, central response"),
        ("efficiency_bundle_anchor", "Efficiency bundle, central response"),
    )
    primary = {"refund_treatment": "primary", "demand_shock": "0", "variable_cost_shock": "0"}
    data = [select(scenarios, scenario=key, **primary) for key, _ in selected]
    data.append(select(scenarios, scenario="retain_offer_previously_frequent_only", refund_treatment="primary",
                       target_response_multiplier="1"))
    fig = style.amount_bars([label for _, label in selected] + ["Targeted offer, central transfer"],
                            [style.rupees(row["channel_contribution_q4"]) for row in data], horizontal=True)
    fig.update_traces(marker_pattern_shape=["/"] + [""] * (len(data) - 1))
    fig.update_xaxes(title_text="Eight-week night contribution after fixed (INR)")
    yield chart("scenario-profitability", "Decision intelligence", "scenario", "Cost and basket changes matter more than a fee alone",
                "The baseline bar is observed. All other bars replay P8 assumptions on the same eight weeks with the primary refund treatment. Pricing includes modeled demand loss.",
                "P8 selected scenario outputs", fig, static=True, height=570, left=273)
    rows = [row for row in scenarios if row["scenario"] == "efficiency_bundle_anchor"]
    demands = sorted({float(row["demand_shock"]) for row in rows})
    costs = sorted({float(row["variable_cost_shock"]) for row in rows})
    variants = ("primary", "platform_funded_refund")
    results = {(row["refund_treatment"], float(row["variable_cost_shock"]), float(row["demand_shock"])):
               style.rupees(row["channel_contribution_q4"]) for row in rows}
    limit = max(abs(v) for key, v in results.items() if key[0] in variants)
    fig = make_subplots(rows=1, cols=2, subplot_titles=("Primary refund treatment", "Platform funds the whole refund"),
                        horizontal_spacing=.17)
    for i, variant in enumerate(variants, 1):
        cells = [[results[(variant, cost, demand)] for demand in demands] for cost in costs]
        labels_x = [f"{value:+.0%}" for value in demands]
        labels_y = [f"{value:+.0%}" for value in costs]
        fig.add_heatmap(x=labels_x, y=labels_y, z=cells, coloraxis="coloraxis",
                        xgap=3, ygap=3, text=[[style.inr(v, compact=True) for v in row] for row in cells], texttemplate="%{text}",
                        textfont={"size": 12, "color": style.INK}, customdata=[[style.inr(v) for v in row] for row in cells],
                        hovertemplate="Demand %{x}, variable cost %{y}<br>%{customdata} after fixed<extra></extra>",
                        row=1, col=i)
        fig.update_xaxes(title_text="Demand shock", type="category", row=1, col=i)
        fig.update_yaxes(title_text="Variable-cost shock", type="category", row=1, col=i)
    fig.update_layout(coloraxis={"colorscale": [[0, "#eaa8ac"], [.5, "#f7f8fa"], [1, "#9fceb7"]],
                                 "cmin": -limit, "cmax": limit,
                                 "colorbar": {"title": "INR", "tickvals": [-limit, 0, limit],
                                              "ticktext": [style.inr(-limit, compact=True), "₹0", style.inr(limit, compact=True)]}})
    yield chart("combined-scenario-sensitivity", "Decision intelligence", "scenario", "Efficiency bundle under demand and cost stresses",
                "Each cell replays the central fee response and a configured shock under one refund treatment. Cells are conditional scenario values, with no confidence interval.",
                "P8 efficiency bundle sensitivity grid", fig, height=590, left=84, right=115)
    groups = {
        "stronger_cities": "Retain stronger cities",
        "stronger_stores": "Retain stronger stores",
        "reduce_operating_nights": "Reduce operating nights",
        "suspend_all": "Suspend night service",
    }
    fig = go.Figure()
    values_by_policy = {}
    for key in groups:
        sampled = sorted((row for row in scenarios if row["scenario"] == key and row["scope"] == "holdout_weeks_5_8"
                          and row["recapture_case"] == "none" and all(row[field] == value for field, value in primary.items())),
                         key=lambda row: float(row["avoidability"]))
        values_by_policy[key] = [(100 * float(row["avoidability"]), style.rupees(row["delta_vs_matched_baseline_q4"])) for row in sampled]
    coincides = values_by_policy["stronger_cities"] == values_by_policy["stronger_stores"]
    for index, (key, name) in enumerate(groups.items()):
        if coincides and key == "stronger_stores":
            continue
        x, y = zip(*values_by_policy[key])
        fig.add_scatter(x=list(x), y=list(y), name="Retain stronger cities / stores" if coincides and key == "stronger_cities" else name,
                        mode="lines+markers",
                        line={"color": [style.BLUE, "#6e628b", "#58677e", "#827146"][index], "width": 2,
                              "dash": ["solid", "dot", "dash", "dashdot"][index]},
                        marker={"size": 8, "symbol": ["circle", "x", "diamond", "square"][index]},
                        customdata=[style.inr(v) for v in y],
                        hovertemplate="%{x:.0f}% avoidable<br>%{customdata} vs retain-all<extra>%{fullData.name}</extra>")
    fig.update_xaxes(title_text="Closed-night fixed cost avoidable (%)", ticksuffix="%", range=[-4, 104])
    fig.update_yaxes(title_text="Channel contribution change (INR)", **style.currency_ticks(
        [v for points in values_by_policy.values() for _, v in points]))
    yield chart("fixed-cost-avoidability", "Decision intelligence", "scenario", "Selective operations depend on avoidable costs",
                "Weeks 1–4 selected the footprint. Replay covers weeks 5–8 against retain-all with zero recapture and zero cost or demand shocks. The retain-all delta is zero.",
                "P8 selective-operating holdout scenarios", fig, height=575, left=108, period="26 Oct–22 Nov 2026 · IST holdout")
    city = sorted((row for row in p8["decisions"] if row["grain"] == "city"), key=lambda row: row["key"])
    x = [[row[key] for row in city] for key in ("key", "train_action", "holdout_same_rule_action")]
    x += [[style.inr(style.rupees(row[key]), compact=True) for row in city] for key in ("train_contribution_q4", "holdout_contribution_q4")]
    fig = table(["City", "Training classification", "Holdout cross-check", "Training contribution", "Holdout contribution"],
                x, widths=[.85, 1.65, 1.65, 1.1, 1.1],
                colors=[[style.INK] * len(city)] * 3 + [[style.signed_color(row[key]) for row in city]
                                                           for key in ("train_contribution_q4", "holdout_contribution_q4")],
                row_height=46)
    yield chart("city-decision-matrix", "Decision intelligence", "scenario", "City decisions with a separate holdout check",
                "Training rules assign the proposed city action. The holdout column applies the same rule to later observed economics. Labels are pilot screens rather than closure forecasts.",
                "P8 decision matrix", fig, height=500, left=35)


def build_all(p3, p4, p6, p7, p8, scenarios):
    """Create the reusable set without reading files or constructing a dashboard."""
    return [*executive(p3, p4, p8), *operational(p8), *experimental(p6), *customers(p7), *decisions(p8, scenarios)]
