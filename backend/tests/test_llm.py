import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from app.llm import generate_recipes
from app.schemas.pantry import PantryItemInput
from app.schemas.recipe import RecipeGenerationResponse


def test_generate_recipes_sends_only_available_items_and_marks_earliest_group():
    today = date.today()
    pantry = {
        item_id: PantryItemInput(name=name, quantity=2, unit="pieces", expiry_date=expiry)
        for item_id, name, expiry in [
            (1, "Apple", today - timedelta(days=1)),
            (2, "Onion", today + timedelta(days=1)),
            (3, "Tomato", today + timedelta(days=1)),
            (4, "Potato", today + timedelta(days=6)),
            (5, "Carrot", None),
        ]
    }
    with patch("app.llm.create_chat_model") as create_model:
        bind = create_model.return_value.with_structured_output
        bind.return_value.invoke.return_value = {
            "recipes": [],
            "explanation": "More ingredients are needed.",
            "suggested_extras": [{"name": "Bread", "quantity": 1, "unit": "slices"}],
        }
        result = generate_recipes(pantry)

    bind.assert_called_once_with(RecipeGenerationResponse, method="json_schema", strict=True)
    messages = bind.return_value.invoke.call_args.args[0]
    ingredients = json.loads(messages[1][1])
    priorities = {item["pantry_item_id"]: item["priority"] for item in ingredients}
    assert priorities == {2: True, 3: True, 4: False}
    assert result.suggested_extras[0].name == "Bread"


def test_no_priority_ingredients_skips_openrouter():
    later = PantryItemInput(
        name="Apple", quantity=2, unit="pieces", expiry_date=date.today() + timedelta(days=4)
    )
    with patch("app.llm.create_chat_model") as create_model:
        with pytest.raises(ValueError, match="No confirmed item"):
            generate_recipes({})
        with pytest.raises(ValueError, match="No confirmed item"):
            generate_recipes({1: later})
        create_model.assert_not_called()
