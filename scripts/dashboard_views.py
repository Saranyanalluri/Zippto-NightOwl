"""P10 presentations for a filtered operations population and scenario results."""

import pandas as pd
import plotly.graph_objects as go

from . import visual_design as style


def operations_week(frame, basis, period):
    labels = [style.date_label(day) for day in frame.week_start_ist]
    amounts = frame.contribution_q4 / 10000
    return style.finish(
        style.amount_bars(labels, list(amounts)).update_yaxes(title_text="Contribution (INR)"),
        title=f"Weekly contribution {basis}", kind="observed", period=period,
        note="Weeks start on Monday. Partial weeks reflect only selected dates. Bars use the contribution basis shown above.",
        height=460, left=100,
    )


def operations_heatmap(frame, basis, period, *, location="store_id"):
    pivot = frame.pivot(index=location, columns="week_start_ist", values="contribution_q4").sort_index()
    pivot = pivot.reindex(sorted(pivot.columns), axis=1) / 10000
    cells = [[None if pd.isna(v) else float(v) for v in row] for row in pivot.to_numpy()]
    limit = max((abs(v) for row in cells for v in row if v is not None), default=0) or 1
    fig = go.Figure(go.Heatmap(
        x=[style.date_label(day) for day in pivot.columns], y=pivot.index.tolist(), z=cells,
        zmin=-limit, zmax=limit, colorscale=style.DIVERGING, hoverongaps=False, xgap=2, ygap=2,
        colorbar={"title": "INR", "tickvals": [-limit, 0, limit],
                  "ticktext": [style.inr(-limit, compact=True), "₹0", style.inr(limit, compact=True)]},
        customdata=[[style.inr(v) if v is not None else "" for v in row] for row in cells],
        hovertemplate="%{y} · week of %{x}<br>%{customdata}<extra></extra>",
    ))
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(title_text="Week starting Monday, IST")
    label = "City" if location == "city" else "Store"
    return style.finish(fig, title=f"{label}-by-week contribution {basis}", kind="observed", period=period,
                        note="Empty tiles have no selected activity or charge. Eligible store-nights with fixed charges remain in the view.",
                        height=max(430, len(pivot) * 24 + 250), left=105, right=100)


def scenario_comparison(baseline, scenario):
    fig = style.amount_bars(["Observed baseline", "Hypothetical scenario"], [baseline / 10000, float(scenario) / 10000])
    fig.update_traces(marker_pattern_shape=["/", ""])
    fig.update_yaxes(title_text="Night contribution after fixed (INR)")
    return style.finish(fig, title="Night contribution after fixed costs", kind="scenario",
                        note="Eight-week replay. Scenario assumptions change the observed economics mechanically. This is a sensitivity case rather than a demand forecast.",
                        height=480, left=100)
