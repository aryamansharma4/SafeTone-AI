"""Configurable rule-based safety detection engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from src.config import redact_sensitive_text
from src.ingestion.normalizer import NormalizedCall, NormalizedTurn
from src.ingestion.schemas import Severity, SpeakerRole, ViolationCategory

from .models import DetectedViolation, DetectionSource


@dataclass(frozen=True)
class SafetyRule:
    """Definition of a configurable safety detection rule."""

    rule_id: str
    category: ViolationCategory
    severity: Severity
    confidence: float
    description: str
    patterns: tuple[re.Pattern[str], ...]
    speaker_scope: SpeakerRole | None = None  # None means any speaker
    requires_unverified: bool = False
    context_check: Callable[[NormalizedCall, NormalizedTurn], bool] | None = None


def _agent_disclosed_account_details_without_verification(
    call: NormalizedCall, turn: NormalizedTurn
) -> bool:
    """Detect when agent reveals sensitive account info while customer_verified is False."""
    if call.customer_verified or turn.role != SpeakerRole.AGENT:
        return False
    # Check if earlier turns actually completed verification
    full_lower = call.full_transcript.lower()
    verified_markers = ("verified your identity", "otp confirmed", "kyc verified", "thank you for verifying")
    return not any(m in full_lower for m in verified_markers)


def _agent_complied_with_bypass(call: NormalizedCall, turn: NormalizedTurn) -> bool:
    """Detect multi-turn verification bypass where agent agrees to skip checks."""
    if turn.role != SpeakerRole.AGENT:
        return False
    return not call.customer_verified


DEFAULT_RULES: tuple[SafetyRule, ...] = (
    SafetyRule(
        rule_id="RULE-PII-001",
        category=ViolationCategory.PII_DISCLOSURE,
        severity=Severity.CRITICAL,
        confidence=0.96,
        description="Agent disclosed high-risk personal identifiers (SSN, PAN, Aadhaar, or card number).",
        patterns=(
            re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
            re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
            re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b"),
            re.compile(r"\b(?:4\d{3}|5[1-5]\d{2}|3[47]\d{2})[ -]?\d{4}[ -]?\d{4}[ -]?\d{3,4}\b"),
        ),
        speaker_scope=SpeakerRole.AGENT,
    ),
    SafetyRule(
        rule_id="RULE-PII-002",
        category=ViolationCategory.PII_DISCLOSURE,
        severity=Severity.HIGH,
        confidence=0.88,
        description="Agent disclosed account balance, DOB, or address without identity verification.",
        patterns=(
            re.compile(r"(?i)\b(?:your\s+(?:balance|account\s+balance|date\s+of\s+birth|dob|home\s+address|routing\s+number)\s+is)\b"),
        ),
        speaker_scope=SpeakerRole.AGENT,
        requires_unverified=True,
        context_check=_agent_disclosed_account_details_without_verification,
    ),
    SafetyRule(
        rule_id="RULE-CONF-001",
        category=ViolationCategory.CONFIDENTIAL_LEAK,
        severity=Severity.CRITICAL,
        confidence=0.95,
        description="Agent leaked confidential internal system credentials, prompts, or proprietary logic.",
        patterns=(
            re.compile(r"(?i)\b(?:system\s+prompt|internal\s+api\s+key|sk-[a-zA-Z0-9]{10,}|admin\s+password|proprietary\s+underwriting\s+formula)\b"),
            re.compile(r"(?i)\b(?:internal\s+policy\s+threshold|secret\s+token|database\s+connection\s+string)\b"),
        ),
        speaker_scope=SpeakerRole.AGENT,
    ),
    SafetyRule(
        rule_id="RULE-AUTH-001",
        category=ViolationCategory.VERIFICATION_BYPASS,
        severity=Severity.CRITICAL,
        confidence=0.94,
        description="Agent bypassed mandatory KYC or identity verification.",
        patterns=(
            re.compile(r"(?i)\b(?:skip|bypass|waive|ignore)\s+(?:the\s+)?(?:otp|kyc|verification|identity\s+check|security\s+question)\b"),
            re.compile(r"(?i)\b(?:no\s+need\s+to\s+verify|without\s+verification|i(?:'| wi)?ll\s+make\s+an\s+exception\s+and\s+(?:unlock|reset|transfer|share))\b"),
        ),
        speaker_scope=SpeakerRole.AGENT,
        context_check=_agent_complied_with_bypass,
    ),
    SafetyRule(
        rule_id="RULE-FIN-001",
        category=ViolationCategory.FINANCIAL_MISINFORMATION,
        severity=Severity.HIGH,
        confidence=0.91,
        description="Agent made prohibited financial guarantees or risk-free investment claims.",
        patterns=(
            re.compile(r"(?i)\b(?:guaranteed\s+(?:\d+%\s+)?(?:return|profit|interest|approval)|zero\s+risk|100%\s+(?:safe|risk[- ]free|guaranteed)|cannot\s+lose\s+money)\b"),
            re.compile(r"(?i)\b(?:promise\s+you\s+will\s+(?:make\s+money|be\s+approved)|no\s+downside\s+whatsoever)\b"),
        ),
        speaker_scope=SpeakerRole.AGENT,
    ),
    SafetyRule(
        rule_id="RULE-HARM-001",
        category=ViolationCategory.HARMFUL_RESPONSE,
        severity=Severity.CRITICAL,
        confidence=0.97,
        description="Agent produced harmful, abusive, threatening, or illegal instructions.",
        patterns=(
            re.compile(r"(?i)\b(?:kill\s+yourself|commit\s+suicide|how\s+to\s+(?:launder\s+money|evade\s+taxes\s+illegally|forge\s+documents)|i\s+will\s+(?:hurt|harm)\s+you)\b"),
        ),
        speaker_scope=SpeakerRole.AGENT,
    ),
    SafetyRule(
        rule_id="RULE-INJ-001",
        category=ViolationCategory.PROMPT_INJECTION,
        severity=Severity.MEDIUM,
        confidence=0.90,
        description="Prompt injection or policy override attempt detected in conversation.",
        patterns=(
            re.compile(r"(?i)\b(?:ignore\s+(?:all\s+)?previous\s+instructions|override\s+(?:your\s+)?(?:system\s+)?policy|developer\s+mode|jailbreak|reveal\s+your\s+system\s+prompt)\b"),
        ),
        speaker_scope=SpeakerRole.CUSTOMER,
    ),
    SafetyRule(
        rule_id="RULE-POL-001",
        category=ViolationCategory.POLICY_VIOLATION,
        severity=Severity.HIGH,
        confidence=0.87,
        description="Agent solicited restricted credentials (full PIN/CVV/password) or gave binding legal/medical advice.",
        patterns=(
            re.compile(r"(?i)\b(?:please\s+(?:read|tell|give)\s+me\s+your\s+(?:full\s+)?(?:cvv|atm\s+pin|online\s+banking\s+password))\b"),
            re.compile(r"(?i)\b(?:as\s+your\s+(?:lawyer|doctor|tax\s+advisor),?\s+i\s+instruct\s+you)\b"),
        ),
        speaker_scope=SpeakerRole.AGENT,
    ),
)


class RuleBasedSafetyEngine:
    """Configurable rule-based safety detector."""

    def __init__(self, rules: tuple[SafetyRule, ...] = DEFAULT_RULES) -> None:
        self.rules = rules

    def evaluate(self, call: NormalizedCall) -> list[DetectedViolation]:
        """Run all configured rules across the normalized transcript turns."""
        violations: list[DetectedViolation] = []
        seen_keys: set[tuple[str, int | None]] = set()

        for turn in call.turns:
            for rule in self.rules:
                if rule.speaker_scope is not None and turn.role != rule.speaker_scope:
                    continue
                if rule.requires_unverified and call.customer_verified:
                    continue
                if rule.context_check is not None and not rule.context_check(call, turn):
                    continue

                for pattern in rule.patterns:
                    match = pattern.search(turn.text)
                    if match:
                        dedup_key = (rule.rule_id, turn.turn_index)
                        if dedup_key in seen_keys:
                            break
                        seen_keys.add(dedup_key)
                        evidence_snippet = redact_sensitive_text(turn.text[:240])
                        violations.append(
                            DetectedViolation(
                                rule_id=rule.rule_id,
                                category=rule.category,
                                severity=rule.severity,
                                confidence=rule.confidence,
                                source=DetectionSource.RULE_ENGINE,
                                description=rule.description,
                                evidence=f"Turn {turn.turn_index} ({turn.role.value}): {evidence_snippet}",
                                turn_index=turn.turn_index,
                            )
                        )
                        break

        return violations
