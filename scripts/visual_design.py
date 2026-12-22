"""Shared design tokens and Plotly primitives for the local business charts."""

from dataclasses import dataclass
from math import log10, ceil
from textwrap import wrap

import plotly.graph_objects as go


INK = "#16263c"
MUTED = "#4b5b70"
BLUE = "#285681"
LIGHT_BLUE = "#8aabc8"
GRID = "#dbe3eb"
ZERO = "#738196"
LOSS = "#a52c39"
GAIN = "#176848"
PAPER = "#ffffff"
MISSING = "#e8edf2"
FONT = "Segoe UI, Arial, sans-serif"
PERIOD = "28 Sep–22 Nov 2026 · IST"
KINDS = {"observed": "Observed", "experiment": "Assignment-based estimate", "scenario": "Hypothetical scenario"}
DIVERGING = [[0, "#af3947"], [.5, "#f7f8fa"], [1, "#39785f"]]
COHORT_SCALE = [[0, "#f0f6fb"], [1, "#a4c4e1"]]


@dataclass(frozen=True)
class Chart:
    slug: str
    category: str
    kind: str
    title: str
    note: str
    source: str
    figure: go.Figure
    static: bool = False


def signed_color(value):
    return LOSS if value < 0 else GAIN if value > 0 else ZERO


def indian_digits(number):
    whole, dot, fraction = str(number).partition(".")
    groups = [whole[-3:]]
    whole = whole[:-3]
    while whole:
        groups.insert(0, whole[-2:])
        whole = whole[:-2]
    return ",".join(groups) + (dot + fraction if dot else "")


def inr(value, *, compact=False):
    value = float(value)
    magnitude = abs(value)
    prefix = "−₹" if value < 0 else "₹"
    if compact and magnitude >= 10_000_000:
        return f"{prefix}{magnitude / 10_000_000:.2f} Cr"
    if compact and magnitude >= 100_000:
        return f"{prefix}{magnitude / 100_000:.2f} L"
    if compact and magnitude >= 1_000:
        return f"{prefix}{magnitude / 1_000:.2f}k"
    return prefix + indian_digits(f"{magnitude:.2f}")


def rupees(q4):
    return float(q4) / 10000


def currency_ticks(values, *, start_at_zero=False):
    low, high = min(0, min(values)), max(0, max(values))
    span = high - low or 1
    power = 10 ** int(log10(span / 5) // 1)
    step = next((base * power for base in (1, 2, 2.5, 5, 10) if base * power >= span / 5))
    ticks = [i * step for i in range(int(low // step), ceil(high / step) + 1)]
    return {"tickmode": "array", "tickvals": ticks, "ticktext": [inr(x, compact=True) for x in ticks],
            "range": [0 if start_at_zero else min(0, low - span * .14) if low < 0 else 0,
                      max(0, high + span * .17) if high > 0 else span * .10],
            "zeroline": True, "zerolinecolor": ZERO, "zerolinewidth": 1.2}


def numeric_bar_range(values):
    return [0, max(values, default=0) * 1.18 or 1]


def finish(figure, *, title, kind, note, height=510, left=75, right=45, period=PERIOD):
    """Apply presentation only. The builders control the scales and geometry."""
    wrapped = "<br>".join(wrap(note, 104))
    figure.update_layout(
        template="none", paper_bgcolor=PAPER, plot_bgcolor=PAPER, height=height, autosize=True,
        font={"family": FONT, "size": 14, "color": INK}, colorway=[BLUE, LIGHT_BLUE, ZERO],
        margin={"t": 100, "r": right, "b": 122, "l": left},
        title={"text": f"{title}<br><sup>{KINDS[kind]} · {period}</sup>", "x": .018, "xanchor": "left",
               "y": .965, "yanchor": "top", "font": {"size": 25, "color": INK}},
        legend={"orientation": "h", "x": 0, "y": 1.05, "font": {"size": 12}},
        hoverlabel={"bgcolor": PAPER, "bordercolor": GRID, "font": {"family": FONT, "color": INK, "size": 13}},
        meta={"evidence": kind, "period": period, "limitation": note},
    )
    figure.add_annotation(x=0, y=0, yshift=-69, xref="paper", yref="paper",
                          text=wrapped, xanchor="left", yanchor="top", align="left", showarrow=False,
                          font={"size": 12, "color": MUTED}, name="method-note")
    figure.update_xaxes(gridcolor=GRID, linecolor=GRID, tickfont={"size": 12}, automargin=True,
                        zerolinecolor=ZERO, zerolinewidth=1.2, fixedrange=True)
    figure.update_yaxes(gridcolor=GRID, linecolor=GRID, tickfont={"size": 12}, automargin=True,
                        zerolinecolor=ZERO, zerolinewidth=1.2, fixedrange=True)
    return figure


def waterfall(labels, values, total_indices):
    """Use signed floating bars with explicit bases and audited subtotal amounts."""
    levels = []
    starts = []
    end_levels = []
    running = 0.0
    for index, value in enumerate(values):
        if index in total_indices:
            starts.append(0)
            running = value
        else:
            starts.append(running)
            running += value
        end_levels.append(running)
        levels.append(value)
    fig = go.Figure(go.Bar(x=list(range(len(values))), y=levels, base=starts, width=.62,
                           marker_color=[signed_color(v) for v in values],
                           text=[inr(v, compact=True) for v in values], textposition="outside",
                           textfont={"size": 12, "color": INK}, cliponaxis=False,
                           customdata=[[label.replace("<br>", " "), inr(v)] for label, v in zip(labels, values)],
                           hovertemplate="%{customdata[0]}: %{customdata[1]}<extra></extra>", showlegend=False))
    x, y = [], []
    for i, level in enumerate(end_levels[:-1]):
        x += [i + .31, i + .69, None]
        y += [level, level, None]
    fig.add_scatter(x=x, y=y, mode="lines", line={"color": ZERO, "width": 1, "dash": "dot"},
                    hoverinfo="skip", showlegend=False)
    fig.update_xaxes(tickmode="array", tickvals=list(range(len(labels))), ticktext=labels,
                     range=[-.68, len(labels) - .32], showgrid=False, zeroline=False)
    fig.update_yaxes(title_text="Contribution bridge (INR)", **currency_ticks([*starts, *end_levels]))
    return fig


def amount_bars(labels, values, *, horizontal=False):
    trace = {
        "marker_color": [signed_color(v) for v in values],
        "text": [inr(v, compact=True) for v in values],
        "textposition": "outside", "cliponaxis": False, "textfont": {"size": 12, "color": INK},
        "customdata": [inr(v) for v in values], "showlegend": False,
    }
    if horizontal:
        fig = go.Figure(go.Bar(x=values, y=labels, orientation="h", hovertemplate="%{y}: %{customdata}<extra></extra>", **trace))
        fig.update_xaxes(**currency_ticks(values))
        fig.update_yaxes(autorange="reversed", showgrid=False)
    else:
        fig = go.Figure(go.Bar(x=labels, y=values, hovertemplate="%{x}: %{customdata}<extra></extra>", **trace))
        fig.update_yaxes(**currency_ticks(values))
        fig.update_xaxes(type="category", showgrid=False)
    return fig


def date_label(iso):
    # All chart inputs use canonical ISO dates.
    from datetime import date
    day = date.fromisoformat(iso)
    return f"{day.day:02d} {day:%b}"
