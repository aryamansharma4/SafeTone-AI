"""Centralized configuration and safe structured logging for SafeCall AI."""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="SafeCall AI")
    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000)
    api_rate_limit_per_min: int = Field(default=120)

    # Database
    database_url: str = Field(default="sqlite:///./safecall_local.db")

    # Redis & Workers
    redis_url: str = Field(default="redis://localhost:6379/0")
    worker_concurrency: int = Field(default=4)
    worker_batch_size: int = Field(default=32)
    queue_name: str = Field(default="safecall:calls")
    critical_queue_name: str = Field(default="safecall:calls:critical")
    dlq_name: str = Field(default="safecall:calls:dlq")
    max_retries: int = Field(default=3)

    # LLM Classifier
    llm_enabled: bool = Field(default=False)
    llm_api_base: str = Field(default="https://api.openai.com/v1")
    llm_api_key: str = Field(default="")
    llm_model: str = Field(default="gpt-4o-mini")
    llm_timeout_seconds: float = Field(default=8.0)
    llm_max_retries: int = Field(default=2)
    llm_rate_limit_rps: int = Field(default=20)

    # Security
    redact_pii_in_logs: bool = Field(default=True)
    api_key_header: str = Field(default="X-API-Key")
    api_auth_key: str = Field(default="")

    # Dashboard
    api_base_url: str = Field(default="http://localhost:8000")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


# Patterns for sensitive-data redaction in logs
_REDACTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED-SSN]"),
    (re.compile(r"\b(?:\d[ -]*?){13,16}\b"), "[REDACTED-CARD]"),
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[REDACTED-PAN]"),
    (re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"), "[REDACTED-AADHAAR]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED-EMAIL]"),
    (re.compile(r"(?i)(?:otp|pin|password|cvv|secret|token)\s*[:=]?\s*\d{3,8}\b"), "[REDACTED-SECRET]"),
]


def redact_sensitive_text(text: str) -> str:
    """Redact common PII and credential patterns before logging or storage."""
    if not text:
        return text
    redacted = text
    for pattern, replacement in _REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


class SafeJsonFormatter(logging.Formatter):
    """Structured JSON log formatter with optional PII redaction."""

    def __init__(self, redact: bool = True) -> None:
        super().__init__()
        self.redact = redact

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        if self.redact:
            message = redact_sensitive_text(message)
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
        }
        if hasattr(record, "call_id"):
            payload["call_id"] = getattr(record, "call_id")
        if hasattr(record, "event"):
            payload["event"] = getattr(record, "event")
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def get_logger(name: str) -> logging.Logger:
    """Create or retrieve a configured structured logger."""
    settings = get_settings()
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(SafeJsonFormatter(redact=settings.redact_pii_in_logs))
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    logger.propagate = False
    return logger
