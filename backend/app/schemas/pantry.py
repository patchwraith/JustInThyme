import re
from datetime import date, datetime
from typing import Annotated, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator


def _require_calendar_date(value: object) -> date | str:
    """Reject timestamps and let Pydantic check that the calendar date exists."""
    if type(value) is date:
        return value
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value
    raise ValueError("Expected a date in YYYY-MM-DD format")


CalendarDate = Annotated[date, BeforeValidator(_require_calendar_date)]


class PantryItemInput(BaseModel):
    """A pantry entry supplied by the user, with an optional expiration date."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1)
    quantity: float = Field(gt=0, strict=True, allow_inf_nan=False)
    unit: str = Field(min_length=1)
    expiry_date: CalendarDate | None = None

    def days_until_expiry(self, today: date | None = None) -> int | None:
        """Return zero on the expiry date, negative days afterwards, or None if unknown."""
        if self.expiry_date is None:
            return None
        if today is None:
            today = date.today()
        return (self.expiry_date - today).days


class PantryPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1)
    quantity: float | None = Field(default=None, gt=0, strict=True, allow_inf_nan=False)
    unit: str | None = Field(default=None, min_length=1)
    expiry_date: CalendarDate | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Supply at least one change.")
        for key in self.model_fields_set - {"expiry_date"}:
            if getattr(self, key) is None:
                raise ValueError(f"{key} cannot be null.")
        return self


class StorageDuration(BaseModel):
    days: int
    source: str


class ShelfEstimate(BaseModel):
    source: str
    product: str
    reference_date: date
    guidance: str
    estimated_date: date


class PantryItem(PantryItemInput):
    id: int
    updated_at: datetime
    estimate: ShelfEstimate | None = None
