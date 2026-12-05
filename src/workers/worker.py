"""Concurrent worker pool with retries, DLQ handling, and graceful shutdown."""

from __future__ import annotations

import signal
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from src.config import Settings, get_logger, get_settings
from src.database.repository import CallAuditRepository
from src.database.session import get_session_factory, init_db
from src.ingestion.normalizer import normalize_transcript
from src.monitoring.pipeline import SafetyAuditPipeline
from src.risk.scorer import RiskScoringEngine

from .queue import CallJobQueue, QueuedCallJob

logger = get_logger(__name__)


class SafetyWorkerPool:
    """Multi-worker consumer for asynchronous transcript auditing."""

    def __init__(
        self,
        job_queue: CallJobQueue | None = None,
        settings: Settings | None = None,
        database_url: str | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.job_queue = job_queue or CallJobQueue(self.settings)
        self.database_url = database_url
        self._stop_event = threading.Event()
        self.processed_count = 0
        self.failed_count = 0
        self._counter_lock = threading.Lock()

    def stop(self) -> None:
        """Signal all workers to finish in-flight jobs and exit."""
        self._stop_event.set()

    def process_job(self, job: QueuedCallJob, worker_id: str) -> bool:
        """Process a single queued job with retry & DLQ handling."""
        session_factory = get_session_factory(self.database_url)
        pipeline = SafetyAuditPipeline(settings=self.settings)
        queue_wait_ms = max(0.0, (time.time() - job.enqueued_at) * 1000.0)

        db = session_factory()
        try:
            pipeline.process_call(
                job.payload,
                db=db,
                worker_id=worker_id,
                queue_wait_ms=queue_wait_ms,
            )
            with self._counter_lock:
                self.processed_count += 1
            return True
        except Exception as exc:
            db.rollback()
            next_attempt = job.attempt + 1
            if next_attempt <= self.settings.max_retries:
                retry_job = QueuedCallJob(
                    payload=job.payload,
                    attempt=next_attempt,
                    enqueued_at=job.enqueued_at,
                    priority=job.priority,
                )
                time.sleep(min(1.0, 0.1 * (2**job.attempt)))
                self.job_queue.enqueue(retry_job)
                logger.warning(
                    f"Re-queued call_id={job.payload.call_id} (attempt {next_attempt}): {exc}",
                    extra={"call_id": job.payload.call_id, "event": "worker_retry"},
                )
            else:
                error_detail = f"Exceeded max_retries={self.settings.max_retries}: {exc}"
                self.job_queue.send_to_dlq(job, error_detail)
                self._record_failed_call(db, job, error_detail, worker_id)
                with self._counter_lock:
                    self.failed_count += 1
                logger.error(
                    f"Sent call_id={job.payload.call_id} to DLQ: {error_detail}",
                    extra={"call_id": job.payload.call_id, "event": "worker_dlq"},
                )
            return False
        finally:
            db.close()

    def _record_failed_call(
        self, db: object, job: QueuedCallJob, error_detail: str, worker_id: str
    ) -> None:
        """Satisfy INV-008: record failed processing state for recovery."""
        try:
            repo = CallAuditRepository(db)  # type: ignore[arg-type]
            norm = normalize_transcript(job.payload)
            risk = RiskScoringEngine().score([])
            repo.save_audit_result(
                call=norm,
                violations=[],
                risk=risk,
                invariant_results=[],
                alert_generated=False,
                detection_ms=0.0,
                verification_ms=0.0,
                total_ms=0.0,
                worker_id=worker_id,
                processing_status="FAILED",
                error_detail=error_detail,
            )
        except Exception as persist_exc:
            logger.error(f"Could not persist failed call record: {persist_exc}")

    def drain(self, max_jobs: int | None = None) -> int:
        """Process currently queued jobs concurrently until empty or max_jobs reached."""
        processed = 0
        with ThreadPoolExecutor(max_workers=self.settings.worker_concurrency) as pool:
            futures = []
            while not self._stop_event.is_set():
                if max_jobs is not None and processed >= max_jobs:
                    break
                job = self.job_queue.dequeue(timeout_s=0.1)
                if job is None:
                    break
                idx = processed % self.settings.worker_concurrency
                futures.append(pool.submit(self.process_job, job, f"worker-{idx}"))
                processed += 1
            for fut in futures:
                fut.result()
        return processed

    def run_forever(self) -> None:
        """Run worker loop until SIGINT/SIGTERM."""
        init_db(self.database_url)
        logger.info(
            f"Starting SafeCall worker pool (concurrency={self.settings.worker_concurrency}, "
            f"redis={self.job_queue.redis_available})"
        )
        with ThreadPoolExecutor(max_workers=self.settings.worker_concurrency) as pool:
            def _worker_loop(worker_idx: int) -> None:
                worker_id = f"worker-{worker_idx}"
                while not self._stop_event.is_set():
                    job = self.job_queue.dequeue(timeout_s=1.0)
                    if job is not None:
                        self.process_job(job, worker_id)

            futures = [pool.submit(_worker_loop, i) for i in range(self.settings.worker_concurrency)]
            for fut in futures:
                fut.result()


def main() -> None:
    pool = SafetyWorkerPool()

    def _handle_signal(signum: int, frame: object) -> None:
        logger.info(f"Received signal {signum}; shutting down gracefully...")
        pool.stop()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)
    pool.run_forever()


if __name__ == "__main__":
    main()
