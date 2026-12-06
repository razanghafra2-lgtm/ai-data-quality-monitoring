"""Data-access layer. All functions take a ``workspace_id`` and filter on it."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache

import pandas as pd
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from ..config import settings
from ..engine import AssessmentResult
from .models import Assessment, Base, CleaningRun, ColumnProfileRecord, Dataset, IssueRecord


@lru_cache(maxsize=4)
def get_engine(url: str | None = None) -> Engine:
    url = url or settings.database_url
    if url.startswith("sqlite:///"):
        from pathlib import Path

        Path(url.replace("sqlite:///", "")).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, future=True, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _):  # enforce FKs + better concurrency for the web app
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
    Base.metadata.create_all(engine)
    return engine


@contextmanager
def session_scope(url: str | None = None):
    session = sessionmaker(bind=get_engine(url), expire_on_commit=False)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def save_assessment(result: AssessmentResult, workspace_id: str, filename: str, sha256: str, size_bytes: int = 0,
                    label: str = "original", created_at: datetime | None = None, url: str | None = None,
                    dedupe: bool = True) -> int:
    """Persist an assessment. With ``dedupe`` an identical re-run (same file, rules and weights) is not stored
    twice, so reloading a dataset does not create fake history points."""
    sc = result.scorecard
    sev = result.severity_counts()
    rules_yaml = result.rules.to_yaml()
    with session_scope(url) as s:
        if dedupe:
            existing = s.scalar(
                select(Assessment.id).join(Dataset, Dataset.id == Assessment.dataset_id)
                .where(Assessment.workspace_id == workspace_id, Dataset.sha256 == sha256,
                       Assessment.dataset_name == result.dataset_name, Assessment.label == label,
                       Assessment.rules_yaml == rules_yaml, Assessment.overall_score == sc.overall)
                .order_by(Assessment.created_at.desc()).limit(1))
            if existing is not None:
                return existing
        ds = s.scalar(select(Dataset).where(Dataset.workspace_id == workspace_id, Dataset.name == result.dataset_name,
                                            Dataset.sha256 == sha256))
        if ds is None:
            ds = Dataset(workspace_id=workspace_id, name=result.dataset_name, filename=filename, sha256=sha256,
                         n_rows=result.n_rows, n_cols=result.n_cols, size_bytes=size_bytes)
            s.add(ds)
            s.flush()
        a = Assessment(
            dataset_id=ds.id, workspace_id=workspace_id, dataset_name=result.dataset_name, label=label,
            created_at=created_at or result.created_at, as_of=result.as_of.date().isoformat(),
            overall_score=sc.overall, band=sc.band, raw_band=sc.raw_band, gated=sc.gated,
            clean_record_rate=result.clean_record_rate, n_rows=result.n_rows, n_issues=len(result.issues),
            n_critical=sev["Critical"], n_high=sev["High"],
            dimension_scores={d: ds_.score for d, ds_ in sc.dimensions.items()}, weights=sc.weights,
            rules_yaml=rules_yaml, notes=list(result.notes), duration_s=result.timings.get("total", 0))
        s.add(a)
        s.flush()
        for i in result.issues:
            d = i.to_dict(max_rows=0)
            s.add(IssueRecord(assessment_id=a.id, issue_key=d["id"], check=i.check, title=i.title,
                              dimension=i.dimension, column_name=i.column, severity=i.severity,
                              affected_count=i.affected_count, evaluated_count=i.evaluated_count,
                              affected_pct=round(i.affected_pct, 4), detection=i.detection, scored=i.scored,
                              needs_business_context=i.needs_business_context, description=i.description,
                              recommendation=i.recommendation, evidence=_jsonable(i.evidence)))
        for col, cp in result.profile.columns.items():
            d = cp.to_dict()
            s.add(ColumnProfileRecord(assessment_id=a.id, column_name=col, semantic_type=cp.semantic_type,
                                      missing_pct=round(cp.missing_pct, 4), n_unique=cp.n_unique,
                                      stats=_jsonable({"numeric": d["numeric"], "top_values": d["top_values"],
                                                       "category_counts": d["category_counts"],
                                                       "missing_pct": d["missing_pct"]})))
        return a.id


def _jsonable(obj):
    import json

    return json.loads(json.dumps(obj, default=str))


def history(workspace_id: str, dataset_name: str | None = None, url: str | None = None) -> pd.DataFrame:
    stmt = select(Assessment.id, Assessment.dataset_name, Assessment.label, Assessment.created_at,
                  Assessment.overall_score, Assessment.band, Assessment.clean_record_rate, Assessment.n_issues,
                  Assessment.n_critical, Assessment.n_rows, Assessment.dimension_scores
                  ).where(Assessment.workspace_id == workspace_id).order_by(Assessment.created_at)
    if dataset_name:
        stmt = stmt.where(Assessment.dataset_name == dataset_name)
    with session_scope(url) as s:
        rows = s.execute(stmt).all()
    df = pd.DataFrame(rows, columns=["id", "dataset", "label", "created_at", "score", "band", "clean_record_rate",
                                     "issues", "critical", "rows", "dimension_scores"])
    if not df.empty:
        dims = pd.json_normalize(df["dimension_scores"]).add_prefix("dim_")
        df = pd.concat([df.drop(columns="dimension_scores"), dims], axis=1)
    return df


def previous_column_profiles(workspace_id: str, dataset_name: str, before_id: int | None = None,
                             url: str | None = None) -> dict | None:
    """Column statistics from the latest *original* assessment of this dataset (for drift)."""
    with session_scope(url) as s:
        stmt = select(Assessment.id).where(Assessment.workspace_id == workspace_id,
                                           Assessment.dataset_name == dataset_name, Assessment.label == "original")
        if before_id:
            stmt = stmt.where(Assessment.id < before_id)
        aid = s.scalar(stmt.order_by(Assessment.created_at.desc()).limit(1))
        if aid is None:
            return None
        recs = s.scalars(select(ColumnProfileRecord).where(ColumnProfileRecord.assessment_id == aid)).all()
        return {r.column_name: {**r.stats, "missing_pct": r.missing_pct} for r in recs}


def issue_trend_by_dimension(workspace_id: str, dataset_name: str, url: str | None = None) -> pd.DataFrame:
    """SQL aggregation: affected units per dimension and assessment (GROUP BY)."""
    stmt = (select(Assessment.created_at, IssueRecord.dimension,
                   func.count(IssueRecord.id).label("issues"),
                   func.sum(IssueRecord.affected_count).label("affected"))
            .join(IssueRecord, IssueRecord.assessment_id == Assessment.id)
            .where(Assessment.workspace_id == workspace_id, Assessment.dataset_name == dataset_name)
            .group_by(Assessment.id, Assessment.created_at, IssueRecord.dimension)
            .order_by(Assessment.created_at))
    with session_scope(url) as s:
        return pd.DataFrame(s.execute(stmt).all(), columns=["created_at", "dimension", "issues", "affected"])


def save_cleaning_run(workspace_id: str, source_id: int, result_id: int | None, operations: list, rows_before: int,
                      rows_after: int, cells_changed: int, score_before, score_after, url: str | None = None) -> int:
    with session_scope(url) as s:
        run = CleaningRun(workspace_id=workspace_id, source_assessment_id=source_id, result_assessment_id=result_id,
                          operations=_jsonable(operations), rows_before=rows_before, rows_after=rows_after,
                          cells_changed=cells_changed, score_before=score_before, score_after=score_after)
        s.add(run)
        s.flush()
        return run.id


def cleaning_runs(workspace_id: str, url: str | None = None) -> pd.DataFrame:
    stmt = (select(CleaningRun.id, CleaningRun.created_at, Assessment.dataset_name, CleaningRun.rows_before,
                   CleaningRun.rows_after, CleaningRun.cells_changed, CleaningRun.score_before, CleaningRun.score_after)
            .join(Assessment, Assessment.id == CleaningRun.source_assessment_id)
            .where(CleaningRun.workspace_id == workspace_id).order_by(CleaningRun.created_at.desc()))
    with session_scope(url) as s:
        return pd.DataFrame(s.execute(stmt).all(), columns=["id", "created_at", "dataset", "rows_before", "rows_after",
                                                          "cells_changed", "score_before", "score_after"])


def delete_workspace(workspace_id: str, url: str | None = None) -> int:
    with session_scope(url) as s:
        dss = s.scalars(select(Dataset).where(Dataset.workspace_id == workspace_id)).all()
        for r in s.scalars(select(CleaningRun).where(CleaningRun.workspace_id == workspace_id)).all():
            s.delete(r)
        for d in dss:
            s.delete(d)
        return len(dss)
