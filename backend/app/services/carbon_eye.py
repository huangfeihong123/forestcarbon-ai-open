from __future__ import annotations

from collections.abc import Callable
from csv import DictReader
from pathlib import Path
from uuid import uuid4

from app.adapters import resolve_sample
from app.domains import resolve_domain_profile
from app.ml import eco_router, provenance
from app.ml.biomass import BiomassModel, feature_importance, train_biomass_model
from app.ml.extrapolation import CarbonModel, extrapolate
from app.ml.feature_base import discover_feature_schema, get_feature_extractor
from app.ml.registry import (
    append_samples,
    load_pool,
    register_model,
    registered_regions,
    save_model_artifact,
)
from app.schemas.carbon_eye import CarbonEyeJobResponse, CarbonEyeMetric, CarbonEyeSummary
from app.schemas.common import JobStatus, StrictnessMode
from app.services.persistence import save_report_run

DEFAULT_IMAGE_WINDOW = {
    "baseline_start": "2023-05-01", "baseline_end": "2023-09-30",
    "monitoring_start": "2024-05-01", "monitoring_end": "2024-09-30",
}
PARAMS_VERSION = "carbon-eye-params-v2"

# 碳眼全链路阶段（供 SSE 实时进度条；顺序即执行顺序）
CARBON_EYE_STAGES = (
    "多源适配 + 特征底座",
    "飞轮并入生态区累积池",
    "生态区路由",
    "训练 + 交叉验证 + 不确定性",
    "拟合全量模型并落盘",
    "空间外推 → 碳储量",
    "变量重要性解释",
    "哈希链存证",
)


def _to_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def create_carbon_eye_job(project_name: str, strictness_mode: StrictnessMode) -> CarbonEyeJobResponse:
    del project_name
    return CarbonEyeJobResponse(
        job_id=f"ce-{uuid4().hex[:10]}",
        status=JobStatus.QUEUED,
        strictness_mode=strictness_mode,
        message="碳眼核验包任务已创建。",
    )


def summarize_plots(project_name: str, strictness_mode: StrictnessMode, plots_file: str,
                    gedi_file: str | None = None, grid_file: str | None = None,
                    image_time_window: dict | None = None,
                    source_meta: dict | None = None,
                    carbon_model: CarbonModel | str | None = None,
                    on_progress: Callable[[int, int, str], None] | None = None) -> CarbonEyeSummary:
    """碳眼核验包（V2 引擎）：三级验证链 + 飞轮 + 空间外推 + 解释 + 存证。

    流程：
      样地行 → 多源适配层归一 → 特征底座（大模型/手工，自动降级）
      → 并入生态区累积样本池（飞轮）→ 在【整个池】上训练（非仅当前项目）
      → 生态区路由 → CatBoost/RF + K折 + 跨区留一 + bootstrap
      → 空间外推到栅格 → 碳储量换算 → 变量重要性解释 → 哈希链存证。
    """
    image_time_window = image_time_window or DEFAULT_IMAGE_WINDOW
    # 领域画像（E3+E4+E5 收口）：默认林业（数值/文案口径不变）；换领域传 domain 名或画像对象。
    _dp_spec = carbon_model.name if isinstance(carbon_model, CarbonModel) else carbon_model
    domain_profile = resolve_domain_profile(_dp_spec)
    cmodel = carbon_model if isinstance(carbon_model, CarbonModel) else domain_profile.carbon_model
    methodology = domain_profile.methodology
    _total = len(CARBON_EYE_STAGES)

    def _emit(step: int) -> None:
        if on_progress is not None:
            on_progress(step, _total, CARBON_EYE_STAGES[step - 1])

    with Path(plots_file).open("r", encoding="utf-8") as handle:
        rows = list(DictReader(handle))

    forest_types = sorted({row.get("forest_type", "unknown") for row in rows})
    eco_regions = {row.get("eco_region") for row in rows if row.get("eco_region")}
    eco_region = (sorted(eco_regions)[0] if eco_regions else "northeast").strip().lower()
    forest_zones = {row.get("forest_zone") for row in rows if row.get("forest_zone")}
    forest_zone = sorted(forest_zones)[0] if forest_zones else "cold-temperate"
    data_source_levels = {row.get("data_source_level") for row in rows if row.get("data_source_level")}
    data_source_level = sorted(data_source_levels)[0] if data_source_levels else "field"

    # ---- 1. 多源适配层 + 特征底座（大模型优先，自动降级手工特征）----
    _emit(1)
    #    先归一全部样本，再从数据自动发现特征 schema（垂直通用化），
    #    最后按统一 schema 提特征，保证向量维度跨样本一致。
    extractor = get_feature_extractor(prefer="foundation")
    resolved = [resolve_sample(dict(row)) for row in rows]
    # 备源近似锚点留痕：若任一样本的 biomass_anchor 来自 ICESat-2 异速生长近似
    # （provenance 形如 icesat-2(approx,coef=k)），报告须显式提示"非实测、备源近似"。
    approx_anchor_provs = sorted({
        s.provenance.get("biomass_anchor", "") for s in resolved
        if s.provenance.get("biomass_anchor", "").startswith("icesat-2(approx")
    })
    if hasattr(extractor, "set_schema"):
        extractor.set_schema(discover_feature_schema(resolved))
    plot_coords: list[tuple[float, float]] = []
    new_samples: list[dict] = []
    feature_names: list[str] = []
    for row, sample in zip(rows, resolved, strict=True):  # 同长（resolved 由 rows 逐行构造）
        fv = extractor.extract(sample)
        feature_names = fv.names
        plot_coords.append((_to_float(row.get("lat")), _to_float(row.get("lon"))))
        new_samples.append({
            "x": fv.values, "y": _to_float(row.get("agb_mg_ha")),
            "forest_zone": row.get("forest_zone", forest_zone),
            "project": project_name, "plot_id": row.get("plot_id", ""),
        })

    # ---- 2. 飞轮：并入生态区累积样本池，在整个池上训练 ----
    _emit(2)
    pool_total = append_samples(eco_region, new_samples)
    X, y, pool_zones = load_pool(eco_region)
    if not X:  # 极端兜底
        X = [s["x"] for s in new_samples]
        y = [s["y"] for s in new_samples]
    # 维度对齐：跨项目特征 schema 可能漂移，统一 pad/truncate 到当前 schema 维度
    target_dim = len(feature_names) if feature_names else (len(X[0]) if X else 0)
    X = [(row[:target_dim] + [0.0] * (target_dim - len(row))) for row in X]
    pool_regions = [eco_region] * len(X)

    # ---- 3. 生态区路由（依据池规模而非写死精度）----
    _emit(3)
    decision = eco_router.route(eco_region, pool_total, registered_regions=registered_regions())

    # ---- 4. 训练 + 全套验证 + 不确定性（在累积池上）----
    _emit(4)
    result = train_biomass_model(
        X, y, regions=pool_regions,
        feature_backend=extractor.backend, feature_names=feature_names,
    )
    cv = result.cv_metrics.rounded()
    r2, rmse, mae, bias = cv.r2, cv.rmse, cv.mae, cv.bias
    ci_low, ci_high = result.ci_low, result.ci_high
    avg_agb = result.agb_mean

    # ---- 5. 拟合可复用全量模型并落盘（飞轮工件）----
    _emit(5)
    full_model = BiomassModel.fit(X, y, feature_names)
    record = register_model(
        project_name=project_name, eco_region=decision.eco_region,
        forest_zone=forest_zone, model_backend=result.model_backend,
        feature_backend=result.feature_backend, metrics=result.to_dict()["cv_metrics"],
        train_hash=result.train_hash, n_samples=result.n_samples, pool_samples=pool_total,
    )
    try:
        save_model_artifact(record["artifact_version"], full_model)
    except Exception:  # noqa: BLE001
        pass

    # ---- 6. 空间外推 → 碳储量（MVP：以样地点构造演示栅格；生产期接 GEE 栅格）----
    _emit(6)
    grid_cells = _build_grid_cells(rows, feature_names, grid_file)
    extra = extrapolate(full_model, grid_cells, X, feature_names, carbon_model=cmodel)

    # ---- 7. 变量重要性解释（合规：可复现计算逻辑）----
    _emit(7)
    importance = feature_importance(X, y, feature_names)

    # ---- 8. 存证哈希链 ----
    _emit(8)
    prov_extra = {"total_co2e_mg": extra.total_co2e_mg, "cv_rmse": rmse,
                  "carbon_model": extra.carbon_model,
                  "methodology": methodology.domain,
                  "methodology_status": methodology.methodology_status}
    # 数据源附加留痕（如 GEE S1 覆盖缺口回退窗）：存进哈希链，报告可查
    if source_meta:
        for k in ("source", "s1_window_used", "s1_note"):
            if source_meta.get(k) is not None:
                prov_extra[k] = source_meta[k]
    prov = provenance.append_record(
        project_name=project_name, model_version=record["version"],
        image_time_window=image_time_window, params_version=PARAMS_VERSION,
        plot_coords=plot_coords, model_backend=result.model_backend,
        feature_backend=result.feature_backend,
        extra=prov_extra,
    )
    chain_ok = provenance.verify_chain(project_name)

    # ---- 9. 无缝持久化到 PostGIS（已配置 DATABASE_URL 时；未配置/缺依赖则静默跳过）----
    _persist_to_spatial_db(
        project_name, decision.eco_region, forest_zone, rows, record,
        full_model_path=record.get("artifact_version"),
        prediction={
            "model_version": record["version"],
            "total_agb_mg": extra.total_agb_mg, "total_carbon_mg": extra.total_carbon_mg,
            "total_co2e_mg": extra.total_co2e_mg,
            "agb_confidence_interval_low": ci_low, "agb_confidence_interval_high": ci_high,
            "carbon_strata": extra.to_dict()["strata"],
        },
        metrics=result.to_dict()["cv_metrics"], pool_total=pool_total,
        model_backend=result.model_backend, feature_backend=result.feature_backend,
        train_hash=result.train_hash, provenance_hash=prov["record_hash"],
    )

    representativeness_status = "good" if len(rows) >= 2 and len(forest_types) >= 2 else "warning"
    loro = result.loro_metrics.rounded() if result.loro_metrics else None

    notes = [
        "本结果为碳眼核验包真实建模与核验评估，不替代正式地面详查；法定碳汇量以地面实测为准。",
        f"飞轮：本项目 {len(rows)} 个样地已并入 [{eco_region}] 生态区累积样本池，现池规模 n={pool_total}（在整个池上训练）。",
        f"特征底座 backend：{result.feature_backend}；模型 backend：{result.model_backend}；模型版本：{record['version']}。",
        decision.reason,
        # 话术收敛（实测跨区迁移为负 R²）：区内 CV ≠ 可跨生态区迁移，二者勿混。
        "精度口径说明：R² 为**本生态区内交叉验证**结果，仅代表同生态区、同特征口径下的拟合能力，"
        "**不代表可跨生态区迁移**——实测跨生态区迁移（如东北↔西南）R² 为负（详见 "
        "scripts/run_cross_region_transfer.py）。故换生态区必须在当地累积样本、由飞轮升为区内验证，"
        "不得直接套用他区模型。",
    ]
    notes.extend(result.notes)
    if gedi_file:
        notes.append(f"已挂接 GEDI 锚点文件：{gedi_file}")
    if approx_anchor_provs:
        notes.append(
            "生物量锚点提示：部分样地缺主锚点，已用 ICESat-2 冠层高度 × 异速生长系数作"
            f"**近似占位**（{'；'.join(approx_anchor_provs)}），系非实测、非文献定标，"
            "生产期应按林型/生态区标定后替换；系数经 provenance 全程留痕。"
        )
    notes.append(f"95% 项目区汇总 AGB 置信区间（bootstrap）：[{ci_low}, {ci_high}] mg/ha。")
    if loro is not None:
        notes.append(f"跨生态区留一验证：RMSE={loro.rmse}, R²={loro.r2}（跨区迁移风险参考）。")
    notes.append(f"空间外推：{extra.cell_count} 单元，项目区碳储量 ≈ {extra.total_carbon_mg} Mg C ≈ {extra.total_co2e_mg} Mg CO2e。")
    notes.extend(extra.notes)
    # 方法学画像留痕（多领域）：方法学名/编号/依据 + 诚实状态标注。
    _meth_code = f"（{methodology.methodology_code}）" if methodology.methodology_code else ""
    notes.append(
        f"方法学画像：{methodology.methodology_name}{_meth_code}；碳库：{'、'.join(methodology.carbon_pools) or '—'}；"
        f"依据：{'；'.join(methodology.legal_basis) or '—'}。{methodology.note}"
    )
    if methodology.methodology_status != "ccer_methodology":
        notes.append(
            "⚠ 方法学状态提示：该领域**尚无全国 CCER 方法学**（属国家战略关注/探索方向），"
            "本工具输出仅为遥感监测与风险筛查，**不得对外表述为已核证减排量**。"
        )
    if source_meta and source_meta.get("s1_note"):
        notes.append(
            f"数据源留痕：Sentinel-1 覆盖缺口触发窗口回退 —— {source_meta['s1_note']}；"
            f"实际 S1 窗口 {source_meta.get('s1_window_used')}。SAR 与光学/AGB 时相不一致，"
            "相关精度须按时相对齐重评（勿直接对外报回退窗 SAR 的高精度）。"
        )
    notes.append(f"存证：哈希 {prov['record_hash'][:12]}…，链完整性={'通过' if chain_ok else '异常'}。")
    notes.append(
        "样地数量或林型覆盖偏少，样地代表性需人工复核。"
        if representativeness_status == "warning"
        else "样地数量和林型覆盖达到最小 CCER 演示门槛。"
    )

    return CarbonEyeSummary(
        project_name=project_name,
        strictness_mode=strictness_mode,
        template_version="carbon-eye-pack-v2",
        plot_count=len(rows),
        forest_types=forest_types,
        representativeness_status=representativeness_status,
        metrics=[
            CarbonEyeMetric(name="avg_agb_mg_ha", value=round(avg_agb, 2)),
            CarbonEyeMetric(name="forest_type_count", value=len(forest_types)),
            CarbonEyeMetric(name="pool_samples", value=pool_total),
            CarbonEyeMetric(name="eco_region", value=decision.eco_region),
            CarbonEyeMetric(name="forest_zone", value=forest_zone),
            CarbonEyeMetric(name="model_status_label", value=decision.model_status_label),
            CarbonEyeMetric(name="model_backend", value=result.model_backend),
            CarbonEyeMetric(name="feature_backend", value=result.feature_backend),
            CarbonEyeMetric(name="total_co2e_mg", value=extra.total_co2e_mg),
            CarbonEyeMetric(name="carbon_model", value=extra.carbon_model),
        ],
        notes=notes,
        eco_region=decision.eco_region,
        forest_zone=forest_zone,
        data_source_level=data_source_level,
        model_status=decision.model_status,
        model_status_label=decision.model_status_label,
        r2=r2, rmse=rmse, mae=mae, bias=bias,
        agb_confidence_interval_low=ci_low,
        agb_confidence_interval_high=ci_high,
        pool_samples=pool_total,
        model_version=record["version"],
        model_backend=result.model_backend,
        feature_backend=result.feature_backend,
        loro_rmse=loro.rmse if loro else None,
        loro_r2=loro.r2 if loro else None,
        carbon_fraction=extra.carbon_fraction,
        carbon_model=extra.carbon_model,
        quantity_label=extra.quantity_label,
        methodology_name=methodology.methodology_name,
        methodology_code=methodology.methodology_code,
        methodology_status=methodology.methodology_status,
        carbon_pools=list(methodology.carbon_pools),
        legal_basis=list(methodology.legal_basis),
        domain_disclaimer=methodology.disclaimer,
        total_agb_mg=extra.total_agb_mg,
        total_carbon_mg=extra.total_carbon_mg,
        total_co2e_mg=extra.total_co2e_mg,
        low_confidence_cells=extra.low_confidence_cells,
        carbon_strata=[s for s in extra.to_dict()["strata"]],
        feature_importance=importance,
        provenance_hash=prov["record_hash"],
        chain_verified=chain_ok,
        image_time_window=image_time_window,
    )


def _build_grid_cells(rows: list[dict], feature_names: list[str],
                      grid_file: str | None) -> list[dict]:
    """构造空间外推栅格单元。

    生产期：grid_file 指向 GEE/国产平台导出的整区特征栅格（每单元一行）。
    MVP：无 grid_file 时，以样地点为种子构造演示栅格（每样地点扩成若干单元），
    使碳储量统计表可运行；report 中会标注此为演示栅格。
    """
    cells: list[dict] = []
    if grid_file and Path(grid_file).exists():
        with Path(grid_file).open("r", encoding="utf-8") as handle:
            for row in DictReader(handle):
                feats = {k: _to_float(v) for k, v in row.items() if k in feature_names}
                cells.append({"features": feats, "forest_type": row.get("forest_type", "unknown")})
        return cells
    # 演示栅格：每个样地点周边扩 4 个单元（轻微扰动特征）
    for row in rows:
        sample = resolve_sample(dict(row))
        base = {n: sample.get(n, 0.0) for n in feature_names}
        ft = row.get("forest_type", "unknown")
        for k in range(4):
            feats = {n: v * (1.0 + 0.03 * (k - 1.5)) for n, v in base.items()}
            cells.append({"features": feats, "forest_type": ft})
    return cells


def _persist_to_spatial_db(project_name, eco_region, forest_zone, rows, record,
                           full_model_path, prediction, metrics, pool_total,
                           model_backend, feature_backend, train_hash, provenance_hash) -> None:
    """最佳努力写入 PostGIS。未配置 DATABASE_URL 或缺 sqlalchemy 时静默跳过。"""
    try:
        from app.core.config import settings
        if not settings.database_url:
            return
        from app.db import init_db
        from app.db import repository as repo

        init_db()
        pid = repo.upsert_project(project_name, eco_region=eco_region, forest_zone=forest_zone)
        repo.save_plots(pid, [dict(r) for r in rows])
        repo.save_biomass_model(
            model_version=record["version"], eco_region=eco_region, forest_zone=forest_zone,
            model_backend=model_backend, feature_backend=feature_backend,
            pool_samples=pool_total, metrics=metrics, train_hash=train_hash,
            artifact_path=str(full_model_path),
        )
        repo.save_biomass_prediction(pid, prediction)
        repo.write_audit("carbon_eye_run", project_name=project_name,
                         detail={"provenance_hash": provenance_hash, "model_version": record["version"]})
    except Exception as exc:  # noqa: BLE001  持久化失败不阻断核验产出——但不静默，留真因
        import logging
        logging.getLogger("forestcarbon.persist").warning(
            "PostGIS 持久化失败（不阻断核验产出）：%s: %s", type(exc).__name__, str(exc)[:300])


def persist_carbon_eye_report(summary: CarbonEyeSummary, report_path: str) -> None:
    save_report_run(summary, report_path, "carbon_eye")