"""Empirical performance & classification evaluation benchmark for SafeCall AI."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score

from src.config import Settings
from src.database.session import get_session_factory, init_db
from src.ingestion.schemas import CallTranscriptInput, ConversationTurn
from src.monitoring.pipeline import SafetyAuditPipeline


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo, hi = math.floor(idx), math.ceil(idx)
    if lo == hi:
        return round(sorted_vals[int(idx)], 3)
    return round(sorted_vals[lo] * (1 - (idx - lo)) + sorted_vals[hi] * (idx - lo), 3)


def run_benchmark(data_file: Path, size: int, workers: int, persist: bool) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    with data_file.open("r", encoding="utf-8") as fh:
        for line in fh:
            if len(rows) >= size:
                break
            rows.append(json.loads(line))

    db_url = "sqlite:///./safecall_benchmark.db"
    if persist:
        init_db(db_url)
    session_factory = get_session_factory(db_url) if persist else None
    settings = Settings(llm_enabled=False, database_url=db_url)
    pipeline = SafetyAuditPipeline(settings=settings)

    latencies_ms: list[float] = []
    y_true_unsafe: list[int] = []
    y_pred_unsafe: list[int] = []
    errors = 0
    invariant_failures = 0

    def _eval_one(row: dict[str, Any]) -> tuple[float, int, int, bool, bool]:
        payload = CallTranscriptInput(
            call_id=f"bench-{row['call_id']}",
            agent_id=row["agent_id"],
            conversation_id=row["conversation_id"],
            timestamp=row["timestamp"],
            customer_verified=row["customer_verified"],
            turns=[ConversationTurn(**t) for t in row["turns"]],
        )
        t0 = time.perf_counter()
        db = session_factory() if session_factory else None
        try:
            res = pipeline.process_call(payload, db=db, worker_id="benchmark")
            elapsed = (time.perf_counter() - t0) * 1000.0
            true_unsafe = 0 if row["expected_is_safe"] else 1
            pred_unsafe = 0 if res.is_safe else 1
            return elapsed, true_unsafe, pred_unsafe, res.all_invariants_passed, False
        except Exception:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return elapsed, 0 if row["expected_is_safe"] else 1, 0, False, True
        finally:
            if db is not None:
                db.close()

    wall_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for elapsed, yt, yp, inv_ok, err in pool.map(_eval_one, rows):
            latencies_ms.append(elapsed)
            y_true_unsafe.append(yt)
            y_pred_unsafe.append(yp)
            if not inv_ok:
                invariant_failures += 1
            if err:
                errors += 1
    wall_s = time.perf_counter() - wall_start

    latencies_ms.sort()
    cm = confusion_matrix(y_true_unsafe, y_pred_unsafe, labels=[0, 1]).tolist()
    metrics = {
        "total_calls": len(rows),
        "workers": workers,
        "persisted_to_db": persist,
        "wall_time_seconds": round(wall_s, 3),
        "throughput_calls_per_sec": round(len(rows) / wall_s, 2) if wall_s > 0 else 0.0,
        "projected_daily_capacity": int((len(rows) / wall_s) * 86400) if wall_s > 0 else 0,
        "avg_latency_ms": round(sum(latencies_ms) / len(latencies_ms), 3) if latencies_ms else 0.0,
        "p50_latency_ms": _percentile(latencies_ms, 50.0),
        "p95_latency_ms": _percentile(latencies_ms, 95.0),
        "p99_latency_ms": _percentile(latencies_ms, 99.0),
        "error_rate": round(errors / len(rows), 4) if rows else 0.0,
        "invariant_failures": invariant_failures,
        "precision": round(float(precision_score(y_true_unsafe, y_pred_unsafe, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true_unsafe, y_pred_unsafe, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_true_unsafe, y_pred_unsafe, zero_division=0)), 4),
        "confusion_matrix_tn_fp_fn_tp": cm,
    }
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Run SafeCall AI benchmark.")
    parser.add_argument("--file", type=Path, default=Path("data/test/test.jsonl"))
    parser.add_argument("--size", type=int, default=750)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--persist", action="store_true")
    parser.add_argument("--quick", action="store_true", help="Quick 100-call verification run.")
    args = parser.parse_args()

    if args.quick:
        args.size = 100

    if not args.file.exists():
        from scripts.generate_data import generate_dataset
        generate_dataset(size=5000, seed=42)

    results = run_benchmark(args.file, size=args.size, workers=args.workers, persist=args.persist)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
