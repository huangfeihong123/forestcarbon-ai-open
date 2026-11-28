-- ForestCarbon.AI PostGIS 初始化
-- 由 docker-entrypoint-initdb.d 在首次启动时执行。
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS postgis_topology;

-- 应用层 Base.metadata.create_all 会创建业务表；
-- 这里仅确保扩展就位。GIST 空间索引由 geo_column(spatial_index=True) 自动建。
