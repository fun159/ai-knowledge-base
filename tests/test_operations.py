import importlib
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text

from app.access_control import Principal


@pytest.fixture
def application(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.delenv("DATABASE_HOST", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only")
    module = importlib.import_module("app.main")
    database = create_engine("sqlite://")
    monkeypatch.setattr(module, "engine", database)
    try:
        yield module, database
    finally:
        database.dispose()


def test_readiness_requires_migrated_queue_and_running_worker(application, monkeypatch):
    module, database = application
    worker = SimpleNamespace(worker_running=False)
    monkeypatch.setattr(module, "ingestion_service", worker)

    assert module.liveness_check() == {"status": "ok"}
    missing_schema = module.readiness_check()
    assert missing_schema.status_code == 503
    assert json.loads(missing_schema.body)["reason"] == "database_or_schema"

    with database.begin() as connection:
        connection.execute(
            text("CREATE TABLE ingestion_job_items (payload_path TEXT, next_attempt_at TEXT)")
        )
    stopped = module.readiness_check()
    assert stopped.status_code == 503
    assert json.loads(stopped.body)["reason"] == "ingestion_worker"
    worker.worker_running = True
    assert module.readiness_check() == {"status": "ready"}


def test_ingestion_operations_requires_admin(application, monkeypatch):
    module, _database = application
    worker = SimpleNamespace(worker_running=True, job_counts=lambda: {"completed": 1})
    monkeypatch.setattr(module, "ingestion_service", worker)
    member = Principal(2, "reader", "Reader", "member")
    admin = Principal(1, "admin", "Admin", "admin")
    with pytest.raises(HTTPException) as denied:
        module.ingestion_operations(member)
    assert denied.value.status_code == 403
    assert module.ingestion_operations(admin) == {
        "worker_running": True,
        "jobs_by_status": {"completed": 1},
    }
