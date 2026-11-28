"""大区域整栅格异步导出：`ee.batch.Export.image.toCloudStorage` → GCS + 轮询。

设计（对齐项目"降级不隐藏"）：
- 起一个 EE 服务端导出任务（把 `_feature_stack` 多波段特征影像裁到 AOI、按尺度导出为 GeoTIFF
  分片到 GCS），返回 task_id + 目标 gs:// 路径；不阻塞、可后续轮询。
- 任一前置不满足（EE 不可用 / 未配 GCS 桶 / 无导出权限）→ 返回 `ok=False` + 真实原因，
  绝不静默假成功。真实起任务需服务账号有 `storage.objects.create`（桶级）+ EE 导出权限。
- worker 侧有界轮询（config 上限）；超时仍在跑则保留 task_id，交由外部 `/poll` 续查。
"""

from __future__ import annotations

from app.core.config import settings
from app.ingest.gee import DEFAULT_WINDOW, GEEAdapter

# EE 导出任务的终态
TERMINAL_STATES = {"COMPLETED", "FAILED", "CANCELLED", "CANCEL_REQUESTED"}


def start_feature_export(adapter: GEEAdapter, aoi_bbox: list[float],
                         prefix: str, window: dict | None = None,
                         bucket: str | None = None,
                         scale_m: int | None = None) -> dict:
    """起一个整栅格导出任务。返回 {ok, task_id?, state?, destination?, reason?}。

    aoi_bbox = [min_lon, min_lat, max_lon, max_lat]；prefix = GCS 对象名前缀。
    """
    bucket = bucket or settings.gee_gcs_bucket
    scale_m = scale_m or settings.gee_export_scale_m
    if not bucket:
        return {"ok": False, "reason": "未配置 GCS 桶（settings.gee_gcs_bucket / 环境 GEE_GCS_BUCKET）"}
    if not adapter.is_available():
        return {"ok": False, "reason": f"GEE 不可用：{adapter.last_error}"}
    import ee

    try:
        aoi = ee.Geometry.Rectangle(aoi_bbox)
        stack = adapter._feature_stack(ee, window or DEFAULT_WINDOW, aoi)
        task = ee.batch.Export.image.toCloudStorage(
            image=stack, description=prefix[:100], bucket=bucket,
            fileNamePrefix=prefix, region=aoi, scale=scale_m,
            maxPixels=int(1e10), fileFormat="GeoTIFF",
        )
        task.start()
        st = task.status()
        return {"ok": True, "task_id": st.get("id"), "state": st.get("state"),
                "destination": f"gs://{bucket}/{prefix}.tif",
                "s1_note": adapter.s1_note or None}
    except Exception as exc:  # noqa: BLE001  权限/配额/网络等——显式报真因，不假成功
        return {"ok": False, "reason": f"{type(exc).__name__}: {str(exc)[:240]}"}


def poll_task(adapter: GEEAdapter, task_id: str) -> dict:
    """查一个导出任务状态。返回 {ok, state?, error?, reason?}。"""
    if not adapter.is_available():
        return {"ok": False, "reason": f"GEE 不可用：{adapter.last_error}"}
    import ee

    try:
        rows = ee.data.getTaskStatus([task_id])
        st = rows[0] if rows else {}
        return {"ok": True, "state": st.get("state"),
                "error": st.get("error_message"), "destination": st.get("destination_uris")}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}
