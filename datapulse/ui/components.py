"""Reusable UI building blocks."""

from __future__ import annotations

from html import escape

import plotly.graph_objects as go
import streamlit as st

from . import theme
from .i18n import band_label, dim_label, sev_label
from .state import lang, t


def header(eyebrow: str, title: str, subtitle: str = "") -> None:
    st.markdown(
        f"<div class='dp-eyebrow'>{escape(eyebrow)}</div><div class='dp-title'>{escape(title)}</div>"
        + (f"<div class='dp-sub'>{escape(subtitle)}</div>" if subtitle else ""),
        unsafe_allow_html=True,
    )
    st.write("")


def kpi(label: str, value: str, note: str = "", hero: bool = False) -> None:
    cls = "dp-hero" if hero else "dp-card"
    st.markdown(
        f"<div class='{cls}'><div class='dp-kpi-label'>{escape(label)}</div>"
        f"<div class='dp-kpi-value'>{escape(value)}</div>"
        + (f"<div class='dp-kpi-note'>{note}</div>" if note else "")
        + "</div>",
        unsafe_allow_html=True,
    )


def badge(text: str, color: str) -> str:
    return f"<span class='dp-badge' style='background:{color}'>{escape(text)}</span>"


def severity_badge(sev: str) -> str:
    return badge(sev_label(sev, lang()), theme.SEVERITY.get(sev, "#9c9c9c"))


def band_badge(band: str) -> str:
    return badge(band_label(band, lang()), theme.BAND.get(band, "#9c9c9c"))


def empty_state(title: str | None = None, body: str | None = None, icon: str = "🗂️") -> None:
    st.markdown(
        f"<div class='dp-empty'><div style='font-size:2.2rem'>{icon}</div>"
        f"<h3>{escape(title or t('empty_title'))}</h3></div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        f"<div style='text-align:center' class='dp-muted'>{body or t('empty_body')}</div>",
        unsafe_allow_html=True,
    )
    c = st.columns([2, 1, 2])[1]
    if c.button(t("go_sources"), type="primary", width="stretch"):
        st.switch_page(st.session_state["_pages"]["sources"])


def require_result() -> bool:
    if st.session_state.get("result") is None:
        empty_state()
        return False
    return True


def dimension_bar(scorecard, height: int = 300) -> go.Figure:
    dims = [(d, ds) for d, ds in scorecard.dimensions.items()]
    names = [dim_label(d, lang()) for d, _ in dims]
    vals = [ds.score if ds.assessed else 0 for _, ds in dims]
    text = [f"{ds.score:.2f}" if ds.assessed else t("not_assessed") for _, ds in dims]
    colors = [theme.BLUE if ds.assessed else "#d9dee6" for _, ds in dims]
    hover = [
        (
            f"<b>{dim_label(d, lang())}</b><br>Score {ds.score:.2f}<br>{ds.evaluated - ds.failed:,} of "
            f"{ds.evaluated:,} units passed<br>Weight {ds.weight:.2f} (effective {ds.effective_weight:.3f})"
        )
        if ds.assessed
        else f"<b>{dim_label(d, lang())}</b><br>Not assessed: no rule or reference data"
        for d, ds in dims
    ]
    assessed = [ds.score for _, ds in dims if ds.assessed]
    lo = max(0, (min(assessed) // 5) * 5 - 5) if assessed else 0
    fig = go.Figure(
        go.Bar(
            x=[v if v else lo for v in vals],
            y=names,
            orientation="h",
            marker_color=colors,
            marker=dict(cornerradius=4),
            text=text,
            textposition="outside",
            cliponaxis=False,
            hovertext=hover,
            hoverinfo="text",
            width=0.55,
        )
    )
    fig.update_layout(
        height=height,
        xaxis=dict(range=[lo, 100.8], title=None, ticksuffix=""),
        yaxis=dict(autorange="reversed"),
        margin=dict(l=10, r=40, t=10, b=10),
        showlegend=False,
    )
    return fig


def severity_bar(counts: dict, height: int = 250) -> go.Figure:
    order = ["Critical", "High", "Medium", "Low"]
    fig = go.Figure(
        go.Bar(
            x=[sev_label(s, lang()) for s in order],
            y=[counts.get(s, 0) for s in order],
            marker_color=[theme.SEVERITY[s] for s in order],
            marker=dict(cornerradius=4),
            text=[counts.get(s, 0) for s in order],
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{x}: %{y} issues<extra></extra>",
            width=0.55,
        )
    )
    fig.update_layout(
        height=height,
        yaxis=dict(title=None, showgrid=True),
        xaxis=dict(title=None),
        margin=dict(l=10, r=10, t=20, b=10),
    )
    return fig
