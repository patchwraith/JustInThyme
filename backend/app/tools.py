"""Server-bound tools. Only read and validation tools are shared with the model."""

import psycopg
from langchain.tools import tool

from .database import pantry
from .database.sessions import Session
from .schemas.pantry import PantryItem, PantryItemInput, PantryPatch, ShelfEstimate


class PantryTools:
    """Bind the owner outside tool arguments so inputs cannot select another user."""

    def __init__(self, db: psycopg.Connection, session: Session):
        owner = session.user_id

        @tool
        def get_pantry_items() -> list[PantryItem]:
            """Read this user's current pantry batches in expiry order."""
            return pantry.list_items(db, owner)

        @tool
        def add_pantry_item(item: PantryItemInput) -> PantryItem:
            """Store one batch explicitly supplied by the user."""
            return pantry.add_item(db, owner, item)

        @tool
        def update_pantry_item(
            item_id: int,
            changes: PantryPatch,
            estimate: ShelfEstimate | None = None,
            expected_version: str | None = None,
        ) -> PantryItem | None:
            """Apply a user edit or a confirmed date to the specified batch."""
            return pantry.update_item(
                db, owner, item_id, changes, estimate=estimate, expected_version=expected_version
            )

        self.get_pantry_items = get_pantry_items
        self.add_pantry_item = add_pantry_item
        self.update_pantry_item = update_pantry_item
