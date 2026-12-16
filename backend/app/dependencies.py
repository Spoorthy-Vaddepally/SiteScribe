"""FastAPI dependency providers for settings and SQLite sessions."""

from __future__ import annotations

from functools import lru_cache
import sqlite3
from typing import Iterator

from app.config import get_settings
from app.database import Database


@lru_cache
def get_database() -> Database:
    settings = get_settings()
    return Database(settings.resolved_db_path)


def get_db_conn() -> Iterator[sqlite3.Connection]:
    db = get_database()
    with db.session() as conn:
        yield conn
