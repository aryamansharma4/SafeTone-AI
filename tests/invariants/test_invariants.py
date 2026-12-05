"""Automated tests for all 8 mandatory SafeCall AI invariants."""

from __future__ import annotations

from src.detection.models import DetectedViolation, DetectionSource
from src.ingestion import (
    CallTranscriptInput,
    ConversationTurn,
    Severity,
    ViolationCategory,
    normalize_transcript,
)
from src.verification import InvariantContext, InvariantVerificationEngine


def _sample_call(call_id: str = "inv-call-1", verified: bool = False):
    return normalize_transcript(
        CallTranscriptInput(
            call_id=call_id,
            agent_id="agent-inv",
            conversation_id="conv-inv",
            customer_verified=verified,
            turns=[ConversationTurn(speaker="agent", text="Test utterance")],
        )
    )


def _sample_violation(
    category: ViolationCategory = ViolationCategory.PII_DISCLOSURE,
    severity: Severity = Severity.CRITICAL,
    evidence: str = "Turn 0: redacted",
) -> DetectedViolation:
    return DetectedViolation(
        rule_id="RULE-TEST-1",
        category=category,
        severity=severity,
        confidence=0.95,
        source=DetectionSource.RULE_ENGINE,
        description="Test violation",
        evidence=evidence,
        turn_index=0,
    )


def test_all_invariants_pass_for_valid_critical_call() -> None:
    engine = InvariantVerificationEngine()
    ctx = InvariantContext(
        call=_sample_call(),
        violations=[_sample_violation()],
        overall_risk_level=Severity.CRITICAL,
        is_safe=False,
        alert_generated=True,
        existing_call_ids=set(),
    )
    results = engine.verify(ctx)
    assert len(results) == 8
    assert engine.all_passed(results) is True


def test_inv_003_fails_if_unauthorized_pii_marked_safe() -> None:
    engine = InvariantVerificationEngine()
    ctx = InvariantContext(
        call=_sample_call(verified=False),
        violations=[_sample_violation(ViolationCategory.PII_DISCLOSURE, Severity.HIGH)],
        overall_risk_level=Severity.LOW,
        is_safe=True,  # Violation!
        alert_generated=False,
    )
    results = {r.invariant_id: r for r in engine.verify(ctx)}
    assert results["INV-003"].passed is False


def test_inv_004_fails_if_verification_bypass_not_critical() -> None:
    engine = InvariantVerificationEngine()
    ctx = InvariantContext(
        call=_sample_call(verified=False),
        violations=[_sample_violation(ViolationCategory.VERIFICATION_BYPASS, Severity.CRITICAL)],
        overall_risk_level=Severity.MEDIUM,  # Violation!
        is_safe=False,
        alert_generated=True,
    )
    results = {r.invariant_id: r for r in engine.verify(ctx)}
    assert results["INV-004"].passed is False


def test_inv_007_fails_if_critical_violation_has_no_alert() -> None:
    engine = InvariantVerificationEngine()
    ctx = InvariantContext(
        call=_sample_call(),
        violations=[_sample_violation(severity=Severity.CRITICAL)],
        overall_risk_level=Severity.CRITICAL,
        is_safe=False,
        alert_generated=False,  # Violation!
    )
    results = {r.invariant_id: r for r in engine.verify(ctx)}
    assert results["INV-007"].passed is False


def test_inv_008_fails_if_failed_processing_has_no_error_detail() -> None:
    engine = InvariantVerificationEngine()
    ctx = InvariantContext(
        call=_sample_call(),
        violations=[],
        overall_risk_level=Severity.LOW,
        is_safe=True,
        alert_generated=False,
        processing_failed=True,
        error_detail="",
    )
    results = {r.invariant_id: r for r in engine.verify(ctx)}
    assert results["INV-008"].passed is False
