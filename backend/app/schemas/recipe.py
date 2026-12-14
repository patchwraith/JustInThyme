from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    model_validator,
)

NonEmptyText = Annotated[str, Field(min_length=1)]


class _RecipeOutput(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, allow_inf_nan=False
    )


class RecipeIngredient(_RecipeOutput):
    """Amount needed from a confirmed pantry item, using its original ID and unit."""

    pantry_item_id: PositiveInt
    quantity: PositiveFloat
    unit: NonEmptyText


StapleName = Literal[
    "water",
    "cooking oil",
    "olive oil",
    "vegetable oil",
    "salt",
    "black pepper",
    "paprika",
    "smoked paprika",
    "chili flakes",
    "chili powder",
    "cayenne",
    "ground cumin",
    "ground coriander",
    "turmeric",
    "garam masala",
    "curry powder",
    "garlic powder",
    "onion powder",
    "dried oregano",
    "dried basil",
    "dried thyme",
    "ground cinnamon",
    "ground ginger",
]


class KitchenStaple(_RecipeOutput):
    """A measured kitchen basic that does not need a pantry entry."""

    name: StapleName
    quantity: PositiveFloat
    unit: Literal["tsp", "tbsp", "cup", "ml", "g", "L"]


class SuggestedExtra(_RecipeOutput):
    """An ingredient to ask the user about before it can be used."""

    name: NonEmptyText
    quantity: PositiveFloat
    unit: NonEmptyText


class Recipe(_RecipeOutput):
    """One candidate recipe for the backend to check against the current pantry."""

    title: NonEmptyText
    description: NonEmptyText
    servings: PositiveInt
    preparation_time_minutes: NonNegativeInt
    cooking_time_minutes: NonNegativeInt
    ingredients: list[RecipeIngredient] = Field(
        min_length=1, description="Measured main ingredients from the supplied pantry IDs."
    )
    staples: list[KitchenStaple] = Field(
        description="Total amount of each assumed oil, spice, seasoning and water used. Otherwise []."
    )
    instructions: list[NonEmptyText] = Field(
        min_length=3, description="Ordered steps with amounts, heat, timing and signs of doneness."
    )


class RecipeGenerationResponse(_RecipeOutput):
    """Structured output from a successful recipe generation request."""

    recipes: list[Recipe] = Field(
        max_length=5,
        description=(
            "Aim for 3–5 distinct recipes. Each must use an ingredient from the "
            "earliest eligible expiry group. Return an empty list if none are feasible."
        ),
    )
    explanation: NonEmptyText | None = Field(
        description="Explain why fewer than three recipes are feasible. Otherwise use null."
    )
    suggested_extras: list[SuggestedExtra] = Field(
        description="Suggest specific extras when no recipe is feasible. Otherwise return []."
    )

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if len(self.recipes) < 3 and self.explanation is None:
            raise ValueError("Explain why fewer than three recipes are feasible.")
        if not self.recipes and not self.suggested_extras:
            raise ValueError("Suggest at least one extra when no recipe is feasible.")
        if self.recipes and self.suggested_extras:
            raise ValueError("Only suggest extras when no recipe is feasible.")
        return self
