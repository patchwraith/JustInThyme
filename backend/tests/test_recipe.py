import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app.llm import generate_recipes
from app.recipe_validation import validate_recipes
from app.schemas.pantry import PantryItemInput
from app.schemas.recipe import Recipe, RecipeGenerationResponse

TODAY = date(2026, 12, 13)
TOMATO = {"pantry_item_id": 1, "quantity": 0.5, "unit": "pieces"}
BREAD = {"pantry_item_id": 2, "quantity": 1, "unit": "slices"}
TOAST = {
    "title": "Tomato toast",
    "description": "Fresh tomato on crisp toast.",
    "servings": 1,
    "preparation_time_minutes": 3,
    "cooking_time_minutes": 2,
    "ingredients": [TOMATO, BREAD],
    "staples": [],
    "instructions": ["Slice the tomato.", "Toast the bread for 2 minutes.", "Top with tomato."],
}
EXTRA = {"name": "Bread", "quantity": 1, "unit": "slices"}


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5])
def test_recipe_response_from_json(count: int):
    payload = {
        "recipes": [{**TOAST, "title": f"Toast variation {i + 1}"} for i in range(count)],
        "explanation": "Only bread and tomatoes are available." if count < 3 else None,
        "suggested_extras": [],
    }

    result = RecipeGenerationResponse.model_validate_json(json.dumps(payload))

    assert result.model_dump(mode="json") == payload


def test_no_recipes_requests_confirmation_of_specific_extras():
    result = RecipeGenerationResponse.model_validate(
        {
            "recipes": [],
            "explanation": "There is only half a tomato available.",
            "suggested_extras": [EXTRA],
        }
    )

    assert not result.recipes
    assert result.suggested_extras[0].name == "Bread"


@pytest.mark.parametrize(
    ("count", "explanation", "extras"),
    [
        (6, None, []),
        (2, None, []),
        (1, "   ", []),
        (1, "Limited ingredients.", [EXTRA]),
        (0, "Limited ingredients.", []),
        (0, None, [EXTRA]),
        (0, "Limited ingredients.", [{**EXTRA, "name": " "}]),
    ],
)
def test_inconsistent_or_invalid_outcome_is_rejected(count, explanation, extras):
    with pytest.raises(ValidationError):
        RecipeGenerationResponse.model_validate(
            {"recipes": [TOAST] * count, "explanation": explanation, "suggested_extras": extras}
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("servings", 0),
        ("cooking_time_minutes", -1),
        ("ingredients", []),
        ("ingredients", [{**TOMATO, "pantry_item_id": 0}]),
        ("ingredients", [{**TOMATO, "quantity": False}]),
        ("ingredients", [{**TOMATO, "quantity": -1}]),
        ("ingredients", [{**TOMATO, "expiry_date": "2026-12-15"}]),
        ("staples", [{"name": "chicken", "quantity": 1, "unit": "g"}]),
        ("staples", [{"name": "olive oil", "quantity": 0, "unit": "tbsp"}]),
        ("staples", [{"name": "paprika", "quantity": 1, "unit": "to taste"}]),
        ("instructions", []),
        ("instructions", ["Cook it."]),
        ("instructions", ["   "]),
    ],
)
def test_invalid_recipe_is_rejected(field: str, value: object):
    with pytest.raises(ValidationError) as error:
        Recipe.model_validate({**TOAST, field: value})

    assert error.value.errors()[0]["loc"][0] == field


@pytest.fixture
def pantry() -> dict[int, PantryItemInput]:
    return {
        1: PantryItemInput(name="Tomato", quantity=0.5, unit="pieces", expiry_date=TODAY),
        2: PantryItemInput(
            name="Bread", quantity=1, unit="slices", expiry_date=TODAY + timedelta(days=1)
        ),
        3: PantryItemInput(name="Onion", quantity=1, unit="pieces"),
        4: PantryItemInput(
            name="Apple", quantity=1, unit="pieces", expiry_date=TODAY - timedelta(days=1)
        ),
    }


@pytest.mark.parametrize(
    ("ingredients", "reason"),
    [
        ([TOMATO, {**BREAD, "pantry_item_id": 99}], "unconfirmed"),
        ([TOMATO, {**TOMATO, "pantry_item_id": 3}], "no confirmed expiry date"),
        ([TOMATO, {**TOMATO, "pantry_item_id": 4}], "past its expiry date"),
        ([TOMATO, {**BREAD, "unit": "g"}], "unit"),
        ([TOMATO, {**BREAD, "quantity": 2}], "exceeds"),
        ([TOMATO, TOMATO], "listed twice"),
        ([BREAD], "earliest expiry group"),
    ],
)
def test_invalid_recipe_raises_a_pantry_error(pantry, ingredients, reason):
    response = RecipeGenerationResponse.model_validate(
        {
            "recipes": [{**TOAST, "ingredients": ingredients}],
            "explanation": "Limited ingredients.",
            "suggested_extras": [],
        }
    )

    with pytest.raises(ValueError, match=reason):
        validate_recipes(response, pantry, TODAY)


@pytest.mark.parametrize(
    ("step", "missing"),
    [
        ("Drizzle with olive oil.", "oil"),
        ("Serve with rice.", "rice"),
        ("Add paprika.", "paprika"),
    ],
)
def test_ingredients_mentioned_only_in_instructions_are_rejected(pantry, step, missing):
    response = RecipeGenerationResponse.model_validate(
        {
            "recipes": [{**TOAST, "instructions": [*TOAST["instructions"], step]}],
            "explanation": "Limited ingredients.",
            "suggested_extras": [],
        }
    )
    with pytest.raises(ValueError, match=f"unlisted {missing}"):
        validate_recipes(response, pantry, TODAY)


def test_measured_oil_and_spices_do_not_need_pantry_ids(pantry):
    response = RecipeGenerationResponse.model_validate(
        {
            "recipes": [
                {
                    **TOAST,
                    "staples": [
                        {"name": "olive oil", "quantity": 1, "unit": "tsp"},
                        {"name": "paprika", "quantity": 0.25, "unit": "tsp"},
                    ],
                    "instructions": [
                        *TOAST["instructions"],
                        "Add 1 tsp olive oil and ¼ tsp paprika.",
                    ],
                }
            ],
            "explanation": "Limited ingredients.",
            "suggested_extras": [],
        }
    )
    assert validate_recipes(response, pantry, TODAY).recipes[0].staples[1].quantity == 0.25


def test_each_valid_alternative_can_use_the_full_pantry_quantity(pantry):
    response = RecipeGenerationResponse.model_validate(
        {
            "recipes": [
                TOAST,
                {**TOAST, "title": "Tomato sandwich"},
                {**TOAST, "ingredients": [BREAD]},
            ],
            "explanation": None,
            "suggested_extras": [],
        }
    )

    result = validate_recipes(response, pantry, TODAY)

    assert [recipe.title for recipe in result.recipes] == ["Tomato toast", "Tomato sandwich"]
    assert result.explanation and "earliest expiry group" in result.explanation
    assert not result.suggested_extras


def test_generation_rechecks_expiry_if_the_date_changes_during_the_request(pantry):
    with patch("app.llm.date") as clock, patch("app.llm.create_chat_model") as create_model:
        clock.today.side_effect = [TODAY, TODAY + timedelta(days=1)]
        model = create_model.return_value.with_structured_output.return_value
        model.invoke.return_value = {
            "recipes": [TOAST],
            "explanation": "Limited ingredients.",
            "suggested_extras": [],
        }

        with pytest.raises(ValueError, match="Tomato is past its expiry date"):
            generate_recipes(pantry)
