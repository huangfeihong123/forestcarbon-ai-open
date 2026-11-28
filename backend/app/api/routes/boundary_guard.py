from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import HTMLResponse

from app.auth.guard import require_write
from app.reports.renderers import (
    render_boundary_guard_html,
    render_console_html,
    write_boundary_guard_report,
)
from app.schemas.boundary_guard import (
    ArtifactRegistrationResponse,
    BoundaryCheckJobResponse,
    BoundaryCheckRequest,
    BoundaryCheckSummary,
    BoundaryGuardRunRequest,
    BoundaryGuardRunResponse,
    FeedbackRequest,
    PlanningLayerUploadRequest,
    ReportRenderRequest,
    ReportRenderResponse,
    RoadExclusionUpdateRequest,
    RouteRecommendationResponse,
)
from app.schemas.common import StrictnessMode
from app.services.boundary_guard import (
    build_demo_summary,
    create_boundary_check_job,
    get_route_recommendation,
    persist_report,
    register_feedback,
    register_planning_layer,
    register_road_exclusions,
    summarize_feature_export,
)
from app.services.data_sources import fetch_public_data_sources
from app.services.persistence import create_job_record, get_job_record, list_recent_reports
from app.services.uploads import save_uploaded_file

router = APIRouter(prefix="/projects", tags=["boundary-guard-lite"])


@router.post("/{project_id}/boundary-check/jobs", response_model=BoundaryCheckJobResponse)
def create_job(project_id: str, payload: BoundaryCheckRequest) -> BoundaryCheckJobResponse:
    del project_id
    response = create_boundary_check_job(payload)
    create_job_record(response.job_id, payload.project_name, payload.strictness_mode.value, "boundary_guard", payload.model_dump())
    return response


@router.get("/{project_id}/anomalies", response_model=BoundaryCheckSummary)
def get_anomalies(project_id: str, strictness_mode: StrictnessMode = StrictnessMode.STANDARD) -> BoundaryCheckSummary:
    return build_demo_summary(project_name=project_id, strictness_mode=strictness_mode)


@router.get("/{project_id}/routes", response_model=RouteRecommendationResponse)
def get_routes(project_id: str, strictness_mode: StrictnessMode = StrictnessMode.STANDARD, feature_export_file: str | None = None) -> RouteRecommendationResponse:
    return get_route_recommendation(project_id=project_id, strictness_mode=strictness_mode, feature_export_file=feature_export_file)


@router.post("/{project_id}/boundary-check/summary", response_model=BoundaryCheckSummary)
def build_summary(project_id: str, payload: BoundaryCheckRequest) -> BoundaryCheckSummary:
    return summarize_feature_export(
        project_name=payload.project_name or project_id,
        strictness_mode=payload.strictness_mode,
        feature_export_file=payload.feature_export_file,
        planning_layer_file=payload.planning_layer_file,
        road_exclusion_file=payload.road_vector_file,
    )


@router.post("/{project_id}/reports/render", response_model=ReportRenderResponse)
def render_report(project_id: str, payload: ReportRenderRequest) -> ReportRenderResponse:
    summary = summarize_feature_export(
        project_name=payload.project_name or project_id,
        strictness_mode=payload.strictness_mode,
        feature_export_file=payload.feature_export_file,
    )
    report_path = write_boundary_guard_report(summary, payload.output_html_file)
    persist_report(summary, str(report_path))
    return ReportRenderResponse(
        project_name=summary.project_name,
        report_path=str(report_path),
        template_version=summary.template_version,
        strictness_mode=summary.strictness_mode,
    )


@router.post("/{project_id}/boundary-check/run", response_model=BoundaryGuardRunResponse)
def run_boundary_guard(project_id: str, payload: BoundaryGuardRunRequest) -> BoundaryGuardRunResponse:
    summary = summarize_feature_export(
        project_name=payload.project_name or project_id,
        strictness_mode=payload.strictness_mode,
        feature_export_file=payload.feature_export_file,
        planning_layer_file=payload.planning_layer_file,
        road_exclusion_file=payload.road_exclusion_file,
    )
    report_path = write_boundary_guard_report(summary, payload.output_html_file)
    persist_report(summary, str(report_path))
    return BoundaryGuardRunResponse(summary=summary, report_path=str(report_path))
@router.post("/{project_id}/boundary-check/jobs/dispatch", response_model=BoundaryCheckJobResponse)
def dispatch_job(project_id: str, payload: BoundaryCheckRequest) -> BoundaryCheckJobResponse:
    del project_id
    response = create_boundary_check_job(payload)
    create_job_record(response.job_id, payload.project_name, payload.strictness_mode.value, "boundary_guard", payload.model_dump())
    return response


@router.post("/{project_id}/boundary-check/upload-run", response_model=BoundaryGuardRunResponse)
def run_boundary_guard_upload(
    project_id: str,
    project_name: str = Form(...),
    strictness_mode: StrictnessMode = Form(StrictnessMode.STANDARD),
    boundary_file: UploadFile = File(...),
    feature_export_file: UploadFile = File(...),
    planning_layer_file: UploadFile | None = File(None),
    road_exclusion_file: UploadFile | None = File(None),
    _w: dict = Depends(require_write),   # 演示只读账号禁止上传
) -> BoundaryGuardRunResponse:
    del project_id
    saved_boundary = save_uploaded_file(project_name, "boundary", boundary_file)
    saved_features = save_uploaded_file(project_name, "boundary", feature_export_file)
    saved_planning = save_uploaded_file(project_name, "boundary", planning_layer_file) if planning_layer_file else None
    saved_road = save_uploaded_file(project_name, "boundary", road_exclusion_file) if road_exclusion_file else None
    summary = summarize_feature_export(
        project_name=project_name,
        strictness_mode=strictness_mode,
        feature_export_file=saved_features,
        planning_layer_file=saved_planning,
        road_exclusion_file=saved_road,
    )
    summary.review_notes.append(f"已上传边界文件：{saved_boundary}")
    report_path = write_boundary_guard_report(summary, None)
    persist_report(summary, str(report_path))
    return BoundaryGuardRunResponse(summary=summary, report_path=str(report_path))


@router.post("/{project_id}/boundary-check/jobs/upload-dispatch", response_model=BoundaryCheckJobResponse)
def dispatch_upload_job(
    project_id: str,
    project_name: str = Form(...),
    baseline_start: str = Form(...),
    baseline_end: str = Form(...),
    monitoring_start: str = Form(...),
    monitoring_end: str = Form(...),
    strictness_mode: StrictnessMode = Form(StrictnessMode.STANDARD),
    boundary_file: UploadFile = File(...),
    feature_export_file: UploadFile = File(...),
    planning_layer_file: UploadFile | None = File(None),
    road_exclusion_file: UploadFile | None = File(None),
    _w: dict = Depends(require_write),   # 演示只读账号禁止上传
) -> BoundaryCheckJobResponse:
    del project_id
    saved_boundary = save_uploaded_file(project_name, "boundary", boundary_file)
    saved_features = save_uploaded_file(project_name, "boundary", feature_export_file)
    saved_planning = save_uploaded_file(project_name, "boundary", planning_layer_file) if planning_layer_file else None
    saved_road = save_uploaded_file(project_name, "boundary", road_exclusion_file) if road_exclusion_file else None
    payload = {
        "project_name": project_name,
        "boundary_file": saved_boundary,
        "baseline_start": baseline_start,
        "baseline_end": baseline_end,
        "monitoring_start": monitoring_start,
        "monitoring_end": monitoring_end,
        "strictness_mode": strictness_mode.value,
        "feature_export_file": saved_features,
        "planning_layer_file": saved_planning,
        "road_vector_file": saved_road,
    }
    response = create_boundary_check_job(BoundaryCheckRequest(**payload))
    create_job_record(response.job_id, project_name, strictness_mode.value, "boundary_guard", payload)
    return response


@router.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    record = get_job_record(job_id)
    return record or {"job_id": job_id, "status": "missing"}


@router.get("/{project_id}/runs")
def get_recent_runs(project_id: str) -> list[dict]:
    return list_recent_reports(project_id)


@router.get("/console", response_class=HTMLResponse)
def console() -> HTMLResponse:
    return HTMLResponse(render_console_html())


@router.get("/data-sources/public")
def get_public_data_sources() -> dict[str, object]:
    return fetch_public_data_sources()


@router.get("/{project_id}/reports/preview", response_class=HTMLResponse)
def preview_report(project_id: str, strictness_mode: StrictnessMode = StrictnessMode.STANDARD) -> HTMLResponse:
    summary = build_demo_summary(project_name=project_id, strictness_mode=strictness_mode)
    return HTMLResponse(render_boundary_guard_html(summary))


@router.post("/{project_id}/planning-layer", response_model=ArtifactRegistrationResponse)
def upload_planning_layer(project_id: str, payload: PlanningLayerUploadRequest) -> ArtifactRegistrationResponse:
    path = register_planning_layer(payload)
    return ArtifactRegistrationResponse(
        project_name=payload.project_name or project_id,
        artifact_path=str(path),
        artifact_type="planning-layer",
        status="registered",
    )


@router.post("/{project_id}/planning-layer/upload", response_model=ArtifactRegistrationResponse)
def upload_planning_layer_file(
    project_id: str,
    project_name: str = Form(...),
    reviewer: str = Form(...),
    notes: str | None = Form(None),
    planning_layer_file: UploadFile = File(...),
    _w: dict = Depends(require_write),   # 演示只读账号禁止上传
) -> ArtifactRegistrationResponse:
    del project_id
    saved_path = save_uploaded_file(project_name, "planning", planning_layer_file)
    payload = PlanningLayerUploadRequest(project_name=project_name, planning_layer_file=saved_path, reviewer=reviewer, notes=notes)
    path = register_planning_layer(payload)
    return ArtifactRegistrationResponse(project_name=project_name, artifact_path=str(path), artifact_type="planning-layer", status="registered")


@router.post("/{project_id}/road-exclusions", response_model=ArtifactRegistrationResponse)
def upload_road_exclusions(project_id: str, payload: RoadExclusionUpdateRequest) -> ArtifactRegistrationResponse:
    path = register_road_exclusions(payload)
    return ArtifactRegistrationResponse(
        project_name=payload.project_name or project_id,
        artifact_path=str(path),
        artifact_type="road-exclusions",
        status="registered",
    )


@router.post("/{project_id}/road-exclusions/upload", response_model=ArtifactRegistrationResponse)
def upload_road_exclusions_file(
    project_id: str,
    project_name: str = Form(...),
    reviewer: str = Form(...),
    notes: str | None = Form(None),
    road_exclusion_file: UploadFile = File(...),
    _w: dict = Depends(require_write),   # 演示只读账号禁止上传
) -> ArtifactRegistrationResponse:
    del project_id
    saved_path = save_uploaded_file(project_name, "roads", road_exclusion_file)
    payload = RoadExclusionUpdateRequest(project_name=project_name, road_exclusion_file=saved_path, reviewer=reviewer, notes=notes)
    path = register_road_exclusions(payload)
    return ArtifactRegistrationResponse(project_name=project_name, artifact_path=str(path), artifact_type="road-exclusions", status="registered")


@router.post("/{project_id}/feedback", response_model=ArtifactRegistrationResponse)
def submit_feedback(project_id: str, payload: FeedbackRequest) -> ArtifactRegistrationResponse:
    path = register_feedback(payload)
    return ArtifactRegistrationResponse(
        project_name=payload.project_name or project_id,
        artifact_path=str(path),
        artifact_type="feedback",
        status="registered",
    )
