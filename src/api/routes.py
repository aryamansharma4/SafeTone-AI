"""REST API route handlers for SafeCall AI."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.database.repository import CallAuditRepository
from src.database.session import get_db
from src.ingestion.schemas import CallTranscriptInput
from src.monitoring.pipeline import AuditPipelineResult, SafetyAuditPipeline
from src.verification.invariants import MANDATORY_INVARIANTS
from src.workers.queue import CallJobQueue, QueuedCallJob

from .schemas import (
    BatchAnalyzeRequest,
    BatchAnalyzeResponse,
    CallDetailResponse,
    CallSummaryResponse,
    HealthResponse,
    InvariantCatalogItem,
    ViolationResponse,
)
from .security import enforce_rate_limit, verify_api_key

router = APIRouter(dependencies=[Depends(enforce_rate_limit), Depends(verify_api_key)])

_pipeline = SafetyAuditPipeline()
_job_queue = CallJobQueue()


@router.post("/calls/analyze", response_model=AuditPipelineResult, tags=["Calls"])
def analyze_call(
    payload: CallTranscriptInput,
    db: Session = Depends(get_db),
) -> AuditPipelineResult:
    """Analyze a single voice-agent call transcript and persist the audit."""
    return _pipeline.process_call(payload, db=db, worker_id="api-sync")


@router.post("/calls/batch", response_model=BatchAnalyzeResponse, tags=["Calls"])
def analyze_batch(
    request: BatchAnalyzeRequest,
    db: Session = Depends(get_db),
) -> BatchAnalyzeResponse:
    """Analyze a batch of call transcripts synchronously or enqueue to Redis workers."""
    if request.async_mode:
        for call in request.calls:
            _job_queue.enqueue(QueuedCallJob(payload=call, priority="NORMAL"))
        return BatchAnalyzeResponse(
            accepted=len(request.calls),
            async_mode=True,
            results=[],
            queue_depths=_job_queue.queue_depths(),
        )

    results = [
        _pipeline.process_call(call, db=db, worker_id="api-batch")
        for call in request.calls
    ]
    return BatchAnalyzeResponse(
        accepted=len(results),
        async_mode=False,
        results=results,
    )


@router.get("/calls", response_model=list[CallSummaryResponse], tags=["Calls"])
def list_calls(
    agent_id: str | None = Query(default=None),
    risk_level: str | None = Query(default=None),
    is_safe: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[CallSummaryResponse]:
    repo = CallAuditRepository(db)
    rows = repo.list_calls(
        agent_id=agent_id,
        risk_level=risk_level,
        is_safe=is_safe,
        limit=limit,
        offset=offset,
    )
    return [
        CallSummaryResponse(
            call_id=r.call_id,
            agent_id=r.agent_id,
            conversation_id=r.conversation_id,
            timestamp=r.timestamp,
            customer_verified=r.customer_verified,
            is_safe=r.is_safe,
            risk_score=r.risk_score,
            risk_level=r.risk_level,
            max_severity=r.max_severity,
            avg_confidence=r.avg_confidence,
            processing_status=r.processing_status,
            processing_latency_ms=r.processing_latency_ms,
            alert_generated=r.alert_generated,
        )
        for r in rows
    ]


@router.get("/calls/{call_id}", response_model=CallDetailResponse, tags=["Calls"])
def get_call_detail(call_id: str, db: Session = Depends(get_db)) -> CallDetailResponse:
    repo = CallAuditRepository(db)
    call = repo.get_call(call_id)
    if call is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Call '{call_id}' not found.",
        )
    return CallDetailResponse(
        call_id=call.call_id,
        agent_id=call.agent_id,
        conversation_id=call.conversation_id,
        timestamp=call.timestamp,
        customer_verified=call.customer_verified,
        is_safe=call.is_safe,
        risk_score=call.risk_score,
        risk_level=call.risk_level,
        max_severity=call.max_severity,
        avg_confidence=call.avg_confidence,
        processing_status=call.processing_status,
        processing_latency_ms=call.processing_latency_ms,
        alert_generated=call.alert_generated,
        messages=[
            {
                "turn_index": m.turn_index,
                "speaker": m.speaker,
                "text": m.text,
                "timestamp": m.timestamp,
            }
            for m in sorted(call.messages, key=lambda x: x.turn_index)
        ],
        violations=[
            {
                "rule_id": v.rule_id,
                "category": v.category,
                "severity": v.severity,
                "confidence": v.confidence,
                "source": v.source,
                "description": v.description,
                "evidence": v.evidence,
                "turn_index": v.turn_index,
            }
            for v in call.violations
        ],
        invariant_results=[
            {
                "invariant_id": inv.invariant_id,
                "description": inv.description,
                "passed": inv.passed,
                "message": inv.message,
            }
            for inv in call.invariant_results
        ],
    )


@router.get("/violations", response_model=list[ViolationResponse], tags=["Violations"])
def list_violations(
    category: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ViolationResponse]:
    repo = CallAuditRepository(db)
    rows = repo.list_violations(category=category, severity=severity, limit=limit, offset=offset)
    return [
        ViolationResponse(
            id=v.id,
            call_id=v.call_id,
            rule_id=v.rule_id,
            category=v.category,
            severity=v.severity,
            confidence=v.confidence,
            source=v.source,
            description=v.description,
            evidence=v.evidence,
            turn_index=v.turn_index,
            created_at=v.created_at,
        )
        for v in rows
    ]


@router.get("/metrics", tags=["Monitoring"])
def get_metrics(db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = CallAuditRepository(db)
    summary = repo.get_metrics_summary()
    summary["queue_depths"] = _job_queue.queue_depths()
    return summary


@router.get("/agents", tags=["Monitoring"])
def list_agents(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return CallAuditRepository(db).list_agents_with_stats()


@router.get("/invariants", response_model=list[InvariantCatalogItem], tags=["Verification"])
def list_invariants() -> list[InvariantCatalogItem]:
    return [
        InvariantCatalogItem(
            invariant_id=inv.invariant_id,
            description=inv.description,
            failure_message=inv.failure_message,
        )
        for inv in MANDATORY_INVARIANTS
    ]


@router.get("/alerts", tags=["Monitoring"])
def list_recent_alerts(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
    return [a.model_dump(mode="json") for a in _pipeline.alert_dispatcher.recent_alerts(limit=limit)]


@router.get("/health", response_model=HealthResponse, tags=["System"])
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    return HealthResponse(
        status="healthy" if db_status == "ok" else "degraded",
        database=db_status,
        redis="connected" if _job_queue.redis_available else "local_fallback",
        queue_depths=_job_queue.queue_depths(),
    )
