"""Visual system: colour tokens, CSS and the Plotly template.

Colours follow a validated data-viz palette: one sequential blue for magnitude,
a fixed categorical order for identity, and reserved status colours for severity
(always paired with a text label, never colour alone).
"""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

BLUE = "#1b64be"
BLUE_LIGHT = "#84b9f3"
CATEGORICAL = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SEVERITY = {"Critical": "#dc3c3d", "High": "#f18a59", "Medium": "#fbb315", "Low": "#9c9c9c"}
BAND = {
    "Excellent": "#0aac23",
    "Good": "#257de0",
    "Fair": "#f18a59",
    "Poor": "#dc3c3d",
    "Not assessed": "#9c9c9c",
}
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e6e6e6"

pio.templates["datapulse"] = go.layout.Template(
    layout=dict(
        font=dict(family="Inter, Segoe UI, Roboto, Noto Sans Arabic, Arial, sans-serif", color=TEXT, size=13),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        colorway=CATEGORICAL,
        margin=dict(l=10, r=10, t=36, b=10),
        xaxis=dict(gridcolor=GRID, zeroline=False, linecolor=GRID, tickfont=dict(color=TEXT_2)),
        yaxis=dict(gridcolor=GRID, zeroline=False, linecolor=GRID, tickfont=dict(color=TEXT_2)),
        hoverlabel=dict(bgcolor="white", bordercolor=GRID, font=dict(color=TEXT)),
        title=dict(font=dict(size=14, color=TEXT), x=0, xanchor="left"),
        legend=dict(orientation="h", y=-0.15, font=dict(color=TEXT_2)),
    )
)
pio.templates.default = "datapulse"

CSS = """
<style>
:root { --dp-blue:#1b64be; --dp-ink:#191919; --dp-ink2:#666; --dp-line:#e3e8ef; }
.block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1400px; }
h1, h2, h3 { letter-spacing: -0.01em; }
h1 { font-weight: 700 !important; }
.dp-header { display:flex; align-items:flex-end; justify-content:space-between; margin-bottom: .6rem; }
.dp-eyebrow { color: var(--dp-blue); font-weight: 600; font-size: .78rem; text-transform: uppercase; letter-spacing: .08em; }
.dp-title { font-size: 1.75rem; font-weight: 700; color: var(--dp-ink); margin: .1rem 0 .1rem 0; }
.dp-sub { color: var(--dp-ink2); font-size: .95rem; }
.dp-card { background:#fff; border:1px solid var(--dp-line); border-radius:12px; padding:14px 16px; height:100%;
           box-shadow: 0 1px 2px rgba(16,24,40,.04); }
.dp-kpi-label { color: var(--dp-ink2); font-size: .74rem; font-weight: 500; white-space: nowrap; overflow: hidden;
                text-overflow: ellipsis; }
.dp-kpi-value { color: var(--dp-ink); font-size: 1.45rem; font-weight: 700; line-height: 1.2; margin-top: 2px;
                white-space: nowrap; }
.dp-kpi-note { color: var(--dp-ink2); font-size: .74rem; margin-top: 2px; }
.dp-hero { background: linear-gradient(135deg,#0f2742 0%,#1b64be 100%); color:#fff; border-radius:14px;
           padding: 18px 20px; height:100%; }
.dp-hero .dp-kpi-label { color:#cfe0f5; }
.dp-hero .dp-kpi-value { color:#fff; font-size: 2.6rem; }
.dp-hero .dp-kpi-note { color:#dbe8f8; }
.dp-badge { display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: .75rem; font-weight: 600;
            color:#fff; }
.dp-pill { display:inline-block; padding: 1px 8px; border-radius: 6px; font-size: .72rem; font-weight: 600;
           border:1px solid var(--dp-line); color: var(--dp-ink2); background:#f6f8fb; margin-right:4px; }
.dp-empty { text-align:center; padding: 56px 20px; border: 1px dashed #c9d3e0; border-radius: 14px; background:#fff; }
.dp-empty h3 { margin-bottom: .3rem; }
.dp-muted { color: var(--dp-ink2); font-size: .85rem; }
[data-testid="stSidebar"] .dp-brand { font-weight: 800; font-size: 1.25rem; color: #fff; letter-spacing: -.01em; }
[data-testid="stSidebar"] .dp-brand span { color: #7fb2f0; }
[data-testid="stSidebar"] .dp-side-card { background:#173a61; border-radius:10px; padding:10px 12px; font-size:.82rem; }
div[data-testid="stMetric"] { background:#fff; border:1px solid var(--dp-line); border-radius:12px; padding: 10px 14px; }
</style>
"""

RTL_CSS = """
<style>
.block-container, [data-testid="stSidebarContent"] { direction: rtl; text-align: right; }
.js-plotly-plot, .stDataFrame, [data-testid="stDataFrame"], pre, code { direction: ltr; text-align: left; }
.dp-sub, .dp-kpi-note, .dp-muted { unicode-bidi: plaintext; }
</style>
"""
