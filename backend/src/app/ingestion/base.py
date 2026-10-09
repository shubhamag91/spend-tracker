import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional
import pdfplumber


@dataclass
class RawTransaction:
    date: date
    amount: float
    transaction_type: str  # 'debit' | 'credit'
    description: str
    source: str


class BaseParser(ABC):
    SOURCE_NAME: str = "unknown"
    # Card statements print the date the issuer generated them. Parsers for those set
    # a regex whose group 1 is that date (found on page 1), plus its strptime format.
    STATEMENT_DATE_RE: Optional[re.Pattern] = None
    STATEMENT_DATE_FORMAT: str = ""

    @abstractmethod
    def can_parse(self, filepath: str, headers: list[str]) -> bool:
        """Return True if this parser recognizes the file."""
        ...

    @abstractmethod
    def parse(self, filepath: str) -> list[RawTransaction]:
        """Parse the file and return a list of RawTransaction objects."""
        ...

    def statement_date(self, filepath: str) -> Optional[date]:
        """The date this statement was generated, if the format prints one."""
        if self.STATEMENT_DATE_RE is None:
            return None
        with pdfplumber.open(filepath) as pdf:
            return self.statement_date_from_text(pdf.pages[0].extract_text() or "")

    def statement_date_from_text(self, text: str) -> Optional[date]:
        m = self.STATEMENT_DATE_RE.search(text) if self.STATEMENT_DATE_RE else None
        return datetime.strptime(m.group(1), self.STATEMENT_DATE_FORMAT).date() if m else None
