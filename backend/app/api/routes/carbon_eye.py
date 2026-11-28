import contextlib
import csv
import os
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app.auth.guard import require_write
from app.reports.renderers import write_carbon_eye_report
from app.schemas.carbon_eye import CarbonEyeJobResponse, CarbonEyeRunResponse
from app.schemas.common import StrictnessMode
from app.services.carbon_eye import (
    create_carbon_eye_job,
    persist_carbon_eye_report,
    summarize_plots,
)
from app.services.gee_ingest import enrich_rows_with_gee
from app.services.persistence import create_job_record
from app.services.uploads import save_uploaded_file

router = APIRouter(prefix="/projects", tags=["carbon-eye-pack"])

# 仓库根：carbon_eye.py 在 backend/app/api/routes/ 下，parents[4] = 仓库根。
_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEMO_DATASETS = {
    "heilongjiang": {
        "csv": "data/demo/forest_plots.csv",
        "name": "合成林业碳汇演示区 A",
        "map_center": [30.01, 100.01],
    },
    "puer": {
        "csv": "data/demo/forest_plots.csv",
        "name": "合成林业碳汇演示区 B",
        "map_center": [30.01, 100.01],
    },
}


@contextlib.contextmanager
def _isolated_registry():
    """把飞轮存储临时指向一次性目录，使 demo 可复现且不污染生产池。"""
    prev = os.environ.get("FORESTCARBON_REGISTRY_DIR")
    tmp = tempfile.mkdtemp(prefix="fc-demo-reg-")
    os.environ["FORESTCARBON_REGISTRY_DIR"] = tmp
    try:
        yield tmp
    finally:
        if prev is None:
            os.environ.pop("FORESTCARBON_REGISTRY_DIR", None)
        else:
            os.environ["FORESTCARBON_REGISTRY_DIR"] = prev
        shutil.rmtree(tmp, ignore_errors=True)


def _demo_csv(dataset: str) -> tuple[dict, Path]:
    cfg = _DEMO_DATASETS.get(dataset)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"未知演示数据集：{dataset}")
    csv_path = _REPO_ROOT / cfg["csv"]
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail=f"演示数据缺失：{csv_path}")
    return cfg, csv_path


def _run_demo_core(dataset: str, source: str, on_progress=None, domain: str | None = None):
    """碳眼 demo 核心（同步/SSE 共用）：隔离注册表 + 可选 GEE 真拉 → summary + 报告。

    on_progress(step,total,label) 供 SSE 实时进度；None 即普通同步跑。
    domain：领域碳画像名（forestry/soil/bluecarbon…）；None=林业默认。
    """
    cfg, csv_path = _demo_csv(dataset)
    with _isolated_registry() as tmp:
        run_csv = str(csv_path)
        source_note = None
        source_meta = None
        if source == "gee":
            with csv_path.open("r", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            enriched, meta = enrich_rows_with_gee(rows)
            if meta["source"] == "gee":
                run_csv = str(Path(tmp) / "gee_enriched.csv")
                # 稀疏特征（GEDI 点上常缺）令各行键不齐；fieldnames 取全行并集，否则 writerows 抛错
                fieldnames: list[str] = []
                for row in enriched:
                    for k in row:
                        if k not in fieldnames:
                            fieldnames.append(k)
                with open(run_csv, "w", encoding="utf-8", newline="") as fh:
                    writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
                    writer.writeheader()
                    writer.writerows(enriched)
                source_note = f"数据源：Earth Engine 在线真拉（项目 {meta.get('project')}）。"
                if meta.get("s1_note"):
                    source_note += f" Sentinel-1 覆盖回退：{meta['s1_note']}。"
                source_meta = {"source": "gee", "s1_window_used": meta.get("s1_window_used"),
                               "s1_note": meta.get("s1_note")}
            else:
                source_note = (f"数据源：请求 GEE 但不可用，已降级本地代表性数据。"
                               f"真实原因：{meta.get('reason')}")
        summary = summarize_plots(cfg["name"], StrictnessMode.STANDARD, run_csv,
                                  source_meta=source_meta, carbon_model=domain,
                                  on_progress=on_progress)
        if source_note:
            summary.notes.insert(0, source_note)
        # 主核验报告内嵌卫星遥感变化证据（若该数据集已生成/缓存遥感证据）
        report_path = write_carbon_eye_report(summary, None, rs_evidence=_load_rs_evidence(dataset))
    # 全模式操作审计（等保 B2）：记录一次核验运行（数据源/精度/存证哈希）
    from app.services.persistence import record_audit_event
    record_audit_event("carbon_eye.demo_run", project_name=cfg["name"],
                       detail={"dataset": dataset, "source": source, "r2": summary.r2,
                               "provenance_hash": summary.provenance_hash})
    return summary, str(report_path)


@router.get("/{project_id}/carbon-eye/demo", response_model=CarbonEyeRunResponse)
def run_carbon_eye_demo(project_id: str, dataset: str = "heilongjiang",
                        source: str = "local", domain: str | None = None) -> CarbonEyeRunResponse:
    """真实跑通碳眼引擎（多源适配→特征底座→飞轮训练→外推→存证），返回真实 summary。

    source=local：用仓库内代表性数据集；source=gee：先从 Earth Engine 在线真拉
    S2/S1/GEDI 特征（未授权/无网则明确降级本地，并在 notes 留真实原因）。
    在隔离的临时注册表中运行，故重复点击结果可复现、不污染生产飞轮池。
    """
    del project_id
    summary, report_path = _run_demo_core(dataset, source, domain=domain)
    return CarbonEyeRunResponse(summary=summary, report_path=report_path)


@router.get("/{project_id}/carbon-eye/demo-stream")
def stream_carbon_eye_demo(project_id: str, dataset: str = "heilongjiang",
                           source: str = "local", domain: str | None = None):
    """SSE 实时进度：碳眼全链路逐阶段推送 `progress` 事件，收尾 `done`（或 `error`）。

    前端用 EventSource 消费，驱动进度条。管线在线程内跑，进度经队列转发为 text/event-stream。
    """
    del project_id
    import json
    import queue
    import threading

    from fastapi.responses import StreamingResponse

    q: queue.Queue = queue.Queue()

    def on_progress(step: int, total: int, label: str) -> None:
        q.put({"type": "progress", "step": step, "total": total, "label": label})

    def run() -> None:
        try:
            summary, report_path = _run_demo_core(dataset, source, on_progress=on_progress,
                                                  domain=domain)
            q.put({"type": "done", "summary": summary.model_dump(), "report_path": report_path})
        except Exception as exc:  # noqa: BLE001  失败也如实推给前端，不静默
            q.put({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            q.put(None)

    threading.Thread(target=run, daemon=True, name="carbon-eye-stream").start()

    def gen():
        yield f"data: {json.dumps({'type': 'start', 'dataset': dataset, 'source': source}, ensure_ascii=False)}\n\n"
        while True:
            item = q.get()
            if item is None:
                break
            yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/{project_id}/carbon-eye/anchor-demo")
def icesat2_anchor_demo(project_id: str, coef: float = 5.0) -> dict:
    """展示 Q7 修复：ICESat-2 备源近似生物量锚点系数【可配置】且【全程留痕】。

    真实跑适配层（非写死）：GEDI 停采时用冠层高度 × coef 作近似锚点，
    provenance 明确标 `icesat-2(approx,coef=k)`；有主锚点（GEDI）时不走近似。
    """
    del project_id
    from app.adapters import build_default_registry, resolve_sample

    reg = build_default_registry(gedi_available=False, icesat2_biomass_coef=coef)
    approx_samples = []
    for h in (12.0, 18.0, 24.0):
        s = resolve_sample({"lat": 45.31, "lon": 127.58, "atl08_canopy_h": h}, registry=reg)
        approx_samples.append({
            "canopy_h": h,
            "biomass_anchor": s.features.get("biomass_anchor"),
            "provenance": s.provenance.get("biomass_anchor"),
        })
    reg_primary = build_default_registry(gedi_available=True)
    s_primary = resolve_sample(
        {"lat": 45.31, "lon": 127.58, "gedi_agbd": 95.0, "atl08_canopy_h": 18.0},
        registry=reg_primary,
    )
    return {
        "coef": coef,
        "approx_samples": approx_samples,
        "with_primary_anchor": {
            "biomass_anchor": s_primary.features.get("biomass_anchor"),
            "provenance": s_primary.provenance.get("biomass_anchor"),
        },
    }


@router.get("/{project_id}/carbon-eye/flywheel-demo")
def carbon_eye_flywheel_demo(project_id: str, dataset: str = "heilongjiang",
                             stages: int = 3) -> dict:
    """真实飞轮曲线：把数据集切成 N 份，模拟 N 个项目逐个并入同生态区累积池，
    每阶段在【累积池】上重训并回收真实 CV 指标——池 11→22→32 是真跑出来的，非写死。
    """
    del project_id
    cfg, csv_path = _demo_csv(dataset)
    with csv_path.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = reader.fieldnames or []
        rows = list(reader)
    stages = max(2, min(stages, len(rows)))
    # 均匀切成 stages 份（各阶段是"新项目"，带来新样地，池累积）
    chunks: list[list[dict]] = [[] for _ in range(stages)]
    for i, row in enumerate(rows):
        chunks[i % stages].append(row)

    points: list[dict] = []
    with _isolated_registry() as tmp:
        for i in range(stages):
            chunk = chunks[i]
            if not chunk:
                continue
            stage_csv = Path(tmp) / f"stage_{i}.csv"
            with stage_csv.open("w", encoding="utf-8", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=header)
                writer.writeheader()
                writer.writerows(chunk)
            stage_summary = summarize_plots(
                f"{cfg['name']}-项目{chr(ord('A') + i)}",
                StrictnessMode.STANDARD, str(stage_csv),
            )
            points.append({
                "stage": chr(ord("A") + i),
                "pool": stage_summary.pool_samples,
                "r2": stage_summary.r2,
                "rmse": stage_summary.rmse,
                "model_version": stage_summary.model_version,
                "model_status": stage_summary.model_status,
            })
    return {"dataset": dataset, "name": cfg["name"], "points": points}


_REQUIRED_PLOT_COLS = ("lat", "lon", "agb_mg_ha")


def _validate_plots_csv(path: str) -> None:
    """校验上传样地 CSV：必需列齐全 + ≥1 行可解析。不合格抛 422——**早失败**，
    不入队、不进异步核验、不污染共享飞轮池（审计 E1 相关：真实上传会累积进生产池）。
    """
    try:
        with open(path, encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"样地 CSV 无法读取：{exc}") from exc
    if not rows:
        raise HTTPException(status_code=422, detail="样地 CSV 为空")
    cols = {c for c in rows[0].keys() if c}
    missing = [c for c in _REQUIRED_PLOT_COLS if c not in cols]
    if missing:
        raise HTTPException(status_code=422,
                            detail=f"样地 CSV 缺必需列：{missing}（须含 lat,lon,agb_mg_ha）")

    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    if not any(_num(r.get("lat")) is not None and _num(r.get("lon")) is not None for r in rows):
        raise HTTPException(status_code=422, detail="样地 CSV 无任何行的 lat/lon 可解析为坐标")
    if not any(_num(r.get("agb_mg_ha")) is not None for r in rows):
        raise HTTPException(status_code=422,
                            detail="样地 CSV 无任何行的 agb_mg_ha（训练标签）可解析为数值")


@router.post("/{project_id}/carbon-eye/run", response_model=CarbonEyeRunResponse)
def run_carbon_eye(
    project_id: str,
    project_name: str = Form(...),
    strictness_mode: StrictnessMode = Form(StrictnessMode.STANDARD),
    plots_file: UploadFile = File(...),
    gedi_file: UploadFile | None = File(None),
    domain: str | None = Form(None),
) -> CarbonEyeRunResponse:
    del project_id
    saved_plots = save_uploaded_file(project_name, "carbon-eye", plots_file)
    _validate_plots_csv(saved_plots)
    saved_gedi = save_uploaded_file(project_name, "carbon-eye", gedi_file) if gedi_file else None
    summary = summarize_plots(project_name, strictness_mode, saved_plots, saved_gedi,
                              carbon_model=domain)
    report_path = write_carbon_eye_report(summary, None)
    persist_carbon_eye_report(summary, str(report_path))
    return CarbonEyeRunResponse(summary=summary, report_path=str(report_path))


class GeeExportRequest(BaseModel):
    aoi_bbox: list[float]                 # [min_lon, min_lat, max_lon, max_lat]
    prefix: str                           # GCS 对象名前缀
    window: dict | None = None
    bucket: str | None = None             # 覆盖 settings.gee_gcs_bucket
    scale_m: int | None = None
    use_landsat: bool = False


@router.post("/{project_id}/gee-export/jobs")
def dispatch_gee_export(project_id: str, payload: GeeExportRequest) -> dict:
    """派发大区域整栅格 EE→GCS 异步导出任务；worker 起任务并有界轮询。

    返回 job_id；用 GET /projects/{id}/jobs/{job_id} 查状态（完成后 report_path=gs:// 路径）。
    需服务账号有 GCS 桶写权限 + EE 导出权限；缺失则任务落 failed 并写真实原因（降级不隐藏）。
    """
    del project_id
    if len(payload.aoi_bbox) != 4:
        raise HTTPException(status_code=422, detail="aoi_bbox 须为 [min_lon,min_lat,max_lon,max_lat]")
    job_id = f"gx-{uuid4().hex[:10]}"
    create_job_record(job_id, payload.prefix, StrictnessMode.STANDARD.value,
                      "gee_export", payload.model_dump())
    return {"job_id": job_id, "status": "queued",
            "message": "整栅格导出任务已入队；worker 将起 EE→GCS 导出并轮询。"}


@router.get("/{project_id}/data-sources/status")
def data_sources_status(project_id: str) -> dict:
    """数据源**真实可用性**快照：适配层各源 probe() + GEE 在线状态。

    供前端"卫星数据源接入"面板真实渲染（此前是写死的静态标签）。
    GEE 可用性会触发一次真实后端调用（结果内部缓存），不可用则返真实原因。
    """
    del project_id
    from app.adapters.registry import build_default_registry
    from app.ingest.gee import availability_report

    reg = build_default_registry()
    adapters = [
        {"name": p.source_name, "kind": p.kind.value, "available": bool(p.available),
         "priority": p.priority, "note": p.note}
        for p in reg.probe_all() if p.source_name != "raw-numeric"
    ]
    return {"adapters": adapters, "gee": availability_report()}


# 遥感证据（任务2）：demo 项目边界（小班矢量）+ 时间窗
@router.get("/compliance/data-source/validate")
def validate_data_source(name: str, resolution: float | None = None,
                         license_type: str | None = None) -> dict:
    """数据源合规门禁：源名（+可选分辨率/授权类型）→ 合法性/涉密/溯源完整性判定。

    禁用源（百度/高德/谷歌地球/无授权拼接）→ legal=False 硬阻断；分辨率优于 0.5m → classified 涉密警示。
    合法源（S2/Landsat/高分/吉林一号…）→ 返回预填合规参数模板 + verdict。
    """
    from dataclasses import asdict

    from app.compliance.data_source import assess_data_source, is_banned, resolve_source_template

    banned = is_banned(name)
    record = resolve_source_template(name)
    if resolution is not None:
        record.spatial_resolution_m = float(resolution)
    if license_type:
        record.license_type = license_type
    verdict = assess_data_source(record)
    return {"query": {"name": name, "resolution": resolution, "license_type": license_type},
            "banned": bool(banned), "banned_hit": banned,
            "record": asdict(record), "verdict": asdict(verdict)}


_RS_DEMO = {
    "heilongjiang": {"boundary": "data/demo/project_boundary.geojson",
                     "baseline": {"start": "2019-06-01", "end": "2019-09-15"},
                     "monitoring": {"start": "2024-06-01", "end": "2024-09-15"},
                     "expect_afforestation": False, "name": "合成林业碳汇演示区 A（非真实项目）",
                     "meta": {"domain": "forestry",
                              "data_source": {"license_type": "public_open"}}},
    # 蓝碳流程演示复用合成边界；仅展示接口与报告结构，不代表真实项目结果。
    "mangrove": {"boundary": "data/demo/project_boundary.geojson",
                 "baseline": {"start": "2019-01-01", "end": "2019-04-30"},
                 "monitoring": {"start": "2024-01-01", "end": "2024-04-30"},
                 "expect_afforestation": False, "corroborate_sar": True,
                 "name": "合成蓝碳变化演示区（非真实项目）",
                 "meta": {"domain": "bluecarbon",
                          "methodology": "红树林营造（滨海蓝碳）· CCER 首批方法学之一",
                          "note": "遥感变化筛查：红树林 NDVI 显著下降=疑似损毁/退化，供 DOE 靶向现场核查；"
                                  "非法定碳汇量核算。冬季少云窗口（1–4 月）避开华南雨季。"}},
}


def _rs_cache_dir():
    d = _REPO_ROOT / "artifacts" / "rs_evidence"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_rs_evidence(dataset: str) -> dict | None:
    """取该数据集**已缓存**的遥感证据（供主核验报告内嵌卫星影像）。

    未缓存则返 None——不在此处真拉（避免拖慢每次主报告/页面自动 demo）；
    用户在"遥感变化证据"卡点一次"加载 demo 证据"即落盘，之后主报告自动带影像。
    """
    import json as _json
    cache = _rs_cache_dir() / f"{dataset}.json"
    if not cache.is_file():
        return None
    try:
        d = _json.loads(cache.read_text(encoding="utf-8"))
        return d if d.get("ok") and d.get("annotated_png") else None
    except Exception:  # noqa: BLE001
        return None


def _rs_build_and_cache(boundary: dict, baseline: dict, monitoring: dict, name: str,
                        expect_afforestation: bool, cache_key: str, meta: dict | None = None,
                        refresh: bool = False, on_progress=None,
                        corroborate_sar: bool = False) -> dict:
    """共享：build_evidence + 落盘缓存。demo/upload 共用。meta=项目元信息（方法学/计入期…）供报告。

    `on_progress(step,total,label)` 供 SSE 实时进度；缓存命中时直接补发"完成"事件。
    `corroborate_sar`：淹水场景（蓝碳）用 S1 VH 佐证疑点，区分真损毁与潮汐/物候假阳。
    """
    import json as _json
    cache = _rs_cache_dir() / f"{cache_key}.json"
    if cache.is_file() and not refresh:
        if on_progress:
            on_progress(1, 1, "命中缓存")
        return {**_json.loads(cache.read_text(encoding="utf-8")), "cached": True}
    from app.services.rs_evidence import build_evidence
    # CGCS2000 GeoTIFF 成果写入 artifacts/reports/（可经 /reports/view 下载）
    geotiff_out = str(_REPO_ROOT / "artifacts" / "reports" / f"{cache_key}_cgcs2000.tif")
    ev = build_evidence(None, baseline, monitoring, expect_afforestation=expect_afforestation,
                        corroborate_sar=corroborate_sar,
                        boundary_geojson=boundary, geotiff_out=geotiff_out,
                        on_progress=on_progress)
    payload = {"ok": ev.ok, "reason": ev.reason, "name": name, "meta": meta or {},
               "baseline": baseline, "monitoring": monitoring,
               "baseline_png": ev.baseline_png, "monitoring_png": ev.monitoring_png,
               "annotated_png": ev.annotated_png, "anomalies": ev.anomalies, "stats": ev.stats,
               "boundary_rings": ev.boundary_rings, "cache_key": cache_key, "cached": False}
    if ev.ok:
        cache.write_text(_json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


@router.get("/{project_id}/rs-evidence/demo")
def rs_evidence_demo(project_id: str, dataset: str = "heilongjiang", refresh: bool = False) -> dict:
    """遥感变化证据（真影像 + NDVI 变化 + 疑点标注）——任务2 拳头功能（demo 用内置边界）。"""
    del project_id
    import json as _json
    cfg = _RS_DEMO.get(dataset)
    if not cfg:
        raise HTTPException(status_code=404, detail=f"未知 rs-evidence 数据集：{dataset}")
    boundary = _json.loads((_REPO_ROOT / cfg["boundary"]).read_text(encoding="utf-8"))
    return _rs_build_and_cache(boundary, cfg["baseline"], cfg["monitoring"], cfg["name"],
                               cfg["expect_afforestation"], dataset, cfg.get("meta"), refresh,
                               corroborate_sar=cfg.get("corroborate_sar", False))


def _resolve_run_params(dataset: str, baseline_start: str, baseline_end: str,
                        monitoring_start: str, monitoring_end: str, domain: str):
    """校验客户自选时间窗/区域/领域 → (cfg, boundary, baseline, monitoring, meta, cache_key)。

    run 与 run-stream 共用。缓存键只由「区域 + 时间窗」决定（domain 仅报告元信息，不分叉影像缓存）；
    默认窗口复用原 demo 缓存。坏日期/先后颠倒 → 422。
    """
    import hashlib
    import json as _json
    import re as _re

    cfg = _RS_DEMO.get(dataset)
    if not cfg:
        raise HTTPException(status_code=404, detail=f"未知区域：{dataset}")

    def _norm(v: str, fallback: str) -> str:
        v = (v or "").strip()
        if not v:
            return fallback
        if not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise HTTPException(status_code=422, detail=f"日期格式须为 YYYY-MM-DD：{v}")
        return v

    baseline = {"start": _norm(baseline_start, cfg["baseline"]["start"]),
                "end": _norm(baseline_end, cfg["baseline"]["end"])}
    monitoring = {"start": _norm(monitoring_start, cfg["monitoring"]["start"]),
                  "end": _norm(monitoring_end, cfg["monitoring"]["end"])}
    if not (baseline["start"] < baseline["end"] and monitoring["start"] < monitoring["end"]):
        raise HTTPException(status_code=422, detail="每个时间范围的起始须早于结束")
    if not (baseline["end"] <= monitoring["start"]):
        raise HTTPException(status_code=422, detail="基线期须早于监测期")

    boundary = _json.loads((_REPO_ROOT / cfg["boundary"]).read_text(encoding="utf-8"))
    meta = dict(cfg.get("meta") or {})
    if domain:
        meta["domain"] = domain

    if baseline == cfg["baseline"] and monitoring == cfg["monitoring"]:
        cache_key = dataset
    else:
        h = hashlib.sha1(f"{dataset}|{baseline}|{monitoring}".encode()).hexdigest()[:10]
        cache_key = f"{dataset}_{h}"
    return cfg, boundary, baseline, monitoring, meta, cache_key


@router.get("/{project_id}/rs-evidence/run")
def rs_evidence_run(project_id: str, dataset: str = "heilongjiang",
                    baseline_start: str = "", baseline_end: str = "",
                    monitoring_start: str = "", monitoring_end: str = "",
                    domain: str = "", refresh: bool = False) -> dict:
    """在**预置地理位置**上按客户**自定义时间范围/领域**跑变化检测（只读安全：用内置边界，不接受上传）。

    让客户自己选时间窗与区域（而非写死）。返回带 `cache_key`（=报告 token）的证据；
    报告经 /reports/multiview?token=… 生成。慢窗口首拉建议用 run-stream 看实时进度。
    """
    del project_id
    cfg, boundary, baseline, monitoring, meta, cache_key = _resolve_run_params(
        dataset, baseline_start, baseline_end, monitoring_start, monitoring_end, domain)
    return _rs_build_and_cache(boundary, baseline, monitoring, cfg["name"],
                               cfg["expect_afforestation"], cache_key, meta, refresh,
                               corroborate_sar=cfg.get("corroborate_sar", False))


@router.get("/{project_id}/rs-evidence/run-stream")
def rs_evidence_run_stream(project_id: str, dataset: str = "heilongjiang",
                           baseline_start: str = "", baseline_end: str = "",
                           monitoring_start: str = "", monitoring_end: str = "",
                           domain: str = "", refresh: bool = False):
    """同 run，但 **SSE 实时进度**（检索/基线/监测/检测/出图/完成 逐阶段推 `progress`，收尾 `done`）。

    首次自定义时间窗真拉境内 S2 约 ~1–2 分钟，前端用 EventSource 驱动进度条，等待体验更好。
    EventSource 不能设头 → 令牌走 ?access_token=（guard 已支持）。缓存命中则秒回一条 done。
    """
    del project_id
    import json
    import queue
    import threading

    from fastapi.responses import StreamingResponse

    cfg, boundary, baseline, monitoring, meta, cache_key = _resolve_run_params(
        dataset, baseline_start, baseline_end, monitoring_start, monitoring_end, domain)

    q: queue.Queue = queue.Queue()

    def on_progress(step: int, total: int, label: str) -> None:
        q.put({"type": "progress", "step": step, "total": total, "label": label})

    def run() -> None:
        try:
            payload = _rs_build_and_cache(boundary, baseline, monitoring, cfg["name"],
                                          cfg["expect_afforestation"], cache_key, meta, refresh,
                                          on_progress=on_progress,
                                          corroborate_sar=cfg.get("corroborate_sar", False))
            q.put({"type": "done", "payload": payload})
        except Exception as exc:  # noqa: BLE001  失败也如实推给前端
            q.put({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            q.put(None)

    threading.Thread(target=run, daemon=True, name="rs-run-stream").start()

    def gen():
        yield f"data: {json.dumps({'type': 'start', 'name': cfg['name']}, ensure_ascii=False)}\n\n"
        while True:
            item = q.get()
            if item is None:
                break
            yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/{project_id}/rs-evidence/upload")
def rs_evidence_upload(
    project_id: str,
    boundary_file: UploadFile = File(...),
    project_name: str = Form("我的项目"),
    baseline_start: str = Form("2019-06-01"), baseline_end: str = Form("2019-09-15"),
    monitoring_start: str = Form("2024-06-01"), monitoring_end: str = Form("2024-09-15"),
    expect_afforestation: bool = Form(False),
    methodology: str = Form(""), crediting_period: str = Form(""), monitoring_period: str = Form(""),
    domain: str = Form("forestry"), authorization_ref: str = Form(""),
    project_data_source: str = Form(""),
    _w: dict = Depends(require_write),   # 演示只读账号禁止上传
) -> dict:
    """**用户上传自己项目的边界 geojson** → 真拉两期影像 + 变化检测 + 疑点（仅边界内）+ 面积。

    返回带 `cache_key` 的证据（前端据此生成报告）。边界+时间窗+合规溯源字段决定缓存键，重复上传秒回。
    `domain`/`authorization_ref`/`project_data_source`：项目侧合规溯源（见 `_rs_parse_upload`）。
    """
    del project_id
    boundary, baseline, monitoring, meta, cache_key = _rs_parse_upload(
        boundary_file, baseline_start, baseline_end, monitoring_start, monitoring_end,
        expect_afforestation, methodology, crediting_period, monitoring_period,
        domain, authorization_ref, project_data_source)
    return _rs_build_and_cache(boundary, baseline, monitoring, project_name,
                               expect_afforestation, cache_key, meta)


def _rs_parse_upload(boundary_file, baseline_start, baseline_end, monitoring_start,
                     monitoring_end, expect_afforestation, methodology, crediting_period,
                     monitoring_period, domain="forestry", authorization_ref="",
                     project_data_source=""):
    """解析上传的边界 + 时间窗 → (boundary, baseline, monitoring, meta, cache_key)。坏 geojson 抛 422。

    合规溯源（P3）：`domain` 决定方法学/外业抽样；`authorization_ref` 填报告"采购/授权凭证"占位；
    `project_data_source` 记项目**申报**数据源（地块识别用的高分/吉林一号等采购源），与工具变化检测所用
    Sentinel-2 分列——诚实：不改工具实际分析源(S2)，只补项目侧溯源声明。
    """
    import hashlib
    import json as _json
    try:
        boundary = _json.loads(boundary_file.file.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"边界 geojson 解析失败：{exc}") from exc
    baseline = {"start": baseline_start, "end": baseline_end}
    monitoring = {"start": monitoring_start, "end": monitoring_end}
    meta = {"methodology": methodology, "crediting_period": crediting_period,
            "monitoring_period": monitoring_period, "domain": (domain or "forestry").strip()}
    # 采购凭证/申报源都归到"项目申报数据源"侧——工具变化检测所用 S2 是免费公开源、无采购凭证，
    # 不把项目采购号塞进 S2 记录（避免暗示 S2 被采购）。诚实分列。
    if authorization_ref.strip():
        meta["authorization_ref"] = authorization_ref.strip()
    if project_data_source.strip():
        meta["project_data_source"] = project_data_source.strip()
    key_src = _json.dumps([boundary, baseline, monitoring, expect_afforestation,
                           meta.get("domain"), authorization_ref, project_data_source],
                          ensure_ascii=False)
    cache_key = "up_" + hashlib.sha1(key_src.encode()).hexdigest()[:12]
    return boundary, baseline, monitoring, meta, cache_key


@router.post("/{project_id}/rs-evidence/upload-stream")
def rs_evidence_upload_stream(
    project_id: str,
    boundary_file: UploadFile = File(...),
    project_name: str = Form("我的项目"),
    baseline_start: str = Form("2019-06-01"), baseline_end: str = Form("2019-09-15"),
    monitoring_start: str = Form("2024-06-01"), monitoring_end: str = Form("2024-09-15"),
    expect_afforestation: bool = Form(False),
    methodology: str = Form(""), crediting_period: str = Form(""), monitoring_period: str = Form(""),
    domain: str = Form("forestry"), authorization_ref: str = Form(""),
    project_data_source: str = Form(""),
    _w: dict = Depends(require_write),   # 演示只读账号禁止上传
):
    """上传边界 → **SSE 实时进度**（校验/基线/监测/检测/出图/完成 逐阶段推 `progress`，收尾 `done`）。

    前端用 fetch 读 text/event-stream（EventSource 不能带文件），驱动进度条。管线在线程内跑。
    """
    del project_id
    import json
    import queue
    import threading

    from fastapi.responses import StreamingResponse

    boundary, baseline, monitoring, meta, cache_key = _rs_parse_upload(
        boundary_file, baseline_start, baseline_end, monitoring_start, monitoring_end,
        expect_afforestation, methodology, crediting_period, monitoring_period,
        domain, authorization_ref, project_data_source)

    q: queue.Queue = queue.Queue()

    def on_progress(step: int, total: int, label: str) -> None:
        q.put({"type": "progress", "step": step, "total": total, "label": label})

    def run() -> None:
        try:
            payload = _rs_build_and_cache(boundary, baseline, monitoring, project_name,
                                          expect_afforestation, cache_key, meta,
                                          on_progress=on_progress)
            q.put({"type": "done", "payload": payload})
        except Exception as exc:  # noqa: BLE001  失败也如实推给前端
            q.put({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            q.put(None)

    threading.Thread(target=run, daemon=True, name="rs-upload-stream").start()

    def gen():
        yield f"data: {json.dumps({'type': 'start', 'name': project_name}, ensure_ascii=False)}\n\n"
        while True:
            item = q.get()
            if item is None:
                break
            yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/{project_id}/rs-evidence/report")
def rs_evidence_report(project_id: str, dataset: str = "heilongjiang", token: str = "") -> dict:
    """遥感辅助验证报告（对齐 CEC 实施细则 §9）→ 可查看/下载。

    `token`（上传返回的 cache_key）优先——渲染用户上传项目的证据；否则用 demo dataset 的缓存。
    产出 HTML+PDF 到 artifacts/reports/，返回可 /reports/view 的文件名。
    """
    del project_id
    import json as _json
    if token:
        safe_token = Path(token).name        # 防路径穿越（token 查询串可控）
        cache = _rs_cache_dir() / f"{safe_token}.json"
        if not safe_token or not cache.is_file():
            raise HTTPException(status_code=404, detail="证据缓存不存在（先上传/加载证据）")
        ev = _json.loads(cache.read_text(encoding="utf-8"))
        slug = safe_token
    else:
        if dataset not in _RS_DEMO:
            raise HTTPException(status_code=422, detail=f"未知数据集 dataset={dataset}")
        ev = rs_evidence_demo("_", dataset=dataset)
        slug = dataset
    if not ev.get("ok"):
        raise HTTPException(status_code=503, detail=f"遥感证据不可用：{ev.get('reason')}")
    from app.reports.pdf import html_to_pdf
    from app.services.rs_evidence import render_evidence_report_html

    html = render_evidence_report_html(ev)
    out = _REPO_ROOT / "artifacts" / "reports" / f"遥感辅助验证报告_{slug}.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)
    path, fmt = html_to_pdf(html, str(out))
    return {"ok": True, "report_path": path, "format": fmt, "filename": Path(path).name}


# 视角/模式 → 中文成果名（客户分层报告，用户设计模板）
_VIEW_LABEL = {"doe": "DOE证据包", "dev": "开发公司核查报告", "owner": "业主管理摘要"}


@router.get("/{project_id}/reports/multiview/data")
def multiview_data(project_id: str, dataset: str = "heilongjiang", token: str = "") -> dict:
    """角色工作台用的证据体检数据（= 报告模板变量，JSON）。

    前端三角色工作台（业主/开发公司/DOE）据此渲染「风险灯/合规体检/方法学自检/待补清单」，
    与 /reports/multiview 出的 Word 同源（build_view_data），不重算证据。token 优先，否则 demo。
    """
    del project_id
    import json as _json

    from app.reports.multiview import build_view_data

    if token:
        safe_token = Path(token).name
        cache = _rs_cache_dir() / f"{safe_token}.json"
        if not safe_token or not cache.is_file():
            raise HTTPException(status_code=404, detail="证据缓存不存在（先上传/加载证据）")
        ev = _json.loads(cache.read_text(encoding="utf-8"))
    else:
        if dataset not in _RS_DEMO:
            raise HTTPException(status_code=422, detail=f"未知数据集 dataset={dataset}")
        ev = rs_evidence_demo("_", dataset=dataset)
    if not ev.get("ok"):
        raise HTTPException(status_code=503, detail=f"遥感证据不可用：{ev.get('reason')}")
    data = build_view_data(ev)
    # 附一份数据源合规裁决（工具真产出，供体检红绿灯），annotated 图供业主/DOE 展示
    data["compliance_verdict"] = (ev.get("stats") or {}).get("compliance", {})
    data["annotated_png"] = ev.get("annotated_png", "")
    return data


@router.get("/{project_id}/reports/multiview")
def multiview_report(project_id: str, view: str = "doe", mode: str = "filing",
                     dataset: str = "heilongjiang", token: str = "",
                     fmt: str = "docx") -> dict:
    """客户分层报告（DOE/开发公司/业主三视角 × filing/doe_full 双模式）→ 真 .docx / HTML。

    模板套用客户设计的 `templates/reports/{base_report,doe_view,dev_view,owner_view}.html`
    （继承 base 基类 + report_mode 开关 + DOCX 兼容）。数据取自 rs-evidence 缓存（token 优先，否则 demo）。
    `fmt`=docx（真 .docx，pandoc；缺则告警降级 .doc）/ html。产出经 /reports/view/{filename} 查看下载。
    """
    del project_id
    import json as _json

    from app.reports.multiview import MODES, VIEWS, render_report, render_report_docx

    if view not in VIEWS:
        raise HTTPException(status_code=422, detail=f"未知视角 view={view}（doe/dev/owner）")
    if mode not in MODES:
        raise HTTPException(status_code=422, detail=f"未知模式 mode={mode}（filing/doe_full）")
    if token:
        # 防路径穿越：token 来自查询串（攻击者可控），basename 化后再拼缓存/成果文件名，
        # 使其无法用 ../ 逃出缓存目录（读）或 artifacts/reports（写）。
        safe_token = Path(token).name
        cache = _rs_cache_dir() / f"{safe_token}.json"
        if not safe_token or not cache.is_file():
            raise HTTPException(status_code=404, detail="证据缓存不存在（先上传/加载证据）")
        ev = _json.loads(cache.read_text(encoding="utf-8"))
        slug = safe_token
        ev_cache_path = cache
    else:
        if dataset not in _RS_DEMO:          # 白名单校验（同时避免 dataset 进文件名逃逸）
            raise HTTPException(status_code=422, detail=f"未知数据集 dataset={dataset}")
        ev = rs_evidence_demo("_", dataset=dataset)
        slug = dataset
        ev_cache_path = _rs_cache_dir() / f"{dataset}.json"
    if not ev.get("ok"):
        raise HTTPException(status_code=503, detail=f"遥感证据不可用：{ev.get('reason')}")

    label = _VIEW_LABEL.get(view, view)
    stem = _REPO_ROOT / "artifacts" / "reports" / f"{label}_{mode}_{slug}"
    stem.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "html":
        html = render_report(view, ev, mode)
        path = stem.with_suffix(".html")
        path.write_text(html, encoding="utf-8")
        return {"ok": True, "report_path": str(path), "format": "html",
                "filename": path.name, "view": view, "mode": mode}
    if fmt == "pdf":
        from app.reports.pdf import html_to_pdf
        pdf_path = stem.with_suffix(".pdf")
        # PDF 缓存：证据缓存没变（.pdf 比证据 .json 新）→ 直接复用已渲染的，
        # 免掉 WeasyPrint 重渲（含 3 张 base64 影像的报告很重）——重复下载/后台预渲染秒回。
        if (pdf_path.is_file() and ev_cache_path.is_file()
                and pdf_path.stat().st_mtime >= ev_cache_path.stat().st_mtime):
            return {"ok": True, "report_path": str(pdf_path), "format": "pdf",
                    "filename": pdf_path.name, "view": view, "mode": mode, "cached": True}
        html = render_report(view, ev, mode)
        path, out_fmt = html_to_pdf(html, str(pdf_path))
        return {"ok": True, "report_path": path, "format": out_fmt,
                "filename": Path(path).name, "view": view, "mode": mode}
    path, out_fmt = render_report_docx(view, ev, str(stem), mode)
    return {"ok": True, "report_path": path, "format": out_fmt,
            "filename": Path(path).name, "view": view, "mode": mode}


@router.get("/{project_id}/pilot/metrics")
def pilot_metrics(project_id: str, dataset: str = "mangrove") -> dict:
    """试点量化：据某数据集的 RS 变化检测证据算靶向/ROI 指标。

    工具侧指标（疑点/SAR 置信/靶向点位）始终真出；命中率/省人天/ROI 仅在
    data/real/<dataset>/ 下放了 pilot_config.json + pilot_ground_truth.csv（真实平行跑）时才算，
    否则诚实占位——绝不编造命中率。
    """
    del project_id
    import json as _json

    from app.services.pilot_metrics import compute_pilot_metrics, load_pilot_inputs

    cfg = _RS_DEMO.get(dataset)
    if not cfg:
        raise HTTPException(status_code=404, detail=f"未知数据集：{dataset}")
    cache = _rs_cache_dir() / f"{dataset}.json"
    if not cache.is_file():
        raise HTTPException(status_code=404,
                            detail="无 RS 证据缓存，请先在遥感证据卡「加载 demo 证据」。")
    rs = _json.loads(cache.read_text(encoding="utf-8"))
    cost, gt = load_pilot_inputs(_REPO_ROOT / "data" / "real" / dataset)
    m = compute_pilot_metrics(rs, cost_model=cost, ground_truth=gt)
    return {"dataset": dataset, "name": rs.get("name", dataset), **m.to_dict()}


@router.get("/{project_id}/audit/events")
def get_audit_events(project_id: str, limit: int = 50) -> dict:
    """全模式操作审计事件（等保 B2）：任何存储模式常开，追加式，供合规核验/看板。"""
    del project_id
    from app.services.persistence import list_audit_events
    return {"events": list_audit_events(limit=min(max(limit, 1), 500))}


@router.get("/{project_id}/jobs/{job_id}")
def get_job(project_id: str, job_id: str) -> dict:
    """查任务状态（含 gee_export）。completed 时 report_path 为 gs:// 目标。"""
    del project_id
    from app.services.persistence import get_job_record
    rec = get_job_record(job_id)
    if not rec:
        raise HTTPException(status_code=404, detail=f"未找到任务 {job_id}")
    progress = None
    if rec.get("progress_json"):
        import json as _json
        with contextlib.suppress(Exception):
            progress = _json.loads(rec["progress_json"])
    return {"job_id": job_id, "status": rec.get("status"), "job_type": rec.get("job_type"),
            "report_path": rec.get("report_path"), "error_message": rec.get("error_message"),
            "progress": progress}


@router.post("/{project_id}/carbon-eye/jobs/dispatch", response_model=CarbonEyeJobResponse)
def dispatch_carbon_eye(
    project_id: str,
    project_name: str = Form(...),
    strictness_mode: StrictnessMode = Form(StrictnessMode.STANDARD),
    plots_file: UploadFile = File(...),
    gedi_file: UploadFile | None = File(None),
) -> CarbonEyeJobResponse:
    del project_id
    saved_plots = save_uploaded_file(project_name, "carbon-eye", plots_file)
    _validate_plots_csv(saved_plots)  # 早失败：坏 CSV 不入队、不进异步核验、不污染共享池
    saved_gedi = save_uploaded_file(project_name, "carbon-eye", gedi_file) if gedi_file else None
    response = create_carbon_eye_job(project_name, strictness_mode)
    create_job_record(
        response.job_id,
        project_name,
        strictness_mode.value,
        "carbon_eye",
        {
            "project_name": project_name,
            "strictness_mode": strictness_mode.value,
            "plots_file": saved_plots,
            "gedi_file": saved_gedi,
            "output_html_file": None,
        },
    )
    return response
