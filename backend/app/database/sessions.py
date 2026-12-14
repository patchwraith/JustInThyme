"""Create sessions and look up their pantry owners."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import psycopg
from psycopg.rows import class_row


@dataclass(frozen=True)
class Session:
    id: UUID
    user_id: UUID
    created_at: datetime


def create_session(connection: psycopg.Connection, user_id: UUID | None = None) -> Session:
    """Start a new session, creating a pantry owner only when no user ID is supplied."""
    with connection.cursor(row_factory=class_row(Session)) as cursor:
        if user_id is None:
            # Insert both rows atomically, even on an autocommit connection.
            cursor.execute("""
                WITH new_user AS (INSERT INTO users DEFAULT VALUES RETURNING id)
                INSERT INTO sessions (user_id)
                SELECT id FROM new_user
                RETURNING id, user_id, created_at
            """)
        else:
            cursor.execute(
                """
                INSERT INTO sessions (user_id)
                SELECT id FROM users WHERE id = %s
                RETURNING id, user_id, created_at
                """,
                (user_id,),
            )

        session = cursor.fetchone()
        if session is None:
            raise LookupError("Cannot start a session for an unknown user.")
        return session


def get_session(connection: psycopg.Connection, session_id: UUID) -> Session | None:
    """Look up an existing session without creating a user or session."""
    with connection.cursor(row_factory=class_row(Session)) as cursor:
        cursor.execute(
            "SELECT id, user_id, created_at FROM sessions WHERE id = %s",
            (session_id,),
        )
        return cursor.fetchone()
