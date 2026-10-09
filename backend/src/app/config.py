from pathlib import Path
from pydantic_settings import BaseSettings


_DATA_DIR = Path(__file__).parent.parent.parent / "data"


class Settings(BaseSettings):
    database_url: str = f"sqlite:///{_DATA_DIR / 'spend_tracker.db'}"
    watched_folder: str = str(_DATA_DIR / "watched_folder")
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]
    # Account-holder name(s) EXACTLY as they appear in your bank statements, used
    # to detect self / internal transfers between your own accounts (these are
    # excluded from income and spend analytics). Replace the placeholder with your
    # own name(s), or set ACCOUNT_HOLDER_NAMES in config/.env — see config/.env.example.
    account_holder_names: list[str] = ["YOUR_NAME_AS_IN_STATEMENTS"]
    # Investment-platform / fund names — flows to/from these are wealth, not
    # consumption (or real income), so they are pulled out of spend & income.
    # Applies to both debits (SIP purchases) and credits (redemptions).
    investment_keywords: list[str] = [
        "GRIP", "INDSTOCKS", "ZERODHA", "GROWW", "SMALLCASE", "KUVERA",
        "UPSTOX", "INDMONEY", "BROKING", "COIN DCX",
        "MUTUAL FUND", "WEALTH INDIA", "SIP ", "MOTILAL OSWAL", "CANARA ROBECO",
        "EDELWEISS", "NIPPON INDIA", "PARAG PARIKH", "MIRAE", "QUANT MUTUAL",
        "AXIS MUTUAL", "SBI MUTUAL", "HDFC MUTUAL", "ICICI PRU", "KOTAK MUTUAL",
        "UTI MUTUAL", "ADITYA BIRLA SUN", "DSP MUTUAL", "TATA MUTUAL", "FRANKLIN",
    ]
    # Credit-card bill payments — money settling a card where the actual spend
    # already happened on the card. Shown separately, not as category spend.
    card_payment_keywords: list[str] = [
        "CRED CLUB", "CRED.CLUB", "CREDITCARD", "CREDIT CARD", "CARD PAYMENT",
        "CC PAYMENT", "AUTOPAY-CRED", "BILLDESK CRED",
        # INDmoney's card bill-pay handle (indmoneycc.bdpg@hdfcbank) — it also contains
        # "INDMONEY", the investment keyword, so it must be recognised as a card bill first
        "INDMONEYCC",
        # Match CRED's card-settlement handle only. A bare "CRED." prefix would also
        # catch CRED.TELECOM / CRED.UTILITY / CRED.GIFTCARD — bills you *pay through*
        # CRED, which are ordinary spend, not a card being settled.
    ]
    # Tax payments — income tax / advance tax / TDS challans. Real money out, but
    # not consumption: one year-end challan dwarfs a normal month of spend, so it
    # gets its own bucket instead of swamping the category charts.
    tax_keywords: list[str] = [
        "INCOMETAX", "INCOME TAX", "ADVANCE TAX", "SELF ASSESSMENT TAX",
        # CBDT is the tax board itself — its challans narrate as "CBDT/BANK REFERENCE…"
        "CBDT", "TAXPAY", "TAX PAYMENT",
        # legacy challan form codes still used by some netbanking rails
        "ITNS280", "ITNS 280", "ITNS281", "ITNS 281",
    ]
    # Poker settlements — money in/out of a private game, neither spend nor income
    # (tagged into the "poker" bucket, excluded from spend/income). Counterparty names
    # are personal, so they live in config/.env (gitignored), NOT here — set
    # POKER_KEYWORDS='["NAME ONE","NAME TWO"]'. See config/.env.example.
    poker_keywords: list[str] = []
    # Passwords for encrypted PDF statements (e.g. Axis credit-card statements).
    # The ingestion layer tries each one to unlock a protected PDF before parsing.
    # Personal, so kept in config/.env (gitignored) — set PDF_PASSWORDS='["PWD1"]'.
    pdf_passwords: list[str] = []

    class Config:
        env_file = str(Path(__file__).parent.parent.parent / "config" / ".env")


settings = Settings()
