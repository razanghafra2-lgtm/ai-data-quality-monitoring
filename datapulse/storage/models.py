"""Relational schema (SQLAlchemy 2.0 ORM).

Design
------
* ``workspace_id`` on every top-level table isolates user sessions: every query in
  ``repository.py`` filters by it, so one browser session can never read another's history.
* Only *metadata and results* are stored (scores, issue summaries, column statistics),
  never the uploaded rows themselves. This keeps the database small and avoids
  persisting personal data.
* Portable types only (``JSON``, ``Text``, ``DateTime``), so the same models run on
  SQLite (default) and PostgreSQL (set ``DATAPULSE_DATABASE_URL=postgresql+psycopg://...``).

ER overview::

    datasets 1───* assessments 1───* issues
                        │ 1───* column_profiles
                        └ 1───* cleaning_runs
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    n_rows: Mapped[int] = mapped_column(Integer)
    n_cols: Mapped[int] = mapped_column(Integer)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    assessments: Mapped[list["Assessment"]] = relationship(back_populates="dataset", cascade="all, delete-orphan")
    __table_args__ = (Index("ix_dataset_ws_name", "workspace_id", "name"),)


class Assessment(Base):
    __tablename__ = "assessments"
    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    dataset_name: Mapped[str] = mapped_column(String(200))
    label: Mapped[str] = mapped_column(String(50), default="original")    # original | cleaned
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    as_of: Mapped[str] = mapped_column(String(10))
    overall_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    band: Mapped[str] = mapped_column(String(20))
    raw_band: Mapped[str] = mapped_column(String(20))
    gated: Mapped[bool] = mapped_column(Boolean, default=False)
    clean_record_rate: Mapped[float] = mapped_column(Float, default=0.0)
    n_rows: Mapped[int] = mapped_column(Integer)
    n_issues: Mapped[int] = mapped_column(Integer)
    n_critical: Mapped[int] = mapped_column(Integer)
    n_high: Mapped[int] = mapped_column(Integer)
    dimension_scores: Mapped[dict] = mapped_column(JSON)
    weights: Mapped[dict] = mapped_column(JSON)
    rules_yaml: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[list] = mapped_column(JSON, default=list)
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    dataset: Mapped[Dataset] = relationship(back_populates="assessments")
    issues: Mapped[list["IssueRecord"]] = relationship(back_populates="assessment", cascade="all, delete-orphan")
    columns: Mapped[list["ColumnProfileRecord"]] = relationship(cascade="all, delete-orphan")
    __table_args__ = (Index("ix_assess_ws_ds_time", "workspace_id", "dataset_name", "created_at"),)


class IssueRecord(Base):
    __tablename__ = "issues"
    id: Mapped[int] = mapped_column(primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    issue_key: Mapped[str] = mapped_column(String(16))
    check: Mapped[str] = mapped_column(String(50), index=True)
    title: Mapped[str] = mapped_column(String(300))
    dimension: Mapped[str] = mapped_column(String(30), index=True)
    column_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    severity: Mapped[str] = mapped_column(String(10), index=True)
    affected_count: Mapped[int] = mapped_column(Integer)
    evaluated_count: Mapped[int] = mapped_column(Integer)
    affected_pct: Mapped[float] = mapped_column(Float)
    detection: Mapped[str] = mapped_column(String(20))
    scored: Mapped[bool] = mapped_column(Boolean)
    needs_business_context: Mapped[bool] = mapped_column(Boolean)
    description: Mapped[str] = mapped_column(Text)
    recommendation: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict] = mapped_column(JSON)
    assessment: Mapped[Assessment] = relationship(back_populates="issues")


class ColumnProfileRecord(Base):
    __tablename__ = "column_profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    column_name: Mapped[str] = mapped_column(String(200))
    semantic_type: Mapped[str] = mapped_column(String(30))
    missing_pct: Mapped[float] = mapped_column(Float)
    n_unique: Mapped[int] = mapped_column(Integer)
    stats: Mapped[dict] = mapped_column(JSON)   # numeric deciles / top values (masked for PII) for drift


class CleaningRun(Base):
    __tablename__ = "cleaning_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    source_assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"))
    result_assessment_id: Mapped[int | None] = mapped_column(ForeignKey("assessments.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    operations: Mapped[list] = mapped_column(JSON)
    rows_before: Mapped[int] = mapped_column(Integer)
    rows_after: Mapped[int] = mapped_column(Integer)
    cells_changed: Mapped[int] = mapped_column(Integer)
    score_before: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_after: Mapped[float | None] = mapped_column(Float, nullable=True)
