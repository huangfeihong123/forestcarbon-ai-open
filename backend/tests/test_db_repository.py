"""D1：db/repository CRUD 回归（SQLite 自适应，几何降级为 GeoJSON Text）。

顺带验证 F2：reset_engine 使 sqlite_path 变更后能重建引擎（否则 lru_cache 锁死 URL）。
"""

from __future__ import annotations

import pytest


@pytest.fixture()
def geo_sqlite(monkeypatch, tmp_path):
    from app.core.config import settings
    from app.db import base
    monkeypatch.setattr(settings, "database_url", "")                 # 确保走 SQLite
    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "geo.db"))
    base.reset_engine()                                               # F2：清缓存重建引擎
    from app.db import init_db
    init_db()
    yield
    base.reset_engine()


def test_repository_crud_roundtrip(geo_sqlite):
    from sqlalchemy import select

    from app.db import repository as repo
    from app.db.base import get_session
    from app.db.models import AuditLog, Project, SamplePlot

    pid = repo.upsert_project("测试项目", eco_region="northeast", forest_zone="cold-temperate")
    assert pid > 0
    assert repo.upsert_project("测试项目", eco_region="northeast") == pid  # upsert 幂等

    assert repo.save_plots(pid, [
        {"plot_id": "P1", "lat": 45.3, "lon": 127.6, "agb_mg_ha": "90", "forest_type": "mixed"},
        {"plot_id": "P2", "lat": 45.4, "lon": 127.7, "agb_mg_ha": "", "forest_type": "broadleaf"},
    ]) == 2

    mid = repo.save_biomass_model(
        model_version="v1", eco_region="northeast", forest_zone="cold-temperate",
        model_backend="catboost", feature_backend="handcrafted", pool_samples=32,
        metrics={"r2": 0.89}, train_hash="abc", artifact_path="/tmp/m")
    assert mid > 0
    assert repo.save_biomass_prediction(pid, {
        "model_version": "v1", "total_co2e_mg": 100.0,
        "agb_confidence_interval_low": 80, "agb_confidence_interval_high": 120,
        "carbon_strata": []}) > 0
    repo.write_audit("carbon_eye_run", project_name="测试项目", detail={"x": 1})

    with get_session() as s:
        proj = s.scalar(select(Project).where(Project.project_name == "测试项目"))
        assert proj.eco_region == "northeast"
        plots = s.scalars(select(SamplePlot).where(SamplePlot.project_id == pid)).all()
        assert {p.plot_id for p in plots} == {"P1", "P2"}
        # 空串 agb 经 _safe_float → None（不崩），几何以 GeoJSON Text 落库
        p2 = next(p for p in plots if p.plot_id == "P2")
        assert p2.agb_mg_ha is None and "Point" in (p2.geom or "")
        assert any(a.action == "carbon_eye_run" for a in s.scalars(select(AuditLog)).all())
