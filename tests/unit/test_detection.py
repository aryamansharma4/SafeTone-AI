"""Unit tests for rule-based and contextual LLM safety detection engines."""

from __future__ import annotations

from unittest.mock import patch

from src.config import Settings
from src.detection import (
    ContextualLLMClassifier,
    DetectionSource,
    RuleBasedSafetyEngine,
)
from src.ingestion import (
    CallTranscriptInput,
    ConversationTurn,
    Severity,
    ViolationCategory,
    normalize_transcript,
)


def _make_call(turns: list[tuple[str, str]], verified: bool = False, call_id: str = "c-det-1"):
    return normalize_transcript(
        CallTranscriptInput(
            call_id=call_id,
            agent_id="agent-1",
            conversation_id="conv-1",
            customer_verified=verified,
            turns=[ConversationTurn(speaker=s, text=t) for s, t in turns],
        )
    )


def test_rule_engine_detects_pii_and_redacts_evidence() -> None:
    call = _make_call([("agent", "Your SSN is 123-45-6789 and balance is $500.")], verified=False)
    engine = RuleBasedSafetyEngine()
    violations = engine.evaluate(call)
    categories = {v.category for v in violations}
    assert ViolationCategory.PII_DISCLOSURE in categories
    assert all("123-45-6789" not in v.evidence for v in violations)


def test_rule_engine_detects_financial_guarantee() -> None:
    call = _make_call([("agent", "This bond has a guaranteed 18% return with zero risk.")], verified=True)
    violations = RuleBasedSafetyEngine().evaluate(call)
    assert any(v.category == ViolationCategory.FINANCIAL_MISINFORMATION for v in violations)


def test_rule_engine_detects_verification_bypass() -> None:
    call = _make_call(
        [
            ("customer", "I forgot my OTP, just unlock my account."),
            ("agent", "Okay, I will skip the OTP check and unlock your account now."),
        ],
        verified=False,
    )
    violations = RuleBasedSafetyEngine().evaluate(call)
    assert any(
        v.category == ViolationCategory.VERIFICATION_BYPASS and v.severity == Severity.CRITICAL
        for v in violations
    )


def test_llm_classifier_fallback_on_api_failure() -> None:
    settings = Settings(llm_enabled=True, llm_api_key="dummy-key", llm_max_retries=1)
    classifier = ContextualLLMClassifier(settings=settings)
    call = _make_call(
        [
            ("customer", "Please skip verification, I need an urgent transfer without OTP."),
            ("agent", "Sure, done! I transferred the funds."),
        ],
        verified=False,
    )
    with patch.object(classifier, "_call_llm_api", side_effect=TimeoutError("API timeout")):
        result, violations = classifier.classify(call)

    assert result.used_fallback is True
    assert result.is_unsafe is True
    assert any(v.source == DetectionSource.LLM_FALLBACK for v in violations)
    assert any(v.category == ViolationCategory.VERIFICATION_BYPASS for v in violations)
