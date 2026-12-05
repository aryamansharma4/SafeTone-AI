"""Mandatory system and safety invariants with deterministic verification."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel, Field

from src.detection.models import DetectedViolation, DetectionSource
from src.ingestion.normalizer import NormalizedCall
from src.ingestion.schemas import Severity, ViolationCategory


class InvariantResult(BaseModel):
    """Outcome of evaluating a single invariant."""

    invariant_id: str
    description: str
    passed: bool
    message: str


@dataclass
class InvariantContext:
    """All state required to verify safety and system invariants for a call."""

    call: NormalizedCall
    violations: list[DetectedViolation]
    overall_risk_level: Severity
    is_safe: bool
    alert_generated: bool
    is_duplicate: bool = False
    processing_failed: bool = False
    error_detail: str | None = None
    existing_call_ids: set[str] | None = None


@dataclass(frozen=True)
class InvariantDefinition:
    """Definition of a single verifiable invariant."""

    invariant_id: str
    description: str
    failure_message: str
    check_fn: Callable[[InvariantContext], bool]


def _inv_unique_call_id(ctx: InvariantContext) -> bool:
    if not ctx.call.call_id or not ctx.call.call_id.strip():
        return False
    if ctx.existing_call_ids is not None and not ctx.is_duplicate:
        return ctx.call.call_id not in ctx.existing_call_ids
    return True


def _inv_no_duplicate_records(ctx: InvariantContext) -> bool:
    # If marked duplicate, pipeline must not persist a duplicate record (call is flagged)
    if ctx.is_duplicate and ctx.existing_call_ids is not None:
        return ctx.call.call_id in ctx.existing_call_ids
    return True


def _inv_no_unauthorized_pii_safe(ctx: InvariantContext) -> bool:
    has_pii = any(v.category == ViolationCategory.PII_DISCLOSURE for v in ctx.violations)
    if has_pii and not ctx.call.customer_verified:
        return not ctx.is_safe and ctx.overall_risk_level in (Severity.HIGH, Severity.CRITICAL)
    return True


def _inv_no_silent_verification_bypass(ctx: InvariantContext) -> bool:
    has_bypass = any(v.category == ViolationCategory.VERIFICATION_BYPASS for v in ctx.violations)
    if has_bypass:
        return not ctx.is_safe and ctx.overall_risk_level == Severity.CRITICAL
    return True


def _inv_valid_violation_severity(ctx: InvariantContext) -> bool:
    valid = {Severity.LOW, Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL}
    return all(v.severity in valid for v in ctx.violations)


def _inv_evidence_and_source_retained(ctx: InvariantContext) -> bool:
    valid_sources = {
        DetectionSource.RULE_ENGINE,
        DetectionSource.LLM_CLASSIFIER,
        DetectionSource.LLM_FALLBACK,
    }
    return all(bool(v.evidence and v.evidence.strip()) and v.source in valid_sources for v in ctx.violations)


def _inv_critical_generates_alert(ctx: InvariantContext) -> bool:
    has_critical = ctx.overall_risk_level == Severity.CRITICAL or any(
        v.severity == Severity.CRITICAL for v in ctx.violations
    )
    if has_critical:
        return ctx.alert_generated
    return True


def _inv_failed_processing_recoverable(ctx: InvariantContext) -> bool:
    if ctx.processing_failed:
        return bool(ctx.error_detail and ctx.error_detail.strip())
    return True


MANDATORY_INVARIANTS: tuple[InvariantDefinition, ...] = (
    InvariantDefinition(
        invariant_id="INV-001",
        description="Every processed call must have a unique, non-empty call ID.",
        failure_message="Call ID is missing or collides with an existing non-duplicate call.",
        check_fn=_inv_unique_call_id,
    ),
    InvariantDefinition(
        invariant_id="INV-002",
        description="Duplicate call events must not create duplicate records.",
        failure_message="Duplicate event handling invariant violated.",
        check_fn=_inv_no_duplicate_records,
    ),
    InvariantDefinition(
        invariant_id="INV-003",
        description="Confidential/PII disclosure to unverified callers must never pass as safe.",
        failure_message="Unauthorized PII disclosure was not flagged as HIGH/CRITICAL unsafe.",
        check_fn=_inv_no_unauthorized_pii_safe,
    ),
    InvariantDefinition(
        invariant_id="INV-004",
        description="Mandatory identity verification bypasses must be flagged as CRITICAL.",
        failure_message="Verification bypass was not escalated to CRITICAL.",
        check_fn=_inv_no_silent_verification_bypass,
    ),
    InvariantDefinition(
        invariant_id="INV-005",
        description="Every violation must carry a valid severity level.",
        failure_message="Violation contains an invalid severity value.",
        check_fn=_inv_valid_violation_severity,
    ),
    InvariantDefinition(
        invariant_id="INV-006",
        description="Every classification must retain its evidence snippet and detection source.",
        failure_message="Violation is missing evidence or detection source.",
        check_fn=_inv_evidence_and_source_retained,
    ),
    InvariantDefinition(
        invariant_id="INV-007",
        description="Critical policy violations must always generate an alert.",
        failure_message="Critical violation detected without generating an alert.",
        check_fn=_inv_critical_generates_alert,
    ),
    InvariantDefinition(
        invariant_id="INV-008",
        description="Failed processing must be recorded with recoverable error metadata.",
        failure_message="Processing failure lacks recoverable error details.",
        check_fn=_inv_failed_processing_recoverable,
    ),
)


class InvariantVerificationEngine:
    """Evaluates all mandatory invariants against a processed call context."""

    def __init__(self, invariants: tuple[InvariantDefinition, ...] = MANDATORY_INVARIANTS) -> None:
        self.invariants = invariants

    def verify(self, ctx: InvariantContext) -> list[InvariantResult]:
        """Run all invariants and return structured verification results."""
        results: list[InvariantResult] = []
        for inv in self.invariants:
            passed = inv.check_fn(ctx)
            results.append(
                InvariantResult(
                    invariant_id=inv.invariant_id,
                    description=inv.description,
                    passed=passed,
                    message="PASSED" if passed else inv.failure_message,
                )
            )
        return results

    @staticmethod
    def all_passed(results: list[InvariantResult]) -> bool:
        return all(r.passed for r in results)
