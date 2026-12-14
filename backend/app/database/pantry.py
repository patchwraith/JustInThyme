"""Pantry queries always take the owner from the current session."""

from uuid import UUID

import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from ..schemas.pantry import PantryItem, PantryItemInput, PantryPatch, ShelfEstimate


def list_items(db: psycopg.Connection, owner: UUID, *, lock: bool = False) -> list[PantryItem]:
    query = """
        SELECT p.id, p.name, p.quantity::float8 AS quantity, p.unit, p.expiry_date,
               p.updated_at, e.details AS estimate
        FROM pantry_items p LEFT JOIN pantry_estimates e ON e.item_id = p.id
        WHERE p.user_id = %s
        ORDER BY p.expiry_date NULLS LAST, p.id
    """
    with db.cursor(row_factory=class_row(PantryItem)) as cursor:
        cursor.execute(query + " FOR UPDATE OF p" if lock else query, (owner,))
        return cursor.fetchall()


def add_item(db: psycopg.Connection, owner: UUID, item: PantryItemInput) -> PantryItem:
    with db.cursor(row_factory=class_row(PantryItem)) as cursor:
        cursor.execute(
            """
            INSERT INTO pantry_items (user_id, name, quantity, unit, expiry_date)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, name, quantity::float8 AS quantity, unit, expiry_date, updated_at
            """,
            (owner, item.name, item.quantity, item.unit, item.expiry_date),
        )
        return next(cursor)


def update_item(
    db: psycopg.Connection,
    owner: UUID,
    item_id: int,
    changes: PantryPatch,
    *,
    estimate: ShelfEstimate | None = None,
    expected_version: str | None = None,
) -> PantryItem | None:
    with db.transaction(), db.cursor(row_factory=class_row(PantryItem)) as cursor:
        cursor.execute(
            """
            SELECT id, name, quantity::float8 AS quantity, unit, expiry_date, updated_at
            FROM pantry_items WHERE user_id = %s AND id = %s FOR UPDATE
            """,
            (owner, item_id),
        )
        item = cursor.fetchone()
        if item is None or (expected_version and item.updated_at.isoformat() != expected_version):
            return None
        fields = changes.model_dump(exclude_unset=True)
        if fields.get("name", item.name) != item.name and "expiry_date" not in fields:
            fields["expiry_date"] = None
        updated = item.model_copy(update=fields)
        cursor.execute(
            """
            UPDATE pantry_items SET name = %s, quantity = %s, unit = %s, expiry_date = %s
            WHERE id = %s AND user_id = %s
            RETURNING id, name, quantity::float8 AS quantity, unit, expiry_date, updated_at
            """,
            (updated.name, updated.quantity, updated.unit, updated.expiry_date, item_id, owner),
        )
        saved = next(cursor)
        if "expiry_date" in fields:
            db.execute("DELETE FROM pantry_estimates WHERE item_id = %s", (item_id,))
        if estimate is not None:
            db.execute(
                "INSERT INTO pantry_estimates (item_id, details) VALUES (%s, %s)",
                (item_id, Jsonb(estimate.model_dump(mode="json"))),
            )
        row = db.execute(
            "SELECT details FROM pantry_estimates WHERE item_id = %s", (item_id,)
        ).fetchone()
        if row:
            saved.estimate = ShelfEstimate.model_validate(row[0])
        return saved


def delete_item(db: psycopg.Connection, owner: UUID, item_id: int) -> bool:
    return (
        db.execute(
            "DELETE FROM pantry_items WHERE user_id = %s AND id = %s", (owner, item_id)
        ).rowcount
        == 1
    )
