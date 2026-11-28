"""Google Earth Engine 在线接入：样地点 → 标准 raw 特征字典。

设计要点（对齐 `docs/问题清单与分批攻坚计划.md` 批次1 / Q1）：
- **只做"原始卫星 → 标准 raw 字典"这一层**：产出的键与 `app.adapters.sources`
  约定完全一致（ndvi/nbr/optical_change/optical_coverage/vv/vh/vh_vv_ratio/
  sar_change/gedi_agbd/gedi_rh98），于是 `resolve_sample` → 引擎链路**零改动**。
- **认证走 service account**（`ee.ServiceAccountCredentials`），密钥路径从配置/环境读，
  不硬编码、不落库（对齐 D7）。
- **自动降级**：`ee` 依赖缺失 / 密钥缺失 / 未授权 / 无网 任一 → `is_available()=False`，
  调用方回退本地 CSV/演示数据；`last_error` 保留真实原因，**降级不隐藏**。
- 云掩膜 / 合成口径沿用 `gee/scripts/boundary_guard_lite.js`：S2 QA60 掩云 +
  CLOUDY_PIXEL_PERCENTAGE 阈值 + 中值合成；S1 IW VV/VH 中值；基线 vs 监测双窗差分。

小样地（数十点）用单次 `reduceRegions` 批量取值，避免逐点 getInfo 的配额/超时。
大区域整栅格导出（`ee.batch.Export` → GCS）留待生产期，接进 job_queue。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import settings

# 与 adapters/sources.py 约定一致的标准 raw 键。
# 核心键：S2/S1/GEDI 主链，可用时总会尝试并出（GEDI 稀疏点上可能缺）。
GEE_CORE_KEYS = (
    "ndvi", "nbr", "optical_change", "optical_coverage",
    "vv", "vh", "vh_vv_ratio", "sar_change",
    "gedi_agbd", "gedi_rh98",
)
# Landsat 光学备源键：仅当 use_landsat=True 才并出；LandsatAdapter 只在 S2 未提供时采用。
GEE_LANDSAT_KEYS = (
    "landsat_ndvi", "landsat_nbr", "landsat_optical_change", "landsat_optical_coverage",
)
# 合并候选：fetch/merge 按此遍历，各键"present 才并入"，故可选键缺失不报错。
GEE_RAW_KEYS = GEE_CORE_KEYS + GEE_LANDSAT_KEYS

DEFAULT_WINDOW = {
    "baseline_start": "2023-05-01", "baseline_end": "2023-09-30",
    "monitoring_start": "2024-05-01", "monitoring_end": "2024-09-30",
}


def _default_key_path() -> str:
    """未显式配置时，探测仓库根 google_key/*.json。"""
    if settings.gee_service_account_key:
        return settings.gee_service_account_key
    repo_root = Path(__file__).resolve().parents[3]
    key_dir = repo_root / "google_key"
    if key_dir.is_dir():
        keys = sorted(key_dir.glob("*.json"))
        if keys:
            return str(keys[0])
    return ""


@dataclass
class GEEAdapter:
    """GEE 在线接入器。构造零副作用；首次 `is_available()` 才尝试认证（结果缓存）。"""

    key_path: str = field(default_factory=_default_key_path)
    project: str = ""
    scale_m: int = 0
    cloud_pct: int = 0
    use_landsat: bool = False    # True 时并出 Landsat 光学备源（深档期/S2 空洞补位）
    _ready: bool | None = field(default=None, init=False, repr=False)
    last_error: str = field(default="", init=False)
    # S1 实际使用窗口 + 降级原因（provenance 留痕，降级不隐藏）
    s1_window_used: dict | None = field(default=None, init=False, repr=False)
    s1_note: str = field(default="", init=False)

    def __post_init__(self) -> None:
        self.project = self.project or settings.gee_project
        self.scale_m = self.scale_m or settings.gee_scale_m
        self.cloud_pct = self.cloud_pct or settings.gee_cloud_pct

    # --------------------------- 可用性 / 认证 ---------------------------
    def _key_project(self) -> str:
        if self.project:
            return self.project
        if self.key_path and Path(self.key_path).exists():
            try:
                return json.loads(Path(self.key_path).read_text())["project_id"]
            except Exception:  # noqa: BLE001
                return ""
        return ""

    def is_available(self) -> bool:
        """ee 可导入 + 密钥存在 + Initialize + 一次 trivial getInfo 均成功才算可用。

        任一失败返回 False，并把真实原因写入 last_error（不抛异常、不静默）。
        失败原因同时打 WARNING 日志——供生产用 `docker compose logs app` 监控
        GEE 授权/配额/网络问题（quota 限流会体现在 last_error）。
        """
        if self._ready is not None:
            return self._ready
        self._ready = self._try_init()
        if not self._ready:
            import logging
            logging.getLogger("forestcarbon.gee").warning("GEE 不可用：%s", self.last_error)
        return self._ready

    def _try_init(self) -> bool:
        try:
            import ee  # 延迟导入：无依赖环境也能 import 本模块
        except ModuleNotFoundError as exc:
            self.last_error = f"earthengine-api 未安装：{exc}"
            return False
        if not self.key_path or not Path(self.key_path).exists():
            self.last_error = f"GEE 服务账号密钥缺失（key_path={self.key_path!r}）"
            return False
        proj = self._key_project()
        try:
            info = json.loads(Path(self.key_path).read_text())
            creds = ee.ServiceAccountCredentials(info["client_email"], self.key_path)
            ee.Initialize(creds, project=proj or None)
            ee.Number(1).getInfo()  # 触发真实后端调用，验证授权
        except Exception as exc:  # noqa: BLE001  网络/IAM/未注册 EE 等
            self.last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
            return False
        self.last_error = ""
        return True

    # --------------------------- 特征拉取 ---------------------------
    def fetch_features(self, points: list[dict],
                       window: dict | None = None) -> list[dict]:
        """批量拉取：points=[{lat, lon, ...}]，返回每点合并了 GEE 标准特征的新 dict。

        不可用时抛 RuntimeError（调用方据 is_available 提前降级；此处保底）。
        """
        if not self.is_available():
            raise RuntimeError(f"GEE 不可用：{self.last_error}")
        import ee

        window = window or DEFAULT_WINDOW
        aoi = self._points_aoi(ee, points)
        stack = self._feature_stack(ee, window, aoi)

        fc = ee.FeatureCollection([
            ee.Feature(ee.Geometry.Point([float(p["lon"]), float(p["lat"])]),
                       {"_idx": i})
            for i, p in enumerate(points)
        ])
        sampled = stack.reduceRegions(
            collection=fc, reducer=ee.Reducer.mean(), scale=self.scale_m,
        ).getInfo()

        by_idx: dict[int, dict] = {}
        for feat in sampled.get("features", []):
            props = feat.get("properties", {})
            by_idx[int(props.get("_idx", -1))] = props

        out: list[dict] = []
        for i, p in enumerate(points):
            merged = dict(p)
            props = by_idx.get(i, {})
            for key in GEE_RAW_KEYS:
                val = props.get(key)
                if val is not None:
                    merged[key] = float(val)
            out.append(merged)
        return out

    def _points_aoi(self, ee, points: list[dict]):
        """由样地点包围盒构造 AOI（含 ~0.05° 缓冲），供 S2/S1 filterBounds。

        没有 filterBounds 时 median() 会对**全球**影像取合成、coverage 分母取全球景数，
        既慢又错（见 debug_s1）。加 AOI 后合成局部化、coverage 语义正确、并能探测覆盖缺口。
        """
        lons = [float(p["lon"]) for p in points]
        lats = [float(p["lat"]) for p in points]
        buf = 0.05
        return ee.Geometry.Rectangle(
            [min(lons) - buf, min(lats) - buf, max(lons) + buf, max(lats) + buf]
        )

    def _s1_iw(self, ee, aoi):
        """帽儿山口径的 S1 IW 双极化集合（仅 bounds+过滤，未按时间切）。"""
        return (ee.ImageCollection("COPERNICUS/S1_GRD")
                .filterBounds(aoi)
                .filter(ee.Filter.eq("instrumentMode", "IW"))
                .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
                .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH"))
                .select(["VV", "VH"]))

    def _resolve_s1_window(self, ee, aoi, window: dict, min_scenes: int = 4) -> dict | None:
        """在 AOI 上求一个**真有 S1 覆盖**的 (baseline, monitoring) 窗口。

        背景：Sentinel-1B 于 2021-12 失效后，NE 中国（含帽儿山）2022–2024 无 S1 采集，
        默认监测窗（2024）恰落在覆盖空洞里 → size=0（见 debug_s1b 实测）。
        策略：先试请求窗；不足则在 AOI 上按年统计覆盖，取「最近的两个达阈值年」作监测/基线，
        月-日跨度沿用请求窗（生长季）。全无覆盖 → 返回 None（vv/vh 交由 CSV/anchor 兜底）。
        实际所用窗口 + 原因写入 self.s1_window_used / self.s1_note（provenance 不隐藏）。
        """
        s1 = self._s1_iw(ee, aoi)
        req_mon = s1.filterDate(window["monitoring_start"], window["monitoring_end"])
        if int(req_mon.size().getInfo()) >= min_scenes:
            self.s1_window_used = dict(window)
            self.s1_note = "requested window OK"
            return dict(window)

        # 请求窗覆盖不足 → 逐年统计（含未来年，S1C 2025 起恢复）
        mon_start = window["monitoring_start"]
        try:
            req_year = int(mon_start[:4])
        except (ValueError, TypeError):
            req_year = 2024
        years = list(range(2015, req_year + 3))

        # 生长季月-日跨度沿用请求窗（"-05-01" 之类），逐年**在该子窗内**统计——
        # 与后面 median 实际使用的窗一致，避免"全年够、但生长季空"导致 median 落空。
        def md(key: str) -> str:
            return window[key][4:]

        good = []
        for y in years:
            n = int(s1.filterDate(f"{y}{md('monitoring_start')}",
                                  f"{y}{md('monitoring_end')}").size().getInfo())
            if n >= min_scenes:
                good.append(y)
        if not good:
            self.s1_window_used = None
            self.s1_note = "no S1 coverage over AOI in any year (post-S1B gap)"
            return None

        mon_y = good[-1]                                   # 最近可用年作监测
        base_y = good[-2] if len(good) > 1 else mon_y      # 次近年作基线

        # 窗口末端不得落在未来（今天之后）：EE 只有已采景，记录窗口须与现实一致，
        # 否则 provenance 读起来像"用了还没发生的观测"。clamp 到今天。
        from datetime import date
        today = date.today().isoformat()

        def clamp(d: str) -> str:
            return today if d > today else d

        resolved = {
            "baseline_start": f"{base_y}{md('baseline_start')}",
            "baseline_end": clamp(f"{base_y}{md('baseline_end')}"),
            "monitoring_start": f"{mon_y}{md('monitoring_start')}",
            "monitoring_end": clamp(f"{mon_y}{md('monitoring_end')}"),
        }
        self.s1_window_used = resolved
        partial = resolved["monitoring_end"] == today
        self.s1_note = (f"requested {window['monitoring_start'][:4]} had "
                        f"<{min_scenes} S1 scenes over AOI (post-S1B gap); "
                        f"fell back to monitoring={mon_y}, baseline={base_y}"
                        + ("（监测窗未满，末端已 clamp 到今天）" if partial else ""))
        return resolved

    def _landsat_optical(self, ee, aoi, window: dict):
        """Landsat C2 L2 光学备源 → landsat_ndvi/nbr/optical_change/optical_coverage 波段。

        **跨传感器谐调**：把 L5/L7/L8/L9 各自的 SR 波段统一重命名为 RED/NIR/SWIR2，
        故**深档期 1984- 亦可用**（L5 1984–2012、L7 1999–、L8 2013–、L9 2021–；filterDate 自然选中当期传感器）。
        波段映射差异：L8/L9 红=SR_B4/近红=SR_B5/SWIR2=SR_B7；L5/L7 红=SR_B3/近红=SR_B4/SWIR2=SR_B7。
        QA_PIXEL 掩云（bit3 云 / bit4 云影）+ C2 L2 定标（SR = DN×0.0000275 − 0.2）。
        """
        def prep(red_b, nir_b, swir2_b):
            def f(img):
                qa = img.select("QA_PIXEL")
                clear = qa.bitwiseAnd(1 << 3).eq(0).And(qa.bitwiseAnd(1 << 4).eq(0))
                sr = (img.select([red_b, nir_b, swir2_b], ["RED", "NIR", "SWIR2"])
                      .multiply(0.0000275).add(-0.2).updateMask(clear))
                return sr.copyProperties(img, ["system:time_start"])
            return f

        # (collection_id, 红, 近红, SWIR2)
        _SENSORS = (
            ("LANDSAT/LC09/C02/T1_L2", "SR_B4", "SR_B5", "SR_B7"),
            ("LANDSAT/LC08/C02/T1_L2", "SR_B4", "SR_B5", "SR_B7"),
            ("LANDSAT/LE07/C02/T1_L2", "SR_B3", "SR_B4", "SR_B7"),
            ("LANDSAT/LT05/C02/T1_L2", "SR_B3", "SR_B4", "SR_B7"),
        )

        def col(start, end):
            parts = [ee.ImageCollection(cid).filterBounds(aoi).filterDate(start, end)
                     .map(prep(r, n, s)) for cid, r, n, s in _SENSORS]
            merged = parts[0]
            for p in parts[1:]:
                merged = merged.merge(p)
            return merged

        b0, b1 = window["baseline_start"], window["baseline_end"]
        m0, m1 = window["monitoring_start"], window["monitoring_end"]
        base, mon = col(b0, b1), col(m0, m1)
        base_med, mon_med = base.median(), mon.median()

        ndvi_base = base_med.normalizedDifference(["NIR", "RED"])
        ndvi_mon = mon_med.normalizedDifference(["NIR", "RED"])
        nbr_mon = mon_med.normalizedDifference(["NIR", "SWIR2"])
        change = ndvi_base.subtract(ndvi_mon).abs()
        valid = mon.select("NIR").count()
        total = ee.Number(mon.size()).max(1)
        coverage = valid.divide(total).clamp(0, 1)

        return (ndvi_mon.rename("landsat_ndvi")
                .addBands(nbr_mon.rename("landsat_nbr"))
                .addBands(change.rename("landsat_optical_change"))
                .addBands(coverage.rename("landsat_optical_coverage")))

    def _feature_stack(self, ee, window: dict, aoi):
        """构造多波段特征影像（各波段即一个标准 raw 键），供 reduceRegions 一次取全。"""
        def mask_s2(img):
            qa = img.select("QA60")
            cloud = 1 << 10
            cirrus = 1 << 11
            m = qa.bitwiseAnd(cloud).eq(0).And(qa.bitwiseAnd(cirrus).eq(0))
            return img.updateMask(m).divide(10000)

        def s2(start, end):
            return (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
                    .filterBounds(aoi)
                    .filterDate(start, end)
                    .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", self.cloud_pct))
                    .map(mask_s2))

        b0, b1 = window["baseline_start"], window["baseline_end"]
        m0, m1 = window["monitoring_start"], window["monitoring_end"]

        # 逐源 addBands 到一个可能为 None 的 stack（任一源都可能空——如深档期 S2 不存在、
        # post-S1B 空洞、GEDI 稀疏）。空源跳过，绝不对 bandless median 做 normalizedDifference（会抛）。
        def _add(stack, bands):
            return bands if stack is None else stack.addBands(bands)

        stack = None
        s2_base, s2_mon = s2(b0, b1), s2(m0, m1)
        # S2 监测窗有影像才算 optical 波段（S2 2015 起；更早窗 size=0 → 跳过，交 Landsat 补位）
        if int(s2_mon.size().getInfo()) > 0:
            s2_mon_med = s2_mon.median()
            ndvi_mon = s2_mon_med.normalizedDifference(["B8", "B4"])
            nbr_mon = s2_mon_med.normalizedDifference(["B8", "B12"])
            valid = s2_mon.select("B8").count()
            total = ee.Number(s2_mon.size()).max(1)
            optical_coverage = valid.divide(total).clamp(0, 1)
            optical = (ndvi_mon.rename("ndvi")
                       .addBands(nbr_mon.rename("nbr"))
                       .addBands(optical_coverage.rename("optical_coverage")))
            # optical_change 需基线窗也有影像
            if int(s2_base.size().getInfo()) > 0:
                ndvi_base = s2_base.median().normalizedDifference(["B8", "B4"])
                optical = optical.addBands(ndvi_base.subtract(ndvi_mon).abs().rename("optical_change"))
            stack = _add(stack, optical)

        # Landsat 光学备源（深档期 1984-/S2 覆盖空洞补位）：并出 landsat_* 波段，
        # 由 LandsatAdapter 在 S2 未提供对应字段时才采用（主源永远优先）。
        if self.use_landsat:
            stack = _add(stack, self._landsat_optical(ee, aoi, window))

        # S1：解析出真有覆盖的窗口；若整片缺口则跳过 vv/vh/sar_change（交由 CSV/anchor 兜底）
        s1_win = self._resolve_s1_window(ee, aoi, window)
        if s1_win is not None:
            s1c = self._s1_iw(ee, aoi)
            s1_base = s1c.filterDate(s1_win["baseline_start"], s1_win["baseline_end"]).median()
            s1_mon = s1c.filterDate(s1_win["monitoring_start"], s1_win["monitoring_end"]).median()
            vv = s1_mon.select("VV")
            vh = s1_mon.select("VH")
            vh_vv_ratio = vh.divide(vv.abs().max(1e-6))
            sar_change = vh.subtract(s1_base.select("VH")).abs()
            stack = _add(stack, vv.rename("vv")
                         .addBands(vh.rename("vh"))
                         .addBands(vh_vv_ratio.rename("vh_vv_ratio"))
                         .addBands(sar_change.rename("sar_change")))

        # GEDI：L4A 足迹 AGBD、L2A 冠层高 rh98（稀疏，点上可能缺）
        gedi = (ee.ImageCollection("LARSE/GEDI/GEDI04_A_002_MONTHLY").select("agbd").mean()
                .rename("gedi_agbd")
                .addBands(ee.ImageCollection("LARSE/GEDI/GEDI02_A_002_MONTHLY")
                          .select("rh98").mean().rename("gedi_rh98")))
        stack = _add(stack, gedi)
        return stack


def availability_report(adapter: GEEAdapter | None = None) -> dict:
    """给报告/看板用的可用性快照（含真实降级原因，不隐藏）。"""
    adapter = adapter or GEEAdapter()
    ok = adapter.is_available()
    return {
        "available": ok,
        "key_configured": bool(adapter.key_path),
        "project": adapter._key_project(),
        "reason": "" if ok else adapter.last_error,
    }
