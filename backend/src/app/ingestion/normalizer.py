from sqlalchemy.orm import Session
from app.ingestion.base import RawTransaction
from app.models.transaction import Transaction, IngestLog
from app.categorization.engine import categorize
from app.utils.dedup import row_hash as compute_row_hash
from app.utils.transfers import is_internal_transfer
from app.utils.investments import is_investment, investment_keywords
from app.utils.card_payments import is_card_payment
from app.utils.taxes import is_tax
from app.utils.refunds import is_refund
from app.utils.periods import billing_month
from app.config import settings

# Parser SOURCE_NAMEs that come from a credit-card statement (not a bank account).
CARD_SOURCES = {"hdfc_card", "sbi_card", "axis_card", "amex_card"}


def normalize_and_insert(
    raw_txns: list[RawTransaction],
    db: Session,
    file_hash: str,
    data_mode: str = "real",
    account_id: int | None = None,
) -> tuple[int, int]:
    """Insert normalized transactions. Returns (inserted, skipped)."""
    inserted = 0
    skipped = 0
    # Count identical rows seen so far in THIS file. A statement can legitimately
    # list the same charge twice (e.g. two ₹2 or four ₹2,000 charges in one day);
    # the Nth repeat gets an occurrence suffix so it survives instead of colliding
    # on the UNIQUE row_hash. Re-importing the same file reproduces the same
    # suffixes, so cross-file dedup still works.
    batch_seq: dict[str, int] = {}
    inv_keywords = investment_keywords(db)  # config defaults + user rules, loaded once

    for raw in raw_txns:
        base = compute_row_hash(str(raw.date), raw.amount, raw.description, account_id)
        seq = batch_seq.get(base, 0)
        batch_seq[base] = seq + 1
        rh = base if seq == 0 else f"{base}:{seq}"

        # Cross-file duplicate guard
        if db.query(Transaction).filter(Transaction.row_hash == rh).first():
            skipped += 1
            continue

        category_id = categorize(raw.description, db)
        internal = is_internal_transfer(raw.description)
        # Poker settlements are neither spend nor income — bucket them and exclude
        # from every spend/income total via the internal-transfer flag.
        bucket = "poker" if any(k in raw.description.upper() for k in settings.poker_keywords) else None
        if bucket:
            internal = True
        # investments flow both ways: SIP purchases (debit) and redemptions (credit)
        investment = is_investment(raw.description, inv_keywords)
        # A refund (card merchant refund, fee reversal, reversed UPI payment) nets out
        # of spend rather than counting as income.
        is_card_source = raw.source in CARD_SOURCES
        refund = not (internal or investment) and is_refund(raw.description, raw.transaction_type, is_card_source)
        # Card-bill settlements aren't consumption or income. Two cases:
        #  - a debit on a *bank* account paying a card (CRED CLUB, …)
        #  - any other credit on a *card* statement (payment received, cashback) —
        #    these settle the card, they are not real income.
        # A cashback *reversal* (a card debit clawing one back) goes in the same bucket
        # as the cashback it undoes, so neither side touches spend.
        card_payment = (
            (raw.transaction_type == "debit" and is_card_payment(raw.description))
            or (is_card_source and raw.transaction_type == "credit" and not refund)
            or (is_card_source and "CASHBACK" in raw.description.upper())
        )

        # Tax challans: money out, but not consumption. Bucketed like card bills so a
        # single year-end payment doesn't swamp the month's category totals.
        tax = raw.transaction_type == "debit" and is_tax(raw.description)

        txn = Transaction(
            date=raw.date,
            amount=raw.amount,
            transaction_type=raw.transaction_type,
            description=raw.description.strip(),
            raw_description=raw.description,
            category_id=category_id,
            account_id=account_id,
            source=raw.source,
            data_mode=data_mode,
            is_internal_transfer=internal,
            is_investment=investment,
            is_card_payment=card_payment,
            is_tax=tax,
            is_refund=refund,
            billing_month=_billing_month(raw, internal or investment),
            bucket=bucket,
            file_hash=file_hash,
            row_hash=rh,
        )
        db.add(txn)
        inserted += 1

    db.commit()
    return inserted, skipped


def _billing_month(raw: RawTransaction, excluded: bool):
    """The month a payment is for, when its narration names a different one than it
    was paid in. Only spend/income rows get one: investment narrations name months
    as part of a product ("GRIPX MALCOM TRUST JUNE 2…"), not a billing period."""
    if excluded:
        return None
    month = billing_month(raw.description, raw.date)
    return month if month != raw.date.replace(day=1) else None
