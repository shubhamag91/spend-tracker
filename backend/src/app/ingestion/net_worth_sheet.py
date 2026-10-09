"""Read a net-worth workbook: one tab per snapshot, named for the day it was taken
("19th May", "11 Apr19", "12Feb 2021", "9oct26"), whose grand total sits in the row
that says "Total" in column A (column C = amount put in, column D = current amount).

Older tab names often leave the year out. Tabs run oldest to newest, so the year is
inferred from the tab order, anchored on the first tab that does name one.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from datetime import date
from openpyxl import load_workbook

_MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july",
                "august", "september", "october", "november", "december"]
# day, month word, optional 2- or 4-digit year — "5th June", "11 Apr19", "12Feb 2021"
_TAB_DATE = re.compile(r"^\s*(\d{1,2})(?:st|nd|rd|th)?\s*([A-Za-z]{3,9})\s*(\d{4}|\d{2})?(?!\d)")


@dataclass
class Snapshot:
    date: date
    total: float
    sheet_tab: str


@dataclass
class SheetResult:
    snapshots: list[Snapshot]   # oldest first
    skipped: list[str]          # tabs that aren't a dated snapshot with a Total


def _month(word: str) -> int | None:
    w = word.lower()
    if w == "sept":
        return 9
    for i, name in enumerate(_MONTH_NAMES, 1):
        if name.startswith(w):
            return i
    return None


def _tab_day(title: str) -> tuple[int, int, int | None] | None:
    """(month, day, year or None) from a tab name, or None if it doesn't start with a date."""
    m = _TAB_DATE.match(title)
    month = _month(m[2]) if m else None
    if month is None:
        return None
    year = int(m[3]) + (2000 if len(m[3]) == 2 else 0) if m[3] else None
    return month, int(m[1]), year


def _total(ws) -> float | None:
    """Column D of the first row whose column A is "Total" — the sheet's grand total."""
    for row in ws.iter_rows(min_col=1, max_col=4, values_only=True):
        if isinstance(row[0], str) and row[0].strip().lower() == "total":
            value = row[3] if len(row) > 3 else None
            return float(value) if isinstance(value, (int, float)) else None
    return None


def _infer_years(parts: list[tuple[int, int, int | None]], today: date) -> list[int]:
    """Fill in missing years. Walking forward, a tab dated earlier in the year than the
    one before it starts a new year; walking back, a later-dated one is a year earlier.
    With no year anywhere, the newest tab is taken to be within the past year."""
    years = [y for _, _, y in parts]
    anchor = next((i for i, y in enumerate(years) if y is not None), None)
    if anchor is None:
        anchor = len(parts) - 1
        month, day, _ = parts[anchor]
        years[anchor] = today.year if (month, day) <= (today.month, today.day) else today.year - 1
    for i in range(anchor + 1, len(parts)):
        if years[i] is None:
            years[i] = years[i - 1] + (0 if parts[i][:2] >= parts[i - 1][:2] else 1)
    for i in range(anchor - 1, -1, -1):
        if years[i] is None:
            years[i] = years[i + 1] - (0 if parts[i][:2] <= parts[i + 1][:2] else 1)
    return years


def read_net_worth_workbook(path: str, today: date | None = None) -> SheetResult:
    wb = load_workbook(path, data_only=True, read_only=True)   # cached values, not formulas
    tabs: list[tuple[str, tuple[int, int, int | None], float]] = []
    skipped: list[str] = []
    try:
        for ws in wb.worksheets:
            day = _tab_day(ws.title)
            total = _total(ws) if day else None
            if day is None or total is None:
                skipped.append(ws.title)
            else:
                tabs.append((ws.title, day, total))
    finally:
        wb.close()

    years = _infer_years([day for _, day, _ in tabs], today or date.today()) if tabs else []
    by_date: dict[date, Snapshot] = {}
    for (title, (month, day, _), total), year in zip(tabs, years):
        try:
            d = date(year, month, day)
        except ValueError:   # "31 Feb" and the like
            skipped.append(title)
            continue
        by_date[d] = Snapshot(d, total, title)   # two tabs on one day: the later tab wins
    return SheetResult(sorted(by_date.values(), key=lambda s: s.date), skipped)
