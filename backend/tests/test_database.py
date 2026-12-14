from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg
import pytest
from embedded_postgres.utils import PostmasterInfo
from fastapi.testclient import TestClient

from app.database.pantry import add_item
from app.database.recipes import history, save_recipes
from app.database.sessions import create_session, get_session
from app.main import app
from app.schemas.pantry import PantryItemInput
from app.schemas.recipe import RecipeGenerationResponse


def running_server(database_dir: Path) -> PostmasterInfo:
    server = PostmasterInfo.read_from_pgdata(database_dir)
    assert server is not None and server.is_running()
    return server


@pytest.fixture
def db(database_dir: Path) -> Generator[psycopg.Connection]:
    with TestClient(app):
        server = running_server(database_dir)
        with psycopg.connect(server.get_uri(), autocommit=True) as connection:
            yield connection


def test_sessions_share_their_owners_pantry(db: psycopg.Connection):
    first = create_session(db)
    db.execute(
        "INSERT INTO pantry_items (user_id, name, quantity, unit) "
        "VALUES (%s, 'Apple', 2, 'pieces')",
        (first.user_id,),
    )

    returning = create_session(db, user_id=first.user_id)
    other = create_session(db)

    assert returning.id != first.id
    assert returning.user_id == first.user_id
    assert other.user_id != first.user_id
    assert get_session(db, first.id) == first
    assert get_session(db, returning.id) == returning

    items = """
        SELECT p.name FROM pantry_items p
        JOIN sessions s ON s.user_id = p.user_id
        WHERE s.id = %s
    """
    assert db.execute(items, (first.id,)).fetchall() == [("Apple",)]
    assert db.execute(items, (returning.id,)).fetchall() == [("Apple",)]
    assert db.execute(items, (other.id,)).fetchall() == []


def test_unknown_ids_do_not_create_users_or_sessions(db: psycopg.Connection):
    assert get_session(db, uuid4()) is None
    with pytest.raises(LookupError, match="unknown user"):
        create_session(db, user_id=uuid4())

    assert db.execute("SELECT count(*) FROM users").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM sessions").fetchone() == (0,)


def test_session_and_pantry_data_survive_restart(database_dir: Path):
    pid_file = database_dir / "postmaster.pid"
    query = "SELECT name, quantity, unit, expiry_date FROM pantry_items WHERE user_id = %s"

    with TestClient(app):
        first = running_server(database_dir)
        with psycopg.connect(first.get_uri()) as connection:
            session = create_session(connection)
            connection.execute(
                "INSERT INTO pantry_items (user_id, name, quantity, unit) "
                "VALUES (%s, 'Milk', 42, 'ml')",
                (session.user_id,),
            )
            before = connection.execute(query, (session.user_id,)).fetchall()
        assert before == [("Milk", 42, "ml", None)]

    assert not pid_file.exists()
    with TestClient(app):
        second = running_server(database_dir)
        with psycopg.connect(second.get_uri()) as connection:
            restored = get_session(connection, session.id)
            assert restored is not None
            assert restored == session
            after = connection.execute(query, (restored.user_id,)).fetchall()
        assert after == before

    assert not pid_file.exists()


def test_pantry_batches_and_update_timestamps(db: psycopg.Connection):
    user_id = uuid4()
    db.execute("INSERT INTO users (id) VALUES (%s)", (user_id,))
    insert = """
        INSERT INTO pantry_items (user_id, name, quantity, unit, expiry_date)
        VALUES (%s, 'Milk', %s, 'ml', DATE '2026-12-13' + %s)
    """
    db.execute(insert, (user_id, 500, 0))
    db.execute(insert, (user_id, 250, 3))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute(insert, (user_id, 0, 1))

    db.execute("UPDATE pantry_items SET quantity = 200 WHERE expiry_date = DATE '2026-12-13'")
    rows = db.execute("""
        SELECT quantity, updated_at > created_at
        FROM pantry_items ORDER BY expiry_date
    """).fetchall()
    assert rows == [(200, True), (250, False)]


def test_recipe_ownership_and_history_after_pantry_deletion(db: psycopg.Connection):
    owner, other, session = uuid4(), uuid4(), uuid4()
    db.execute("INSERT INTO users (id) VALUES (%s), (%s)", (owner, other))
    db.execute("INSERT INTO sessions (id, user_id) VALUES (%s, %s)", (session, owner))
    insert_recipe = """
        INSERT INTO recipes (user_id, session_id, generation_id, title, description,
                             servings, preparation_time_minutes, cooking_time_minutes, instructions)
        VALUES (%s, %s, gen_random_uuid(), 'Toast', 'Crisp toast', 1, 0, 2, ARRAY['Toast the bread.'])
        RETURNING id
    """
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute(insert_recipe, (other, session))
    row = db.execute(insert_recipe, (owner, session)).fetchone()
    assert row is not None
    recipe_id = row[0]

    db.execute(
        """
        INSERT INTO pantry_items (user_id, name, quantity, unit, expiry_date)
        VALUES (%s, 'Bread', 4, 'slices', CURRENT_DATE), (%s, 'Bread', 2, 'slices', CURRENT_DATE)
    """,
        (owner, other),
    )
    save_ingredient = """
        INSERT INTO recipe_ingredients (user_id, recipe_id, pantry_item_id, name, quantity, unit)
        SELECT %s, %s, id, name, 1, unit FROM pantry_items WHERE user_id = %s
    """
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute(save_ingredient, (owner, recipe_id, other))
    db.execute(save_ingredient, (owner, recipe_id, owner))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(save_ingredient, (owner, recipe_id, owner))

    db.execute("DELETE FROM pantry_items WHERE user_id = %s", (owner,))
    saved = db.execute("""
        SELECT user_id, recipe_id, pantry_item_id, name, quantity, unit FROM recipe_ingredients
    """).fetchall()
    assert saved == [(owner, recipe_id, None, "Bread", 1, "slices")]


def test_new_suggestions_share_a_ten_recipe_limit_across_sessions(db: psycopg.Connection):
    first = create_session(db)
    second = create_session(db, first.user_id)
    other = create_session(db)
    item = add_item(db, first.user_id, PantryItemInput(name="Bread", quantity=4, unit="slices"))
    recipe = {
        "description": "Crisp toast",
        "servings": 1,
        "preparation_time_minutes": 1,
        "cooking_time_minutes": 2,
        "ingredients": [{"pantry_item_id": item.id, "quantity": 1, "unit": "slices"}],
        "staples": [],
        "instructions": ["Slice bread.", "Toast until golden.", "Serve."],
    }
    draft = RecipeGenerationResponse.model_validate(
        {
            "recipes": [{**recipe, "title": f"Toast {i}"} for i in range(3)],
            "explanation": None,
            "suggested_extras": [],
        }
    )
    expected = []
    for session in (first, second, first, second):
        batch = save_recipes(db, session, uuid4(), draft, {item.id: item})
        assert len(batch) == 3
        assert len({r.generation_id for r in batch}) == 1
        expected = batch + expected

    retained = history(db, first.user_id)
    assert retained == expected[:10]
    assert len({r.generation_id for r in retained}) == 4
    assert history(db, other.user_id) == []
    assert db.execute("SELECT count(*) FROM recipes").fetchone() == (10,)
    assert db.execute("SELECT count(*) FROM recipe_ingredients").fetchone() == (10,)
    assert db.execute("SELECT quantity FROM pantry_items").fetchone() == (4,)


def test_startup_trims_existing_history_per_pantry_and_breaks_timestamp_ties(database_dir: Path):
    with TestClient(app), psycopg.connect(running_server(database_dir).get_uri()) as db:
        owners = [create_session(db), create_session(db)]
        for owner in owners:
            # These pre-existing recipes all share the same transaction timestamp.
            db.execute(
                """
                WITH saved AS (
                    INSERT INTO recipes (user_id, session_id, generation_id, title, description,
                        servings, preparation_time_minutes, cooking_time_minutes, instructions)
                    SELECT %s, %s, gen_random_uuid(), 'Toast ' || n, 'Crisp toast',
                           1, 0, 2, ARRAY['Toast the bread.']
                    FROM generate_series(1, 12) AS n ORDER BY n
                    RETURNING user_id, id
                )
                INSERT INTO recipe_ingredients (user_id, recipe_id, name, quantity, unit)
                SELECT user_id, id, 'Bread', 1, 'slices' FROM saved
                """,
                (owner.user_id, owner.id),
            )

    with TestClient(app) as client, psycopg.connect(running_server(database_dir).get_uri()) as db:
        assert db.execute("SELECT count(*) FROM recipes").fetchone() == (20,)
        assert db.execute("SELECT count(*) FROM recipe_ingredients").fetchone() == (20,)
        for owner in owners:
            headers = {"X-Session-ID": str(owner.id)}
            saved = client.get("/recipes/history", headers=headers).json()
            assert [r["title"] for r in saved] == [f"Toast {i}" for i in range(12, 2, -1)]


def test_schema_failure_rolls_back_and_stops_postgres(database_dir: Path, tmp_path: Path):
    broken_schema = tmp_path / "broken.sql"
    broken_schema.write_text("CREATE TABLE partial_setup (id INTEGER); SELECT 1 / 0;")

    with patch("app.database.connection.SCHEMA_FILE", broken_schema):
        with pytest.raises(psycopg.errors.DivisionByZero):
            with TestClient(app):
                pytest.fail("FastAPI started with an incomplete database schema")

    assert not (database_dir / "postmaster.pid").exists()
    with TestClient(app):
        with psycopg.connect(running_server(database_dir).get_uri()) as connection:
            assert connection.execute("SELECT to_regclass('partial_setup')").fetchone() == (None,)


def test_connection_failure_stops_postgres(database_dir: Path):
    with patch("psycopg.connect", side_effect=psycopg.OperationalError("unavailable")):
        with pytest.raises(psycopg.OperationalError, match="unavailable"):
            with TestClient(app):
                pytest.fail("FastAPI started without a working database")

    assert not (database_dir / "postmaster.pid").exists()
