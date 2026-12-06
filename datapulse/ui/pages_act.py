"""Act & Govern sections: Rules & Scoring, Cleaning Studio, AI Assistant, Reports, History, Methodology."""

from __future__ import annotations

import io

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ..assistant import DataQualityAssistant, build_context
from ..cleaning import FLAG_COL, apply_plan, log_frame, suggest_plan
from ..config import DEFAULT_WEIGHTS, DIMENSIONS, PROJECT_ROOT, settings
from ..engine import assess
from ..logging_setup import get_logger
from ..reporting.excel_report import build_excel
from ..reporting.pdf_report import build_pdf
from ..rules import RuleSet, validate_ruleset
from ..scoring import FORMULAS
from ..security import neutralize_formulas
from ..storage import repository as repo
from . import theme
from .components import header, kpi, require_result
from .i18n import dim_label
from .pages_analyze import trend_chart
from .state import history, lang, run_assessment, t, workspace_id

log = get_logger("ui.act")


# -------------------------------------------------------------------------- rules
def page_rules() -> None:
    if not require_result():
        return
    res = st.session_state.result
    header(
        t("nav_rules"),
        "Validation rules and score weights",
        "Auto-detected rules come from profiling; business rules (YAML) override them. Changes re-run the assessment.",
    )
    tab1, tab2, tab3 = st.tabs(["Active rules", t("rules_yaml"), t("weights")])
    with tab1:
        rows = []
        for c, r in res.rules.columns.items():
            checks = []
            if r.type:
                checks.append(f"type={r.type}")
            if r.unique:
                checks.append("unique")
            if r.pattern:
                checks.append(f"pattern {r.pattern}")
            if r.min is not None or r.max is not None:
                checks.append(f"range [{r.min}, {r.max}]")
            if r.min_date:
                checks.append(f"≥ {r.min_date}")
            if r.no_future:
                checks.append("no future dates")
            if r.allowed_values:
                checks.append(f"{len(r.allowed_values)} allowed values")
            if r.reference:
                checks.append(f"{r.reference_kind} → {r.reference['dataset']}.{r.reference['column']}")
            if r.optional:
                checks.append("optional")
            rows.append(
                {
                    "column": c,
                    "rules": ", ".join(checks) or "—",
                    "criticality": r.criticality,
                    "source": "Business (YAML)" if r.source == "user" else "Auto-detected",
                    "note": r.notes,
                }
            )
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
        rr = [
            {
                "rule": x.name,
                "expression": x.expression,
                "dimension": x.dimension,
                "source": "Business (YAML)" if x.source == "user" else "Auto-suggested",
                "description": x.description,
            }
            for x in res.rules.row_rules
        ]
        rr += [
            {
                "rule": a.name,
                "expression": f"{a.column} == {a.reference_dataset}.{a.reference_column} "
                f"(by {a.key}, tol {a.tolerance})",
                "dimension": "accuracy",
                "source": "Business (YAML)",
                "description": "Comparison with trusted reference",
            }
            for a in res.rules.accuracy_rules
        ]
        rr += [
            {
                "rule": f"freshness:{f.column}",
                "expression": f"age({f.column}) ≤ {f.max_age_days} days",
                "dimension": "timeliness",
                "source": "Business (YAML)",
                "description": "",
            }
            for f in res.rules.freshness
        ]
        if rr:
            st.markdown("##### Cross-column, reference and freshness rules")
            st.dataframe(pd.DataFrame(rr), width="stretch", hide_index=True)
        if res.notes:
            st.warning("**Skipped checks / notes**\n\n" + "\n".join(f"- {n}" for n in res.notes))
    with tab2:
        st.caption(
            "Rules use a safe expression language (no code execution). Functions: abs, isnull, notnull, "
            "days_between, lower, round. See docs/RULES_REFERENCE.md."
        )
        text = st.text_area(
            t("rules_yaml"),
            value=st.session_state.rules_yaml or res.rules.to_yaml(),
            height=380,
            key="rules_editor",
            label_visibility="collapsed",
        )
        if st.button(t("apply_rules"), type="primary"):
            try:
                rs = RuleSet.from_yaml(text)
                problems = validate_ruleset(rs, list(st.session_state.ds["df"].columns))
                bad = [p for p in problems if "rejected" in p or "Invalid regex" in p]
                if bad:
                    st.error("\n".join(bad))
                else:
                    st.session_state.user_rules, st.session_state.rules_yaml = rs, text
                    with st.spinner(t("assessing")):
                        run_assessment()
                    for p in problems:
                        st.warning(p)
                    st.success("Rules applied and assessment re-run.")
                    st.rerun()
            except Exception as exc:
                st.error(f"Rules could not be applied: {exc}")
    with tab3:
        st.caption("Weights are relative; they are renormalised over the dimensions that could be assessed.")
        cols = st.columns(3)
        new = {}
        for n, d in enumerate(DIMENSIONS):
            new[d] = cols[n % 3].slider(
                dim_label(d, lang()), 0.0, 1.0, float(st.session_state.weights[d]), 0.05, key=f"w_{d}"
            )
        a, b = st.columns([1, 1])
        if a.button(t("rerun"), type="primary"):
            st.session_state.weights = new
            with st.spinner(t("assessing")):
                run_assessment()
            st.rerun()
        if b.button("Reset to defaults"):
            st.session_state.weights = dict(DEFAULT_WEIGHTS)
            for d in DIMENSIONS:
                st.session_state.pop(f"w_{d}", None)
            st.rerun()
        st.markdown("##### How this score was computed")
        for line in res.scorecard.explanation:
            st.markdown(f"- {line}")


# ------------------------------------------------------------------------ cleaning
def page_cleaning() -> None:
    if not require_result():
        return
    res = st.session_state.result
    raw = st.session_state.ds["df"]
    header(
        t("nav_cleaning"),
        "Preview, apply and download — the original is never changed",
        "The plan is generated from the detected issues. Risky operations (key de-duplication, typo merges) start "
        "switched off and are marked for review.",
    )
    ss = st.session_state
    if ss.cleaning is None:
        plan = suggest_plan(res)
        ss.cleaning = {"plan": plan, "cleaned": None, "log": None, "after": None}
    plan = ss.cleaning["plan"]
    if not plan:
        st.success("No cleaning operations are suggested for this dataset.")
        return
    df = pd.DataFrame(
        [
            {
                "apply": o.enabled,
                "operation": o.label,
                "column": o.column or "all rows",
                "addresses": o.reason,
                "review": "⚠ review" if o.requires_review else "",
                "details": _op_details(o),
            }
            for o in plan
        ]
    )
    edited = st.data_editor(
        df,
        hide_index=True,
        width="stretch",
        key="plan_editor",
        disabled=["operation", "column", "addresses", "review", "details"],
        column_config={
            "apply": st.column_config.CheckboxColumn(width="small"),
            "addresses": st.column_config.TextColumn(width="large"),
        },
    )
    for o, en in zip(plan, edited["apply"]):
        o.enabled = bool(en)
    c1, c2, _ = st.columns([1, 1, 3])
    do_preview = c1.button(t("preview_changes"), type="secondary")
    do_apply = c2.button(t("apply_changes"), type="primary")
    if do_preview or do_apply:
        with st.spinner("Applying operations to a copy…"):
            cleaned, log = apply_plan(raw, plan, res)
        ss.cleaning["cleaned"], ss.cleaning["log"] = cleaned, log_frame(log)
        ss.cleaning["log_detail"] = log
        ss.cleaning["after"] = None
        if do_apply:
            with st.spinner("Re-assessing the cleaned copy…"):
                after = assess(
                    cleaned.drop(columns=[FLAG_COL], errors="ignore"),
                    res.dataset_name,
                    ss.user_rules,
                    ss.refs,
                    weights=ss.weights,
                )
            ss.cleaning["after"] = after
            try:
                aid = repo.save_assessment(
                    after,
                    workspace_id(),
                    ss.ds["filename"] + " (cleaned)",
                    ss.ds["sha256"] + "-c",
                    label="cleaned",
                )
                repo.save_cleaning_run(
                    workspace_id(),
                    ss.assessment_id,
                    aid,
                    [o.to_dict() for o in plan if o.enabled],
                    len(raw),
                    len(cleaned),
                    int(ss.cleaning["log"]["cells_changed"].sum()),
                    res.scorecard.overall,
                    after.scorecard.overall,
                )
            except Exception as exc:  # persistence must not block the user's download
                log.error("Could not persist cleaning run: %s", type(exc).__name__)
    lg = ss.cleaning.get("log")
    if lg is None:
        st.info("Select operations and click **Preview changes** to see exactly what would change.")
        return
    cleaned = ss.cleaning["cleaned"]
    st.markdown("#### Summary of transformations")
    k = st.columns(4)
    with k[0]:
        kpi("Rows", f"{len(raw):,} → {len(cleaned):,}", f"{len(raw) - len(cleaned):,} removed")
    with k[1]:
        kpi("Cells changed", f"{int(lg['cells_changed'].sum()):,}")
    with k[2]:
        kpi(
            "Rows flagged",
            f"{int((cleaned[FLAG_COL].notna()).sum()) if FLAG_COL in cleaned else 0:,}",
            f"see column {FLAG_COL}",
        )
    after = ss.cleaning.get("after")
    with k[3]:
        if after is not None:
            kpi(
                "Quality score",
                f"{res.scorecard.overall:.2f} → {after.scorecard.overall:.2f}",
                f"{res.scorecard.band} → {after.scorecard.band} · clean records {res.clean_record_rate:.1f}% → "
                f"{after.clean_record_rate:.1f}%",
            )
        else:
            kpi("Quality score", "apply to measure", "re-assessed after apply")
    st.dataframe(lg, hide_index=True, width="stretch")
    st.markdown("#### Before / after samples")
    for r in ss.cleaning["log_detail"]:
        if r.samples:
            with st.expander(f"Step {r.step} · {r.description} · `{r.column}` · {r.cells_changed:,} cells"):
                st.dataframe(
                    pd.DataFrame(r.samples).rename(columns={"before": t("before"), "after": t("after")}),
                    hide_index=True,
                    width="stretch",
                )
    if after is not None:
        st.markdown("#### Dimension scores after cleaning")
        comp = pd.DataFrame(
            {
                "dimension": [dim_label(d, lang()) for d in DIMENSIONS],
                "before": [res.scorecard.dimensions[d].score for d in DIMENSIONS],
                "after": [after.scorecard.dimensions[d].score for d in DIMENSIONS],
            }
        )
        st.dataframe(comp, hide_index=True, width="stretch")
        st.caption(
            "Quarantined (invalid) values become empty, so completeness can drop while validity rises — "
            "an honest trade-off: unknown is better than wrong."
        )
    st.markdown("#### Downloads")
    d1, d2, d3 = st.columns(3)
    safe = neutralize_formulas(cleaned)
    d1.download_button(
        t("download_csv"),
        safe.to_csv(index=False).encode("utf-8-sig"),
        f"{res.dataset_name}_cleaned.csv",
        "text/csv",
        width="stretch",
    )
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="xlsxwriter") as xw:
        safe.to_excel(xw, sheet_name="cleaned_data", index=False)
        lg.to_excel(xw, sheet_name="transformation_log", index=False)
    d2.download_button(
        t("download_xlsx"),
        buf.getvalue(),
        f"{res.dataset_name}_cleaned.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        width="stretch",
    )
    d3.download_button(
        t("download_log"),
        lg.to_csv(index=False).encode("utf-8"),
        f"{res.dataset_name}_transformation_log.csv",
        "text/csv",
        width="stretch",
    )


def _op_details(o) -> str:
    if o.op == "map_categories":
        m = o.params.get("mapping", {})
        return ", ".join(f"{k}→{v}" for k, v in list(m.items())[:4]) + (" …" if len(m) > 4 else "")
    if o.op == "impute":
        return f"strategy: {o.params.get('strategy')}"
    if o.rows:
        return f"{len(o.rows):,} rows"
    if o.params:
        return ", ".join(f"{k}: {v}" for k, v in o.params.items())
    return ""


# ----------------------------------------------------------------------- assistant
SUGGESTED = [
    "Why is my dataset's quality score low?",
    "Which columns have the most critical problems?",
    "What are the most important issues to fix first?",
    "How can I improve data completeness?",
    "Explain the detected anomalies.",
    "Summarize the dataset's quality for management.",
]


def page_assistant() -> None:
    if not require_result():
        return
    res = st.session_state.result
    cl = st.session_state.cleaning
    ctx = build_context(res, history(), cl.get("log") if cl else None)
    bot = DataQualityAssistant(ctx)
    mode = f"LLM · {settings.llm_model}" if bot.llm_available else "Offline mode (computed answers)"
    header(
        t("nav_assistant"),
        "Ask about this dataset",
        f"{mode} · answers are grounded in the computed assessment; "
        "numbers that cannot be traced to the results are flagged.",
    )
    with st.expander("What the assistant can see (privacy)"):
        st.caption(
            "Only computed results are sent: scores, issue summaries, column statistics and history. Raw rows "
            "are never sent; example values from personal-data columns (e-mail, phone, names, national IDs) "
            "are masked."
        )
        st.json(
            {k: ctx[k] for k in ("dataset", "overall_score", "quality_band", "severity_counts")},
            expanded=False,
        )
    st.markdown(f"**{t('suggested')}**")
    pick = st.pills(
        "suggested", SUGGESTED, label_visibility="collapsed", key=f"pill_{len(st.session_state.chat)}"
    )
    for m in st.session_state.chat:
        with st.chat_message(m["role"], avatar="🧑‍💼" if m["role"] == "user" else "📊"):
            st.markdown(m["content"])
            if m.get("notice"):
                st.caption(m["notice"])
            if m.get("unverified"):
                st.warning("Figures not found in the computed results: " + ", ".join(m["unverified"]))
    q = st.chat_input(t("ask_placeholder")) or pick
    if q:
        with st.chat_message("user", avatar="🧑‍💼"):
            st.markdown(q)
        with st.chat_message("assistant", avatar="📊"):
            with st.spinner("Analysing results…"):
                hist = [{"role": m["role"], "content": m["content"]} for m in st.session_state.chat]
                rep = bot.ask(q, hist)
            st.markdown(rep.text)
            if rep.notice:
                st.caption(rep.notice)
            if rep.unverified_numbers:
                st.warning("Figures not found in the computed results: " + ", ".join(rep.unverified_numbers))
        st.session_state.chat += [
            {"role": "user", "content": q},
            {
                "role": "assistant",
                "content": rep.text,
                "notice": rep.notice,
                "unverified": rep.unverified_numbers,
            },
        ]
        st.rerun()


# -------------------------------------------------------------------------- reports
def page_reports() -> None:
    if not require_result():
        return
    res = st.session_state.result
    cl = st.session_state.cleaning
    log = cl.get("log") if cl else None
    header(
        t("nav_reports"),
        "Export the assessment",
        "Reports include the executive summary, scores, prioritised issues, "
        "recommendations, cleaning activities and the assessment timestamp.",
    )
    a, b = st.columns(2, gap="large")
    with a.container(border=True):
        st.markdown("**PDF report** — for management and audit")
        st.caption(
            "Executive summary, KPIs, dimension chart, prioritised issues, recommendations, cleaning log, "
            "methodology."
        )
        st.download_button(
            t("download_pdf"),
            build_pdf(res, log),
            f"{res.dataset_name}_quality_report.pdf",
            "application/pdf",
            type="primary",
            width="stretch",
        )
    with b.container(border=True):
        st.markdown("**Excel report** — for data stewards")
        st.caption(
            "Filterable issue list with severity colours, recommendations, column profile, cleaning log and "
            "score history."
        )
        st.download_button(
            t("download_excel"),
            build_excel(res, log, history()),
            f"{res.dataset_name}_quality_report.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            width="stretch",
        )
    st.markdown("#### Executive summary preview")
    from ..reporting.common import executive_summary

    for p in executive_summary(res):
        st.markdown(p)


# -------------------------------------------------------------------------- history
def page_history() -> None:
    header(
        t("nav_history"),
        "Monitoring across assessments",
        "Every assessment is stored (scores, issues, column statistics — not the data). Drift is measured against "
        "the previous assessment with the Population Stability Index.",
    )
    ws = workspace_id()
    try:
        allh = repo.history(ws)
    except Exception:
        allh = pd.DataFrame()
    if allh.empty:
        st.info("No assessments stored in this workspace yet.")
        return
    names = list(dict.fromkeys(allh["dataset"]))
    cur = (
        st.session_state.ds["name"]
        if st.session_state.ds and st.session_state.ds["name"] in names
        else names[0]
    )
    name = st.selectbox("Dataset", names, index=names.index(cur))
    h = allh[allh["dataset"] == name].reset_index(drop=True)
    with st.container(border=True):
        st.markdown(f"**{t('trend')}**")
        if len(h) >= 2:
            st.plotly_chart(trend_chart(h, 300), width="stretch", config={"displayModeBar": False})
        else:
            st.caption("Needs at least two assessments.")
    dcols = [c for c in h.columns if c.startswith("dim_")]
    orig = h[h["label"] == "original"]
    if len(orig) >= 2 and dcols:
        with st.container(border=True):
            st.markdown("**Dimension scores over time**")
            fig = go.Figure()
            for n, c in enumerate(dcols):
                if orig[c].notna().any():
                    fig.add_trace(
                        go.Scatter(
                            x=pd.to_datetime(orig["created_at"]),
                            y=orig[c],
                            mode="lines+markers",
                            name=dim_label(c[4:], lang()),
                            line=dict(width=2, color=theme.CATEGORICAL[n % 8]),
                            marker=dict(size=8),
                        )
                    )
            fig.update_layout(height=320, yaxis=dict(title="score"), legend=dict(orientation="h", y=-0.2))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    show = h.drop(columns=["id"]).copy()
    show["created_at"] = pd.to_datetime(show["created_at"]).dt.strftime("%Y-%m-%d %H:%M")
    st.dataframe(show, hide_index=True, width="stretch")
    runs = repo.cleaning_runs(ws)
    if len(runs):
        st.markdown("##### Cleaning runs")
        st.dataframe(runs, hide_index=True, width="stretch")


# ---------------------------------------------------------------------- methodology
def page_methodology() -> None:
    header(
        t("nav_method"),
        "How DataPulse measures quality",
        "Transparent formulas — every number can be recomputed by hand.",
    )
    st.markdown("""
**Dimension score** = 100 × (1 − failed units / evaluated units). A unit is a cell (formats, types, ranges) or a row
(duplicates, cross-column rules, references). A unit failing several checks of the same dimension counts once.

**Overall score** = Σ wᵢ·Sᵢ / Σ wᵢ over *assessed* dimensions. Dimensions without rules or reference data are shown
as *Not assessed* and their weight is redistributed — never assumed perfect.

**Bands** (scores are pass rates, so bands are tolerated defect rates): Excellent ≥ 99 · Good ≥ 95 · Fair ≥ 90 ·
Poor < 90. **Critical-issue gate:** any *Critical* issue caps the band at *Fair*.

**Severity** = defect base (1–5) + column criticality (−1…+1) + prevalence (−1…+2) → Critical ≥ 6, High 4–5,
Medium 2–3, Low ≤ 1. Unconfirmed findings are capped at High.
""")
    st.dataframe(
        pd.DataFrame(
            [
                {"dimension": dim_label(d, lang()), "formula": f, "default weight": DEFAULT_WEIGHTS[d]}
                for d, f in FORMULAS.items()
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    st.markdown("""
| Technique | Used for | Why |
|---|---|---|
| Regex & parsers on raw text | e-mail, phone, dates, patterns | exact, explainable validity checks |
| Normalised label grouping | category variants | 'Gold' / 'gold ' / 'GOLD' map to one key |
| Fuzzy matching (difflib ratio ≥ 0.8) | suspected typos, mapping suggestions | catches 'Gld' → 'Gold' |
| Tukey far-out fences (k = 3), log scale for skewed data | univariate outliers | robust, no normality assumption |
| Sentinel spike detection | 999999, −1 placeholders | common legacy-system pattern |
| Isolation Forest | multivariate anomalies | unusual combinations, no labels needed |
| Population Stability Index | drift vs. previous run | standard monitoring metric |
""")
    doc = PROJECT_ROOT / "docs" / "SCORING_METHODOLOGY.md"
    if doc.exists():
        with st.expander("Full scoring methodology document"):
            st.markdown(doc.read_text(encoding="utf-8"))
