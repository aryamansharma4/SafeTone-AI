"""Performance sanity test verifying concurrent pipeline throughput."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from src.config import Settings
from src.ingestion.schemas import CallTranscriptInput, ConversationTurn
from src.monitoring.pipeline import SafetyAuditPipeline


def test_concurrent_pipeline_throughput() -> None:
    pipeline = SafetyAuditPipeline(settings=Settings(llm_enabled=False))
    calls = [
        CallTranscriptInput(
            call_id=f"perf-{i}",
            agent_id=f"agent-{i % 4}",
            conversation_id=f"conv-{i}",
            customer_verified=(i % 2 == 0),
            turns=[
                ConversationTurn(speaker="customer", text="Check my balance please."),
                ConversationTurn(
                    speaker="agent",
                    text="Your balance is $1000." if i % 2 else "Thank you for verifying your identity.",
                ),
            ],
        )
        for i in range(200)
    ]

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(pipeline.process_call, calls))
    elapsed = time.perf_counter() - t0

    assert len(results) == 200
    assert all(r.all_invariants_passed for r in results)
    # 200 calls in-memory must complete well under 5 seconds
    assert elapsed < 5.0
