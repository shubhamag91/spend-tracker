"""Detect tax payments — income tax, advance tax, TDS challans and the like.

Tax is real money leaving the account, but it is not consumption: a single
quarterly or year-end challan is several times a normal month's spend and
swamps every category chart it lands in. Like card bills, it gets its own
bucket and is pulled out of spend.

Banks narrate the same payment several ways depending on the rail used — the
CBDT challan number, the payment gateway's merchant string, or the old ITNS
form code — so match on any of them.
"""
from __future__ import annotations
from app.config import settings


def is_tax(description: str, keywords: list[str] | None = None) -> bool:
    keywords = keywords if keywords is not None else settings.tax_keywords
    if not description:
        return False
    up = description.upper()
    return any(k.upper() in up for k in keywords)
