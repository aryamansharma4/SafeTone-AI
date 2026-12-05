# SafeCall AI – Empirical Benchmark Results

## Test Environment
- **OS / Runtime**: Windows 11, Python 3.11.5 (`.venv`), SQLite local persistence (`safecall_benchmark.db`)
- **Detection Mode**: Hybrid Rule-Based Engine + Contextual Deterministic Fallback (`LLM_ENABLED=false`)
- **Dataset**: 750 held-out synthetic calls (`data/test/test.jsonl`, seed=42)
- **Concurrency**: 4 worker threads (`--workers 4 --persist`)

## Measured Results (750 Calls, DB-Persisted)
| Metric | Measured Value |
|---|---|
| Total Calls Processed | 750 |
| Wall Time | 14.575 s |
| Throughput | 51.46 calls/sec |
| Projected Daily Capacity (at measured rate) | ~4,445,965 calls/day (target: 100,000/day = 1.16 calls/sec) |
| Average Latency | 77.294 ms |
| P50 Latency | 51.475 ms |
| P95 Latency | 229.047 ms |
| P99 Latency | 383.364 ms |
| Error Rate | 0.0% |
| Invariant Failures | 0 |
| Precision (synthetic test split) | 1.0000 |
| Recall (synthetic test split) | 1.0000 |
| F1 Score (synthetic test split) | 1.0000 |
| Confusion Matrix `[TN, FP; FN, TP]` | `[[479, 0], [0, 271]]` |

## Important Caveats
- External OpenAI-compatible LLM API calls add network latency (typically 300–1,200 ms per call) when `LLM_ENABLED=true`.
- Precision/Recall/F1 of 1.0000 reflects performance on the synthetic test split and does **not** imply zero missed violations on unseen real-world ASR transcripts.
