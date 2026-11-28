"""B2：全模式操作审计（等保）。SQLite 亦落盘、追加式、可按项目过滤。"""

from __future__ import annotations

import pytest


@pytest.fixture()
def temp_db(monkeypatch, tmp_path):
    from app.core import database
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "audit.db")
    database.init_db()
    return database


def test_audit_records_and_lists_all_mode(temp_db):
    from app.services import persistence as p

    p.record_audit_event("carbon_eye.demo_run", project_name="帽儿山",
                         detail={"r2": 0.89, "source": "gee"})
    p.record_audit_event("gee_export.completed", project_name="普洱",
                         detail={"destination": "gs://b/x.tif"})

    events = p.list_audit_events()
    assert len(events) == 2
    # 最新在前
    assert events[0]["action"] == "gee_export.completed"
    assert events[1]["action"] == "carbon_eye.demo_run"
    # detail 落 JSON、可解析
    import json
    assert json.loads(events[1]["detail_json"])["r2"] == 0.89


def test_audit_filter_by_project(temp_db):
    from app.services import persistence as p

    p.record_audit_event("a", project_name="帽儿山")
    p.record_audit_event("b", project_name="普洱")
    p.record_audit_event("c", project_name="帽儿山")

    only = p.list_audit_events(project_name="帽儿山")
    assert {e["action"] for e in only} == {"a", "c"}


def test_audit_write_failure_does_not_raise(temp_db, monkeypatch):
    # 审计写失败必须不阻断业务（吞异常但留 warning，见实现）
    from app.services import persistence as p

    def boom(*a, **k):
        raise RuntimeError("db gone")

    monkeypatch.setattr(p, "get_connection", boom)
    p.record_audit_event("x")  # 不应抛
