from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.core.config import settings

DB_PATH = Path(settings.sqlite_path)


def _ensure_column(connection: sqlite3.Connection, table_name: str, column_name: str, ddl: str) -> None:
    existing = {row[1] for row in connection.execute(f"PRAGMA table_info({table_name})")}
    if column_name not in existing:
        connection.execute(f"ALTER TABLE {table_name} ADD COLUMN {ddl}")


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                job_type TEXT DEFAULT 'boundary_guard',
                project_name TEXT NOT NULL,
                strictness_mode TEXT NOT NULL,
                status TEXT NOT NULL,
                payload_json TEXT,
                report_path TEXT,
                error_message TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        _ensure_column(connection, "jobs", "job_type", "job_type TEXT DEFAULT 'boundary_guard'")
        _ensure_column(connection, "jobs", "payload_json", "payload_json TEXT")
        _ensure_column(connection, "jobs", "error_message", "error_message TEXT")
        # 异步外部任务（如 EE→GCS 导出）的 task_id：worker 起任务后即释放，
        # 由独立 poller 据此续查终态，避免长轮询阻塞单 worker（审计 F1）。
        _ensure_column(connection, "jobs", "external_task_id", "external_task_id TEXT")
        # 异步核验的逐阶段进度（JSON {step,total,label}）：供前端轮询驱动进度条。
        _ensure_column(connection, "jobs", "progress_json", "progress_json TEXT")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                report_type TEXT DEFAULT 'boundary_guard',
                project_name TEXT NOT NULL,
                strictness_mode TEXT NOT NULL,
                report_path TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        _ensure_column(connection, "reports", "report_type", "report_type TEXT DEFAULT 'boundary_guard'")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS artifacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_name TEXT NOT NULL,
                artifact_type TEXT NOT NULL,
                artifact_path TEXT NOT NULL,
                reviewer TEXT,
                payload_json TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_name TEXT NOT NULL,
                category TEXT NOT NULL,
                severity TEXT NOT NULL,
                linked_object TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        # 全模式操作审计（等保/Q14 B2）：不依赖 PostGIS，SQLite 亦落盘，
        # 追加式（app 层不提供 UPDATE/DELETE），配合 provenance 哈希链形成可核验轨迹。
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                actor TEXT,
                project_name TEXT,
                detail_json TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()