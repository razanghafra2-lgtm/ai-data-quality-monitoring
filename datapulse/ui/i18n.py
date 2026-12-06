"""English / Arabic UI strings. Missing Arabic keys fall back to English.

Scope: navigation, headings, KPI labels, buttons and messages are translated.
Issue descriptions and recommendations are generated in English (documented limitation);
the AI assistant answers in Arabic when asked in Arabic.
"""

from __future__ import annotations

EN = {
    "app_name": "DataPulse",
    "tagline": "AI-powered data quality monitoring",
    "nav_sources": "Data Sources",
    "nav_dashboard": "Executive Dashboard",
    "nav_profile": "Data Profile",
    "nav_issues": "Issues & Insights",
    "nav_rules": "Rules & Scoring",
    "nav_cleaning": "Cleaning Studio",
    "nav_assistant": "AI Assistant",
    "nav_reports": "Reports",
    "nav_history": "History & Trends",
    "nav_method": "Methodology",
    "sec_analyze": "Analyze",
    "sec_act": "Act",
    "sec_govern": "Govern",
    "language": "Language",
    "workspace": "Workspace",
    "ws_private": "Private session",
    "ws_demo": "Demo (sample history)",
    "current_dataset": "Current dataset",
    "no_dataset": "No dataset loaded",
    "upload_title": "Bring your data",
    "upload_help": "CSV or Excel (.xlsx), up to {mb} MB. Files are validated "
    "before parsing and the original is never modified.",
    "upload_file": "Upload a dataset",
    "or_sample": "…or explore a sample business dataset",
    "load_sample": "Load sample",
    "rules_file": "Business rules (optional YAML)",
    "reference_files": "Reference data (optional)",
    "reference_help": "Trusted lists used for accuracy, domain "
    "and referential-integrity checks. Name each file as it is referenced in the rules (e.g. product_master.csv).",
    "run_assessment": "Run quality assessment",
    "assessing": "Profiling and assessing data…",
    "assessment_done": "Assessment complete",
    "preview": "Preview",
    "kpi_score": "Data Quality Score",
    "kpi_rating": "Rating",
    "kpi_records": "Records",
    "kpi_issues": "Issues found",
    "kpi_critical": "Critical issues",
    "kpi_completeness": "Completeness",
    "kpi_dup_rate": "Duplicate rate",
    "kpi_clean": "Clean records",
    "dimensions": "Quality dimensions",
    "severity_dist": "Issue severity",
    "problem_columns": "Most problematic columns",
    "issues_by_dim": "Affected rows by dimension",
    "trend": "Quality trend across assessments",
    "filters": "Filters",
    "f_dimension": "Dimension",
    "f_severity": "Severity",
    "f_detection": "Detection",
    "f_scored_only": "Confirmed issues only",
    "empty_title": "No assessment yet",
    "empty_body": "Load a dataset on the **Data Sources** page to see its quality "
    "score, issues and recommendations.",
    "go_sources": "Go to Data Sources",
    "not_assessed": "Not assessed",
    "why_matters": "Why it matters",
    "recommendation": "Recommended action",
    "evidence": "Evidence",
    "affected_rows": "Affected rows (sample)",
    "plan": "Cleaning plan",
    "preview_changes": "Preview changes",
    "apply_changes": "Apply to a copy",
    "download_csv": "Download cleaned CSV",
    "download_xlsx": "Download cleaned Excel",
    "download_log": "Download transformation log",
    "before": "Before",
    "after": "After",
    "ask_placeholder": "Ask about this dataset's quality…",
    "suggested": "Suggested questions",
    "download_pdf": "Download PDF report",
    "download_excel": "Download Excel report",
    "weights": "Dimension weights",
    "rerun": "Re-run assessment",
    "rules_yaml": "Rules (YAML)",
    "apply_rules": "Validate & apply rules",
}

AR = {
    "app_name": "داتا بلس",
    "tagline": "منصة ذكية لمراقبة جودة البيانات",
    "nav_sources": "مصادر البيانات",
    "nav_dashboard": "اللوحة التنفيذية",
    "nav_profile": "توصيف البيانات",
    "nav_issues": "المشكلات والرؤى",
    "nav_rules": "القواعد والتقييم",
    "nav_cleaning": "استوديو التنظيف",
    "nav_assistant": "المساعد الذكي",
    "nav_reports": "التقارير",
    "nav_history": "السجل والاتجاهات",
    "nav_method": "المنهجية",
    "sec_analyze": "التحليل",
    "sec_act": "الإجراءات",
    "sec_govern": "الحوكمة",
    "language": "اللغة",
    "workspace": "مساحة العمل",
    "ws_private": "جلسة خاصة",
    "ws_demo": "تجريبية (سجل العينات)",
    "current_dataset": "مجموعة البيانات الحالية",
    "no_dataset": "لم يتم تحميل بيانات",
    "upload_title": "أضف بياناتك",
    "upload_help": "ملفات CSV أو Excel ‏(.xlsx) حتى {mb} ميغابايت. يتم التحقق من "
    "الملف قبل قراءته ولا يتم تعديل الملف الأصلي أبداً.",
    "upload_file": "رفع مجموعة بيانات",
    "or_sample": "…أو استكشف مجموعة بيانات تجريبية",
    "load_sample": "تحميل العينة",
    "rules_file": "قواعد العمل (YAML اختياري)",
    "reference_files": "البيانات المرجعية (اختياري)",
    "reference_help": "قوائم موثوقة لفحوص الدقة والنطاق والتكامل المرجعي.",
    "run_assessment": "تشغيل تقييم الجودة",
    "assessing": "جارٍ توصيف البيانات وتقييمها…",
    "assessment_done": "اكتمل التقييم",
    "preview": "معاينة",
    "kpi_score": "مؤشر جودة البيانات",
    "kpi_rating": "التصنيف",
    "kpi_records": "السجلات المحللة",
    "kpi_issues": "المشكلات المكتشفة",
    "kpi_critical": "مشكلات حرجة",
    "kpi_completeness": "الاكتمال",
    "kpi_dup_rate": "نسبة التكرار",
    "kpi_clean": "سجلات بلا مشكلات",
    "dimensions": "أبعاد الجودة",
    "severity_dist": "خطورة المشكلات",
    "problem_columns": "الأعمدة الأكثر مشكلات",
    "issues_by_dim": "الصفوف المتأثرة حسب البعد",
    "trend": "اتجاه الجودة عبر التقييمات",
    "filters": "المرشحات",
    "f_dimension": "البعد",
    "f_severity": "الخطورة",
    "f_detection": "طريقة الاكتشاف",
    "f_scored_only": "المشكلات المؤكدة فقط",
    "empty_title": "لا يوجد تقييم بعد",
    "empty_body": "حمّل مجموعة بيانات من صفحة **مصادر البيانات** لعرض مؤشر الجودة والمشكلات والتوصيات.",
    "go_sources": "الانتقال إلى مصادر البيانات",
    "not_assessed": "لم يُقيَّم",
    "why_matters": "لماذا يهم",
    "recommendation": "الإجراء الموصى به",
    "evidence": "الأدلة",
    "affected_rows": "عينة من الصفوف المتأثرة",
    "plan": "خطة التنظيف",
    "preview_changes": "معاينة التغييرات",
    "apply_changes": "تطبيق على نسخة",
    "download_csv": "تنزيل CSV المنظف",
    "download_xlsx": "تنزيل Excel المنظف",
    "download_log": "تنزيل سجل التحويلات",
    "before": "قبل",
    "after": "بعد",
    "ask_placeholder": "اسأل عن جودة هذه البيانات…",
    "suggested": "أسئلة مقترحة",
    "download_pdf": "تنزيل تقرير PDF",
    "download_excel": "تنزيل تقرير Excel",
    "weights": "أوزان الأبعاد",
    "rerun": "إعادة التقييم",
    "rules_yaml": "القواعد (YAML)",
    "apply_rules": "التحقق من القواعد وتطبيقها",
}

DIMENSION_AR = {
    "completeness": "الاكتمال",
    "validity": "الصلاحية",
    "uniqueness": "التفرد",
    "consistency": "الاتساق",
    "accuracy": "الدقة",
    "timeliness": "الحداثة",
    "anomaly": "الشذوذ",
    "monitoring": "المراقبة",
}
SEVERITY_AR = {"Critical": "حرجة", "High": "عالية", "Medium": "متوسطة", "Low": "منخفضة"}
BAND_AR = {"Excellent": "ممتاز", "Good": "جيد", "Fair": "مقبول", "Poor": "ضعيف", "Not assessed": "لم يُقيَّم"}


def translate(key: str, lang: str = "en", **kw) -> str:
    table = AR if lang == "ar" else EN
    s = table.get(key) or EN.get(key, key)
    return s.format(**kw) if kw else s


def dim_label(d: str, lang: str) -> str:
    return DIMENSION_AR.get(d, d) if lang == "ar" else d.title()


def sev_label(s: str, lang: str) -> str:
    return SEVERITY_AR.get(s, s) if lang == "ar" else s


def band_label(b: str, lang: str) -> str:
    return BAND_AR.get(b, b) if lang == "ar" else b
