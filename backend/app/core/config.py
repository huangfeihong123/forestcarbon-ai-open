from dataclasses import dataclass
from os import getenv
from pathlib import Path


@dataclass(slots=True)
class Settings:
    app_name: str = getenv("APP_NAME", "ForestCarbon DOE Assistant")
    app_version: str = getenv("APP_VERSION", "0.1.0")
    default_standard: str = getenv("DEFAULT_STANDARD", "CCER")
    default_strictness_mode: str = getenv("DEFAULT_STRICTNESS_MODE", "standard")
    template_version: str = getenv("TEMPLATE_VERSION", "boundary-guard-lite-v1")
    repository_root: str = str(Path(__file__).resolve().parents[3])
    sqlite_path: str = getenv(
        "SQLITE_PATH",
        str(Path(__file__).resolve().parents[3] / "artifacts" / "forestcarbon.db"),
    )
    # 生产空间数据库：PostGIS。研发可留空走 SQLite。
    # 例：postgresql+psycopg://forest:forest@localhost:5432/forestcarbon
    database_url: str = getenv("DATABASE_URL", "")
    # ---- Google Earth Engine 在线接入（真实数据）----
    # 服务账号密钥路径（JSON）。默认探测仓库根 google_key/*.json；勿把密钥提交进库。
    gee_service_account_key: str = getenv("GEE_SERVICE_ACCOUNT_KEY", "")
    # EE 计算所挂的 GCP 项目；留空则用密钥内 project_id。需已启用 Earth Engine API 并注册该项目。
    gee_project: str = getenv("GEE_PROJECT", "")
    # 采样尺度（米）与云量阈值，沿用 gee/scripts 的口径。
    gee_scale_m: int = int(getenv("GEE_SCALE_M", "30"))
    gee_cloud_pct: int = int(getenv("GEE_CLOUD_PCT", "20"))
    # 大区域整栅格异步导出：目标 GCS 桶（服务账号须有 storage.objects.create 权限）+ 导出尺度。
    # 桶留空则导出功能明确降级（不隐藏）。
    gee_gcs_bucket: str = getenv("GEE_GCS_BUCKET", "")
    gee_export_scale_m: int = int(getenv("GEE_EXPORT_SCALE_M", "30"))
    # 独立 poller 线程续查在飞导出任务的间隔（审计 F1：worker 非阻塞起任务，poller 落终态）。
    gee_export_poll_interval_s: int = int(getenv("GEE_EXPORT_POLL_INTERVAL_S", "15"))
    # 预留：导出任务最大存活（超则可判超时失败）；当前 poller 轮询至 EE 报终态，暂不硬超时。
    gee_export_poll_max_s: int = int(getenv("GEE_EXPORT_POLL_MAX_S", "600"))
    # ICESat-2 备源缺直接生物量产品时，用冠层高度 × 该系数作**近似**锚点占位。
    # 这是占位近似（非实测、非文献定标），生产期应按林型/生态区标定后替换。
    # 可配置且全程在 provenance 留痕（approx,coef=k），杜绝隐藏魔数。
    icesat2_biomass_coef: float = float(getenv("ICESAT2_BIOMASS_COEF", "5.0"))
    # ---- 坐标系合规（验收条件②：成果须 CGCS2000 国家大地坐标系）----
    # 数据源原生基准（GEE/哨兵原生 WGS84）与合规目标基准（CGCS2000）。
    # 装了 pyproj 时 compliance.crs 真做 4326→4490 重投影，否则如实声明境内等价。
    native_crs: str = getenv("NATIVE_CRS", "EPSG:4326")
    target_crs: str = getenv("TARGET_CRS", "EPSG:4490")
    # ---- 鉴权与多租户（SaaS 真实部署）----
    # 默认**关**：不破坏 demo/测试（匿名放行）。生产置 true 后整个 /projects/* API 需带有效 JWT。
    auth_enabled: bool = getenv("FORESTCARBON_AUTH_ENABLED", "false").lower() == "true"
    # HMAC-SHA256 签名密钥。生产**必须**改（否则令牌可伪造）。dev 默认值仅供本地。
    auth_secret: str = getenv("FORESTCARBON_AUTH_SECRET", "dev-insecure-change-me")
    auth_token_ttl_s: int = int(getenv("FORESTCARBON_AUTH_TTL_S", str(8 * 3600)))
    # 可选本地演示账号。默认不创建；仅在本地明确设置两项环境变量时播种。
    demo_username: str = getenv("FORESTCARBON_DEMO_USERNAME", "")
    demo_password: str = getenv("FORESTCARBON_DEMO_PASSWORD", "")
    # 用户/租户存储（JSON，pbkdf2 哈希口令）。
    auth_store_path: str = getenv(
        "FORESTCARBON_AUTH_STORE",
        str(Path(__file__).resolve().parents[3] / "artifacts" / "auth_users.json"),
    )

    @property
    def is_postgis(self) -> bool:
        return self.database_url.startswith("postgresql")

    @property
    def effective_db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.sqlite_path}"


settings = Settings()
