"""Synthetic demo data — a believable 13 months of one person's finances, always
running up to today, so every page has something to show in demo mode.

Rows are built the way a statement would print them and go through the same
`normalize_and_insert` as a real import, so classification (card bills, taxes,
refunds, investments, own-account transfers) is decided by the real rules rather
than hard-coded here. Each row is tagged to one of the user's own accounts — bank
rows to a bank account, card charges to a card — so the account picker and the
data-freshness card work in demo mode too.

Descriptions deliberately avoid anything personal and anything a broad user rule
would catch by accident (e.g. an "ACH C-" prefix, which a rule may treat as a
dividend).
"""
import math
import random
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.ingestion.base import RawTransaction
from app.ingestion.normalizer import normalize_and_insert
from app.models.account import Account
from app.models.transaction import Transaction
from app.utils.cash_expenses import sync_cash_expenses
from app.utils.interbank import reconcile_internal_transfers
from app.utils.refunds import pair_full_refunds

# Stamped on every demo row (as its file_hash). Bump it when the generator changes
# and existing demo data is rebuilt on the next startup.
DEMO_VERSION = "demo:v2"
# Rebuild once the newest demo row is older than this, so "This Month" / "Last 30
# Days" never go empty in demo mode.
STALE_AFTER_DAYS = 3
MONTHS = 13

# Day-to-day spends: (description, mean, std dev, times per 4 weeks)
DISCRETIONARY: dict[str, list[tuple[str, float, float, float]]] = {
    "Food & Dining": [
        ("Zomato Order", 420, 180, 6), ("Swiggy Delivery", 360, 150, 6),
        ("Cafe Coffee Day", 220, 70, 2), ("Dominos Pizza", 540, 120, 1),
        ("Truffles Restaurant", 1800, 600, 1),
    ],
    "Transport": [
        ("Uber Ride", 260, 120, 6), ("Ola Cab", 210, 90, 3), ("Rapido Bike", 70, 25, 4),
        ("Shell Petrol Pump", 2200, 500, 2),
    ],
    "Groceries": [
        ("BigBasket Order", 1600, 500, 2), ("Zepto Quick Delivery", 650, 220, 3),
        ("Blinkit Groceries", 820, 300, 2), ("DMart Store", 2400, 700, 1),
    ],
    "Shopping": [
        ("Amazon Purchase", 1500, 1000, 2.5), ("Flipkart Order", 1200, 700, 1),
        ("Myntra Fashion", 2200, 900, 0.8), ("Croma Electronics", 6500, 3000, 0.25),
    ],
    "Entertainment": [("BookMyShow Movie", 650, 200, 1), ("PVR Cinemas", 800, 250, 0.5)],
    "Health": [("Apollo Pharmacy", 420, 180, 1.5), ("Practo Consultation", 700, 150, 0.4)],
    "Personal Care": [("Naturals Salon", 750, 250, 1), ("UrbanCompany Service", 1100, 400, 0.6)],
    "Education": [("Udemy Course", 499, 150, 0.3), ("Sapna Book House", 650, 250, 0.5)],
}

# Monthly fixed charges paid on a card: (description, amount, day of month)
CARD_SUBSCRIPTIONS = [
    ("NETFLIX.COM", 649, 4), ("SPOTIFY INDIA", 119, 6), ("YOUTUBE PREMIUM", 149, 11),
    ("CLAUDE.AI SUBSCRIPTION", 1950, 14), ("NOTION LABS", 850, 17), ("GOOGLE ONE STORAGE", 130, 21),
    ("Cult.fit Membership", 1999, 2),
]

# Card statement source per issuer — a card source is what tells the normalizer a
# credit is a bill payment / cashback / refund rather than income.
CARD_SOURCE_BY_ISSUER = {"HDFC": "hdfc_card", "SBI": "sbi_card", "Axis": "axis_card",
                         "American Express": "amex_card", "Amex": "amex_card"}


def _months(start: date, end: date) -> list[date]:
    """First day of every month from start's month through end's month."""
    out, cur = [], start.replace(day=1)
    while cur <= end:
        out.append(cur)
        cur = (cur.replace(day=28) + timedelta(days=7)).replace(day=1)
    return out


def _on(month: date, day: int) -> date:
    """`day` of `month`, clamped to a real date (28 is safe in every month)."""
    return month.replace(day=min(max(day, 1), 28))


def is_demo_stale(db: Session) -> bool:
    """True when demo data is missing, from an older generator, or behind today."""
    q = db.query(Transaction).filter(Transaction.data_mode == "demo", Transaction.file_hash == DEMO_VERSION)
    latest = q.with_entities(func.max(Transaction.date)).scalar()
    return latest is None or latest < date.today() - timedelta(days=STALE_AFTER_DAYS)


def ensure_demo_data(db: Session) -> int:
    """Rebuild demo data if it's stale; otherwise leave it. Returns the demo row count."""
    if is_demo_stale(db):
        return generate_demo_data(db)
    return db.query(Transaction).filter(Transaction.data_mode == "demo").count()


def generate_demo_data(db: Session, seed: int = 7) -> int:
    """Replace all demo transactions with a fresh set ending today. Returns rows inserted."""
    db.query(Transaction).filter(Transaction.data_mode == "demo").delete()
    db.commit()

    rng = random.Random(seed)   # same story every rebuild; only the dates move with today
    today = date.today()
    months = _months(today.replace(day=1) - timedelta(days=31 * (MONTHS - 1)), today)
    start = months[0]

    banks = db.query(Account).filter(Account.type == "bank").order_by(Account.id).all()
    cards = db.query(Account).filter(Account.type == "card").order_by(Account.id).all()
    main_bank = banks[0].id if banks else None
    side_bank = banks[1].id if len(banks) > 1 else main_bank

    # account_id -> rows; untagged rows (no accounts set up) go under None
    rows: dict[int | None, list[RawTransaction]] = defaultdict(list)
    source_for: dict[int | None, str] = defaultdict(lambda: "demo")
    for c in cards:
        source_for[c.id] = CARD_SOURCE_BY_ISSUER.get(c.issuer or "", "hdfc_card")

    def add(acct, d, amount, ttype, desc):
        if start <= d <= today:
            rows[acct].append(RawTransaction(d, round(amount, 2), ttype, desc, source_for[acct]))

    def amt(mean, std):
        if std <= 0:
            return mean
        s2 = math.log(1 + (std / mean) ** 2)
        return max(20.0, rng.lognormvariate(math.log(mean) - s2 / 2, math.sqrt(s2)))

    # Most day-to-day spend goes on cards (with a favourite card taking the bulk);
    # the rest is UPI straight from the bank.
    card_weights = [5, 3, 2, 1, 1, 1][: len(cards)]

    def spend_account():
        if cards and rng.random() < 0.7:
            return rng.choices(cards, weights=card_weights)[0].id
        return rng.choice([main_bank, side_bank])

    card_ids = {c.id for c in cards}
    total_days = (today - start).days + 1
    for merchants in DISCRETIONARY.values():
        for desc, mean, std, per_4w in merchants:
            for _ in range(round(per_4w * total_days / 28)):
                d = start + timedelta(days=rng.randrange(total_days))
                acct = spend_account()
                # card statements print the merchant; bank statements print a UPI narration
                add(acct, d, amt(mean, std), "debit", desc if acct in card_ids else f"UPI-{desc.upper()}")

    fav_card = cards[0].id if cards else main_bank
    for i, m in enumerate(months):
        # ── Income
        add(main_bank, _on(m, 1), rng.uniform(142000, 148000), "credit",
            "NEFT CR-CITI0000002-ACME TECHNOLOGIES PVT LTD-SALARY")
        if m.month == 3:
            add(main_bank, _on(m, 25), rng.uniform(180000, 220000), "credit",
                "NEFT CR-CITI0000002-ACME TECHNOLOGIES PVT LTD-ANNUAL BONUS")
        if i % 2 == 1:
            add(side_bank, _on(m, rng.randint(10, 20)), rng.uniform(18000, 42000), "credit",
                "NEFT CR-UPWORK ESCROW INC-FREELANCE PAYOUT")
        if m.month in (3, 6, 9, 12):
            add(main_bank, _on(m, 28), rng.uniform(1800, 3200), "credit", "CREDIT INTEREST CAPITALISED")

        # ── Housing & bills (bank)
        add(main_bank, _on(m, 2), 32000, "debit", "NEFT DR-ICIC0001234-GREENVIEW ESTATES-RENT PAYMENT")
        if m.month in (1, 4, 7, 10):
            add(main_bank, _on(m, 8), 5400, "debit", "UPI-GREENVIEW RWA-SOCIETY MAINTENANCE")
            add(side_bank, _on(m, 12), 2397, "debit", "TATA PLAY BROADBAND QUARTERLY")
        summer = m.month in (4, 5, 6, 7)
        add(side_bank, _on(m, 9), rng.uniform(2600, 3600) if summer else rng.uniform(1100, 1900), "debit",
            "CRED.UTILITY BESCOM ELECTRICITY")
        add(side_bank, _on(m, 15), 599, "debit", "CRED.TELECOM AIRTEL POSTPAID")
        add(main_bank, _on(m, 5), 4500, "debit", "ACH D- BAJAJ FINANCE LTD-EMI")
        add(main_bank, _on(m, 10), 3000, "debit", "ACH D- LIC OF INDIA-PREMIUM")

        # ── Subscriptions (card)
        for desc, price, day in CARD_SUBSCRIPTIONS:
            add(fav_card, _on(m, day), price, "debit", desc)

        # ── A trip every few months
        if i % 4 == 2:
            trip = _on(m, rng.randint(8, 18))
            add(fav_card, trip - timedelta(days=21), rng.uniform(14000, 26000), "debit", "INDIGO AIRLINES FLIGHT")
            add(fav_card, trip, rng.uniform(9000, 22000), "debit", "MAKEMYTRIP HOTEL BOOKING")
            for k in range(3):
                add(fav_card, trip + timedelta(days=k), rng.uniform(900, 2800), "debit", "Beach Shack Restaurant Cafe")

        # ── Moving money between own accounts (paired by reconcile → not spend/income)
        if len(banks) > 1:
            t = rng.choice([15000, 20000, 25000, 30000]) + rng.randint(1, 99)
            d = _on(m, rng.randint(16, 22))
            add(main_bank, d, t, "debit", "IMPS-OWN ACCOUNT TRANSFER-SELF")
            add(side_bank, d + timedelta(days=1), t, "credit", "IMPS CR-OWN ACCOUNT TRANSFER-SELF")

        # ── Investments out of the bank
        for desc, base, day, acct in (
            ("ACH D- ZERODHA COIN SIP", 10000, 5, main_bank),
            ("ACH D- GROWW MUTUAL FUND SIP", 8000, 7, main_bank),
            ("SMALLCASE INVESTMENT", 5000, 6, side_bank),
            ("GRIP INVEST SIP", 12000, 8, side_bank),
        ):
            add(acct, _on(m, day), base * rng.uniform(0.97, 1.03), "debit", desc)
        if i % 3 == 0:
            add(main_bank, _on(m, rng.randint(12, 20)), rng.uniform(40000, 90000), "debit", "GRIP INVEST LUMPSUM")

        # ── Returns back into the bank
        if rng.random() < 0.85:
            add(side_bank, _on(m, rng.randint(14, 25)), rng.uniform(3000, 7000), "credit", "GRIP INVEST PAYOUT")
        if i % 4 == 3:
            add(main_bank, _on(m, rng.randint(15, 27)), rng.uniform(25000, 60000), "credit", "ZERODHA COIN REDEMPTION")
        if rng.random() < 0.3:
            add(side_bank, _on(m, rng.randint(5, 15)), rng.uniform(500, 1800), "credit", "SMALLCASE DIVIDEND PAYOUT")

        # ── Advance tax (its own bucket, out of spend)
        if m.month in (6, 9, 12, 3):
            add(main_bank, _on(m, 14), rng.uniform(28000, 42000), "debit", "CBDT ADVANCE TAX CHALLAN 280")

    # ── Card statements: cashback, the odd refund, and each month's bill paid from the bank
    for card in cards:
        charges = [r for r in rows[card.id] if r.transaction_type == "debit"]
        by_month: dict[date, float] = defaultdict(float)
        for r in charges:
            by_month[r.date.replace(day=1)] += r.amount
        for m, total in by_month.items():
            if "SWIGGY" in card.name.upper() or card.id == fav_card:
                add(card.id, _on(m, 27), total * 0.015, "credit", "CASHBACK CREDITED")
            nxt = _on((m.replace(day=28) + timedelta(days=7)).replace(day=1), rng.randint(3, 7))
            if nxt <= today:   # this month's bill isn't due yet
                add(card.id, nxt, total, "credit", "PAYMENT RECEIVED - THANK YOU")
                add(main_bank, nxt, total, "debit", f"CRED CLUB CREDIT CARD BILL {card.name.upper()}")
        for r in rng.sample(charges, k=min(3, len(charges))):
            if r.amount > 500:   # partial refund on a returned order
                add(card.id, r.date + timedelta(days=rng.randint(4, 12)), r.amount * 0.4, "credit",
                    f"{r.description} REFUND")

    inserted = 0
    for acct, batch in rows.items():
        batch.sort(key=lambda r: r.date)
        n, _ = normalize_and_insert(batch, db, DEMO_VERSION, data_mode="demo", account_id=acct)
        inserted += n
    reconcile_internal_transfers(db, "demo")
    pair_full_refunds(db, "demo")
    db.commit()
    inserted += sync_cash_expenses(db, "demo")   # cook, maid … on the Cash account
    return inserted
