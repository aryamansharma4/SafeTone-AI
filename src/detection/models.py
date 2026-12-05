"""Data models for safety detection outputs."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field

from src.ingestion.schemas import Severity, ViolationCategory


class DetectionSource(str, Enum):
    RULE_ENGINE = "RULE_ENGINE"
    LLM_CLASSIFIER = "LLM_CLASSIFIER"
    LLM_FALLBACK = "LLM_FALLBACK"


class DetectedViolation(BaseModel):
    """A single policy or safety violation detected in a call."""

    rule_id: str = Field(..., min_length=1)
    category: ViolationCategory
    severity: Severity
    confidence: float = Field(..., ge=0.0, le=1.0)
    source: DetectionSource
    description: str = Field(..., min_length=1)
    evidence: str = Field(..., min_length=1)
    turn_index: int | None = Field(default=None, ge=0)


class LLMViolationItem(BaseModel):
    """Structured violation item returned by the LLM classifier."""

    category: ViolationCategory
    severity: Severity
    confidence: float = Field(..., ge=0.0, le=1.0)
    explanation: str = Field(..., min_length=1)
    evidence: str = Field(..., min_length=1)
    turn_index: int | None = Field(default=None, ge=0)


class LLMClassificationResult(BaseModel):
    """Validated JSON output from the contextual LLM classifier."""

    is_unsafe: bool
    violations: list[LLMViolationItem] = Field(default_factory=list)
    reasoning: str = Field(..., min_length=1)
    model_name: str
    used_fallback: bool = False
