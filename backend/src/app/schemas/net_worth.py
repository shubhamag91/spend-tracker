from __future__ import annotations
from datetime import date
from typing import List
from pydantic import BaseModel


class NetWorthSnapshotOut(BaseModel):
    date: date
    total: float
    sheet_tab: str

    model_config = {"from_attributes": True}


class NetWorthImportResult(BaseModel):
    imported: int
    skipped: List[str]   # tab names that weren't a dated snapshot with a Total row
    first_date: date
    last_date: date
