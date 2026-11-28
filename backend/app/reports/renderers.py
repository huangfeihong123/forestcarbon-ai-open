from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.reports.registry import get_boundary_guard_template, get_carbon_eye_template
from app.schemas.boundary_guard import BoundaryCheckSummary
from app.schemas.carbon_eye import CarbonEyeSummary


def render_boundary_guard_html(summary: BoundaryCheckSummary) -> str:
    template_record = get_boundary_guard_template()
    template_path = Path(template_record.path)
    env = Environment(
        loader=FileSystemLoader(str(template_path.parent)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template(template_path.name)
    return template.render(summary=summary.model_dump())


def write_boundary_guard_report(summary: BoundaryCheckSummary, output_html_file: str | None = None) -> Path:
    if output_html_file:
        output_path = Path(output_html_file)
    else:
        output_path = Path(__file__).resolve().parents[3] / "artifacts" / "reports" / f"{summary.project_name}_boundary_guard.html"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_boundary_guard_html(summary), encoding="utf-8")
    return output_path


def render_carbon_eye_html(summary: CarbonEyeSummary, rs_evidence: dict | None = None) -> str:
    """渲染碳眼核验报告。`rs_evidence`（遥感证据 payload）非空则**在报告内嵌卫星影像证据**。"""
    # 按领域选模板（E5）；summary.carbon_model 承载领域名，未登记领域回落共享模板。
    template_record = get_carbon_eye_template(getattr(summary, "carbon_model", None))
    template_path = Path(template_record.path)
    env = Environment(
        loader=FileSystemLoader(str(template_path.parent)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template(template_path.name)
    return template.render(summary=summary.model_dump(), rs=rs_evidence)


def write_carbon_eye_report(summary: CarbonEyeSummary, output_html_file: str | None = None,
                            rs_evidence: dict | None = None) -> Path:
    if output_html_file:
        output_path = Path(output_html_file)
    else:
        output_path = Path(__file__).resolve().parents[3] / "artifacts" / "reports" / f"{summary.project_name}_carbon_eye.html"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_carbon_eye_html(summary, rs_evidence), encoding="utf-8")
    return output_path


def write_carbon_eye_pdf(summary: CarbonEyeSummary, output_pdf_file: str | None = None) -> tuple[str, str]:
    """渲染碳眼核验包为 PDF（WeasyPrint 优先，不可用则降级 HTML）。

    返回 (产物路径, 格式 "pdf"|"html")。
    """
    from app.reports.pdf import html_to_pdf

    if output_pdf_file:
        out = output_pdf_file
    else:
        out = str(Path(__file__).resolve().parents[3] / "artifacts" / "reports"
                  / f"{summary.project_name}_carbon_eye.pdf")
    html = render_carbon_eye_html(summary)
    return html_to_pdf(html, out)


def render_console_html() -> str:
    template_path = Path(__file__).resolve().parent / "templates" / "console.html"
    return template_path.read_text(encoding="utf-8")