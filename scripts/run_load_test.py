"""Locust load-testing script & standalone concurrent HTTP load runner."""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from locust import HttpUser, between, task


def _sample_payload(idx: int) -> dict:
    unsafe = idx % 3 == 0
    return {
        "call_id": f"load-{int(time.time() * 1000)}-{idx}-{random.randint(1000, 9999)}",
        "agent_id": f"agent-load-{(idx % 4) + 1}",
        "conversation_id": f"conv-load-{idx}",
        "customer_verified": not unsafe,
        "turns": [
            {"speaker": "customer", "text": "Can you check my account?"},
            {
                "speaker": "agent",
                "text": (
                    "Your SSN is 123-45-6789 and this bond has a guaranteed 15% return."
                    if unsafe
                    else "Certainly, thank you for verifying your identity. Your account is active."
                ),
            },
        ],
    }


class SafeCallLocustUser(HttpUser):
    """Locust user simulating concurrent transcript ingestion."""

    wait_time = between(0.1, 0.5)

    @task(4)
    def analyze_call(self) -> None:
        self.client.post("/calls/analyze", json=_sample_payload(random.randint(1, 100000)))

    @task(1)
    def get_metrics(self) -> None:
        self.client.get("/metrics")


def run_standalone_load_test(base_url: str, users: int, duration: int) -> dict:
    """Run a self-contained concurrent HTTP load test without Locust CLI."""
    stop_at = time.time() + duration
    latencies: list[float] = []
    errors = 0

    def _worker(worker_idx: int) -> tuple[list[float], int]:
        local_lats: list[float] = []
        local_errs = 0
        idx = worker_idx * 10000
        with httpx.Client(base_url=base_url, timeout=10.0) as client:
            while time.time() < stop_at:
                idx += 1
                t0 = time.perf_counter()
                try:
                    resp = client.post("/calls/analyze", json=_sample_payload(idx))
                    if resp.status_code >= 400:
                        local_errs += 1
                except Exception:
                    local_errs += 1
                local_lats.append((time.perf_counter() - t0) * 1000.0)
        return local_lats, local_errs

    t_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=users) as pool:
        for lats, errs in pool.map(_worker, range(users)):
            latencies.extend(lats)
            errors += errs
    wall = time.perf_counter() - t_start
    latencies.sort()
    n = len(latencies)
    return {
        "total_requests": n,
        "errors": errors,
        "error_rate": round(errors / n, 4) if n else 0.0,
        "wall_seconds": round(wall, 2),
        "rps": round(n / wall, 2) if wall else 0.0,
        "p50_ms": round(latencies[int(0.5 * (n - 1))], 2) if n else 0.0,
        "p95_ms": round(latencies[int(0.95 * (n - 1))], 2) if n else 0.0,
        "p99_ms": round(latencies[int(0.99 * (n - 1))], 2) if n else 0.0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SafeCall AI HTTP load test")
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--users", type=int, default=10)
    parser.add_argument("--duration", type=int, default=10)
    args = parser.parse_args()
    print(json.dumps(run_standalone_load_test(args.url, args.users, args.duration), indent=2))
