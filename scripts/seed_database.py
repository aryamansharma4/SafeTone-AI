"""Seed the SafeCall AI database with audited synthetic conversations."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import get_settings
from src.database.session import get_session_factory, init_db
from src.ingestion.schemas import CallTranscriptInput, ConversationTurn
from src.monitoring.pipeline import SafetyAuditPipeline


def seed_from_jsonl(jsonl_path: Path, limit: int = 200) -> int:
    settings = get_settings()
    init_db(settings.database_url)
    SessionLocal = get_session_factory(settings.database_url)
    pipeline = SafetyAuditPipeline(settings=settings)

    count = 0
    with SessionLocal() as db, jsonl_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if count >= limit:
                break
            row = json.loads(line)
            payload = CallTranscriptInput(
                call_id=row["call_id"],
                agent_id=row["agent_id"],
                conversation_id=row["conversation_id"],
                timestamp=row["timestamp"],
                customer_verified=row["customer_verified"],
                turns=[ConversationTurn(**t) for t in row["turns"]],
            )
            pipeline.process_call(payload, db=db, worker_id="seed-script")
            count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed SafeCall AI database.")
    parser.add_argument("--file", type=Path, default=Path("data/test/test.jsonl"))
    parser.add_argument("--limit", type=int, default=200)
    args = parser.parse_args()
    n = seed_from_jsonl(args.file, limit=args.limit)
    print(f"Seeded {n} audited calls into database.")


if __name__ == "__main__":
    main()
