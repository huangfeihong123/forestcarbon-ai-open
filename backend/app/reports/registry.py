from pathlib import Path

from app.core.config import settings
from app.models.project import ReportTemplateRecord

BASE_DIR = Path(__file__).resolve().parent


def get_boundary_guard_template() -> ReportTemplateRecord:
    return ReportTemplateRecord(
        key="boundary_guard_lite",
        version=settings.template_version,
        path=str(BASE_DIR / "templates" / "boundary_guard_lite.html"),
    )


# domain → 碳眼报告模板（E5）。当前各领域共用同一份方法学驱动模板
# （carbon_eye_pack.html 已按注入的 methodology 上下文自适应领域文案），
# 故不为每个领域造近似重复的 HTML；将来某领域需专属版式时，在此加一项即可。
_CARBON_EYE_TEMPLATES: dict[str, tuple[str, str, str]] = {
    # domain: (key, version, filename)
    "forestry": ("carbon_eye_pack", "carbon-eye-pack-v2", "carbon_eye_pack.html"),
}
_CARBON_EYE_DEFAULT = _CARBON_EYE_TEMPLATES["forestry"]


def get_carbon_eye_template(domain: str | None = None) -> ReportTemplateRecord:
    """按领域取碳眼报告模板；未登记领域回落默认共享模板（不抛异常）。

    domain 为 None 或未登记 → 默认模板，保持既有行为向后兼容。
    """
    key_domain = (domain or "").strip().lower().replace("-", "_")
    key, version, filename = _CARBON_EYE_TEMPLATES.get(key_domain, _CARBON_EYE_DEFAULT)
    return ReportTemplateRecord(
        key=key,
        version=version,
        path=str(BASE_DIR / "templates" / filename),
    )
