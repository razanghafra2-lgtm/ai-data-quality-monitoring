"""Render every page of the app headlessly (Streamlit AppTest) and click the main buttons."""

import dataclasses

import pytest
from streamlit.testing.v1 import AppTest

PAGES = [
    "page_sources",
    "page_dashboard",
    "page_profile",
    "page_issues",
    "page_rules",
    "page_cleaning",
    "page_assistant",
    "page_reports",
    "page_history",
    "page_methodology",
]


def _script(page: str, lang: str = "en"):
    import streamlit as st

    from datapulse.ui import pages_act, pages_analyze, state

    state.init()
    st.session_state.lang = lang
    if st.session_state.ds is None:
        pages_analyze.load_sample_into_session("customers")
    fn = getattr(pages_analyze, page, None) or getattr(pages_act, page)
    fn()


@pytest.fixture(autouse=True)
def isolated_db(monkeypatch, tmp_path):
    from datapulse.config import settings
    from datapulse.storage import repository

    monkeypatch.setattr(
        repository, "settings", dataclasses.replace(settings, database_url=f"sqlite:///{tmp_path / 'ui.db'}")
    )


def _run(page, lang="en"):
    at = AppTest.from_function(_script, args=(page, lang), default_timeout=120)
    at.run()
    return at


@pytest.mark.parametrize("page", PAGES)
def test_page_renders_without_exception(page):
    at = _run(page)
    assert not at.exception, at.exception


@pytest.mark.parametrize("page", ["page_dashboard", "page_issues"])
def test_page_renders_in_arabic(page):
    assert not _run(page, "ar").exception


def test_cleaning_apply_flow():
    at = _run("page_cleaning")
    [b for b in at.button if b.label == "Apply to a copy"][0].click().run()
    assert not at.exception
    c = at.session_state["cleaning"]
    assert c["after"] is not None
    assert c["after"].scorecard.overall > at.session_state["result"].scorecard.overall


def test_assistant_offline_question():
    at = _run("page_assistant")
    at.chat_input[0].set_value("What should I fix first?").run()
    assert not at.exception
    assert at.session_state["chat"][-1]["role"] == "assistant"


def test_rules_page_rejects_typo_without_crashing():
    at = _run("page_rules")
    at.text_area[0].set_value("dataset: customers\naccuracy: []\n").run()
    [b for b in at.button if "pply" in b.label][0].click().run()
    assert not at.exception
    assert any("Unknown rules section" in e.value for e in at.error)
