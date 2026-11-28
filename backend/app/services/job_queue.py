from __future__ import annotations

import json
import threading
import time

from app.reports.renderers import write_boundary_guard_report, write_carbon_eye_report
from app.schemas.boundary_guard import BoundaryCheckRequest
from app.schemas.carbon_eye import CarbonEyeRunRequest
from app.services.boundary_guard import persist_report, summarize_feature_export
from app.services.carbon_eye import persist_carbon_eye_report, summarize_plots
from app.services.persistence import (
    claim_next_queued_job,
    list_running_external_jobs,
    mark_job_running_external,
    record_audit_event,
    update_job_progress,
    update_job_record,
)

_worker_thread: threading.Thread | None = None
_worker_stop = threading.Event()
_poller_thread: threading.Thread | None = None


def _process_gee_export(job: dict, payload: dict) -> None:
    """大区域整栅格异步导出——**非阻塞起任务**（审计 F1）。

    起 EE→GCS 导出后立即记 running+task_id 并**释放 worker**；终态由独立 poller 续查，
    故长导出不再占死单 worker、多导出可并发在飞。起任务本身失败则直接 failed（留真因）。
    """
    from app.ingest.gee import GEEAdapter
    from app.ingest.gee_export import start_feature_export

    adapter = GEEAdapter(use_landsat=bool(payload.get("use_landsat")))
    res = start_feature_export(
        adapter, aoi_bbox=payload["aoi_bbox"], prefix=payload["prefix"],
        window=payload.get("window"), bucket=payload.get("bucket"),
        scale_m=payload.get("scale_m"),
    )
    if not res.get("ok"):
        update_job_record(job["job_id"], "failed", error_message=res.get("reason"))
        return
    mark_job_running_external(job["job_id"], res["task_id"], res["destination"])


def _poll_running_exports() -> None:
    """扫描在飞的 gee_export 任务，查 EE 终态并落库（供独立 poller 线程调用）。"""
    from app.ingest.gee import GEEAdapter
    from app.ingest.gee_export import TERMINAL_STATES, poll_task

    running = list_running_external_jobs("gee_export")
    if not running:
        return
    adapter = GEEAdapter()  # 复用一个已认证 adapter 查所有在飞任务
    for job in running:
        task_id = job.get("external_task_id")
        p = poll_task(adapter, task_id)
        if not p.get("ok"):
            continue  # 查询本身失败（网络等）：不误判，下轮再查
        state = p.get("state")
        if state == "COMPLETED":
            update_job_record(job["job_id"], "completed", job.get("report_path"))
            record_audit_event("gee_export.completed", project_name=job.get("project_name"),
                               detail={"job_id": job.get("job_id"), "destination": job.get("report_path")})
        elif state in TERMINAL_STATES:  # FAILED / CANCELLED
            update_job_record(job["job_id"], "failed",
                              error_message=f"导出任务终态={state}（task_id={task_id}）：{p.get('error')}")
            record_audit_event("gee_export.failed", project_name=job.get("project_name"),
                               detail={"job_id": job.get("job_id"), "state": state})
        # 其余（RUNNING/READY/PENDING）：保持 running，下轮再查


def _process_job(job: dict) -> None:
    payload = json.loads(job.get("payload_json") or "{}")
    if job.get("job_type") == "gee_export":
        _process_gee_export(job, payload)
        return
    if job.get("job_type") == "carbon_eye":
        request = CarbonEyeRunRequest(**payload)
        jid = job["job_id"]
        # 逐阶段进度落库（前端轮询驱动进度条）。summarize_plots 有 8 阶段，
        # 之后 PDF 生成较慢，补第 9 阶段"报告工厂"，故 total = 8+1。
        total = 9

        def _prog(step: int, _t: int, label: str) -> None:
            update_job_progress(jid, step, total, label)

        summary = summarize_plots(
            project_name=request.project_name,
            strictness_mode=request.strictness_mode,
            plots_file=request.plots_file,
            gedi_file=request.gedi_file,
            carbon_model=request.domain,
            on_progress=_prog,
        )
        update_job_progress(jid, total, total, "报告工厂 · 生成报告（PDF，可能十余秒）")
        report_path = write_carbon_eye_report(summary, request.output_html_file)
        # 报告工厂：同步产出 PDF（WeasyPrint 优先，不可用降级 HTML，不阻断）
        try:
            from app.reports.renderers import write_carbon_eye_pdf

            pdf_path, _ = write_carbon_eye_pdf(summary)
            report_path = pdf_path
        except Exception:  # noqa: BLE001
            pass
        persist_carbon_eye_report(summary, str(report_path))
        update_job_record(jid, "completed", str(report_path))
        return

    request = BoundaryCheckRequest(**payload)
    summary = summarize_feature_export(
        project_name=request.project_name,
        strictness_mode=request.strictness_mode,
        feature_export_file=request.feature_export_file,
        planning_layer_file=request.planning_layer_file,
        road_exclusion_file=request.road_vector_file,
    )
    report_path = write_boundary_guard_report(summary, None)
    persist_report(summary, str(report_path))
    update_job_record(job["job_id"], "completed", str(report_path))


def _worker_loop() -> None:
    while not _worker_stop.is_set():
        job = claim_next_queued_job()
        if not job:
            time.sleep(0.5)
            continue
        try:
            _process_job(job)
            record_audit_event(f"job.{job.get('job_type')}.processed",
                               project_name=job.get("project_name"),
                               detail={"job_id": job.get("job_id")})
        except Exception as exc:  # noqa: BLE001
            update_job_record(job["job_id"], "failed", error_message=str(exc))
            record_audit_event(f"job.{job.get('job_type')}.failed",
                               project_name=job.get("project_name"),
                               detail={"job_id": job.get("job_id"), "error": str(exc)[:300]})


def _poller_loop() -> None:
    """独立轮询线程：周期性续查在飞的异步导出任务，与 job worker 解耦，互不阻塞。"""
    from app.core.config import settings
    interval = max(5, settings.gee_export_poll_interval_s)
    while not _worker_stop.is_set():
        try:
            _poll_running_exports()
        except Exception:  # noqa: BLE001  轮询异常不得杀死线程
            pass
        # 用可中断 wait 而非 sleep，stop 时能及时退出
        _worker_stop.wait(interval)


def start_worker() -> None:
    global _worker_thread, _poller_thread
    _worker_stop.clear()
    if not (_worker_thread and _worker_thread.is_alive()):
        _worker_thread = threading.Thread(target=_worker_loop, daemon=True,
                                          name="forestcarbon-worker")
        _worker_thread.start()
    if not (_poller_thread and _poller_thread.is_alive()):
        _poller_thread = threading.Thread(target=_poller_loop, daemon=True,
                                          name="forestcarbon-export-poller")
        _poller_thread.start()


def stop_worker() -> None:
    _worker_stop.set()
    for t in (_worker_thread, _poller_thread):
        if t and t.is_alive():
            t.join(timeout=2)