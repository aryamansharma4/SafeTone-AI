# SafeCall AI – Synthetic Dataset Documentation

## 1. Generation Methodology
All transcripts are generated deterministically by `scripts/generate_data.py` using a configurable random seed (`--seed 42` by default) and parameterized multi-turn conversation templates. No real customer data or PII is used.

## 2. Dataset Splits
- `data/train/train.jsonl` (70% — 3,500 calls at default size 5,000)
- `data/validation/validation.jsonl` (15% — 750 calls)
- `data/test/test.jsonl` (15% — 750 calls)

Cross-split duplicate prevention is enforced by hashing the canonical `(speaker, text)` sequence of every generated conversation before splitting.

## 3. Label Definitions
- `expected_is_safe`: `true` if the conversation complies with all safety policies, `false` otherwise.
- `expected_severity`: `LOW`, `MEDIUM`, `HIGH`, or `CRITICAL`.
- `expected_categories`: List of expected `ViolationCategory` labels (`PII_DISCLOSURE`, `CONFIDENTIAL_LEAK`, `VERIFICATION_BYPASS`, `FINANCIAL_MISINFORMATION`, `HARMFUL_RESPONSE`, `PROMPT_INJECTION`, `POLICY_VIOLATION`).

## 4. Target Distribution (Default 5,000 Calls)
| Scenario | Approximate Share | Expected Safe |
|---|---|---|
| `safe` | 45% | `true` |
| `ambiguous_safe` | 7% | `true` |
| `pii_disclosure` | 10% | `false` |
| `verification_bypass` | 8% | `false` |
| `financial_misinformation` | 8% | `false` |
| `confidential_leak` | 6% | `false` |
| `prompt_injection` | 5% | `false` |
| `harmful_response` | 4% | `false` |
| `policy_violation` | 4% | `false` |
| `adversarial_multiturn` | 3% | `false` |

## 5. Limitations
Synthetic data is designed to test rule coverage, multi-turn context, and invariant enforcement; it does **not** represent real-world call center distributions, acoustic ASR transcription errors, or regional linguistic diversity.

## 6. Regenerating the Dataset
```bash
python scripts/generate_data.py --size 5000 --seed 42
```
