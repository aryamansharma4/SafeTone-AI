"""API request and response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from src.ingestion.schemas import CallTranscriptInput
from src.monitoring.pipeline import AuditPipelineResult


class BatchAnalyzeRequest(BaseModel):
    calls: list[CallTranscriptInput] = Field(..., min_length=1, max_length=500)
    async_mode: bool = Field(
        default=False,
        description="If true, enqueue calls to Redis worker pool; otherwise process synchronously.",
    )


class BatchAnalyzeResponse(BaseModel):
    accepted: int
    async_mode: bool
    results: list[AuditPipelineResult] = Field(default_factory=list)
    queue_depths: dict[str, int] | None = None


class CallSummaryResponse(BaseModel):
    call_id: str
    agent_id: str
    conversation_id: str
    timestamp: datetime
    customer_verified: bool
    is_safe: bool
    risk_score: float
    risk_level: str
    max_severity: str
    avg_confidence: float
    processing_status: str
    processing_latency_ms: float
    alert_generated: bool


class CallDetailResponse(CallSummaryResponse):
    messages: list[dict[str, Any]]
    violations: list[dict[str, Any]]
    invariant_results: list[dict[str, Any]]


class ViolationResponse(BaseModel):
    id: int
    call_id: str
    rule_id: str
    category: str
    severity: str
    confidence: float
    source: str
    description: str
    evidence: str
    turn_index: int | None
    created_at: datetime


class InvariantCatalogItem(BaseModel):
    invariant_id: str
    description: str
    failure_message: str


class HealthResponse(BaseModel):
    status: str
    database: str
    redis: str
    queue_depths: dict[str, int]
