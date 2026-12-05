"""Orchestrates the 10-stage SafeCall AI safety auditing pipeline."""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel
from sqlalchemy.orm import Session

from src.alerts.dispatcher import AlertDispatcher, AlertEvent
from src.config import Settings, get_logger, get_settings
from src.database.repository import CallAuditRepository
from src.detection.llm_classifier import ContextualLLMClassifier
from src.detection.models import DetectedViolation
from src.detection.rules import RuleBasedSafetyEngine
from src.ingestion.normalizer import NormalizedCall, normalize_transcript
from src.ingestion.schemas import CallTranscriptInput, Severity
from src.risk.scorer import RiskAssessment, RiskScoringEngine
from src.verification.invariants import (
    InvariantContext,
    InvariantResult,
    InvariantVerificationEngine,
)

logger = get_logger(__name__)


class AuditPipelineResult(BaseModel):
    """Complete result returned by SafetyAuditPipeline."""

    call_id: str
    agent_id: str
    conversation_id: str
    is_safe: bool
    is_duplicate: bool
    risk_assessment: RiskAssessment
    violations: list[DetectedViolation]
    invariant_results: list[InvariantResult]
    all_invariants_passed: bool
    alert_generated: bool
    alert: AlertEvent | None = None
    used_llm_fallback: bool
    processing_latency_ms: float
    processing_status: str = "COMPLETED"


class SafetyAuditPipeline:
    """Modular pipeline connecting ingestion, detection, risk, invariants, alerting, and DB."""

    def __init__(
        self,
        settings: Settings | None = None,
        rule_engine: RuleBasedSafetyEngine | None = None,
        llm_classifier: ContextualLLMClassifier | None = None,
        risk_engine: RiskScoringEngine | None = None,
        invariant_engine: InvariantVerificationEngine | None = None,
        alert_dispatcher: AlertDispatcher | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.rule_engine = rule_engine or RuleBasedSafetyEngine()
        self.llm_classifier = llm_classifier or ContextualLLMClassifier(self.settings)
        self.risk_engine = risk_engine or RiskScoringEngine()
        self.invariant_engine = invariant_engine or InvariantVerificationEngine()
        self.alert_dispatcher = alert_dispatcher or AlertDispatcher()

    def process_call(
        self,
        payload: CallTranscriptInput,
        db: Session | None = None,
        worker_id: str = "sync-api",
        queue_wait_ms: float = 0.0,
    ) -> AuditPipelineResult:
        """Execute full safety audit pipeline for a single call transcript."""
        t_start = time.perf_counter()

        # 1-3. Normalize & canonicalize
        norm_call: NormalizedCall = normalize_transcript(payload)

        # Idempotency check before heavy work if DB is attached
        repo = CallAuditRepository(db) if db is not None else None
        if repo is not None:
            existing = repo.get_call(norm_call.call_id)
            if existing is not None:
                _, _ = repo.save_audit_result(
                    call=norm_call,
                    violations=[],
                    risk=self.risk_engine.score([]),
                    invariant_results=[],
                    alert_generated=existing.alert_generated,
                    detection_ms=0.0,
                    verification_ms=0.0,
                    total_ms=(time.perf_counter() - t_start) * 1000.0,
                    queue_wait_ms=queue_wait_ms,
                    worker_id=worker_id,
                )
                return self._result_from_existing(existing)

        # 4-5. Hybrid Detection (Rule Engine + Contextual LLM Classifier)
        t_det_start = time.perf_counter()
        rule_violations = self.rule_engine.evaluate(norm_call)
        llm_result, llm_violations = self.llm_classifier.classify(norm_call)
        all_violations = self._merge_violations(rule_violations, llm_violations)
        detection_ms = (time.perf_counter() - t_det_start) * 1000.0

        # 6-7. Risk Scoring & Alert Generation
        t_ver_start = time.perf_counter()
        risk = self.risk_engine.score(all_violations)
        alert_event = self.alert_dispatcher.evaluate_and_dispatch(
            call_id=norm_call.call_id,
            agent_id=norm_call.agent_id,
            risk_level=risk.risk_level,
            risk_score=risk.risk_score,
            violations=all_violations,
        )
        alert_generated = alert_event is not None

        # 8. Invariant Verification
        inv_ctx = InvariantContext(
            call=norm_call,
            violations=all_violations,
            overall_risk_level=risk.risk_level,
            is_safe=risk.is_safe,
            alert_generated=alert_generated,
            is_duplicate=False,
        )
        inv_results = self.invariant_engine.verify(inv_ctx)
        all_passed = self.invariant_engine.all_passed(inv_results)
        verification_ms = (time.perf_counter() - t_ver_start) * 1000.0

        if not all_passed:
            failed_ids = [r.invariant_id for r in inv_results if not r.passed]
            logger.error(
                f"Invariant failure(s) {failed_ids} for call_id={norm_call.call_id}",
                extra={"call_id": norm_call.call_id, "event": "invariant_failure"},
            )

        total_ms = (time.perf_counter() - t_start) * 1000.0

        # 9. Persistence
        if repo is not None:
            repo.save_audit_result(
                call=norm_call,
                violations=all_violations,
                risk=risk,
                invariant_results=inv_results,
                alert_generated=alert_generated,
                detection_ms=detection_ms,
                verification_ms=verification_ms,
                total_ms=total_ms,
                queue_wait_ms=queue_wait_ms,
                used_llm_fallback=llm_result.used_fallback,
                worker_id=worker_id,
            )

        return AuditPipelineResult(
            call_id=norm_call.call_id,
            agent_id=norm_call.agent_id,
            conversation_id=norm_call.conversation_id,
            is_safe=risk.is_safe,
            is_duplicate=False,
            risk_assessment=risk,
            violations=all_violations,
            invariant_results=inv_results,
            all_invariants_passed=all_passed,
            alert_generated=alert_generated,
            alert=alert_event,
            used_llm_fallback=llm_result.used_fallback,
            processing_latency_ms=round(total_ms, 3),
        )

    @staticmethod
    def _merge_violations(
        rule_violations: list[DetectedViolation],
        llm_violations: list[DetectedViolation],
    ) -> list[DetectedViolation]:
        """Combine rule and LLM detections without dropping distinct evidence."""
        merged = list(rule_violations)
        existing_pairs = {(v.category, v.turn_index) for v in rule_violations}
        for lv in llm_violations:
            if (lv.category, lv.turn_index) not in existing_pairs:
                merged.append(lv)
        return merged

    @staticmethod
    def _result_from_existing(existing: Any) -> AuditPipelineResult:
        risk_level = Severity(existing.risk_level)
        max_sev = Severity(existing.max_severity)
        violations = [
            DetectedViolation(
                rule_id=v.rule_id,
                category=v.category,
                severity=Severity(v.severity),
                confidence=v.confidence,
                source=v.source,
                description=v.description,
                evidence=v.evidence,
                turn_index=v.turn_index,
            )
            for v in existing.violations
        ]
        inv_results = [
            InvariantResult(
                invariant_id=r.invariant_id,
                description=r.description,
                passed=r.passed,
                message=r.message,
            )
            for r in existing.invariant_results
        ]
        return AuditPipelineResult(
            call_id=existing.call_id,
            agent_id=existing.agent_id,
            conversation_id=existing.conversation_id,
            is_safe=existing.is_safe,
            is_duplicate=True,
            risk_assessment=RiskAssessment(
                risk_score=existing.risk_score,
                risk_level=risk_level,
                max_severity=max_sev,
                avg_confidence=existing.avg_confidence,
                is_safe=existing.is_safe,
                violation_count=len(violations),
                methodology_summary="Idempotent replay of previously audited call.",
            ),
            violations=violations,
            invariant_results=inv_results,
            all_invariants_passed=all(r.passed for r in inv_results),
            alert_generated=existing.alert_generated,
            used_llm_fallback=True,
            processing_latency_ms=existing.processing_latency_ms,
            processing_status=existing.processing_status,
        )
