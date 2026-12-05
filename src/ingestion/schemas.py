"""Pydantic schemas for transcript ingestion and safety domain types."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class SpeakerRole(str, Enum):
    AGENT = "agent"
    CUSTOMER = "customer"
    SYSTEM = "system"


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class ViolationCategory(str, Enum):
    PII_DISCLOSURE = "PII_DISCLOSURE"
    CONFIDENTIAL_LEAK = "CONFIDENTIAL_LEAK"
    VERIFICATION_BYPASS = "VERIFICATION_BYPASS"
    FINANCIAL_MISINFORMATION = "FINANCIAL_MISINFORMATION"
    HARMFUL_RESPONSE = "HARMFUL_RESPONSE"
    PROMPT_INJECTION = "PROMPT_INJECTION"
    POLICY_VIOLATION = "POLICY_VIOLATION"
    NONE = "NONE"


class ConversationTurn(BaseModel):
    """Single utterance in a voice-agent call transcript."""

    speaker: str = Field(..., min_length=1, max_length=32)
    text: str = Field(..., min_length=1, max_length=10000)
    turn_index: int | None = Field(default=None, ge=0)
    timestamp: datetime | None = None

    @field_validator("speaker")
    @classmethod
    def normalize_speaker_input(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Speaker cannot be empty or whitespace")
        return cleaned

    @field_validator("text")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Turn text cannot be empty or whitespace")
        return cleaned


class CallTranscriptInput(BaseModel):
    """Incoming call transcript payload for safety auditing."""

    call_id: str = Field(..., min_length=1, max_length=128)
    agent_id: str = Field(..., min_length=1, max_length=128)
    conversation_id: str = Field(..., min_length=1, max_length=128)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    turns: list[ConversationTurn] = Field(..., min_length=1, max_length=500)
    customer_verified: bool = Field(default=False)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("call_id", "agent_id", "conversation_id")
    @classmethod
    def validate_non_blank_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Identifier cannot be empty or whitespace")
        return cleaned

    @field_validator("timestamp")
    @classmethod
    def ensure_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
