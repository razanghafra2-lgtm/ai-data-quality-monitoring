"""Analyze section: Data Sources, Executive Dashboard, Data Profile, Issues & Insights."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ..catalog import REFERENCE_FILES, SAMPLES, load_reference, load_sample
from ..config import settings
from ..ingestion import load_bytes
from ..rules import RuleSet
from ..security import FileValidationError, safe_filename
from . import theme
from .components import band_badge, dimension_bar, header, kpi, require_result, severity_badge, severity_bar
from .i18n import dim_label, sev_label
from .state import history, lang, run_assessment, set_dataset, t

DETECTION_NAMES = {
    "automatic": "Automatic",
    "rule": "Business rule",
    "heuristic": "Heuristic",
    "reference": "Reference",
    "statistical": "Statistical",
    "ml": "Machine learning",
    "monitoring": "Monitoring",
}


# ----------------------------------------------------------------------------- sources
def page_sources() -> None:
    header("DataPulse", t("upload_title"), t("tagline"))
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown(f"**{t('upload_file')}**")
        st.caption(t("upload_help", mb=settings.max_upload_mb))
        up = st.file_uploader(
            t("upload_file"), type=["csv", "xlsx"], label_visibility="collapsed", key="uploader"
        )
        with st.expander(t("rules_file") + " · " + t("reference_files")):
            rules_up = st.file_uploader(t("rules_file"), type=["yaml", "yml"], key="rules_up")
            st.caption(t("reference_help"))
            refs_up = st.file_uploader(
                t("reference_files"), type=["csv"], accept_multiple_files=True, key="refs_up"
            )
            bundled = st.multiselect("Bundled reference datasets", list(REFERENCE_FILES), key="bundled_refs")
        if up is not None and st.button(t("run_assessment"), type="primary", key="run_upload"):
            _handle_upload(up, rules_up, refs_up or [], bundled)
    with right:
        st.markdown(f"**{t('or_sample')}**")
        key = st.radio(
            "sample",
            list(SAMPLES),
            format_func=lambda k: SAMPLES[k].label,
            label_visibility="collapsed",
            key="sample_choice",
        )
        meta = SAMPLES[key]
        st.markdown(
            f"<div class='dp-muted'>{meta.description}<br>Business rules: <code>config/rules/{key}.yaml</code>"
            + (f"<br>Reference data: {', '.join(meta.references)}" if meta.references else "")
            + "</div>",
            unsafe_allow_html=True,
        )
        if st.button(t("load_sample"), type="primary" if up is None else "secondary", key="load_sample_btn"):
            load_sample_into_session(key)
            st.rerun()

    ds = st.session_state.ds
    if ds is not None:
        st.divider()
        res = st.session_state.result
        c1, c2 = st.columns([3, 1])
        c1.markdown(f"#### {t('preview')} · `{ds['filename']}`")
        c1.caption(
            f"{len(ds['df']):,} rows × {ds['df'].shape[1]} columns · loaded as raw text so that formatting "
            "defects stay visible · SHA-256 " + ds["sha256"][:12] + "…"
        )
        if res is not None:
            c2.markdown(
                f"<div style='text-align:right'>{band_badge(res.scorecard.band)} "
                f"<b>{res.scorecard.overall:.2f}</b></div>",
                unsafe_allow_html=True,
            )
            if c2.button("Open dashboard →", key="open_dash"):
                st.switch_page(st.session_state["_pages"]["dashboard"])
        st.dataframe(ds["df"].head(200), width="stretch", height=330)
        if res is not None:
            types = pd.DataFrame(
                [
                    {
                        "column": c,
                        "detected type": cp.semantic_type,
                        "missing %": round(cp.missing_pct, 2),
                        "distinct": cp.n_unique,
                        "key candidate": "✓" if cp.key_candidate else "",
                    }
                    for c, cp in res.profile.columns.items()
                ]
            )
            st.markdown("##### Detected column types")
            st.dataframe(types, width="stretch", hide_index=True)


def load_sample_into_session(key: str) -> None:
    ds, rules, refs = load_sample(key)
    st.session_state.ws_mode = "demo"
    set_dataset(key, ds.filename, ds.sha256, ds.size_bytes, ds.df, "sample", rules, refs)
    with st.spinner(t("assessing")):
        run_assessment()
    st.toast(f"{t('assessment_done')} · {SAMPLES[key].label}", icon="✅")


def _handle_upload(up, rules_up, refs_up, bundled) -> None:
    try:
        data = up.getvalue()
        ds = load_bytes(up.name, data)
        rules = None
        if rules_up is not None:
            if rules_up.size > 200_000:
                raise FileValidationError("The rules file is too large.")
            rules = RuleSet.from_yaml(rules_up.getvalue().decode("utf-8"))
        refs = {r: load_reference(r) for r in bundled}
        for f in refs_up:
            rds = load_bytes(f.name, f.getvalue())
            refs[safe_filename(f.name).rsplit(".", 1)[0]] = rds.df
    except FileValidationError as exc:
        st.error(f"**File rejected.** {exc}")
        return
    except (ValueError, UnicodeDecodeError) as exc:
        st.error(f"**Rules file could not be read.** {exc}")
        return
    st.session_state.ws_mode = "private"
    set_dataset(ds.name, ds.filename, ds.sha256, ds.size_bytes, ds.df, "upload", rules, refs)
    with st.spinner(t("assessing")):
        run_assessment()
    st.toast(t("assessment_done"), icon="✅")
    st.rerun()


# --------------------------------------------------------------------------- dashboard
def page_dashboard() -> None:
    if not require_result():
        return
    res = st.session_state.result
    sc = res.scorecard
    header(
        t("nav_dashboard"),
        f"{res.dataset_name}",
        f"{res.n_rows:,} records · {res.n_cols} columns · reference date {res.as_of.date().isoformat()} · "
        f"assessed {res.created_at.strftime('%Y-%m-%d %H:%M UTC')}",
    )

    # ---- filters (one row, above the charts) ----
    with st.container(border=True):
        f1, f2, f3, f4 = st.columns([2, 2, 2, 1.3])
        dims_all = sorted({i.dimension for i in res.issues})
        sel_dims = f1.multiselect(
            t("f_dimension"), dims_all, default=dims_all, format_func=lambda d: dim_label(d, lang())
        )
        sel_sev = f2.multiselect(
            t("f_severity"),
            ["Critical", "High", "Medium", "Low"],
            default=["Critical", "High", "Medium", "Low"],
            format_func=lambda s: sev_label(s, lang()),
        )
        dets = sorted({i.detection for i in res.issues})
        sel_det = f3.multiselect(
            t("f_detection"), dets, default=dets, format_func=lambda d: DETECTION_NAMES.get(d, d)
        )
        scored_only = f4.toggle(t("f_scored_only"), value=False)
    issues = [
        i
        for i in res.issues
        if i.dimension in sel_dims
        and i.severity in sel_sev
        and i.detection in sel_det
        and (i.scored or not scored_only)
    ]

    sev = res.severity_counts()
    comp = sc.dimensions["completeness"]
    dup_rows = sum(i.affected_count for i in res.issues if i.check == "duplicate_rows")
    dup_keys = sum(i.affected_count for i in res.issues if i.check == "duplicate_key")
    c = st.columns([1.5, 1, 1, 1, 1, 1, 1])
    with c[0]:
        note = f"{band_badge(sc.band)}" + (
            f" <span style='font-size:.72rem'>capped from {sc.raw_band}: critical issues</span>"
            if sc.gated
            else ""
        )
        kpi(t("kpi_score"), f"{sc.overall:.2f}", note, hero=True)
    with c[1]:
        kpi(t("kpi_records"), f"{res.n_rows:,}", f"{res.n_cols} columns")
    with c[2]:
        kpi(t("kpi_issues"), f"{len(res.issues)}", f"{len(res.scored_issues)} confirmed")
    with c[3]:
        kpi(t("kpi_critical"), f"{sev['Critical']}", f"{sev['High']} high")
    with c[4]:
        kpi(t("kpi_completeness"), f"{comp.score:.2f}%" if comp.assessed else "—", "cells populated")
    with c[5]:
        kpi(
            t("kpi_dup_rate"),
            f"{100 * (dup_rows + dup_keys) / max(res.n_rows, 1):.2f}%",
            f"{dup_rows:,} copies · {dup_keys:,} key repeats",
        )
    with c[6]:
        kpi(t("kpi_clean"), f"{res.clean_record_rate:.1f}%", "usable as-is")
    st.write("")

    g1, g2 = st.columns([1.35, 1], gap="medium")
    with g1.container(border=True):
        st.markdown(
            f"**{t('dimensions')}** <span class='dp-muted'>· pass rate per dimension (axis zoomed to show "
            "differences)</span>",
            unsafe_allow_html=True,
        )
        st.plotly_chart(dimension_bar(sc), width="stretch", config={"displayModeBar": False})
    with g2.container(border=True):
        counts = {s: sum(1 for i in issues if i.severity == s) for s in ["Critical", "High", "Medium", "Low"]}
        st.markdown(
            f"**{t('severity_dist')}** <span class='dp-muted'>· {len(issues)} findings (filtered)</span>",
            unsafe_allow_html=True,
        )
        st.plotly_chart(severity_bar(counts), width="stretch", config={"displayModeBar": False})

    g3, g4 = st.columns([1.35, 1], gap="medium")
    with g3.container(border=True):
        st.markdown(
            f"**{t('problem_columns')}** <span class='dp-muted'>· rows affected by confirmed issues, coloured by "
            "worst severity</span>",
            unsafe_allow_html=True,
        )
        by_col: dict[str, dict] = {}
        rank = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1}
        for i in issues:
            if i.column is None or i.column_level:
                continue
            d = by_col.setdefault(i.column, {"rows": set(), "worst": "Low", "n": 0})
            if i.scored:
                d["rows"].update(i.row_index.tolist())
            d["n"] += 1
            if rank[i.severity] > rank[d["worst"]]:
                d["worst"] = i.severity
        top = sorted(by_col.items(), key=lambda kv: (-rank[kv[1]["worst"]], -len(kv[1]["rows"])))[:8]
        if top:
            fig = go.Figure(
                go.Bar(
                    y=[k for k, _ in top],
                    x=[len(v["rows"]) for _, v in top],
                    orientation="h",
                    marker=dict(color=[theme.SEVERITY[v["worst"]] for _, v in top], cornerradius=4),
                    width=0.6,
                    text=[f"{len(v['rows']):,} · {sev_label(v['worst'], lang())}" for _, v in top],
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate="<b>%{y}</b><br>%{x:,} rows affected<extra></extra>",
                )
            )
            fig.update_layout(
                height=320,
                yaxis=dict(autorange="reversed"),
                xaxis=dict(title="rows affected"),
                margin=dict(l=10, r=70, t=10, b=10),
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        else:
            st.info("No column-level issues match the filters.")
    with g4.container(border=True):
        st.markdown(
            f"**{t('issues_by_dim')}** <span class='dp-muted'>· distinct rows per dimension</span>",
            unsafe_allow_html=True,
        )
        rows = {}
        for i in issues:
            rows.setdefault(i.dimension, set()).update(i.row_index.tolist())
        if rows:
            items = sorted(rows.items(), key=lambda kv: -len(kv[1]))
            fig = go.Figure(
                go.Bar(
                    x=[dim_label(k, lang()) for k, _ in items],
                    y=[len(v) for _, v in items],
                    marker=dict(color=theme.BLUE, cornerradius=4),
                    width=0.55,
                    text=[f"{len(v):,}" for _, v in items],
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate="%{x}: %{y:,} rows<extra></extra>",
                )
            )
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=20, b=10))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

    hist = history()
    with st.container(border=True):
        st.markdown(f"**{t('trend')}**", unsafe_allow_html=True)
        if len(hist) >= 2:
            st.plotly_chart(trend_chart(hist), width="stretch", config={"displayModeBar": False})
        else:
            st.caption(
                "Only one assessment of this dataset so far. Each new load is stored, so the trend appears from "
                "the second assessment onward (the sample datasets come with a pre-built history)."
            )

    st.markdown("#### Top priorities")
    for i in [x for x in issues][:5]:
        st.markdown(
            f"{severity_badge(i.severity)} **{i.title}** — "
            + (
                "column-level finding"
                if i.column_level
                else f"{i.affected_count:,} rows ({i.affected_pct:.2f}%)"
            )
            + f" <span class='dp-pill'>{dim_label(i.dimension, lang())}</span>"
            f"<span class='dp-pill'>{DETECTION_NAMES.get(i.detection, i.detection)}</span>"
            + (
                "<span class='dp-pill'>needs review</span>"
                if (not i.scored or i.needs_business_context)
                else ""
            )
            + f"<br><span class='dp-muted'>{i.recommendation}</span>",
            unsafe_allow_html=True,
        )


def trend_chart(hist: pd.DataFrame, height: int = 280) -> go.Figure:
    h = hist.copy()
    h["when"] = pd.to_datetime(h["created_at"])
    fig = go.Figure()
    orig = h[h["label"] == "original"]
    fig.add_trace(
        go.Scatter(
            x=orig["when"],
            y=orig["score"],
            mode="lines+markers",
            name="Quality score",
            line=dict(color=theme.BLUE, width=2),
            marker=dict(size=8),
            hovertemplate="%{x|%Y-%m-%d}<br>Score %{y:.2f}<extra></extra>",
        )
    )
    cl = h[h["label"] == "cleaned"]
    if len(cl):
        fig.add_trace(
            go.Scatter(
                x=cl["when"],
                y=cl["score"],
                mode="markers",
                name="After cleaning",
                marker=dict(size=10, color=theme.CATEGORICAL[2], symbol="diamond"),
                hovertemplate="%{x|%Y-%m-%d}<br>Cleaned score %{y:.2f}<extra></extra>",
            )
        )
    for thr, name in [(99, "Excellent"), (95, "Good"), (90, "Fair")]:
        fig.add_hline(
            y=thr,
            line=dict(color="#c9d3e0", width=1, dash="dot"),
            annotation_text=name,
            annotation_position="right",
            annotation_font_size=10,
        )
    lo = min(88, float(h["score"].min()) - 1)
    fig.update_layout(
        height=height,
        yaxis=dict(range=[lo, 100.5], title="score"),
        xaxis=dict(title=None),
        showlegend=len(cl) > 0,
        margin=dict(l=10, r=60, t=10, b=10),
    )
    return fig


# ----------------------------------------------------------------------------- profile
def page_profile() -> None:
    if not require_result():
        return
    res = st.session_state.result
    raw = st.session_state.ds["df"]
    header(t("nav_profile"), res.dataset_name, "Column-level statistics computed from the raw values.")
    summary = res.column_summary()
    prof = pd.DataFrame(
        [
            {
                "column": c,
                "type": cp.semantic_type,
                "missing %": round(cp.missing_pct, 2),
                "placeholders": cp.n_disguised_missing,
                "distinct": cp.n_unique,
                "unique ratio": round(cp.unique_ratio, 3),
                "conformity %": None if cp.conformity is None else round(100 * cp.conformity, 2),
                "whitespace": cp.whitespace_count,
                "PII": "✓" if cp.pii else "",
            }
            for c, cp in res.profile.columns.items()
        ]
    )
    prof = prof.merge(summary[["column", "issues", "worst_severity"]], on="column")
    st.dataframe(
        prof,
        width="stretch",
        hide_index=True,
        column_config={
            "missing %": st.column_config.ProgressColumn(format="%.2f", min_value=0, max_value=100)
        },
    )
    col = st.selectbox("Inspect column", list(res.profile.columns), key="profile_col")
    cp = res.profile.columns[col]
    a, b = st.columns([1, 2], gap="large")
    with a:
        st.markdown(f"**`{col}`** · {cp.semantic_type}" + (" · contains personal data" if cp.pii else ""))
        facts = {
            "Rows": f"{cp.n_rows:,}",
            "Missing (null)": f"{cp.n_missing:,}",
            "Missing (placeholder)": f"{cp.n_disguised_missing:,}",
            "Distinct values": f"{cp.n_unique:,}",
            "Key candidate": "yes" if cp.key_candidate else "no",
        }
        if cp.numeric:
            n = cp.numeric
            facts.update(
                {
                    "Min": f"{n['min']:,.2f}",
                    "Median": f"{n['median']:,.2f}",
                    "Mean": f"{n['mean']:,.2f}",
                    "Max": f"{n['max']:,.2f}",
                    "Std. dev.": f"{n['std']:,.2f}",
                    "Skewness": f"{n['skew']:.2f}",
                }
            )
        if cp.dates:
            facts.update(
                {
                    "Earliest": cp.dates["min"],
                    "Latest": cp.dates["max"],
                    "Dominant format": cp.dates["dominant_format"],
                }
            )
        st.table(pd.DataFrame(facts.items(), columns=["metric", "value"]).set_index("metric"))
        st.caption("Type evidence: " + ", ".join(f"{k} {v}" for k, v in cp.type_evidence.items()))
    with b:
        typed = res.profile.typed
        if cp.numeric and col in typed:
            vals = typed[col].dropna()
            p1, p99 = vals.quantile([0.005, 0.995])
            clipped = vals[(vals >= p1) & (vals <= p99)]
            fig = go.Figure(
                go.Histogram(
                    x=clipped,
                    nbinsx=40,
                    marker=dict(color=theme.BLUE, line=dict(color="white", width=1)),
                    hovertemplate="%{x}<br>%{y:,} rows<extra></extra>",
                )
            )
            fig.update_layout(
                height=320,
                title=f"Distribution of {col} (central 99%; {len(vals) - len(clipped):,} "
                "extreme values not drawn)",
                bargap=0.04,
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        elif cp.dates and col in typed:
            d = pd.to_datetime(typed[col]).dropna().dt.to_period("M").value_counts().sort_index()
            fig = go.Figure(
                go.Bar(
                    x=d.index.astype(str),
                    y=d.values,
                    marker=dict(color=theme.BLUE, cornerradius=3),
                    hovertemplate="%{x}: %{y:,} rows<extra></extra>",
                )
            )
            fig.update_layout(height=320, title=f"Records per month · {col}")
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.caption(
                "Date formats found: " + ", ".join(f"{k} ({v:,})" for k, v in cp.dates["formats"].items())
            )
        elif cp.top_values and not cp.pii:
            tv = cp.top_values[:12]
            fig = go.Figure(
                go.Bar(
                    y=[str(k) for k, _ in tv],
                    x=[v for _, v in tv],
                    orientation="h",
                    marker=dict(color=theme.BLUE, cornerradius=4),
                    width=0.6,
                    hovertemplate="%{y}: %{x:,}<extra></extra>",
                )
            )
            fig.update_layout(
                height=340, title=f"Most frequent values · {col}", yaxis=dict(autorange="reversed")
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        else:
            st.info(
                "Value distribution hidden for personal-data columns. Pattern conformity is shown in the table."
            )
            st.dataframe(raw[[col]].head(8), width="stretch")


# ------------------------------------------------------------------------------ issues
def page_issues() -> None:
    if not require_result():
        return
    res = st.session_state.result
    raw = st.session_state.ds["df"]
    header(
        t("nav_issues"),
        f"{len(res.issues)} findings · prioritised",
        "Ordered by severity, then share of rows affected. 'Needs review' marks suspected findings that do not "
        "lower the score.",
    )
    f1, f2, f3, f4 = st.columns([2, 2, 2, 2])
    dims = sorted({i.dimension for i in res.issues})
    sel_d = f1.multiselect(
        t("f_dimension"), dims, default=dims, format_func=lambda d: dim_label(d, lang()), key="is_d"
    )
    sel_s = f2.multiselect(
        t("f_severity"),
        ["Critical", "High", "Medium", "Low"],
        default=["Critical", "High", "Medium", "Low"],
        key="is_s",
        format_func=lambda s: sev_label(s, lang()),
    )
    cols = sorted({str(i.column) for i in res.issues if i.column})
    sel_c = f3.multiselect("Column / rule", cols, default=[], key="is_c", placeholder="All")
    kind = f4.segmented_control("Type", ["All", "Confirmed", "Needs review"], default="All", key="is_k")
    items = [
        i
        for i in res.issues
        if i.dimension in sel_d
        and i.severity in sel_s
        and (not sel_c or str(i.column) in sel_c)
        and (kind in (None, "All") or (kind == "Confirmed") == (i.scored and not i.needs_business_context))
    ]
    df = pd.DataFrame(
        [
            {
                "Severity": i.severity,
                "Issue": i.title,
                "Dimension": i.dimension,
                "Rows": None if i.column_level else i.affected_count,
                "% of evaluated": None if i.column_level else round(i.affected_pct, 2),
                "Detection": DETECTION_NAMES.get(i.detection, i.detection),
                "Status": "Confirmed" if i.scored and not i.needs_business_context else "Needs review",
            }
            for i in items
        ]
    )
    if df.empty:
        st.info("No issues match these filters.")
        return
    st.dataframe(
        df,
        width="stretch",
        hide_index=True,
        height=min(420, 38 + 35 * len(df)),
        column_config={"% of evaluated": st.column_config.NumberColumn(format="%.2f %%")},
    )
    st.markdown("#### Issue details")
    for n, i in enumerate(items[:40]):
        with st.expander(f"{i.severity} · {i.title}", expanded=n == 0):
            st.markdown(
                f"{severity_badge(i.severity)} <span class='dp-pill'>{dim_label(i.dimension, lang())}</span>"
                f"<span class='dp-pill'>{DETECTION_NAMES.get(i.detection, i.detection)}</span>"
                f"<span class='dp-pill'>severity points {i.severity_points}</span>",
                unsafe_allow_html=True,
            )
            st.write(i.description)
            a, b = st.columns(2)
            a.markdown(f"**{t('why_matters')}**  \n{i.why_it_matters}")
            b.markdown(f"**{t('recommendation')}**  \n{i.recommendation}")
            if i.needs_business_context or not i.scored:
                st.caption(
                    "⚠️ This finding needs business confirmation; it is not counted in the score"
                    if not i.scored
                    else "⚠️ Rule or mapping derived heuristically — confirm with the data owner."
                )
            ev = {k: v for k, v in i.evidence.items() if v not in (None, {}, [])}
            if ev:
                st.markdown(f"**{t('evidence')}**")
                st.json(ev, expanded=False)
            if len(i.row_index):
                idx = i.row_index[:50]
                show = raw.iloc[idx]
                if i.column in raw.columns:
                    show = show[[i.column] + [c for c in raw.columns if c != i.column]]
                st.markdown(f"**{t('affected_rows')}** · first {len(idx)} of {len(i.row_index):,}")
                st.dataframe(show, width="stretch", height=220)
