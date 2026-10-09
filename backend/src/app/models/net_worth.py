from __future__ import annotations
from datetime import datetime, date
from sqlalchemy import Integer, String, Float, Date, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class NetWorthSnapshot(Base):
    """The grand total from one dated tab of the user's net-worth sheet — investments,
    bank balances, money lent — as of that day. The sheet stays the source of truth:
    importing it again replaces every snapshot."""
    __tablename__ = "net_worth_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[date] = mapped_column(Date, nullable=False, unique=True)
    total: Mapped[float] = mapped_column(Float, nullable=False)
    sheet_tab: Mapped[str] = mapped_column(String, nullable=False)   # tab it was read from
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
