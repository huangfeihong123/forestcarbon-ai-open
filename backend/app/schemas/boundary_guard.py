from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import JobStatus, StrictnessMode


class BoundaryCheckRequest(BaseModel):
    project_name: str = Field(min_length=1)
    boundary_file: str = Field(description="GeoJSON 或 Shapefile 路径")
    baseline_start: str
    baseline_end: str
    monitoring_start: str
    monitoring_end: str
    strictness_mode: StrictnessMode = StrictnessMode.STANDARD
    feature_export_file: str | None = None
    planning_layer_file: str | None = None
    road_vector_file: str | None = None
    entry_point_name: str | None = None


class DataAvailabilitySummary(BaseModel):
    optical_status: Literal["good", "limited", "critical"]
    sar_status: Literal["good", "fallback", "enhanced"]
    primary_source: str


class BoundaryCheckJobResponse(BaseModel):
    job_id: str
    status: JobStatus
    strictness_mode: StrictnessMode
    message: str


class AnomalyItem(BaseModel):
    anomaly_id: str
    risk_level: Literal["high", "medium", "low"]
    reason: str
    recommended_action: str
    lat: float | None = None
    lon: float | None = None


class BoundaryCheckSummary(BaseModel):
    project_name: str
    standard: str
    strictness_mode: StrictnessMode
    template_version: str
    data_availability: DataAvailabilitySummary
    anomalies: list[AnomalyItem]
    review_notes: list[str]


class BoundaryGuardRunRequest(BaseModel):
    project_name: str = Field(min_length=1)
    boundary_file: str = Field(description="GeoJSON 或 Shapefile 路径")
    strictness_mode: StrictnessMode = StrictnessMode.STANDARD
    feature_export_file: str | None = None
    planning_layer_file: str | None = None
    road_exclusion_file: str | None = None
    output_html_file: str | None = None


class BoundaryGuardRunResponse(BaseModel):
    summary: BoundaryCheckSummary
    report_path: str


class ReportRenderRequest(BaseModel):
    project_name: str = Field(min_length=1)
    strictness_mode: StrictnessMode = StrictnessMode.STANDARD
    feature_export_file: str | None = None
    output_html_file: str | None = None


class ReportRenderResponse(BaseModel):
    project_name: str
    report_path: str
    template_version: str
    strictness_mode: StrictnessMode


class PlanningLayerUploadRequest(BaseModel):
    project_name: str = Field(min_length=1)
    planning_layer_file: str = Field(description="规划图层文件路径")
    reviewer: str = Field(min_length=1)
    notes: str | None = None


class RoadExclusionUpdateRequest(BaseModel):
    project_name: str = Field(min_length=1)
    road_exclusion_file: str = Field(description="道路剔除结果 JSON 文件路径")
    reviewer: str = Field(min_length=1)
    notes: str | None = None


class FeedbackRequest(BaseModel):
    project_name: str = Field(min_length=1)
    category: str = Field(min_length=1)
    severity: Literal["low", "medium", "high"]
    linked_object: str = Field(min_length=1)
    description: str = Field(min_length=1)
    proposed_action: str = Field(min_length=1)
    reviewer: str = Field(min_length=1)


class ArtifactRegistrationResponse(BaseModel):
    project_name: str
    artifact_path: str
    artifact_type: str
    status: str


class RouteWaypoint(BaseModel):
    waypoint_index: int
    anomaly_id: str
    risk_level: Literal["high", "medium", "low"]
    lat: float
    lon: float
    reason: str
    recommended_action: str


class RouteRecommendationResponse(BaseModel):
    project_name: str
    start_point: list[float] | None = None
    waypoints: list[RouteWaypoint]
    total_waypoints: int
    notes: list[str]
