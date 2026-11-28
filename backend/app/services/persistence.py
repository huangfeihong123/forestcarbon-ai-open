from __future__ import annotations

import json

from app.core.database import get_connection
from app.schemas.boundary_guard import BoundaryCheckSummary


def create_job_record(job_id: str, project_name: str, strictness_mode: str, job_type: str, payload: dict) -> None:
    with get_connection() as connection:
        connection.execute(
            "INSERT INTO jobs(job_id, job_type, project_name, strictness_mode, status, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
            (job_id, job_type, project_name, strictness_mode, "queued", json.dumps(payload, ensure_ascii=False)),
        )


def update_job_record(job_id: str, status: str, report_path: str | None = None, error_message: str | None = None) -> None:
    with get_connection() as connection:
        connection.execute(
            "UPDATE jobs SET status = ?, report_path = ?, error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE job_id = ?",
            (status, report_path, error_message, job_id),
        )


def get_job_record(job_id: str) -> dict | None:
    with get_connection() as connection:
        row = connection.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
    return dict(row) if row else None


def record_audit_event(action: str, *, actor: str | None = None,
                       project_name: str | None = None, detail: dict | None = None) -> None:
    """全模式操作审计落盘（等保 B2）：SQLite 亦写，追加式，失败不阻断主流程但留真因。

    与 PostGIS 的 `repository.write_audit` 互补：后者仅生产库模式；本函数**任何模式常开**。
    """
    try:
        with get_connection() as connection:
            connection.execute(
                "INSERT INTO audit_events(action, actor, project_name, detail_json) "
                "VALUES (?, ?, ?, ?)",
                (action, actor, project_name,
                 json.dumps(detail or {}, ensure_ascii=False)),
            )
    except Exception as exc:  # noqa: BLE001  审计写失败不得阻断业务，但不静默
        import logging
        logging.getLogger("forestcarbon.audit").warning(
            "审计事件写入失败：%s: %s", type(exc).__name__, str(exc)[:200])


def list_audit_events(limit: int = 50, project_name: str | None = None) -> list[dict]:
    """读近期审计事件（供合规核验/看板）。"""
    with get_connection() as connection:
        if project_name:
            rows = connection.execute(
                "SELECT action, actor, project_name, detail_json, created_at FROM audit_events "
                "WHERE project_name = ? ORDER BY id DESC LIMIT ?", (project_name, limit)).fetchall()
        else:
            rows = connection.execute(
                "SELECT action, actor, project_name, detail_json, created_at FROM audit_events "
                "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(row) for row in rows]


def update_job_progress(job_id: str, step: int, total: int, label: str) -> None:
    """写异步核验的逐阶段进度（供前端轮询驱动进度条）。失败不阻断核验。"""
    try:
        with get_connection() as connection:
            connection.execute(
                "UPDATE jobs SET progress_json = ?, updated_at = CURRENT_TIMESTAMP WHERE job_id = ?",
                (json.dumps({"step": step, "total": total, "label": label}, ensure_ascii=False), job_id),
            )
    except Exception:  # noqa: BLE001  进度写失败不影响主流程
        pass


def mark_job_running_external(job_id: str, task_id: str, destination: str) -> None:
    """异步外部任务已起：记 running + task_id + 目标路径；worker 随即释放（审计 F1）。"""
    with get_connection() as connection:
        connection.execute(
            "UPDATE jobs SET status = 'running', external_task_id = ?, report_path = ?, "
            "updated_at = CURRENT_TIMESTAMP WHERE job_id = ?",
            (task_id, destination, job_id),
        )


def list_running_external_jobs(job_type: str) -> list[dict]:
    """取所有 status='running' 且带 external_task_id 的该类型任务（供 poller 续查）。"""
    with get_connection() as connection:
        rows = connection.execute(
            "SELECT * FROM jobs WHERE status = 'running' AND job_type = ? "
            "AND external_task_id IS NOT NULL",
            (job_type,),
        ).fetchall()
    return [dict(row) for row in rows]


def claim_next_queued_job() -> dict | None:
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at ASC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        connection.execute(
            "UPDATE jobs SET status = 'running', updated_at = CURRENT_TIMESTAMP WHERE job_id = ?",
            (row["job_id"],),
        )
    return dict(row) if row else None


def save_report_run(summary: BoundaryCheckSummary, report_path: str, report_type: str) -> None:
    with get_connection() as connection:
        connection.execute(
            "INSERT INTO reports(report_type, project_name, strictness_mode, report_path, summary_json) VALUES (?, ?, ?, ?, ?)",
            (
                report_type,
                summary.project_name,
                summary.strictness_mode.value,
                report_path,
                json.dumps(summary.model_dump(), ensure_ascii=False),
            ),
        )


def list_recent_reports(project_name: str) -> list[dict]:
    with get_connection() as connection:
        rows = connection.execute(
            "SELECT report_type, project_name, strictness_mode, report_path, created_at FROM reports WHERE project_name = ? ORDER BY id DESC LIMIT 10",
            (project_name,),
        ).fetchall()
    return [dict(row) for row in rows]


def save_artifact(project_name: str, artifact_type: str, artifact_path: str, reviewer: str | None, payload: dict) -> None:
    with get_connection() as connection:
        connection.execute(
            "INSERT INTO artifacts(project_name, artifact_type, artifact_path, reviewer, payload_json) VALUES (?, ?, ?, ?, ?)",
            (project_name, artifact_type, artifact_path, reviewer, json.dumps(payload, ensure_ascii=False)),
        )


def save_feedback(project_name: str, category: str, severity: str, linked_object: str, payload: dict) -> None:
    with get_connection() as connection:
        connection.execute(
            "INSERT INTO feedback(project_name, category, severity, linked_object, payload_json) VALUES (?, ?, ?, ?, ?)",
            (project_name, category, severity, linked_object, json.dumps(payload, ensure_ascii=False)),
        )