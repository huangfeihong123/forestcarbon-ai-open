import json
from pathlib import Path
from uuid import uuid4

from app.adapters import resolve_sample
from app.compliance.profiles import get_ccer_profile
from app.core.config import settings
from app.ml import provenance
from app.ml.change_detection import (
    ChangeScorer,
    risk_from_score,
    train_change_classifier,
)
from app.ml.feature_base import discover_feature_schema, get_feature_extractor
from app.schemas.boundary_guard import (
    AnomalyItem,
    BoundaryCheckJobResponse,
    BoundaryCheckRequest,
    BoundaryCheckSummary,
    DataAvailabilitySummary,
    FeedbackRequest,
    PlanningLayerUploadRequest,
    RoadExclusionUpdateRequest,
    RouteRecommendationResponse,
    RouteWaypoint,
)
from app.schemas.common import JobStatus, StrictnessMode
from app.services.persistence import save_artifact, save_feedback, save_report_run


def create_boundary_check_job(payload: BoundaryCheckRequest) -> BoundaryCheckJobResponse:
    return BoundaryCheckJobResponse(
        job_id=f"bg-{uuid4().hex[:10]}",
        status=JobStatus.QUEUED,
        strictness_mode=payload.strictness_mode,
        message="边界卫士 Lite 任务已创建，当前为最小骨架版本。",
    )


def _get_demo_feature_export_path() -> Path:
    return Path(__file__).resolve().parents[3] / "data" / "templates" / "boundary_guard_features.json"


def _artifacts_dir(*parts: str) -> Path:
    path = Path(__file__).resolve().parents[3] / "artifacts"
    for part in parts:
        path /= part
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _load_feature_rows(feature_export_file: str | None) -> list[dict]:
    path = Path(feature_export_file) if feature_export_file else _get_demo_feature_export_path()
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    if isinstance(payload, dict):
        rows = payload.get("features", [])
    else:
        rows = payload
    return rows


def _load_optional_json(file_path: str | None) -> dict:
    if not file_path:
        return {}

    path = Path(file_path)
    if not path.exists():
        return {}

    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    if isinstance(payload, dict):
        return payload
    return {"items": payload}


def _score_to_risk(
    optical_change: float,
    sar_change: float,
    near_road: bool,
    planning_payload: dict,
    road_payload: dict,
    optical_coverage: float,
) -> tuple[str, str, str, float]:
    if optical_coverage >= 0.35:
        opt_weight = 0.5
        sar_weight = 0.5
    elif optical_coverage >= 0.15:
        opt_weight = 0.2
        sar_weight = 0.8
    else:
        opt_weight = 0.0
        sar_weight = 1.0

    combined_score = optical_change * opt_weight + sar_change * sar_weight + (0.1 if near_road else 0.0)

    planning_status = str(planning_payload.get("verification_status", "missing"))
    if planning_status == "verified":
        combined_score -= 0.05
    elif planning_status in {"pending", "manual-upload"}:
        combined_score += 0.03
    elif planning_status == "missing":
        combined_score += 0.06

    excluded_segments = road_payload.get("exclusions", [])
    if near_road and excluded_segments:
        combined_score -= 0.08
    elif near_road and not excluded_segments:
        combined_score += 0.05

    combined_score = max(0.0, min(combined_score, 1.0))

    if combined_score >= 0.75:
        risk_level = "high"
        reason = "疑似显著变化且 SAR 信号强，需优先现场核查。"
        recommended_action = "优先核查并比对相邻时相影像与道路剔除结果。"
    elif combined_score >= 0.45:
        risk_level = "medium"
        reason = "存在中等强度扰动，建议结合人工判读确认。"
        recommended_action = "上传规划图层或道路矢量后重新复核。"
    else:
        risk_level = "low"
        reason = "变化信号较弱，更适合作为背景监测记录。"
        recommended_action = "保留为低优先级巡查点。"

    if abs(optical_change - sar_change) >= 0.35:
        reason += " 监测到光学与 SAR 变化结论不一致，可能存在假阳性或云影干扰，需重点核查。"

    return risk_level, reason, recommended_action, combined_score


def _build_change_scorer(feature_rows, resolved, extractor) -> ChangeScorer:
    """有变化标签则训练分类器，否则返回阈值法打分器（冷启动）。"""
    label_keys = ("change_label", "is_change", "label")
    labels = []
    has_label = False
    for r in feature_rows:
        v = next((r.get(k) for k in label_keys if r.get(k) is not None), None)
        if v is not None:
            has_label = True
        try:
            labels.append(int(float(v)) if v is not None else 0)
        except (TypeError, ValueError):
            labels.append(1 if str(v).lower() in {"true", "yes", "change"} else 0)
    if not has_label:
        return ChangeScorer(backend="threshold")
    schema = discover_feature_schema(resolved)
    X = [extractor.extract(s).values for s in resolved]
    return train_change_classifier(X, labels, schema)


def summarize_feature_export(
    project_name: str,
    strictness_mode: StrictnessMode,
    feature_export_file: str | None = None,
    planning_layer_file: str | None = None,
    road_exclusion_file: str | None = None,
) -> BoundaryCheckSummary:
    profile = get_ccer_profile(strictness_mode)
    feature_rows = _load_feature_rows(feature_export_file)
    planning_payload = _load_optional_json(planning_layer_file)
    road_payload = _load_optional_json(road_exclusion_file)
    planning_status = str(planning_payload.get("verification_status", "missing"))
    road_excluded = bool(road_payload.get("exclusions"))

    # 与碳眼共用底座：适配层归一 + 数据驱动 schema + 变化检测打分器
    extractor = get_feature_extractor(prefer="foundation")
    resolved = [resolve_sample(dict(r)) for r in feature_rows]
    if hasattr(extractor, "set_schema"):
        extractor.set_schema(discover_feature_schema(resolved))
    scorer = _build_change_scorer(feature_rows, resolved, extractor)

    anomalies: list[AnomalyItem] = []
    limited_optical = 0
    critical_optical = 0
    for index, (row, sample) in enumerate(zip(feature_rows, resolved, strict=False), start=1):
        optical_change = float(row.get("optical_change", 0.0))
        sar_change = float(row.get("sar_change", 0.0))
        near_road = bool(row.get("near_road", False))
        optical_coverage = float(row.get("optical_coverage", 1.0))
        lat = row.get("lat")
        lon = row.get("lon")

        if optical_coverage < 0.15:
            critical_optical += 1
        elif optical_coverage < 0.35:
            limited_optical += 1

        combined_score = scorer.score(
            sample.features, near_road=near_road, optical_coverage=optical_coverage,
            planning_status=planning_status, road_excluded=road_excluded,
        )
        risk_level, reason, recommended_action = risk_from_score(combined_score)
        if abs(optical_change - sar_change) >= 0.35:
            reason += " 监测到光学与 SAR 变化结论不一致，可能存在假阳性或云影干扰，需重点核查。"
        if risk_level == "low" and strictness_mode is StrictnessMode.LITE:
            continue
        if near_road and road_payload.get("exclusions"):
            reason += f" 已检测到 {len(road_payload.get('exclusions', []))} 条道路剔除记录参与评分。"
        if planning_payload:
            reason += f" 规划图层状态：{planning_payload.get('verification_status', 'pending')}。"
        recommended_action += f" 当前综合分值：{combined_score:.2f}。"
        anomalies.append(
            AnomalyItem(
                anomaly_id=str(row.get("id", f"A-{index:03d}")),
                risk_level=risk_level,
                reason=reason,
                recommended_action=recommended_action,
                lat=lat,
                lon=lon,
            )
        )

    total_features = len(feature_rows)
    if critical_optical >= max(1, total_features // 2):
        optical_status = "critical"
        sar_status = "good"
        primary_source = "Sentinel-1 (SAR主导)"
    elif (limited_optical + critical_optical) >= max(1, total_features // 2):
        optical_status = "limited"
        sar_status = "enhanced"
        primary_source = "Sentinel-1/2 (光学受限，SAR增强)"
    else:
        optical_status = "good"
        sar_status = "fallback"
        primary_source = "Sentinel-2 (光学充足)"

    notes = [
        "当前结果为辅助验证，不替代法定地面核查。",
        "规划造林地预审和 3 米道路剔除默认需要人工确认。",
        f"本次共处理 {len(feature_rows)} 个候选斑块，输出 {len(anomalies)} 个巡查建议。",
        f"数据可用性评价为：{primary_source}。",
    ]
    if planning_layer_file:
        notes.append(f"已上传规划图层占位文件：{planning_layer_file}，待人工比对确认。")
    if road_exclusion_file:
        notes.append(f"已挂接道路剔除结果：{road_exclusion_file}，建议复核 3 米阈值处理。")
    if planning_payload:
        notes.append(f"规划图层验证状态：{planning_payload.get('verification_status', 'pending')}。")
    if road_payload.get('exclusions'):
        notes.append(f"道路剔除记录数：{len(road_payload.get('exclusions', []))}。")
    if profile.include_full_appendix:
        notes.append("标准模式包含完整附件字段 and 方法学映射占位。")
    else:
        notes.append("简版模式已过滤低风险斑块，适合快速预审。")
    notes.append(f"变化检测打分 backend：{scorer.backend}；特征 backend：{extractor.backend}（与碳眼引擎同源）。")

    # 存证留痕（与碳眼共用哈希链）
    try:
        coords = [(float(r.get("lat", 0.0)), float(r.get("lon", 0.0))) for r in feature_rows]
        prov = provenance.append_record(
            project_name=project_name, model_version=f"boundary-{scorer.backend}",
            image_time_window={"note": "boundary_guard"}, params_version=settings.template_version,
            plot_coords=coords, model_backend=scorer.backend, feature_backend=extractor.backend,
            extra={"anomalies": len(anomalies), "primary_source": primary_source},
        )
        notes.append(f"存证：哈希 {prov['record_hash'][:12]}…，链完整性={'通过' if provenance.verify_chain(project_name) else '异常'}。")
    except Exception:  # noqa: BLE001
        pass

    return BoundaryCheckSummary(
        project_name=project_name,
        standard=profile.standard,
        strictness_mode=strictness_mode,
        template_version=settings.template_version,
        data_availability=DataAvailabilitySummary(
            optical_status=optical_status,
            sar_status=sar_status,
            primary_source=primary_source,
        ),
        anomalies=anomalies,
        review_notes=notes,
    )


def get_route_recommendation(
    project_id: str,
    strictness_mode: StrictnessMode,
    feature_export_file: str | None = None,
) -> RouteRecommendationResponse:
    feature_rows = _load_feature_rows(feature_export_file)
    summary = summarize_feature_export(
        project_name=project_id,
        strictness_mode=strictness_mode,
        feature_export_file=feature_export_file,
    )

    coords_map = {}
    for row in feature_rows:
        fid = str(row.get("id", ""))
        coords_map[fid] = (float(row.get("lat", 0.0)), float(row.get("lon", 0.0)))

    waypoints_input = []
    for anomaly in summary.anomalies:
        if anomaly.risk_level in {"high", "medium"}:
            lat, lon = coords_map.get(anomaly.anomaly_id, (0.0, 0.0))
            waypoints_input.append({
                "anomaly_id": anomaly.anomaly_id,
                "risk_level": anomaly.risk_level,
                "lat": lat,
                "lon": lon,
                "reason": anomaly.reason,
                "recommended_action": anomaly.recommended_action,
            })

    start_point = [45.310, 126.600]
    ordered_waypoints = []
    if waypoints_input:
        remaining = list(waypoints_input)
        current_loc = tuple(start_point)

        while remaining:
            nearest_idx = 0
            min_dist = float("inf")
            for idx, pt in enumerate(remaining):
                dist = (pt["lat"] - current_loc[0]) ** 2 + (pt["lon"] - current_loc[1]) ** 2
                if dist < min_dist:
                    min_dist = dist
                    nearest_idx = idx

            next_pt = remaining.pop(nearest_idx)
            ordered_waypoints.append(next_pt)
            current_loc = (next_pt["lat"], next_pt["lon"])

    waypoints = [
        RouteWaypoint(
            waypoint_index=idx + 1,
            anomaly_id=pt["anomaly_id"],
            risk_level=pt["risk_level"],
            lat=pt["lat"],
            lon=pt["lon"],
            reason=pt["reason"],
            recommended_action=pt["recommended_action"],
        )
        for idx, pt in enumerate(ordered_waypoints)
    ]

    notes = [
        "路线建议基于高、中风险疑点空间邻近性计算（贪心 TSP 求解）。",
        "起点设置为项目区默认入口（模拟坐标 45.310, 126.600）。",
        "路径规划不考虑地形物理障碍与道路通达性限制，仅供路线排序参考。",
    ]

    return RouteRecommendationResponse(
        project_name=project_id,
        start_point=start_point,
        waypoints=waypoints,
        total_waypoints=len(waypoints),
        notes=notes,
    )


def build_demo_summary(project_name: str, strictness_mode: StrictnessMode) -> BoundaryCheckSummary:
    return summarize_feature_export(project_name=project_name, strictness_mode=strictness_mode)


def register_planning_layer(payload: PlanningLayerUploadRequest) -> Path:
    output_path = _artifacts_dir("review", f"{payload.project_name}_planning_layer.json")
    output_path.write_text(
        json.dumps(payload.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    save_artifact(payload.project_name, "planning-layer", str(output_path), payload.reviewer, payload.model_dump())
    return output_path


def register_road_exclusions(payload: RoadExclusionUpdateRequest) -> Path:
    output_path = _artifacts_dir("review", f"{payload.project_name}_road_exclusions.json")
    output_path.write_text(
        json.dumps(payload.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    save_artifact(payload.project_name, "road-exclusions", str(output_path), payload.reviewer, payload.model_dump())
    return output_path


def register_feedback(payload: FeedbackRequest) -> Path:
    output_path = _artifacts_dir("feedback", f"{payload.project_name}_{payload.category}_{payload.reviewer}.json")
    output_path.write_text(
        json.dumps(payload.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    save_feedback(payload.project_name, payload.category, payload.severity, payload.linked_object, payload.model_dump())
    return output_path


def persist_report(summary: BoundaryCheckSummary, report_path: str) -> None:
    save_report_run(summary, report_path, "boundary_guard")
