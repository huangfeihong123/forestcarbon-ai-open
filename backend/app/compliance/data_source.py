"""数据源合规元数据 + 门禁（对齐国家审查机构验收硬性条件①「数据来源合法可溯源」）。

审查机构对遥感成果数据源的硬性要求（本模块把它结构化、可校验、可进报告）：
- **合法可溯源**：国产高分/吉林一号/资源系列官方分发、Landsat/哨兵公开授权、正规商业采购；
  须留存卫星型号、成像日期、空间分辨率、云量、轨道号、授权/采购凭证、影像元数据。
- **禁用源硬阻断**：百度/高德/谷歌地球等互联网地图截图、无授权网络拼接影像 —— 不予验收 + 侵权风险。
- **涉密警示**：空间分辨率优于 0.5m 属涉密数据（《测绘管理工作国家秘密范围的规定》），
  须脱密 / 地图审核 / 向测绘主管部门备案后方可商用。

**诚实红线**（与项目一贯口径一致）：本模块只做工具能判定的合法性/涉密/参数完整性门禁；
采购发票原件、测绘资质、成果专用章等由具资质出具主体线下提供，工具**留占位不代替**。
未知源名不抛异常（返回 unknown 占位），与 `compliance.profiles.resolve_methodology_profile` 一致。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

# 空间分辨率优于（数值小于）此值即涉密（单位：米）。
CLASSIFIED_RESOLUTION_M = 0.5

# 禁用源关键词（小写子串匹配）：互联网地图截图 / 无授权网络拼接。
# 命中即硬阻断入库，绝不进入正式报告链。
BANNED_SOURCES: tuple[str, ...] = (
    "baidu", "百度",
    "gaode", "amap", "高德",
    "google earth", "google_earth", "googleearth", "谷歌地球", "google map", "google maps", "谷歌地图",
    "tianditu screenshot", "天地图截图",
    "screenshot", "截图",
    "网络拼接", "免费拼接", "unauthorized mosaic", "web mosaic",
)

# 授权类型取值
LICENSE_PUBLIC = "public_open"          # 公开开放授权（Landsat/哨兵）
LICENSE_OFFICIAL = "official_distribution"  # 官方分发（高分/资源系列）
LICENSE_COMMERCIAL = "commercial_purchase"  # 正规商业采购（吉林一号/WorldView/Pleiades…）
LICENSE_UNKNOWN = "unknown"

# 涉密判定取值
CLASS_NORMAL = "normal"
CLASS_CLASSIFIED = "classified"         # 优于 0.5m，须脱密/审核/备案

# 源生命周期状态（诚实标注 LiDAR 生物量锚点过渡：GEDI 停采 → ICESat-2 运行中 → 句芒号待接入）
LC_OPERATIONAL = "operational"          # 在轨运行中（S2/S1/Landsat/ICESat-2）
LC_RETIRED = "retired_baseline_anchor"  # 已停采，仅作历史基线锚点（GEDI，2023 停）
LC_PENDING = "pending_access"           # 数据/接口待开放（句芒号）

# 建议引入更高分辨率补充的阈值（米）：粗于此值时边界精划/小斑块识别可能不足
RESOLUTION_SUPPLEMENT_M = 5.0


@dataclass(slots=True)
class DataSourceRecord:
    """一个数据源的合规元数据（报告「数据源合规参数表」直接渲染此结构）。

    工具能自动填的字段（卫星型号/分辨率/云量/时相/坐标系/预处理）尽量填；
    只能由出具主体线下提供的（authorization_ref 采购合同/发票/备案号）留 None 占位。
    """

    name: str                                   # 源标识（用于门禁匹配，如 "sentinel-2"）
    platform: str = ""                          # 卫星型号（如 "Sentinel-2 A/B"、"高分二号 GF-2"）
    sensor: str = ""                            # 传感器 / 载荷
    spatial_resolution_m: float | None = None  # 空间分辨率（米）
    imaging_date: str | None = None            # 成像日期（逐景可为区间）
    time_window: str | None = None             # 监测/基线时相窗口
    cloud_pct: float | None = None             # 云量（%）
    cloud_pct_kind: str = "unknown"            # "scene_measured"逐景实测 | "filter_threshold"滤云阈值 | "unknown"
    orbit: str | None = None                   # 轨道 / 相对轨道号
    native_crs: str = "EPSG:4326"              # 数据原生坐标系（GEE/哨兵原生 WGS84）
    license_type: str = LICENSE_UNKNOWN        # 授权类型（见 LICENSE_*）
    authorization_ref: str | None = None       # 采购合同/发票/备案号（出具主体线下提供，占位）
    classification: str = CLASS_NORMAL         # 涉密判定（见 CLASS_*）
    preprocessing: tuple[str, ...] = ()        # 已完成的预处理步骤链
    lifecycle: str = LC_OPERATIONAL            # 源生命周期状态（见 LC_*），LiDAR 过渡诚实标注
    baseline_cloud_pct: float | None = None    # 基线期逐景实测云量（%），补齐"每景记录"规范
    notes: str = ""


@dataclass(slots=True)
class ComplianceVerdict:
    """数据源合规门禁结论。"""

    legal: bool                                 # 是否合法数据源（禁用源→False，硬阻断）
    classified: bool                            # 是否涉密（优于 0.5m）
    missing_fields: list[str] = field(default_factory=list)   # 溯源必备但缺失的字段
    warnings: list[str] = field(default_factory=list)
    banned_hit: str | None = None               # 命中的禁用源关键词（留证）


# ————————————————————————————————————————————————————————————————
# 合法数据源模板注册表：预填每个源的标准合规参数，与 adapters/sources.py 对齐。
# ————————————————————————————————————————————————————————————————

# S2/Landsat 地表反射率产品出厂即含辐射定标 + 大气校正 + 几何/正射校正（产品级已完成），
# 如实登记，不夸大工具自身做了预处理。
_SR_PREPROCESSING = ("辐射定标（产品级）", "大气校正（地表反射率产品级）", "几何/正射精校正（产品级）")

LEGAL_SOURCE_TEMPLATES: dict[str, DataSourceRecord] = {
    "sentinel-2": DataSourceRecord(
        name="sentinel-2", platform="Sentinel-2 A/B", sensor="MSI 多光谱成像仪",
        spatial_resolution_m=10.0, native_crs="EPSG:4326", license_type=LICENSE_PUBLIC,
        preprocessing=_SR_PREPROCESSING,
        notes="Copernicus 公开开放授权；红边波段，对植被生理参数敏感。",
    ),
    "landsat": DataSourceRecord(
        name="landsat", platform="Landsat 8/9", sensor="OLI/TIRS",
        spatial_resolution_m=30.0, native_crs="EPSG:4326", license_type=LICENSE_PUBLIC,
        preprocessing=_SR_PREPROCESSING,
        notes="USGS 公开授权；C2 L2 地表反射率；深档期（1984-）长时序基线。",
    ),
    "sentinel-1": DataSourceRecord(
        name="sentinel-1", platform="Sentinel-1 A/B", sensor="C-SAR（C 波段）",
        spatial_resolution_m=10.0, native_crs="EPSG:4326", license_type=LICENSE_PUBLIC,
        preprocessing=("辐射定标（GRD）", "热噪声去除", "地形校正（产品/处理级）"),
        notes="Copernicus 公开授权；穿云雨全天候，VV/VH 极化。",
    ),
    "gaofen": DataSourceRecord(
        name="gaofen", platform="高分系列（GF-1/2/6）", sensor="PMS/全色多光谱",
        spatial_resolution_m=0.8, native_crs="EPSG:4490", license_type=LICENSE_OFFICIAL,
        preprocessing=("辐射定标", "大气校正", "正射校正", "全色多光谱融合"),
        notes="国产官方分发；须在中国资源卫星应用中心（CRESDA/data.cresda.cn）或自然资源卫星遥感云"
              "服务平台（sasclouds.com）实名注册获取，不在 Google Earth Engine、无公开程序化 API。"
              "**免费/有用错位**：GF-1 WFV 16m 注册即免费，但粗于 Sentinel-2 10m，不适用于边界精划/小斑块；"
              "真正用于边界精划的 GF-2 全色 0.8m、GF-6 2m 须采购（GF-2 约 660–880 元/景），属采购授权行为。"
              "GF-2 0.8m 未优于 0.5m 故非涉密；优于 0.5m 的亚米产品涉密，须脱密/地图审核/备案。",
    ),
    "jilin-1": DataSourceRecord(
        name="jilin-1", platform="吉林一号", sensor="高分辨率光学",
        spatial_resolution_m=0.75, native_crs="EPSG:4490", license_type=LICENSE_COMMERCIAL,
        preprocessing=("辐射定标", "大气校正", "正射校正", "全色多光谱融合", "基于 DEM 的地形校正"),
        notes="正规商业采购；0.75m 未优于 0.5m（非涉密）；若采购亚 0.5m 产品须脱密/审核/备案 + 采购授权凭证。",
    ),
    "gedi": DataSourceRecord(
        name="gedi", platform="GEDI（星载 LiDAR）", sensor="全波形激光雷达",
        spatial_resolution_m=25.0, native_crs="EPSG:4326", license_type=LICENSE_PUBLIC,
        preprocessing=("L2A/L2B 波形处理（产品级）",), lifecycle=LC_RETIRED,
        notes="NASA 公开授权；冠层高度/垂直结构，AGB 锚点；已于 2023 年停采，仅作历史基线锚点，"
              "动态监测过渡至 ICESat-2 / 句芒号。",
    ),
    "icesat-2": DataSourceRecord(
        name="icesat-2", platform="ICESat-2（星载 LiDAR）", sensor="ATLAS 光子计数激光雷达",
        spatial_resolution_m=17.0, native_crs="EPSG:4326", license_type=LICENSE_PUBLIC,
        preprocessing=("ATL08 陆地植被高度产品（产品级）",), lifecycle=LC_OPERATIONAL,
        notes="NASA 公开授权；仍在轨运行——GEDI 停采后的冠层高度动态监测接替源（无直接 AGB 产品，"
              "须异速/实测标定）。",
    ),
    "jumang": DataSourceRecord(
        name="jumang", platform="句芒号（陆地生态系统碳监测卫星）", sensor="多波束激光雷达 + 多光谱",
        spatial_resolution_m=1.5, native_crs="EPSG:4490", license_type=LICENSE_OFFICIAL,
        preprocessing=("辐射定标", "大气校正", "正射校正"), lifecycle=LC_PENDING,
        notes="国产官方分发；专为森林碳汇主被动联合观测，规避数据跨境；数据/接口待开放，"
              "持续跟进自然资源卫星遥感云服务平台。",
    ),
}

# 源名别名归一（与 adapters/sources.py source_name 对齐）
_ALIASES: dict[str, str] = {
    "s2": "sentinel-2", "sentinel2": "sentinel-2", "msi": "sentinel-2",
    "s1": "sentinel-1", "sentinel1": "sentinel-1", "sar": "sentinel-1",
    "landsat-8": "landsat", "landsat-9": "landsat", "landsat8": "landsat", "landsat9": "landsat",
    "gf": "gaofen", "gf-2": "gaofen", "gf2": "gaofen", "gf-6": "gaofen", "高分": "gaofen", "高分系列": "gaofen",
    "jilin1": "jilin-1", "吉林一号": "jilin-1",
    "icesat2": "icesat-2", "atl08": "icesat-2",
    "句芒号": "jumang",
}


def _normalize(name: str) -> str:
    key = (name or "").strip().lower().replace("_", "-")
    return _ALIASES.get(key, key)


def resolve_source_template(name: str) -> DataSourceRecord:
    """源名 → 合规参数模板。未知名不抛异常，返回 unknown 占位（授权类型 unknown，
    进而在 assess_data_source 中记为"授权待核实"），与项目"未知名不崩"惯例一致。
    """
    key = _normalize(name)
    tmpl = LEGAL_SOURCE_TEMPLATES.get(key)
    if tmpl is not None:
        return replace(tmpl)   # 返回副本，避免调用方改到注册表
    return DataSourceRecord(name=name or "unknown", license_type=LICENSE_UNKNOWN,
                            notes="未登记数据源：合法性/授权/涉密须人工核实后方可入正式报告。")


# 溯源必备字段（缺失则在报告"数据源合规参数表"中标"待补"，并进 missing_fields）
_REQUIRED_FIELDS = ("platform", "spatial_resolution_m", "imaging_date", "cloud_pct", "orbit")


def is_banned(name: str) -> str | None:
    """命中禁用源关键词则返回该关键词（留证），否则 None。"""
    hay = (name or "").strip().lower()
    for kw in BANNED_SOURCES:
        if kw in hay:
            return kw
    return None


def assess_data_source(record: DataSourceRecord) -> ComplianceVerdict:
    """对一个 DataSourceRecord 做合规门禁：合法性（禁用源硬阻断）+ 涉密判定 + 溯源完整性。"""
    banned = is_banned(record.name) or is_banned(record.platform)
    if banned:
        return ComplianceVerdict(
            legal=False, classified=False, banned_hit=banned,
            warnings=[f"⛔ 禁用数据源（命中「{banned}」）：互联网地图截图/无授权拼接影像不予验收，"
                      "且存在著作权侵权风险，已硬阻断，禁止进入正式报告链。"],
        )

    warnings: list[str] = []
    classified = False
    res = record.spatial_resolution_m
    if res is not None and res < CLASSIFIED_RESOLUTION_M:
        classified = True
        record.classification = CLASS_CLASSIFIED
        warnings.append(
            f"⚠ 涉密数据：空间分辨率 {res:g}m 优于 0.5m，按《测绘管理工作国家秘密范围的规定》属涉密，"
            "商用须完成脱密/地图审核处理，部分须向测绘主管部门备案，并按保密要求管理。")

    if record.license_type == LICENSE_UNKNOWN:
        warnings.append("⚠ 授权类型待核实：须确认为官方分发/公开授权/正规商业采购之一，并留存采购凭证。")
    if not record.authorization_ref:
        warnings.append("⚠ 采购/授权凭证（合同/发票/备案号）待出具主体线下提供，本工具留占位不代替。")

    missing = [f for f in _REQUIRED_FIELDS if not getattr(record, f)]

    return ComplianceVerdict(legal=True, classified=classified,
                             missing_fields=missing, warnings=warnings)


# ————————————————————————————————————————————————————————————————
# 数据源风险/过渡诚实提示（对齐用户「合规风险点」清单：LiDAR 停采过渡 + 分辨率适配）
# ————————————————————————————————————————————————————————————————

# LiDAR 生物量锚点源状态（诚实：GEDI 停采、ICESat-2 接替、句芒号待接入）
LIDAR_TRANSITION: tuple[tuple[str, str, str], ...] = (
    ("GEDI", LC_RETIRED, "已于 2023 年停采 → 仅作历史基线锚点（历史 AGB 空间分布/回溯基准）"),
    ("ICESat-2 / ATL08", LC_OPERATIONAL, "在轨运行 → 冠层高度动态监测接替源（无直接 AGB 产品，须异速/实测标定）"),
    ("句芒号（陆碳卫星）", LC_PENDING, "国产主被动联合观测 → 数据/接口待开放，持续跟进后纳入（国产化+精度提升）"),
)


def lidar_transition_note() -> str:
    """生物量锚点 LiDAR 数据源过渡说明（报告/文档用）——诚实呈现 GEDI→ICESat-2→句芒号 的连续性方案。"""
    items = "；".join(f"{name}（{note}）" for name, _st, note in LIDAR_TRANSITION)
    return ("生物量锚点 LiDAR 数据源过渡：" + items
            + "。变化检测主链（Sentinel-2/-1）不依赖 LiDAR，故 GEDI 停采不影响本工具变化筛查连续性。")


def resolution_adequacy_note(resolution_m: float | None) -> str | None:
    """分辨率适配诚实提示：粗于阈值时提示对边界精划/小斑块的局限并建议高分补充。返回 None 表示无需提示。"""
    if resolution_m is None or resolution_m <= RESOLUTION_SUPPLEMENT_M:
        return None
    return (f"分辨率适配提示：当前主源分辨率 {resolution_m:g}m 满足 CCER ≥5m 要求，"
            "但对**边界精确划定 / 细碎小斑块识别**可能不足；边界复杂或地块细碎的项目区，"
            "建议引入高分二号 GF-2（0.8m）/ 高分六号 GF-6（2m）作补充（须采购授权，本工具不代拉）。")
