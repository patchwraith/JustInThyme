from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .pantry import CalendarDate, PantryItem, PantryItemInput, ShelfEstimate
from .recipe import SuggestedExtra


class SavedIngredient(BaseModel):
    pantry_item_id: int | None
    name: str
    quantity: float
    unit: str
    is_staple: bool = False


class SavedRecipe(BaseModel):
    id: int
    generation_id: UUID
    title: str
    description: str
    servings: int
    preparation_time_minutes: int
    cooking_time_minutes: int
    instructions: list[str]
    ingredients: list[SavedIngredient]
    created_at: datetime
    label: str = "AI-generated suggestion"


class Question(BaseModel):
    request_id: UUID = Field(default_factory=uuid4)
    kind: Literal["date", "estimate", "extras"]
    message: str
    item: PantryItem | None = None
    estimate: ShelfEstimate | None = None
    suggested_extras: list[SuggestedExtra] = Field(default_factory=list)
    lookup_status: Literal["unavailable", "no_match"] | None = None
    reference_date: date | None = None


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    action: Literal["date", "lookup", "accept", "skip", "add", "cancel"]
    expiry_date: CalendarDate | None = None
    reference_date: CalendarDate | None = None
    items: list[PantryItemInput] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def check_details(self) -> Self:
        if self.action == "date" and self.expiry_date is None:
            raise ValueError("Supply expiry_date to confirm a date.")
        if self.action == "lookup":
            if not self.reference_date:
                raise ValueError("Provide the purchase date for a lookup.")
            if self.reference_date > date.today():
                raise ValueError("The starting date cannot be in the future.")
        if self.action == "add" and not self.items:
            raise ValueError("Confirm at least one extra item.")
        return self


class WorkflowResult(BaseModel):
    status: Literal["ready", "needs_confirmation", "no_priority", "cancelled"]
    recipes: list[SavedRecipe] = Field(default_factory=list)
    notices: list[str] = Field(default_factory=list)
    explanation: str | None = None
    pending: Question | None = None
