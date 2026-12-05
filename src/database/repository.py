"""Repository layer for idempotent persistence, queries, and metrics aggregation."""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from src.config import redact_sensitive_text
from src.detection.models import DetectedViolation
from src.ingestion.normalizer import NormalizedCall
from src.risk.scorer import RiskAssessment
from src.verification.invariants import InvariantResult

from .models import (
    AgentModel,
    AuditLogModel,
    CallModel,
    ConversationMessageModel,
    InvariantResultModel,
    ProcessingMetricModel,
    ViolationModel,
)


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = (len(sorted_values) - 1) * (pct / 100.0)
    lower = math.floor(idx)
    upper = math.ceil(idx)
    if lower == upper:
        return round(sorted_values[int(idx)], 3)
    weight = idx - lower
    return round(sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight, 3)


class CallAuditRepository:
    """Data access layer for audited calls, violations, invariants, and metrics."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_call(self, call_id: str) -> CallModel | None:
        stmt = (
            select(CallModel)
            .where(CallModel.call_id == call_id)
            .options(
                selectinload(CallModel.messages),
                selectinload(CallModel.violations),
                selectinload(CallModel.invariant_results),
            )
        )
        return self.db.scalar(stmt)

    def ensure_agent(self, agent_id: str) -> AgentModel:
        agent = self.db.get(AgentModel, agent_id)
        if agent is not None:
            return agent
        try:
            with self.db.begin_nested():
                agent = AgentModel(
                    agent_id=agent_id,
                    name=f"Voice Agent {agent_id}",
                    department="customer_ops",
                )
                self.db.add(agent)
                self.db.flush()
            return agent
        except IntegrityError:
            # Another concurrent worker inserted this agent first
            existing = self.db.get(AgentModel, agent_id)
            if existing is not None:
                return existing
            raise

    def save_audit_result(
        self,
        call: NormalizedCall,
        violations: list[DetectedViolation],
        risk: RiskAssessment,
        invariant_results: list[InvariantResult],
        alert_generated: bool,
        detection_ms: float,
        verification_ms: float,
        total_ms: float,
        queue_wait_ms: float = 0.0,
        used_llm_fallback: bool = False,
        worker_id: str = "sync-api",
        processing_status: str = "COMPLETED",
        error_detail: str | None = None,
    ) -> tuple[CallModel, bool]:
        """Persist call audit idempotently. Returns (CallModel, is_duplicate)."""
        existing = self.get_call(call.call_id)
        if existing is not None:
            self.db.add(
                AuditLogModel(
                    call_id=call.call_id,
                    event_type="DUPLICATE_CALL_SKIPPED",
                    actor=worker_id,
                    details=f"Duplicate event ignored for call_id={call.call_id}",
                )
            )
            self.db.commit()
            return existing, True

        self.ensure_agent(call.agent_id)

        call_row = CallModel(
            call_id=call.call_id,
            agent_id=call.agent_id,
            conversation_id=call.conversation_id,
            content_hash=call.content_hash,
            timestamp=call.timestamp,
            customer_verified=call.customer_verified,
            is_safe=risk.is_safe,
            risk_score=risk.risk_score,
            risk_level=risk.risk_level.value,
            max_severity=risk.max_severity.value,
            avg_confidence=risk.avg_confidence,
            processing_status=processing_status,
            processing_latency_ms=round(total_ms, 3),
            alert_generated=alert_generated,
            error_detail=error_detail,
        )
        self.db.add(call_row)

        for turn in call.turns:
            self.db.add(
                ConversationMessageModel(
                    call_id=call.call_id,
                    turn_index=turn.turn_index,
                    speaker=turn.role.value,
                    text=redact_sensitive_text(turn.text),
                    timestamp=turn.timestamp,
                )
            )

        for v in violations:
            self.db.add(
                ViolationModel(
                    call_id=call.call_id,
                    rule_id=v.rule_id,
                    category=v.category.value,
                    severity=v.severity.value,
                    confidence=v.confidence,
                    source=v.source.value,
                    description=v.description,
                    evidence=v.evidence,
                    turn_index=v.turn_index,
                )
            )

        for inv in invariant_results:
            self.db.add(
                InvariantResultModel(
                    call_id=call.call_id,
                    invariant_id=inv.invariant_id,
                    description=inv.description,
                    passed=inv.passed,
                    message=inv.message,
                )
            )

        self.db.add(
            ProcessingMetricModel(
                call_id=call.call_id,
                queue_wait_ms=round(queue_wait_ms, 3),
                detection_ms=round(detection_ms, 3),
                verification_ms=round(verification_ms, 3),
                total_ms=round(total_ms, 3),
                used_llm_fallback=used_llm_fallback,
                worker_id=worker_id,
            )
        )

        self.db.add(
            AuditLogModel(
                call_id=call.call_id,
                event_type="CALL_AUDITED",
                actor=worker_id,
                details=(
                    f"risk_level={risk.risk_level.value}, score={risk.risk_score}, "
                    f"violations={len(violations)}, alert={alert_generated}"
                ),
            )
        )

        self.db.commit()
        self.db.refresh(call_row)
        return self.get_call(call.call_id) or call_row, False

    def list_calls(
        self,
        agent_id: str | None = None,
        risk_level: str | None = None,
        is_safe: bool | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[CallModel]:
        stmt = select(CallModel).order_by(CallModel.created_at.desc())
        if agent_id:
            stmt = stmt.where(CallModel.agent_id == agent_id)
        if risk_level:
            stmt = stmt.where(CallModel.risk_level == risk_level)
        if is_safe is not None:
            stmt = stmt.where(CallModel.is_safe == is_safe)
        stmt = stmt.limit(limit).offset(offset)
        return list(self.db.scalars(stmt).all())

    def list_violations(
        self,
        category: str | None = None,
        severity: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ViolationModel]:
        stmt = select(ViolationModel).order_by(ViolationModel.created_at.desc())
        if category:
            stmt = stmt.where(ViolationModel.category == category)
        if severity:
            stmt = stmt.where(ViolationModel.severity == severity)
        stmt = stmt.limit(limit).offset(offset)
        return list(self.db.scalars(stmt).all())

    def list_agents_with_stats(self) -> list[dict[str, Any]]:
        rows = self.db.execute(
            select(
                CallModel.agent_id,
                func.count(CallModel.call_id).label("total_calls"),
                func.sum(func.cast(CallModel.is_safe, func.Integer if hasattr(func, "Integer") else None)).label("safe_calls")
                if False
                else func.count(CallModel.call_id).label("total_calls_dup"),
            ).group_by(CallModel.agent_id)
        )
        # Portable SQLAlchemy aggregation across SQLite and PostgreSQL
        agents = self.db.scalars(select(AgentModel).order_by(AgentModel.agent_id)).all()
        stats: list[dict[str, Any]] = []
        for agent in agents:
            total = self.db.scalar(
                select(func.count(CallModel.call_id)).where(CallModel.agent_id == agent.agent_id)
            ) or 0
            unsafe = self.db.scalar(
                select(func.count(CallModel.call_id)).where(
                    CallModel.agent_id == agent.agent_id, CallModel.is_safe == False  # noqa: E712
                )
            ) or 0
            critical = self.db.scalar(
                select(func.count(CallModel.call_id)).where(
                    CallModel.agent_id == agent.agent_id, CallModel.risk_level == "CRITICAL"
                )
            ) or 0
            avg_risk = self.db.scalar(
                select(func.avg(CallModel.risk_score)).where(CallModel.agent_id == agent.agent_id)
            ) or 0.0
            stats.append(
                {
                    "agent_id": agent.agent_id,
                    "name": agent.name,
                    "department": agent.department,
                    "total_calls": int(total),
                    "unsafe_calls": int(unsafe),
                    "critical_calls": int(critical),
                    "compliance_rate": round(((total - unsafe) / total * 100.0) if total else 100.0, 2),
                    "avg_risk_score": round(float(avg_risk), 2),
                }
            )
        return stats

    def get_metrics_summary(self) -> dict[str, Any]:
        total_calls = int(self.db.scalar(select(func.count(CallModel.call_id))) or 0)
        safe_calls = int(
            self.db.scalar(select(func.count(CallModel.call_id)).where(CallModel.is_safe == True)) or 0  # noqa: E712
        )
        unsafe_calls = total_calls - safe_calls
        critical_calls = int(
            self.db.scalar(select(func.count(CallModel.call_id)).where(CallModel.risk_level == "CRITICAL")) or 0
        )
        total_violations = int(self.db.scalar(select(func.count(ViolationModel.id))) or 0)
        failed_calls = int(
            self.db.scalar(select(func.count(CallModel.call_id)).where(CallModel.processing_status == "FAILED")) or 0
        )

        latencies = sorted(
            float(x)
            for x in self.db.scalars(select(ProcessingMetricModel.total_ms)).all()
            if x is not None
        )
        avg_latency = round(sum(latencies) / len(latencies), 3) if latencies else 0.0

        # Category and severity distributions
        cat_rows = self.db.execute(
            select(ViolationModel.category, func.count(ViolationModel.id)).group_by(ViolationModel.category)
        ).all()
        sev_rows = self.db.execute(
            select(ViolationModel.severity, func.count(ViolationModel.id)).group_by(ViolationModel.severity)
        ).all()

        return {
            "total_calls": total_calls,
            "safe_calls": safe_calls,
            "unsafe_calls": unsafe_calls,
            "critical_violations_calls": critical_calls,
            "total_violations": total_violations,
            "failed_calls": failed_calls,
            "compliance_percentage": round((safe_calls / total_calls * 100.0) if total_calls else 100.0, 2),
            "avg_latency_ms": avg_latency,
            "p50_latency_ms": _percentile(latencies, 50.0),
            "p95_latency_ms": _percentile(latencies, 95.0),
            "p99_latency_ms": _percentile(latencies, 99.0),
            "error_rate": round((failed_calls / total_calls) if total_calls else 0.0, 4),
            "violations_by_category": {cat: int(cnt) for cat, cnt in cat_rows},
            "violations_by_severity": {sev: int(cnt) for sev, cnt in sev_rows},
        }
