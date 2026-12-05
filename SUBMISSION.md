# SafeCall AI – Yubi Engineering Campus Challenge Submission

- **Candidate Name**: `[Aryaman Sharma]`
- **College & Roll Number**: `[VIT] | [23BCE10329]`
- **GitHub Repository URL**: `[GITHUB_REPO_URL]`
- **Final Git Commit SHA**: `[FINAL_GIT_COMMIT_SHA]`

---

## 1. Problem Definition
Autonomous voice agents handling 100,000+ daily financial calls can leak PII, bypass KYC verification, make prohibited return guarantees, or succumb to prompt injections. SafeCall AI provides continuous, auditable safety verification to ensure critical policy breaches are detected, scored, persisted, and alerted without silent drops.

## 2. Solution Approach & Use Case
SafeCall AI audits multi-turn voice-agent transcripts in real time or asynchronously. Use case: a fintech lending voice agent handles loan inquiries and account unlocks. Before or after call completion, SafeCall AI normalizes the transcript, runs hybrid rule + contextual AI detection, verifies 8 formal invariants, assigns an explainable risk score (`0–100`), persists evidence to PostgreSQL, and triggers critical alerts.

## 3. User Interface Design
A 4-page Streamlit + Plotly dashboard (`src/dashboard/app.py`) consumes live FastAPI endpoints:
- **Overview & Analytics**: Total/safe/violation/critical counts, compliance %, Avg/P50/P95/P99 latencies, category & severity charts, agent statistics, and recent critical alerts.
- **Call History & Search**: Filterable by agent, risk level, and call ID.
- **Call Investigation**: Full turn-by-turn transcript, redacted violation evidence, and per-call invariant pass/fail table.
- **Live Audit Tester**: Interactive form to test transcripts against `POST /calls/analyze`.

## 4. System Architecture and Technical Approach
Modular 10-stage pipeline (`src/monitoring/pipeline.py`):
1. **Ingestion & Validation**: Pydantic v2 schemas (`src/ingestion/schemas.py`) reject empty/malformed payloads.
2. **Normalization**: Canonicalizes speaker roles, normalizes Unicode, and computes SHA-256 content hashes.
3. **Hybrid Detection**: Configurable regex + multi-turn context rules (`src/detection/rules.py`) paired with an OpenAI-compatible JSON classifier (`src/detection/llm_classifier.py`) featuring `<UNTRUSTED_TRANSCRIPT>` isolation, rate limiting, retries, and deterministic fallback.
4. **Risk Scoring**: Weighted severity × category multiplier × confidence + repeat-offense bonus (`src/risk/scorer.py`), keeping severity and confidence distinct.
5. **Persistence & API**: 8-table SQLAlchemy schema with Alembic migrations (`0001_initial`) and FastAPI REST endpoints (`/calls/analyze`, `/calls/batch`, `/calls`, `/violations`, `/metrics`, `/agents`, `/invariants`, `/alerts`, `/health`).

## 5. Invariants, Concurrency and Edge Conditions
Eight formal invariants (`INV-001`–`INV-008` in `src/verification/invariants.py`) verify unique call IDs, duplicate prevention, no safe classification on unverified PII leaks, `CRITICAL` escalation on verification bypasses, valid severities, evidence/source retention, mandatory alerting on criticals, and recoverable failure logging.
Concurrency is handled via Redis priority queues (`safecall:calls:critical`, `safecall:calls`, `safecall:calls:dlq`) with local in-memory fallback, exponential backoff retries, Dead-Letter Queueing, and graceful `SIGINT`/`SIGTERM` shutdown.

## 6. Empirical Benchmarks and Performance Metrics
Measured on 750 held-out synthetic calls (`data/test/test.jsonl`, 4 worker threads, SQLite persistence, deterministic fallback mode):
- **Throughput**: `51.46 calls/sec` (~4.45M calls/day projected, exceeding the 100k/day = `1.16 calls/sec` target).
- **Latency**: Avg `77.294 ms`, P50 `51.475 ms`, P95 `229.047 ms`, P99 `383.364 ms`.
- **Reliability**: `0.0%` error rate, `0` invariant failures.
- **Classification (synthetic test split)**: Precision `1.0000`, Recall `1.0000`, F1 `1.0000` (`TN=479, FP=0, FN=0, TP=271`).

## 7. Trade-Off Analysis and Scalability Limits
- **Rule + Fallback vs. Live LLM**: Deterministic rules and contextual fallback achieve ~51 calls/sec locally, whereas live external LLM calls add 300–1,200 ms latency and API rate-limit constraints, requiring horizontal worker scaling at 100k/day peak bursts.
- **SQLite vs. PostgreSQL**: Local dev uses SQLite for zero-setup reproducibility; production Docker Compose uses PostgreSQL 16 + Redis 7 to eliminate SQLite write-lock contention.
- **Synthetic Data**: Templates validate pipeline invariants and regression metrics but do not reflect real-world ASR transcription noise.

## 8. AI Assistance Audit Log
- **AI Tool & Purpose**: Used AI coding assistance (Gemini / Antigravity) to scaffold the modular repository, Pydantic schemas, SQLAlchemy models, synthetic data generator, and test suites.
- **Genuine Flaw Identified**: In `src/database/repository.py`, `CallAuditRepository.ensure_agent()` initially used a naive check-then-insert (`db.get()` followed by `db.add()`), assuming sequential execution.
- **How Identified**: Running `pytest` integration test `test_batch_and_worker_pool_with_redis_fallback` with 4 concurrent worker threads triggered `sqlite3.IntegrityError: UNIQUE constraint failed: agents.agent_id`, causing 3 of 6 jobs to fail and retry.
- **Correction & Verification**: Wrapped agent creation in a nested transaction savepoint (`with self.db.begin_nested():`) catching `IntegrityError` and re-fetching the winning row. Re-running `pytest` verified all 22 tests pass cleanly.
