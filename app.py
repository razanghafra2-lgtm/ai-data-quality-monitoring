"""DataPulse — AI-powered data quality monitoring platform (Streamlit entry point).

Run:  streamlit run app.py
"""

from __future__ import annotations

import streamlit as st

st.set_page_config(
    page_title="DataPulse · Data Quality", page_icon="📊", layout="wide", initial_sidebar_state="expanded"
)

from datapulse.catalog import SAMPLES  # noqa: E402
from datapulse.config import PROJECT_ROOT, settings  # noqa: E402
from datapulse.ui import pages_act as act  # noqa: E402
from datapulse.ui import pages_analyze as an  # noqa: E402
from datapulse.ui import state  # noqa: E402
from datapulse.ui.components import band_badge  # noqa: E402
from datapulse.ui.theme import CSS, RTL_CSS  # noqa: E402

state.init()
t = state.t
ss = st.session_state

st.logo(str(PROJECT_ROOT / "assets" / "logo.svg"), size="large")

# ---- language (sidebar) -----------------------------------------------------------
with st.sidebar:
    st.caption(t("tagline"))
    ss.lang = (
        st.segmented_control(
            t("language"),
            ["en", "ar"],
            default=ss.lang,
            format_func=lambda x: "English" if x == "en" else "العربية",
            key="lang_ctl",
        )
        or "en"
    )

st.markdown(CSS, unsafe_allow_html=True)
if ss.lang == "ar":
    st.markdown(RTL_CSS, unsafe_allow_html=True)

pages = {
    "sources": st.Page(
        an.page_sources,
        title=t("nav_sources"),
        icon=":material/upload_file:",
        url_path="sources",
        default=True,
    ),
    "dashboard": st.Page(
        an.page_dashboard, title=t("nav_dashboard"), icon=":material/space_dashboard:", url_path="dashboard"
    ),
    "profile": st.Page(
        an.page_profile, title=t("nav_profile"), icon=":material/table_chart:", url_path="profile"
    ),
    "issues": st.Page(an.page_issues, title=t("nav_issues"), icon=":material/report:", url_path="issues"),
    "rules": st.Page(act.page_rules, title=t("nav_rules"), icon=":material/rule:", url_path="rules"),
    "cleaning": st.Page(
        act.page_cleaning, title=t("nav_cleaning"), icon=":material/cleaning_services:", url_path="cleaning"
    ),
    "assistant": st.Page(
        act.page_assistant, title=t("nav_assistant"), icon=":material/smart_toy:", url_path="assistant"
    ),
    "reports": st.Page(
        act.page_reports, title=t("nav_reports"), icon=":material/description:", url_path="reports"
    ),
    "history": st.Page(
        act.page_history, title=t("nav_history"), icon=":material/monitoring:", url_path="history"
    ),
    "method": st.Page(
        act.page_methodology, title=t("nav_method"), icon=":material/menu_book:", url_path="methodology"
    ),
}
ss["_pages"] = pages

# ?demo=<sample> loads a sample dataset directly (used for demos and screenshots)
demo = st.query_params.get("demo")
if demo in SAMPLES and (ss.ds is None or ss.ds["name"] != demo):
    an.load_sample_into_session(demo)

nav = st.navigation(
    {
        t("sec_analyze"): [pages[k] for k in ("sources", "dashboard", "profile", "issues")],
        t("sec_act"): [pages[k] for k in ("rules", "cleaning", "assistant", "reports")],
        t("sec_govern"): [pages[k] for k in ("history", "method")],
    }
)

with st.sidebar:
    st.divider()
    ds, res = ss.ds, ss.result
    if ds is not None:
        score = (
            f"<br>{band_badge(res.scorecard.band)} <b>{res.scorecard.overall:.2f}</b> / 100" if res else ""
        )
        st.markdown(
            f"<div class='dp-side-card'><div style='opacity:.7'>{t('current_dataset')}</div>"
            f"<b>{ds['filename']}</b><br>{len(ds['df']):,} rows × {ds['df'].shape[1]} cols{score}</div>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"<div class='dp-side-card' style='opacity:.8'>{t('no_dataset')}</div>", unsafe_allow_html=True
        )
    ws_label = t("ws_demo") if ss.ws_mode == "demo" else f"{t('ws_private')} · {ss.ws_private[:6]}"
    st.caption(f"{t('workspace')}: {ws_label}")
    st.caption("AI: " + ("LLM enabled" if settings.llm_enabled else "offline mode (no API key)"))

nav.run()
