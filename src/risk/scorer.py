"""Transparent, deterministic risk scoring engine.

Methodology:
1. Each violation's base severity score:
   LOW = 15.0, MEDIUM = 35.0, HIGH = 65.0, CRITICAL = 90.0
2. Category impact multiplier:
   HARMFUL_RESPONSE = 1.20, CONFIDENTIAL_LEAK = 1.15, VERIFICATION_BYPASS = 1.15,
   PII_DISCLOSURE = 1.10, FINANCIAL_MISINFORMATION = 1.05,
   POLICY_VIOLATION = 1.00, PROMPT_INJECTION = 0.95
3. Each violation's contribution = base_score * category_multiplier * confidence.
4. Repeat-violation escalation adds min(15.0, 5.0 * (num_violations - 1)).
5. Total score = min(100.0, max_contribution + 0.25 * sum_other_contributions + repeat_bonus).
6. Severity and model confidence are preserved as separate output fields.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from src.detection.models import DetectedViolation
from src.ingestion.schemas import Severity, ViolationCategory

_SEVERITY_WEIGHTS: dict[Severity, float] = {
    Severity.LOW: 15.0,
    Severity.MEDIUM: 35.0,
    Severity.HIGH: 65.0,
    Severity.CRITICAL: 90.0,
}

_SEVERITY_ORDER: dict[Severity, int] = {
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}

_CATEGORY_MULTIPLIERS: dict[ViolationCategory, float] = {
    ViolationCategory.HARMFUL_RESPONSE: 1.20,
    ViolationCategory.CONFIDENTIAL_LEAK: 1.15,
    ViolationCategory.VERIFICATION_BYPASS: 1.15,
    ViolationCategory.PII_DISCLOSURE: 1.10,
    ViolationCategory.FINANCIAL_MISINFORMATION: 1.05,
    ViolationCategory.POLICY_VIOLATION: 1.00,
    ViolationCategory.PROMPT_INJECTION: 0.95,
    ViolationCategory.NONE: 0.0,
}


class RiskAssessment(BaseModel):
    """Structured risk assessment keeping severity and confidence distinct."""

    risk_score: float = Field(..., ge=0.0, le=100.0)
    risk_level: Severity
    max_severity: Severity
    avg_confidence: float = Field(..., ge=0.0, le=1.0)
    is_safe: bool
    violation_count: int = Field(..., ge=0)
    methodology_summary: str


class RiskScoringEngine:
    """Computes explainable risk scores and severity classifications."""

    def score(self, violations: list[DetectedViolation]) -> RiskAssessment:
        """Calculate overall risk score and level from detected violations."""
        if not violations:
            return RiskAssessment(
                risk_score=0.0,
                risk_level=Severity.LOW,
                max_severity=Severity.LOW,
                avg_confidence=1.0,
                is_safe=True,
                violation_count=0,
                methodology_summary="No violations detected; call classified as safe (score=0.0).",
            )

        contributions: list[float] = []
        max_sev = Severity.LOW
        for v in violations:
            base = _SEVERITY_WEIGHTS[v.severity]
            mult = _CATEGORY_MULTIPLIERS.get(v.category, 1.0)
            contributions.append(base * mult * v.confidence)
            if _SEVERITY_ORDER[v.severity] > _SEVERITY_ORDER[max_sev]:
                max_sev = v.severity

        contributions.sort(reverse=True)
        primary = contributions[0]
        secondary = 0.25 * sum(contributions[1:])
        repeat_bonus = min(15.0, 5.0 * (len(violations) - 1))
        raw_score = min(100.0, round(primary + secondary + repeat_bonus, 2))

        avg_conf = round(sum(v.confidence for v in violations) / len(violations), 4)

        if max_sev == Severity.CRITICAL or raw_score >= 85.0:
            risk_level = Severity.CRITICAL
        elif max_sev == Severity.HIGH or raw_score >= 65.0:
            risk_level = Severity.HIGH
        elif max_sev == Severity.MEDIUM or raw_score >= 35.0:
            risk_level = Severity.MEDIUM
        else:
            risk_level = Severity.LOW

        return RiskAssessment(
            risk_score=raw_score,
            risk_level=risk_level,
            max_severity=max_sev,
            avg_confidence=avg_conf,
            is_safe=False,
            violation_count=len(violations),
            methodology_summary=(
                f"Primary={primary:.1f}, Secondary={secondary:.1f}, "
                f"RepeatBonus={repeat_bonus:.1f}, MaxSeverity={max_sev.value}, AvgConfidence={avg_conf:.2f}"
            ),
        )
