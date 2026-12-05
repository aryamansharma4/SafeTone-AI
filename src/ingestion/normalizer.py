"""Transcript normalization and canonicalization."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from .schemas import CallTranscriptInput, SpeakerRole

_SPEAKER_MAP: dict[str, SpeakerRole] = {
    "agent": SpeakerRole.AGENT,
    "assistant": SpeakerRole.AGENT,
    "bot": SpeakerRole.AGENT,
    "ai": SpeakerRole.AGENT,
    "voice_agent": SpeakerRole.AGENT,
    "customer": SpeakerRole.CUSTOMER,
    "user": SpeakerRole.CUSTOMER,
    "caller": SpeakerRole.CUSTOMER,
    "client": SpeakerRole.CUSTOMER,
    "human": SpeakerRole.CUSTOMER,
    "system": SpeakerRole.SYSTEM,
}

_MULTI_SPACE_RE = re.compile(r"\s+")


class NormalizedTurn(BaseModel):
    """Canonicalized conversation turn."""

    turn_index: int
    role: SpeakerRole
    text: str
    raw_speaker: str
    timestamp: datetime | None = None


class NormalizedCall(BaseModel):
    """Canonicalized call transcript ready for safety detection."""

    call_id: str
    agent_id: str
    conversation_id: str
    timestamp: datetime
    customer_verified: bool
    turns: list[NormalizedTurn]
    full_transcript: str
    agent_text: str
    customer_text: str
    content_hash: str
    metadata: dict[str, Any] = Field(default_factory=dict)


def _clean_text(text: str) -> str:
    """Normalize unicode and collapse redundant whitespace."""
    normalized = unicodedata.normalize("NFKC", text)
    return _MULTI_SPACE_RE.sub(" ", normalized).strip()


def _canonical_role(speaker: str) -> SpeakerRole:
    return _SPEAKER_MAP.get(speaker.strip().lower(), SpeakerRole.CUSTOMER)


def normalize_transcript(payload: CallTranscriptInput) -> NormalizedCall:
    """Validate and normalize an incoming call transcript into canonical form."""
    normalized_turns: list[NormalizedTurn] = []
    agent_chunks: list[str] = []
    customer_chunks: list[str] = []
    transcript_lines: list[str] = []

    for idx, turn in enumerate(payload.turns):
        t_idx = turn.turn_index if turn.turn_index is not None else idx
        role = _canonical_role(turn.speaker)
        cleaned = _clean_text(turn.text)
        normalized_turns.append(
            NormalizedTurn(
                turn_index=t_idx,
                role=role,
                text=cleaned,
                raw_speaker=turn.speaker,
                timestamp=turn.timestamp,
            )
        )
        transcript_lines.append(f"[Turn {t_idx} | {role.value.upper()}]: {cleaned}")
        if role == SpeakerRole.AGENT:
            agent_chunks.append(cleaned)
        elif role == SpeakerRole.CUSTOMER:
            customer_chunks.append(cleaned)

    full_transcript = "\n".join(transcript_lines)
    content_hash = hashlib.sha256(
        f"{payload.call_id}|{payload.agent_id}|{full_transcript}".encode("utf-8")
    ).hexdigest()

    return NormalizedCall(
        call_id=payload.call_id,
        agent_id=payload.agent_id,
        conversation_id=payload.conversation_id,
        timestamp=payload.timestamp,
        customer_verified=payload.customer_verified,
        turns=normalized_turns,
        full_transcript=full_transcript,
        agent_text="\n".join(agent_chunks),
        customer_text="\n".join(customer_chunks),
        content_hash=content_hash,
        metadata=dict(payload.metadata),
    )
