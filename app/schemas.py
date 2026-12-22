from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ParsedTransaction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_cents: int = Field(gt=0)
    description: str = Field(min_length=1, max_length=255)
    category_id: int = Field(gt=0)
    transaction_date: date
    transaction_type: Literal["expense", "income"]


class ParsedMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transactions: list[ParsedTransaction] = Field(default_factory=list, max_length=20)
    clarification: str | None = Field(default=None, max_length=500)
