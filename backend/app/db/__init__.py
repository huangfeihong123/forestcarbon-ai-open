"""PostGIS 空间数据库层（SQLAlchemy + GeoAlchemy2）。

蓝图 3.1 / 5：项目边界、样地、疑点斑块、生物量预测、审计日志统一进 PostGIS。
配置切换（app.core.config）：
  DATABASE_URL 设为 postgresql+psycopg://... → 走 PostGIS（生产）
  留空 → 走 SQLite（研发，几何列降级为 GeoJSON 文本）

几何列由 geo_column() 自适应：PostGIS 用真 Geometry（GIST 索引可用），
SQLite/无 GeoAlchemy2 时降级为 Text(GeoJSON)，保证研发环境也能跑。
"""

from app.db import models  # noqa: F401  确保模型注册到 Base.metadata
from app.db.base import Base, geo_column, get_engine, get_session, init_db

__all__ = ["Base", "geo_column", "get_engine", "get_session", "init_db", "models"]
