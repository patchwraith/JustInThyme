from uuid import UUID

import psycopg
from psycopg.rows import class_row

from ..schemas.pantry import PantryItem
from ..schemas.recipe import RecipeGenerationResponse
from ..schemas.workflow import SavedRecipe
from .sessions import Session

HISTORY_LIMIT = 10


def trim_history(db: psycopg.Connection, owner: UUID | None = None) -> None:
    """Keep the newest recipes per pantry. Startup also trims existing pantries."""
    db.execute(
        """
        WITH ranked AS (
            SELECT id, row_number() OVER (
                PARTITION BY user_id ORDER BY created_at DESC, id DESC
            ) AS position
            FROM recipes
            WHERE %s::uuid IS NULL OR user_id = %s
        )
        DELETE FROM recipes r
        USING ranked
        WHERE r.id = ranked.id AND ranked.position > %s
        """,
        (owner, owner, HISTORY_LIMIT),
    )


def history(
    db: psycopg.Connection, owner: UUID, generation_id: UUID | None = None
) -> list[SavedRecipe]:
    """Read saved snapshots, including ingredients removed from the current pantry."""
    with db.cursor(row_factory=class_row(SavedRecipe)) as cursor:
        cursor.execute(
            """
            SELECT r.id, r.generation_id, r.created_at, r.title, r.description,
                   r.servings, r.preparation_time_minutes, r.cooking_time_minutes, r.instructions,
                   jsonb_agg(jsonb_build_object(
                       'pantry_item_id', i.pantry_item_id, 'name', i.name,
                       'quantity', i.quantity, 'unit', i.unit, 'is_staple', i.is_staple
                   ) ORDER BY i.id) AS ingredients
            FROM recipes r JOIN recipe_ingredients i ON i.recipe_id = r.id
            WHERE r.user_id = %s AND (%s::uuid IS NULL OR r.generation_id = %s)
            GROUP BY r.id ORDER BY r.created_at DESC, r.id DESC
            LIMIT %s
            """,
            (owner, generation_id, generation_id, HISTORY_LIMIT),
        )
        return cursor.fetchall()


def save_recipes(
    db: psycopg.Connection,
    session: Session,
    generation_id: UUID,
    response: RecipeGenerationResponse,
    items: dict[int, PantryItem],
) -> list[SavedRecipe]:
    """Save the checked alternatives and ingredient snapshots together."""
    with db.transaction():
        # Sessions for the same pantry must finish saving and trimming one at a time.
        db.execute("SELECT id FROM users WHERE id = %s FOR NO KEY UPDATE", (session.user_id,))
        for recipe in response.recipes:
            row = db.execute(
                """
                INSERT INTO recipes (user_id, session_id, generation_id, title, description,
                    servings, preparation_time_minutes, cooking_time_minutes, instructions)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
                """,
                (
                    session.user_id,
                    session.id,
                    generation_id,
                    recipe.title,
                    recipe.description,
                    recipe.servings,
                    recipe.preparation_time_minutes,
                    recipe.cooking_time_minutes,
                    recipe.instructions,
                ),
            ).fetchone()
            if row is None:
                raise RuntimeError("The recipe could not be saved.")
            parts: list[tuple[int | None, str, float, str, bool]] = [
                (
                    part.pantry_item_id,
                    items[part.pantry_item_id].name,
                    part.quantity,
                    part.unit,
                    False,
                )
                for part in recipe.ingredients
            ]
            parts.extend((None, s.name, s.quantity, s.unit, True) for s in recipe.staples)
            for item_id, name, quantity, unit, is_staple in parts:
                db.execute(
                    """
                    INSERT INTO recipe_ingredients
                        (user_id, recipe_id, pantry_item_id, name, quantity, unit, is_staple)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (session.user_id, row[0], item_id, name, quantity, unit, is_staple),
                )
        trim_history(db, session.user_id)
        return history(db, session.user_id, generation_id)
