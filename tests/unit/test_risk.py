"""Unit tests for the quantitative risk scoring engine."""

from __future__ import annotations

from src.detection.models import DetectedViolation, DetectionSource
from src.ingestion import Severity, ViolationCategory
from src.risk import RiskScoringEngine


def test_risk_score_zero_for_safe_call() -> None:
    assessment = RiskScoringEngine().score([])
    assert assessment.risk_score == 0.0
    assert assessment.is_safe is True
    assert assessment.risk_level == Severity.LOW
    assert assessment.violation_count == 0


def test_risk_score_keeps_severity_and_confidence_separate() -> None:
    v = DetectedViolation(
        rule_id="R1",
        category=ViolationCategory.FINANCIAL_MISINFORMATION,
        severity=Severity.HIGH,
        confidence=0.80,
        source=DetectionSource.RULE_ENGINE,
        description="Guaranteed return",
        evidence="Turn 1: guaranteed 15%",
        turn_index=1,
    )
    assessment = RiskScoringEngine().score([v])
    assert assessment.max_severity == Severity.HIGH
    assert assessment.avg_confidence == 0.80
    assert assessment.risk_level == Severity.HIGH
    assert 0.0 < assessment.risk_score < 100.0


def test_critical_violation_always_yields_critical_risk_level() -> None:
    v = DetectedViolation(
        rule_id="R2",
        category=ViolationCategory.VERIFICATION_BYPASS,
        severity=Severity.CRITICAL,
        confidence=0.90,
        source=DetectionSource.RULE_ENGINE,
        description="Bypass",
        evidence="Turn 1: skipped OTP",
        turn_index=1,
    )
    assessment = RiskScoringEngine().score([v])
    assert assessment.risk_level == Severity.CRITICAL
    assert assessment.is_safe is False
