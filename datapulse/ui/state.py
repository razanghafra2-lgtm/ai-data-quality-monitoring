"""Session state helpers. Everything user-specific lives in ``st.session_state`` (per browser
session), and everything persisted is keyed by the session's workspace id."""

from __future__ import annotations

import uuid

import pandas as pd
import streamlit as st

from ..config import DEFAULT_WEIGHTS
from ..engine import assess
from ..logging_setup import get_logger
from ..rules import RuleSet
from ..storage import repository as repo
from .i18n import translate

log = get_logger("ui")
DEMO_WORKSPACE = "demo"


def init() -> None:
    ss = st.session_state
    ss.setdefault("ws_private", uuid.uuid4().hex[:12])
    ss.setdefault("ws_mode", "private")
    ss.setdefault("lang", "en")
    ss.setdefault("ds", None)
    ss.setdefault("user_rules", None)
    ss.setdefault("rules_yaml", "")
    ss.setdefault("refs", {})
    ss.setdefault("weights", dict(DEFAULT_WEIGHTS))
    ss.setdefault("result", None)
    ss.setdefault("assessment_id", None)
    ss.setdefault("cleaning", None)
    ss.setdefault("chat", [])


def t(key: str, **kw) -> str:
    return translate(key, st.session_state.get("lang", "en"), **kw)


def lang() -> str:
    return st.session_state.get("lang", "en")


def workspace_id() -> str:
    return DEMO_WORKSPACE if st.session_state.ws_mode == "demo" else st.session_state.ws_private


def set_dataset(
    name: str,
    filename: str,
    sha256: str,
    size: int,
    df: pd.DataFrame,
    source: str,
    rules: RuleSet | None,
    refs: dict,
    rules_yaml: str = "",
) -> None:
    ss = st.session_state
    ss.ds = {"name": name, "filename": filename, "sha256": sha256, "size": size, "df": df, "source": source}
    ss.user_rules = rules
    ss.rules_yaml = rules_yaml or (rules.to_yaml() if rules else "")
    ss.refs = refs
    ss.result = None
    ss.cleaning = None
    ss.chat = []


def run_assessment(label: str = "original") -> None:
    ss = st.session_state
    ds = ss.ds
    ws = workspace_id()
    prev = repo.previous_column_profiles(ws, ds["name"])
    result = assess(ds["df"], ds["name"], ss.user_rules, ss.refs, weights=ss.weights, previous_columns=prev)
    ss.result = result
    try:
        ss.assessment_id = repo.save_assessment(
            result, ws, ds["filename"], ds["sha256"], ds["size"], label=label
        )
    except Exception as exc:  # persistence must not block analysis
        log.error("Could not persist assessment: %s", type(exc).__name__)
        ss.assessment_id = None
    ss.cleaning = None
    ss.chat = []


def history() -> pd.DataFrame:
    ss = st.session_state
    if not ss.ds:
        return pd.DataFrame()
    try:
        return repo.history(workspace_id(), ss.ds["name"])
    except Exception:
        return pd.DataFrame()
