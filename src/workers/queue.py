"""Redis-backed priority queue with Dead-Letter Queue and local in-memory fallback."""

from __future__ import annotations

import json
import queue
import time
from typing import Any

import redis
from pydantic import BaseModel, Field

from src.config import Settings, get_logger, get_settings
from src.ingestion.schemas import CallTranscriptInput

logger = get_logger(__name__)


class QueuedCallJob(BaseModel):
    """Serializable job envelope for asynchronous call auditing."""

    payload: CallTranscriptInput
    attempt: int = 0
    enqueued_at: float = Field(default_factory=time.time)
    priority: str = "NORMAL"


class CallJobQueue:
    """Manages Redis queues (standard, critical, DLQ) with graceful local fallback."""

    def __init__(self, settings: Settings | None = None, redis_client: Any = None) -> None:
        self.settings = settings or get_settings()
        self._local_critical: queue.Queue[str] = queue.Queue()
        self._local_standard: queue.Queue[str] = queue.Queue()
        self._local_dlq: list[str] = []
        self.redis_available = False
        self._client = redis_client

        if self._client is None:
            try:
                client = redis.Redis.from_url(
                    self.settings.redis_url,
                    decode_responses=True,
                    socket_connect_timeout=1.0,
                    socket_timeout=1.0,
                )
                client.ping()
                self._client = client
                self.redis_available = True
            except Exception:
                self._client = None
                self.redis_available = False
        else:
            self.redis_available = True

    def enqueue(self, job: QueuedCallJob) -> str:
        """Push a job onto the critical or standard queue."""
        raw = job.model_dump_json()
        target = (
            self.settings.critical_queue_name
            if job.priority == "CRITICAL"
            else self.settings.queue_name
        )
        if self._client is not None:
            try:
                self._client.rpush(target, raw)
                return target
            except Exception as exc:
                logger.warning(f"Redis enqueue failed, falling back to local queue: {exc}")
                self.redis_available = False

        if job.priority == "CRITICAL":
            self._local_critical.put(raw)
        else:
            self._local_standard.put(raw)
        return f"local:{target}"

    def dequeue(self, timeout_s: float = 0.5) -> QueuedCallJob | None:
        """Pop next job, prioritizing the critical queue over standard."""
        if self._client is not None:
            try:
                # Prioritize critical queue
                raw = self._client.lpop(self.settings.critical_queue_name)
                if raw is None:
                    res = self._client.blpop(
                        [self.settings.critical_queue_name, self.settings.queue_name],
                        timeout=max(1, int(timeout_s)),
                    )
                    if res is not None:
                        raw = res[1]
                if raw is not None:
                    return QueuedCallJob.model_validate_json(raw)
                return None
            except Exception as exc:
                logger.warning(f"Redis dequeue failed: {exc}")
                self.redis_available = False

        try:
            raw = self._local_critical.get_nowait()
            return QueuedCallJob.model_validate_json(raw)
        except queue.Empty:
            pass

        try:
            raw = self._local_standard.get(timeout=timeout_s)
            return QueuedCallJob.model_validate_json(raw)
        except queue.Empty:
            return None

    def send_to_dlq(self, job: QueuedCallJob, error_detail: str) -> None:
        """Push permanently failed job to the Dead-Letter Queue."""
        envelope = json.dumps(
            {
                "call_id": job.payload.call_id,
                "attempt": job.attempt,
                "error_detail": error_detail,
                "job": job.model_dump(mode="json"),
            }
        )
        if self._client is not None:
            try:
                self._client.rpush(self.settings.dlq_name, envelope)
                return
            except Exception as exc:
                logger.error(f"Failed writing to Redis DLQ: {exc}")
        self._local_dlq.append(envelope)

    def queue_depths(self) -> dict[str, int]:
        if self._client is not None:
            try:
                return {
                    "critical": int(self._client.llen(self.settings.critical_queue_name)),
                    "standard": int(self._client.llen(self.settings.queue_name)),
                    "dlq": int(self._client.llen(self.settings.dlq_name)),
                }
            except Exception:
                pass
        return {
            "critical": self._local_critical.qsize(),
            "standard": self._local_standard.qsize(),
            "dlq": len(self._local_dlq),
        }
