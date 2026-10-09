"""Tiny idempotent schema migrations for SQLite.

The project creates tables with Base.metadata.create_all, which makes new tables
(like `accounts`) but never ALTERs an existing table to add a column. This module
fills that gap for additive column changes so an already-populated DB upgrades in
place without dropping data. Safe to run on every startup.
"""
import logging
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

# (table, column, column DDL) — additive only.
_ADDITIVE_COLUMNS = [
    ("transactions", "account_id", "INTEGER REFERENCES accounts(id)"),
    ("transactions", "bucket", "TEXT"),
    ("transactions", "is_tax", "BOOLEAN NOT NULL DEFAULT 0"),
    ("subscription_rules", "frequency", "TEXT NOT NULL DEFAULT 'monthly'"),
    ("subscription_rules", "min_amount", "REAL"),
    ("subscription_rules", "monthly_amount", "REAL"),
    ("investment_rules", "label", "TEXT"),
    ("ingest_log", "statement_date", "DATE"),
    ("transactions", "is_refund", "BOOLEAN NOT NULL DEFAULT 0"),
    ("transactions", "billing_month", "DATE"),
]


def run_migrations(engine: Engine) -> None:
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    added = set()
    with engine.begin() as conn:
        for table, column, ddl in _ADDITIVE_COLUMNS:
            if table not in existing_tables:
                continue  # create_all will build it fresh with the column already present
            cols = {c["name"] for c in inspector.get_columns(table)}
            if column not in cols:
                logger.info("migration: adding %s.%s", table, column)
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
                added.add((table, column))
    if ("transactions", "is_refund") in added:
        _backfill_refunds(engine)
    if ("transactions", "billing_month") in added:
        _backfill_billing_months(engine)
    _drop_subscription_keyword_unique(engine)


def _backfill_refunds(engine: Engine) -> None:
    """Classify existing credits as refunds once, when the column first appears.
    Card refunds were previously lumped in with card payments, so they move out of
    that bucket. Manually-bucketed rows (poker, marked transfers) are left alone."""
    from sqlalchemy.orm import Session
    from app.ingestion.normalizer import CARD_SOURCES
    from app.models.transaction import Transaction
    from app.utils.refunds import is_refund, pair_full_refunds
    with Session(engine) as db:
        n = 0
        for t in db.query(Transaction).filter(
            Transaction.transaction_type == "credit", Transaction.bucket.is_(None),
            Transaction.is_internal_transfer == False, Transaction.is_investment == False,
        ):
            card = t.source in CARD_SOURCES
            if is_refund(t.description, t.transaction_type, card):
                t.is_refund = True
                if card:
                    t.is_card_payment = False
                n += 1
        db.commit()
        pairs = pair_full_refunds(db, "real")
    logger.info("migration: marked %d existing credits as refunds, %d cancelling a purchase", n, pairs)


def _backfill_billing_months(engine: Engine) -> None:
    """Set billing_month once, when the column first appears, on spend/income rows whose
    narration names the month they're for (rent paid a day early, interest to month-end)."""
    from sqlalchemy.orm import Session
    from app.models.transaction import Transaction
    from app.utils.periods import billing_month
    with Session(engine) as db:
        n = 0
        for t in db.query(Transaction).filter(Transaction.is_internal_transfer == False,
                                              Transaction.is_investment == False):
            month = billing_month(t.description, t.date)
            if month != t.date.replace(day=1):
                t.billing_month = month
                n += 1
        db.commit()
    logger.info("migration: set billing_month on %d transactions", n)


def _drop_subscription_keyword_unique(engine: Engine) -> None:
    """SQLite can't ALTER away a UNIQUE constraint, so rebuild `subscription_rules`
    without the keyword-unique once (multiple bills can share a merchant string,
    disambiguated by min_amount). Idempotent — only runs while the constraint exists.
    """
    insp = inspect(engine)
    if "subscription_rules" not in insp.get_table_names():
        return
    has_unique = any(u.get("column_names") == ["keyword"] for u in insp.get_unique_constraints("subscription_rules")) or \
        any(i.get("unique") and i.get("column_names") == ["keyword"] for i in insp.get_indexes("subscription_rules"))
    if not has_unique:
        return

    from app.models.subscription_rule import SubscriptionRule
    cols = [c.name for c in SubscriptionRule.__table__.columns]
    collist = ", ".join(cols)
    with engine.begin() as conn:
        rows = [dict(r._mapping) for r in conn.execute(text(f"SELECT {collist} FROM subscription_rules"))]
        conn.execute(text("DROP TABLE subscription_rules"))
    SubscriptionRule.__table__.create(bind=engine)  # recreate from the model (no unique)
    if rows:
        placeholders = ", ".join(f":{c}" for c in cols)
        with engine.begin() as conn:
            conn.execute(text(f"INSERT INTO subscription_rules ({collist}) VALUES ({placeholders})"), rows)
    logger.info("migration: rebuilt subscription_rules without keyword-unique (%d rows kept)", len(rows))
