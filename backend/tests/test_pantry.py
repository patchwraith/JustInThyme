from datetime import date

import pytest
from pydantic import ValidationError

from app.schemas.pantry import PantryItemInput


def test_pantry_item_validates_and_serializes_user_input():
    item = PantryItemInput.model_validate(
        {"name": " Milk ", "quantity": 1.5, "unit": " L ", "expiry_date": "2026-12-15"}
    )

    assert item.expiry_date == date(2026, 12, 15)
    assert item.model_dump(mode="json") == {
        "name": "Milk",
        "quantity": 1.5,
        "unit": "L",
        "expiry_date": "2026-12-15",
    }


def test_days_until_expiry_is_recalculated_for_the_same_item():
    item = PantryItemInput(name="Tomato", quantity=3, unit="pieces", expiry_date=date(2026, 12, 15))

    assert item.days_until_expiry(date(2026, 12, 12)) == 3
    assert item.days_until_expiry(date(2026, 12, 15)) == 0
    assert item.days_until_expiry(date(2026, 12, 16)) == -1


@pytest.mark.parametrize("dates", [{}, {"expiry_date": None}])
def test_missing_expiry_date_has_no_countdown(dates: dict[str, None]):
    item = PantryItemInput.model_validate(
        {"name": "Tomato", "quantity": 3, "unit": "pieces", **dates}
    )

    assert item.expiry_date is None
    assert item.days_until_expiry() is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "   "),
        ("unit", ""),
        ("quantity", 0),
        ("quantity", -1),
        ("quantity", True),
        ("quantity", float("inf")),
        ("expiry_date", "2026-02-30"),
        ("expiry_date", 0),
        ("days_until_expiry", 2),
    ],
)
def test_invalid_pantry_input_is_rejected(field: str, value: object):
    data = {"name": "Tomato", "quantity": 3, "unit": "pieces", field: value}

    with pytest.raises(ValidationError) as error:
        PantryItemInput.model_validate(data)

    assert error.value.errors()[0]["loc"] == (field,)
