"""F1：异步导出非阻塞 + 独立 poller 续查终态（审计 F1）。

不需真 EE：monkeypatch `poll_task`。验证 worker 起任务即释放（非阻塞）、
poller 把在飞任务据 EE 终态落库为 completed / failed。
"""

from __future__ import annotations

import pytest


@pytest.fixture()
def temp_db(monkeypatch, tmp_path):
    from app.core import database
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "jobs.db")
    database.init_db()
    return database


def test_export_start_is_nonblocking_and_degrades_without_bucket(temp_db, monkeypatch):
    from app.services import job_queue, persistence
    persistence.create_job_record("gx-nb", "p", "standard", "gee_export",
                                  {"aoi_bbox": [127.5, 45.2, 127.7, 45.4], "prefix": "x", "bucket": ""})
    # 无桶 → 起任务阶段直接 failed（不进轮询、不阻塞）
    job = persistence.get_job_record("gx-nb")
    job_queue._process_gee_export(job, {"aoi_bbox": [127.5, 45.2, 127.7, 45.4], "prefix": "x", "bucket": ""})
    rec = persistence.get_job_record("gx-nb")
    assert rec["status"] == "failed"
    assert "GCS 桶" in (rec["error_message"] or "")


def test_job_progress_persisted_and_read(temp_db):
    import json

    from app.services import persistence as p
    p.create_job_record("ce-prog", "proj", "standard", "carbon_eye", {"x": 1})
    p.update_job_progress("ce-prog", 4, 9, "训练 + 交叉验证")
    rec = p.get_job_record("ce-prog")
    prog = json.loads(rec["progress_json"])
    assert prog == {"step": 4, "total": 9, "label": "训练 + 交叉验证"}


def test_poller_finalizes_completed(temp_db, monkeypatch):
    from app.services import job_queue, persistence
    import app.ingest.gee_export as ge

    persistence.create_job_record("gx-ok", "p", "standard", "gee_export", {"prefix": "x"})
    persistence.mark_job_running_external("gx-ok", "TASK-OK", "gs://bucket/x.tif")
    assert persistence.get_job_record("gx-ok")["status"] == "running"

    monkeypatch.setattr(ge, "poll_task", lambda adapter, tid: {"ok": True, "state": "COMPLETED"})
    job_queue._poll_running_exports()

    rec = persistence.get_job_record("gx-ok")
    assert rec["status"] == "completed"
    assert rec["report_path"] == "gs://bucket/x.tif"


def test_poller_finalizes_failed(temp_db, monkeypatch):
    from app.services import job_queue, persistence
    import app.ingest.gee_export as ge

    persistence.create_job_record("gx-fail", "p", "standard", "gee_export", {"prefix": "x"})
    persistence.mark_job_running_external("gx-fail", "TASK-FAIL", "gs://bucket/x.tif")

    monkeypatch.setattr(ge, "poll_task",
                        lambda adapter, tid: {"ok": True, "state": "FAILED", "error": "quota"})
    job_queue._poll_running_exports()

    rec = persistence.get_job_record("gx-fail")
    assert rec["status"] == "failed"
    assert "FAILED" in (rec["error_message"] or "")


def test_poller_keeps_running_when_not_terminal(temp_db, monkeypatch):
    from app.services import job_queue, persistence
    import app.ingest.gee_export as ge

    persistence.create_job_record("gx-run", "p", "standard", "gee_export", {"prefix": "x"})
    persistence.mark_job_running_external("gx-run", "TASK-RUN", "gs://bucket/x.tif")

    # 仍在跑 → 保持 running，不误判
    monkeypatch.setattr(ge, "poll_task", lambda adapter, tid: {"ok": True, "state": "RUNNING"})
    job_queue._poll_running_exports()
    assert persistence.get_job_record("gx-run")["status"] == "running"

    # 查询本身失败（网络）→ 也不误判为 failed
    monkeypatch.setattr(ge, "poll_task", lambda adapter, tid: {"ok": False, "reason": "net"})
    job_queue._poll_running_exports()
    assert persistence.get_job_record("gx-run")["status"] == "running"
