from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import JobStatus, StrictnessMode


class CarbonEyeRunRequest(BaseModel):
    project_name: str = Field(min_length=1)
    strictness_mode: StrictnessMode = StrictnessMode.STANDARD
    plots_file: str
    gedi_file: str | None = None
    output_html_file: str | None = None
    # 领域碳画像名（forestry/soil/bluecarbon…）；None=林业默认。见 ml/extrapolation.CARBON_MODELS。
    domain: str | None = None


class CarbonEyeMetric(BaseModel):
    name: str
    value: float | str


class CarbonEyeSummary(BaseModel):
    project_name: str
    strictness_mode: StrictnessMode
    template_version: str
    plot_count: int
    forest_types: list[str]
    representativeness_status: Literal["good", "warning"]
    metrics: list[CarbonEyeMetric]
    notes: list[str]
    eco_region: str | None = None
    forest_zone: str | None = None
    data_source_level: str | None = None
    model_status: str | None = None
    model_status_label: str | None = None
    r2: float | None = None
    rmse: float | None = None
    mae: float | None = None
    bias: float | None = None
    agb_confidence_interval_low: float | None = None
    agb_confidence_interval_high: float | None = None
    # V2 飞轮 + 引擎深化输出
    pool_samples: int | None = None              # 该生态区累积样本池规模（飞轮）
    model_version: str | None = None
    model_backend: str | None = None
    feature_backend: str | None = None
    loro_rmse: float | None = None               # 跨生态区留一验证 RMSE
    loro_r2: float | None = None
    carbon_fraction: float | None = None
    carbon_model: str | None = None              # 领域碳画像名（forestry/soil/bluecarbon…）
    quantity_label: str | None = None            # 模型预测量语义（AGB/SOC储量…）
    # 方法学画像（E4）
    methodology_name: str | None = None
    methodology_code: str | None = None
    methodology_status: str | None = None        # ccer_methodology / national_strategy_no_methodology / exploratory
    carbon_pools: list[str] = Field(default_factory=list)
    legal_basis: list[str] = Field(default_factory=list)
    domain_disclaimer: str | None = None
    total_agb_mg: float | None = None
    total_carbon_mg: float | None = None
    total_co2e_mg: float | None = None
    low_confidence_cells: int | None = None
    carbon_strata: list[dict] = Field(default_factory=list)        # 分林型碳储量统计表
    feature_importance: list[dict] = Field(default_factory=list)   # SHAP/置换重要性
    provenance_hash: str | None = None           # 存证哈希
    chain_verified: bool | None = None
    image_time_window: dict | None = None


class CarbonEyeRunResponse(BaseModel):
    summary: CarbonEyeSummary
    report_path: str


class CarbonEyeJobResponse(BaseModel):
    job_id: str
    status: JobStatus
    strictness_mode: StrictnessMode
    message: str