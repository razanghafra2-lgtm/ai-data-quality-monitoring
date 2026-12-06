"""Assistant: offline grounding, number verification, PII handling, LLM failure fallback."""

import json
from types import SimpleNamespace

import pytest

from datapulse import assistant as A
from datapulse.config import settings


@pytest.fixture(scope="module")
def ctx(configured):
    return A.build_context(configured["customers"][1])


def test_context_contains_no_raw_emails(ctx, configured):
    ds, _ = configured["customers"]
    blob = json.dumps(ctx)
    raw_emails = [e for e in ds.df["email"].dropna().head(500) if "@" in e]
    assert not any(e in blob for e in raw_emails)


@pytest.mark.parametrize(
    "q",
    [
        "Why is my score low?",
        "What should I fix first?",
        "Summarise for management",
        "Explain the anomalies",
        "Tell me about annual_income",
        "لماذا الدرجة منخفضة؟",
    ],
)
def test_fallback_answers_are_grounded(ctx, q):
    text = A.FallbackAssistant(ctx).answer(q)
    assert len(text) > 40
    assert A.verify_grounding(text, ctx) == []


def test_verify_grounding_flags_invented_numbers(ctx):
    bad = "Your score is 63.42 and 1,234,567 rows are broken."
    assert set(A.verify_grounding(bad, ctx)) == {"63.42", "1,234,567"}
    good = f"Your score is {ctx['overall_score']}."
    assert A.verify_grounding(good, ctx) == []


def test_offline_mode_when_no_key(ctx, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = A.DataQualityAssistant(ctx).ask("What should I fix first?")
    assert r.mode == "fallback" and "Offline" in r.notice


class _FakeMessages:
    def __init__(self, response=None, exc=None):
        self.response, self.exc, self.calls = response, exc, []

    def create(self, **kw):
        self.calls.append(kw)
        if self.exc:
            raise self.exc
        return self.response


def _assistant_with(ctx, monkeypatch, messages):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("DATAPULSE_DISABLE_LLM", "0")
    a = A.DataQualityAssistant(ctx)
    a._client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    return a


def test_llm_path_sends_grounded_context_and_verifies(ctx, monkeypatch):
    resp = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=f"Score {ctx['overall_score']}; also 8,888,888 rows.")],
    )
    msgs = _FakeMessages(resp)
    a = _assistant_with(ctx, monkeypatch, msgs)
    assert a.llm_available
    r = a.ask("Why is my score low?")
    assert r.mode == "llm" and r.unverified_numbers == ["8,888,888"]
    call = msgs.calls[0]
    assert call["model"] == settings.llm_model
    assert "<assessment_results>" in call["system"][1]["text"]
    assert call["messages"][-1] == {"role": "user", "content": "Why is my score low?"}


def test_llm_refusal_falls_back(ctx, monkeypatch):
    resp = SimpleNamespace(stop_reason="refusal", content=[])
    r = _assistant_with(ctx, monkeypatch, _FakeMessages(resp)).ask("Summarise")
    assert r.mode == "fallback" and "unavailable" in r.notice


def test_llm_error_falls_back(ctx, monkeypatch):
    import anthropic
    import httpx2 as httpx

    exc = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))
    r = _assistant_with(ctx, monkeypatch, _FakeMessages(exc=exc)).ask("Summarise")
    assert r.mode == "fallback" and "could not be reached" in r.notice


def test_log_redaction():
    import logging

    from datapulse.logging_setup import RedactingFilter

    rec = logging.LogRecord("x", logging.INFO, "", 0, "key sk-ant-abc123XYZ user bob@corp.com", None, None)
    RedactingFilter().filter(rec)
    msg = rec.getMessage()
    assert "sk-ant-abc123XYZ" not in msg and "bob@corp.com" not in msg
