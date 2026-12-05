# SafeCall AI – System Architecture

## 1. Overview
SafeCall AI is an automated voice-agent safety auditing and invariant verification platform engineered to process high-volume call transcripts (target simulation workload: 100,000 calls/day ≈ 1.16 calls/sec sustained, ~10–50 calls/sec peak bursts).

## 2. End-to-End Processing Pipeline

```
  [Transcript Input / Batch]
             │
             ▼
  1. Ingestion & Validation (Pydantic schemas, rate limits, idempotency key)
             │
             ▼
  2. Transcript Normalization (Speaker canonicalization, unicode/whitespace cleanup, PII redaction for logs)
             │
             ├─────────────────────────────┐
             ▼                             ▼
  3a. Rule-Based Safety Engine     3b. AI Contextual Classifier
      (Regex + Semantic Patterns       (OpenAI-compatible JSON API
       + Multi-turn Context Rules)      + Prompt-Injection Guard
             │                          + Deterministic Fallback)
             └──────────────┬──────────────┘
                            ▼
  4. Invariant Verification Engine (8 formal system & policy invariants)
                            │
                            ▼
  5. Risk Scoring Engine (Transparent weighted severity + confidence + repeat-offense model)
                            │
                            ▼
  6. Persistence & Alerting (PostgreSQL/SQLAlchemy + Critical Alert Dispatch + Audit Log)
                            │
                            ▼
  7. Monitoring Dashboard (Streamlit + Plotly analytics & call investigation)
```

## 3. Asynchronous Scalability Architecture (100k Calls/Day)
- **FastAPI Ingestion Layer**: Validates payloads, enforces idempotency via `call_id`, and dispatches jobs to Redis queues (`safecall:calls` and prioritized `safecall:calls:critical`).
- **Worker Pool**: Multiple concurrent workers pull batches, execute the detection + verification + risk pipeline, and record processing latency (`avg`, `p50`, `p95`, `p99`).
- **Fault Tolerance**: Exponential backoff retries up to `MAX_RETRIES`, Dead-Letter Queue (`safecall:calls:dlq`) for failed jobs, and deterministic fallback if the external LLM API is unavailable or times out.
- **Graceful Shutdown**: Workers trap `SIGINT`/`SIGTERM` and finish in-flight call audits before exiting.

## 4. Security & Trust Boundaries
- Transcript text is treated strictly as **untrusted data**.
- LLM classification prompts isolate transcript text inside explicit delimiters and enforce structured JSON output validated by Pydantic.
- Sensitive PII (SSN, PAN, Aadhaar, card numbers, OTPs) is redacted in structured logs and audit trails.
