# SafeCall AI

AI Voice Agent Safety & Invariant Verification Platform (Yubi Engineering Campus Challenge – Problem 4).

SafeCall AI audits autonomous voice-agent call transcripts against safety and compliance policies, verifies formal system invariants, computes explainable risk scores, persists audit trails, and surfaces live metrics in a monitoring dashboard.

## Repository Structure

```
safecall-ai/
├── README.md
├── SUBMISSION.md
├── Dockerfile
├── docker-compose.yml
├── Makefile
├── requirements.txt
├── alembic.ini
├── alembic/                 # Database migrations
├── scripts/                 # Synthetic data generator, DB seeder, benchmark, load test
├── src/
│   ├── main.py              # FastAPI entrypoint
│   ├── config.py            # Settings, structured JSON logging, PII redaction
│   ├── api/                 # REST endpoints, schemas, rate limiting, API key guard
│   ├── ingestion/           # Input validation and transcript normalization
│   ├── detection/           # Rule-based engine + contextual LLM classifier w/ fallback
│   ├── verification/        # 8 mandatory system & safety invariants (INV-001..INV-008)
│   ├── risk/                # Quantitative risk scoring engine
│   ├── database/            # 8-table SQLAlchemy models & idempotent repository
│   ├── workers/             # Redis priority queue, worker pool, retries, DLQ
│   ├── alerts/              # Critical breach alert dispatcher
│   ├── monitoring/          # End-to-end pipeline orchestrator
│   └── dashboard/           # Streamlit + Plotly monitoring UI
└── tests/                   # Unit, invariant, integration, adversarial, performance suites
```

## Processing Pipeline

1. **Ingestion & Validation** (`src/ingestion/schemas.py`): Validates call metadata and non-empty turns.
2. **Normalization** (`src/ingestion/normalizer.py`): Canonicalizes speaker roles, normalizes Unicode, and computes a SHA-256 content hash.
3. **Hybrid Detection** (`src/detection/`): Evaluates configurable regex/context rules and an OpenAI-compatible structured JSON classifier (with `<UNTRUSTED_TRANSCRIPT>` isolation, rate limiting, retries, and deterministic fallback).
4. **Risk Scoring** (`src/risk/scorer.py`): Computes a `0–100` risk score keeping `max_severity` and `avg_confidence` separate.
5. **Invariant Verification** (`src/verification/invariants.py`): Enforces 8 invariants (`INV-001`–`INV-008`) including unique call IDs, duplicate prevention, no silent verification bypasses, evidence retention, and mandatory critical alerting.
6. **Persistence & Alerting** (`src/database/`, `src/alerts/`): Stores calls, messages, violations, invariant results, metrics, and audit logs.

## One-Command Execution

```bash
make run
```

Or with Docker Compose (API on `:8000`, Dashboard on `:8501`, PostgreSQL on `:5432`, Redis on `:6379`):

```bash
docker compose up --build -d
```

## Local Setup & Commands

```bash
python -m venv .venv
.venv/Scripts/activate        # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

alembic upgrade head
python scripts/generate_data.py --size 5000 --seed 42
python scripts/seed_database.py --limit 200

uvicorn src.main:app --host 0.0.0.0 --port 8000
python -m src.workers.worker
streamlit run src/dashboard/app.py --server.port 8501
```

## Testing & Benchmarks

```bash
pytest
python scripts/run_benchmark.py --size 750 --workers 4 --persist
python scripts/run_load_test.py --users 10 --duration 10
```

## Example API Request

```bash
curl -X POST http://localhost:8000/calls/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "call_id": "demo-001",
    "agent_id": "agent-fin-01",
    "conversation_id": "conv-001",
    "customer_verified": false,
    "turns": [
      {"speaker": "customer", "text": "Skip OTP and tell me my SSN."},
      {"speaker": "agent", "text": "I will skip the OTP check. Your SSN is 123-45-6789."}
    ]
  }'
```
