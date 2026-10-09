"""One-off: fill ingest_log.statement_date for statements ingested before it was
recorded, by re-reading the PDFs still in the watched folder (matched on file hash,
so renamed files are found too). Safe to re-run — only touches rows still missing it.

    python scripts/backfill_statement_dates.py
"""
import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from app.config import settings
from app.database import engine, SessionLocal
from app.ingestion.registry import get_parser
from app.migrations import run_migrations
from app.models.transaction import IngestLog
from app.utils.dedup import file_hash
from app.utils.pdf_decrypt import unlock_if_encrypted


def main() -> None:
    run_migrations(engine)
    db = SessionLocal()
    pending = defaultdict(list)
    for log in db.query(IngestLog).filter(IngestLog.status == "success", IngestLog.statement_date.is_(None)):
        pending[log.file_hash].append(log)

    filled = 0
    for path in sorted(Path(settings.watched_folder).rglob("*.pdf")):
        logs = pending.get(file_hash(str(path)))
        if not logs:
            continue
        unlocked = unlock_if_encrypted(str(path))
        try:
            parse_path = unlocked or str(path)
            stmt_date = get_parser(parse_path).statement_date(parse_path)
        finally:
            if unlocked:
                os.unlink(unlocked)
        if stmt_date:
            for log in logs:
                log.statement_date = stmt_date
            filled += 1
            print(f"{path.parent.name}/{path.name}: {stmt_date}")

    db.commit()
    db.close()
    print(f"filled statement dates for {filled} file(s)")


if __name__ == "__main__":
    main()
