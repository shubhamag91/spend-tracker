"""Which month a bill is *for*. Rent and similar bills are often paid a day or two
early, and the narration says so:

    NEFT DR-PUNB0296800-SUBHASH KUMAR SINGH-…-SEP 26 RENT     paid 31 Aug
    NEFT DR-PUNB0296800-SUBHASH KUMAR SINGH-…-FEB RENT        paid 31 Jan

Bucketing those by payment date shows two rents in one month and none in the next.
When a narration names a month next to the payment date, that month wins; a named
month further away is more likely a merchant's name than a billing period, so it's
ignored.
"""
from __future__ import annotations
import re
from datetime import date

_MONTH_RE = re.compile(
    r"(?<![A-Z])(JANUARY|JAN|FEBRUARY|FEB|MARCH|MAR|APRIL|APR|MAY|JUNE|JUN|JULY|JUL|AUGUST|AUG|"
    r"SEPTEMBER|SEPT|SEP|OCTOBER|OCT|NOVEMBER|NOV|DECEMBER|DEC)(?![A-Z])\s*'?(\d{4}|\d{2})?(?!\d)"
)
_MONTH_NO = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}


def _index(d: date) -> int:
    return d.year * 12 + d.month - 1


def billing_month(description: str, paid_on: date) -> date:
    """First day of the month this payment is for: the month named in the narration
    when it is within one month of the payment, else the payment month."""
    paid = _index(paid_on)
    for m in reversed(list(_MONTH_RE.finditer((description or "").upper()))):
        month = _MONTH_NO[m.group(1)[:3]]
        if m.group(2):
            years = [int(m.group(2)) % 100 + 2000 if len(m.group(2)) == 2 else int(m.group(2))]
        else:
            years = [paid_on.year - 1, paid_on.year, paid_on.year + 1]
        for y in years:
            if abs(y * 12 + month - 1 - paid) <= 1:
                return date(y, month, 1)
    return paid_on.replace(day=1)
