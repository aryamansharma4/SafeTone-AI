"""Critical alert dispatcher with prioritized logging and in-memory/webhook hooks."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field

from src.config import get_logger
from src.detection.models import DetectedViolation
from src.ingestion.schemas import Severity

logger = get_logger(__name__)


class AlertEvent(BaseModel):
    """Structured alert generated for HIGH/CRITICAL safety breaches."""

    call_id: str
    agent_id: str
    risk_level: Severity
    risk_score: float
    violation_count: int
    summary: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AlertDispatcher:
    """Dispatches alerts for critical violations (never silently discarded)."""

    def __init__(self) -> None:
        self._recent_alerts: list[AlertEvent] = []

    def evaluate_and_dispatch(
        self,
        call_id: str,
        agent_id: str,
        risk_level: Severity,
        risk_score: float,
        violations: list[DetectedViolation],
    ) -> AlertEvent | None:
        """Generate and log an alert if risk_level is CRITICAL or any violation is CRITICAL."""
        has_critical = risk_level == Severity.CRITICAL or any(
            v.severity == Severity.CRITICAL for v in violations
        )
        if not has_critical:
            return None

        categories = sorted({v.category.value for v in violations})
        event = AlertEvent(
            call_id=call_id,
            agent_id=agent_id,
            risk_level=risk_level,
            risk_score=risk_score,
            violation_count=len(violations),
            summary=f"CRITICAL safety breach on agent={agent_id}: {', '.join(categories)}",
        )
        self._recent_alerts.append(event)
        if len(self._recent_alerts) > 500:
            self._recent_alerts = self._recent_alerts[-500:]

        logger.critical(
            event.summary,
            extra={"call_id": call_id, "event": "critical_alert"},
        )
        return event

    def recent_alerts(self, limit: int = 50) -> list[AlertEvent]:
        return list(reversed(self._recent_alerts[-limit:]))
