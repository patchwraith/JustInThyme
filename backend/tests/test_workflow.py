from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from embedded_postgres.utils import PostmasterInfo
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openrouter import ChatOpenRouter
from langgraph.checkpoint.postgres import PostgresSaver
from pydantic import SecretStr

from app import llm, shelf_life
from app.database.connection import checkpoint_url
from app.llm import OpenRouterSettings
from app.main import app


@pytest.fixture(autouse=True)
def offline_search(monkeypatch: pytest.MonkeyPatch) -> None:
    # No external requests or credits in the test suite.
    durations = {
        "tomatoes": 2,
        "pasta": 365,
        "chicken": 1,
        "fresh baby spinach": 3,
        "strawberries": 2,
    }

    def search(name: str):
        days = durations.get(name)
        if days:
            return shelf_life.StorageDuration(days=days, source="https://example.org/storage")
        return None

    monkeypatch.setattr(shelf_life, "_search", search)


def start(client):
    return {"X-Session-ID": client.post("/sessions").json()["session_id"]}


def add(client, headers, name="Tomato", days: int | None = 0):
    expiry = (date.today() + timedelta(days=days)).isoformat() if days is not None else None
    result = client.post(
        "/pantry",
        json={
            "name": name,
            "unit": "pieces",
            "quantity": 2,
            "expiry_date": expiry,
        },
        headers=headers,
    )
    assert result.status_code == 201, result.text
    return result.json()["id"]


def answer(client, headers, result, action, **details):
    r = client.post(
        "/recipes/confirm",
        headers=headers,
        json={
            "request_id": result["pending"]["request_id"],
            "action": action,
            **details,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def draft(item_id):
    return {
        "recipes": [
            {
                "title": "Sliced tomato",
                "description": "Thinly sliced tomato.",
                "servings": 1,
                "preparation_time_minutes": 1,
                "cooking_time_minutes": 0,
                "ingredients": [{"pantry_item_id": item_id, "quantity": 1, "unit": "pieces"}],
                "staples": [
                    {"name": "olive oil", "unit": "tsp", "quantity": 1},
                    {"name": "black pepper", "unit": "tsp", "quantity": 0.25},
                ],
                "instructions": [
                    "Slice the tomato.",
                    "Drizzle with 1 tsp olive oil.",
                    "Finish with ¼ tsp black pepper.",
                ],
            }
        ],
        "explanation": "Only one item is available.",
        "suggested_extras": [],
    }


def test_agent_calls_tools_and_saves_history_only_for_the_owner():
    with TestClient(app) as client:
        headers = start(client)
        item_id = add(client, headers)
        add(client, headers, "Apple", -1)
        calls = []

        def respond(messages, **kwargs):
            tool = kwargs["tools"][0]["function"]["name"]
            calls.append(tool)
            assert kwargs["tool_choice"] == "required"
            if tool == "validate_recipes":
                assert "Tomato" in messages[-1].content and "Apple" not in messages[-1].content
            args = {} if tool == "get_expiring_ingredients" else {"draft": draft(item_id)}
            msg = AIMessage(content="", tool_calls=[{"id": tool, "name": tool, "args": args}])
            return ChatResult(generations=[ChatGeneration(message=msg)])

        settings = OpenRouterSettings.model_construct(
            openrouter_api_key=SecretStr("offline"), openrouter_model="openai/gpt-5.4-mini"
        )
        with (
            patch.object(OpenRouterSettings, "model_validate", return_value=settings),
            patch.object(ChatOpenRouter, "_generate", side_effect=respond),
        ):
            result = client.post("/recipes/generate", headers=headers)
        assert result.status_code == 200, result.text
        assert calls == ["get_expiring_ingredients", "validate_recipes"]
        body = result.json()
        assert body["status"] == "ready" and "Apple" in body["notices"][0]
        assert body["recipes"][0]["ingredients"][0]["name"] == "Tomato"
        assert client.get("/recipes/history", headers=headers).json() == body["recipes"]
        assert client.get("/recipes/history", headers=start(client)).json() == []
        client.delete(f"/pantry/{item_id}", headers=headers)
        stored = client.get("/recipes/history", headers=headers).json()
        ingredients = stored[0]["ingredients"]
        assert ingredients[0]["pantry_item_id"] is None and not ingredients[0]["is_staple"]
        assert [(i["name"], i["quantity"], i["unit"]) for i in ingredients if i["is_staple"]] == [
            ("olive oil", 1, "tsp"),
            ("black pepper", 0.25, "tsp"),
        ]
        assert len(client.get("/pantry", headers=headers).json()) == 1  # Just the original apple.


def test_only_completed_recipe_requests_release_their_checkpoint(database_dir: Path):
    with TestClient(app) as client, patch.object(llm, "run_agent") as agent:
        server = PostmasterInfo.read_from_pgdata(database_dir)
        assert server is not None
        headers = start(client)
        item_id = add(client, headers, days=None)
        agent.return_value = llm.RecipeGenerationResponse.model_validate(draft(item_id))
        with PostgresSaver.from_conn_string(checkpoint_url(server.get_uri())) as saver:
            question = client.post("/recipes/generate", headers=headers).json()
            assert question["status"] == "needs_confirmation"
            assert saver.get({"configurable": {"thread_id": headers["X-Session-ID"]}})
            result = answer(client, headers, question, "date", expiry_date=date.today().isoformat())
            assert result["status"] == "ready"
            assert saver.get({"configurable": {"thread_id": headers["X-Session-ID"]}}) is None
            assert client.get("/recipes/history", headers=headers).json() == result["recipes"]


def test_pantry_estimates_need_only_purchase_date_and_explicit_confirmation():
    with TestClient(app) as client, patch.object(llm, "run_agent") as agent:
        headers = start(client)
        tomatoes = add(client, headers, "tomatoes", None)
        pasta = add(client, headers, "pasta", None)
        other = start(client)
        body = {"purchase_date": "2024-02-29"}
        tomato_url = f"/pantry/{tomatoes}/estimate"
        pasta_url = f"/pantry/{pasta}/estimate"
        assert client.post(tomato_url, headers=other, json=body).status_code == 404
        future = {"purchase_date": (date.today() + timedelta(days=1)).isoformat()}
        assert client.post(pasta_url, headers=headers, json=future).status_code == 422
        proposal = client.post(tomato_url, headers=headers, json=body).json()
        assert proposal["estimated_date"] == "2024-03-02"
        assert proposal["guidance"] == "About 2 days from purchase."
        assert (
            client.post(pasta_url, headers=headers, json=body).json()["estimated_date"]
            == "2025-02-28"
        )
        client.patch(f"/pantry/{tomatoes}", headers=headers, json={"quantity": 200})
        assert client.post(tomato_url, headers=headers, json=body).json() == proposal
        altered = {**proposal, "estimated_date": "2030-01-01"}
        assert (
            client.post(tomato_url, headers=headers, json={**body, "confirm": altered}).status_code
            == 409
        )
        assert all(i["expiry_date"] is None for i in client.get("/pantry", headers=headers).json())
        accepted = {**body, "confirm": proposal}
        assert client.post(tomato_url, headers=headers, json=accepted).status_code == 200
        saved = client.get("/pantry", headers=headers).json()[0]
        assert saved["estimate"] == proposal and saved["expiry_date"] == proposal["estimated_date"]
        assert client.post(tomato_url, headers=headers, json=accepted).status_code == 409
        agent.assert_not_called()


def test_one_general_ingredient_name_is_enough_for_web_search():
    with (
        TestClient(app) as client,
        patch.object(shelf_life, "_search", wraps=shelf_life._search) as search,
    ):
        headers = start(client)
        item = client.post(
            "/pantry",
            headers=headers,
            json={
                "name": "Chicken",
                "quantity": 1,
                "unit": "lb",
            },
        ).json()
        purchased = date.today() - timedelta(days=3)
        proposal = client.post(
            f"/pantry/{item['id']}/estimate",
            headers=headers,
            json={"purchase_date": purchased.isoformat()},
        ).json()
        search.assert_called_once_with("chicken")
        assert proposal["estimated_date"] == (purchased + timedelta(days=1)).isoformat()
        assert proposal["product"] == "Chicken"
        assert "storage" not in proposal
        assert client.get("/pantry", headers=headers).json()[0]["expiry_date"] is None


def test_purchase_lookup_keeps_missing_and_supplied_dates_intact():
    with TestClient(app) as client:
        headers = start(client)
        unknown = add(client, headers, "Unknown", None)
        supplied = add(client, headers, "Spinach", 7)
        body = {"purchase_date": date.today().isoformat()}
        assert client.post(f"/pantry/{unknown}/estimate", headers=headers, json=body).json() is None
        with patch.object(
            shelf_life, "_search", side_effect=shelf_life.LookupUnavailable("Offline")
        ) as fetch:
            assert (
                client.post(f"/pantry/{supplied}/estimate", headers=headers, json=body).status_code
                == 409
            )
            fetch.assert_not_called()
            assert (
                client.post(f"/pantry/{unknown}/estimate", headers=headers, json=body).status_code
                == 503
            )
        rows = client.get("/pantry", headers=headers).json()
        assert rows[0]["expiry_date"] and rows[1]["expiry_date"] is None


def test_automatic_preview_and_purchase_estimate_for_undated_spinach():
    with TestClient(app) as client, patch.object(llm, "run_agent") as agent:
        headers = start(client)
        add(client, headers, "Spinach", 5)
        batch = add(client, headers, "Fresh baby spinach", None)
        previews = client.get("/pantry/shelf-life", headers=headers).json()
        assert previews == {str(batch): {"days": 3, "source": "https://example.org/storage"}}
        assert client.get("/pantry/shelf-life", headers=start(client)).json() == {}
        first = client.post("/recipes/generate", headers=headers).json()
        assert first["pending"]["reference_date"] is None
        assert client.get("/recipes/pending", headers=headers).json() == first
        purchased = date.today() - timedelta(days=1)
        result = answer(client, headers, first, "lookup", reference_date=purchased.isoformat())
        estimate = result["pending"]["estimate"]
        assert estimate["estimated_date"] == (purchased + timedelta(days=3)).isoformat()
        assert "3 days" in estimate["guidance"]
        assert client.get("/pantry", headers=headers).json()[-1]["expiry_date"] is None
        agent.assert_not_called()


def test_estimate_requires_confirmation_and_survives_restart():
    with TestClient(app) as client:
        headers = start(client)
        add(client, headers, "Strawberries", None)
        first = client.post("/recipes/generate", headers=headers).json()
        assert first["pending"]["kind"] == "date"
        next_step = answer(
            client,
            headers,
            first,
            "lookup",
            reference_date=(date.today() - timedelta(days=4)).isoformat(),
        )
        assert next_step["pending"]["kind"] == "estimate"
        assert client.get("/pantry", headers=headers).json()[0]["expiry_date"] is None
    with TestClient(app) as client:
        assert client.get("/recipes/pending", headers=headers).json() == next_step
        other = start(client)
        assert client.get("/recipes/pending", headers=other).json() is None
        stale = {"request_id": str(uuid4()), "action": "accept"}
        assert client.post("/recipes/confirm", headers=headers, json=stale).status_code == 409
        result = answer(client, headers, next_step, "accept")
        assert result["status"] == "no_priority"
        assert "estimated date" in result["notices"][0]
        saved = client.get("/pantry", headers=headers).json()[0]
        assert saved["estimate"]["source"] == "https://example.org/storage"
        assert saved["expiry_date"] == saved["estimate"]["estimated_date"]
        assert client.get("/recipes/pending", headers=headers).json() is None


def test_extras_wait_for_explicit_approval_and_failures_are_distinct():
    with TestClient(app) as client:
        headers = start(client)
        assert client.post("/recipes/generate", headers=headers).json()["status"] == "no_priority"
        item_id = add(client, headers)
        with patch.object(llm, "run_agent", side_effect=RuntimeError("provider error")):
            assert client.post("/recipes/generate", headers=headers).status_code == 502
        extras = {"name": "Bread", "quantity": 1, "unit": "slices"}
        response = llm.RecipeGenerationResponse.model_validate(
            {"recipes": [], "explanation": "Could you add bread?", "suggested_extras": [extras]}
        )
        with patch.object(llm, "run_agent", return_value=response):
            result = client.post("/recipes/generate", headers=headers).json()
        assert result["pending"]["kind"] == "extras"
        assert len(client.get("/pantry", headers=headers).json()) == 1
        client.delete(f"/pantry/{item_id}", headers=headers)
        confirmed = answer(
            client,
            headers,
            result,
            "add",
            items=[{**extras, "expiry_date": (date.today() + timedelta(days=7)).isoformat()}],
        )
        assert confirmed["status"] == "no_priority"
        assert client.get("/pantry", headers=headers).json()[0]["name"] == "Bread"


def test_lookup_failures_and_manual_date_fallback():
    with TestClient(app) as client:
        headers = start(client)
        add(client, headers, "Apple", None)
        question = client.post("/recipes/generate", headers=headers).json()
        args = {"reference_date": date.today().isoformat()}
        missing = answer(client, headers, question, "lookup", **args)
        assert missing["pending"]["lookup_status"] == "no_match"
        assert missing["pending"]["reference_date"] == args["reference_date"]
        assert "Apple" in missing["pending"]["message"]
        with patch.object(
            shelf_life, "_search", side_effect=shelf_life.LookupUnavailable("Offline")
        ):
            assert client.get("/pantry/shelf-life", headers=headers).status_code == 503
            offline = answer(client, headers, missing, "lookup", **args)
        assert offline["pending"]["lookup_status"] == "unavailable"
        later = (date.today() + timedelta(days=8)).isoformat()
        assert (
            answer(client, headers, offline, "date", expiry_date=later)["status"] == "no_priority"
        )
        saved = client.get("/pantry", headers=headers).json()[0]
        assert saved["expiry_date"] == later and saved["estimate"] is None


def test_pending_answer_cannot_overwrite_a_newer_pantry_edit():
    with TestClient(app) as client:
        headers = start(client)
        item_id = add(client, headers, "Tomato", None)
        question = client.post("/recipes/generate", headers=headers).json()
        current = (date.today() + timedelta(days=8)).isoformat()
        client.patch(f"/pantry/{item_id}", headers=headers, json={"expiry_date": current})
        result = answer(client, headers, question, "date", expiry_date=date.today().isoformat())
        assert result["status"] == "no_priority"
        assert client.get("/pantry", headers=headers).json()[0]["expiry_date"] == current


def test_final_check_rejects_quantities_changed_during_generation():
    with TestClient(app) as client:
        headers = start(client)
        item_id = add(client, headers)

        def change_stock(read_pantry):
            read_pantry()
            updated = client.patch(f"/pantry/{item_id}", headers=headers, json={"quantity": 0.5})
            assert updated.status_code == 200
            return llm.RecipeGenerationResponse.model_validate(draft(item_id))

        with patch.object(llm, "run_agent", side_effect=change_stock):
            assert client.post("/recipes/generate", headers=headers).status_code == 409
        assert client.get("/recipes/history", headers=headers).json() == []
