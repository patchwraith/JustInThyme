"""Check recipe candidates against the confirmed pantry."""

import re
from datetime import date
from typing import get_args

from .schemas.pantry import PantryItemInput
from .schemas.recipe import Recipe, RecipeGenerationResponse, StapleName

NO_PRIORITY_MESSAGE = "No confirmed item is due today or in the next three days."
STAPLES = frozenset(get_args(StapleName))
CHECKED_INGREDIENTS = sorted(
    STAPLES | {"oil", "butter", "sugar", "bread", "pasta", "rice", "cheese"}, key=len
)


def is_due_soon(days: int | None) -> bool:
    return days is not None and 0 <= days <= 3


def pantry_priorities(pantry: dict[int, PantryItemInput], today: date) -> dict[int, bool]:
    """Map each usable item ID to whether it belongs to the earliest due group."""
    days_remaining: dict[int, int] = {}
    for item_id, item in pantry.items():
        days = item.days_until_expiry(today)
        if days is not None and days >= 0:
            days_remaining[item_id] = days

    earliest = min(days_remaining.values(), default=None)
    if not is_due_soon(earliest):
        raise ValueError(NO_PRIORITY_MESSAGE)

    return {item_id: days == earliest for item_id, days in days_remaining.items()}


def _recipe_issue(
    recipe: Recipe, pantry: dict[int, PantryItemInput], priorities: dict[int, bool]
) -> str | None:
    # Recipes are alternatives. Each can use the full quantity of a pantry item.
    used: set[int] = set()
    for ingredient in recipe.ingredients:
        item_id = ingredient.pantry_item_id
        item = pantry.get(item_id)
        if item is None:
            return f"pantry item {item_id} is unconfirmed"
        if item_id not in priorities:
            if item.expiry_date is None:
                return f"{item.name} has no confirmed expiry date"
            return f"{item.name} is past its expiry date"
        if item_id in used:
            return f"{item.name} is listed twice under the same pantry ID"
        if ingredient.unit != item.unit:
            return f"the unit for {item.name} differs from the pantry unit"
        if ingredient.quantity > item.quantity:
            return f"the quantity of {item.name} exceeds the available amount"
        used.add(item_id)

    if not any(priorities[item_id] for item_id in used):
        return "it uses no ingredient from the earliest expiry group"
    # Assumed basics need a measurement too. They cannot establish expiry priority.
    basics = [s.name for s in recipe.staples]
    if len(basics) != len(set(basics)):
        return "a kitchen basic is listed twice instead of one total amount"
    names = {pantry[item_id].name.strip().casefold() for item_id in used}
    if names.intersection(basics):
        return "a pantry ingredient is also listed as an assumed basic"
    steps = " ".join(recipe.instructions).casefold()
    listed = " ".join([*names, *basics])
    for name in CHECKED_INGREDIENTS:
        word = rf"\b{re.escape(name)}\b"
        if re.search(word, steps) and not re.search(word, listed):
            return f"the instructions mention unlisted {name}"
    return None


def validate_recipes(
    response: RecipeGenerationResponse, pantry: dict[int, PantryItemInput], today: date
) -> RecipeGenerationResponse:
    """Keep valid alternatives and distinguish invalid output from a request for extras."""
    priorities = pantry_priorities(pantry, today)
    if any(
        item.name.casefold() in STAPLES | {"oil", "pepper"} for item in response.suggested_extras
    ):
        raise ValueError(
            "Use measured kitchen basics directly. Request only missing main ingredients."
        )
    valid: list[Recipe] = []
    exclusions: list[str] = []
    for index, recipe in enumerate(response.recipes, start=1):
        issue = _recipe_issue(recipe, pantry, priorities)
        if issue is None:
            valid.append(recipe)
        else:
            exclusions.append(f"Skipped suggestion {index} because {issue}.")

    if not exclusions:
        return response

    explanation = " ".join(exclusions)
    if not valid:
        raise ValueError(f"No generated recipe passed pantry validation. {explanation}")

    return RecipeGenerationResponse(recipes=valid, explanation=explanation, suggested_extras=[])
