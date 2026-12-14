import json
from datetime import date
from unittest.mock import patch

import httpx
import pytest
from pydantic import SecretStr

from app import shelf_life
from app.llm import OpenRouterSettings


@pytest.fixture(autouse=True)
def offline_provider():
    settings = OpenRouterSettings.model_construct(
        openrouter_api_key=SecretStr("offline"), openrouter_model="openai/gpt-5.4-mini"
    )
    shelf_life._search.cache_clear()
    with (
        patch.object(OpenRouterSettings, "model_validate", return_value=settings),
        patch.object(shelf_life.httpx, "post") as request,
    ):
        yield request
    shelf_life._search.cache_clear()


def response(url="https://example.edu/food", content="Storage time of 2–3 days."):
    return {
        "choices": [
            {
                "message": {
                    "content": json.dumps({"days": 2, "evidence": "2-3 days"}),
                    "annotations": [
                        {"type": "url_citation", "url_citation": {"url": url, "content": content}}
                    ],
                }
            }
        ]
    }


def test_one_search_per_ingredient_dates_calculated_locally(offline_provider):
    offline_provider.return_value.json.return_value = response()
    for name, purchased, expected in [
        ("Tomato", "2026-12-10", "2026-12-12"),
        ("  tomato  ", "2026-12-11", "2026-12-13"),
    ]:
        result = shelf_life.get_shelf_life.invoke({"name": name, "reference_date": purchased})
        assert result.estimated_date == date.fromisoformat(expected)
        assert result.source == "https://example.edu/food"
    offline_provider.assert_called_once()
    body = offline_provider.call_args.kwargs["json"]
    assert body["tools"][0]["type"] == "openrouter:web_search"
    assert json.loads(body["messages"][-1]["content"]) == {"ingredient": "tomato"}


@pytest.mark.parametrize(
    "payload",
    [
        response(content="No supporting duration"),
        response(url="javascript:alert(1)"),
        response(url="https://example.org/FoodKeeper"),
        {"choices": [{"message": {"content": '{"days": 2, "evidence": "2 days"}'}}]},
    ],
)
def test_unsupported_or_unsourced_dates_are_not_offered(offline_provider, payload):
    offline_provider.return_value.json.return_value = payload
    assert shelf_life.lookup_duration("tomato") is None


def test_temporary_failure_can_be_retried(offline_provider):
    offline_provider.side_effect = httpx.TimeoutException("timeout")
    with pytest.raises(shelf_life.LookupUnavailable):
        shelf_life.lookup_duration("tomato")
    offline_provider.side_effect = None
    offline_provider.return_value.json.return_value = response()
    interval = shelf_life.lookup_duration("tomato")
    assert interval is not None and interval.days == 2
