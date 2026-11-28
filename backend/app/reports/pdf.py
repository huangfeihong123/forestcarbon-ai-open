"""HTML → PDF 渲染（WeasyPrint 优先，中文排版稳定）。

蓝图 4.3：首期 PDF 优先 WeasyPrint，部署简单、中文排版稳。
WeasyPrint 未安装时优雅降级——仍产出 HTML 并返回其路径，不中断交付。
"""

from __future__ import annotations

from pathlib import Path


def html_to_pdf(html: str, output_pdf: str, base_url: str | None = None) -> tuple[str, str]:
    """把 HTML 字符串渲染为 PDF。

    返回 (实际产物路径, 格式)：
      WeasyPrint 可用 → (xxx.pdf, "pdf")
      不可用         → (xxx.html, "html")（同名落 HTML，保证有交付物）
    """
    out = Path(output_pdf)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        from weasyprint import HTML
    except ImportError:
        # 未装 WeasyPrint：正常降级出 HTML（部署未装 PDF 引擎，非故障）。
        fallback = out.with_suffix(".html")
        fallback.write_text(html, encoding="utf-8")
        return str(fallback), "html"
    try:
        HTML(string=html, base_url=base_url or str(out.parent)).write_pdf(str(out))
        return str(out), "pdf"
    except Exception as exc:  # noqa: BLE001
        # 装了却渲染失败=真故障，不静默（诚实红线）：告警后仍出 HTML 保证有交付物。
        import logging
        logging.getLogger("uvicorn.error").warning(
            "WeasyPrint 已安装但渲染 PDF 失败，降级为 HTML：%s: %s", type(exc).__name__, exc)
        fallback = out.with_suffix(".html")
        fallback.write_text(html, encoding="utf-8")
        return str(fallback), "html"
