from datetime import datetime, timezone
from typing import Literal
from pydantic import BaseModel, Field, field_validator

SUPPORTED_CURRENCIES = {"USD", "EUR", "GBP", "INR"}
TransactionType = Literal["deposit", "withdrawal", "fee", "transfer"]

class TransactionCreate(BaseModel):
    client_ref: str = Field(min_length=1, max_length=150)
    external_id: str = Field(min_length=1, max_length=150)
    transaction_type: TransactionType
    amount_minor: int = Field(gt=0, le=100_000_000_000)
    currency: str = Field(min_length=3, max_length=3)
    occurred_at: datetime

    @field_validator("currency")
    @classmethod
    def currency_supported(cls, value):
        value = value.upper()
        if value not in SUPPORTED_CURRENCIES:
            raise ValueError("unsupported currency")
        return value

    @field_validator("occurred_at")
    @classmethod
    def date_not_future(cls, value):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        if value > datetime.now(timezone.utc):
            raise ValueError("occurred_at cannot be in the future")
        return value

class CorrectionCreate(BaseModel):
    external_id: str = Field(min_length=1, max_length=150)
    reason: str = Field(min_length=3, max_length=400)

class BulkImport(BaseModel):
    # Keep rows raw so one malformed row does not invalidate the whole batch.
    rows: list[dict] = Field(max_length=1000)

class TransactionOut(BaseModel):
    id: int
    client_ref: str
    external_id: str
    transaction_type: str
    amount_minor: int
    currency: str
    occurred_at: datetime
    reversal_of_id: int | None = None
