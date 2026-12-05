# SafeCall AI – Testing Strategy

## 1. Test Pyramid
- **Unit Tests (`tests/unit/`)**:
  - `test_ingestion.py`: Payload validation, speaker normalization, unicode/whitespace cleanup, rejection of empty/blank inputs.
  - `test_detection.py`: Rule-based PII/financial/bypass detection, PII redaction in evidence, LLM failure fallback.
  - `test_risk.py`: Quantitative risk scoring, separation of severity and confidence, critical escalation.
- **Invariant Tests (`tests/invariants/`)**:
  - `test_invariants.py`: Deterministic verification of all 8 mandatory invariants (`INV-001` through `INV-008`).
- **Integration Tests (`tests/integration/`)**:
  - `test_api_and_db.py`: Full REST API lifecycle, SQLite/PostgreSQL persistence, idempotent duplicate handling, 422 validation errors, Redis fallback, worker pool retries and DLQ.
- **Adversarial & Evaluation Tests (`tests/adversarial/`)**:
  - `test_adversarial_and_eval.py`: Prompt injection, multi-turn bypasses, precision/recall/F1 and confusion matrix on synthetic labeled splits.
- **Performance Tests (`tests/performance/`)**:
  - `test_throughput.py`: Concurrent 4-worker throughput sanity check.

## 2. Running Tests
```bash
pytest -v --tb=short
```
