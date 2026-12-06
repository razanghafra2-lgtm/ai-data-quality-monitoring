"""PDF report (ReportLab Platypus)."""

from __future__ import annotations

import io
import re
from pathlib import Path
from xml.sax.saxutils import escape

import pandas as pd
from reportlab.graphics.charts.barcharts import HorizontalBarChart
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from ..engine import AssessmentResult
from .common import BRAND, METHODOLOGY, SEVERITY_COLORS, executive_summary

_FONT, _BOLD = "Helvetica", "Helvetica-Bold"
for regular, bold in [
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
]:
    if Path(regular).exists() and Path(bold).exists():
        try:
            pdfmetrics.registerFont(TTFont("DPSans", regular))
            pdfmetrics.registerFont(TTFont("DPSans-Bold", bold))
            _FONT, _BOLD = "DPSans", "DPSans-Bold"
            break
        except Exception:  # noqa: S110  # pragma: no cover - fall back to built-in fonts
            pass


def _styles():
    ss = getSampleStyleSheet()
    base = ParagraphStyle(
        "base", parent=ss["Normal"], fontName=_FONT, fontSize=9.2, leading=13, alignment=TA_LEFT, spaceAfter=4
    )
    return {
        "base": base,
        "small": ParagraphStyle("small", parent=base, fontSize=7.6, leading=10),
        "h1": ParagraphStyle(
            "h1", parent=base, fontName=_BOLD, fontSize=20, leading=24, textColor=colors.HexColor(BRAND)
        ),
        "h2": ParagraphStyle(
            "h2",
            parent=base,
            fontName=_BOLD,
            fontSize=13,
            leading=17,
            spaceBefore=10,
            spaceAfter=5,
            textColor=colors.HexColor("#191919"),
        ),
        "kpi": ParagraphStyle("kpi", parent=base, fontName=_BOLD, fontSize=17, leading=20),
        "kpil": ParagraphStyle("kpil", parent=base, fontSize=7.8, textColor=colors.HexColor("#666666")),
        "cell": ParagraphStyle("cell", parent=base, fontSize=7.6, leading=9.6),
        "cellb": ParagraphStyle(
            "cellb", parent=base, fontName=_BOLD, fontSize=7.6, leading=9.6, textColor=colors.white
        ),
    }


_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")


def _shape(text: str) -> str:
    """Make Arabic readable in the PDF: join letters into their contextual forms and order
    right-to-left runs for display. ReportLab does neither by itself, so without this Arabic
    column names and values print as disconnected letters in reverse order. The text keeps a
    left-to-right base direction because the report itself is in English."""
    text = str(text)
    if not _ARABIC.search(text):
        return text
    try:
        import arabic_reshaper
        from bidi import get_display
    except ImportError:  # pragma: no cover - optional dependency missing: print unshaped
        return text
    return get_display(arabic_reshaper.reshape(text), base_dir="L")


def _p(text, style):
    return Paragraph(escape(_shape(text)), style)


def _dimension_chart(result: AssessmentResult) -> Drawing:
    dims = [(d.title(), ds.score) for d, ds in result.scorecard.dimensions.items() if ds.assessed]
    d = Drawing(170 * mm, 14 * mm + 9 * mm * len(dims))
    bc = HorizontalBarChart()
    bc.x, bc.y = 30 * mm, 8 * mm
    bc.width, bc.height = 125 * mm, 9 * mm * len(dims)
    bc.data = [[s for _, s in reversed(dims)]]
    bc.categoryAxis.categoryNames = [n for n, _ in reversed(dims)]
    bc.categoryAxis.labels.fontName = _FONT
    bc.categoryAxis.labels.fontSize = 8
    lo = max(0, min(s for _, s in dims) // 5 * 5 - 5)
    bc.valueAxis.valueMin, bc.valueAxis.valueMax = lo, 100
    bc.valueAxis.valueStep = 5 if lo >= 70 else 10
    bc.valueAxis.labels.fontName = _FONT
    bc.valueAxis.labels.fontSize = 7
    bc.valueAxis.visibleGrid = True
    bc.valueAxis.gridStrokeColor = colors.HexColor("#e6e6e6")
    bc.bars[0].fillColor = colors.HexColor(BRAND)
    bc.bars[0].strokeColor = None
    bc.barLabelFormat = "%.2f"
    bc.barLabels.fontName = _FONT
    bc.barLabels.fontSize = 7.5
    bc.barLabels.nudge = 12
    d.add(bc)
    d.add(
        String(
            30 * mm,
            1 * mm,
            f"Axis starts at {lo:.0f} to make differences visible.",
            fontName=_FONT,
            fontSize=6.5,
            fillColor=colors.HexColor("#666666"),
        )
    )
    return d


def _footer(canvas, doc, result: AssessmentResult):
    canvas.saveState()
    canvas.setFont(_FONT, 7)
    canvas.setFillColor(colors.HexColor("#666666"))
    canvas.drawString(
        15 * mm,
        10 * mm,
        f"DataPulse · {_shape(result.dataset_name)} · assessed "
        f"{result.created_at.strftime('%Y-%m-%d %H:%M UTC')}",
    )
    canvas.drawRightString(A4[0] - 15 * mm, 10 * mm, f"Page {doc.page}")
    canvas.setStrokeColor(colors.HexColor(BRAND))
    canvas.setLineWidth(2)
    canvas.line(15 * mm, A4[1] - 12 * mm, A4[0] - 15 * mm, A4[1] - 12 * mm)
    canvas.restoreState()


def build_pdf(
    result: AssessmentResult, cleaning_log: pd.DataFrame | None = None, max_issues: int = 30
) -> bytes:
    st = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=18 * mm,
        bottomMargin=16 * mm,
        title=f"Data Quality Report - {result.dataset_name}",
        author="DataPulse",
    )
    sc, sev = result.scorecard, result.severity_counts()
    story = [
        _p("Data Quality Assessment Report", st["h1"]),
        _p(
            f"Dataset: {result.dataset_name}   ·   {result.n_rows:,} records × {result.n_cols} columns   ·   "
            f"reference date {result.as_of.date().isoformat()}   ·   generated "
            f"{result.created_at.strftime('%Y-%m-%d %H:%M UTC')}",
            st["small"],
        ),
        Spacer(1, 6 * mm),
    ]
    kpis = [
        ("Overall score", f"{sc.overall:.2f}"),
        ("Rating", sc.band),
        ("Records without issues", f"{result.clean_record_rate:.1f}%"),
        ("Findings", str(len(result.issues))),
        ("Critical", str(sev["Critical"])),
        ("High", str(sev["High"])),
    ]
    kt = Table(
        [[_p(v, st["kpi"]) for _, v in kpis], [_p(k, st["kpil"]) for k, _ in kpis]], colWidths=[30 * mm] * 6
    )
    kt.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f4f7fb")),
                ("LINEABOVE", (0, 0), (-1, 0), 2, colors.HexColor(BRAND)),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story += [kt, Spacer(1, 4 * mm), _p("Executive summary", st["h2"])]
    story += [_p(p, st["base"]) for p in executive_summary(result)]
    story += [Spacer(1, 2 * mm), _p("Quality dimensions", st["h2"]), _dimension_chart(result)]

    rows = [["Dimension", "Score", "Passed / evaluated", "Weight (eff.)", "Points"]]
    for d, ds in sc.dimensions.items():
        rows.append(
            [
                d.title(),
                f"{ds.score:.2f}" if ds.assessed else "Not assessed",
                f"{ds.evaluated - ds.failed:,} / {ds.evaluated:,}" if ds.assessed else "—",
                f"{ds.weight:.2f} ({ds.effective_weight:.3f})",
                f"{ds.contribution:.2f}" if ds.assessed else "—",
            ]
        )
    t = Table(
        [[_p(c, st["cell"]) for c in r] for r in rows],
        colWidths=[32 * mm, 26 * mm, 44 * mm, 36 * mm, 24 * mm],
        repeatRows=1,
    )
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e9eef6")),
                ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#d9d9d9")),
            ]
        )
    )
    story += [t]
    if sc.gated:
        story.append(
            _p(f"Critical-issue gate applied: the score alone would rate '{sc.raw_band}'.", st["small"])
        )

    story += [
        PageBreak(),
        _p("Detected issues (prioritised)", st["h2"]),
        _p(
            "Severity combines defect type, column criticality and prevalence. 'Review' marks suspected or "
            "heuristic findings that need business confirmation and do not reduce the score.",
            st["small"],
        ),
        Spacer(1, 2 * mm),
    ]
    rows = [["Severity", "Issue", "Dimension", "Rows affected", "Detection", "Status"]]
    styles = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e9eef6")),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#d9d9d9")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    for r, i in enumerate(result.issues[:max_issues], 1):
        rows.append(
            [
                i.severity,
                i.title,
                i.dimension,
                "column-level" if i.column_level else f"{i.affected_count:,} ({i.affected_pct:.2f}%)",
                i.detection,
                "Confirmed" if i.scored and not i.needs_business_context else "Review",
            ]
        )
        styles.append(("BACKGROUND", (0, r), (0, r), colors.HexColor(SEVERITY_COLORS[i.severity])))
    table = Table(
        [
            [_p(c, st["cellb"] if (ri > 0 and ci == 0) else st["cell"]) for ci, c in enumerate(r)]
            for ri, r in enumerate(rows)
        ],
        colWidths=[17 * mm, 72 * mm, 23 * mm, 27 * mm, 22 * mm, 19 * mm],
        repeatRows=1,
    )
    table.setStyle(TableStyle(styles))
    story.append(table)
    if len(result.issues) > max_issues:
        story.append(
            _p(
                f"{len(result.issues) - max_issues} further lower-priority findings are listed in the Excel "
                "report.",
                st["small"],
            )
        )

    story += [PageBreak(), _p("Recommendations", st["h2"])]
    for n, i in enumerate([i for i in result.issues if i.recommendation][:12], 1):
        story.append(
            KeepTogether(
                [
                    _p(
                        f"{n}. [{i.severity}] {i.title}",
                        ParagraphStyle("rt", parent=st["base"], fontName=_BOLD),
                    ),
                    _p(f"What we found: {i.description}", st["small"]),
                    _p(f"Why it matters: {i.why_it_matters}", st["small"]),
                    _p(f"Action: {i.recommendation}", st["small"]),
                    Spacer(1, 2.5 * mm),
                ]
            )
        )

    story.append(_p("Cleaning activities", st["h2"]))
    if cleaning_log is not None and len(cleaning_log):
        rows = [["Step", "Operation", "Column", "Cells changed", "Rows removed", "Rows flagged"]]
        rows += [
            [
                str(r.step),
                r.description,
                str(r.column or "—"),
                f"{r.cells_changed:,}",
                f"{r.rows_removed:,}",
                f"{r.rows_flagged:,}",
            ]
            for r in cleaning_log.itertuples()
        ]
        ct = Table(
            [[_p(c, st["cell"]) for c in r] for r in rows],
            colWidths=[11 * mm, 70 * mm, 35 * mm, 22 * mm, 21 * mm, 21 * mm],
            repeatRows=1,
        )
        ct.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e9eef6")),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#d9d9d9")),
                ]
            )
        )
        story += [
            ct,
            _p("All transformations were applied to a copy; the original dataset is unchanged.", st["small"]),
        ]
    else:
        story.append(
            _p("No cleaning was applied in this session. The original dataset is unchanged.", st["base"])
        )

    story += [_p("Methodology", st["h2"])] + [_p(f"• {m}", st["small"]) for m in METHODOLOGY]
    if result.notes:
        story += [_p("Skipped checks and notes", st["h2"])] + [
            _p(f"• {n}", st["small"]) for n in result.notes
        ]
    doc.build(
        story, onFirstPage=lambda c, d: _footer(c, d, result), onLaterPages=lambda c, d: _footer(c, d, result)
    )
    return buf.getvalue()
