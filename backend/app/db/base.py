"""SQLAlchemy 基础设施：Base、引擎、会话、几何列自适应。"""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import Text, create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


def geo_column(geom_type: str, srid: int = 4326):
    """几何列工厂：PostGIS→真 Geometry（带 GIST 空间索引）；否则→Text(GeoJSON)。

    geom_type ∈ {POINT, POLYGON, MULTIPOLYGON, ...}
    """
    if settings.is_postgis:
        try:
            from geoalchemy2 import Geometry

            return Geometry(geometry_type=geom_type, srid=srid, spatial_index=True)
        except Exception:
            pass
    # 研发降级：存 GeoJSON 文本
    return Text()


@lru_cache(maxsize=1)
def get_engine():
    url = settings.effective_db_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, future=True, pool_pre_ping=True, connect_args=connect_args)


@lru_cache(maxsize=1)
def _session_factory():
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False, future=True)


def reset_engine() -> None:
    """清引擎/会话工厂缓存，使 DATABASE_URL / sqlite_path 变更后重新生效（审计 F2）。

    背景：`get_engine`/`_session_factory` 用 `@lru_cache`，进程内首次调用即锁死 URL；
    测试隔离、运行时切库/多租户需要能重建。调用后下次 get_session 会按当前 settings 重连。
    """
    _session_factory.cache_clear()
    get_engine.cache_clear()


def get_session():
    return _session_factory()()


def init_db() -> None:
    """建表。PostGIS 需先 CREATE EXTENSION postgis（见 db/init.sql / docker-compose）。"""
    engine = get_engine()
    if settings.is_postgis:
        from sqlalchemy import text

        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    Base.metadata.create_all(engine)
