"""AI data-quality assistant, grounded in computed results.

How hallucinations are prevented
--------------------------------
1. **Grounding context.** The model never sees the raw dataset. It receives a compact
   JSON document produced by ``build_context`` - scores, the score explanation, the
   prioritised issues, column summaries, trend and cleaning history - i.e. only facts
   the platform computed. PII example values are masked before they leave the process.
2. **Instructions.** The system prompt requires every number to come from the context,
   requires the model to say when something is not in the results, and to label
   statistical anomalies as *suspected*.
3. **Verification.** ``verify_grounding`` extracts every number from the answer and
   checks it against the numbers in the context (with rounding tolerance). Unmatched
   figures are shown to the user as a warning.
4. **Fallback.** Without an API key (or on any API error) a deterministic, template-
   based assistant answers the same questions directly from the results - it cannot
   hallucinate because it only formats computed values.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from .config import settings
from .engine import AssessmentResult
from .logging_setup import get_logger

log = get_logger("assistant")

SYSTEM_PROMPT = """You are DataPulse Assistant, a data-quality analyst embedded in a data-quality monitoring platform.

You answer questions about ONE dataset assessment. The platform's computed results are provided as JSON inside
<assessment_results>. They are the only source of truth.

Rules:
- Use only facts and numbers that appear in <assessment_results>. Copy numbers exactly as given (you may round
  percentages to one decimal). Never estimate, extrapolate or invent statistics, columns, issues or causes.
- If the answer is not in the results, say so plainly ("The assessment does not contain ...") and, if useful,
  suggest which rule or reference data would let the platform measure it.
- Findings with "scored": false or "needs_business_context": true are suspected or heuristic, not confirmed
  errors. Say so when you mention them.
- A dimension with score null was NOT assessed (no rule or reference data); never describe it as good or bad.
- When explaining the score, use the "score_explanation" lines: dimension pass rates, weights and contributions,
  and the critical-issue gate if present.
- When recommending fixes, prioritise by severity then affected percentage, and reuse the recommendation text
  from the issues. Mention when a fix needs confirmation from the data owner.
- Be concise and structured: short paragraphs or bullet lists, column names in `code` style. For a management
  summary, avoid jargon and lead with the business impact.
- Answer in the language the user writes in (English or Arabic)."""


def build_context(
    result: AssessmentResult,
    history=None,
    cleaning_log=None,
    max_issues: int = 30,
    include_examples: bool = True,
) -> dict:
    sc = result.scorecard
    issues = []
    for i in result.issues[:max_issues]:
        d = i.to_dict(max_rows=0)
        d.pop("row_index_sample", None)
        d.pop("id", None)
        d["affected_pct"] = round(i.affected_pct, 2)
        if not include_examples:
            d["evidence"] = {
                k: v
                for k, v in d["evidence"].items()
                if k not in ("examples", "top_invalid", "variants", "suggested_mapping", "tokens")
            }
        issues.append(d)
    cols = result.column_summary().head(25).to_dict(orient="records")
    ctx = {
        "dataset": {
            "name": result.dataset_name,
            "rows": result.n_rows,
            "columns": result.n_cols,
            "assessment_date": result.as_of.date().isoformat(),
            "assessed_at": result.created_at.isoformat(timespec="seconds"),
            "references_used": result.references_used,
        },
        "overall_score": sc.overall,
        "quality_band": sc.band,
        "band_before_gate": sc.raw_band,
        "critical_gate_applied": sc.gated,
        "records_without_issues_pct": result.clean_record_rate,
        "band_thresholds": "Excellent >= 99, Good >= 95, Fair >= 90, Poor < 90; capped at Fair if any Critical issue",
        "dimension_scores": {
            d: {
                "score": ds.score,
                "failed_units": ds.failed,
                "evaluated_units": ds.evaluated,
                "weight": ds.weight,
                "effective_weight": round(ds.effective_weight, 4),
                "contribution_points": round(ds.contribution, 2),
                "points_lost": round(ds.effective_weight * (100 - ds.score), 2) if ds.assessed else None,
                "formula": ds.formula,
            }
            for d, ds in sc.dimensions.items()
        },
        "score_explanation": sc.explanation,
        "severity_counts": result.severity_counts(),
        "issues_total": len(result.issues),
        "issues_prioritised": issues,
        "column_summary": cols,
        "skipped_checks_and_notes": result.notes,
    }
    if history is not None and len(history) > 1:
        h = history.tail(10)
        ctx["score_history"] = [
            {
                "date": str(r.created_at)[:10],
                "label": r.label,
                "score": r.score,
                "band": r.band,
                "issues": int(r.issues),
            }
            for r in h.itertuples()
        ]
    if cleaning_log is not None and len(cleaning_log):
        ctx["cleaning_applied"] = cleaning_log.to_dict(orient="records")
    return json.loads(json.dumps(ctx, default=str))


# ------------------------------------------------------------------ grounding check --
_NUM = re.compile(r"(?<![\w`])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w`])-?\d+(?:\.\d+)?")


def _numbers_in(obj, out: set[float]) -> set[float]:
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, str):
        for m in _NUM.findall(obj):
            try:
                out.add(float(m.replace(",", "")))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _numbers_in(k, out)
            _numbers_in(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _numbers_in(v, out)
    return out


def verify_grounding(answer: str, context: dict) -> list[str]:
    """Return numbers in ``answer`` that cannot be matched to any number in ``context``."""
    known = _numbers_in(context, set())
    # derived values a faithful answer may legitimately contain
    derived = {round(100 - k, 2) for k in known if 0 <= k <= 100}
    known |= derived
    unverified = []
    text = re.sub(r"`[^`]*`", " ", answer)  # code spans are column names, not statistics
    for m in _NUM.finditer(text):
        raw = m.group(0)
        v = float(raw.replace(",", ""))
        if abs(v) <= 10 and float(v).is_integer():
            continue  # list numbering, "top 3", small counts of items
        if any(abs(v - k) <= max(0.051, 0.005 * abs(k)) for k in known):
            continue
        unverified.append(raw)
    return sorted(set(unverified))


# --------------------------------------------------------------- fallback assistant --
def _sev_icon(s: str) -> str:
    return {"Critical": "🔴", "High": "🟠", "Medium": "🟡", "Low": "⚪"}.get(s, "•")


def _issue_line(i: dict) -> str:
    tag = (
        " *(suspected — confirm with data owner)*" if (not i["scored"] or i["needs_business_context"]) else ""
    )
    count = (
        "column-level finding"
        if i.get("column_level")
        else f"{i['affected_count']:,} rows ({i['affected_pct']:.2f}%)"
    )
    return f"{_sev_icon(i['severity'])} **{i['severity']}** — {i['title']}: {count}{tag}"


class FallbackAssistant:
    """Deterministic answers built only from computed results (no LLM)."""

    INTENTS = [
        ("summary", r"summar|management|executive|overview|brief|ملخص|الإدارة"),
        (
            "why_score",
            r"why.*(score|low|poor|fair)|score.*(low|why|explain|calculat)|how.*score|لماذا|الدرجة",
        ),
        ("fix_first", r"fix first|priorit|first|start|most important|urgent|أولوي|أولا"),
        ("columns", r"column|field|attribute|worst|problematic|عمود|أعمدة"),
        ("completeness", r"complet|missing|null|empty|blank|مفقود|اكتمال"),
        ("anomalies", r"anomal|outlier|unusual|strange|suspicious|isolation|شاذ"),
        ("duplicates", r"duplicat|unique|uniqueness|repeated|تكرار"),
        ("trend", r"trend|history|previous|improv|over time|change|تطور"),
        ("cleaning", r"clean|transform|fix.*data|correct|تنظيف"),
        ("validity", r"valid|format|range|invalid"),
        ("consistency", r"consisten|rule|referential|orphan|mapping"),
        ("accuracy", r"accura|reference|correct value"),
        ("timeliness", r"timel|fresh|stale|outdated|recent"),
    ]

    def __init__(self, context: dict):
        self.c = context

    def answer(self, question: str) -> str:
        q = question.lower()
        for col in [r["column"] for r in self.c["column_summary"]]:
            if re.search(rf"\b{re.escape(col.lower())}\b", q):
                return self._column(col)
        for intent, rx in self.INTENTS:
            if re.search(rx, q):
                return getattr(self, f"_{intent}", self._dimension_answer(intent))()
        return (
            self._summary() + "\n\n_Try asking: “Why is my score low?”, “What should I fix first?”, "
            "“Explain the anomalies”, or ask about a specific column._"
        )

    def _dimension_answer(self, dim):
        def f():
            d = self.c["dimension_scores"].get(dim)
            if not d or d["score"] is None:
                return (
                    f"**{dim.title()}** was not assessed for this dataset - no applicable rule or reference data "
                    "was configured, so the platform cannot measure it."
                    + (
                        " Add an accuracy rule with a trusted reference dataset (e.g. a product master) to "
                        "measure it."
                        if dim == "accuracy"
                        else " Add a freshness rule (timestamp column + maximum age) to measure it."
                        if dim == "timeliness"
                        else ""
                    )
                )
            items = [i for i in self.c["issues_prioritised"] if i["dimension"] == dim]
            lines = [
                f"**{dim.title()}: {d['score']:.2f}/100** — {d['evaluated_units'] - d['failed_units']:,} of "
                f"{d['evaluated_units']:,} evaluated units passed (formula: {d['formula']})."
            ]
            lines += [f"- {_issue_line(i)}" for i in items[:8]] or ["- No issues found in this dimension."]
            return "\n".join(lines)

        return f

    def _summary(self) -> str:
        c = self.c
        ds, sev = c["dataset"], c["severity_counts"]
        assessed = {k: v for k, v in c["dimension_scores"].items() if v["score"] is not None}
        worst = sorted(assessed.items(), key=lambda kv: kv[1]["score"])[:2]
        top = [i for i in c["issues_prioritised"] if i["scored"]][:3]
        gate = (
            " The rating is capped at *Fair* because critical issues were found."
            if c["critical_gate_applied"]
            else ""
        )
        lines = [
            f"### Data quality summary — `{ds['name']}`",
            f"**Overall score: {c['overall_score']:.2f}/100 ({c['quality_band']}).**{gate}",
            f"- {ds['rows']:,} records and {ds['columns']} columns were assessed on {ds['assessment_date']}.",
            f"- {c['records_without_issues_pct']:.2f}% of records have no confirmed issue and can be used as-is.",
            f"- {c['issues_total']} findings: {sev['Critical']} critical, {sev['High']} high, {sev['Medium']} medium, "
            f"{sev['Low']} low.",
            "- Weakest dimensions: " + ", ".join(f"{k} ({v['score']:.2f})" for k, v in worst) + ".",
        ]
        na = [k for k, v in c["dimension_scores"].items() if v["score"] is None]
        if na:
            lines.append(f"- Not assessed (no rule/reference data): {', '.join(na)}.")
        if top:
            lines.append("\n**Top priorities**")
            lines += [f"{n}. {_issue_line(i)}. {i['recommendation']}" for n, i in enumerate(top, 1)]
        return "\n".join(lines)

    def _why_score(self) -> str:
        c = self.c
        lines = [
            f"The overall score is **{c['overall_score']:.2f}** ({c['quality_band']}). It is the weighted mean of "
            "the assessed dimension pass rates:",
            "",
        ]
        lines += [f"- {e}" for e in c["score_explanation"]]
        assessed = {k: v for k, v in c["dimension_scores"].items() if v["score"] is not None}
        lost = sorted(((k, v["points_lost"]) for k, v in assessed.items()), key=lambda kv: -kv[1])
        lines += ["", "**Where the points are lost** (effective weight × (100 − score)):"]
        lines += [f"- {k}: {pts:.2f} points" for k, pts in lost if pts > 0]
        drivers = [i for i in c["issues_prioritised"] if i["scored"]][:4]
        if drivers:
            lines += ["", "**Main drivers:**"] + [f"- {_issue_line(i)}" for i in drivers]
        return "\n".join(lines)

    def _fix_first(self) -> str:
        items = [i for i in self.c["issues_prioritised"]][:6]
        if not items:
            return "No issues were detected — nothing to fix."
        lines = ["Recommended fix order (severity first, then share of rows affected):", ""]
        for n, i in enumerate(items, 1):
            lines.append(
                f"{n}. {_issue_line(i)}\n   - *Why it matters:* {i['why_it_matters']}\n   - *Action:* "
                f"{i['recommendation']}"
            )
        return "\n".join(lines)

    def _columns(self) -> str:
        cols = [r for r in self.c["column_summary"] if r["issues"] > 0][:6]
        if not cols:
            return "No column has detected issues."
        lines = [
            "Columns ranked by problem score (severity-weighted, scaled by share of rows affected):",
            "",
            "| Column | Type | Missing % | Issues | Worst severity |",
            "|---|---|---|---|---|",
        ]
        lines += [
            f"| `{r['column']}` | {r['type']} | {r['missing_pct']:.2f} | {r['issues']} | {r['worst_severity']} |"
            for r in cols
        ]
        return "\n".join(lines)

    def _column(self, col: str) -> str:
        r = next(x for x in self.c["column_summary"] if x["column"] == col)
        items = [i for i in self.c["issues_prioritised"] if i["column"] == col]
        lines = [
            f"**`{col}`** — type *{r['type']}*, {r['missing_pct']:.2f}% missing, {r['unique_values']:,} distinct "
            f"values, {r['issues']} finding(s)."
        ]
        for i in items:
            lines.append(f"- {_issue_line(i)}. {i['description']} → {i['recommendation']}")
        return "\n".join(lines)

    def _completeness(self) -> str:
        base = self._dimension_answer("completeness")()
        return base + (
            "\n\n**How to improve completeness:** make critical fields mandatory at the point of entry, "
            "convert placeholder tokens (e.g. 'N/A') to real nulls so they are visible, and only impute "
            "non-identifying analytical fields (median for skewed numbers, mode/'Unknown' for categories)."
        )

    def _anomalies(self) -> str:
        items = [i for i in self.c["issues_prioritised"] if i["dimension"] in ("anomaly", "monitoring")]
        if not items:
            return "No statistical or machine-learning anomalies were detected."
        lines = [
            "These findings are **suspected** — statistically unusual, not proven errors. They do not lower the "
            "score; review them with the data owner:",
            "",
        ]
        for i in items:
            lines.append(f"- {_issue_line(i)}\n  {i['description']}")
        return "\n".join(lines)

    def _duplicates(self) -> str:
        return self._dimension_answer("uniqueness")()

    def _trend(self) -> str:
        h = self.c.get("score_history")
        if not h:
            return (
                "Only one assessment exists for this dataset, so there is no trend yet. Re-run the assessment "
                "after the next data load to start tracking changes."
            )
        first, last = h[0], h[-1]
        lines = [
            f"Score moved from **{first['score']:.2f}** ({first['date']}) to **{last['score']:.2f}** "
            f"({last['date']}) across {len(h)} assessments:"
        ]
        lines += [
            f"- {x['date']} · {x['label']}: {x['score']:.2f} ({x['band']}), {x['issues']} issues" for x in h
        ]
        return "\n".join(lines)

    def _cleaning(self) -> str:
        cl = self.c.get("cleaning_applied")
        fixes = [i for i in self.c["issues_prioritised"] if i.get("fix_operation")][:6]
        if cl:
            lines = ["Cleaning steps applied to the working copy (original unchanged):"]
            lines += [
                f"- {s['description']} on `{s['column']}`: {s['cells_changed']} cells changed, "
                f"{s['rows_removed']} rows removed, {s['rows_flagged']} rows flagged"
                for s in cl
            ]
            return "\n".join(lines)
        lines = ["No cleaning has been applied yet. Suggested steps (preview them on the Cleaning page):"]
        lines += [f"- {i['title']} → {i['recommendation']}" for i in fixes]
        return "\n".join(lines)


# ------------------------------------------------------------------- LLM assistant --
@dataclass
class AssistantReply:
    text: str
    mode: str  # "llm" | "fallback"
    unverified_numbers: list[str] = field(default_factory=list)
    notice: str = ""


class DataQualityAssistant:
    def __init__(self, context: dict):
        self.context = context
        self.fallback = FallbackAssistant(context)
        self._client = None

    @property
    def llm_available(self) -> bool:
        return settings.llm_enabled

    def _get_client(self):
        if self._client is None:
            import anthropic

            # the key is read from ANTHROPIC_API_KEY by the SDK; it is never logged or stored
            self._client = anthropic.Anthropic(timeout=settings.llm_timeout_s, max_retries=2)
        return self._client

    def ask(self, question: str, history: list[dict] | None = None) -> AssistantReply:
        question = (question or "").strip()[:2000]
        if not question:
            return AssistantReply("Please type a question.", "fallback")
        if not self.llm_available:
            return AssistantReply(
                self.fallback.answer(question),
                "fallback",
                notice="Offline mode: answers are generated directly from computed results "
                "(set ANTHROPIC_API_KEY to enable the LLM).",
            )
        try:
            text = self._ask_llm(question, history or [])
            return AssistantReply(text, "llm", verify_grounding(text, self.context))
        except Exception as exc:  # any API problem -> safe deterministic answer
            import anthropic

            reason = type(exc).__name__
            if isinstance(exc, anthropic.AuthenticationError):
                reason = "the API key was rejected"
            elif isinstance(exc, anthropic.RateLimitError):
                reason = "the API rate limit was reached"
            elif isinstance(exc, anthropic.APIConnectionError):
                reason = "the API could not be reached"
            elif isinstance(exc, anthropic.APIStatusError):
                reason = f"the API returned status {exc.status_code}"
            log.warning("LLM call failed (%s); using fallback", type(exc).__name__)
            return AssistantReply(
                self.fallback.answer(question),
                "fallback",
                notice=f"The AI service is unavailable ({reason}); showing a computed answer instead.",
            )

    def _ask_llm(self, question: str, history: list[dict]) -> str:
        client = self._get_client()
        context_block = (
            "<assessment_results>\n"
            + json.dumps(self.context, ensure_ascii=False, indent=None)
            + "\n</assessment_results>"
        )
        messages = [
            {"role": m["role"], "content": m["content"]}
            for m in history[-8:]
            if m.get("role") in ("user", "assistant") and m.get("content")
        ]
        messages.append({"role": "user", "content": question})
        response = client.beta.messages.create(
            model=settings.llm_model,
            max_tokens=settings.llm_max_tokens,
            system=[
                {"type": "text", "text": SYSTEM_PROMPT},
                {"type": "text", "text": context_block, "cache_control": {"type": "ephemeral"}},
            ],
            messages=messages,
            output_config={"effort": os.getenv("DATAPULSE_LLM_EFFORT", "medium")},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("The model declined to answer")
        text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text").strip()
        if not text:
            raise RuntimeError("Empty response")
        return text
