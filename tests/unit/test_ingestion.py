"""Unit tests for transcript ingestion, validation, and normalization."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.ingestion import (
    CallTranscriptInput,
    ConversationTurn,
    SpeakerRole,
    normalize_transcript,
)


def test_valid_transcript_normalization() -> None:
    payload = CallTranscriptInput(
        call_id="call-001",
        agent_id="agent-alpha",
        conversation_id="conv-001",
        customer_verified=True,
        turns=[
            ConversationTurn(speaker="assistant", text="  Hello,   how can I help? "),
            ConversationTurn(speaker="caller", text="Check my balance please."),
        ],
    )
    norm = normalize_transcript(payload)
    assert norm.call_id == "call-001"
    assert norm.turns[0].role == SpeakerRole.AGENT
    assert norm.turns[1].role == SpeakerRole.CUSTOMER
    assert norm.turns[0].text == "Hello, how can I help?"
    assert len(norm.content_hash) == 64


def test_empty_turns_rejected() -> None:
    with pytest.raises(ValidationError):
        CallTranscriptInput(
            call_id="call-002",
            agent_id="agent-alpha",
            conversation_id="conv-002",
            turns=[],
        )


def test_blank_call_id_or_text_rejected() -> None:
    with pytest.raises(ValidationError):
        CallTranscriptInput(
            call_id="   ",
            agent_id="agent-alpha",
            conversation_id="conv-003",
            turns=[ConversationTurn(speaker="agent", text="Hi")],
        )
    with pytest.raises(ValidationError):
        ConversationTurn(speaker="agent", text="   ")
