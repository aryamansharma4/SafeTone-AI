**Submission Header:** Problem 4 – AI Voice Agent Safety & Invariant Verification  
**Candidate Name:** Aryaman Sharma  
**Institution & Roll Identifier:** Vellore Institute of Technology | 23BCE10329  
**GitHub Repository Link:** `(https://github.com/aryamansharma4/SafeTone-AI)`  

---

## 1. Problem Definition
Autonomous voice agents handling 100,000+ daily financial calls can disclose PII to unverified callers, bypass KYC checks, make prohibited return guarantees, or comply with prompt injections. SafeCall AI provides an automated auditing and invariant-verification layer that evaluates call transcripts, enforces hard safety boundaries, scores risk, and persists full evidence so critical breaches are never silently dropped.

## 2. Solution Approach with usecase
Consider a lending voice agent handling balance inquiries, card reactivations, and loan questions. SafeCall AI audits each transcript in real time (`POST /calls/analyze`) or asynchronously via a Redis worker pool (`POST /calls/batch`):
1. Normalize speaker turns and compute a SHA-256 content hash.
2. Run a hybrid rule engine and contextual LLM classifier (with deterministic fallback).
3. Compute an explainable risk score (`0–100`) and verify 8 mandatory invariants.
4. Persist call state, evidence, and invariant results to PostgreSQL; trigger alerts on `CRITICAL` breaches.

**Decision Trade-off:** Separating deterministic rules from the LLM classifier guarantees sub-100ms baseline checks and zero-downtime fallback when external LLM APIs are slow or unreachable.

## 3. User Interface Design
The Streamlit + Plotly dashboard (`src/dashboard/app.py`) connects to the FastAPI backend and provides four operational views:
- **Overview & Analytics**: Total/safe/unsafe/critical call counts, compliance rate, Avg/P50/P95/P99 latencies, category and severity charts, per-agent compliance table, and recent critical alerts.
- **Call History & Search**: Filterable by agent ID, risk level, and call ID.
- **Call Investigation**: Turn-by-turn transcript, redacted violation evidence, and per-call invariant pass/fail table.
- **Live Audit Tester**: Interactive payload tester against `POST /calls/analyze`.

## 4. System Architecture & Technical Approach
The pipeline (`src/monitoring/pipeline.py`) is structured into isolated modules:
- **Ingestion (`src/ingestion/`)**: Pydantic v2 schemas reject blank IDs or empty turns; normalizer canonicalizes roles and NFKC whitespace.
- **Detection (`src/detection/`)**: Compiled regex + multi-turn context rules (`RuleBasedSafetyEngine`) paired with an OpenAI-compatible JSON classifier (`ContextualLLMClassifier`) that isolates transcripts inside `<UNTRUSTED_TRANSCRIPT>` tags, enforces token-interval rate limiting, and falls back to multi-turn heuristics on timeout/error.
- **Risk Scoring (`src/risk/scorer.py`)**: `score = min(100, primary + 0.25 * secondary + repeat_bonus)`, where each violation contribution is `severity_weight * category_multiplier * confidence`. `max_severity` and `avg_confidence` are stored separately.
- **Storage & API (`src/database/`, `src/api/`)**: 8-table SQLAlchemy schema (`agents`, `policies`, `calls`, `conversation_messages`, `violations`, `invariant_results`, `processing_metrics`, `audit_logs`) with Alembic migrations (`0001_initial`) and FastAPI endpoints.

## 5. Invariants, Concurrency & Edge Conditions
Eight formal invariants (`INV-001`–`INV-008` in `src/verification/invariants.py`) are evaluated on every call: unique non-empty `call_id`, idempotent duplicate handling, no safe classification on unverified PII leaks, mandatory `CRITICAL` escalation for verification bypasses, valid severity enums, evidence/source retention, mandatory alerting on criticals, and recoverable `FAILED` status logging.

Concurrency is handled via Redis priority queues (`safecall:calls:critical`, `safecall:calls`, `safecall:calls:dlq`) with local in-memory fallback, exponential backoff retries, Dead-Letter Queueing, and `SIGINT`/`SIGTERM` graceful shutdown. Adversarial tests target prompt injections, multi-turn bypasses, invalid payloads (422), and LLM/Redis outages.

## 6. Empirical Benchmarks & Performance Metrics
Evaluated on 750 held-out synthetic calls (`data/test/test.jsonl`, seed=42, 4 worker threads, SQLite persistence, `LLM_ENABLED=false` fallback mode, Python 3.11.5 on Windows 11):
- **Throughput**: `51.46 calls/sec` (~4.45M calls/day projected vs. 100k/day = `1.16 calls/sec`).
- **Latency**: Avg `77.294 ms`, P50 `51.475 ms`, P95 `229.047 ms`, P99 `383.364 ms`.
- **Reliability**: `0.0%` error rate, `0` invariant failures.
- **Synthetic Classification**: Precision `1.0000`, Recall `1.0000`, F1 `1.0000` (`TN=479, FP=0, FN=0, TP=271`).

## 7. Trade-Off Analysis & Scalability Limits
- **Rules + Fallback vs. Live LLM**: Deterministic rules sustain ~51 calls/sec locally; live external LLM APIs add 300–1,200 ms latency and rate limits.
- **10x Bottlenecks & Remediation**: At 10x scale (~1M calls/day or heavy burst), SQLite write locks and single-node Redis connections saturate. Switching to PostgreSQL 16 + PgBouncer, horizontal worker pods, and async batching removes the write bottleneck.

## 8. AI Assistance Audit Log (Mandatory)
- **Tools Used**: Gemini / Antigravity coding assistant for initial module scaffolding, SQLAlchemy schema generation, and test boilerplate.
- **Flaw Identified**: In `src/database/repository.py`, `CallAuditRepository.ensure_agent()` initially used a non-atomic `db.get()` followed by `db.add()`.
- **Diagnosis & Fix**: Under `test_batch_and_worker_pool_with_redis_fallback` (4 concurrent threads), simultaneous inserts for the same `agent_id` raised `sqlite3.IntegrityError: UNIQUE constraint failed: agents.agent_id`. Fixed by wrapping the insert in a nested transaction savepoint (`with self.db.begin_nested():`) and catching `IntegrityError` to re-fetch the committed row. Verified with all 22 pytest cases passing.
