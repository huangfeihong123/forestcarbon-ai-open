"""GEE 真实数据接入服务：把样地点 CSV 用 Earth Engine 在线特征增强。

对外一个入口 `enrich_rows_with_gee`：GEE 可用则真拉特征并合并，不可用则
原样返回 + 明确降级原因。全链路（脚本 / demo 端点 / 报告）复用同一入口，
保证"真拉"与"降级"是同一条契约、同一份留痕。
"""

from __future__ import annotations

from app.ingest.gee import DEFAULT_WINDOW, GEEAdapter, availability_report


def enrich_rows_with_gee(rows: list[dict], window: dict | None = None,
                         adapter: GEEAdapter | None = None) -> tuple[list[dict], dict]:
    """返回 (rows, meta)。

    meta.source ∈ {"gee", "local-fallback"}；降级时 meta.reason 保留真实原因。
    rows 中已有的标签列（agb_mg_ha/forest_type/eco_region…）原样保留，
    只补/覆盖 GEE 标准特征列。
    """
    adapter = adapter or GEEAdapter()
    report = availability_report(adapter)
    if not adapter.is_available():
        return rows, {"source": "local-fallback", **report}
    try:
        enriched = adapter.fetch_features(rows, window or DEFAULT_WINDOW)
    except Exception as exc:  # noqa: BLE001  拉取阶段失败也须显式降级，不静默
        return rows, {"source": "local-fallback", **report,
                      "available": False,
                      "reason": f"fetch 失败：{type(exc).__name__}: {str(exc)[:200]}"}
    meta = {"source": "gee", **report}
    # S1 覆盖缺口时的窗口回退，随 meta 一路带到报告/看板（provenance 不隐藏）
    if adapter.s1_note:
        meta["s1_window_used"] = adapter.s1_window_used
        meta["s1_note"] = adapter.s1_note
    return enriched, meta
