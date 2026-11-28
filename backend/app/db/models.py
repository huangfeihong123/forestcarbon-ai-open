"""核心 ORM 表（蓝图 5 数据模型设计）。

统一保留留痕字段：version / created_at / created_by / source_path / checksum。
几何列用 geo_column() 自适应 PostGIS↔SQLite。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, geo_column


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Project(Base, TimestampMixin):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    standard: Mapped[str] = mapped_column(String(32), default="CCER")
    eco_region: Mapped[str | None] = mapped_column(String(64), index=True)
    forest_zone: Mapped[str | None] = mapped_column(String(64))
    strictness_mode: Mapped[str] = mapped_column(String(16), default="standard")

    boundaries: Mapped[list[ProjectBoundary]] = relationship(back_populates="project")
    plots: Mapped[list[SamplePlot]] = relationship(back_populates="project")


class ProjectBoundary(Base, TimestampMixin):
    __tablename__ = "project_boundaries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    geom = mapped_column(geo_column("MULTIPOLYGON"))  # PostGIS 几何 / GeoJSON 文本
    area_ha: Mapped[float | None] = mapped_column(Float)
    crs: Mapped[str] = mapped_column(String(32), default="EPSG:4326")

    project: Mapped[Project] = relationship(back_populates="boundaries")


class SamplePlot(Base, TimestampMixin):
    __tablename__ = "sample_plots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    plot_id: Mapped[str] = mapped_column(String(64), index=True)
    geom = mapped_column(geo_column("POINT"))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    forest_type: Mapped[str | None] = mapped_column(String(32))
    agb_mg_ha: Mapped[float | None] = mapped_column(Float)
    eco_region: Mapped[str | None] = mapped_column(String(64), index=True)
    forest_zone: Mapped[str | None] = mapped_column(String(64))
    data_source_level: Mapped[str | None] = mapped_column(String(32))

    project: Mapped[Project] = relationship(back_populates="plots")


class DataSource(Base, TimestampMixin):
    __tablename__ = "data_sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_name: Mapped[str] = mapped_column(String(64), index=True)
    standard_kind: Mapped[str] = mapped_column(String(32))   # 4 类标准输出
    priority: Mapped[int] = mapped_column(Integer, default=0)
    available: Mapped[bool] = mapped_column(default=True)
    last_success: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)


class BiomassModel(Base, TimestampMixin):
    __tablename__ = "biomass_models"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_version: Mapped[str] = mapped_column(String(96), index=True)
    eco_region: Mapped[str] = mapped_column(String(64), index=True)
    forest_zone: Mapped[str | None] = mapped_column(String(64))
    model_backend: Mapped[str] = mapped_column(String(48))
    feature_backend: Mapped[str] = mapped_column(String(48))
    pool_samples: Mapped[int] = mapped_column(Integer, default=0)
    metrics_json: Mapped[dict] = mapped_column(JSON, default=dict)
    train_hash: Mapped[str | None] = mapped_column(String(32))
    artifact_path: Mapped[str | None] = mapped_column(Text)


class BiomassPrediction(Base, TimestampMixin):
    __tablename__ = "biomass_predictions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    model_version: Mapped[str] = mapped_column(String(96))
    total_agb_mg: Mapped[float | None] = mapped_column(Float)
    total_carbon_mg: Mapped[float | None] = mapped_column(Float)
    total_co2e_mg: Mapped[float | None] = mapped_column(Float)
    ci_low: Mapped[float | None] = mapped_column(Float)
    ci_high: Mapped[float | None] = mapped_column(Float)
    strata_json: Mapped[list] = mapped_column(JSON, default=list)
    raster_path: Mapped[str | None] = mapped_column(Text)  # 生物量分布 GeoTIFF 索引


class AnomalyPatch(Base, TimestampMixin):
    __tablename__ = "anomaly_patches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    geom = mapped_column(geo_column("POLYGON"))
    risk_level: Mapped[str] = mapped_column(String(16))   # high/medium/low
    combined_score: Mapped[float | None] = mapped_column(Float)
    near_road: Mapped[bool] = mapped_column(default=False)
    availability_level: Mapped[str | None] = mapped_column(String(32))


class GeneratedReport(Base, TimestampMixin):
    __tablename__ = "generated_reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    report_type: Mapped[str] = mapped_column(String(32))
    report_path: Mapped[str] = mapped_column(Text)
    template_version: Mapped[str | None] = mapped_column(String(64))
    provenance_hash: Mapped[str | None] = mapped_column(String(64))
    summary_json: Mapped[dict] = mapped_column(JSON, default=dict)


class AuditLog(Base, TimestampMixin):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_name: Mapped[str | None] = mapped_column(String(128), index=True)
    action: Mapped[str] = mapped_column(String(48))   # download/export/share/delete/run
    actor: Mapped[str | None] = mapped_column(String(128))
    detail_json: Mapped[dict] = mapped_column(JSON, default=dict)
