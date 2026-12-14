import logging
from collections.abc import Generator
from pathlib import Path

import psycopg
from embedded_postgres.postgres_server import get_server
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.conninfo import make_conninfo

from .recipes import trim_history

logger = logging.getLogger("uvicorn")
DATA_DIR = Path(__file__).resolve().parents[2] / ".pgdata"
SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def checkpoint_url(database_url: str) -> str:
    return make_conninfo(database_url, options="-c search_path=workflow")


def embedded_database() -> Generator[str]:
    """Run PostgreSQL for the lifetime of the API and keep its data on disk."""
    with get_server(DATA_DIR, cleanup_mode="stop") as server:
        database_url = server.get_uri()
        with psycopg.connect(database_url, connect_timeout=5) as connection:
            if connection.execute("SELECT 1").fetchone() != (1,):
                raise RuntimeError("PostgreSQL failed its startup check.")
            connection.execute(SCHEMA_FILE.read_bytes(), prepare=False)
            trim_history(connection)

        with PostgresSaver.from_conn_string(checkpoint_url(database_url)) as saver:
            saver.setup()

        logger.info("Embedded PostgreSQL is ready. SELECT 1 passed. Schema initialized.")
        yield database_url

    logger.info("Embedded PostgreSQL stopped.")
