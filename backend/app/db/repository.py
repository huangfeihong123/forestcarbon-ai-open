"""仓储层：业务服务通过这些函数读写空间数据库，不直接碰 ORM/SQL。

几何写入用 GeoJSON 文本；PostGIS 下经 ST_GeomFromGeoJSON 落为真几何，
SQLite 下原样存 GeoJSON 文本。读取统一返回 ORM 对象。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.config import settings
from app.db.base import get_session
from app.db.models import (
    AuditLog,
    BiomassModel,
    BiomassPrediction,
    Project,
    SamplePlot,
)


def _geom_value(geojson: dict | None):
    """把 GeoJSON 转成可写入几何列的值。"""
    if geojson is None:
        return None
    if settings.is_postgis:
        try:
            from geoalchemy2 import WKTElement  # noqa: F401
            from sqlalchemy import func

            return func.ST_GeomFromGeoJSON(json.dumps(geojson))
        except Exception:
            pass
    return json.dumps(geojson)


def upsert_project(project_name: str, *, eco_region: str | None = None,
                   forest_zone: str | None = None, standard: str = "CCER",
                   strictness_mode: str = "standard") -> int:
    with get_session() as s:
        proj = s.scalar(select(Project).where(Project.project_name == project_name))
        if proj is None:
            proj = Project(project_name=project_name, standard=standard,
                           eco_region=eco_region, forest_zone=forest_zone,
                           strictness_mode=strictness_mode)
            s.add(proj)
        else:
            proj.eco_region = eco_region or proj.eco_region
            proj.forest_zone = forest_zone or proj.forest_zone
        s.commit()
        return proj.id


def save_plots(project_id: int, plots: list[dict]) -> int:
    with get_session() as s:
        for p in plots:
            s.add(SamplePlot(
                project_id=project_id, plot_id=str(p.get("plot_id", "")),
                geom=_geom_value({"type": "Point", "coordinates": [p.get("lon"), p.get("lat")]}),
                lat=float(p.get("lat", 0)), lon=float(p.get("lon", 0)),
                forest_type=p.get("forest_type"), agb_mg_ha=_safe_float(p.get("agb_mg_ha")),
                eco_region=p.get("eco_region"), forest_zone=p.get("forest_zone"),
                data_source_level=p.get("data_source_level"),
            ))
        s.commit()
        return len(plots)


def save_biomass_model(*, model_version: str, eco_region: str, forest_zone: str | None,
                       model_backend: str, feature_backend: str, pool_samples: int,
                       metrics: dict, train_hash: str | None, artifact_path: str | None) -> int:
    with get_session() as s:
        m = BiomassModel(
            model_version=model_version, eco_region=eco_region, forest_zone=forest_zone,
            model_backend=model_backend, feature_backend=feature_backend,
            pool_samples=pool_samples, metrics_json=metrics, train_hash=train_hash,
            artifact_path=artifact_path, version=model_version,
        )
        s.add(m)
        s.commit()
        return m.id


def save_biomass_prediction(project_id: int, summary: dict) -> int:
    with get_session() as s:
        pred = BiomassPrediction(
            project_id=project_id, model_version=summary.get("model_version", ""),
            total_agb_mg=summary.get("total_agb_mg"), total_carbon_mg=summary.get("total_carbon_mg"),
            total_co2e_mg=summary.get("total_co2e_mg"),
            ci_low=summary.get("agb_confidence_interval_low"),
            ci_high=summary.get("agb_confidence_interval_high"),
            strata_json=summary.get("carbon_strata", []),
        )
        s.add(pred)
        s.commit()
        return pred.id


def write_audit(action: str, *, project_name: str | None = None,
                actor: str | None = None, detail: dict | None = None) -> None:
    with get_session() as s:
        s.add(AuditLog(project_name=project_name, action=action, actor=actor,
                       detail_json=detail or {},
                       created_at=datetime.now(timezone.utc)))
        s.commit()


def _safe_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
