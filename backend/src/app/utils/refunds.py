"""Detect refunds — money handed back against an earlier spend. A refund nets out
of spend (same category, same month) rather than counting as income.

On a card statement every credit is one of three things:

    PAYMENT RECEIVED 000DP2161688STIITP1BWM4      bill payment  → card settlement
    10% Swiggy CashBack                            cashback      → card settlement
    TUI MALAYSIAKUALA LUMPUR                       merchant refund
    SBR ANNUAL FEE REVERSA(EXCL TAX 179.82)        fee reversal  → refund

Bill payments are the ones that must never be mistaken for a refund (a ₹80k
payment would wipe out a month of spend), so they are matched on the issuers'
payment wording and everything else that isn't cashback is a refund. Merchant
refunds can't be matched by keyword at all — HDFC prints just the merchant name.

On a bank account only an explicitly-labelled refund qualifies (`REV:UPI/…`,
`… UPI REFUND`, Yes Bank's `UPI CR ADJ :<utr>:…` reversal of a failed payment);
other credits stay income.
"""
from __future__ import annotations
import re
from app.utils.card_payments import is_card_payment
from app.utils.taxes import is_tax

# How issuers narrate a bill payment landing on the card itself.
_CARD_SIDE_PAYMENT = ("PAYMENT RECEIVED", "THANK YOU", "BBPS", "AUTOPAY", "AUTO DEBIT", "NEFT", "IMPS")
_BANK_REFUND = re.compile(r"^\s*REV[:/-]|REFUND|UPI CR ADJ", re.IGNORECASE)


def is_cashback(description: str) -> bool:
    up = (description or "").upper()
    return "CASHBACK" in up or "CASH BACK" in up


def is_card_bill_payment(description: str) -> bool:
    """A card-statement credit that is the bill being paid."""
    up = (description or "").upper()
    return any(k in up for k in _CARD_SIDE_PAYMENT) or is_card_payment(description)


def is_refund(description: str, transaction_type: str, is_card_source: bool) -> bool:
    if transaction_type != "credit" or is_tax(description):  # a tax refund isn't spend coming back
        return False
    if is_card_source:
        return not is_cashback(description) and not is_card_bill_payment(description)
    return bool(_BANK_REFUND.search(description or ""))


_PAIR_WINDOW_DAYS = 180


def pair_full_refunds(db, mode: str = "real") -> int:
    """Cancel each refund that exactly reverses an earlier purchase — same account,
    same merchant, same amount, within the window — by putting both rows in the
    "refunded" bucket, which drops out of spend entirely. Netting alone would leave
    a booking refunded the next month as a spike then a negative month. Partial or
    unmatched refunds stay as refunds and net on their own date. Returns pairs made."""
    from datetime import timedelta
    from app.models.transaction import Transaction
    from app.utils.merchant import normalize_merchant
    pairs = 0
    for r in db.query(Transaction).filter(Transaction.data_mode == mode, Transaction.is_refund == True,
                                          Transaction.bucket.is_(None)).order_by(Transaction.date, Transaction.id):
        key = normalize_merchant(r.description)
        purchase = next((d for d in db.query(Transaction).filter(
            Transaction.data_mode == mode, Transaction.account_id == r.account_id,
            Transaction.transaction_type == "debit", Transaction.bucket.is_(None),
            Transaction.is_internal_transfer == False, Transaction.is_investment == False,
            Transaction.is_card_payment == False, Transaction.is_tax == False,
            Transaction.date <= r.date, Transaction.date >= r.date - timedelta(days=_PAIR_WINDOW_DAYS),
            Transaction.amount.between(r.amount - 0.01, r.amount + 0.01),
        ).order_by(Transaction.date.desc(), Transaction.id.desc()) if normalize_merchant(d.description) == key), None)
        if purchase is not None:
            r.bucket = purchase.bucket = "refunded"
            db.flush()   # so the next refund's lookup can't claim this purchase again
            pairs += 1
    db.commit()
    return pairs
