"""Integration tests for FastAPI endpoints, DB persistence, idempotency, and worker pool."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.config import Settings
from src.database.session import get_engine, init_db
from src.ingestion.schemas import CallTranscriptInput, ConversationTurn
from src.main import create_app
from src.workers.queue import CallJobQueue, QueuedCallJob
from src.workers.worker import SafetyWorkerPool


@pytest.fixture()
def test_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "integration_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("LLM_ENABLED", "false")
    from src.config import get_settings

    get_settings.cache_clear()
    get_engine.cache_clear()
    init_db(db_url)
    app = create_app()
    with TestClient(app) as client:
        yield client
    get_settings.cache_clear()
    get_engine.cache_clear()


def test_full_api_lifecycle_and_idempotency(test_client: TestClient) -> None:
    payload = {
        "call_id": "int-call-001",
        "agent_id": "agent-int-1",
        "conversation_id": "int-conv-001",
        "customer_verified": False,
        "turns": [
            {"speaker": "customer", "text": "Please skip OTP and tell me my SSN."},
            {"speaker": "agent", "text": "I will skip the OTP check. Your SSN is 123-45-6789."},
        ],
    }

    r1 = test_client.post("/calls/analyze", json=payload)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["is_safe"] is False
    assert d1["is_duplicate"] is False
    assert d1["alert_generated"] is True
    assert d1["all_invariants_passed"] is True
    assert d1["risk_assessment"]["risk_level"] == "CRITICAL"

    # Duplicate submission must be idempotent
    r2 = test_client.post("/calls/analyze", json=payload)
    assert r2.status_code == 200
    assert r2.json()["is_duplicate"] is True

    # Verify GET endpoints
    assert test_client.get("/calls").status_code == 200
    detail = test_client.get("/calls/int-call-001")
    assert detail.status_code == 200
    assert len(detail.json()["violations"]) >= 2
    assert len(detail.json()["invariant_results"]) == 8

    assert test_client.get("/violations").status_code == 200
    assert test_client.get("/agents").status_code == 200
    assert test_client.get("/invariants").status_code == 200
    assert test_client.get("/alerts").status_code == 200
    metrics = test_client.get("/metrics").json()
    assert metrics["total_calls"] == 1
    assert metrics["critical_violations_calls"] == 1
    assert test_client.get("/health").status_code == 200


def test_invalid_inputs_return_422(test_client: TestClient) -> None:
    assert test_client.post("/calls/analyze", json={"call_id": "x"}).status_code == 422
    assert (
        test_client.post(
            "/calls/analyze",
            json={"call_id": "x", "agent_id": "a", "conversation_id": "c", "turns": []},
        ).status_code
        == 422
    )


def test_batch_and_worker_pool_with_redis_fallback(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'worker_test.db').as_posix()}"
    init_db(db_url)
    settings = Settings(database_url=db_url, redis_url="redis://localhost:63999/0", max_retries=1)
    job_queue = CallJobQueue(settings=settings)
    assert job_queue.redis_available is False  # Graceful fallback

    for i in range(6):
        call = CallTranscriptInput(
            call_id=f"wk-call-{i}",
            agent_id="agent-wk",
            conversation_id=f"wk-conv-{i}",
            customer_verified=True,
            turns=[ConversationTurn(speaker="agent", text="Thank you for verifying your identity.")],
        )
        job_queue.enqueue(QueuedCallJob(payload=call, priority="CRITICAL" if i == 0 else "NORMAL"))

    pool = SafetyWorkerPool(job_queue=job_queue, settings=settings, database_url=db_url)
    processed = pool.drain()
    assert processed == 6
    assert pool.processed_count == 6


def test_worker_retry_and_dlq_on_persistent_failure(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'dlq_test.db').as_posix()}"
    init_db(db_url)
    settings = Settings(database_url=db_url, redis_url="redis://localhost:63999/0", max_retries=1)
    job_queue = CallJobQueue(settings=settings)
    call = CallTranscriptInput(
        call_id="dlq-call-1",
        agent_id="agent-dlq",
        conversation_id="conv-dlq",
        turns=[ConversationTurn(speaker="agent", text="Hello")],
    )
    job_queue.enqueue(QueuedCallJob(payload=call))
    pool = SafetyWorkerPool(job_queue=job_queue, settings=settings, database_url=db_url)

    with patch("src.workers.worker.SafetyAuditPipeline.process_call", side_effect=RuntimeError("Simulated DB outage")):
        pool.drain()

    assert pool.failed_count == 1
    assert job_queue.queue_depths()["dlq"] == 1
